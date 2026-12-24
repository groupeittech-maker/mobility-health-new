"""Parcours documentaire MHC : numéros, workflow des bons, PDF."""
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from fastapi import status

from app.core.mhc_nomenclature import (
    MhcOperationCode,
    format_attestation_number,
    format_avenant_annulation_number,
    format_bph_number,
    format_police_number,
    format_quittance_number,
    format_sinistre_number,
    parse_sinistre_order,
)
from app.core.mhc_tarif_reference import split_prime_nette
from app.core.enums import StatutSouscription
from app.models.alerte import Alerte
from app.models.souscription import Souscription
from app.models.sinistre import Sinistre
from app.services.mhc_care_document_pdf import build_care_document_pdf
from app.services.mhc_care_document_service import (
    CareDocumentPermissionError,
    allowed_next_actions,
    issue_care_document,
    validate_care_document,
)
from app.services.mhc_reference_service import allocate_police_number, allocate_sinistre_number


def _approve(db, sinistre, doc, *validators):
    """Fait approuver un document par une série de validateurs (double validation)."""
    for actor in validators:
        validate_care_document(db, sinistre, doc, actor, approve=True, alerte=sinistre.alerte)
    db.flush()


def _grant_accord(db, sinistre, doctor, payload=None):
    """Étape 2a : accord du médecin-conseil — le bon 111 est émis avec.

    Retourne le BPCU émis (utile aux tests qui enchaînent le parcours).
    """
    from app.services.mhc_care_document_service import issue_decision_documents

    created = issue_decision_documents(
        db, sinistre, approve=True, actor=doctor, payload=payload, alerte=sinistre.alerte
    )
    db.flush()
    return created[0] if created else None


def _attach_certificat(db, sinistre, user):
    """Joint le certificat de décès (118) au dossier — requis avant le BRF."""
    from app.models.sinistre_attachment import SinistreAttachment

    att = SinistreAttachment(
        sinistre_id=sinistre.id,
        attachment_type="certificat_deces",
        bucket_name="test",
        object_name=f"certificat_{sinistre.id}.pdf",
        file_name="certificat.pdf",
        uploaded_by_id=user.id if user else None,
    )
    db.add(att)
    db.flush()
    sinistre.attachments.append(att)
    return att


_SEQ = {"n": 0}


