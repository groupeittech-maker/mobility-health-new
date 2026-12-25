from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.enums import Role
from app.core.permissions import (
    F_COMPTES_INTERMEDIAIRES,
    LEVEL_CONSULTATION,
    LEVEL_EDITION,
    require_bo_permission,
)
from app.models.hospital import Hospital
from app.models.tpa import Tpa
from app.models.user import User
from app.schemas.tpa import TpaCreate, TpaResponse, TpaUpdate
from app.services.user_service import UserService

import logging

logger = logging.getLogger(__name__)

router = APIRouter()

TPA_AGENT_ROLES = {
    "sinistre": Role.AGENT_SINISTRE_TPA,
    "medical": Role.AGENT_MEDICAL_TPA,
    "comptable": Role.AGENT_COMPTABLE_TPA,
}


def _ensure_tpa(db: Session, tpa_id: int) -> Tpa:
    row = db.query(Tpa).filter(Tpa.id == tpa_id).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="TPA introuvable")
    return row


def _role_value(user: User) -> str:
    role = getattr(user, "role", None)
    return getattr(role, "value", role) or ""


def _sync_tpa_agents(db: Session, tpa: Tpa, type_agent: str, agent_ids) -> None:
    """Remplace les agents User.tpa_id du type donné par les ids fournis."""
    expected = TPA_AGENT_ROLES[type_agent].value
    ids = list(dict.fromkeys(agent_ids or []))
    agents = []
    for agent_id in ids:
        agent = db.query(User).filter(User.id == agent_id).first()
        if not agent:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Agent {agent_id} introuvable")
        if _role_value(agent) != expected:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"L'agent {agent.full_name or agent.email} n'a pas le rôle {expected}.",
            )
        if agent.tpa_id and agent.tpa_id != tpa.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"L'agent {agent.full_name or agent.email} est déjà rattaché à un autre TPA.",
            )
        agents.append(agent)

    current = {
        u.id: u
        for u in db.query(User).filter(User.tpa_id == tpa.id).all()
        if _role_value(u) == expected
    }
    keep = set(ids)
    detached = [u for uid, u in current.items() if uid not in keep]
    for u in detached:
        u.tpa_id = None
    newly = [a for a in agents if a.id not in current]
    for a in agents:
        a.tpa_id = tpa.id

    for agent in newly:
        try:
            UserService.send_assignment_email(agent, tpa.nom, "tpa")
        except Exception as e:
            logger.warning(f"Email de rattachement non envoyé à l'agent {agent.id}: {e}")


def _sync_tpa_hospitals(db: Session, tpa: Tpa, hospital_ids) -> None:
    """Remplace le réseau d'hôpitaux du TPA par les ids fournis."""
    ids = list(dict.fromkeys(hospital_ids or []))
    hospitals = []
    for hid in ids:
        h = db.query(Hospital).filter(Hospital.id == hid).first()
        if not h:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Hôpital {hid} introuvable")
        if h.tpa_id and h.tpa_id != tpa.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"L'hôpital « {h.nom} » est déjà rattaché à un autre TPA.",
            )
        hospitals.append(h)

    keep = set(ids)
    for h in db.query(Hospital).filter(Hospital.tpa_id == tpa.id).all():
        if h.id not in keep:
            h.tpa_id = None
    for h in hospitals:
        h.tpa_id = tpa.id


@router.get("", response_model=List[TpaResponse])
async def list_tpas(
    db: Session = Depends(get_db),
    _: object = Depends(require_bo_permission(F_COMPTES_INTERMEDIAIRES, LEVEL_CONSULTATION)),
):
    return db.query(Tpa).order_by(Tpa.nom).all()


@router.post("", response_model=TpaResponse, status_code=status.HTTP_201_CREATED)
async def create_tpa(
    payload: TpaCreate,
    db: Session = Depends(get_db),
    _: object = Depends(require_bo_permission(F_COMPTES_INTERMEDIAIRES, LEVEL_EDITION)),
):
    existing = db.query(Tpa).filter(func.lower(Tpa.nom) == payload.nom.strip().lower()).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Un TPA avec ce nom existe déjà.")
    row = Tpa(
        nom=payload.nom.strip(),
        pays=payload.pays.strip() if payload.pays else None,
        email=payload.email,
        telephone=payload.telephone,
        adresse=payload.adresse,
        contact_nom=payload.contact_nom,
        notes=payload.notes,
    )
    db.add(row)
    db.flush()
    _sync_tpa_hospitals(db, row, payload.hospital_ids)
    _sync_tpa_agents(db, row, "sinistre", payload.agents_sinistre_ids)
    _sync_tpa_agents(db, row, "medical", payload.agents_medical_ids)
    _sync_tpa_agents(db, row, "comptable", payload.agents_comptable_ids)
    db.commit()
    db.refresh(row)
    return row


