"""Portail TPA — suivi en lecture seule du circuit sinistre sur les hôpitaux
du réseau de l'intermédiaire.

- agent_sinistre_tpa : alerte + dossier sinistre
- agent_medical_tpa  : prise en charge (séjour, rapports, bons)
- agent_comptable_tpa: factures et décisions de validation
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.v1.auth import get_current_user
from app.core.database import get_db
from app.core.enums import Role
from app.models.alerte import Alerte
from app.models.hospital import Hospital
from app.models.hospital_stay import HospitalStay
from app.models.invoice import Invoice
from app.models.mhc_care_document import MhcCareDocument
from app.models.sinistre import Sinistre
from app.models.sinistre_process_step import SinistreProcessStep
from app.models.tpa import Tpa
from app.models.user import User

router = APIRouter()

TPA_ROLES = {
    Role.AGENT_SINISTRE_TPA.value,
    Role.AGENT_MEDICAL_TPA.value,
    Role.AGENT_COMPTABLE_TPA.value,
}

# Sections du dossier détaillé visibles par rôle (le bloc sinistre + la frise
# d'étapes sont communs — c'est le suivi « de bout en bout »).
ROLE_SECTIONS = {
    Role.AGENT_SINISTRE_TPA.value: {"alerte"},
    Role.AGENT_MEDICAL_TPA.value: {"sejour", "bons"},
    Role.AGENT_COMPTABLE_TPA.value: {"factures", "decisions"},
}


def _role_value(user: User) -> str:
    role = getattr(user, "role", None)
    return getattr(role, "value", role) or ""


def _current_tpa_context(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    role = _role_value(current_user)
    if role not in TPA_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Accès réservé aux agents TPA.")
    if not current_user.tpa_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Aucun TPA rattaché à ce compte.")
    tpa = db.query(Tpa).filter(Tpa.id == current_user.tpa_id).first()
    if not tpa or not tpa.est_actif:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="TPA introuvable ou inactif.")
    hospital_ids = [h.id for h in db.query(Hospital.id).filter(Hospital.tpa_id == tpa.id).all()]
    return {"user": current_user, "tpa": tpa, "role": role, "hospital_ids": hospital_ids}


def _user_name(db: Session, user_id: Optional[int]) -> Optional[str]:
    if not user_id:
        return None
    return db.query(User.full_name).filter(User.id == user_id).scalar()


def _ensure_scoped_sinistre(db: Session, sinistre_id: int, hospital_ids: List[int]) -> Sinistre:
    row = db.query(Sinistre).filter(Sinistre.id == sinistre_id).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dossier introuvable")
    allowed = set(hospital_ids)
    stay = db.query(HospitalStay).filter(HospitalStay.sinistre_id == row.id).first()
    in_scope = (row.hospital_id in allowed) or (stay is not None and stay.hospital_id in allowed)
    if not in_scope:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dossier introuvable")
    return row


@router.get("/hopitaux")
async def list_network_hospitals(ctx=Depends(_current_tpa_context), db: Session = Depends(get_db)):
    rows = (
        db.query(Hospital)
        .filter(Hospital.tpa_id == ctx["tpa"].id)
        .order_by(Hospital.nom)
        .all()
    )
    return {
        "tpa": {"id": ctx["tpa"].id, "nom": ctx["tpa"].nom, "pays": ctx["tpa"].pays},
        "hopitaux": [
            {"id": h.id, "nom": h.nom, "ville": getattr(h, "ville", None), "pays": getattr(h, "pays", None)}
            for h in rows
        ],
    }


@router.get("/dossiers")
async def list_dossiers(
    statut: Optional[str] = Query(None),
    hospital_id: Optional[int] = Query(None),
    q: Optional[str] = Query(None, description="Recherche n° sinistre ou n° alerte"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    ctx=Depends(_current_tpa_context),
    db: Session = Depends(get_db),
):
    hospital_ids = ctx["hospital_ids"]
    if not hospital_ids:
        return {"total": 0, "items": []}
    if hospital_id and hospital_id not in hospital_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Hôpital hors réseau.")

    stay_sinistre_ids = {
        r[0]
        for r in db.query(HospitalStay.sinistre_id)
        .filter(HospitalStay.hospital_id.in_(hospital_ids))
        .all()
    }
    query = db.query(Sinistre).filter(
        (Sinistre.hospital_id.in_(hospital_ids)) | (Sinistre.id.in_(stay_sinistre_ids or {-1}))
    )
    if hospital_id:
        scoped = {
            r[0]
            for r in db.query(HospitalStay.sinistre_id)
            .filter(HospitalStay.hospital_id == hospital_id)
            .all()
        }
        query = query.filter((Sinistre.hospital_id == hospital_id) | (Sinistre.id.in_(scoped or {-1})))
    if statut:
        query = query.filter(Sinistre.statut == statut)
    if q:
        like = f"%{q.strip()}%"
        alerte_ids = {
            r[0]
            for r in db.query(Alerte.id).filter(Alerte.numero_alerte.ilike(like)).all()
        }
        query = query.filter(
            (Sinistre.numero_sinistre.ilike(like)) | (Sinistre.alerte_id.in_(alerte_ids or {-1}))
        )

    total = query.count()
    rows = query.order_by(Sinistre.id.desc()).offset(offset).limit(limit).all()

    stay_by_sinistre = {
        s.sinistre_id: s
        for s in db.query(HospitalStay).filter(HospitalStay.sinistre_id.in_([r.id for r in rows] or [-1])).all()
    }
    alerte_by_id = {
        a.id: a
        for a in db.query(Alerte).filter(Alerte.id.in_([r.alerte_id for r in rows] or [-1])).all()
    }
    hospital_names = dict(db.query(Hospital.id, Hospital.nom).filter(Hospital.id.in_(hospital_ids)).all())

    items = []
    for s in rows:
        stay = stay_by_sinistre.get(s.id)
        alerte = alerte_by_id.get(s.alerte_id)
        hopital_id = s.hospital_id or (stay.hospital_id if stay else None)
        items.append({
            "id": s.id,
            "numero_sinistre": s.numero_sinistre,
            "numero_alerte": alerte.numero_alerte if alerte else None,
            "statut": s.statut,
            "decision_mc": s.decision_mc,
            "bloque": bool(s.bloque),
            "hospital_id": hopital_id,
            "hopital_nom": hospital_names.get(hopital_id),
            "beneficiaire": _user_name(db, alerte.user_id) if alerte else None,
            "sejour_statut": stay.status if stay else None,
            "created_at": s.created_at.isoformat() if s.created_at else None,
        })
    return {"total": total, "items": items}


@router.get("/dossiers/{sinistre_id}")
async def get_dossier(
    sinistre_id: int,
    ctx=Depends(_current_tpa_context),
    db: Session = Depends(get_db),
):
    s = _ensure_scoped_sinistre(db, sinistre_id, ctx["hospital_ids"])
    sections = ROLE_SECTIONS[ctx["role"]]
    hospital = db.query(Hospital).filter(Hospital.id == s.hospital_id).first() if s.hospital_id else None
    stay = db.query(HospitalStay).filter(HospitalStay.sinistre_id == s.id).first()
    alerte = db.query(Alerte).filter(Alerte.id == s.alerte_id).first()

    result = {
        "sinistre": {
            "id": s.id,
            "numero_sinistre": s.numero_sinistre,
            "statut": s.statut,
            "description": s.description,
            "bloque": bool(s.bloque),
            "motif_blocage": s.motif_blocage,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "beneficiaire": _user_name(db, alerte.user_id) if alerte else None,
            "hopital": (hospital.nom if hospital else (db.query(Hospital.nom).filter(Hospital.id == stay.hospital_id).scalar() if stay else None)),
            "intervenants": {
                "agent_sinistre": _user_name(db, s.agent_sinistre_id),
                "medecin_referent": _user_name(db, s.medecin_referent_id),
            },
        },
        "etapes": [
            {
                "step_key": st.step_key,
                "titre": st.titre,
                "statut": st.statut,
                "ordre": st.ordre,
                "completed_at": st.completed_at.isoformat() if st.completed_at else None,
                "acteur": _user_name(db, st.actor_id),
            }
            for st in db.query(SinistreProcessStep)
            .filter(SinistreProcessStep.sinistre_id == s.id)
            .order_by(SinistreProcessStep.ordre)
            .all()
        ],
    }

    if "alerte" in sections and alerte:
        result["alerte"] = {
            "numero_alerte": alerte.numero_alerte,
            "statut": alerte.statut,
            "priorite": alerte.priorite,
            "description": alerte.description,
            "adresse": alerte.adresse,
            "latitude": float(alerte.latitude) if alerte.latitude is not None else None,
            "longitude": float(alerte.longitude) if alerte.longitude is not None else None,
            "telephone_contact": alerte.telephone_contact,
            "assigned_role": alerte.assigned_role,
            "created_at": alerte.created_at.isoformat() if alerte.created_at else None,
        }

    if "sejour" in sections:
        result["sejour"] = None
        if stay:
            result["sejour"] = {
                "id": stay.id,
                "status": stay.status,
                "report_status": stay.report_status,
                "started_at": stay.started_at.isoformat() if stay.started_at else None,
                "ended_at": stay.ended_at.isoformat() if stay.ended_at else None,
                "service_concerne": stay.service_concerne,
                "chambre": stay.chambre,
                "orientation_notes": stay.orientation_notes,
                "report_motif_consultation": stay.report_motif_consultation,
                "report_motif_hospitalisation": stay.report_motif_hospitalisation,
                "report_duree_sejour_heures": stay.report_duree_sejour_heures,
                "report_resume": stay.report_resume,
                "medecin": _user_name(db, stay.assigned_doctor_id),
                "hopital_id": stay.hospital_id,
            }
        result["bons"] = [
            {
                "id": d.id,
                "document_type": d.document_type,
                "numero": d.numero,
                "statut": d.statut,
                "validation_status": d.validation_status,
                "issued_at": d.issued_at.isoformat() if d.issued_at else None,
                "valid_until": d.valid_until.isoformat() if d.valid_until else None,
                "emetteur": _user_name(db, d.issued_by_id),
            }
            for d in db.query(MhcCareDocument)
            .filter(MhcCareDocument.sinistre_id == s.id)
            .order_by(MhcCareDocument.id)
            .all()
        ]

    if "factures" in sections:
        factures = []
        if stay:
            invs = (
                db.query(Invoice)
                .filter(Invoice.hospital_stay_id == stay.id)
                .order_by(Invoice.id)
                .all()
            )
            factures = [
                {
                    "id": inv.id,
                    "numero_facture": inv.numero_facture,
                    "montant_ht": float(inv.montant_ht),
                    "montant_tva": float(inv.montant_tva or 0),
                    "montant_ttc": float(inv.montant_ttc),
                    "date_facture": inv.date_facture.isoformat() if inv.date_facture else None,
                    "date_echeance": inv.date_echeance.isoformat() if inv.date_echeance else None,
                    "statut": inv.statut,
                    "bloquee": bool(inv.bloquee),
                    "validations": {
                        "medicale": {"statut": inv.validation_medicale, "date": inv.validation_medicale_date.isoformat() if inv.validation_medicale_date else None, "par": _user_name(db, inv.validation_medicale_par)},
                        "sinistre": {"statut": inv.validation_sinistre, "date": inv.validation_sinistre_date.isoformat() if inv.validation_sinistre_date else None, "par": _user_name(db, inv.validation_sinistre_par)},
                        "compta": {"statut": inv.validation_compta, "date": inv.validation_compta_date.isoformat() if inv.validation_compta_date else None, "par": _user_name(db, inv.validation_compta_par)},
                    },
                }
                for inv in invs
            ]
        result["factures"] = factures
        result["decisions"] = {
            "decision_mc": s.decision_mc,
            "decision_mc_par": _user_name(db, s.decision_mc_by_id),
            "decision_mc_at": s.decision_mc_at.isoformat() if s.decision_mc_at else None,
            "bloque": bool(s.bloque),
            "motif_blocage": s.motif_blocage,
            "bloque_par": _user_name(db, s.bloque_par),
            "bloque_le": s.bloque_le.isoformat() if s.bloque_le else None,
        }

    return result
