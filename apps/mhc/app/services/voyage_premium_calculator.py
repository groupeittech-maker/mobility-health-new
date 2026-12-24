"""
Calcul de prime voyage à partir de la grille tarifaire MHC (zone × tranche de durée).

Grille « Tarif MHC » : chaque cellule donne la **PUN** (Prime Unique Nette, FCFA,
hors taxes). La prime vendue est la **PNT = PUN × 1,85** (PUN + courtier 25 % +
MHC 50 % + marketing fees 10 %). La PUN se répartit : 80 % réassureur (Africa-Re),
20 % cédante (assureur).

Tranches : 1–7, 8–14, 15–30, 31–60, 61–90, 91–183 (6 mois), 184–366 (12 mois) jours.
Zones tarifaires (pays de destination) :
- AFRIQUE_CIMA : destination dans un État membre CIMA.
- MAGHREB : destination Maghreb (DZ, LY, MA, MR, TN).
- IN_AFRIQUE : autre destination africaine (hors CIMA et Maghreb).
- OUT_AFRIQUE : destination hors Afrique.

Surprimes âge réglementaires (sur la PNT) : 65–74 ans +50 %, 75–80 ans +100 %,
plus de 80 ans : pas de tarif automatique (étude médicale — erreur
``etude_medicale``). Les surprimes produit éventuelles ne s'appliquent qu'aux
mineurs (< 18 ans) ; les tranches seniors sont fixées par la grille.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Tuple, Union

# --- Grille MHC (FCFA) : PUN par zone × tranche de durée ---
GRILLE_PUN: Dict[str, Dict[str, int]] = {
    "AFRIQUE_CIMA": {
        "1_7": 5_400,
        "8_14": 8_300,
        "15_30": 11_900,
        "31_60": 16_600,
        "61_90": 22_500,
        "91_183": 31_900,
        "184_366": 35_500,
    },
    "MAGHREB": {
        "1_7": 7_700,
        "8_14": 10_800,
        "15_30": 15_400,
        "31_60": 21_500,
        "61_90": 29_200,
        "91_183": 41_500,
        "184_366": 46_100,
    },
    "OUT_AFRIQUE": {
        "1_7": 8_600,
        "8_14": 12_000,
        "15_30": 17_200,
        "31_60": 24_000,
        "61_90": 30_000,
        "91_183": 41_700,
        "184_366": 48_400,
    },
    "IN_AFRIQUE": {
        "1_7": 12_900,
        "8_14": 18_100,
        "15_30": 25_800,
        "31_60": 36_100,
        "61_90": 49_000,
        "91_183": 69_600,
        "184_366": 77_300,
    },
}

# Chargements sur la PUN (parts des intermédiaires) — PNT = PUN × (1 + somme)
TAUX_COURTIER_PCT = Decimal("25")
TAUX_MHC_PCT = Decimal("50")
TAUX_MARKETING_PCT = Decimal("10")
COEFFICIENT_PNT = (
    Decimal("1")
    + (TAUX_COURTIER_PCT + TAUX_MHC_PCT + TAUX_MARKETING_PCT) / Decimal("100")
)  # 1,85

# Répartition de la PUN (cession réassurance)
TAUX_AFRICA_RE_PCT = Decimal("80")
TAUX_CEDANTE_PCT = Decimal("20")

# Prime vendue (PNT) par zone × tranche — grille effective du moteur
GRILLE_PRIME: Dict[str, Dict[str, int]] = {
    zone: {
        tranche: int((Decimal(str(pun)) * COEFFICIENT_PNT).quantize(Decimal("1")))
        for tranche, pun in tranches.items()
    }
    for zone, tranches in GRILLE_PUN.items()
}

# Alias rétrocompat (admin / imports) : uniquement les primes
GRILLE_TARIFAIRE_BASE: Dict[str, Dict[str, int]] = GRILLE_PRIME

# (code_tranche, min_jours, max_jours) — ordre pour résolution
TRANCHES_DUREE: List[Tuple[str, int, int]] = [
    ("1_7", 1, 7),
    ("8_14", 8, 14),
    ("15_30", 15, 30),
    ("31_60", 31, 60),
    ("61_90", 61, 90),
    ("91_183", 91, 183),
    ("184_366", 184, 366),
]

ZONES_CANONIQUES: FrozenSet[str] = frozenset(GRILLE_PUN.keys())

# Ordre de priorité si un pays est rattaché à plusieurs zones (plus petit = prioritaire)
_CANONICAL_ZONE_PRIORITY: Dict[str, int] = {
    "AFRIQUE_CIMA": 10,
    "MAGHREB": 20,
    "IN_AFRIQUE": 30,
    "OUT_AFRIQUE": 40,
}

# --- Affectation statique pays (code ISO alpha-2) → zone tarifaire ---
# Repli quand aucun lien tarification_zone_pays n'existe en base.
PAYS_ZONE_CIMA: FrozenSet[str] = frozenset({
    "BJ", "BF", "CM", "CF", "KM", "CG", "CI", "GA",
    "GW", "GQ", "ML", "NE", "SN", "TD", "TG",
})
PAYS_ZONE_MAGHREB: FrozenSet[str] = frozenset({"DZ", "LY", "MA", "MR", "TN"})
PAYS_AFRIQUE: FrozenSet[str] = frozenset({
    "AO", "BF", "BI", "BJ", "BW", "CD", "CF", "CG", "CI", "CM", "CV", "DJ",
    "DZ", "EG", "EH", "ER", "ET", "GA", "GH", "GM", "GN", "GQ", "GW", "KE",
    "KM", "LR", "LS", "LY", "MA", "MG", "ML", "MR", "MU", "MW", "MZ", "NA",
    "NE", "NG", "RW", "SC", "SD", "SH", "SL", "SN", "SO", "SS", "ST", "SZ",
    "TD", "TG", "TN", "TZ", "UG", "ZA", "ZM", "ZW",
})


def zone_tarifaire_pour_code_iso(code_iso: Optional[str]) -> Optional[str]:
    """Zone tarifaire MHC d'un code ISO alpha-2 (repli sans base)."""
    if not code_iso:
        return None
    c = str(code_iso).strip().upper()
    if c in PAYS_ZONE_CIMA:
        return "AFRIQUE_CIMA"
    if c in PAYS_ZONE_MAGHREB:
        return "MAGHREB"
    if c in PAYS_AFRIQUE:
        return "IN_AFRIQUE"
    return "OUT_AFRIQUE"


