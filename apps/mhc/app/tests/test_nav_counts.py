"""Badge « Validation des rapports médicaux » : le compteur nav-counts doit
refléter la file de travail du profil appelant (même périmètre que
/medical/validations/pending), pas le total global — sinon la sidebar
affiche une notification sur une page vide."""
from datetime import datetime
from decimal import Decimal

from fastapi import status

from app.core.enums import Role, StatutSouscription
from app.core.security import get_password_hash
from app.models.alerte import Alerte
from app.models.hospital_stay import HospitalStay
from app.models.medical_workflow import HospitalMedicalReport
from app.models.sinistre import Sinistre
from app.models.souscription import Souscription
from app.models.user import User

_SEQ = {"n": 0}


def _login(client, username, password):
    response = client.post(
        "/api/v1/auth/login",
        data={"username": username, "password": password},
    )
    assert response.status_code == status.HTTP_200_OK, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _make_stay(db, test_user, test_product, test_hospital, report_statut, escalated=False):
    _SEQ["n"] += 1
    seq = _SEQ["n"]
    product = test_product(db, code=f"NVC-{seq}", cout=Decimal("100.00"))
    subscription = Souscription(
        user_id=test_user.id,
        produit_assurance_id=product.id,
        numero_souscription=f"91{seq:04d}-10-011-001-2026",
        prix_applique=product.cout,
        date_debut=datetime.utcnow(),
        statut=StatutSouscription.ACTIVE,
    )
    db.add(subscription)
    db.flush()
    alerte = Alerte(
        user_id=test_user.id,
        souscription_id=subscription.id,
        numero_alerte=f"ALT-NVC-{seq}",
        latitude=Decimal("48.8566"),
        longitude=Decimal("2.3522"),
        statut="en_cours",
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
    db.flush()
    stay = HospitalStay(
        sinistre_id=sinistre.id,
        hospital_id=test_hospital.id,
        status="active",
        report_status="submitted",
        started_at=datetime.utcnow(),
    )
    db.add(stay)
    db.flush()
    report = HospitalMedicalReport(
        stay_id=stay.id,
        report_type="etape",
        statut=report_statut,
        escalated=escalated,
        created_at=datetime.utcnow(),
    )
    db.add(report)
    db.commit()
    return report


def _make_am_user(db, suffix):
    """Affaires médicales avec accès backoffice (nav-counts exige un profil
    MHC interne — medical_reviewer n'en fait pas partie)."""
    user = User(
        email=f"am-{suffix}@example.com",
        username=f"am_{suffix}",
        hashed_password=get_password_hash(f"{suffix}pass"),
        full_name=f"AM {suffix}",
        role=Role.AGENT_MEDICAL_MHC,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _nav_count(client, headers):
    response = client.get("/api/v1/admin/statistics/nav-counts", headers=headers)
    assert response.status_code == status.HTTP_200_OK, response.text
    return response.json()["validations_medicales"]


class TestNavCountsValidationsMedicales:
    def test_level2_report_invisible_to_mc(
        self, client, db, test_user, test_product, test_hospital,
        test_doctor, medecin_referent_headers,
    ):
        """Un rapport 'validee_mc' (niveau 2) ne doit pas compter pour le MC :
        c'est lui qui produisait « badge 1 sur page vide »."""
        _make_stay(db, test_user, test_product, test_hospital, "validee_mc")
        _make_am_user(db, "l2")

        mc_headers = medecin_referent_headers
        am_headers = _login(client, "am_l2", "l2pass")

        assert _nav_count(client, mc_headers) == 0
        assert _nav_count(client, am_headers) == 1

    def test_soumis_counts_for_mc_not_am(
        self, client, db, test_user, test_product, test_hospital,
        test_doctor, medecin_referent_headers,
    ):
        """Un rapport 'soumis' non escaladé appartient au niveau 1 : visible
        par le MC, pas encore par les affaires médicales."""
        _make_stay(db, test_user, test_product, test_hospital, "soumis")
        _make_am_user(db, "l1")

        assert _nav_count(client, medecin_referent_headers) == 1
        am_headers = _login(client, "am_l1", "l1pass")
        assert _nav_count(client, am_headers) == 0

    def test_escalated_soumis_counts_for_am(
        self, client, db, test_user, test_product, test_hospital,
        test_doctor, medecin_referent_headers,
    ):
        """Un rapport 'soumis' escaladé remonte au niveau 2 : visible par
        les deux profils."""
        _make_stay(db, test_user, test_product, test_hospital, "soumis", escalated=True)
        _make_am_user(db, "esc")

        assert _nav_count(client, medecin_referent_headers) == 1
        am_headers = _login(client, "am_esc", "escpass")
        assert _nav_count(client, am_headers) == 1

    def test_unrelated_role_counts_zero(
        self, client, db, test_user, test_product, test_hospital,
        test_doctor,
    ):
        """Un profil sans niveau de validation ne voit aucun badge, même
        avec des rapports en attente."""
        _make_stay(db, test_user, test_product, test_hospital, "validee_mc")
        outsider = User(
            email="sos-nvc@example.com",
            username="sos_nvc",
            hashed_password=get_password_hash("sospass"),
            full_name="SOS",
            role=Role.SOS_OPERATOR,
            is_active=True,
        )
        db.add(outsider)
        db.commit()
        headers = _login(client, "sos_nvc", "sospass")
        response = client.get("/api/v1/admin/statistics/nav-counts", headers=headers)
        if response.status_code == status.HTTP_200_OK:
            assert response.json()["validations_medicales"] == 0
