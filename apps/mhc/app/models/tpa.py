from sqlalchemy import Column, Integer, String, Boolean, Text
from sqlalchemy.orm import relationship

from app.core.database import Base
from app.models.base import TimestampMixin


class Tpa(Base, TimestampMixin):
    """TPA (Third Party Administrator) — intermédiaire disposant d'un réseau
    d'hôpitaux. Ses agents suivent en lecture seule le circuit sinistre de bout
    en bout sur les établissements rattachés."""

    __tablename__ = "tpas"

    id = Column(Integer, primary_key=True, index=True)
    nom = Column(String(200), nullable=False, index=True)
    pays = Column(String(100), nullable=True, index=True)
    email = Column(String(255), nullable=True)
    telephone = Column(String(50), nullable=True)
    adresse = Column(String(500), nullable=True)
    contact_nom = Column(String(200), nullable=True)
    notes = Column(Text, nullable=True)
    est_actif = Column(Boolean, default=True, nullable=False)

    hopitaux = relationship("Hospital", back_populates="tpa")
    agents = relationship("User", back_populates="tpa", foreign_keys="User.tpa_id")
