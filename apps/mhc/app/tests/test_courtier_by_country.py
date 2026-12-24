"""Courtier par pays de résidence — canal forcé à la souscription.

- Le courtier est résolu côté serveur d'après `user.pays_residence`
  (comparaison normalisée : casse/accents ignorés).
- Un courtier unique par pays : création/modification admin refusée en doublon.
- Souscription bloquée (400) si aucun courtier pour le pays déclaré ou si
  le pays de résidence n'est pas renseigné.
- GET /courtiers/by-country expose le courtier résolu (affichage en lecture).
"""

import pytest

from app.core.courtier_country import normalize_pays, pays_key, resolve_courtier_for_pays
from app.core.enums import Role
from app.core.security import get_password_hash
from app.models.assureur import Assureur
from app.models.courtier import Courtier
from app.models.souscription import Souscription
from app.models.user import User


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


def _login_headers(client, username, password="secret123"):
    r = client.post("/api/v1/auth/login", data={"username": username, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _mk_courtier(db, nom, pays, assureur=None):
    if assureur is None:
        assureur = db.query(Assureur).first()
        if assureur is None:
            assureur = Assureur(nom="Assureur Pays " + pays, pays=pays)
            db.add(assureur)
            db.flush()
    c = Courtier(nom=nom, pays=pays, assureur_id=assureur.id)
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


# ---------------------------------------------------------------------------
# Normalisation / résolution
# ---------------------------------------------------------------------------

def test_normalize_pays_accents_case():
    assert normalize_pays("  Côte d'Ivoire ") == "cote d'ivoire"
    assert normalize_pays("CAMEROUN") == "cameroun"
    assert normalize_pays(None) == ""


def test_pays_key_code_iso():
    assert pays_key("CG") == "CG"
    assert pays_key("cg") == "CG"
    assert pays_key("congo") == "CG"
    assert pays_key(" CONGO ") == "CG"
    assert pays_key("Sénégal") == "SN"
    assert pays_key("Côte d'Ivoire") == "CI"
    assert pays_key("Atlantide") == "atlantide"


def test_resolve_courtier_normalise(db):
    c = _mk_courtier(db, "Courtier Gabon", "Gabon")
    assert resolve_courtier_for_pays(db, "  GABON ").id == c.id
    assert resolve_courtier_for_pays(db, "gabon").id == c.id
    # Code ISO ↔ nom libre (les pays_residence prod sont des codes ISO,
    # les pays courtiers des libellés)
    assert resolve_courtier_for_pays(db, "GA").id == c.id
    assert resolve_courtier_for_pays(db, "Atlantide") is None


def test_resolve_courtier_code_sur_libelle(db):
    c = _mk_courtier(db, "Courtier CI", "Côte d'Ivoire")
    assert resolve_courtier_for_pays(db, "CI").id == c.id


# ---------------------------------------------------------------------------
# Souscription : canal forcé par le pays de résidence
# ---------------------------------------------------------------------------

def test_start_forces_courtier_of_residence_country(db, client, test_user, test_product, auth_headers):
    """Le pays 'Cameroun' du test_user est couvert par le courtier autouse."""
    product = test_product(db, code="P-COUNTRY", nom="Produit Pays")
    r = client.post(
        "/api/v1/subscriptions/start",
        json={"produit_assurance_id": product.id, "canal_distribution": "assureur"},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.json()
    sous = db.query(Souscription).filter_by(id=r.json()["id"]).one()
    assert sous.canal_distribution == "courtier"
    courtier = db.query(Courtier).filter_by(nom="Courtier Tests Auto").one()
    assert sous.courtier_id == courtier.id


def test_start_blocked_when_no_courtier_for_country(db, client, test_product):
    _mk_user(db, email="atl@x.com", username="atluser", pays_residence="Atlantide")
    headers = _login_headers(client, "atluser")
    product = test_product(db, code="P-ATL", nom="Produit Atl")
    r = client.post(
        "/api/v1/subscriptions/start",
        json={"produit_assurance_id": product.id},
        headers=headers,
    )
    assert r.status_code == 400
    assert "Atlantide" in r.json()["detail"]
    assert "courtier" in r.json()["detail"].lower()


def test_start_blocked_when_no_pays_residence(db, client, test_product):
    _mk_user(db, email="nopays@x.com", username="nopaysuser", pays_residence=None)
    headers = _login_headers(client, "nopaysuser")
    product = test_product(db, code="P-NOPAYS", nom="Produit NoPays")
    r = client.post(
        "/api/v1/subscriptions/start",
        json={"produit_assurance_id": product.id},
        headers=headers,
    )
    assert r.status_code == 400
    assert "résidence" in r.json()["detail"].lower()


def test_by_country_endpoint(db, client, auth_headers):
    """Courtier résolu par paramètre, puis par le profil de l'appelant."""
    r = client.get("/api/v1/courtiers/by-country", params={"pays": "cameroun"}, headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["nom"] == "Courtier Tests Auto"

    r = client.get("/api/v1/courtiers/by-country", headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["nom"] == "Courtier Tests Auto"  # pays_residence=Cameroun

    r = client.get("/api/v1/courtiers/by-country", params={"pays": "Atlantide"}, headers=auth_headers)
    assert r.status_code == 200
    assert r.json() is None


# ---------------------------------------------------------------------------
# Unicité : un courtier par pays (admin)
# ---------------------------------------------------------------------------

def test_admin_create_courtier_rejects_duplicate_pays(db, client, admin_headers):
    assureur = db.query(Assureur).first()
    r = client.post(
        "/api/v1/admin/courtiers",
        json={"nom": "Autre Courtier Cameroun", "pays": " CAMEROUN ", "assureur_id": assureur.id},
        headers=admin_headers,
    )
    assert r.status_code == 409
    assert "courtier" in r.json()["detail"].lower()


def test_admin_create_courtier_ok_new_pays(db, client, admin_headers):
    assureur = db.query(Assureur).first()
    r = client.post(
        "/api/v1/admin/courtiers",
        json={"nom": "Courtier Gabon", "pays": "Gabon", "assureur_id": assureur.id},
        headers=admin_headers,
    )
    assert r.status_code == 201, r.json()


def test_admin_update_courtier_pays_conflict(db, client, admin_headers):
    assureur = db.query(Assureur).first()
    c = _mk_courtier(db, "Courtier Gabon Upd", "Gabon", assureur)
    r = client.put(
        f"/api/v1/admin/courtiers/{c.id}",
        json={"pays": "Cameroun"},
        headers=admin_headers,
    )
    assert r.status_code == 409
