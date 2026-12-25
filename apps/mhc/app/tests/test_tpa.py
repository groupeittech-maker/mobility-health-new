"""TPA — intermédiaire à réseau d'hôpitaux, agents en lecture seule.

- CRUD admin /admin/tpas + rattachement hôpitaux (un hôpital ∈ un seul TPA)
  et agents (rôles agent_*_tpa via User.tpa_id).
- Portail /tpa : scoping strict aux hôpitaux du réseau, sections du dossier
  filtrées par rôle (sinistre → alerte, médical → séjour+bons,
  comptable → factures+décisions).
"""

from datetime import datetime
from decimal import Decimal

import pytest

from app.core.enums import Role
from app.core.security import get_password_hash
from app.models.alerte import Alerte
from app.models.hospital import Hospital
from app.models.hospital_stay import HospitalStay
from app.models.invoice import Invoice
from app.models.mhc_care_document import MhcCareDocument
from app.models.sinistre import Sinistre
from app.models.sinistre_process_step import SinistreProcessStep
from app.models.tpa import Tpa
from app.models.user import User


def _mk_user(db, *, email, username, password="secret123", role=Role.USER, tpa_id=None, **kw):
    user = User(
        email=email,
        username=username,
        hashed_password=get_password_hash(password),
        full_name=username,
        role=role,
        is_active=True,
        email_verified=True,
        tpa_id=tpa_id,
        **kw,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _login(client, username, password="secret123"):
    r = client.post("/api/v1/auth/login", data={"username": username, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _admin_headers(client, test_admin):
    r = client.post("/api/v1/auth/login", data={"username": "admin", "password": "adminpassword123"})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _mk_tpa(db, nom="TPA Santé+", pays="Congo"):
    t = Tpa(nom=nom, pays=pays, email="contact@tpa.example")
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def _mk_hospital(db, nom, tpa_id=None):
    h = Hospital(
        nom=nom, adresse="1 rue", ville="Ville", pays="Congo",
        latitude=Decimal("0"), longitude=Decimal("0"), tpa_id=tpa_id,
    )
    db.add(h)
    db.commit()
    db.refresh(h)
    return h


def _mk_dossier(db, patient, hospital, *, numero_sinistre, numero_alerte):
    alerte = Alerte(user_id=patient.id, numero_alerte=numero_alerte, statut="en_cours")
    db.add(alerte)
    db.flush()
    sinistre = Sinistre(
        alerte_id=alerte.id,
        hospital_id=hospital.id,
        numero_sinistre=numero_sinistre,
        statut="en_cours",
    )
    db.add(sinistre)
    db.flush()
    stay = HospitalStay(sinistre_id=sinistre.id, hospital_id=hospital.id, status="in_progress")
    db.add(stay)
    db.flush()
    db.add(SinistreProcessStep(sinistre_id=sinistre.id, step_key="alerte_recue", titre="Alerte reçue", ordre=1, statut="done"))
    db.add(MhcCareDocument(sinistre_id=sinistre.id, document_type="bon_prise_en_charge", numero=f"BP-{numero_sinistre}", statut="emi", issued_at=datetime.utcnow()))
    db.add(Invoice(
        hospital_id=hospital.id,
        hospital_stay_id=stay.id,
        numero_facture=f"F-{numero_sinistre}",
        montant_ht=Decimal("1000"),
        montant_ttc=Decimal("1180"),
        date_facture=datetime.utcnow(),
    ))
    db.commit()
    db.refresh(sinistre)
    return sinistre


# ---------------------------------------------------------------------------
# Admin CRUD + rattachements
# ---------------------------------------------------------------------------

def test_admin_crud_tpa(client, db, test_admin):
    headers = _admin_headers(client, test_admin)
    h1 = _mk_hospital(db, "CHU Réseau A")
    agent = _mk_user(db, email="as@tpa.example", username="agsinistre", role=Role.AGENT_SINISTRE_TPA)

    r = client.post("/api/v1/admin/tpas", headers=headers, json={
        "nom": "TPA Alpha", "pays": "Congo",
        "hospital_ids": [h1.id], "agents_sinistre_ids": [agent.id],
    })
    assert r.status_code == 201, r.text
    tpa_id = r.json()["id"]

    db.refresh(h1)
    db.refresh(agent)
    assert h1.tpa_id == tpa_id
    assert agent.tpa_id == tpa_id

    d = client.get(f"/api/v1/admin/tpas/{tpa_id}/detail", headers=headers)
    assert d.status_code == 200
    assert d.json()["hospitals"][0]["id"] == h1.id
    assert d.json()["agents"]["sinistre"][0]["id"] == agent.id

    r = client.put(f"/api/v1/admin/tpas/{tpa_id}", headers=headers, json={"hospital_ids": []})
    assert r.status_code == 200
    db.refresh(h1)
    assert h1.tpa_id is None

    r = client.delete(f"/api/v1/admin/tpas/{tpa_id}", headers=headers)
    assert r.status_code == 204
    db.refresh(agent)
    assert agent.tpa_id is None


def test_tpa_attach_validations(client, db, test_admin):
    headers = _admin_headers(client, test_admin)
    t1 = _mk_tpa(db, "TPA Un")
    h = _mk_hospital(db, "Hôpital Lié", tpa_id=t1.id)
    wrong_role = _mk_user(db, email="u@x.example", username="wrongrole", role=Role.USER)

    # hôpital déjà pris par un autre TPA → 409
    r = client.post("/api/v1/admin/tpas", headers=headers, json={"nom": "TPA Deux", "hospital_ids": [h.id]})
    assert r.status_code == 409

    # mauvais rôle d'agent → 400
    r = client.post("/api/v1/admin/tpas", headers=headers, json={"nom": "TPA Trois", "agents_sinistre_ids": [wrong_role.id]})
    assert r.status_code == 400

    # doublon de nom → 400
    r = client.post("/api/v1/admin/tpas", headers=headers, json={"nom": "tpa un"})
    assert r.status_code == 400


def test_admin_tpas_requires_bo_permission(client, db, test_user):
    headers = _login(client, "testuser", "testpassword123")
    r = client.get("/api/v1/admin/tpas", headers=headers)
    assert r.status_code in (401, 403)
    r = client.post("/api/v1/admin/tpas", headers=headers, json={"nom": "X"})
    assert r.status_code in (401, 403)


def test_create_tpa_agent_via_users(client, db, test_admin):
    headers = _admin_headers(client, test_admin)
    tpa = _mk_tpa(db)
    r = client.post("/api/v1/users", headers=headers, json={
        "email": "ac@tpa.example", "username": "agcompta", "password": "Passw0rd!",
        "role": "agent_comptable_tpa", "tpa_id": tpa.id, "full_name": "Agent Compta",
    })
    assert r.status_code in (200, 201), r.text
    agent = db.query(User).filter(User.email == "ac@tpa.example").first()
    assert agent is not None and agent.tpa_id == tpa.id


# ---------------------------------------------------------------------------
# Portail scopé
# ---------------------------------------------------------------------------

@pytest.fixture
def tpa_setup(db):
    tpa = _mk_tpa(db)
    h_in = _mk_hospital(db, "Hôpital Réseau", tpa_id=tpa.id)
    h_out = _mk_hospital(db, "Hôpital Hors Réseau")
    patient = _mk_user(db, email="pat@x.example", username="patient1")
    sin_in = _mk_dossier(db, patient, h_in, numero_sinistre="SIN-IN", numero_alerte="AL-IN")
    sin_out = _mk_dossier(db, patient, h_out, numero_sinistre="SIN-OUT", numero_alerte="AL-OUT")
    return {"tpa": tpa, "h_in": h_in, "h_out": h_out, "sin_in": sin_in, "sin_out": sin_out}


def _tpa_agent(db, tpa, role, username):
    return _mk_user(db, email=f"{username}@tpa.example", username=username, role=role, tpa_id=tpa.id)


def test_portail_requires_tpa_role(client, db, test_user, tpa_setup):
    headers = _login(client, "testuser", "testpassword123")
    assert client.get("/api/v1/tpa/dossiers", headers=headers).status_code == 403


def test_portail_requires_tpa_link(client, db, tpa_setup):
    orphan = _mk_user(db, email="o@x.example", username="orphan", role=Role.AGENT_SINISTRE_TPA)
    headers = _login(client, "orphan")
    assert client.get("/api/v1/tpa/dossiers", headers=headers).status_code == 403


def test_dossiers_scoped_to_network(client, db, tpa_setup):
    _tpa_agent(db, tpa_setup["tpa"], Role.AGENT_SINISTRE_TPA, "ags")
    headers = _login(client, "ags")
    r = client.get("/api/v1/tpa/dossiers", headers=headers)
    assert r.status_code == 200
    nums = {i["numero_sinistre"] for i in r.json()["items"]}
    assert nums == {"SIN-IN"}

    # filtre hospital_id hors réseau → 403
    r = client.get(f"/api/v1/tpa/dossiers?hospital_id={tpa_setup['h_out'].id}", headers=headers)
    assert r.status_code == 403

    # détail hors réseau → 404 (pas de fuite d'existence)
    r = client.get(f"/api/v1/tpa/dossiers/{tpa_setup['sin_out'].id}", headers=headers)
    assert r.status_code == 404


def test_dossier_sections_par_role(client, db, tpa_setup):
    tpa = tpa_setup["tpa"]
    _tpa_agent(db, tpa, Role.AGENT_SINISTRE_TPA, "ags")
    _tpa_agent(db, tpa, Role.AGENT_MEDICAL_TPA, "agm")
    _tpa_agent(db, tpa, Role.AGENT_COMPTABLE_TPA, "agc")
    sid = tpa_setup["sin_in"].id

    # sinistre : alerte oui, factures non
    d = client.get(f"/api/v1/tpa/dossiers/{sid}", headers=_login(client, "ags")).json()
    assert "alerte" in d and d["alerte"]["numero_alerte"] == "AL-IN"
    assert "factures" not in d and "sejour" not in d
    assert d["etapes"][0]["titre"] == "Alerte reçue"

    # médical : séjour + bons, pas alerte/factures
    d = client.get(f"/api/v1/tpa/dossiers/{sid}", headers=_login(client, "agm")).json()
    assert d["sejour"]["status"] == "in_progress"
    assert d["bons"][0]["document_type"] == "bon_prise_en_charge"
    assert "alerte" not in d and "factures" not in d

    # comptable : factures + décisions, pas alerte/séjour
    d = client.get(f"/api/v1/tpa/dossiers/{sid}", headers=_login(client, "agc")).json()
    assert d["factures"][0]["numero_facture"] == "F-SIN-IN"
    assert float(d["factures"][0]["montant_ttc"]) == 1180.0
    assert "decisions" in d
    assert "alerte" not in d and "sejour" not in d


def test_tpa_inactif_bloque(client, db, tpa_setup):
    tpa = tpa_setup["tpa"]
    _tpa_agent(db, tpa, Role.AGENT_SINISTRE_TPA, "ags")
    tpa.est_actif = False
    db.commit()
    headers = _login(client, "ags")
    assert client.get("/api/v1/tpa/dossiers", headers=headers).status_code == 403
