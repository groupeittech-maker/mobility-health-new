"""Matrice de permissions MHC — Edition / Contrôle / Consultation.

Source : FONCTIONNALITES INTERNES MHC.xlsx et FONCTIONNALITES EXTERNE MHC.xlsx.
Chaque profil (valeur de `users.role`) possède un niveau par fonctionnalité :

    edition      → lecture + création/modification/suppression
    controle     → lecture + validation / verdict de conformité
    consultation → lecture seule
    none         → pas d'accès

L'administrateur MHC (`admin`) a tous les droits en édition : il crée tous les
comptes et profils, y compris ceux des structures partenaires.
"""

from typing import Dict, Optional

# Ordre des niveaux : un niveau inclut les niveaux inférieurs.
LEVEL_NONE = "none"
LEVEL_CONSULTATION = "consultation"
LEVEL_CONTROLE = "controle"
LEVEL_EDITION = "edition"

_LEVEL_ORDER = {
    LEVEL_NONE: 0,
    LEVEL_CONSULTATION: 1,
    LEVEL_CONTROLE: 2,
    LEVEL_EDITION: 3,
}

# --- Fonctionnalités (clés stables, exposées au frontend) -------------------

F_COMPTES_PRODUITS = "comptes_produits"
F_COMPTES_ASSUREURS = "comptes_assureurs"
F_COMPTES_REASSUREURS = "comptes_reassureurs"
F_COMPTES_INTERMEDIAIRES = "comptes_intermediaires"
F_COMPTES_MEDECINS_CONSEIL = "comptes_medecins_conseil"
F_COMPTES_PARTENAIRES_SANTE = "comptes_partenaires_sante"
F_COMPTES_UTILISATEURS = "comptes_utilisateurs"
F_PRODUCTION = "production"
F_SINISTRES = "sinistres"
F_ENCAISSEMENT_PRIME = "encaissement_prime"
F_REMBOURSEMENT = "remboursement"
F_PAIEMENT_CESSION_REASSURANCE = "paiement_cession_reassurance"
F_PAIEMENT_RETENTION_ASSUREUR = "paiement_retention_assureur"
F_PAIEMENT_COMMISSION_CESSION = "paiement_commission_cession"
F_PAIEMENT_COMMISSION_COURTAGE = "paiement_commission_courtage"
F_PAIEMENT_COUT_POLICE = "paiement_cout_police"
F_PAIEMENT_TAXE = "paiement_taxe"
F_PAIEMENT_TAXE_ADDITIONNELLE = "paiement_taxe_additionnelle"
F_RETROCESSION_MHC = "retrocession_mhc"
F_ENCAISSEMENT_QUOTE_PART_SINISTRE = "encaissement_quote_part_sinistre"
F_PAIEMENT_SINISTRE = "paiement_sinistre"
F_ALERTE_SOS = "alerte_sos"
F_PRISE_EN_CHARGE = "prise_en_charge"
F_BULLETIN_SORTIE = "bulletin_sortie"
F_HOSPITALISATION = "hospitalisation"
F_RAPATRIEMENT = "rapatriement"
F_RAPPORT_MEDICAL = "rapport_medical"
F_FACTURATION_MEDICALE = "facturation_medicale"

FEATURES = [
    F_COMPTES_PRODUITS,
    F_COMPTES_ASSUREURS,
    F_COMPTES_REASSUREURS,
    F_COMPTES_INTERMEDIAIRES,
    F_COMPTES_MEDECINS_CONSEIL,
    F_COMPTES_PARTENAIRES_SANTE,
    F_COMPTES_UTILISATEURS,
    F_PRODUCTION,
    F_SINISTRES,
    F_ENCAISSEMENT_PRIME,
    F_REMBOURSEMENT,
    F_PAIEMENT_CESSION_REASSURANCE,
    F_PAIEMENT_RETENTION_ASSUREUR,
    F_PAIEMENT_COMMISSION_CESSION,
    F_PAIEMENT_COMMISSION_COURTAGE,
    F_PAIEMENT_COUT_POLICE,
    F_PAIEMENT_TAXE,
    F_PAIEMENT_TAXE_ADDITIONNELLE,
    F_RETROCESSION_MHC,
    F_ENCAISSEMENT_QUOTE_PART_SINISTRE,
    F_PAIEMENT_SINISTRE,
    F_ALERTE_SOS,
    F_PRISE_EN_CHARGE,
    F_BULLETIN_SORTIE,
    F_HOSPITALISATION,
    F_RAPATRIEMENT,
    F_RAPPORT_MEDICAL,
    F_FACTURATION_MEDICALE,
]