def _pick_canonical_zone_code(codes: FrozenSet[str]) -> Optional[str]:
    valid = [c for c in codes if c in ZONES_CANONIQUES]
    if not valid:
        return None
    return min(valid, key=lambda c: _CANONICAL_ZONE_PRIORITY.get(c, 999))

CANONICAL_ZONE_DESCRIPTIONS_FR: Dict[str, str] = {
    "AFRIQUE_CIMA": "Afrique CIMA : destination dans un État membre de la CIMA",
    "MAGHREB": "Maghreb : destination Algérie, Libye, Maroc, Mauritanie ou Tunisie",
    "IN_AFRIQUE": "In Afrique : destination africaine hors CIMA et Maghreb",
    "OUT_AFRIQUE": "Out Afrique : destination hors du continent africain",
}

DUREE_MIN_VOYAGE = 1
DUREE_MAX_VOYAGE = 366

# Âge au-delà duquel aucun tarif automatique n'est délivré (étude médicale)
AGE_ETUDE_MEDICALE_MIN = 81

SurprimePctResolver = Callable[[int], Decimal]


class VoyagePremiumValidationError(ValueError):
    """Entrées invalides pour le calcul de prime voyage."""

    def __init__(self, message: str, code: str = "validation_error"):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class InsurancePremiumResult:
    """Résultat détaillé du calcul de prime."""

    tarif_base: Decimal  # Prime grille avant surprime âge (PNT de référence)
    frais_services: Decimal
    montant_surprime: Decimal
    tarif_total: Decimal  # prime + surprime + frais + taxes
    prime_totale: Decimal  # prime grille + surprime (sans frais ni frais services ni taxes)
    pct_surprime: Decimal
    zone_geographique: str
    tranche_duree_code: str
    duree_min_tranche: int
    duree_max_tranche: int
    duree_voyage: int
    age_voyageur: int
    taxes_total: Decimal = Decimal("0")
    taxes: List[Any] = field(default_factory=list)
    cout_police: Decimal = Decimal("0")  # Coût de Police forfaitaire (part MHC)
    pun: Decimal = Decimal("0")  # Prime Unique Nette (avant chargements, hors taxes)
    repartition: Dict[str, Decimal] = field(default_factory=dict)  # répartition PUN (clé → FCFA)


def _dec(x) -> Decimal:
    return Decimal(str(x))


def normalize_zone_code(zone: str) -> str:
    if not zone or not str(zone).strip():
        raise VoyagePremiumValidationError("Zone géographique vide.", "zone_vide")
    return str(zone).strip().upper().replace(" ", "_")


