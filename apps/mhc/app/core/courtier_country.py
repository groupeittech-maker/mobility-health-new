"""Résolution du courtier d'après le pays de résidence déclaré de l'assuré.

Exigence légale : un courtier par pays — l'intermédiaire n'est pas choisi par
l'utilisateur, il est déterminé par son pays de résidence.

Le pays de résidence est stocké sous forme de code ISO alpha-2 (« CG ») ou de
nom libre ; le pays des courtiers est en texte libre (« congo », « Sénégal »).
La comparaison se fait sur une clé canonique : code ISO quand il est
résolvable, sinon le nom normalisé.
"""

import unicodedata
from typing import Optional

from sqlalchemy.orm import Session

from app.core.geo_coherence import COUNTRY_NAME_ALIASES
from app.models.courtier import Courtier


def normalize_pays(value: Optional[str]) -> str:
    """Minuscules, sans accents ni espaces superflus — pour comparer les pays."""
    if not value:
        return ""
    s = unicodedata.normalize("NFKD", str(value).strip().lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def pays_key(value: Optional[str]) -> str:
    """Clé canonique d'un libellé pays : code ISO alpha-2 quand le libellé est
    un code ou un nom connu, sinon le nom normalisé."""
    raw = str(value or "").strip()
    if not raw:
        return ""
    if len(raw) == 2 and raw.isalpha():
        return raw.upper()
    return COUNTRY_NAME_ALIASES.get(normalize_pays(raw), normalize_pays(raw))


def resolve_courtier_for_pays(db: Session, pays: Optional[str]) -> Optional[Courtier]:
    """Courtier enregistré pour ce pays (clé canonique), sinon None."""
    target = pays_key(pays)
    if not target:
        return None
    for courtier in db.query(Courtier).all():
        if pays_key(courtier.pays) == target:
            return courtier
    return None


def pays_has_other_courtier(db: Session, pays: Optional[str], exclude_id: Optional[int] = None) -> Optional[Courtier]:
    """Courtier différent déjà enregistré sur ce pays (contrôle d'unicité)."""
    target = pays_key(pays)
    if not target:
        return None
    for courtier in db.query(Courtier).all():
        if exclude_id is not None and courtier.id == exclude_id:
            continue
        if pays_key(courtier.pays) == target:
            return courtier
    return None