E = LEVEL_EDITION
K = LEVEL_CONTROLE
C = LEVEL_CONSULTATION

# Flux financiers sortants (pôles technique / comptabilité).
_FINANCE_FLOWS = [
    F_ENCAISSEMENT_PRIME,
    F_REMBOURSEMENT,
    F_PAIEMENT_CESSION_REASSURANCE,
    F_PAIEMENT_RETENTION_ASSUREUR,
    F_PAIEMENT_COMMISSION_CESSION,
    F_PAIEMENT_COMMISSION_COURTAGE,
    F_PAIEMENT_COUT_POLICE,
    F_PAIEMENT_TAXE,
    F_PAIEMENT_TAXE_ADDITIONNELLE,
    F_RETROCESSION_MHC,
    F_ENCAISSEMENT_QUOTE_PART_SINISTRE,
    F_PAIEMENT_SINISTRE,
]

# Comptes partenaires gérés par le pôle affaires médicales.
_MEDICAL_ACCOUNTS = [
    F_COMPTES_MEDECINS_CONSEIL,
    F_COMPTES_PARTENAIRES_SANTE,
]

# Comptes techniques gérés par le pôle production.
_TECH_ACCOUNTS = [
    F_COMPTES_PRODUITS,
    F_COMPTES_ASSUREURS,
    F_COMPTES_REASSUREURS,
    F_COMPTES_INTERMEDIAIRES,
]


def _perms(**kwargs) -> Dict[str, str]:
    return kwargs


def _with(features_levels: Dict[str, str], **overrides) -> Dict[str, str]:
    merged = dict(features_levels)
    merged.update(overrides)
    return merged


# --- Matrice par profil -----------------------------------------------------
# E = édition, K = contrôle (validation/conformité), C = consultation.

# Pôle technique — production / sinistres / supervision financière.
_SUPERVISEUR_TECHNIQUE = _perms(
    **{f: E for f in _TECH_ACCOUNTS},
    **{f: E for f in _FINANCE_FLOWS if f != F_PAIEMENT_SINISTRE},
    **{f: E for f in (F_PRODUCTION, F_SINISTRES)},
    **{f: C for f in (F_PAIEMENT_SINISTRE, F_ALERTE_SOS, F_FACTURATION_MEDICALE)},
)

_AGENT_PRODUCTION = _perms(
    **{f: C for f in _TECH_ACCOUNTS},
    **{f: E for f in _FINANCE_FLOWS if f not in (F_ENCAISSEMENT_QUOTE_PART_SINISTRE, F_PAIEMENT_SINISTRE)},
    **{f: C for f in (F_SINISTRES, F_ENCAISSEMENT_QUOTE_PART_SINISTRE, F_PAIEMENT_SINISTRE, F_FACTURATION_MEDICALE)},
    **{F_PRODUCTION: E},
)

_AGENT_CONFORMITE_PRODUCTION = _perms(
    **{f: K for f in _TECH_ACCOUNTS},
    **{f: K for f in _FINANCE_FLOWS if f not in (F_ENCAISSEMENT_QUOTE_PART_SINISTRE, F_PAIEMENT_SINISTRE)},
    **{f: C for f in (F_SINISTRES, F_ENCAISSEMENT_QUOTE_PART_SINISTRE, F_PAIEMENT_SINISTRE, F_FACTURATION_MEDICALE)},
    **{F_PRODUCTION: K},
)

_AGENT_SINISTRE = _perms(
    **{f: C for f in _TECH_ACCOUNTS},
    **{f: C for f in (F_PRODUCTION, F_ENCAISSEMENT_PRIME, F_REMBOURSEMENT, F_PAIEMENT_SINISTRE, F_ALERTE_SOS, F_FACTURATION_MEDICALE)},
    **{F_SINISTRES: E},
)