def duree_tranche(duree_jours: int) -> Optional[Tuple[str, int, int]]:
    """Retourne (code, min, max) si la durée est couverte, sinon None."""
    if duree_jours < DUREE_MIN_VOYAGE or duree_jours > DUREE_MAX_VOYAGE:
        return None
    for code, lo, hi in TRANCHES_DUREE:
        if lo <= duree_jours <= hi:
            return (code, lo, hi)
    return None


def tarif_pun_grille(zone_normalisee: str, tranche_code: str) -> Decimal:
    """PUN (FCFA) pour une zone × tranche."""
    zone_p = GRILLE_PUN.get(zone_normalisee)
    if not zone_p:
        raise VoyagePremiumValidationError(
            f"Zone inconnue : {zone_normalisee}. "
            f"Valeurs acceptées : {', '.join(sorted(ZONES_CANONIQUES))}.",
            "zone_inconnue",
        )
    if tranche_code not in zone_p:
        raise VoyagePremiumValidationError(
            f"Tranche de durée inconnue : {tranche_code}.",
            "tranche_inconnue",
        )
    return _dec(zone_p[tranche_code])


def repartition_pun(pun: Decimal) -> Dict[str, Decimal]:
    """Répartition tarifaire de la PUN : 80 % Africa-Re, 20 % cédante, et
    chargements courtier 25 % / MHC 50 % / marketing 10 % (assiette = PUN)."""
    return {
        "pun": pun.quantize(Decimal("0.01")),
        "africa_re": (pun * TAUX_AFRICA_RE_PCT / Decimal("100")).quantize(Decimal("0.01")),
        "cedante": (pun * TAUX_CEDANTE_PCT / Decimal("100")).quantize(Decimal("0.01")),
        "courtier": (pun * TAUX_COURTIER_PCT / Decimal("100")).quantize(Decimal("0.01")),
        "mhc": (pun * TAUX_MHC_PCT / Decimal("100")).quantize(Decimal("0.01")),
        "marketing_fees": (pun * TAUX_MARKETING_PCT / Decimal("100")).quantize(Decimal("0.01")),
    }


def tarif_prime_grille(zone_normalisee: str, tranche_code: str) -> Decimal:
    zone_p = GRILLE_PRIME.get(zone_normalisee)
    if not zone_p:
        raise VoyagePremiumValidationError(
            f"Zone inconnue : {zone_normalisee}. "
            f"Valeurs acceptées : {', '.join(sorted(ZONES_CANONIQUES))}.",
            "zone_inconnue",
        )
    if tranche_code not in zone_p:
        raise VoyagePremiumValidationError(
            f"Tranche de durée inconnue : {tranche_code}.",
            "tranche_inconnue",
        )
    return _dec(zone_p[tranche_code])


def frais_services_depuis_prime(
    prime_apres_surprime: Decimal,
    frais_services_pct: Optional[Decimal] = None,
) -> Decimal:
    """% de la prime totale (grille + surprime), arrondi à 2 décimales."""
    from app.core.tarification_defaults import FRAIS_SERVICES_SUR_PRIME_PCT

    if prime_apres_surprime < 0:
        raise VoyagePremiumValidationError(
            "La prime après surprime ne peut pas être négative.",
            "prime_negative",
        )
    pct = frais_services_pct if frais_services_pct is not None else FRAIS_SERVICES_SUR_PRIME_PCT
    return (prime_apres_surprime * pct / Decimal("100")).quantize(Decimal("0.01"))


def tarif_base_grille(zone_normalisee: str, tranche_code: str) -> Decimal:
    """Prime grille seule (avant surprime) — compatibilité."""
    return tarif_prime_grille(zone_normalisee, tranche_code)


def default_surprime_pct_resolver(age: int) -> Decimal:
    """Surprimes âge réglementaires grille MHC : 65–74 = +50 %, 75–80 = +100 %.
    Mineurs : valeur par défaut métier. > 80 : étude médicale (bloqué en amont)."""
    from app.core.tarification_defaults import DEFAULT_SURPRIME_MOINS_18_PCT

    if 18 <= age <= 64:
        return Decimal("0")
    if age < 18:
        return DEFAULT_SURPRIME_MOINS_18_PCT
    if 65 <= age <= 74:
        return Decimal("50")
    if 75 <= age <= 80:
        return Decimal("100")
    return Decimal("0")


