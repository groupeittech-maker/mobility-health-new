"""B4 — vue bénéficiaire : documents d'assistance, PDF propriétaire, libellé « Clôturée »."""
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from fastapi import status

from app.core.enums import Role, StatutSouscription
from app.core.security import get_password_hash
from app.models.alerte import Alerte
from app.models.sinistre import Sinistre
from app.models.souscription import Souscription
from app.models.user import User
from app.services.mhc_care_document_service import issue_care_document
from app.tests.test_mhc_care_documents import _open_sinistre, _grant_accord


@pytest.fixture
def other_user(db):
    user = User(
        email="other@example.com",
        username="otheruser",
        hashed_password=get_password_hash("otherpassword123"),
        full_name="Other User",
        role=Role.USER,
        is_active=True,
        email_verified=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@pytest.fixture
def other_headers(client, other_user):
    response = client.post(
        "/api/v1/auth/login",
        data={"username": other_user.username, "password": "otherpassword123"},
    )
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _bpcu(db, sinistre, doctor):
    """Émet le BPCU via l'accord du médecin-conseil (étape 2a)."""
    if not sinistre.numero_sinistre:
        from app.services.mhc_reference_service import allocate_sinistre_number
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
    return _grant_accord(db, sinistre, doctor)


class TestSouscriptionDocuments:
    def test_owner_lists_documents(self, client, db, auth_headers, test_user, test_doctor, test_product, test_hospital):
        sinistre, _, subscription = _open_sinistre(db, test_user, test_product, test_hospital)
        _bpcu(db, sinistre, test_doctor)
        r = client.get(f"/api/v1/mhc/souscriptions/{subscription.id}/documents", headers=auth_headers)
        assert r.status_code == status.HTTP_200_OK
        docs = r.json()["documents"]
        assert len(docs) == 1
        assert docs[0]["document_type"] == "bpcu"
        assert docs[0]["sinistre_id"] == sinistre.id
        assert docs[0]["titre"]

    def test_stranger_forbidden(self, client, db, other_headers, other_user, test_user, test_product, test_hospital):
        sinistre, _, subscription = _open_sinistre(db, test_user, test_product, test_hospital)
        r = client.get(f"/api/v1/mhc/souscriptions/{subscription.id}/documents", headers=other_headers)
        assert r.status_code == status.HTTP_403_FORBIDDEN

    def test_unknown_souscription_404(self, client, auth_headers):
        r = client.get("/api/v1/mhc/souscriptions/999999/documents", headers=auth_headers)
        assert r.status_code == status.HTTP_404_NOT_FOUND

    def test_medical_role_can_list(self, client, db, test_user, medecin_referent_headers, test_product, test_hospital):
        sinistre, _, subscription = _open_sinistre(db, test_user, test_product, test_hospital)
        r = client.get(f"/api/v1/mhc/souscriptions/{subscription.id}/documents", headers=medecin_referent_headers)
        assert r.status_code == status.HTTP_200_OK


class TestOwnerPdfAccess:
    def test_owner_downloads_pdf(self, client, db, auth_headers, test_user, test_doctor, test_product, test_hospital):
        sinistre, _, subscription = _open_sinistre(db, test_user, test_product, test_hospital)
        doc = _bpcu(db, sinistre, test_doctor)
        r = client.get(f"/api/v1/mhc/care-documents/{doc.id}/pdf", headers=auth_headers)
        assert r.status_code == status.HTTP_200_OK
        assert r.headers["content-type"] == "application/pdf"
        assert r.content[:4] == b"%PDF"

    def test_stranger_pdf_forbidden(self, client, db, other_headers, other_user, test_user, test_doctor, test_product, test_hospital):
        sinistre, _, subscription = _open_sinistre(db, test_user, test_product, test_hospital)
        doc = _bpcu(db, sinistre, test_doctor)
        r = client.get(f"/api/v1/mhc/care-documents/{doc.id}/pdf", headers=other_headers)
        assert r.status_code == status.HTTP_403_FORBIDDEN

    def test_care_role_pdf_ok(self, client, db, medecin_referent_headers, test_user, test_doctor, test_product, test_hospital):
        sinistre, _, subscription = _open_sinistre(db, test_user, test_product, test_hospital)
        doc = _bpcu(db, sinistre, test_doctor)
        r = client.get(f"/api/v1/mhc/care-documents/{doc.id}/pdf", headers=medecin_referent_headers)
        assert r.status_code == status.HTTP_200_OK


class TestStatutLibelle:
    def _resiliee(self, db, test_user, product, seq):
        sub = Souscription(
            user_id=test_user.id,
            produit_assurance_id=product.id,
            numero_souscription=f"009{seq}-10-011-001-2026",
            prix_applique=Decimal("100"),
            date_debut=datetime.utcnow() - timedelta(days=30),
            date_fin=datetime.utcnow() - timedelta(days=1),
            statut=StatutSouscription.RESILIEE,
        )
        db.add(sub)
        db.flush()
        return sub

    def test_cloturee_when_sinistre_resolu(self, client, db, auth_headers, test_user, test_product, test_hospital):
        product = test_product(db, code="MHC-B4-CL", cout=Decimal("100"))
        sub = self._resiliee(db, test_user, product, 1)
        alerte = Alerte(
            user_id=test_user.id, souscription_id=sub.id, numero_alerte="ALT-B4-CL",
            statut="clos", priorite="haute",
        )
        db.add(alerte)
        db.flush()
        db.add(Sinistre(alerte_id=alerte.id, souscription_id=sub.id,
                        hospital_id=test_hospital.id, statut="resolu"))
        db.commit()

        r = client.get(f"/api/v1/subscriptions/{sub.id}", headers=auth_headers)
        assert r.status_code == status.HTTP_200_OK
        assert r.json()["statut"] == "resiliee"
        assert r.json()["statut_libelle"] == "Clôturée"

        rl = client.get("/api/v1/subscriptions/", headers=auth_headers)
        found = [s for s in rl.json() if s["id"] == sub.id]
        assert found and found[0]["statut_libelle"] == "Clôturée"

    def test_annulee_without_sinistre(self, client, db, auth_headers, test_user, test_product):
        product = test_product(db, code="MHC-B4-AN", cout=Decimal("100"))
        sub = self._resiliee(db, test_user, product, 2)
        db.commit()
        r = client.get(f"/api/v1/subscriptions/{sub.id}", headers=auth_headers)
        assert r.status_code == status.HTTP_200_OK
        assert r.json()["statut_libelle"] == "Annulée"
