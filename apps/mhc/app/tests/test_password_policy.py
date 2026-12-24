"""Politique de mot de passe — changement obligatoire à la première connexion.

- Un compte créé par un administrateur (created_by_id non NULL) porte
  `must_change_password=True` ; l'auto-inscription non.
- Le login renvoie le flag ; les endpoints métier répondent 403
  PASSWORD_CHANGE_REQUIRED tant qu'il est actif (seuls /auth/me,
  change-password, logout, refresh et le parcours reset restent ouverts).
- /auth/change-password lève le flag ; le reset admin le repose.
"""

import pytest

from app.core.enums import Role
from app.core.security import get_password_hash
from app.models.user import User
from app.services.user_service import UserService


def _mk_user(db, *, email, username, role=Role.USER, password="secret123", **kw):
    user = User(
        email=email,
        username=username,
        hashed_password=get_password_hash(password),
        full_name=username,
        role=role,
        is_active=True,
        email_verified=True,
        **kw,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _login(client, username, password):
    return client.post(
        "/api/v1/auth/login",
        data={"username": username, "password": password},
    )


# ---------------------------------------------------------------------------
# Pose du flag à la création
# ---------------------------------------------------------------------------

def test_admin_created_account_is_flagged(db, test_admin):
    user = UserService.create_user(
        db=db,
        email="agent.new@x.com",
        username="agent_new",
        password="Temp1234!",
        full_name="Agent New",
        role=Role.AGENT_SINISTRE_MH,
        created_by_id=test_admin.id,
        send_welcome_email=False,
    )
    assert user.must_change_password is True


def test_self_registered_account_is_not_flagged(db):
    user = UserService.create_user(
        db=db,
        email="self.reg@x.com",
        username="self_reg",
        password="Passw0rd!",
        full_name="Self Reg",
        role=Role.USER,
        created_by_id=None,
        send_welcome_email=False,
    )
    assert user.must_change_password is False


# ---------------------------------------------------------------------------
# Login + garde serveur
# ---------------------------------------------------------------------------

def test_login_returns_flag_for_admin_created(db, client):
    _mk_user(db, email="flag@x.com", username="flaguser",
             password="Temp1234!", must_change_password=True)
    resp = _login(client, "flaguser", "Temp1234!")
    assert resp.status_code == 200
    assert resp.json()["must_change_password"] is True


def test_login_flag_false_for_regular_account(db, client, test_user):
    resp = _login(client, "testuser", "testpassword123")
    assert resp.status_code == 200
    assert resp.json()["must_change_password"] is False


def test_flagged_user_blocked_from_business_endpoints(db, client):
    _mk_user(db, email="locked@x.com", username="lockeduser",
             password="Temp1234!", must_change_password=True)
    token = _login(client, "lockeduser", "Temp1234!").json()["access_token"]
    h = {"Authorization": f"Bearer {token}"}

    # Endpoints autorisés tant que le flag est actif
    assert client.get("/api/v1/auth/me", headers=h).status_code == 200
    assert client.get("/api/v1/auth/me", headers=h).json()["must_change_password"] is True

    # Endpoint métier refusé
    resp = client.get("/api/v1/subscriptions/", headers=h)
    assert resp.status_code == 403
    assert resp.json()["detail"] == "PASSWORD_CHANGE_REQUIRED"


def test_change_password_clears_flag_and_unlocks(db, client):
    _mk_user(db, email="chg@x.com", username="chguser",
             password="Temp1234!", must_change_password=True)
    token = _login(client, "chguser", "Temp1234!").json()["access_token"]
    h = {"Authorization": f"Bearer {token}"}

    resp = client.post(
        "/api/v1/auth/change-password",
        headers=h,
        json={
            "current_password": "Temp1234!",
            "new_password": "NouveauMot2Passe!",
            "confirm_password": "NouveauMot2Passe!",
        },
    )
    assert resp.status_code == 200, resp.json()
    new_token = resp.json()["access_token"]
    h2 = {"Authorization": f"Bearer {new_token}"}

    me = client.get("/api/v1/auth/me", headers=h2)
    assert me.json()["must_change_password"] is False
    assert client.get("/api/v1/subscriptions/", headers=h2).status_code != 403


# ---------------------------------------------------------------------------
# Reset par l'admin → flag reposé
# ---------------------------------------------------------------------------

def test_admin_password_reset_reflags_account(db, client, admin_headers):
    user = _mk_user(db, email="rst@x.com", username="rstuser",
                    must_change_password=False)
    resp = client.post(
        f"/api/v1/users/{user.id}/reset-password",
        headers=admin_headers,
        json={"new_password": "AutreTemp123!"},
    )
    assert resp.status_code == 200, resp.json()
    db.refresh(user)
    assert user.must_change_password is True
