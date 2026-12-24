"""
Surprimes âge par défaut (% additionnels sur la prime de base 18–69 ans),
alignés grille voyage + fiche tarifaire Mobility Health Care (FCFA).

Si les champs `surprime_*_pct` du produit sont NULL, ces valeurs s’appliquent.
"""
from decimal import Decimal

# % sur tarif de base (même logique que calculateInsurancePremium)
DEFAULT_SURPRIME_MOINS_18_PCT = Decimal("30")
# Tranches seniors réglementaires grille MHC (appliquées à la PNT)
DEFAULT_SURPRIME_65_74_PCT = Decimal("50")
DEFAULT_SURPRIME_75_80_PCT = Decimal("100")
# Conservés pour compatibilité (anciennes fiches produits / matrice SQL).
DEFAULT_SURPRIME_70_75_PCT = Decimal("2")
DEFAULT_SURPRIME_76_80_PCT = Decimal("2.5")
DEFAULT_SURPRIME_81_89_PCT = Decimal("4")

# Grille voyage JSON : frais de services = ce % de la prime après surprime âge
FRAIS_SERVICES_SUR_PRIME_PCT = Decimal("15")

# Multiplicateurs pour repli grille SQL (prix réf. × coeff)
DEFAULT_COEFFICIENT_MOINS_18 = Decimal("1.30")
DEFAULT_COEFFICIENT_70_75 = Decimal("1.02")
DEFAULT_COEFFICIENT_76_80 = Decimal("1.025")
DEFAULT_COEFFICIENT_81_89 = Decimal("1.04")

# Libellés lignes matrice primes (admin)
ZONE_ROW_LABELS_FR = {
    "AFRIQUE_CIMA": "Afrique CIMA",
    "MAGHREB": "Maghreb",
    "OUT_AFRIQUE": "Out Afrique",
    "IN_AFRIQUE": "In Afrique",
}

DURATION_BAND_LABELS_FR = {
    "1_7": "7 jours",
    "8_14": "14 jours",
    "15_30": "30 jours",
    "31_60": "60 jours",
    "61_90": "90 jours",
    "91_183": "6 mois",
    "184_366": "12 mois",
}
