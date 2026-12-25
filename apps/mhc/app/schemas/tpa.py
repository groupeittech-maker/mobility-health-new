from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict


class TpaBase(BaseModel):
    nom: str
    pays: Optional[str] = None
    email: Optional[str] = None
    telephone: Optional[str] = None
    adresse: Optional[str] = None
    contact_nom: Optional[str] = None
    notes: Optional[str] = None


class TpaCreate(TpaBase):
    hospital_ids: Optional[List[int]] = None
    agents_sinistre_ids: Optional[List[int]] = None
    agents_medical_ids: Optional[List[int]] = None
    agents_comptable_ids: Optional[List[int]] = None


class TpaUpdate(BaseModel):
    nom: Optional[str] = None
    pays: Optional[str] = None
    email: Optional[str] = None
    telephone: Optional[str] = None
    adresse: Optional[str] = None
    contact_nom: Optional[str] = None
    notes: Optional[str] = None
    est_actif: Optional[bool] = None
    hospital_ids: Optional[List[int]] = None
    agents_sinistre_ids: Optional[List[int]] = None
    agents_medical_ids: Optional[List[int]] = None
    agents_comptable_ids: Optional[List[int]] = None


class TpaResponse(TpaBase):
    id: int
    est_actif: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