def surprime_resolver_from_optional_pcts(
    *,
    surprime_moins_18_pct: Optional[Decimal] = None,
    surprime_70_75_pct: Optional[Decimal] = None,
    surprime_76_80_pct: Optional[Decimal] = None,
    surprime_81_89_pct: Optional[Decimal] = None,
    surprime_hors_standard_pct: Optional[Decimal] = None,
) -> SurprimePctResolver:
    """
    Même logique que le produit. Les tranches seniors 65–74 (+50 %) et 75–80 (+100 %)
    sont réglementaires ; seule la surprime mineur reste paramétrable.
    """
    from app.core.tarification_defaults import DEFAULT_SURPRIME_MOINS_18_PCT

    def _pick(optional: Optional[Decimal], band_default: Decimal) -> Decimal:
        if optional is not None:
            return optional
        if surprime_hors_standard_pct is not None:
            return surprime_hors_standard_pct
        return band_default

    def resolver(age: int) -> Decimal:
        if 18 <= age <= 64:
            return Decimal("0")
        if age < 18:
            return _pick(surprime_moins_18_pct, DEFAULT_SURPRIME_MOINS_18_PCT)
        if 65 <= age <= 74:
            return Decimal("50")
        if 75 <= age <= 80:
            return Decimal("100")
        return Decimal("0")

    return resolver


def calculateInsurancePremium(
    zone_geographique: str,
    duree_voyage: int,
    age_voyageur: int,
    *,
    surprime_resolver: Optional[SurprimePctResolver] = None,
    frais_services_pct: Optional[Decimal] = None,
    taxes: Optional[List[Any]] = None,
    cout_police: Optional[Decimal] = None,
) -> InsurancePremiumResult:
    """
    Calcule PNT (PUN × 1,85), surprime (sur la PNT), Coût de Police (forfait),
    Taxe et taxes additionnelles (% sur Prime Nette + Coût de Police) puis total.

    - zone_geographique : AFRIQUE_CIMA | MAGHREB | IN_AFRIQUE | OUT_AFRIQUE
    - duree_voyage : 1 à 366 jours
    - age_voyageur : entier raisonnable (0–120) ; ≥ 81 → erreur ``etude_medicale``
    - surprime_resolver(age) -> % à appliquer sur la prime de grille (0 = tarif normal)
    - frais_services_pct : % « Taxe » sur (prime totale + coût de police) ; la grille
      MHC intègre déjà les chargements dans la PNT — passer 0 depuis le devis
    - taxes : liste d'objets avec .nom et .taux_pct (même base)
    - cout_police : montant forfaitaire (défaut 0)
    """
    z = normalize_zone_code(zone_geographique)
    if z not in ZONES_CANONIQUES:
        raise VoyagePremiumValidationError(
            f"Zone inconnue : {zone_geographique!r}. "
            f"Attendu : {', '.join(sorted(ZONES_CANONIQUES))}.",
            "zone_inconnue",
        )

    if duree_voyage < 0:
        raise VoyagePremiumValidationError(
            "La durée du voyage ne peut pas être négative.",
            "duree_negative",
        )
    if duree_voyage == 0:
        raise VoyagePremiumValidationError(
            "La durée du voyage doit être d'au moins 1 jour.",
            "duree_zero",
        )

    band = duree_tranche(duree_voyage)
    if band is None:
        raise VoyagePremiumValidationError(
            f"Durée {duree_voyage} j hors plage supportée ({DUREE_MIN_VOYAGE}–{DUREE_MAX_VOYAGE} j).",
            "duree_hors_plage",
        )

    tranche_code, dmin, dmax = band

    if age_voyageur < 0:
        raise VoyagePremiumValidationError("Âge invalide (négatif).", "age_negatif")
    if age_voyageur > 120:
        raise VoyagePremiumValidationError(
            "Âge invalide (supérieur à 120).", "age_invalide"
        )
    if age_voyageur >= AGE_ETUDE_MEDICALE_MIN:
        raise VoyagePremiumValidationError(
            "Pas de tarif automatique au-delà de 80 ans : "
            "souscription sur étude médicale.",
            "etude_medicale",
        )

    pun = tarif_pun_grille(z, tranche_code)
    prime_base = tarif_prime_grille(z, tranche_code)
    resolver = surprime_resolver or default_surprime_pct_resolver
    pct = resolver(age_voyageur)
    if pct < 0:
        raise VoyagePremiumValidationError(
            "Le pourcentage de surprime ne peut pas être négatif.",
            "surprime_negative",
        )

    montant_surprime = (prime_base * (pct / Decimal("100"))).quantize(Decimal("0.01"))
    prime_totale = (prime_base + montant_surprime).quantize(Decimal("0.01"))
    cp = Decimal(str(cout_police)) if cout_police is not None else Decimal("0")
    if cp < 0:
        raise VoyagePremiumValidationError(
            "Le coût de police ne peut pas être négatif.",
            "cout_police_negatif",
        )
    base_taxable = (prime_totale + cp).quantize(Decimal("0.01"))
    frais = frais_services_depuis_prime(base_taxable, frais_services_pct)

    taxes_total = Decimal("0")
    taxes_detail: List[Dict[str, Any]] = []
    for taxe in (taxes or []):
        taux = Decimal(str(getattr(taxe, "taux_pct", 0)))
        montant_taxe = (base_taxable * taux / Decimal("100")).quantize(Decimal("0.01"))
        taxes_total += montant_taxe
        taxes_detail.append({
            "nom": getattr(taxe, "nom", "Taxe"),
            "taux_pct": float(taux),
            "montant": montant_taxe,
        })

    total = (prime_totale + cp + frais + taxes_total).quantize(Decimal("0.01"))

    return InsurancePremiumResult(
        tarif_base=prime_base,
        pun=pun,
        repartition=repartition_pun(pun),
        frais_services=frais,
        montant_surprime=montant_surprime,
        tarif_total=total,
        prime_totale=prime_totale,
        pct_surprime=pct.quantize(Decimal("0.01")),
        zone_geographique=z,
        tranche_duree_code=tranche_code,
        duree_min_tranche=dmin,
        duree_max_tranche=dmax,
        duree_voyage=duree_voyage,
        age_voyageur=age_voyageur,
        taxes_total=taxes_total,
        taxes=taxes_detail,
        cout_police=cp,
    )


