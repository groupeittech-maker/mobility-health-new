"""Nouvelle grille tarifaire MHC : 4 zones de destination (Afrique CIMA, Maghreb,
In Afrique, Out Afrique), 7 tranches de durée (7j/14j/30j/60j/90j/6 mois/12 mois),
surprimes réglementaires 65-74 (+50 %) / 75-80 (+100 %), et détail tarifaire
(PUN + répartition) persisté sur la souscription.

Revision ID: g7a8b9c0d1e2
Revises: e6f7a8b9c0d1
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "g7a8b9c0d1e2"
down_revision: Union[str, Sequence[str], None] = "e6f7a8b9c0d1"
branch_labels = None
depends_on = None


OLD_ZONE_CODES = ("INTRA_AFRIQUE", "RSA_MAGHREB", "EXTRA_AFRIQUE", "INTER_AFRIQUE")

NEW_ZONES = [
    ("AFRIQUE_CIMA", "Afrique CIMA", "Destination dans un État membre de la CIMA", 10),
    ("MAGHREB", "Maghreb", "Destination Algérie, Libye, Maroc, Mauritanie, Tunisie", 20),
    ("IN_AFRIQUE", "In Afrique", "Destination africaine hors CIMA et Maghreb", 30),
    ("OUT_AFRIQUE", "Out Afrique", "Destination hors du continent africain", 40),
]

# Dupliqué de voyage_premium_calculator (migration autonome)
CIMA = {"BJ", "BF", "CM", "CF", "KM", "CG", "CI", "GA", "GW", "GQ", "ML", "NE", "SN", "TD", "TG"}
MAGHREB = {"DZ", "LY", "MA", "MR", "TN"}
AFRIQUE = {
    "AO", "BF", "BI", "BJ", "BW", "CD", "CF", "CG", "CI", "CM", "CV", "DJ", "DZ", "EG", "EH", "ER",
    "ET", "GA", "GH", "GM", "GN", "GQ", "GW", "KE", "KM", "LR", "LS", "LY", "MA", "MG", "ML", "MR",
    "MU", "MW", "MZ", "NA", "NE", "NG", "RW", "SC", "SD", "SH", "SL", "SN", "SO", "SS", "ST", "SZ",
    "TD", "TG", "TN", "TZ", "UG", "ZA", "ZM", "ZW",
}

NEW_FENETRES = [
    ("7 jours", 1, 7, 10),
    ("14 jours", 8, 14, 20),
    ("30 jours", 15, 30, 30),
    ("60 jours", 31, 60, 40),
    ("90 jours", 61, 90, 50),
    ("6 mois", 91, 183, 60),
    ("12 mois", 184, 366, 70),
]

OLD_FENETRES_BOUNDS = [(8, 15), (16, 30)]
NEW_TRANCHES_AGE = [("65 à 74 ans", 65, 74, "1.5"), ("75 à 80 ans", 75, 80, "2")]
OLD_TRANCHES_AGE_BOUNDS = [(70, 75), (76, 80), (81, 89)]


def _zone_for_iso(code: str):
    c = (code or "").strip().upper()
    if c in CIMA:
        return "AFRIQUE_CIMA"
    if c in MAGHREB:
        return "MAGHREB"
    if c in AFRIQUE:
        return "IN_AFRIQUE"
    return "OUT_AFRIQUE"


def upgrade() -> None:
    bind = op.get_bind()

    op.add_column(
        "souscriptions",
        sa.Column("tarification_detail", sa.JSON(), nullable=True),
    )

    # 1) Zones : désactiver l'ancien référentiel, insérer les 4 nouvelles
    bind.execute(
        sa.text(
            "UPDATE tarification_zones SET est_actif = false "
            "WHERE code IN :codes"
        ).bindparams(sa.bindparam("codes", expanding=True)),
        {"codes": OLD_ZONE_CODES},
    )
    for code, nom, description, ordre in NEW_ZONES:
        bind.execute(
            sa.text(
                "INSERT INTO tarification_zones (code, nom, description, coefficient, ordre_affichage, est_actif, created_at, updated_at) "
                "SELECT :code, :nom, :description, 1, :ordre, true, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP "
                "WHERE NOT EXISTS (SELECT 1 FROM tarification_zones WHERE code = :code)"
            ),
            {"code": code, "nom": nom, "description": description, "ordre": ordre},
        )
        bind.execute(
            sa.text(
                "UPDATE tarification_zones SET nom = :nom, description = :description, "
                "ordre_affichage = :ordre, est_actif = true WHERE code = :code"
            ),
            {"code": code, "nom": nom, "description": description, "ordre": ordre},
        )

    # 2) Liens pays de destination → nouvelle zone (cartographie ISO)
    zone_ids = {
        row[0]: row[1]
        for row in bind.execute(
            sa.text("SELECT code, id FROM tarification_zones WHERE code IN :codes")
            .bindparams(sa.bindparam("codes", expanding=True)),
            {"codes": tuple(z[0] for z in NEW_ZONES)},
        )
    }
    for country_id, iso_code in bind.execute(
        sa.text("SELECT id, code FROM destination_countries")
    ).fetchall():
        zcode = _zone_for_iso(iso_code)
        zid = zone_ids.get(zcode)
        if not zid:
            continue
        # Un pays = une zone MHC : retirer les liens actifs vers les nouvelles zones
        bind.execute(
            sa.text(
                "DELETE FROM tarification_zone_pays WHERE destination_country_id = :cid "
                "AND zone_id IN :zids"
            ).bindparams(sa.bindparam("zids", expanding=True)),
            {"cid": country_id, "zids": tuple(zone_ids.values())},
        )
        bind.execute(
            sa.text(
                "INSERT INTO tarification_zone_pays (zone_id, destination_country_id, created_at, updated_at) "
                "VALUES (:zid, :cid, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"zid": zid, "cid": country_id},
        )

    # 3) Fenêtres de durée : désactiver les anciennes bornes, insérer les 7 nouvelles
    for lo, hi in OLD_FENETRES_BOUNDS:
        bind.execute(
            sa.text(
                "UPDATE tarification_fenetres_duree SET est_actif = false "
                "WHERE duree_min_jours = :lo AND duree_max_jours = :hi"
            ),
            {"lo": lo, "hi": hi},
        )
    for libelle, lo, hi, ordre in NEW_FENETRES:
        bind.execute(
            sa.text(
                "INSERT INTO tarification_fenetres_duree (libelle, duree_min_jours, duree_max_jours, coefficient, ordre_priorite, est_actif, created_at, updated_at) "
                "SELECT :libelle, :lo, :hi, 1, :ordre, true, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP "
                "WHERE NOT EXISTS ("
                "  SELECT 1 FROM tarification_fenetres_duree "
                "  WHERE duree_min_jours = :lo AND duree_max_jours = :hi"
                ")"
            ),
            {"libelle": libelle, "lo": lo, "hi": hi, "ordre": ordre},
        )

    # 4) Tranches âge : nouvelles bandes réglementaires, anciens seniors désactivés
    for lo, hi in OLD_TRANCHES_AGE_BOUNDS:
        bind.execute(
            sa.text(
                "UPDATE tarification_tranches_age SET est_actif = false "
                "WHERE age_min = :lo AND age_max = :hi"
            ),
            {"lo": lo, "hi": hi},
        )
    for libelle, lo, hi, coeff in NEW_TRANCHES_AGE:
        bind.execute(
            sa.text(
                "INSERT INTO tarification_tranches_age (libelle, age_min, age_max, coefficient, ordre_priorite, est_actif, created_at, updated_at) "
                "SELECT :libelle, :lo, :hi, :coeff, :lo, true, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP "
                "WHERE NOT EXISTS ("
                "  SELECT 1 FROM tarification_tranches_age WHERE age_min = :lo AND age_max = :hi"
                ")"
            ),
            {"libelle": libelle, "lo": lo, "hi": hi, "coeff": coeff},
        )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "DELETE FROM tarification_zone_pays WHERE zone_id IN ("
            "  SELECT id FROM tarification_zones WHERE code IN :codes)"
        ).bindparams(sa.bindparam("codes", expanding=True)),
        {"codes": tuple(z[0] for z in NEW_ZONES)},
    )
    bind.execute(
        sa.text("DELETE FROM tarification_zones WHERE code IN :codes")
        .bindparams(sa.bindparam("codes", expanding=True)),
        {"codes": tuple(z[0] for z in NEW_ZONES)},
    )
    bind.execute(
        sa.text(
            "UPDATE tarification_zones SET est_actif = true WHERE code IN :codes"
        ).bindparams(sa.bindparam("codes", expanding=True)),
        {"codes": OLD_ZONE_CODES},
    )
    op.drop_column("souscriptions", "tarification_detail")
