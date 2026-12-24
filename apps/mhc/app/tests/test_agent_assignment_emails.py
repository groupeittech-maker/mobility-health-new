"""Phase 6 — T1 (agents souscription assureur) + T2 (e-mail de rattachement).

- T1 : un assureur peut rattacher des comptes `assistant_souscription`
  (AssureurAgent.type_agent='souscription'), comme les autres types d'agents.
- T2 : tout rattachement d'un compte à une structure (agent assureur, agent
  courtier, hospital_id / reassureur_id via POST|PUT /users) envoie un e-mail
  contenant le nom de la structure et le profil du compte.
"""

import pytest

from app.core.enums import Role
from app.core.security import get_password_hash
from app.models.assureur import Assureur
from app.models.reassureur import Reassureur
from app.models.user import User
from app.services import user_service


@pytest.fixture
def emails_sent(monkeypatch):
    """Capture les dispatch_email émis pendant le test."""
    sent = []

    def _spy(**kwargs):
        sent.append(kwargs)
        return {"status": "success", "mode": "spy"}

    monkeypatch.setattr(user_service, "dispatch_email", _spy)
    return sent


def _mk_user(db, *, email, username, role, **kwargs):
    user = User(
        email=email,
        username=username,
        hashed_password=get_password_hash("secret123"),
        full_name=username,
        role=role,
        is_active=True,
        email_verified=True,
        **kwargs,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


# ---------------------------------------------------------------------------
# T1 — assistants de souscription rattachés à un assureur
# ---------------------------------------------------------------------------

def test_assureur_agents_souscription_create(db, client, admin_headers):
    agent = _mk_user(db, email="sous@x.com", username="sous1",
                     role=Role.ASSISTANT_SOUSCRIPTION)
    resp = client.post(
        "/api/v1/admin/assureurs",
        json={"nom": "Assureur Sous", "pays": "Congo",
              "agents_souscription_ids": [agent.id]},
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    sous = [a for a in (data.get("agents") or []) if a["type_agent"] == "souscription"]
    assert [a["id"] for a in sous] == [agent.id]


def test_assureur_agents_souscription_wrong_role_rejected(db, client, admin_headers):
    agent = _mk_user(db, email="compta@x.com", username="compta1",
                     role=Role.AGENT_COMPTABLE_ASSUREUR)
    resp = client.post(
        "/api/v1/admin/assureurs",
        json={"nom": "Assureur Bad", "pays": "Congo",
              "agents_souscription_ids": [agent.id]},
        headers=admin_headers,
    )
    assert resp.status_code == 400


def test_agents_available_includes_assistant_souscription(db, client, admin_headers):
    _mk_user(db, email="sous2@x.com", username="sous2",
             role=Role.ASSISTANT_SOUSCRIPTION)
    resp = client.get(
        "/api/v1/admin/assureurs/agents/available?role=assistant_souscription",
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    emails = {a["email"] for a in resp.json()}
    assert "sous2@x.com" in emails


def test_agents_available_invalid_role_rejected(client, admin_headers):
    resp = client.get(
        "/api/v1/admin/assureurs/agents/available?role=admin",
        headers=admin_headers,
    )
    assert resp.status_code == 400


# ---------------------------------------------------------------------------
# T2 — e-mail de rattachement
# ---------------------------------------------------------------------------

def test_assignment_email_on_assureur_agent_attach(db, client, admin_headers, emails_sent):
    agent = _mk_user(db, email="prod@x.com", username="prod1",
                     role=Role.AGENT_PRODUCTION_ASSUREUR)
    resp = client.post(
        "/api/v1/admin/assureurs",
        json={"nom": "Assureur Mail", "pays": "Congo",
              "agents_production_ids": [agent.id]},
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    mails = [m for m in emails_sent if m["to_email"] == "prod@x.com"]
    assert len(mails) == 1
    assert "Assureur Mail" in mails[0]["subject"]
    assert "assureur" in mails[0]["body_text"].lower()
    assert "Assureur Mail" in mails[0]["body_html"]


def test_assignment_email_on_reassureur_attach(db, client, admin_headers, emails_sent, test_hospital):
    rea = Reassureur(nom="Rea Mail", pays="France")
    db.add(rea)
    db.commit()
    agent = _mk_user(db, email="verif@x.com", username="verif1",
                     role=Role.AGENT_VERIFICATEUR_REASSUREUR)
    resp = client.put(
        f"/api/v1/users/{agent.id}",
        json={"reassureur_id": rea.id},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    mails = [m for m in emails_sent if m["to_email"] == "verif@x.com"]
    assert len(mails) == 1
    assert "Rea Mail" in mails[0]["subject"]
    assert "réassureur" in mails[0]["body_text"].lower()


def test_no_assignment_email_when_structure_unchanged(db, client, admin_headers, emails_sent):
    rea = Reassureur(nom="Rea Same", pays="France")
    db.add(rea)
    db.commit()
    agent = _mk_user(db, email="same@x.com", username="same1",
                     role=Role.AGENT_VERIFICATEUR_REASSUREUR,
                     reassureur_id=rea.id)
    resp = client.put(
        f"/api/v1/users/{agent.id}",
        json={"reassureur_id": rea.id, "full_name": "Same Agent"},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert not [m for m in emails_sent if m["to_email"] == "same@x.com"]


def test_assignment_email_on_user_created_attached(db, client, admin_headers, emails_sent, test_hospital):
    resp = client.post(
        "/api/v1/users/",
        json={
            "email": "hopital.new@x.com",
            "username": "hopnew",
            "password": "Secret123!",
            "full_name": "Hopital New",
            "role": "agent_reception_hopital",
            "hospital_id": test_hospital.id,
        },
        headers=admin_headers,
    )
    assert resp.status_code in (200, 201), resp.text
    mails = [m for m in emails_sent if m["to_email"] == "hopital.new@x.com"
             and "Rattachement" in m["subject"]]
    assert len(mails) == 1
    assert test_hospital.nom in mails[0]["body_html"]
