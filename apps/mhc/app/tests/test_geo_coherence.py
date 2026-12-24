"""A10 — suspicion de géolocalisation : la position du SOS doit être cohérente
avec la destination déclarée du voyage. Une position incompatible (autre pays /
continent) remonte un flag « incoherente » sur l'écran de traitement.
"""
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from app.core.enums import Role, StatutSouscription
from app.core.geo_coherence import (
    alerte_geo_flags,
    check_geo_coherence,
    resolve_country_code,
)
from app.models.alerte import Alerte
from app.models.destination import DestinationCountry
from app.models.sinistre import Sinistre
from app.models.souscription import Souscription

_SEQ = {"n": 0}


def _next():
    _SEQ["n"] += 1
    return _SEQ["n"]


class TestCountryResolution:
    def test_iso_code_direct(self):
        assert resolve_country_code("FR", "France") == "FR"
        assert resolve_country_code("fr", None) == "FR"

    def test_french_name_alias(self):
        assert resolve_country_code(None, "Côte d'Ivoire") == "CI"
        assert resolve_country_code(None, "États-Unis") == "US"
        assert resolve_country_code(None, "Afrique du Sud") == "ZA"

    def test_unknown_returns_none(self):
        assert resolve_country_code("XX", "Atlantide") is None
        assert resolve_country_code(None, None) is None


class TestGeoCoherence:
    def test_position_in_country(self):
        flags = check_geo_coherence(Decimal("48.85"), Decimal("2.35"), "FR", "France")
        assert flags["coherence"] == "coherente"
        assert flags["destination"] == "France"

    def test_position_abroad(self):
        # Alerte déclenchée depuis Tokyo pour un voyage déclaré en France.
        flags = check_geo_coherence(Decimal("35.68"), Decimal("139.69"), "FR", "France")
        assert flags["coherence"] == "incoherente"
        assert flags["distance_km"] > 8000

    def test_no_gps(self):
        flags = check_geo_coherence(None, None, "FR", "France")
        assert flags["coherence"] == "non_verifiable"
        assert flags["distance_km"] is None

    def test_unknown_country(self):
        flags = check_geo_coherence(Decimal("48.85"), Decimal("2.35"), "XX", "Atlantide")
        assert flags["coherence"] == "non_verifiable"

    def test_neighbouring_country_flags(self):
        # Libreville (Gabon) pour un voyage déclaré en France → suspicion.
        flags = check_geo_coherence(Decimal("0.39"), Decimal("9.45"), "FR", "France")
        assert flags["coherence"] == "incoherente"


def _alerte_with_destination(db, test_user, test_product, test_hospital, test_project,
                             lat, lng, country_code="FR", country_nom="France"):
    seq = _next()
    country = db.query(DestinationCountry).filter(DestinationCountry.code == country_code).first()
    if not country:
        country = DestinationCountry(code=country_code, nom=country_nom, est_actif=True)
        db.add(country)
        db.flush()
    product = test_product(db, code=f"GEO-{seq}", cout=Decimal("100.00"))
    project = test_project(db)
    project.destination_country_id = country.id
    project.destination = country_nom
    subscription = Souscription(
        user_id=test_user.id,
        produit_assurance_id=product.id,
        projet_voyage_id=project.id,
        numero_souscription=f"92{seq:04d}-10-011-001-2026",
        prix_applique=product.cout,
        date_debut=datetime.utcnow() - timedelta(days=1),
        date_fin=datetime.utcnow() + timedelta(days=29),
        statut=StatutSouscription.ACTIVE,
    )
    db.add(subscription)
    db.flush()
    alerte = Alerte(
        user_id=test_user.id,
        souscription_id=subscription.id,
        numero_alerte=f"ALT-GEO-{seq}",
        latitude=Decimal(str(lat)),
        longitude=Decimal(str(lng)),
        description="Urgence test géo",
        statut="en_cours",
        priorite="haute",
    )
    db.add(alerte)
    db.flush()
    sinistre = Sinistre(
        alerte_id=alerte.id,
        souscription_id=subscription.id,
        hospital_id=test_hospital.id,
        statut="en_cours",
    )
    db.add(sinistre)
    db.commit()
    db.refresh(alerte)
    sinistre.souscription = subscription
    sinistre.hospital = test_hospital
    sinistre.alerte = alerte
    return alerte