_AGENT_CONFORMITE_SINISTRE = _perms(
    **{f: C for f in _TECH_ACCOUNTS},
    **{f: C for f in _FINANCE_FLOWS if f != F_ENCAISSEMENT_QUOTE_PART_SINISTRE},
    **{f: C for f in (F_PRODUCTION,)},
    **{f: K for f in (F_SINISTRES, F_ENCAISSEMENT_QUOTE_PART_SINISTRE, F_ALERTE_SOS, F_FACTURATION_MEDICALE)},
)

# Pôle affaires médicales.
_SUPERVISEUR_AFFAIRES_MEDICALES = _perms(
    **{f: C for f in (F_PRODUCTION, F_SINISTRES, F_PAIEMENT_SINISTRE, F_BULLETIN_SORTIE)},
    **{f: E for f in _MEDICAL_ACCOUNTS},
    **{f: E for f in (F_ALERTE_SOS, F_PRISE_EN_CHARGE, F_HOSPITALISATION, F_RAPATRIEMENT)},
    **{f: K for f in (F_RAPPORT_MEDICAL, F_FACTURATION_MEDICALE)},
)

_AGENT_MEDICAL_MHC = _with(
    _SUPERVISEUR_AFFAIRES_MEDICALES,
    **{f: C for f in _MEDICAL_ACCOUNTS},
)

_AGENT_CONFORMITE_MEDICAL = _perms(
    **{f: C for f in (F_PRODUCTION, F_SINISTRES, F_PAIEMENT_SINISTRE)},
    **{f: K for f in _MEDICAL_ACCOUNTS},
    **{f: C for f in (F_ALERTE_SOS, F_PRISE_EN_CHARGE, F_BULLETIN_SORTIE, F_HOSPITALISATION, F_RAPATRIEMENT, F_RAPPORT_MEDICAL)},
    **{F_FACTURATION_MEDICALE: K},
)

# Pôle comptabilité et finances.
_SUPERVISEUR_COMPTABLE = _perms(
    **{f: C for f in _TECH_ACCOUNTS + _MEDICAL_ACCOUNTS},
    **{f: C for f in (F_PRODUCTION, F_SINISTRES)},
    **{F_FACTURATION_MEDICALE: K},  # valide comptablement les factures hospitalières
    **{f: E for f in _FINANCE_FLOWS},
)

_AGENT_COMPTABLE_MH = dict(_SUPERVISEUR_COMPTABLE)

_AGENT_CONFORMITE_COMPTABLE = _perms(
    **{f: C for f in _TECH_ACCOUNTS + _MEDICAL_ACCOUNTS},
    **{f: C for f in (F_PRODUCTION, F_SINISTRES, F_FACTURATION_MEDICALE)},
    **{f: K for f in _FINANCE_FLOWS},
)

# Profils externes — assureur / intermédiaire / réassureur.
_AGENT_PRODUCTION_PARTENAIRE = _perms(
    **{f: C for f in (F_SINISTRES, F_ENCAISSEMENT_PRIME, F_REMBOURSEMENT, F_PAIEMENT_SINISTRE)},
    **{F_PRODUCTION: E},
)

_ASSISTANT_SOUSCRIPTION = _perms(**{F_PRODUCTION: E})

_AGENT_SINISTRE_PARTENAIRE = _perms(
    **{f: C for f in (F_PRODUCTION, F_ENCAISSEMENT_PRIME, F_REMBOURSEMENT, F_PAIEMENT_SINISTRE)},
    **{F_SINISTRES: E},
)

_AGENT_COMPTABLE_PARTENAIRE = _perms(
    **{f: C for f in (F_PRODUCTION, F_SINISTRES, F_FACTURATION_MEDICALE)},
    **{f: E for f in (F_ENCAISSEMENT_PRIME, F_REMBOURSEMENT, F_PAIEMENT_SINISTRE)},
)

_AGENT_MEDICAL_ASSUREUR = _perms(
    **{f: C for f in (F_PRISE_EN_CHARGE, F_BULLETIN_SORTIE, F_HOSPITALISATION, F_RAPATRIEMENT, F_RAPPORT_MEDICAL, F_FACTURATION_MEDICALE)},
)

_AGENT_VERIFICATEUR_REASSUREUR = _perms(
    **{f: C for f in (F_SINISTRES, F_ENCAISSEMENT_PRIME, F_REMBOURSEMENT, F_ENCAISSEMENT_QUOTE_PART_SINISTRE)},
    **{F_PRODUCTION: E},
)