def _open_sinistre(db, test_user, test_product, test_hospital):
    _SEQ["n"] += 1
    seq = _SEQ["n"]
    product = test_product(db, code=f"MHC-DOC-PROD-{seq}", cout=Decimal("100.00"))
    subscription = Souscription(
        user_id=test_user.id,
        produit_assurance_id=product.id,
        numero_souscription=f"00{seq:04d}-10-011-001-2026",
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
        numero_alerte=f"ALT-MHC-DOC-{seq}",
        latitude=Decimal("48.8566"),
        longitude=Decimal("2.3522"),
        description="Urgence test MHC",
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


class TestMhcNomenclature:
    def test_police_and_sinistre_format(self):
        assert format_police_number(1300, 30, 52, 2026) == "001300-10-030-052-2026"
        assert format_sinistre_number(2500, 30, 52, 2026) == "002500-11-030-052-2026"
        assert format_bph_number(1350, 2, 2500) == "001350/02-002500-117"
        assert parse_sinistre_order("002500-11-030-052-2026") == 2500
        assert format_attestation_number(1) == "000001-101"
        assert format_avenant_annulation_number(92) == "000092-102"
        assert format_quittance_number(252) == "000252-119"
        assert MhcOperationCode.QUITTANCE_REGLEMENT.value == "119"
        assert MhcOperationCode.ARS.value == "121"

    def test_repartition_20_pct(self):
        split = split_prime_nette(Decimal("6500"), Decimal("20"))
        assert split["part_assureur"] == Decimal("1300.00")
        assert split["part_scgre"] == Decimal("650.00")
        assert split["part_mhc"] == Decimal("4550.00")
        assert split["taxe"] == Decimal("975.00")
        assert split["prime_nette_totale"] == Decimal("7475.00")

    def test_allocate_counters(self, db, test_user, test_product, test_hospital):
        sinistre, _, subscription = _open_sinistre(db, test_user, test_product, test_hospital)
        n1 = allocate_sinistre_number(db, sinistre)
        n2 = allocate_sinistre_number(db, sinistre)
        assert n1 != n2
        assert "-11-" in n1
        police = allocate_police_number(db, subscription)
        assert "-10-" in police


class TestMhcCareDocumentWorkflow:
    def test_refuse_closes_dossier(
        self, db, test_user, test_product, test_hospital, test_doctor, test_medical_reviewer
    ):
        """Étape 2b : le refus émet le 112 et clôt immédiatement — pas de validation pôle."""
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        docs = issue_care_document(db, sinistre, "brpcu", test_doctor, notes="Hors garantie", alerte=alerte)
        db.flush()
        assert len(docs) == 1
        brpcu = docs[0]
        assert brpcu.document_type == "brpcu"
        assert "-112-" in brpcu.numero
        assert brpcu.validation_status == "non_requise"  # aucune validation requise
        assert sinistre.statut == "annule"  # clôture immédiate
        assert sinistre.decision_mc == "refus"
        assert alerte.statut == "annulee"
        assert allowed_next_actions(sinistre) == []

    def test_accept_then_hospital_then_exit(
        self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist, test_medical_reviewer
    ):
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        # Étape 2a : accord du médecin-conseil — le bon 111 est émis avec
        bpcu = _grant_accord(db, sinistre, test_doctor, payload={"motif_medical": "Fièvre"})
        assert sinistre.decision_mc == "accord"
        assert bpcu.document_type == "bpcu"
        assert bpcu.validation_status == "non_requise"
        assert bpcu.valid_until is not None
        assert "bh" in allowed_next_actions(sinistre)
        # BH émis par le partenaire-santé, double validation requise
        bh = issue_care_document(db, sinistre, "bh", test_receptionist, payload={"diagnostic": "Paludisme", "motif_medical": "Fièvre et céphalées"}, alerte=alerte)
        db.flush()
        assert bh[0].validation_status == "en_attente"
        assert "-113" in bh[0].numero
        # tant que le BH n'est pas validé, pas d'enchaînement (hors décès)
        # — sauf le bulletin de sortie, fait terrain volontairement non bloqué
        assert "bph" not in allowed_next_actions(sinistre)
        assert "bs" in allowed_next_actions(sinistre)
        # double validation : médecin-conseil puis pôle médical MHC
        validate_care_document(db, sinistre, bh[0], test_doctor, approve=True, alerte=alerte)
        db.flush()
        assert bh[0].validation_status == "en_attente"  # un groupe encore manquant
        validate_care_document(db, sinistre, bh[0], test_medical_reviewer, approve=True, alerte=alerte)
        db.flush()
        assert bh[0].validation_status == "valide"
        assert "bph" in allowed_next_actions(sinistre)
        # BPH (partenaire-santé) + double validation
        bph = issue_care_document(db, sinistre, "bph", test_receptionist, payload={"motif_prolongation": "Surveillance"}, alerte=alerte)
        db.flush()
        assert "/" in bph[0].numero
        _approve(db, sinistre, bph[0], test_doctor, test_medical_reviewer)
        assert bph[0].validation_status == "valide"
        # Bulletin de sortie (partenaire-santé), guérison → clôture, sans validation
        bs = issue_care_document(
            db,
            sinistre,
            "bs",
            test_receptionist,
            payload={"mode_sortie": "guerison", "resume_rapport": "Amélioration"},
            alerte=alerte,
        )
        db.commit()
        assert len(bs) == 1
        assert bs[0].validation_status == "non_requise"
        assert sinistre.statut == "resolu"
        assert allowed_next_actions(sinistre) == []

    def test_exit_with_repatriation_is_simultaneous(
        self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist, test_medical_reviewer
    ):
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        _grant_accord(db, sinistre, test_doctor)
        db.flush()
        # BS (partenaire-santé) en mode rapatriement → BS seul ; le BRS relève
        # d'une demande explicite du médecin-conseil (référentiel, colonne « Émis »).
        created = issue_care_document(
            db,
            sinistre,
            "bs",
            test_receptionist,
            payload={"mode_sortie": "rapatriement_sanitaire", "destination": "Pointe-Noire", "resume_rapport": "Sortie stable, rapatriement sanitaire organisé"},
            alerte=alerte,
        )
        db.flush()
        types = [d.document_type for d in created]
        assert types == ["bs"]
        assert created[0].validation_status == "non_requise"  # BS
        assert sinistre.statut == "en_cours"
        assert "brs" in allowed_next_actions(sinistre)
        # Le partenaire-santé ne peut pas émettre la demande de rapatriement.
        with pytest.raises(CareDocumentPermissionError):
            issue_care_document(
                db, sinistre, "brs", test_receptionist,
                payload={"destination": "Pointe-Noire"}, alerte=alerte,
            )
        # Demande explicite du médecin-conseil → BRS en attente de validation.
        brs = issue_care_document(
            db, sinistre, "brs", test_doctor,
            payload={"destination": "Pointe-Noire", "motif": "Rapatriement sanitaire"},
            alerte=alerte,
        )[0]
        db.flush()
        assert brs.parent_document_id == created[0].id  # rattaché au BS
        assert brs.validation_status == "en_attente"  # BRS : double validation
        assert "ars" not in allowed_next_actions(sinistre)  # BRS pas encore validé
        # double validation BRS : pôle médical MHC + partenaire-santé
        # (la 2e validation ne peut pas venir du demandeur — réceptionniste émetteur)
        from app.core.enums import Role as _Role
        from app.core.security import get_password_hash as _hash
        from app.models.user import User as _User
        other_partenaire = _User(
            email="medhop2@example.com",
            username="medhop2",
            hashed_password=_hash("medhop2"),
            full_name="Médecin Clinique",
            role=_Role.MEDECIN_HOPITAL,
            hospital_id=test_hospital.id,
            is_active=True,
        )
        db.add(other_partenaire)
        db.commit()
        _approve(db, sinistre, brs, test_medical_reviewer, other_partenaire)
        assert brs.validation_status == "valide"
        assert "ars" in allowed_next_actions(sinistre)
        # ARS émise par le pôle médical MHC (sans validation) → clôture
        ars = issue_care_document(db, sinistre, "ars", test_medical_reviewer, payload={"bonne_reception": "oui"}, alerte=alerte)
        db.commit()
        assert ars[0].document_type == "ars"
        assert ars[0].validation_status == "non_requise"
        assert sinistre.statut == "resolu"

    def test_funeral_branch(
        self, db, test_user, test_product, test_hospital, test_doctor, test_medical_reviewer
    ):
        """Étape 7b : BRF exige le certificat 118, émis par les affaires médicales,
        validé par le médecin-conseil puis les affaires médicales (autre personne)."""
        from app.core.enums import Role
        from app.core.security import get_password_hash
        from app.models.user import User

        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)

        # Sans certificat 118 : le BRF n'est pas proposé.
        assert "brf" not in allowed_next_actions(sinistre)
        try:
            issue_care_document(db, sinistre, "brf", test_medical_reviewer, alerte=alerte)
            assert False, "BRF sans certificat de décès devrait échouer"
        except ValueError:
            pass
        _attach_certificat(db, sinistre, test_doctor)

        # Second membre du pôle médical : la dernière validation ne peut pas
        # être faite par le demandeur (émetteur du BRF).
        other_pole = User(
            email="pole2@example.com",
            username="pole2",
            hashed_password=get_password_hash("pole2"),
            full_name="Agent Affaires Médicales",
            role=Role.AGENT_MEDICAL_MHC,
            is_active=True,
        )
        db.add(other_pole)
        db.commit()

        # BRF émis par le pôle médical MHC (affaires médicales)
        brf = issue_care_document(db, sinistre, "brf", test_medical_reviewer, payload={"cause_deces": "AVC"}, alerte=alerte)
        db.flush()
        assert brf[0].document_type == "brf"
        assert brf[0].validation_status == "en_attente"
        assert allowed_next_actions(sinistre) == []  # BRF en attente

        # Ordre imposé : les affaires médicales ne peuvent pas valider avant
        # le médecin-conseil.
        try:
            validate_care_document(db, sinistre, brf[0], other_pole, approve=True, alerte=alerte)
            assert False, "Validation affaires médicales avant médecin-conseil devrait échouer"
        except ValueError:
            pass
        # 1re validation : médecin-conseil
        validate_care_document(db, sinistre, brf[0], test_doctor, approve=True, alerte=alerte)
        db.flush()
        assert brf[0].validation_status == "en_attente"
        # Le demandeur (émetteur) ne peut pas faire la dernière validation.
        try:
            validate_care_document(db, sinistre, brf[0], test_medical_reviewer, approve=True, alerte=alerte)
            assert False, "Validation par le demandeur devrait échouer"
        except ValueError:
            pass
        # 2e validation : affaires médicales (autre personne)
        validate_care_document(db, sinistre, brf[0], other_pole, approve=True, alerte=alerte)
        db.flush()
        assert brf[0].validation_status == "valide"
        assert allowed_next_actions(sinistre) == ["arf"]
        # ARF émise par le pôle médical MHC (sans validation) → clôture
        arf = issue_care_document(db, sinistre, "arf", test_medical_reviewer, payload={"bonne_reception": "oui"}, alerte=alerte)
        db.commit()
        assert arf[0].document_type == "arf"
        assert sinistre.statut == "resolu"

    def test_invalid_transition(self, db, test_user, test_product, test_hospital, test_receptionist):
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        try:
            # BH (partenaire-santé) sans BPCU → transition interdite
            issue_care_document(db, sinistre, "bh", test_receptionist, alerte=alerte)
            assert False, "BH sans BPCU devrait échouer"
        except ValueError:
            pass

    def test_emitter_role_enforced(
        self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist
    ):
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        # Le médecin-conseil ne peut pas émettre le 111 (réservé à la clinique)
        try:
            issue_care_document(db, sinistre, "bpcu", test_doctor, alerte=alerte)
            assert False, "BPCU par médecin-conseil devrait être refusé"
        except CareDocumentPermissionError:
            pass
        # Sans accord préalable, même la clinique ne peut pas émettre le 111.
        try:
            issue_care_document(db, sinistre, "bpcu", test_receptionist, alerte=alerte)
            assert False, "BPCU sans accord devrait échouer"
        except ValueError:
            pass
        _grant_accord(db, sinistre, test_doctor)
        # Le bon 111 est déjà émis par l'accord : une ré-émission manuelle est refusée
        try:
            issue_care_document(db, sinistre, "bpcu", test_receptionist, alerte=alerte)
            assert False, "BPCU déjà émis devrait échouer"
        except ValueError:
            pass
        # Un médecin-conseil ne peut pas émettre un BH (réservé partenaire-santé)
        try:
            issue_care_document(db, sinistre, "bh", test_doctor, alerte=alerte)
            assert False, "BH par médecin-conseil devrait être refusé"
        except CareDocumentPermissionError:
            pass

    def test_validation_wrong_role_and_refusal(
        self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist, test_medical_reviewer
    ):
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        _grant_accord(db, sinistre, test_doctor)
        db.flush()
        bh = issue_care_document(db, sinistre, "bh", test_receptionist, payload={"motif_medical": "Fièvre"}, alerte=alerte)
        db.flush()
        # Le partenaire-santé n'est pas validateur du BH (médecin-conseil + pôle médical)
        try:
            validate_care_document(db, sinistre, bh[0], test_receptionist, approve=True, alerte=alerte)
            assert False, "Validation BH par partenaire-santé devrait être refusée"
        except CareDocumentPermissionError:
            pass
        # Refus par un validateur légitime → statut refuse, BH non effectif
        validate_care_document(db, sinistre, bh[0], test_medical_reviewer, approve=False, alerte=alerte)
        db.flush()
        assert bh[0].validation_status == "refuse"
        assert "bh" in allowed_next_actions(sinistre)  # ré-émission possible

    def test_pdf_generation(self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist):
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        docs = [_grant_accord(db, sinistre, test_doctor, payload={"montant_max": "500000"})]
        pdf = build_care_document_pdf(docs[0])
        assert pdf[:4] == b"%PDF"
        assert len(pdf) > 500

    def test_bh_payload_enriched_from_hospital_stay(
        self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist
    ):
        from datetime import datetime

        from app.models.hospital_stay import HospitalStay

        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        _grant_accord(db, sinistre, test_doctor)
        stay = HospitalStay(
            sinistre_id=sinistre.id,
            hospital_id=test_hospital.id,
            patient_id=test_user.id,
            assigned_doctor_id=test_doctor.id,
            service_concerne="Urgences",
            chambre="204",
            report_motif_consultation="Fièvre persistante",
            started_at=datetime.utcnow(),
            status="in_progress",
        )
        db.add(stay)
        db.flush()
        sinistre.hospital_stay = stay
        test_doctor.full_name = "Dr. Orientation Test"
        db.flush()

        # BH émis par le partenaire-santé, payload enrichi depuis le séjour
        bh = issue_care_document(
            db,
            sinistre,
            "bh",
            test_receptionist,
            payload={"admission_prevue": "2026-09-04T10:00"},
            alerte=alerte,
        )
        payload = bh[0].payload or {}
        assert payload.get("medecin_traitant") == "Dr. Orientation Test"
        assert payload.get("service") == "Urgences"
        assert payload.get("chambre") == "204"
        assert payload.get("motif_medical") == "Fièvre persistante"
        assert payload.get("admission_prevue") == "2026-09-04T10:00"

    def test_bpcu_brpcu_pdf_templates(self, db, test_user, test_product, test_hospital, test_doctor, test_receptionist):
        """BPCU et BRPCU utilisent le gabarit officiel (sections numérotées, mentions légales)."""
        sinistre, alerte, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        bpcu = [_grant_accord(
            db,
            sinistre,
            test_doctor,
            payload={"motif_medical": "Traumatisme crânien", "montant_max": "750000", "devise": "XAF"},
        )]
        bpcu_pdf = build_care_document_pdf(bpcu[0])
        assert bpcu_pdf[:4] == b"%PDF"
        assert len(bpcu_pdf) > 3000

        sinistre2, alerte2, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre2.numero_sinistre = allocate_sinistre_number(db, sinistre2)
        brpcu = issue_care_document(
            db,
            sinistre2,
            "brpcu",
            test_doctor,
            payload={"motif_refus": "Hors garanties contractuelles"},
            alerte=alerte2,
        )
        brpcu_pdf = build_care_document_pdf(brpcu[0])
        assert brpcu_pdf[:4] == b"%PDF"
        assert len(brpcu_pdf) > 3000
        assert bpcu_pdf != brpcu_pdf