@router.put("/{tpa_id}", response_model=TpaResponse)
async def update_tpa(
    tpa_id: int,
    payload: TpaUpdate,
    db: Session = Depends(get_db),
    _: object = Depends(require_bo_permission(F_COMPTES_INTERMEDIAIRES, LEVEL_EDITION)),
):
    row = _ensure_tpa(db, tpa_id)
    data = payload.model_dump(exclude_unset=True)
    agent_lists = {k: data.pop(k, None) for k in ("agents_sinistre_ids", "agents_medical_ids", "agents_comptable_ids")}
    hospital_ids = data.pop("hospital_ids", None)

    if "nom" in data and data["nom"]:
        dup = (
            db.query(Tpa)
            .filter(func.lower(Tpa.nom) == data["nom"].strip().lower(), Tpa.id != row.id)
            .first()
        )
        if dup:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Un TPA avec ce nom existe déjà.")
        data["nom"] = data["nom"].strip()

    for field, value in data.items():
        setattr(row, field, value)

    if hospital_ids is not None:
        _sync_tpa_hospitals(db, row, hospital_ids)
    for type_agent, key in (("sinistre", "agents_sinistre_ids"), ("medical", "agents_medical_ids"), ("comptable", "agents_comptable_ids")):
        if agent_lists[key] is not None:
            _sync_tpa_agents(db, row, type_agent, agent_lists[key])
    db.commit()
    db.refresh(row)
    return row


@router.get("/agents/available", response_model=List[dict])
async def get_available_tpa_agents(
    role: str = Query(..., description="Rôle TPA: agent_sinistre_tpa, agent_medical_tpa, agent_comptable_tpa"),
    exclude_tpa_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    _: object = Depends(require_bo_permission(F_COMPTES_INTERMEDIAIRES, LEVEL_CONSULTATION)),
):
    valid = {r.value for r in TPA_AGENT_ROLES.values()}
    role_value = str(role).lower()
    if role_value not in valid:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Rôle invalide: {role}.")
    rows = db.execute(
        text("SELECT id, email, username, full_name, is_active, tpa_id FROM users WHERE LOWER(CAST(role AS TEXT)) = LOWER(:r) AND is_active = true"),
        {"r": role_value},
    ).fetchall()
    return [
        {"id": r.id, "email": r.email, "username": r.username, "full_name": r.full_name, "is_active": r.is_active}
        for r in rows
        if r.tpa_id is None or r.tpa_id == exclude_tpa_id
    ]


@router.get("/hospitals/available", response_model=List[dict])
async def get_available_hospitals(
    exclude_tpa_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    _: object = Depends(require_bo_permission(F_COMPTES_INTERMEDIAIRES, LEVEL_CONSULTATION)),
):
    """Hôpitaux rattachables (libres ou déjà dans ce TPA)."""
    rows = db.query(Hospital).order_by(Hospital.nom).all()
    return [
        {"id": h.id, "nom": h.nom, "ville": getattr(h, "ville", None), "pays": getattr(h, "pays", None), "tpa_id": h.tpa_id}
        for h in rows
        if h.tpa_id is None or h.tpa_id == exclude_tpa_id
    ]


@router.get("/{tpa_id}/detail")
async def get_tpa_detail(
    tpa_id: int,
    db: Session = Depends(get_db),
    _: object = Depends(require_bo_permission(F_COMPTES_INTERMEDIAIRES, LEVEL_CONSULTATION)),
):
    row = _ensure_tpa(db, tpa_id)
    hospitals = [
        {"id": h.id, "nom": h.nom, "ville": getattr(h, "ville", None), "pays": getattr(h, "pays", None)}
        for h in db.query(Hospital).filter(Hospital.tpa_id == row.id).order_by(Hospital.nom).all()
    ]
    agents = {"sinistre": [], "medical": [], "comptable": []}
    type_by_role = {r.value: t for t, r in TPA_AGENT_ROLES.items()}
    for u in db.query(User).filter(User.tpa_id == row.id).all():
        t = type_by_role.get(_role_value(u))
        if t:
            agents[t].append({"id": u.id, "email": u.email, "full_name": u.full_name, "is_active": u.is_active})
    return {
        "id": row.id, "nom": row.nom, "pays": row.pays, "email": row.email,
        "telephone": row.telephone, "adresse": row.adresse, "contact_nom": row.contact_nom,
        "notes": row.notes, "est_actif": row.est_actif,
        "hospitals": hospitals, "agents": agents,
    }


@router.delete("/{tpa_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tpa(
    tpa_id: int,
    db: Session = Depends(get_db),
    _: object = Depends(require_bo_permission(F_COMPTES_INTERMEDIAIRES, LEVEL_EDITION)),
):
    row = _ensure_tpa(db, tpa_id)
    db.query(Hospital).filter(Hospital.tpa_id == row.id).update({"tpa_id": None})
    db.query(User).filter(User.tpa_id == row.id).update({"tpa_id": None})
    db.delete(row)
    db.commit()