# Partenaires de santé.
_AGENT_MEDICAL_PARTENAIRE = _perms(
    **{f: E for f in (F_PRISE_EN_CHARGE, F_BULLETIN_SORTIE, F_HOSPITALISATION, F_RAPATRIEMENT, F_RAPPORT_MEDICAL)},
    **{F_FACTURATION_MEDICALE: C},
)

_AGENT_ACCUEIL_PARTENAIRE = _perms(
    **{f: C for f in (F_PRISE_EN_CHARGE, F_BULLETIN_SORTIE, F_HOSPITALISATION, F_RAPATRIEMENT, F_FACTURATION_MEDICALE)},
    **{F_ALERTE_SOS: E},
)

_AGENT_COMPTABLE_PARTENAIRE_SANTE = _perms(**{F_FACTURATION_MEDICALE: E})

# TPA — lecture seule, scopée aux hôpitaux du réseau (portail /tpa).
_AGENT_SINISTRE_TPA = _perms(
    **{f: C for f in (F_ALERTE_SOS, F_SINISTRES, F_PRISE_EN_CHARGE, F_HOSPITALISATION, F_BULLETIN_SORTIE, F_RAPATRIEMENT)},
)
_AGENT_MEDICAL_TPA = _perms(
    **{f: C for f in (F_PRISE_EN_CHARGE, F_BULLETIN_SORTIE, F_HOSPITALISATION, F_RAPATRIEMENT, F_RAPPORT_MEDICAL)},
)
_AGENT_COMPTABLE_TPA = _perms(
    **{f: C for f in (F_SINISTRES, F_FACTURATION_MEDICALE, F_PAIEMENT_SINISTRE, F_ENCAISSEMENT_QUOTE_PART_SINISTRE)},
)

# Médecin-conseil : première validation de la chaîne médicale.
_MEDECIN_CONSEIL = _perms(
    **{f: E for f in (F_ALERTE_SOS, F_PRISE_EN_CHARGE, F_RAPATRIEMENT)},
    **{f: K for f in (F_HOSPITALISATION, F_RAPPORT_MEDICAL, F_FACTURATION_MEDICALE)},
    **{F_BULLETIN_SORTIE: C},
)

# Vue d'ensemble pour l'administrateur d'un établissement de santé.
_HOSPITAL_ADMIN = _perms(
    **{f: C for f in (F_ALERTE_SOS, F_PRISE_EN_CHARGE, F_BULLETIN_SORTIE, F_HOSPITALISATION, F_RAPATRIEMENT, F_RAPPORT_MEDICAL, F_FACTURATION_MEDICALE)},
)

# Opérateur SOS — centre d'alertes urgences : traite les alertes en temps réel
# (notes, statut médical, transfert, orientation). La prise en charge reste
# réservée au pôle médical (matrice F_PRISE_EN_CHARGE).
_SOS_OPERATOR = _perms(
    **{F_ALERTE_SOS: E},
    **{f: C for f in (F_SINISTRES, F_PRISE_EN_CHARGE, F_HOSPITALISATION, F_BULLETIN_SORTIE, F_RAPATRIEMENT)},
)

