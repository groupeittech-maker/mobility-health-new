"""Grille tarifaire MHC (PUN/PNT) — zones, tranches, surprimes, répartition.

Référence : « Tarif MHC » (PDF) — PNT = PUN × 1,85 ; PUN répartie 80 % Africa-Re /
20 % cédante ; surprimes âge 65–74 +50 %, 75–80 +100 %, > 80 étude médicale.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core.courtier_country import resolve_courtier_for_pays
from app.core.enums import Role
from app.core.security import get_password_hash
from app.models.assureur import Assureur
from app.models.courtier import Courtier
from app.models.destination import DestinationCountry
from app.models.souscription import Souscription
from app.models.user import User
from app.services.voyage_premium_calculator import (
    COEFFICIENT_PNT,
    GRILLE_PUN,
    GRILLE_PRIME,
    VoyagePremiumValidationError,
    calculateInsurancePremium,
    duree_tranche,
    repartition_pun,
    resolve_canonical_voyage_zone_code,
    zone_tarifaire_pour_code_iso,
)


# ---------------------------------------------------------------------------
# Grille PUN / PNT
# ---------------------------------------------------------------------------

def test_grille_pun_valeurs_reference():
    """Quelques cellules exactes de la grille PDF (PUN)."""
    assert GRILLE_PUN["AFRIQUE_CIMA"]["1_7"] == 5_400
    assert GRILLE_PUN["MAGHREB"]["61_90"] == 29_200
    assert GRILLE_PUN["OUT_AFRIQUE"]["184_366"] == 48_400
    assert GRILLE_PUN["IN_AFRIQUE"]["91_183"] == 69_600


def test_pnt_egal_pun_x_1_85():
    """PNT = PUN × 1,85 sur toute la grille (vérifié contre le PDF)."""
    assert COEFFICIENT_PNT == Decimal("1.85")
    # PNT PDF attendues pour quelques cellules
    attendus = {
        ("AFRIQUE_CIMA", "1_7"): 9_990,
        ("AFRIQUE_CIMA", "91_183"): 59_015,
        ("MAGHREB", "8_14"): 19_980,
        ("OUT_AFRIQUE", "15_30"): 31_820,
        ("IN_AFRIQUE", "184_366"): 143_005,
    }
    for (zone, tranche), pnt in attendus.items():
        assert GRILLE_PRIME[zone][tranche] == pnt, f"{zone}/{tranche}"
        assert GRILLE_PUN[zone][tranche] * Decimal("1.85") == Decimal(pnt)


def test_tranches_bornes():
    assert duree_tranche(7)[0] == "1_7"
    assert duree_tranche(8)[0] == "8_14"
    assert duree_tranche(14)[0] == "8_14"
    assert duree_tranche(15)[0] == "15_30"
    assert duree_tranche(30)[0] == "15_30"
    assert duree_tranche(31)[0] == "31_60"
    assert duree_tranche(60)[0] == "31_60"
    assert duree_tranche(61)[0] == "61_90"
    assert duree_tranche(90)[0] == "61_90"
    assert duree_tranche(91)[0] == "91_183"
    assert duree_tranche(183)[0] == "91_183"
    assert duree_tranche(184)[0] == "184_366"
    assert duree_tranche(366)[0] == "184_366"
    assert duree_tranche(367) is None
    assert duree_tranche(0) is None


def test_calcul_total_reference_18_64():
    r = calculateInsurancePremium(
        "AFRIQUE_CIMA", 7, 40,
        frais_services_pct=Decimal("0"), taxes=[], cout_police=0,
    )
    assert r.pun == Decimal("5400")
    assert r.tarif_base == Decimal("9990")
    assert r.tarif_total == Decimal("9990")
    assert r.montant_surprime == Decimal("0")
    assert r.tranche_duree_code == "1_7"


def test_surprime_65_74_appliquee_sur_pnt():
    """PDF : CIMA 7 j à 50 % de surprime = 14 985 (PNT 9 990 × 1,5)."""
    r = calculateInsurancePremium(
        "AFRIQUE_CIMA", 7, 70,
        frais_services_pct=Decimal("0"), taxes=[], cout_police=0,
    )
    assert r.pct_surprime == Decimal("50")
    assert r.tarif_total == Decimal("14985.00")


def test_surprime_75_80_appliquee_sur_pnt():
    """PDF : CIMA 7 j à 100 % de surprime = 19 980 (PNT 9 990 × 2)."""
    r = calculateInsurancePremium(
        "AFRIQUE_CIMA", 7, 76,
        frais_services_pct=Decimal("0"), taxes=[], cout_police=0,
    )
    assert r.pct_surprime == Decimal("100")
    assert r.tarif_total == Decimal("19980.00")


@pytest.mark.parametrize("age", [81, 85, 100])
def test_plus_de_80_ans_etude_medicale(age):
    with pytest.raises(VoyagePremiumValidationError) as exc:
        calculateInsurancePremium("MAGHREB", 30, age)
    assert exc.value.code == "etude_medicale"


def test_repartition_pun_80_20_et_chargements():
    rep = repartition_pun(Decimal("5400"))
    assert rep["pun"] == Decimal("5400.00")
    assert rep["africa_re"] == Decimal("4320.00")
    assert rep["cedante"] == Decimal("1080.00")
    assert rep["courtier"] == Decimal("1350.00")
    assert rep["mhc"] == Decimal("2700.00")
    assert rep["marketing_fees"] == Decimal("540.00")
    # PNT = PUN + 85 %
    total = rep["pun"] + rep["courtier"] + rep["mhc"] + rep["marketing_fees"]
    assert total == Decimal("9990.00")


# ---------------------------------------------------------------------------
# Zones de destination
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "iso,zone",
    [
        ("SN", "AFRIQUE_CIMA"), ("CI", "AFRIQUE_CIMA"), ("CG", "AFRIQUE_CIMA"),
        ("MA", "MAGHREB"), ("DZ", "MAGHREB"), ("TN", "MAGHREB"),
        ("NG", "IN_AFRIQUE"), ("CD", "IN_AFRIQUE"), ("ZA", "IN_AFRIQUE"), ("EG", "IN_AFRIQUE"),
        ("FR", "OUT_AFRIQUE"), ("CN", "OUT_AFRIQUE"), ("US", "OUT_AFRIQUE"),
    ],
)
def test_zone_par_code_iso(iso, zone):
    assert zone_tarifaire_pour_code_iso(iso) == zone


def test_resolution_zone_repli_iso_en_base(db):
    """Sans lien tarification_zone_pays : repli sur la cartographie ISO."""
    pays = DestinationCountry(code="SN", nom="Sénégal", est_actif=True)
    db.add(pays)
    db.commit()
    assert resolve_canonical_voyage_zone_code(db, pays.id, None) == "AFRIQUE_CIMA"


# ---------------------------------------------------------------------------
# Chaîne API : souscription tarifée par la grille
# ---------------------------------------------------------------------------

def _mk_user(db, *, email, username, password="secret123", pays_residence=None, **kw):
    user = User(
        email=email,
        username=username,
        hashed_password=get_password_hash(password),
        full_name=username,
        role=Role.USER,
        is_active=True,
        email_verified=True,
        pays_residence=pays_residence,
        **kw,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _mk_courtier(db, pays):
    assureur = Assureur(nom=f"Assureur {pays}", pays=pays)
    db.add(assureur)
    db.flush()
    c = Courtier(nom=f"Courtier {pays}", pays=pays, assureur_id=assureur.id)
    db.add(c)
    db.commit()
    return c


def _mk_country(db, code="SN", nom="Sénégal"):
    country = db.query(DestinationCountry).filter_by(code=code).first()
    if country is None:
        country = DestinationCountry(code=code, nom=nom, est_actif=True)
        db.add(country)
        db.commit()
        db.refresh(country)
    return country


def _start_payload(product_id, **kw):
    payload = {
        "produit_assurance_id": product_id,
        "piece_type": "passeport",
        "piece_numero": "A123456",
        "piece_expiration": "2030-01-01",
    }
    payload.update(kw)
    return payload


def test_souscription_tarifee_grille_mhc(db, client, test_product):
    """SN → AFRIQUE_CIMA, 7 j, 40 ans : prix = PNT 9 990 FCFA (+ détail persisté)."""
    _mk_courtier(db, "Sénégal")
    _mk_user(db, email="sn@x.com", username="snuser", pays_residence="Sénégal")
    h = {"Authorization": "Bearer " + client.post(
        "/api/v1/auth/login", data={"username": "snuser", "password": "secret123"}
    ).json()["access_token"]}
    sn = _mk_country(db)
    product = test_product(db, code="P-GRID", nom="Produit Grille")
    r = client.post(
        "/api/v1/subscriptions/start",
        json=_start_payload(
            product.id, age=40, duree_jours=7, destination_country_id=sn.id
        ),
        headers=h,
    )
    assert r.status_code == 201, r.json()
    sous = db.query(Souscription).get(r.json()["id"])
    assert sous.prix_applique == Decimal("9990.00")
    detail = sous.tarification_detail or {}
    assert detail["zone"] == "AFRIQUE_CIMA"
    assert detail["tranche"] == "1_7"
    assert detail["pun"] == "5400"
    assert detail["repartition"]["africa_re"] == "4320.00"


def test_souscription_plus_de_80_refusee_etude_medicale(db, client, test_product):
    _mk_courtier(db, "Sénégal")
    _mk_user(db, email="old@x.com", username="olduser", pays_residence="Sénégal")
    h = {"Authorization": "Bearer " + client.post(
        "/api/v1/auth/login", data={"username": "olduser", "password": "secret123"}
    ).json()["access_token"]}
    sn = _mk_country(db)
    product = test_product(db, code="P-OLD", nom="Produit Vieux")
    r = client.post(
        "/api/v1/subscriptions/start",
        json=_start_payload(
            product.id, age=82, duree_jours=7, destination_country_id=sn.id
        ),
        headers=h,
    )
    assert r.status_code == 400, r.json()
    assert r.json()["detail"]["code"] == "etude_medicale"