def resolve_canonical_voyage_zone_code(
    db,
    destination_country_id: Optional[int],
    zone_code: Optional[str],
) -> Optional[str]:
    """
    Zone « pays de destination seul » : liens `tarification_zone_pays` actifs,
    sinon repli sur l'affectation statique ISO (``zone_tarifaire_pour_code_iso``).
    """
    if zone_code:
        try:
            z = normalize_zone_code(zone_code)
        except VoyagePremiumValidationError:
            return None
        if z in ZONES_CANONIQUES:
            return z

    if destination_country_id is None:
        return None

    from app.models.destination import DestinationCountry
    from app.models.tarification import TarificationZone, TarificationZonePays

    rows = (
        db.query(TarificationZonePays, TarificationZone)
        .join(TarificationZone, TarificationZone.id == TarificationZonePays.zone_id)
        .filter(
            TarificationZonePays.destination_country_id == destination_country_id,
            TarificationZone.est_actif == True,  # noqa: E712
        )
        .all()
    )
    acc: set[str] = set()
    for _link, row in rows:
        if not row.code:
            continue
        try:
            z = normalize_zone_code(row.code)
        except VoyagePremiumValidationError:
            continue
        if z in ZONES_CANONIQUES:
            acc.add(z)
    canon = _pick_canonical_zone_code(frozenset(acc))
    if canon:
        return canon

    # Repli : code ISO du pays de destination
    country = db.query(DestinationCountry).filter(
        DestinationCountry.id == destination_country_id
    ).first()
    return zone_tarifaire_pour_code_iso(getattr(country, "code", None)) if country else None


def resolve_tarification_zone_id_for_destination_country(db, destination_country_id: int) -> Optional[int]:
    """
    `tarification_zones.id` aligné sur la zone canonique retenue pour le pays (grilles SQL).
    """
    from app.models.tarification import TarificationZone, TarificationZonePays

    rows = (
        db.query(TarificationZone.id, TarificationZone.code)
        .join(TarificationZonePays, TarificationZonePays.zone_id == TarificationZone.id)
        .filter(
            TarificationZonePays.destination_country_id == destination_country_id,
            TarificationZone.est_actif == True,  # noqa: E712
        )
        .all()
    )
    pairs: List[Tuple[int, str]] = []
    acc: set[str] = set()
    for zid, code in rows:
        if not code:
            continue
        try:
            c = normalize_zone_code(code)
        except VoyagePremiumValidationError:
            continue
        if c in ZONES_CANONIQUES:
            pairs.append((zid, c))
            acc.add(c)
    canon = _pick_canonical_zone_code(frozenset(acc))
    if not canon:
        return None
    for zid, c in pairs:
        if c == canon:
            return zid
    return None


def resolve_voyage_tariff_zone_code(
    db,
    residence_country_id: Optional[int],
    destination_country_id: Optional[int],
    zone_code: Optional[str],
) -> Optional[str]:
    """
    Code zone tarifaire MHC — déterminé par le seul pays de destination
    (AFRIQUE_CIMA / MAGHREB / IN_AFRIQUE / OUT_AFRIQUE). ``residence_country_id``
    est conservé pour compatibilité de signature.
    """
    return resolve_canonical_voyage_zone_code(db, destination_country_id, zone_code)