ROLE_PERMISSIONS: Dict[str, Dict[str, str]] = {
    # Internes MHC
    "sos_operator": _SOS_OPERATOR,
    "superviseur_technique": _SUPERVISEUR_TECHNIQUE,
    "production_agent": _AGENT_PRODUCTION,
    "agent_conformite_production": _AGENT_CONFORMITE_PRODUCTION,
    "agent_sinistre_mh": _AGENT_SINISTRE,
    "agent_conformite_sinistre": _AGENT_CONFORMITE_SINISTRE,
    "superviseur_affaires_medicales": _SUPERVISEUR_AFFAIRES_MEDICALES,
    "agent_medical_mhc": _AGENT_MEDICAL_MHC,
    "agent_conformite_medical": _AGENT_CONFORMITE_MEDICAL,
    "superviseur_comptable": _SUPERVISEUR_COMPTABLE,
    "agent_comptable_mh": _AGENT_COMPTABLE_MH,
    "agent_conformite_comptable": _AGENT_CONFORMITE_COMPTABLE,
    # Externes — assureur / intermédiaire / réassureur
    "agent_production_assureur": _AGENT_PRODUCTION_PARTENAIRE,
    "agent_production_courtier": _AGENT_PRODUCTION_PARTENAIRE,
    "assistant_souscription": _ASSISTANT_SOUSCRIPTION,
    "agent_sinistre_assureur": _AGENT_SINISTRE_PARTENAIRE,
    "agent_sinistre_courtier": _AGENT_SINISTRE_PARTENAIRE,
    "agent_comptable_assureur": _AGENT_COMPTABLE_PARTENAIRE,
    "agent_comptable_courtier": _AGENT_COMPTABLE_PARTENAIRE,
    "agent_medical_assureur": _AGENT_MEDICAL_ASSUREUR,
    "agent_verificateur_reassureur": _AGENT_VERIFICATEUR_REASSUREUR,
    # Externes — TPA (réseau d'hôpitaux, lecture seule)
    "agent_sinistre_tpa": _AGENT_SINISTRE_TPA,
    "agent_medical_tpa": _AGENT_MEDICAL_TPA,
    "agent_comptable_tpa": _AGENT_COMPTABLE_TPA,
    # Partenaires de santé
    "medecin_hopital": _AGENT_MEDICAL_PARTENAIRE,
    "agent_reception_hopital": _AGENT_ACCUEIL_PARTENAIRE,
    "agent_comptable_hopital": _AGENT_COMPTABLE_PARTENAIRE_SANTE,
    "hospital_admin": _HOSPITAL_ADMIN,
    # Médecin-conseil
    "medecin_referent_mh": _MEDECIN_CONSEIL,
    # Assuré / médecin legacy : aucun accès back-office
    "user": {},
    "doctor": {},
}

ROLE_LABELS: Dict[str, str] = {
    "admin": "Administrateur MHC",
    "sos_operator": "Opérateur SOS",
    "superviseur_technique": "Superviseur technique",
    "production_agent": "Agent de production",
    "agent_conformite_production": "Agent conformité production",
    "agent_sinistre_mh": "Agent sinistre",
    "agent_conformite_sinistre": "Agent conformité sinistre",
    "superviseur_affaires_medicales": "Superviseur affaires médicales",
    "agent_medical_mhc": "Agent médical MHC",
    "agent_conformite_medical": "Agent conformité médical",
    "superviseur_comptable": "Superviseur comptabilité et finances",
    "agent_comptable_mh": "Agent comptable",
    "agent_conformite_comptable": "Agent conformité comptable",
    "agent_production_assureur": "Agent de production (assureur)",
    "agent_production_courtier": "Agent de production (intermédiaire)",
    "assistant_souscription": "Assistant de souscription",
    "agent_sinistre_assureur": "Agent sinistre (assureur)",
    "agent_sinistre_courtier": "Agent sinistre (intermédiaire)",
    "agent_comptable_assureur": "Agent comptable (assureur)",
    "agent_comptable_courtier": "Agent comptable (intermédiaire)",
    "agent_comptable_hopital": "Agent comptable (partenaire santé)",
    "agent_medical_assureur": "Agent médical (assureur)",
    "agent_verificateur_reassureur": "Agent vérificateur (réassureur)",
    "agent_sinistre_tpa": "Agent sinistre (TPA)",
    "agent_medical_tpa": "Agent médical (TPA)",
    "agent_comptable_tpa": "Agent comptable (TPA)",
    "hospital_admin": "Administrateur partenaire santé",
    "medecin_hopital": "Agent médical (partenaire santé)",
    "agent_reception_hopital": "Agent d'accueil (partenaire santé)",
    "medecin_referent_mh": "Médecin-conseil",
    "doctor": "Médecin",
    "user": "Assuré",
}


# Profils MHC internes : ils accèdent aux vues globales du back-office.
# Les profils partenaires (assureur, intermédiaire, réassureur, partenaire
# santé) ont des droits « consultation » dans la matrice, mais uniquement
# sur le périmètre de leur organisation — ils passent par leurs portails
# scopés (assureur_production, assureur_sinistres, reassureur_portal,
# hospital_*) et jamais par les listes globales des routers admin_*.
# Rôles habilités à mener le parcours de souscription en lieu et place d'un voyageur
# (assistant de souscription, agents production internes et partenaires).
THIRD_PARTY_SUBSCRIPTION_ROLES = {
    "admin",
    "production_agent",
    "assistant_souscription",
    "superviseur_technique",
    "agent_production_assureur",
    "agent_production_courtier",
}