def _sos_headers(client, test_sos_operator):
    response = client.post(
        "/api/v1/auth/login",
        data={"username": test_sos_operator.username, "password": "sospassword123"},
    )
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


class TestDetailCompletGeo:
    """Le bloc « geo » et les étapes de workflow remontent sur l'écran de traitement."""

    def test_coherent_position(self, client, db, test_user, test_product, test_hospital,
                               test_project, test_sos_operator):
        alerte = _alerte_with_destination(
            db, test_user, test_product, test_hospital, test_project, 48.85, 2.35,
        )
        headers = _sos_headers(client, test_sos_operator)
        res = client.get(f"/api/v1/alertes/{alerte.id}/detail-complet", headers=headers)
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["geo"]["coherence"] == "coherente"
        assert data["geo"]["destination"] == "France"
        assert len(data["workflow_steps"]) >= 15
        assert data["care_documents"] == []

    def test_incoherent_position(self, client, db, test_user, test_product, test_hospital,
                                 test_project, test_sos_operator):
        alerte = _alerte_with_destination(
            db, test_user, test_product, test_hospital, test_project, 35.68, 139.69,
        )
        headers = _sos_headers(client, test_sos_operator)
        res = client.get(f"/api/v1/alertes/{alerte.id}/detail-complet", headers=headers)
        assert res.status_code == 200, res.text
        geo = res.json()["geo"]
        assert geo["coherence"] == "incoherente"
        assert geo["distance_km"] > 8000

    def test_care_documents_expose_pending_groups(self, client, db, test_user, test_product,
                                                  test_hospital, test_project,
                                                  test_sos_operator, test_doctor,
                                                  test_receptionist):
        from app.services.mhc_care_document_service import (
            issue_care_document,
            issue_decision_documents,
        )
        from app.services.mhc_reference_service import allocate_sinistre_number

        alerte = _alerte_with_destination(
            db, test_user, test_product, test_hospital, test_project, 48.85, 2.35,
        )
        sinistre = db.query(Sinistre).filter(Sinistre.alerte_id == alerte.id).first()
        db.refresh(sinistre)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        issue_decision_documents(db, sinistre, approve=True, actor=test_doctor, alerte=alerte)
        bh = issue_care_document(
            db, sinistre, "bh", test_receptionist,
            payload={"motif_medical": "Fièvre persistante"}, alerte=alerte,
        )
        db.commit()
        assert bh[0].validation_status == "en_attente"

        headers = _sos_headers(client, test_sos_operator)
        res = client.get(f"/api/v1/alertes/{alerte.id}/detail-complet", headers=headers)
        assert res.status_code == 200, res.text
        docs = res.json()["care_documents"]
        assert {d["type"] for d in docs} == {"bpcu", "bh"}
        doc = next(d for d in docs if d["type"] == "bh")
        assert doc["validation_status"] == "en_attente"
        assert "Médecin-conseil" in doc["validations_requises"]
        assert "Pôle médical MHC" in doc["validations_requises"]
        assert doc["id"] and doc["numero"]


class TestSosAlerteGeoFlags:
    """GET /sos/{id} expose les flags pour l'écran hospitalier / mobile."""

    def test_alerte_response_geo_fields(self, client, db, test_user, test_product,
                                        test_hospital, test_project, test_sos_operator):
        alerte = _alerte_with_destination(
            db, test_user, test_product, test_hospital, test_project, 0.39, 9.45,
        )
        headers = _sos_headers(client, test_sos_operator)
        res = client.get(f"/api/v1/sos/{alerte.id}", headers=headers)
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["geo_coherence"] == "incoherente"
        assert data["destination_declaree"] == "France"
        assert data["geo_distance_km"] > 5000

    def test_list_keeps_geo_none(self, client, db, test_user, test_product, test_hospital,
                                 test_project, test_sos_operator):
        _alerte_with_destination(
            db, test_user, test_product, test_hospital, test_project, 48.85, 2.35,
        )
        headers = _sos_headers(client, test_sos_operator)
        res = client.get("/api/v1/sos/", headers=headers)
        assert res.status_code == 200, res.text
        for item in res.json():
            assert item["geo_coherence"] is None
