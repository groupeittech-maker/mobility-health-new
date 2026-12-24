from decimal import Decimal
from datetime import datetime, timedelta

from fastapi import status

from app.core.enums import Role
from app.core.security import get_password_hash
from app.models.alerte import Alerte
from app.models.invoice import Invoice
from app.models.mhc_care_document import MhcCareDocument
from app.models.notification import Notification
from app.models.sinistre import Sinistre
from app.models.user import User
from app.services.mhc_care_document_service import invalidate_bpcu_for_reorientation
from app.services.sinistre_workflow_service import ensure_workflow_steps


def _create_sinistre(db, test_user, test_hospital):
    alerte = Alerte(
        user_id=test_user.id,
        souscription_id=None,
        numero_alerte="ALERT-TEST-ORIENTATION",
        latitude=Decimal("5.0"),
        longitude=Decimal("-3.0"),
        description="Test orientation",
        priorite="urgente",
        statut="en_cours",
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.add(alerte)
    db.commit()
    db.refresh(alerte)

    sinistre = Sinistre(
        alerte_id=alerte.id,
        souscription_id=None,
        hospital_id=test_hospital.id,
        numero_sinistre="SIN-TEST-ORIENTATION",
        statut="en_cours",
        description="Sinistre pour test de séjour",
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.add(sinistre)
    db.commit()
    db.refresh(sinistre)

    # Conditions d'émission de facture (étape 8) : bon 111 effectif + soins
    # terminés (bulletin de sortie).
    from app.services.mhc_care_document_service import issue_care_document

    sinistre.decision_mc = "accord"
    issue_care_document(db, sinistre, "bpcu", None, alerte=alerte, enforce_roles=False)
    db.flush()
    issue_care_document(
        db,
        sinistre,
        "bs",
        None,
        payload={"mode_sortie": "guerison", "resume_rapport": "Évolution favorable, sortie autorisée"},
        alerte=alerte,
        enforce_roles=False,
    )
    db.commit()
    db.refresh(sinistre)
    return alerte, sinistre


def _validated_stay(
    client,
    sinistre,
    hospital_doctor,
    reception_headers,
    hospital_doctor_headers,
    hospital_referent_headers,
):
    stay = client.post(
        f"/api/v1/hospital-sinistres/sinistres/{sinistre.id}/stays",
        json={"doctor_id": hospital_doctor.id},
        headers=reception_headers,
    )
    assert stay.status_code == status.HTTP_201_CREATED
    stay_id = stay.json()["id"]
    report = client.put(
        f"/api/v1/hospital-sinistres/hospital-stays/{stay_id}/report",
        json={
            "motif_consultation": "Traumatisme",
            "duree_sejour_heures": 48,
            "actes_effectues": ["Consultation médicale"],
            "examens_effectues": [],
            "terminer_sejour": True,
        },
        headers=hospital_doctor_headers,
    )
    assert report.status_code == status.HTTP_200_OK
    validation = client.post(
        f"/api/v1/hospital-sinistres/hospital-stays/{stay_id}/validation",
        json={"approve": True},
        headers=hospital_referent_headers,
    )
    assert validation.status_code == status.HTTP_200_OK
    return stay_id


def _bpcu(db, sinistre):
    return (
        db.query(MhcCareDocument)
        .filter(
            MhcCareDocument.sinistre_id == sinistre.id,
            MhcCareDocument.document_type == "bpcu",
        )
        .one()
    )


class TestInvoiceAfterBpcuExpiry:
    def test_invoice_allowed_after_bpcu_24h_validity(
        self,
        client,
        db,
        test_user,
        test_hospital,
        reception_headers,
        hospital_doctor,
        hospital_doctor_headers,
        hospital_referent_headers,
        hospital_accountant_headers,
    ):
        """Le 111 vaut 24 h : la facture, émise après la sortie, doit rester possible."""
        _, sinistre = _create_sinistre(db, test_user, test_hospital)
        stay_id = _validated_stay(
            client, sinistre, hospital_doctor,
            reception_headers, hospital_doctor_headers, hospital_referent_headers,
        )
        bpcu = _bpcu(db, sinistre)
        bpcu.valid_until = datetime.utcnow() - timedelta(hours=1)
        db.commit()

        invoice = client.post(
            f"/api/v1/hospital-sinistres/hospital-stays/{stay_id}/invoice",
            json={"taux_tva": 0.18},
            headers=hospital_accountant_headers,
        )
        assert invoice.status_code == status.HTTP_200_OK, invoice.text
        assert invoice.json()["status"] == "invoiced"

    def test_invoice_refused_when_bpcu_invalidated_by_reorientation(
        self,
        client,
        db,
        test_user,
        test_hospital,
        reception_headers,
        hospital_doctor,
        hospital_doctor_headers,
        hospital_referent_headers,
        hospital_accountant_headers,
    ):
        """Un 111 émis pour l'ancienne clinique (réorientation) ne couvre pas la facture."""
        _, sinistre = _create_sinistre(db, test_user, test_hospital)
        stay_id = _validated_stay(
            client, sinistre, hospital_doctor,
            reception_headers, hospital_doctor_headers, hospital_referent_headers,
        )
        invalidate_bpcu_for_reorientation(_bpcu(db, sinistre))
        db.commit()

        invoice = client.post(
            f"/api/v1/hospital-sinistres/hospital-stays/{stay_id}/invoice",
            json={"taux_tva": 0.18},
            headers=hospital_accountant_headers,
        )
        assert invoice.status_code == status.HTTP_400_BAD_REQUEST
        assert "111" in invoice.json()["detail"]


class TestInvoiceValidationNotifications:
    def test_medical_affairs_notified_after_medecin_conseil_validation(
        self,
        client,
        db,
        test_user,
        test_hospital,
        reception_headers,
        hospital_doctor,
        hospital_doctor_headers,
        hospital_referent_headers,
        hospital_accountant_headers,
    ):
        """La 2e validation revient aux affaires médicales : ce sont elles qu'on notifie."""
        agent = User(
            email="agentmed@example.com",
            username="agentmed",
            hashed_password=get_password_hash("agentmedpass"),
            full_name="Agent médical",
            role=Role.AGENT_MEDICAL_MHC,
            is_active=True,
        )
        db.add(agent)
        db.commit()
        _, sinistre = _create_sinistre(db, test_user, test_hospital)
        stay_id = _validated_stay(
            client, sinistre, hospital_doctor,
            reception_headers, hospital_doctor_headers, hospital_referent_headers,
        )
        invoice = client.post(
            f"/api/v1/hospital-sinistres/hospital-stays/{stay_id}/invoice",
            json={"taux_tva": 0.18},
            headers=hospital_accountant_headers,
        )
        invoice_id = invoice.json()["invoice"]["id"]
        validation = client.post(
            f"/api/v1/invoices/{invoice_id}/validate_medical",
            json={"approve": True},
            headers=hospital_referent_headers,
        )
        assert validation.status_code == status.HTTP_200_OK

        notified = (
            db.query(Notification)
            .filter(
                Notification.user_id == agent.id,
                Notification.lien_relation_type == "invoice",
                Notification.lien_relation_id == invoice_id,
            )
            .count()
        )
        assert notified == 1


class TestWorkflowFrise:
    def test_stay_report_step_follows_report_validation(
        self,
        client,
        db,
        test_user,
        test_hospital,
        reception_headers,
        hospital_doctor,
        hospital_doctor_headers,
        hospital_referent_headers,
    ):
        alerte, sinistre = _create_sinistre(db, test_user, test_hospital)

        def step_status(key):
            db.expire_all()
            fresh = db.query(Sinistre).filter(Sinistre.id == sinistre.id).one()
            steps, _ = ensure_workflow_steps(db, fresh, fresh.alerte)
            db.commit()
            return {s.step_key: s.statut for s in steps}[key]

        assert step_status("rapport_sejour_valide") == "pending"
        _validated_stay(
            client, sinistre, hospital_doctor,
            reception_headers, hospital_doctor_headers, hospital_referent_headers,
        )
        assert step_status("rapport_sejour_valide") == "completed"
        assert step_status("facture_emise") == "in_progress"


class TestHospitalStayFlow:
    def test_reception_can_create_stay(
        self,
        client,
        db,
        test_user,
        test_hospital,
        reception_headers,
        hospital_doctor,
    ):
        _, sinistre = _create_sinistre(db, test_user, test_hospital)

        stay_response = client.post(
            f"/api/v1/hospital-sinistres/sinistres/{sinistre.id}/stays",
            json={
                "doctor_id": hospital_doctor.id,
                "orientation_notes": "Patient attendu aux urgences",
            },
            headers=reception_headers,
        )
        assert stay_response.status_code == status.HTTP_201_CREATED
        stay_data = stay_response.json()
        assert stay_data["doctor_id"] == hospital_doctor.id
        assert stay_data["status"] == "in_progress"

    def test_doctor_can_submit_stay_report(
        self,
        client,
        db,
        test_user,
        test_hospital,
        reception_headers,
        hospital_doctor,
        hospital_doctor_headers,
    ):
        _, sinistre = _create_sinistre(db, test_user, test_hospital)

        stay = client.post(
            f"/api/v1/hospital-sinistres/sinistres/{sinistre.id}/stays",
            json={"doctor_id": hospital_doctor.id},
            headers=reception_headers,
        )
        assert stay.status_code == status.HTTP_201_CREATED
        stay_id = stay.json()["id"]

        report_payload = {
            "motif_consultation": "Traumatisme",
            "motif_hospitalisation": "Surveillance",
            "duree_sejour_heures": 6,
            "actes_effectues": ["Consultation médicale"],
            "examens_effectues": ["Analyse sanguine"],
            "resume": "Patient stabilisé",
            "observations": "Retour à domicile envisageable",
            "terminer_sejour": True,
        }
        report_response = client.put(
            f"/api/v1/hospital-sinistres/hospital-stays/{stay_id}/report",
            json=report_payload,
            headers=hospital_doctor_headers,
        )
        assert report_response.status_code == status.HTTP_200_OK
        report_data = report_response.json()
        assert report_data["status"] == "awaiting_validation"
        assert report_data["report_status"] == "submitted"
        assert report_data["report_actes"] == ["Consultation médicale"]
        assert report_data["report_examens"] == ["Analyse sanguine"]

    def test_closure_report_requires_exit_mode_and_issues_bulletin(
        self,
        client,
        db,
        test_user,
        test_hospital,
        reception_headers,
        hospital_doctor,
        hospital_doctor_headers,
        hospital_referent_headers,
    ):
        """La clôture du séjour exige le mode de sortie et le résumé ; le
        bulletin de sortie (114) n'est émis qu'à la validation du rapport par
        le médecin-conseil (référentiel « ! »)."""
        alerte, sinistre = _create_sinistre(db, test_user, test_hospital)
        # Retirer le bulletin pré-émis par la fixture : ce test couvre la
        # première émission, intégrée à la transmission du rapport.
        for doc in db.query(MhcCareDocument).filter(
            MhcCareDocument.sinistre_id == sinistre.id,
            MhcCareDocument.document_type == "bs",
        ).all():
            db.delete(doc)
        db.commit()

        stay = client.post(
            f"/api/v1/hospital-sinistres/sinistres/{sinistre.id}/stays",
            json={"doctor_id": hospital_doctor.id},
            headers=reception_headers,
        )
        assert stay.status_code == status.HTTP_201_CREATED
        stay_id = stay.json()["id"]

        payload = {
            "motif_consultation": "Traumatisme",
            "duree_sejour_heures": 24,
            "actes_effectues": ["Consultation médicale"],
            "examens_effectues": [],
            "terminer_sejour": True,
        }

        # Sans mode de sortie : refus net avant toute transmission.
        refused = client.put(
            f"/api/v1/hospital-sinistres/hospital-stays/{stay_id}/report",
            json=payload,
            headers=hospital_doctor_headers,
        )
        assert refused.status_code == status.HTTP_400_BAD_REQUEST
        assert "mode de sortie" in refused.json()["detail"].lower()
        assert db.query(MhcCareDocument).filter(
            MhcCareDocument.sinistre_id == sinistre.id,
            MhcCareDocument.document_type == "bs",
        ).count() == 0

        # Avec mode de sortie et résumé : rapport transmis, séjour clos — mais
        # le bulletin n'est pas encore émis : il attend la validation du rapport
        # par le médecin-conseil (référentiel « ! »).
        payload["mode_sortie"] = "guerison"
        payload["resume"] = "Évolution favorable, sortie autorisée"
        accepted = client.put(
            f"/api/v1/hospital-sinistres/hospital-stays/{stay_id}/report",
            json=payload,
            headers=hospital_doctor_headers,
        )
        assert accepted.status_code == status.HTTP_200_OK
        data = accepted.json()
        assert data["status"] == "awaiting_validation"
        assert data["ended_at"] is not None
        assert db.query(MhcCareDocument).filter(
            MhcCareDocument.sinistre_id == sinistre.id,
            MhcCareDocument.document_type == "bs",
        ).count() == 0

        # Validation par le médecin-conseil → bulletin émis.
        validation = client.post(
            f"/api/v1/hospital-sinistres/hospital-stays/{stay_id}/validation",
            json={"approve": True},
            headers=hospital_referent_headers,
        )
        assert validation.status_code == status.HTTP_200_OK

        bulletins = db.query(MhcCareDocument).filter(
            MhcCareDocument.sinistre_id == sinistre.id,
            MhcCareDocument.document_type == "bs",
        ).all()
        assert len(bulletins) == 1
        assert bulletins[0].statut == "emi"
        assert bulletins[0].payload["mode_sortie"] == "guerison"
        assert bulletins[0].payload["resume_rapport"] == "Évolution favorable, sortie autorisée"

    def test_referent_validation_and_invoice_flow(
        self,
        client,
        db,
        test_user,
        test_hospital,
        reception_headers,
        hospital_doctor,
        hospital_doctor_headers,
        hospital_referent_headers,
        hospital_accountant_headers,
        sos_operator_headers,
    ):
        _, sinistre = _create_sinistre(db, test_user, test_hospital)
        stay = client.post(
            f"/api/v1/hospital-sinistres/sinistres/{sinistre.id}/stays",
            json={"doctor_id": hospital_doctor.id},
            headers=reception_headers,
        )
        stay_id = stay.json()["id"]

        report_response = client.put(
            f"/api/v1/hospital-sinistres/hospital-stays/{stay_id}/report",
            json={
                "motif_consultation": "Traumatisme",
                "motif_hospitalisation": "Surveillance",
                "duree_sejour_heures": 6,
                "actes_effectues": ["Consultation médicale"],
                "examens_effectues": ["Analyse sanguine"],
                "resume": "Patient stabilisé",
                "observations": "RAS",
                "terminer_sejour": True,
            },
            headers=hospital_doctor_headers,
        )
        assert report_response.status_code == status.HTTP_200_OK
        assert report_response.json()["status"] == "awaiting_validation"

        validation = client.post(
            f"/api/v1/hospital-sinistres/hospital-stays/{stay_id}/validation",
            json={"approve": True, "notes": "Prise en charge validée"},
            headers=hospital_referent_headers,
        )
        assert validation.status_code == status.HTTP_200_OK
        assert validation.json()["status"] == "validated"
        assert validation.json()["report_status"] == "approved"

        invoice = client.post(
            f"/api/v1/hospital-sinistres/hospital-stays/{stay_id}/invoice",
            json={"taux_tva": 0.18},
            headers=hospital_accountant_headers,
        )
        assert invoice.status_code == status.HTTP_200_OK
        invoice_data = invoice.json()
        assert invoice_data["status"] == "invoiced"
        assert invoice_data["invoice"] is not None
        invoice_id = invoice_data["invoice"]["id"]

        medical_validation = client.post(
            f"/api/v1/invoices/{invoice_id}/validate_medical",
            json={"approve": True, "notes": "Facture conforme"},
            headers=hospital_referent_headers,
        )
        assert medical_validation.status_code == status.HTTP_200_OK
        medical_payload = medical_validation.json()
        assert medical_payload["statut"] == "pending_sinistre"
        assert medical_payload["validation_medicale"] == "approved"

        invoice_list = client.get(
            "/api/v1/invoices?stage=sinistre",
            headers=sos_operator_headers,
        )
        assert invoice_list.status_code == status.HTTP_200_OK
        invoice_list_data = invoice_list.json()
        assert any(item["id"] == invoice_id for item in invoice_list_data)

        history_response = client.get(
            f"/api/v1/invoices/{invoice_id}/history",
            headers=hospital_referent_headers,
        )
        assert history_response.status_code == status.HTTP_200_OK
        history_entries = history_response.json()
        assert len(history_entries) >= 2
        actions = [entry["action"] for entry in history_entries]
        assert "invoice_created" in actions
        assert any(action.startswith("medical_validation") for action in actions)

    def test_accountant_can_submit_custom_invoice_lines(
        self,
        client,
        db,
        test_user,
        test_hospital,
        reception_headers,
        hospital_doctor,
        hospital_doctor_headers,
        hospital_referent_headers,
        hospital_accountant_headers,
    ):
        _, sinistre = _create_sinistre(db, test_user, test_hospital)
        stay = client.post(
            f"/api/v1/hospital-sinistres/sinistres/{sinistre.id}/stays",
            json={"doctor_id": hospital_doctor.id},
            headers=reception_headers,
        )
        stay_id = stay.json()["id"]

        report_response = client.put(
            f"/api/v1/hospital-sinistres/hospital-stays/{stay_id}/report",
            json={
                "motif_consultation": "Observation",
                "motif_hospitalisation": "Traumatisme",
                "duree_sejour_heures": 4,
                "actes_effectues": ["Consultation médicale"],
                "examens_effectues": [],
                "terminer_sejour": True,
            },
            headers=hospital_doctor_headers,
        )
        assert report_response.status_code == status.HTTP_200_OK

        validation = client.post(
            f"/api/v1/hospital-sinistres/hospital-stays/{stay_id}/validation",
            json={"approve": True, "notes": "RAS"},
            headers=hospital_referent_headers,
        )
        assert validation.status_code == status.HTTP_200_OK

        custom_lines = [
            {"libelle": "Acte spécial", "quantite": 2, "prix_unitaire": 10000},
            {"libelle": "Analyse complémentaire", "quantite": 1, "prix_unitaire": 5000},
        ]
        invoice_response = client.post(
            f"/api/v1/hospital-sinistres/hospital-stays/{stay_id}/invoice",
            json={
                "taux_tva": 0.2,
                "notes": "Facturation manuelle",
                "lines": custom_lines,
            },
            headers=hospital_accountant_headers,
        )
        assert invoice_response.status_code == status.HTTP_200_OK
        invoice_payload = invoice_response.json()
        assert invoice_payload["status"] == "invoiced"
        assert invoice_payload["invoice"] is not None
        invoice_summary = invoice_payload["invoice"]
        invoice_id = invoice_summary["id"]
        montant_ttc = Decimal(str(invoice_summary["montant_ttc"]))
        assert montant_ttc == Decimal("30000")

        db.expire_all()
        db_invoice = db.query(Invoice).filter(Invoice.id == invoice_id).first()
        assert db_invoice is not None
        assert len(db_invoice.items) == len(custom_lines)
        labels = {item.libelle for item in db_invoice.items}
        assert {"Acte spécial", "Analyse complémentaire"}.issubset(labels)
        assert any(item.quantite == 2 for item in db_invoice.items)