def can_act_for_third_party(role) -> bool:
    """Le rôle peut-il agir sur les données d'un voyageur (souscription pour un tiers) ?"""
    role_key = role.value if hasattr(role, "value") else str(role or "")
    return role_key.strip().lower() in THIRD_PARTY_SUBSCRIPTION_ROLES


INTERNAL_BACKOFFICE_ROLES = {
    "sos_operator",
    "superviseur_technique",
    "production_agent",
    "agent_conformite_production",
    "agent_sinistre_mh",
    "agent_conformite_sinistre",
    "superviseur_affaires_medicales",
    "agent_medical_mhc",
    "agent_conformite_medical",
    "superviseur_comptable",
    "agent_comptable_mh",
    "agent_conformite_comptable",
    "medecin_referent_mh",
}


def _normalize_level(level: Optional[str]) -> str:
    if not level:
        return LEVEL_NONE
    return level if level in _LEVEL_ORDER else LEVEL_NONE


def is_internal_backoffice_role(role: Optional[str]) -> bool:
    """Profil MHC interne (ou admin) — autorisé sur les vues globales du BO."""
    role_key = (role or "user").strip().lower()
    return role_key == "admin" or role_key in INTERNAL_BACKOFFICE_ROLES


def permissions_for_role(role: Optional[str]) -> Dict[str, str]:
    """Matrice effective d'un profil. `admin` reçoit toutes les fonctionnalités."""
    role_key = (role or "user").strip().lower()
    if role_key == "admin":
        return {f: LEVEL_EDITION for f in FEATURES}
    return dict(ROLE_PERMISSIONS.get(role_key, {}))


def permission_level(role: Optional[str], feature: str) -> str:
    return _normalize_level(permissions_for_role(role).get(feature))


def has_permission(role: Optional[str], feature: str, min_level: str = LEVEL_CONSULTATION) -> bool:
    return _LEVEL_ORDER[permission_level(role, feature)] >= _LEVEL_ORDER[_normalize_level(min_level)]


def require_permission(feature: str, min_level: str = LEVEL_CONSULTATION):
    """Dependency FastAPI : exige `feature` au niveau `min_level` (ou plus)."""
    # Import paresseux pour éviter la circularité avec app.api.v1.auth.
    from fastapi import Depends, HTTPException, status
    from app.api.v1.auth import get_current_user

    def _check(current_user=Depends(get_current_user)):
        role = getattr(current_user, "role", "user")
        if hasattr(role, "value"):
            role = role.value
        if not has_permission(str(role), feature, min_level):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission insuffisante : {feature} ({min_level}) requis.",
            )
        return current_user

    return _check


def require_bo_permission(feature: str, min_level: str = LEVEL_CONSULTATION):
    """Dependency FastAPI pour les vues GLOBALES du back-office (routers admin_*).

    Exige un profil MHC interne (ou admin) disposant de `feature` au niveau
    `min_level` dans la matrice. Les profils partenaires sont refusés même
    s'ils ont un droit en consultation : leur périmètre est leur organisation,
    servi par les portails scopés — pas par les listes globales.
    """
    from fastapi import Depends, HTTPException, status
    from app.api.v1.auth import get_current_user

    def _check(current_user=Depends(get_current_user)):
        role = getattr(current_user, "role", "user")
        if hasattr(role, "value"):
            role = role.value
        role = str(role or "user")
        if not is_internal_backoffice_role(role):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Accès réservé aux profils MHC internes.",
            )
        if not has_permission(role, feature, min_level):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission insuffisante : {feature} ({min_level}) requis.",
            )
        return current_user

    return _check


def require_backoffice():
    """Dependency FastAPI : tout profil MHC interne (ou admin), sans exigence de
    fonctionnalité particulière — pour les écrans transverses (reporting)."""
    from fastapi import Depends, HTTPException, status
    from app.api.v1.auth import get_current_user

    def _check(current_user=Depends(get_current_user)):
        role = getattr(current_user, "role", "user")
        if hasattr(role, "value"):
            role = role.value
        if not is_internal_backoffice_role(str(role or "user")):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Accès réservé aux profils MHC internes.",
            )
        return current_user

    return _check
