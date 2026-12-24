"""Résolution du courtier d'après le pays de résidence déclaré de l'assuré.

Exigence légale : un courtier par pays — l'intermédiaire n'est pas choisi par
l'utilisateur, il est déterminé par son pays de résidence.
"""

import unicodedata
from typing import Optional

from sqlalchemy.orm import Session

from app.models.courtier import Courtier


def normalize_pays(value: Optional[str]) -> str:
    """Minuscules, sans accents ni espaces superflus — pour comparer les pays."""
    if not value:
        return ""
    s = unicodedata.normalize("NFKD", str(value).strip().lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def resolve_courtier_for_pays(db: Session, pays: Optional[str]) -> Optional[Courtier]:
    """Courtier enregistré pour ce pays (comparaison normalisée), sinon None."""
    target = normalize_pays(pays)
    if not target:
        return None
    for courtier in db.query(Courtier).all():
        if normalize_pays(courtier.pays) == target:
            return courtier
    return None


def pays_has_other_courtier(db: Session, pays: Optional[str], exclude_id: Optional[int] = None) -> Optional[Courtier]:
    """Courtier différent déjà enregistré sur ce pays (contrôle d'unicité)."""
    target = normalize_pays(pays)
    if not target:
        return None
    for courtier in db.query(Courtier).all():
        if exclude_id is not None and courtier.id == exclude_id:
            continue
        if normalize_pays(courtier.pays) == target:
            return courtier
    return None
