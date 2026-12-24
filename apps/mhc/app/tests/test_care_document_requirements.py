"""Référentiel « ! » — exigences d'émission des bons de prise en charge :

- A3/A8 : motif obligatoire (BH/BPH) et résumé du rapport final (BS) — jamais
  une case vide à l'émission.
- A9 : les documents de fin de parcours (BS, rapatriements, décès) restent
  indisponibles tant que le rapport de séjour n'est pas validé par le
  médecin-conseil.
- A6 : chaque demande de validation arrive dans « Notifications » du groupe
  validateur concerné, puis du suivant après chaque validation.
"""
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from app.core.enums import Role, StatutSouscription
from app.models.alerte import Alerte
from app.models.hospital_stay import HospitalStay
from app.models.mhc_care_document import MhcCareDocument
from app.models.notification import Notification
from app.models.sinistre import Sinistre
from app.models.souscription import Souscription
from app.services.mhc_care_document_service import (
    allowed_next_actions,
    issue_care_document,
    issue_decision_documents,
    validate_care_document,
)
from app.services.mhc_reference_service import allocate_sinistre_number

_SEQ = {"n": 0}


def _open_sinistre(db, test_user, test_product, test_hospital):
    _SEQ["n"] += 1
    seq = _SEQ["n"]
    product = test_product(db, code=f"MHC-REQ-{seq}", cout=Decimal("100.00"))
    subscription = Souscription(
        user_id=test_user.id,
        produit_assurance_id=product.id,
        numero_souscription=f"91{seq:04d}-10-011-001-2026",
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
        numero_alerte=f"ALT-REQ-{seq}",
        latitude=Decimal("48.8566"),
        longitude=Decimal("2.3522"),
        description="Urgence test exigences",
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
    db.refresh(sinistre)
    sinistre.souscription = subscription
    sinistre.hospital = test_hospital
    sinistre.alerte = alerte
    return sinistre, alerte, subscription


def _grant_accord(db, sinistre, doctor):
    docs = issue_decision_documents(db, sinistre, approve=True, actor=doctor, alerte=sinistre.alerte)
    db.flush()
    return docs


def _make_stay(db, sinistre, patient_id, report_status="submitted"):
    stay = HospitalStay(
        sinistre_id=sinistre.id,
        hospital_id=sinistre.hospital_id,
        patient_id=patient_id,
        status="in_progress",
        report_status=report_status,
        report_resume="Rapport de séjour complet",
        report_motif_consultation="Douleur abdominale",
        started_at=datetime.utcnow(),
    )
    db.add(stay)
    db.flush()
    db.refresh(sinistre)
    return stay


def _notifications_for(db, user, doc_numero=None):
    q = db.query(Notification).filter(
        Notification.user_id == user.id,
        Notification.type_notification == "care_document_validation",
    )
    return q.all()


class TestRequiredFieldsAtEmission:
    """A3/A8 : pas d'émission avec une case vide sur les champs obligatoires."""

    def test_bh_requires_motif(self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist):
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        # Sans description d'alerte ni séjour : aucune source de motif.
        alerte.description = None
        _grant_accord(db, sinistre, test_doctor)
        with pytest.raises(ValueError, match="motif"):
            issue_care_document(db, sinistre, "bh", test_receptionist, payload={"diagnostic": "X"}, alerte=alerte)

    def test_bh_with_motif_succeeds(self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist):
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        _grant_accord(db, sinistre, test_doctor)
        bh = issue_care_document(
            db, sinistre, "bh", test_receptionist,
            payload={"motif_medical": "Fièvre persistante"}, alerte=alerte,
        )
        assert bh[0].payload["motif_medical"] == "Fièvre persistante"

    def test_bh_motif_filled_from_stay_report(self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist):
        """Le motif peut venir du rapport de séjour (enrichissement), pas
        forcément de la saisie."""
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        _grant_accord(db, sinistre, test_doctor)
        _make_stay(db, sinistre, test_user.id)
        bh = issue_care_document(
            db, sinistre, "bh", test_receptionist,
            payload={"admission_prevue": "2026-10-01T09:00"}, alerte=alerte,
        )
        assert bh[0].payload["motif_medical"] == "Douleur abdominale"

    def test_bph_accepts_motif_prolongation(self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist, test_medical_reviewer):
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        _grant_accord(db, sinistre, test_doctor)
        bh = issue_care_document(
            db, sinistre, "bh", test_receptionist,
            payload={"motif_medical": "Fièvre"}, alerte=alerte,
        )
        validate_care_document(db, sinistre, bh[0], test_doctor, approve=True, alerte=alerte)
        validate_care_document(db, sinistre, bh[0], test_medical_reviewer, approve=True, alerte=alerte)
        db.flush()
        bph = issue_care_document(
            db, sinistre, "bph", test_receptionist,
            payload={"motif_prolongation": "Surveillance 48h"}, alerte=alerte,
        )
        assert bph[0].document_type == "bph"

    def test_bs_requires_resume_rapport(self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist):
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        _grant_accord(db, sinistre, test_doctor)
        with pytest.raises(ValueError, match="résumé"):
            issue_care_document(
                db, sinistre, "bs", test_receptionist,
                payload={"mode_sortie": "guerison"}, alerte=alerte,
            )

    def test_bs_resume_may_come_from_stay(self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist):
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        _grant_accord(db, sinistre, test_doctor)
        _make_stay(db, sinistre, test_user.id, report_status="approved")
        bs = issue_care_document(
            db, sinistre, "bs", test_receptionist,
            payload={"mode_sortie": "guerison"}, alerte=alerte,
        )
        assert bs[0].payload["resume_rapport"] == "Rapport de séjour complet"


class TestExitDocumentsGatedOnValidatedReport:
    """A9 : sortie / rapatriement / décès impossibles tant que le rapport de
    séjour n'est pas validé par le médecin-conseil."""

    def test_bs_blocked_until_report_approved(self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist):
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        _grant_accord(db, sinistre, test_doctor)
        stay = _make_stay(db, sinistre, test_user.id, report_status="submitted")

        assert "bs" not in allowed_next_actions(sinistre)
        with pytest.raises(ValueError):
            issue_care_document(
                db, sinistre, "bs", test_receptionist,
                payload={"mode_sortie": "guerison", "resume_rapport": "OK"}, alerte=alerte,
            )

        stay.report_status = "approved"
        db.flush()
        assert "bs" in allowed_next_actions(sinistre)

    def test_brf_blocked_until_report_approved(self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist):
        from app.models.sinistre_attachment import SinistreAttachment

        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        _grant_accord(db, sinistre, test_doctor)
        # Certificat de décès (118) joint — requis avant le BRF.
        att = SinistreAttachment(
            sinistre_id=sinistre.id,
            attachment_type="certificat_deces",
            bucket_name="test",
            object_name=f"certificat_{sinistre.id}.pdf",
            file_name="certificat.pdf",
            uploaded_by_id=test_doctor.id,
        )
        db.add(att)
        db.flush()
        sinistre.attachments.append(att)
        stay = _make_stay(db, sinistre, test_user.id, report_status="draft")

        assert "brf" not in allowed_next_actions(sinistre)
        stay.report_status = "approved"
        db.flush()
        assert "brf" in allowed_next_actions(sinistre)

    def test_no_stay_no_gate(self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist):
        """Consultation simple sans séjour : la sortie n'est pas bloquée."""
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        _grant_accord(db, sinistre, test_doctor)
        assert "bs" in allowed_next_actions(sinistre)


class TestValidationNotifications:
    """A6 : la demande de validation arrive dans « Notifications » du groupe
    concerné, puis du suivant après chaque validation."""

    def test_emission_notifies_first_validator_group(
        self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist
    ):
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        _grant_accord(db, sinistre, test_doctor)
        bh = issue_care_document(
            db, sinistre, "bh", test_receptionist,
            payload={"motif_medical": "Fièvre"}, alerte=alerte,
        )
        db.flush()
        notifs = _notifications_for(db, test_doctor)
        assert len(notifs) == 1
        assert "hospitalisation" in notifs[0].titre.lower() or "Bon" in notifs[0].titre
        assert "médecin-conseil" in notifs[0].message.lower()
        assert notifs[0].lien_relation_type == "sinistre"
        assert notifs[0].lien_relation_id == sinistre.id

    def test_next_group_notified_after_validation(
        self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist, test_medical_reviewer
    ):
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        _grant_accord(db, sinistre, test_doctor)
        bh = issue_care_document(
            db, sinistre, "bh", test_receptionist,
            payload={"motif_medical": "Fièvre"}, alerte=alerte,
        )
        db.flush()
        # Pôle médical pas encore notifié
        assert _notifications_for(db, test_medical_reviewer) == []
        # Validation médecin-conseil → relais au pôle médical MHC
        validate_care_document(db, sinistre, bh[0], test_doctor, approve=True, alerte=alerte)
        db.flush()
        notifs = _notifications_for(db, test_medical_reviewer)
        assert len(notifs) == 1
        assert "Pôle médical MHC" in notifs[0].message
        # Validation finale → plus de nouvelle demande
        validate_care_document(db, sinistre, bh[0], test_medical_reviewer, approve=True, alerte=alerte)
        db.flush()
        assert len(_notifications_for(db, test_medical_reviewer)) == 1

    def test_no_notification_for_validation_free_document(
        self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist
    ):
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        _grant_accord(db, sinistre, test_doctor)
        issue_care_document(
            db, sinistre, "bs", test_receptionist,
            payload={"mode_sortie": "guerison", "resume_rapport": "OK"}, alerte=alerte,
        )
        db.flush()
        assert _notifications_for(db, test_doctor) == []


class TestPdfSignatures:
    """A4 : les PDF affichent l'émetteur et les validateurs réels.
    A5 : aucune case vide — « — » quand la donnée manque."""

    def test_display_never_empty(self):
        from app.services.mhc_care_document_pdf import _display

        assert _display(None) == "—"
        assert _display("") == "—"
        assert _display([]) == "—"
        assert _display("OK") == "OK"

    def test_signatory_entries_issuer_and_validators(
        self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist, test_medical_reviewer
    ):
        from app.services.mhc_care_document_pdf import _signatory_entries

        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        _grant_accord(db, sinistre, test_doctor)
        bh = issue_care_document(
            db, sinistre, "bh", test_receptionist,
            payload={"motif_medical": "Fièvre"}, alerte=alerte,
        )[0]
        db.refresh(bh)

        entries = _signatory_entries(bh)
        # Émetteur réel : nom + fonction + date
        assert entries[0][0] == "ÉMIS PAR"
        assert entries[0][1] == "Reception User"
        assert "Agent d'accueil" in entries[0][2]
        # Validateurs requis, dans l'ordre, encore en attente
        assert entries[1][0].startswith("VALIDÉ PAR")
        assert "MÉDECIN-CONSEIL" in entries[1][0]
        assert entries[1][1] == ""
        assert entries[1][2] == "En attente de validation"
        assert "PÔLE MÉDICAL" in entries[2][0]

        # Validation médecin-conseil → son nom apparaît
        validate_care_document(db, sinistre, bh, test_doctor, approve=True, alerte=alerte)
        db.flush()
        db.refresh(bh)
        entries = _signatory_entries(bh)
        assert entries[1][1] == "Doctor User"
        assert "le " in entries[1][2]
        assert entries[2][2] == "En attente de validation"

        # Validation pôle médical → tout est signé
        validate_care_document(db, sinistre, bh, test_medical_reviewer, approve=True, alerte=alerte)
        db.flush()
        db.refresh(bh)
        entries = _signatory_entries(bh)
        assert entries[2][1] == "Pôle Médical MHC"
        assert all(e[1] for e in entries)

    def test_pdf_builds_with_real_signatures(
        self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist
    ):
        from app.services.mhc_care_document_pdf import build_care_document_pdf

        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        _grant_accord(db, sinistre, test_doctor)
        bh = issue_care_document(
            db, sinistre, "bh", test_receptionist,
            payload={"motif_medical": "Fièvre"}, alerte=alerte,
        )[0]
        pdf = build_care_document_pdf(bh)
        assert pdf[:4] == b"%PDF"
        assert len(pdf) > 500