class TestMhcCareDocumentApi:
    def test_referentiel_and_issue_via_api(
        self,
        client,
        db,
        test_user,
        test_product,
        test_hospital,
        test_doctor,
        test_receptionist,
    ):
        from app.api.v1.auth import get_current_user
        from app.main import app

        app.dependency_overrides[get_current_user] = lambda: test_receptionist
        try:
            sinistre, _, _ = _open_sinistre(db, test_user, test_product, test_hospital)
            sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
            sinistre.decision_mc = "accord"  # accord du médecin-conseil préalable
            db.commit()

            ref = client.get("/api/v1/mhc/referentiel")
            assert ref.status_code == status.HTTP_200_OK
            body = ref.json()
            assert any(d["type"] == "bpcu" for d in body["documents"])
            assert any(p["code"] == 30 for p in body["codes_pays"])

            created = client.post(
                f"/api/v1/mhc/sinistres/{sinistre.id}/care-documents",
                json={"document_type": "bpcu", "payload": {"motif_medical": "Traumatisme"}},
            )
            assert created.status_code == status.HTTP_201_CREATED
            data = created.json()
            assert data[0]["document_type"] == "bpcu"

            listed = client.get(f"/api/v1/mhc/sinistres/{sinistre.id}/care-documents")
            assert listed.status_code == status.HTTP_200_OK
            assert "bh" in listed.json()["actions_possibles"]

            pdf = client.get(f"/api/v1/mhc/care-documents/{data[0]['id']}/pdf")
            assert pdf.status_code == status.HTTP_200_OK
            assert pdf.headers["content-type"].startswith("application/pdf")
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_global_traceability_list(
        self,
        client,
        db,
        test_user,
        test_product,
        test_hospital,
        test_doctor,
        test_receptionist,
    ):
        """GET /mhc/care-documents — liste globale avec contexte assuré/sinistre."""
        from app.api.v1.auth import get_current_user
        from app.main import app

        app.dependency_overrides[get_current_user] = lambda: test_receptionist
        try:
            sinistre, _, _ = _open_sinistre(db, test_user, test_product, test_hospital)
            sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
            sinistre.decision_mc = "accord"
            db.commit()

            created = client.post(
                f"/api/v1/mhc/sinistres/{sinistre.id}/care-documents",
                json={"document_type": "bpcu", "payload": {"motif_medical": "Traumatisme"}},
            )
            assert created.status_code == status.HTTP_201_CREATED
            doc_id = created.json()[0]["id"]

            listed = client.get("/api/v1/mhc/care-documents")
            assert listed.status_code == status.HTTP_200_OK
            items = listed.json()
            mine = [i for i in items if i["id"] == doc_id]
            assert len(mine) == 1
            item = mine[0]
            assert item["numero_sinistre"] == sinistre.numero_sinistre
            assert item["assure_nom"]
            assert item["titre"]
            assert item["statut"] == "emi"

            # recherche par numéro de sinistre
            filtered = client.get(f"/api/v1/mhc/care-documents?q={sinistre.numero_sinistre}")
            assert filtered.status_code == status.HTTP_200_OK
            assert any(i["id"] == doc_id for i in filtered.json())
            # filtre type sans correspondance
            empty = client.get("/api/v1/mhc/care-documents?document_type=arf")
            assert empty.status_code == status.HTTP_200_OK
            assert all(i["document_type"] == "arf" for i in empty.json())
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_issuer_cannot_validate_own_document(
        self,
        client,
        db,
        test_user,
        test_product,
        test_hospital,
        test_doctor,
        test_receptionist,
        test_medical_reviewer,
    ):
        """L'émetteur d'un document ne peut ni valider ni refuser son propre document."""
        from app.api.v1.auth import get_current_user
        from app.main import app
        from app.models.mhc_care_document import MhcCareDocument

        sinistre, _, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        sinistre.decision_mc = "accord"
        db.commit()

        # BRS émis par le médecin de l'hôpital (compagnon du bulletin en mode
        # rapatriement) — le scénario remonté : demandeur et validateur
        # étaient la même personne. On reproduit l'état directement.
        brs = MhcCareDocument(
            sinistre_id=sinistre.id,
            document_type="brs",
            statut="emi",
            numero="BRS-TEST-001",
            issued_at=datetime.utcnow(),
            issued_by_id=test_receptionist.id,
            validation_status="en_attente",
            validations=[],
            payload={},
        )
        db.add(brs)
        db.commit()
        db.refresh(brs)

        def _as(user):
            app.dependency_overrides[get_current_user] = lambda: user

        try:
            # L'émetteur (partenaire-santé, groupe validateur du BRS) ne peut
            # ni approuver ni refuser son propre document.
            _as(test_receptionist)
            for approve in (True, False):
                rv = client.post(
                    f"/api/v1/mhc/care-documents/{brs.id}/validation",
                    json={"approve": approve},
                )
                assert rv.status_code == status.HTTP_403_FORBIDDEN, rv.text
                assert "autre personne" in rv.json()["detail"]

            # Un AUTRE membre du même groupe ne peut pas non plus passer avant
            # le pôle médical (ordre), mais le pôle médical peut commencer.
            _as(test_medical_reviewer)
            rv = client.post(
                f"/api/v1/mhc/care-documents/{brs.id}/validation",
                json={"approve": True},
            )
            assert rv.status_code == status.HTTP_200_OK, rv.text
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_delete_document_by_issuer_rules(
        self,
        client,
        db,
        test_user,
        test_product,
        test_hospital,
        test_doctor,
        test_receptionist,
        test_medical_reviewer,
    ):
        """Suppression : émetteur OK tant que le document n'est pas engagé."""
        from app.api.v1.auth import get_current_user
        from app.main import app

        sinistre, _, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        sinistre.decision_mc = "accord"
        db.commit()
        base = f"/api/v1/mhc/sinistres/{sinistre.id}/care-documents"

        def _as(user):
            app.dependency_overrides[get_current_user] = lambda: user

        try:
            # Un non-émetteur ne peut pas supprimer.
            _as(test_receptionist)
            r = client.post(base, json={"document_type": "bpcu"})
            assert r.status_code == status.HTTP_201_CREATED
            doc_id = r.json()[0]["id"]

            _as(test_doctor)
            rv = client.delete(f"/api/v1/mhc/care-documents/{doc_id}")
            assert rv.status_code == status.HTTP_403_FORBIDDEN

            # L'émetteur peut supprimer son document non engagé.
            _as(test_receptionist)
            rv = client.delete(f"/api/v1/mhc/care-documents/{doc_id}")
            assert rv.status_code == status.HTTP_204_NO_CONTENT
            rv = client.delete(f"/api/v1/mhc/care-documents/{doc_id}")
            assert rv.status_code == status.HTTP_404_NOT_FOUND

            # Un document validé ne peut plus être supprimé. Le BH exige un
            # bon 111 effectif : on ré-émet le BPCU supprimé plus haut.
            client.post(base, json={"document_type": "bpcu"})
            r = client.post(base, json={"document_type": "bh", "payload": {"diagnostic": "X", "motif_medical": "Traumatisme"}})
            bh_id = r.json()[0]["id"]
            _as(test_doctor)
            client.post(f"/api/v1/mhc/care-documents/{bh_id}/validation", json={"approve": True})
            _as(test_medical_reviewer)
            client.post(f"/api/v1/mhc/care-documents/{bh_id}/validation", json={"approve": True})
            _as(test_receptionist)
            rv = client.delete(f"/api/v1/mhc/care-documents/{bh_id}")
            assert rv.status_code == status.HTTP_400_BAD_REQUEST
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_global_list_forbidden_for_plain_user(
        self,
        client,
        db,
        test_user,
    ):
        """Un simple assuré n'a pas accès à la traçabilité globale."""
        from app.api.v1.auth import get_current_user
        from app.main import app

        app.dependency_overrides[get_current_user] = lambda: test_user
        try:
            resp = client.get("/api/v1/mhc/care-documents")
            assert resp.status_code == status.HTTP_403_FORBIDDEN
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_emitter_403_and_validation_via_api(
        self,
        client,
        db,
        test_user,
        test_product,
        test_hospital,
        test_doctor,
        test_receptionist,
        test_medical_reviewer,
    ):
        from app.api.v1.auth import get_current_user
        from app.main import app

        sinistre, _, _ = _open_sinistre(db, test_user, test_product, test_hospital)
        sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        sinistre.decision_mc = "accord"
        db.commit()
        base = f"/api/v1/mhc/sinistres/{sinistre.id}/care-documents"

        def _as(user):
            app.dependency_overrides[get_current_user] = lambda: user

        try:
            # Le médecin-conseil ne peut pas émettre le bon 111 (réservé à la clinique) → 403
            _as(test_doctor)
            r = client.post(base, json={"document_type": "bpcu"})
            assert r.status_code == status.HTTP_403_FORBIDDEN

            # L'agent d'accueil de la clinique émet le BPCU (sans validation)
            _as(test_receptionist)
            r = client.post(base, json={"document_type": "bpcu"})
            assert r.status_code == status.HTTP_201_CREATED
            assert r.json()[0]["validation_status"] == "non_requise"

            # Le partenaire-santé émet le BH (en attente de double validation)
            _as(test_receptionist)
            r = client.post(base, json={"document_type": "bh", "payload": {"diagnostic": "Paludisme", "motif_medical": "Fièvre persistante"}})
            assert r.status_code == status.HTTP_201_CREATED
            bh = r.json()[0]
            assert bh["validation_status"] == "en_attente"
            bh_id = bh["id"]
            # Le partenaire-santé ne peut pas valider le BH → 403
            rv = client.post(f"/api/v1/mhc/care-documents/{bh_id}/validation", json={"approve": True})
            assert rv.status_code == status.HTTP_403_FORBIDDEN

            # Validation 1/2 : médecin-conseil
            _as(test_doctor)
            rv = client.post(f"/api/v1/mhc/care-documents/{bh_id}/validation", json={"approve": True})
            assert rv.status_code == status.HTTP_200_OK
            assert rv.json()["validation_status"] == "en_attente"

            # Validation 2/2 : pôle médical MHC → validé
            _as(test_medical_reviewer)
            rv = client.post(f"/api/v1/mhc/care-documents/{bh_id}/validation", json={"approve": True})
            assert rv.status_code == status.HTTP_200_OK
            assert rv.json()["validation_status"] == "valide"

            # Le BH validé débloque l'enchaînement
            _as(test_receptionist)
            listed = client.get(base)
            assert listed.status_code == status.HTTP_200_OK
            assert "bph" in listed.json()["actions_possibles"]
        finally:
            app.dependency_overrides.pop(get_current_user, None)
