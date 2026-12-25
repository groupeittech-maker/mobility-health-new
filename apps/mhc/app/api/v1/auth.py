from datetime import datetime, timedelta
import hashlib
import random
import string
import logging
from urllib.parse import quote_plus
from types import SimpleNamespace
from fastapi import APIRouter, Depends, HTTPException, status, Query, Request
from fastapi.responses import RedirectResponse
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.core.database import get_db
from app.core.constants import CURRENT_CGU_VERSION
from app.core.security import (
    verify_password,
    get_password_hash,
    create_access_token,
    create_refresh_token,
    decode_token,
    decode_inscription_activation_token,
    decode_email_verification_token,
)
from app.core.config import settings
from app.core.redis_client import get_redis
from app.core.enums import Role
from app.core.permissions import permissions_for_role
from app.models.user import User
from app.models.hospital import Hospital
from app.services.email_delivery import EmailDeliveryError
from app.services.user_service import UserService
from pydantic import BaseModel, EmailStr, field_validator, model_validator

router = APIRouter()
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")
oauth2_scheme_optional = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)
logger = logging.getLogger(__name__)


# --- Gestion des refresh tokens (multi-appareils) -------------------------
# Un utilisateur peut être connecté simultanément sur plusieurs appareils
# (ex. tableau de bord web + application mobile). On conserve donc un ENSEMBLE
# de refresh tokens valides par utilisateur, au lieu d'une valeur unique qui
# invalidait le refresh de tous les autres appareils dès qu'un nouveau se
# connectait (symptôme : « Refresh token not found or expired » puis 401 sur
# les endpoints protégés). La révocation (logout, changement de mot de passe)
# reste possible en vidant l'ensemble.
_REFRESH_TOKEN_SET_PREFIX = "refresh_tokens"   # SET des tokens valides (nouveau)
_LEGACY_REFRESH_TOKEN_PREFIX = "refresh_token"  # ancienne clé unique (compat)


def _store_refresh_token(redis, user_id, token: str, ttl_seconds: int) -> None:
    """Ajoute un refresh token à l'ensemble des sessions valides de l'utilisateur."""
    key = f"{_REFRESH_TOKEN_SET_PREFIX}:{user_id}"
    redis.sadd(key, token)
    redis.expire(key, ttl_seconds)


def _refresh_token_is_valid(redis, user_id, token: str) -> bool:
    """Indique si le refresh token présenté fait partie des sessions valides.

    - Si l'ensemble existe : le token doit en être membre (sinon révoqué).
    - Sinon, repli sur l'ancienne clé unique pour les sessions créées avant
      ce correctif.
    - Si aucune donnée n'existe (Redis vidé/redémarré) : on autorise, comme le
      comportement historique (la validité JWT signature + expiration fait foi).
    """
    set_key = f"{_REFRESH_TOKEN_SET_PREFIX}:{user_id}"
    if redis.exists(set_key):
        return bool(redis.sismember(set_key, token))
    legacy = redis.get(f"{_LEGACY_REFRESH_TOKEN_PREFIX}:{user_id}")
    if legacy is not None:
        return legacy == token
    return True


def _rotate_refresh_token(redis, user_id, old_token: str, new_token: str, ttl_seconds: int) -> None:
    """Remplace l'ancien refresh token par le nouveau dans l'ensemble."""
    set_key = f"{_REFRESH_TOKEN_SET_PREFIX}:{user_id}"
    redis.srem(set_key, old_token)
    redis.sadd(set_key, new_token)
    redis.expire(set_key, ttl_seconds)
    # Nettoyer l'ancienne clé unique éventuelle (migration douce).
    redis.delete(f"{_LEGACY_REFRESH_TOKEN_PREFIX}:{user_id}")


def _revoke_all_refresh_tokens(redis, user_id) -> None:
    """Révoque toutes les sessions de l'utilisateur (logout, reset mot de passe)."""
    redis.delete(f"{_REFRESH_TOKEN_SET_PREFIX}:{user_id}")
    redis.delete(f"{_LEGACY_REFRESH_TOKEN_PREFIX}:{user_id}")


def _safe_revoke_refresh_tokens(user_id) -> None:
    try:
        redis = get_redis()
        if redis is not None:
            _revoke_all_refresh_tokens(redis, user_id)
    except Exception as exc:
        logger.warning("Révocation des refresh tokens impossible (user %s): %s", user_id, exc)


def _as_datetime(value):
    """Les requêtes SQL brutes renvoient une chaîne sous SQLite."""
    if value is None or isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def _device_fingerprint(request: Request) -> str:
    """Identifiant d'appareil : en-tête X-Device-Id (app mobile), sinon empreinte du User-Agent."""
    device = (request.headers.get("x-device-id") or "").strip()
    if device:
        return device[:128]
    user_agent = request.headers.get("user-agent") or ""
    return "ua:" + hashlib.sha256(user_agent.encode("utf-8")).hexdigest()[:32]


def bump_session_version(db: Session, user_id: int) -> int:
    """Ferme toutes les sessions ouvertes (jetons d'accès et de rafraîchissement)."""
    db.execute(
        text("UPDATE users SET session_version = COALESCE(session_version, 0) + 1 WHERE id = :id"),
        {"id": user_id},
    )
    db.commit()
    _safe_revoke_refresh_tokens(user_id)
    row = db.execute(text("SELECT COALESCE(session_version, 0) AS sv FROM users WHERE id = :id"), {"id": user_id}).fetchone()
    return int(row.sv) if row else 0


def _notify_new_device_login(email: str, full_name: str | None) -> None:
    from app.services.email_delivery import dispatch_email

    name = full_name or email
    body_text = (
        f"Bonjour {name},\n\nUne connexion à votre compte MyMHC vient d'avoir lieu depuis un nouvel appareil. "
        "La session ouverte sur l'appareil précédent a été fermée.\n\n"
        "Si vous n'êtes pas à l'origine de cette connexion, changez immédiatement votre mot de passe "
        "(ou utilisez « Mot de passe oublié »).\n\nMobility Health Care"
    )
    try:
        dispatch_email(
            to_email=email,
            subject="MyMHC — Connexion depuis un nouvel appareil",
            body_html="<p>" + body_text.replace("\n\n", "</p><p>").replace("\n", "<br>") + "</p>",
            body_text=body_text,
        )
    except Exception as exc:
        logger.warning("E-mail « nouvel appareil » non envoyé à %s: %s", email, exc)


def _check_session_version(payload: dict, row) -> bool:
    """Les jetons émis avant une fermeture de session (nouvel appareil, révocation) sont refusés."""
    if "sv" not in payload:
        return True
    return int(payload.get("sv") or 0) == int(getattr(row, "sv", 0) or 0)


def _is_pending_email_verification(user: User) -> bool:
    """Compte auto-inscription créé mais e-mail non encore vérifié."""
    role = getattr(user.role, "value", user.role)
    return (
        not user.is_active
        and not getattr(user, "email_verified", False)
        and str(role or "").lower() == Role.USER.value
    )


def _rollback_registration_user(db: Session, user: User) -> None:
    """Supprime un compte créé si l'envoi du code de vérification a échoué."""
    try:
        db.delete(user)
        db.commit()
        logger.info("Inscription annulée (échec e-mail) pour user_id=%s", user.id)
    except Exception as exc:
        db.rollback()
        logger.error("Impossible d'annuler l'inscription user_id=%s: %s", user.id, exc)


def _apply_registration_payload(user: User, user_data: "UserCreate") -> None:
    """Met à jour un compte en attente de vérification e-mail."""
    is_valid, error_message = UserService.validate_password(user_data.password)
    if not is_valid:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error_message)
    user.hashed_password = get_password_hash(user_data.password)
    if user_data.full_name is not None:
        user.full_name = user_data.full_name
    if user_data.telephone is not None:
        user.telephone = user_data.telephone
    if user_data.numero_whatsapp is not None:
        user.numero_whatsapp = user_data.numero_whatsapp
    if user_data.sexe is not None:
        user.sexe = user_data.sexe
    if user_data.pays_residence is not None:
        user.pays_residence = user_data.pays_residence
    if user_data.nationalite is not None:
        user.nationalite = user_data.nationalite
    if user_data.numero_passeport is not None:
        user.numero_passeport = user_data.numero_passeport
    if user_data.nom_contact_urgence is not None:
        user.nom_contact_urgence = user_data.nom_contact_urgence
    if user_data.contact_urgence is not None:
        user.contact_urgence = user_data.contact_urgence
    if user_data.maladies_chroniques is not None:
        user.maladies_chroniques = user_data.maladies_chroniques
    if user_data.traitements_en_cours is not None:
        user.traitements_en_cours = user_data.traitements_en_cours
    if user_data.antecedents_recents is not None:
        user.antecedents_recents = user_data.antecedents_recents
    if user_data.grossesse is not None:
        user.grossesse = user_data.grossesse
    if user_data.cgu_accepte:
        user.cgu_accepte_at = datetime.utcnow()
        user.cgu_version = CURRENT_CGU_VERSION
    if user_data.date_naissance:
        try:
            from datetime import datetime
            user.date_naissance = datetime.strptime(user_data.date_naissance, "%Y-%m-%d").date()
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Format de date invalide. Utilisez YYYY-MM-DD",
            )
    if user_data.validite_passeport:
        try:
            from datetime import datetime
            user.validite_passeport = datetime.strptime(user_data.validite_passeport, "%Y-%m-%d").date()
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Format de validité passeport invalide. Utilisez YYYY-MM-DD",
            )


_VERIFICATION_CHANNELS = ("email", "sms", "whatsapp")


def _issue_verification_code(user: User, channel: str = "email") -> None:
    """Génère un code à 6 chiffres, le stocke dans Redis (15 min) et l'envoie
    sur le canal choisi : e-mail, SMS ou WhatsApp (kit MyMHC)."""
    channel = (channel or "email").strip().lower()
    if channel not in _VERIFICATION_CHANNELS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Canal de vérification inconnu : {channel}",
        )
    if channel == "whatsapp" and not (getattr(user, "numero_whatsapp", None) or user.telephone):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Un numéro WhatsApp est requis pour ce canal de vérification.",
        )
    if channel == "sms" and not user.telephone:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Un numéro de téléphone est requis pour la vérification par SMS.",
        )

    verification_code = "".join(random.choices(string.digits, k=6))
    try:
        redis = get_redis()
        if redis is not None:
            try:
                redis.setex(
                    f"email_verification:{user.id}:{verification_code}",
                    900,
                    user.email,
                )
                redis.setex(
                    f"email_verification_email:{user.email}",
                    900,
                    verification_code,
                )
            except Exception as e:
                logger.error("Erreur stockage code vérification Redis: %s", e)
        else:
            logger.warning("Redis indisponible — code de vérification non persisté")
    except Exception as e:
        logger.warning("Redis indisponible (init): %s", e)
    try:
        UserService.send_verification_code(user, verification_code, channel)
    except HTTPException:
        raise
    except EmailDeliveryError as e:
        logger.error("Envoi e-mail de vérification impossible: %s", e)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Impossible d'envoyer le code de vérification par e-mail. "
                "Réessayez dans quelques minutes ou contactez le support."
            ),
        ) from e
    except Exception as e:
        logger.error("Erreur envoi code de vérification (%s): %s", channel, e)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Erreur lors de l'envoi du code de vérification.",
        ) from e


def _issue_email_verification_code(user: User) -> None:
    """Alias historique : envoie le code de vérification par e-mail."""
    _issue_verification_code(user, "email")


def _sql_bool(val) -> bool:
    """Interprète une valeur booléenne issue du SQL (PostgreSQL / SQLite)."""
    if val is None:
        return False
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    s = str(val).lower().strip()
    if s in ("true", "t", "1", "yes"):
        return True
    if s in ("false", "f", "0", "no", ""):
        return False
    return bool(val)


def _role_to_string(role_attr):
    """Extrait une chaîne de rôle depuis user.role (enum ou chaîne en base)."""
    if role_attr is None:
        return "user"
    if hasattr(role_attr, "value"):
        return getattr(role_attr, "value", "user")
    if isinstance(role_attr, str):
        return role_attr.lower() if role_attr else "user"
    return str(role_attr).lower() if str(role_attr) else "user"


class Token(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    must_change_password: bool = False


class TokenData(BaseModel):
    username: str | None = None


class UserCreate(BaseModel):
    email: EmailStr
    username: str | None = None
    password: str
    full_name: str | None = None
    date_naissance: str | None = None  # Format ISO: YYYY-MM-DD
    telephone: str | None = None
    numero_whatsapp: str | None = None  # WhatsApp si différent du téléphone
    sexe: str | None = None  # 'M', 'F', 'Autre'
    pays_residence: str | None = None
    nationalite: str | None = None
    numero_passeport: str | None = None
    validite_passeport: str | None = None  # Format ISO: YYYY-MM-DD
    nom_contact_urgence: str | None = None
    contact_urgence: str | None = None
    maladies_chroniques: str | None = None
    traitements_en_cours: str | None = None
    antecedents_recents: str | None = None
    grossesse: bool | None = None
    # Canal de vérification du kit MyMHC : email | sms | whatsapp
    canal_verification: str | None = None
    # Acceptation des CGU + politique de confidentialité (cases cochées)
    cgu_accepte: bool | None = None

    @model_validator(mode="after")
    def set_username_from_email(self):
        """Auto-inscription : le nom d'utilisateur est l'adresse e-mail."""
        self.username = str(self.email).strip()
        return self

    @field_validator('username')
    @classmethod
    def validate_username(cls, v: str | None) -> str:
        """Valider le nom d'utilisateur (e-mail ou identifiant classique)."""
        if not v or len(v.strip()) == 0:
            raise ValueError("Le nom d'utilisateur ne peut pas être vide")
        v = v.strip()
        if "@" in v:
            if len(v) > 255:
                raise ValueError("L'adresse e-mail est trop longue")
            return v
        if len(v) < 3:
            raise ValueError("Le nom d'utilisateur doit contenir au moins 3 caractères")
        if len(v) > 50:
            raise ValueError("Le nom d'utilisateur ne peut pas dépasser 50 caractères")
        if not v.replace('_', '').replace('-', '').isalnum():
            raise ValueError("Le nom d'utilisateur ne peut contenir que des lettres, chiffres, tirets et underscores")
        return v
    
    @field_validator('password')
    @classmethod
    def validate_password(cls, v: str) -> str:
        """Valider le mot de passe"""
        is_valid, error_message = UserService.validate_password(v)
        if not is_valid:
            raise ValueError(error_message)
        return v


class UserResponse(BaseModel):
    id: int
    email: str
    username: str
    full_name: str | None
    date_naissance: str | None = None  # Format ISO: YYYY-MM-DD
    telephone: str | None = None
    numero_whatsapp: str | None = None
    sexe: str | None = None
    pays_residence: str | None = None
    nationalite: str | None = None
    numero_passeport: str | None = None
    validite_passeport: str | None = None
    nom_contact_urgence: str | None = None
    contact_urgence: str | None = None
    is_active: bool
    role: str
    must_change_password: bool = False
    hospital_id: int | None = None
    hospital_nom: str | None = None
    email_verified: bool = False
    permissions: dict = {}

    @field_validator("date_naissance", "validite_passeport", mode="before")
    @classmethod
    def coerce_date_to_str(cls, v):
        if v is None:
            return None
        if isinstance(v, str):
            return v
        if hasattr(v, "isoformat"):
            return v.isoformat()
        return str(v)

    class Config:
        from_attributes = True


class RefreshTokenRequest(BaseModel):
    refresh_token: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class VerifyResetCodeRequest(BaseModel):
    email: EmailStr
    code: str


class ResetPasswordRequest(BaseModel):
    email: EmailStr
    token: str
    new_password: str


class VerifyEmailRequest(BaseModel):
    email: EmailStr
    code: str


class ResendVerificationCodeRequest(BaseModel):
    email: EmailStr
    channel: str | None = None  # email | sms | whatsapp


class GetMaskedEmailRequest(BaseModel):
    username_or_email: str


# Chemins accessibles tant que le mot de passe provisoire n'a pas été changé.
PASSWORD_CHANGE_ALLOWED_PREFIXES = (
    "/api/v1/auth/me",
    "/api/v1/auth/change-password",
    "/api/v1/auth/logout",
    "/api/v1/auth/refresh",
    "/api/v1/auth/forgot-password",
    "/api/v1/auth/verify-reset-code",
    "/api/v1/auth/reset-password",
)


def get_current_user(
    request: Request,
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
):
    """Get current authenticated user (raw SQL to avoid enum LookupError on role)."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    payload = decode_token(token)
    if payload is None or payload.get("type") != "access":
        raise credentials_exception
    username: str = payload.get("sub")
    if username is None:
        raise credentials_exception
    q = text("""
        SELECT id, username, email, full_name, is_active, hospital_id, reassureur_id, tpa_id,
               date_naissance, telephone, numero_whatsapp, sexe, validite_passeport,
               COALESCE(CAST(role AS TEXT), 'user') AS role_str,
               pays_residence, nationalite, numero_passeport,
               nom_contact_urgence, contact_urgence,
               COALESCE(session_version, 0) AS sv,
               COALESCE(must_change_password, false) AS mcp,
               COALESCE(is_superuser, false) AS is_superuser
        FROM users WHERE username = :u LIMIT 1
    """)
    row = db.execute(q, {"u": username}).fetchone()
    if not row:
        raise credentials_exception
    if not _check_session_version(payload, row):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session fermée (connexion depuis un autre appareil ou révocation). Reconnectez-vous.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not row.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is inactive"
        )
    if row.mcp and not any(
        request.url.path.startswith(p) for p in PASSWORD_CHANGE_ALLOWED_PREFIXES
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="PASSWORD_CHANGE_REQUIRED",
        )
    role_str = (row.role_str or "user").lower().strip()
    return SimpleNamespace(
        id=row.id,
        username=row.username,
        email=row.email,
        full_name=row.full_name,
        is_active=row.is_active,
        hospital_id=row.hospital_id,
        reassureur_id=row.reassureur_id,
        tpa_id=row.tpa_id,
        date_naissance=row.date_naissance,
        telephone=row.telephone,
        sexe=row.sexe,
        validite_passeport=row.validite_passeport,
        role=role_str,
        pays_residence=getattr(row, "pays_residence", None),
        nationalite=getattr(row, "nationalite", None),
        numero_passeport=getattr(row, "numero_passeport", None),
        nom_contact_urgence=getattr(row, "nom_contact_urgence", None),
        contact_urgence=getattr(row, "contact_urgence", None),
        numero_whatsapp=getattr(row, "numero_whatsapp", None),
        must_change_password=bool(getattr(row, "mcp", False)),
        is_superuser=bool(getattr(row, "is_superuser", False)),
    )


def get_current_user_optional(
    token: str = Depends(oauth2_scheme_optional),
    db: Session = Depends(get_db),
):
    """Get current user if Bearer token is present; otherwise return None (no 401)."""
    if token is None:
        return None
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    payload = decode_token(token)
    if payload is None or payload.get("type") != "access":
        return None
    username: str = payload.get("sub")
    if username is None:
        return None
    q = text("""
        SELECT id, username, email, full_name, is_active, hospital_id, reassureur_id, tpa_id,
               date_naissance, telephone, numero_whatsapp, sexe, validite_passeport,
               COALESCE(CAST(role AS TEXT), 'user') AS role_str,
               pays_residence, nationalite, numero_passeport,
               nom_contact_urgence, contact_urgence,
               COALESCE(session_version, 0) AS sv
        FROM users WHERE username = :u LIMIT 1
    """)
    row = db.execute(q, {"u": username}).fetchone()
    if not row or not row.is_active or not _check_session_version(payload, row):
        return None
    role_str = (row.role_str or "user").lower().strip()
    return SimpleNamespace(
        id=row.id,
        username=row.username,
        email=row.email,
        full_name=row.full_name,
        is_active=row.is_active,
        hospital_id=row.hospital_id,
        reassureur_id=row.reassureur_id,
        tpa_id=row.tpa_id,
        date_naissance=row.date_naissance,
        telephone=row.telephone,
        sexe=row.sexe,
        validite_passeport=row.validite_passeport,
        role=role_str,
        pays_residence=getattr(row, "pays_residence", None),
        nationalite=getattr(row, "nationalite", None),
        numero_passeport=getattr(row, "numero_passeport", None),
        nom_contact_urgence=getattr(row, "nom_contact_urgence", None),
        contact_urgence=getattr(row, "contact_urgence", None),
        numero_whatsapp=getattr(row, "numero_whatsapp", None),
    )


def require_admin_user(current_user=Depends(get_current_user)):
    """Require the current user to be an admin"""
    if getattr(current_user, "role", None) != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not enough permissions. Admin role required."
        )
    return current_user


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register(user_data: UserCreate, db: Session = Depends(get_db)):
    """
    Enregistrer un nouvel utilisateur.

    Le compte est inactif jusqu'à vérification de l'e-mail (code à 6 chiffres).
    Après validation du code via POST /verify-email, le compte est activé.
    """
    
    registration_username = str(user_data.email).strip()
    logger.info(f"Tentative d'inscription: username={registration_username}, email={user_data.email}")

    user: User | None = None
    resumed_pending = False

    try:
        existing = db.query(User).filter(
            (User.email == user_data.email) | (User.username == registration_username)
        ).first()
        if existing:
            if _is_pending_email_verification(existing):
                _apply_registration_payload(existing, user_data)
                user = existing
                resumed_pending = True
                db.commit()
                db.refresh(user)
                logger.info(
                    "Reprise inscription en attente pour user_id=%s (%s)",
                    user.id,
                    user.email,
                )
            else:
                if existing.email == user_data.email:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=(
                            "Cet e-mail est déjà utilisé. Connectez-vous ou utilisez "
                            "« Mot de passe oublié » pour récupérer votre compte."
                        ),
                    )
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Ce nom d'utilisateur est déjà pris",
                )

        if user is None:
            user = UserService.create_user(
                db=db,
                email=user_data.email,
                username=registration_username,
                password=user_data.password,
                full_name=user_data.full_name,
                date_naissance=user_data.date_naissance,
                telephone=user_data.telephone,
                numero_whatsapp=user_data.numero_whatsapp,
                sexe=user_data.sexe,
                pays_residence=user_data.pays_residence,
                nationalite=user_data.nationalite,
                numero_passeport=user_data.numero_passeport,
                validite_passeport=user_data.validite_passeport,
                nom_contact_urgence=user_data.nom_contact_urgence,
                contact_urgence=user_data.contact_urgence,
                role=Role.USER,
                is_active=False,
                created_by_id=None,
                send_welcome_email=False,
                maladies_chroniques=user_data.maladies_chroniques,
                traitements_en_cours=user_data.traitements_en_cours,
                antecedents_recents=user_data.antecedents_recents,
                grossesse=user_data.grossesse,
                cgu_accepte=user_data.cgu_accepte,
            )

        canal = (user_data.canal_verification or "email").strip().lower()
        _issue_verification_code(user, canal)
        db.commit()
        db.refresh(user)

        if resumed_pending:
            logger.info("Code de vérification renvoyé pour inscription reprise: %s", user.email)
        else:
            logger.info(
                f"✓ Utilisateur inscrit avec succès via /register: ID={user.id}, username={user.username}, email={user.email}"
            )

        verify_user = db.query(User).filter(User.id == user.id).first()
        if verify_user:
            logger.info(
                f"✓ Vérification: Utilisateur {user.username} confirmé dans la base de données (ID: {user.id})"
            )
        else:
            logger.error(
                f"✗ ERREUR: Utilisateur {user.username} non trouvé dans la base de données après création!"
            )

        return user

    except HTTPException as e:
        if user is not None and not resumed_pending and e.status_code == status.HTTP_503_SERVICE_UNAVAILABLE:
            _rollback_registration_user(db, user)
        logger.error(f"✗ Erreur lors de l'inscription de {user_data.username}: {e.detail}")
        raise
    except Exception as e:
        # Capturer toute autre exception
        logger.error(f"✗ Erreur inattendue lors de l'inscription de {user_data.username}: {str(e)}")
        logger.exception(e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Erreur lors de l'inscription: {str(e)}"
        )


@router.post("/login", response_model=Token)
async def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db)
):
    """
    Login and get access/refresh tokens.
    Uses raw SQL for user lookup to avoid SQLAlchemy Enum mismatch (DB stores 'admin', ORM expects 'ADMIN').
    """
    # Récupérer l'utilisateur en SQL brut pour éviter LookupError sur la colonne role (enum)
    q = text("""
        SELECT id, username, email, full_name, hashed_password, is_active, validation_inscription,
               COALESCE(email_verified, false) AS email_verified,
               COALESCE(CAST(role AS TEXT), 'user') AS role_str,
               COALESCE(failed_login_attempts, 0) AS failed_attempts,
               locked_until, COALESCE(session_version, 0) AS sv, last_device_id,
        COALESCE(must_change_password, false) AS mcp
        FROM users
        WHERE username = :u OR email = :u
        LIMIT 1
    """)
    row = db.execute(q, {"u": form_data.username}).fetchone()
    if not row:
        logger.warning(f"Tentative de connexion avec un identifiant inexistant: {form_data.username}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user_id = row.id
    username = row.username
    hashed_password = row.hashed_password
    is_active = row.is_active
    validation_inscription = row.validation_inscription or ""
    email_verified = _sql_bool(getattr(row, "email_verified", None))
    role_value = (row.role_str or "user").lower().strip()
    requires_email_verification = role_value == Role.USER.value

    locked_until = _as_datetime(row.locked_until)
    if locked_until and locked_until > datetime.utcnow():
        remaining = max(1, int((locked_until - datetime.utcnow()).total_seconds() // 60) + 1)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Compte temporairement bloqué après plusieurs mots de passe erronés. Réessayez dans {remaining} min "
                "ou utilisez « Mot de passe oublié »."
            ),
        )

    if not hashed_password:
        logger.error(f"Utilisateur {form_data.username} n'a pas de mot de passe hashé")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="User account configuration error"
        )
    try:
        password_valid = verify_password(form_data.password, hashed_password)
    except Exception as e:
        logger.error(f"Erreur lors de la vérification du mot de passe pour {form_data.username}: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred during password verification. Please try again."
        )
    if not password_valid:
        logger.warning(f"Tentative de connexion avec un mot de passe incorrect pour l'utilisateur: {form_data.username}")
        attempts = int(row.failed_attempts or 0) + 1
        if attempts >= settings.LOGIN_MAX_ATTEMPTS:
            db.execute(
                text("UPDATE users SET failed_login_attempts = 0, locked_until = :t WHERE id = :id"),
                {"t": datetime.utcnow() + timedelta(minutes=settings.LOGIN_LOCKOUT_MINUTES), "id": user_id},
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    f"Trop de mots de passe erronés : compte bloqué pendant {settings.LOGIN_LOCKOUT_MINUTES} minutes. "
                    "Utilisez « Mot de passe oublié » pour récupérer votre accès."
                ),
            )
        db.execute(text("UPDATE users SET failed_login_attempts = :n WHERE id = :id"), {"n": attempts, "id": user_id})
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if row.failed_attempts or row.locked_until:
        db.execute(
            text("UPDATE users SET failed_login_attempts = 0, locked_until = NULL WHERE id = :id"),
            {"id": user_id},
        )
        db.commit()
    if not is_active:
        if validation_inscription == "rejected":
            detail_msg = "Votre inscription a été refusée. Veuillez contacter le service client."
        elif requires_email_verification and not email_verified:
            detail_msg = (
                "Veuillez saisir le code de vérification reçu par e-mail pour activer votre compte."
            )
        elif requires_email_verification and validation_inscription == "approved" and email_verified:
            db.execute(
                text("UPDATE users SET is_active = true WHERE id = :id"),
                {"id": user_id},
            )
            db.commit()
            is_active = True
            logger.info(f"Compte auto-activé à la connexion (e-mail déjà vérifié): {username}")
        elif requires_email_verification and validation_inscription == "pending":
            detail_msg = (
                "Votre inscription est en cours de validation. Vous recevrez un e-mail lorsque votre compte sera activé."
            )
        else:
            detail_msg = "Compte désactivé. Contactez le service client."

        if not is_active:
            logger.warning(f"Tentative de connexion compte non actif: {form_data.username} (validation_inscription={validation_inscription})")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=detail_msg
            )
    try:
        if not settings.SECRET_KEY or settings.SECRET_KEY == "your-secret-key-change-in-production":
            logger.error("SECRET_KEY n'est pas configuré correctement")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Server configuration error"
            )
        # Assuré (MyMHC) : une seule session ; un nouvel appareil ferme la précédente
        # et déclenche un e-mail de notification.
        session_version = int(row.sv or 0)
        if role_value == Role.USER.value:
            device = _device_fingerprint(request)
            previous_device = row.last_device_id
            if previous_device and previous_device != device:
                session_version = bump_session_version(db, user_id)
                _notify_new_device_login(row.email, row.full_name)
            db.execute(text("UPDATE users SET last_device_id = :d WHERE id = :id"), {"d": device, "id": user_id})
            db.commit()
        access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
        access_token = create_access_token(
            data={"sub": username, "role": role_value, "sv": session_version},
            expires_delta=access_token_expires
        )
        refresh_token = create_refresh_token(
            data={"sub": username, "role": role_value, "sv": session_version}
        )
        try:
            redis = get_redis()
            if redis is not None:
                try:
                    _store_refresh_token(
                        redis,
                        user_id,
                        refresh_token,
                        settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
                    )
                except Exception as redis_error:
                    logger.error(f"Erreur lors du stockage du refresh token dans Redis: {redis_error}")
            else:
                logger.warning("Redis non disponible - le refresh token ne sera pas stocké")
        except Exception as redis_init_error:
            logger.warning(f"Redis non disponible (erreur d'initialisation): {redis_init_error}")
        logger.info(f"Connexion réussie pour l'utilisateur: {username} (ID: {user_id})")
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "must_change_password": bool(getattr(row, "mcp", False)),
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Erreur lors de la création des tokens pour {form_data.username}: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred during login. Please try again."
        )


@router.post("/refresh", response_model=Token)
async def refresh_token(
    token_data: RefreshTokenRequest,
    db: Session = Depends(get_db)
):
    """Refresh access token using refresh token (raw SQL to avoid enum error)."""
    payload = decode_token(token_data.refresh_token)
    if payload is None or payload.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token"
        )
    username: str = payload.get("sub")
    if not username:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")
    q = text(
        "SELECT id, username, is_active, COALESCE(CAST(role AS TEXT), 'user') AS role_str, "
        "COALESCE(session_version, 0) AS sv FROM users WHERE username = :u LIMIT 1"
    )
    row = db.execute(q, {"u": username}).fetchone()
    if not row or not row.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive"
        )
    if not _check_session_version(payload, row):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session fermée (connexion depuis un autre appareil ou révocation). Reconnectez-vous.",
        )
    user_id, username, is_active, role_str = row.id, row.username, row.is_active, (row.role_str or "user").lower().strip()
    try:
        redis = get_redis()
        if redis is not None:
            if not _refresh_token_is_valid(redis, user_id, token_data.refresh_token):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Refresh token not found or expired"
                )
    except HTTPException:
        raise
    except Exception as redis_init_error:
        logger.warning(f"Redis non disponible lors de la vérification du refresh token: {redis_init_error}")
    minutes = getattr(settings, "ACCESS_TOKEN_EXPIRE_MINUTES", 30)
    days = getattr(settings, "REFRESH_TOKEN_EXPIRE_DAYS", 7)
    token_claims = {"sub": username, "role": role_str, "sv": int(row.sv or 0)}
    access_token = create_access_token(
        data=token_claims,
        expires_delta=timedelta(minutes=minutes)
    )
    new_refresh_token = create_refresh_token(data=token_claims)
    try:
        redis = get_redis()
        if redis is not None:
            try:
                _rotate_refresh_token(
                    redis,
                    user_id,
                    token_data.refresh_token,
                    new_refresh_token,
                    days * 24 * 60 * 60,
                )
            except Exception as e:
                logger.warning(f"Erreur lors de la mise à jour du refresh token dans Redis: {e}")
    except Exception as redis_init_error:
        logger.warning(f"Redis non disponible lors de la mise à jour du refresh token: {redis_init_error}")
    return {
        "access_token": access_token,
        "refresh_token": new_refresh_token,
        "token_type": "bearer"
    }


@router.post("/logout")
async def logout(
    current_user=Depends(get_current_user)
):
    """Logout and invalidate refresh token"""
    try:
        redis = get_redis()
        if redis is not None:
            try:
                _revoke_all_refresh_tokens(redis, current_user.id)
            except Exception as e:
                logger.warning(f"Erreur lors de la suppression du refresh token dans Redis: {e}")
    except Exception as redis_init_error:
        logger.warning(f"Redis non disponible lors du logout: {redis_init_error}")
    return {"message": "Successfully logged out"}


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str
    confirm_password: str


@router.post("/change-password", response_model=Token)
async def change_password(
    body: ChangePasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Changer son mot de passe : ancien, nouveau et confirmation (§3.2).

    Les autres sessions sont fermées ; de nouveaux jetons sont renvoyés pour l'appareil courant.
    """
    row = db.execute(text("SELECT hashed_password FROM users WHERE id = :id"), {"id": current_user.id}).fetchone()
    if not row or not verify_password(body.current_password, row.hashed_password):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Le mot de passe actuel est incorrect.")
    if body.new_password != body.confirm_password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="La confirmation ne correspond pas au nouveau mot de passe.")
    if body.new_password == body.current_password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Le nouveau mot de passe doit être différent de l'actuel.")
    is_valid, error_message = UserService.validate_password(body.new_password)
    if not is_valid:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error_message)
    db.execute(
        text("UPDATE users SET hashed_password = :h, must_change_password = false WHERE id = :id"),
        {"h": get_password_hash(body.new_password), "id": current_user.id},
    )
    db.commit()
    sv = bump_session_version(db, current_user.id)
    if current_user.role == Role.USER.value:
        db.execute(
            text("UPDATE users SET last_device_id = :d WHERE id = :id"),
            {"d": _device_fingerprint(request), "id": current_user.id},
        )
        db.commit()
    claims = {"sub": current_user.username, "role": current_user.role, "sv": sv}
    refresh = create_refresh_token(data=claims)
    try:
        redis = get_redis()
        if redis is not None:
            _store_refresh_token(redis, current_user.id, refresh, settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60)
    except Exception as exc:
        logger.warning("Stockage refresh token impossible après changement de mot de passe: %s", exc)
    return {
        "access_token": create_access_token(
            data=claims, expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
        ),
        "refresh_token": refresh,
        "token_type": "bearer",
    }


@router.post("/sessions/revoke-all")
async def revoke_all_sessions(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Téléphone perdu : ferme à distance toutes les sessions, y compris celle-ci (§3.2)."""
    bump_session_version(db, current_user.id)
    db.execute(text("UPDATE users SET last_device_id = NULL WHERE id = :id"), {"id": current_user.id})
    db.commit()
    return {"message": "Toutes les sessions ont été fermées. Reconnectez-vous."}


class FcmTokenUpdate(BaseModel):
    """Jeton FCM de l’appareil (Firebase Cloud Messaging) pour les notifications push."""

    fcm_registration_token: str


@router.put("/me/fcm-token")
async def register_fcm_token(
    body: FcmTokenUpdate,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Enregistrer ou mettre à jour le jeton push de l’app mobile (médecin référent, assuré, etc.).
    À appeler après connexion une fois Firebase Messaging initialisé.
    """
    token = (body.fcm_registration_token or "").strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="fcm_registration_token requis",
        )
    user = db.query(User).filter(User.id == current_user.id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Utilisateur introuvable")
    user.fcm_registration_token = token
    db.commit()
    return {"ok": True, "message": "Jeton FCM enregistré"}


@router.delete("/me/fcm-token")
async def clear_fcm_token(
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Supprimer le jeton (ex. déconnexion de l’app)."""
    user = db.query(User).filter(User.id == current_user.id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Utilisateur introuvable")
    user.fcm_registration_token = None
    db.commit()
    return {"ok": True, "message": "Jeton FCM supprimé"}


@router.get("/me", response_model=UserResponse)
async def get_current_user_info(
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get current user information"""
    date_naissance_str = None
    if getattr(current_user, "date_naissance", None):
        d = current_user.date_naissance
        date_naissance_str = d.isoformat() if hasattr(d, "isoformat") else str(d)
    validite_passeport_str = None
    if getattr(current_user, "validite_passeport", None):
        v = current_user.validite_passeport
        validite_passeport_str = v.isoformat() if hasattr(v, "isoformat") else str(v)
    hospital_nom = None
    if getattr(current_user, "hospital_id", None):
        hospital = db.query(Hospital).filter(Hospital.id == current_user.hospital_id).first()
        if hospital:
            hospital_nom = hospital.nom
    role_str = getattr(current_user, "role", "user")
    if hasattr(role_str, "value"):
        role_str = role_str.value
    role_str = str(role_str) if role_str else "user"
    return {
        "id": current_user.id,
        "email": current_user.email,
        "username": current_user.username,
        "full_name": current_user.full_name,
        "date_naissance": date_naissance_str,
        "telephone": getattr(current_user, "telephone", None),
        "sexe": getattr(current_user, "sexe", None),
        "pays_residence": getattr(current_user, "pays_residence", None),
        "nationalite": getattr(current_user, "nationalite", None),
        "numero_passeport": getattr(current_user, "numero_passeport", None),
        "validite_passeport": validite_passeport_str,
        "nom_contact_urgence": getattr(current_user, "nom_contact_urgence", None),
        "contact_urgence": getattr(current_user, "contact_urgence", None),
        "is_active": current_user.is_active,
        "is_superuser": getattr(current_user, "is_superuser", False),
        "must_change_password": getattr(current_user, "must_change_password", False),
        "role": role_str,
        "hospital_id": getattr(current_user, "hospital_id", None),
        "hospital_nom": hospital_nom,
        "permissions": permissions_for_role(role_str),
    }


@router.post("/forgot-password")
async def forgot_password(
    request: ForgotPasswordRequest,
    db: Session = Depends(get_db)
):
    """Request password reset - sends reset code to email"""
    user = db.query(User).filter(User.email == request.email).first()
    
    # Always return success to prevent email enumeration
    if not user:
        return {"message": "If the email exists, a reset code has been sent"}
    
    # Vérifier si l'utilisateur est bloqué (trop de tentatives)
    try:
        redis = get_redis()
        if redis is not None:
            try:
                block_key = f"password_reset_block:{user.id}"
                blocked_until = redis.get(block_key)
                if blocked_until:
                    import time
                    blocked_until_ts = float(blocked_until)
                    remaining_time = int(blocked_until_ts - time.time())
                    if remaining_time > 0:
                        hours = remaining_time // 3600
                        minutes = (remaining_time % 3600) // 60
                        raise HTTPException(
                            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail=f"Trop de tentatives. Veuillez réessayer dans {hours}h {minutes}min."
                        )
                    else:
                        # Le blocage est expiré, le supprimer
                        redis.delete(block_key)
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"Erreur lors de la vérification du blocage: {e}")
    except HTTPException:
        raise
    except Exception as redis_init_error:
        logger.warning(f"Redis non disponible (erreur d'initialisation): {redis_init_error}")
    
    # Vérifier s'il y a déjà un code actif (pour éviter le spam)
    try:
        redis = get_redis()
        if redis is not None:
            try:
                active_code_key = f"password_reset_active:{user.id}"
                active_code = redis.get(active_code_key)
                if active_code:
                    # Il y a déjà un code actif, retourner un message mais ne pas renvoyer
                    return {
                        "message": "If the email exists, a reset code has been sent",
                        "code_already_sent": True
                    }
            except Exception as e:
                logger.error(f"Erreur lors de la vérification du code actif: {e}")
    except Exception as redis_init_error:
        logger.warning(f"Redis non disponible: {redis_init_error}")
    
    # Generate 6-digit code
    reset_code = ''.join(random.choices(string.digits, k=6))
    
    # Store code in Redis with 10 minutes expiry
    try:
        redis = get_redis()
        if redis is not None:
            try:
                redis_key = f"password_reset:{user.id}:{reset_code}"
                redis.setex(redis_key, 600, user.email)  # 10 minutes
                
                # Also store by email for lookup
                redis_email_key = f"password_reset_email:{request.email}"
                redis.setex(redis_email_key, 600, reset_code)
                
                # Marquer qu'un code est actif
                active_code_key = f"password_reset_active:{user.id}"
                redis.setex(active_code_key, 600, reset_code)  # 10 minutes
                
                # Réinitialiser le compteur de tentatives
                attempts_key = f"password_reset_attempts:{user.id}"
                redis.setex(attempts_key, 600, "0")  # 10 minutes
            except Exception as e:
                logger.error(f"Erreur lors du stockage du code de réinitialisation dans Redis: {e}")
                # En mode dégradé, on continue sans Redis
        else:
            logger.warning("Redis non disponible - le code de réinitialisation ne sera pas stocké")
    except Exception as redis_init_error:
        logger.warning(f"Redis non disponible (erreur d'initialisation): {redis_init_error}")
    
    # Envoyer l'email de réinitialisation
    try:
        UserService.send_password_reset_email(user, reset_code)
    except Exception as e:
        logger.error(f"Erreur lors de l'envoi de l'email de réinitialisation: {str(e)}")
        # Ne pas faire échouer la requête si l'email échoue (pour éviter l'énumération d'emails)
        # En développement, on peut logger le code
        if settings.DEBUG or settings.ENVIRONMENT == "development":
            logger.info(f"Password reset code for {request.email}: {reset_code}")
    
    return {"message": "If the email exists, a reset code has been sent"}


@router.post("/verify-reset-code")
async def verify_reset_code(
    request: VerifyResetCodeRequest,
    db: Session = Depends(get_db)
):
    """Verify password reset code"""
    user = db.query(User).filter(User.email == request.email).first()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    
    # Vérifier si l'utilisateur est bloqué
    try:
        redis = get_redis()
        if redis is not None:
            try:
                block_key = f"password_reset_block:{user.id}"
                blocked_until = redis.get(block_key)
                if blocked_until:
                    import time
                    blocked_until_ts = float(blocked_until)
                    remaining_time = int(blocked_until_ts - time.time())
                    if remaining_time > 0:
                        hours = remaining_time // 3600
                        minutes = (remaining_time % 3600) // 60
                        raise HTTPException(
                            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail=f"Trop de tentatives. Veuillez réessayer dans {hours}h {minutes}min."
                        )
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"Erreur lors de la vérification du blocage: {e}")
    except HTTPException:
        raise
    except Exception as redis_init_error:
        logger.warning(f"Redis non disponible: {redis_init_error}")
    
    # Vérifier le nombre de tentatives
    attempts_key = f"password_reset_attempts:{user.id}"
    max_attempts = 5
    block_duration = 7200  # 2 heures en secondes
    
    # Check code in Redis
    try:
        redis = get_redis()
        if redis is not None:
            try:
                redis_email_key = f"password_reset_email:{request.email}"
                stored_code = redis.get(redis_email_key)
                
                if not stored_code or stored_code != request.code:
                    # Code invalide, incrémenter les tentatives
                    current_attempts = redis.get(attempts_key)
                    attempts = int(current_attempts) if current_attempts else 0
                    attempts += 1
                    
                    if attempts >= max_attempts:
                        # Bloquer l'utilisateur pendant 2 heures
                        import time
                        block_key = f"password_reset_block:{user.id}"
                        redis.setex(block_key, block_duration, str(time.time() + block_duration))
                        redis.delete(attempts_key)
                        raise HTTPException(
                            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail="Trop de tentatives échouées. Veuillez réessayer dans 2 heures."
                        )
                    else:
                        # Mettre à jour le compteur de tentatives
                        ttl = redis.ttl(redis_email_key)  # Récupérer le TTL restant
                        if ttl > 0:
                            redis.setex(attempts_key, ttl, str(attempts))
                        else:
                            redis.setex(attempts_key, 600, str(attempts))  # 10 minutes par défaut
                        
                        remaining_attempts = max_attempts - attempts
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Code invalide. Il vous reste {remaining_attempts} tentative(s)."
                        )
                
                # Code valide, réinitialiser les tentatives
                redis.delete(attempts_key)
                
                # Generate a token for password reset (valid for 15 minutes)
                reset_token = ''.join(random.choices(string.ascii_letters + string.digits, k=32))
                redis_token_key = f"password_reset_token:{request.email}"
                redis.setex(redis_token_key, 900, reset_token)  # 15 minutes
                
                # Delete the code to prevent reuse
                redis.delete(redis_email_key)
                redis.delete(f"password_reset:{user.id}:{request.code}")
                redis.delete(f"password_reset_active:{user.id}")
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"Erreur lors de la vérification du code dans Redis: {e}")
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="An error occurred during code verification"
                )
        else:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Password reset service is temporarily unavailable"
            )
    except HTTPException:
        raise
    except Exception as redis_init_error:
        logger.error(f"Redis non disponible (erreur d'initialisation): {redis_init_error}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Password reset service is temporarily unavailable"
        )
    
    return {"token": reset_token, "message": "Code verified successfully"}


@router.post("/reset-password")
async def reset_password(
    request: ResetPasswordRequest,
    db: Session = Depends(get_db)
):
    """Reset password with token"""
    user = db.query(User).filter(User.email == request.email).first()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    
    # Verify token
    try:
        redis = get_redis()
        if redis is not None:
            try:
                redis_token_key = f"password_reset_token:{request.email}"
                stored_token = redis.get(redis_token_key)
                
                if not stored_token or stored_token != request.token:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Invalid or expired reset token"
                    )
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"Erreur lors de la vérification du token dans Redis: {e}")
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="An error occurred during token verification"
                )
        else:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Password reset service is temporarily unavailable"
            )
    except HTTPException:
        raise
    except Exception as redis_init_error:
        logger.error(f"Redis non disponible (erreur d'initialisation): {redis_init_error}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Password reset service is temporarily unavailable"
        )
    
    # Validate password using service
    is_valid, error_message = UserService.validate_password(request.new_password)
    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_message
        )
    
    # Update password
    user.hashed_password = get_password_hash(request.new_password)
    user.must_change_password = False
    db.commit()
    
    # Delete token to prevent reuse
    try:
        redis = get_redis()
        if redis is not None:
            try:
                redis_token_key = f"password_reset_token:{request.email}"
                redis.delete(redis_token_key)
                
                # Invalidate all refresh tokens for security (toutes sessions)
                _revoke_all_refresh_tokens(redis, user.id)
            except Exception as e:
                logger.warning(f"Erreur lors de la suppression des tokens dans Redis: {e}")
    except Exception as redis_init_error:
        logger.warning(f"Redis non disponible lors de la suppression des tokens: {redis_init_error}")
    
    return {"message": "Password reset successfully"}


@router.post("/verify-email")
async def verify_email(
    request: VerifyEmailRequest,
    db: Session = Depends(get_db)
):
    """Vérifier l'e-mail avec le code ; active le compte (flux inscription standard)."""
    user = db.query(User).filter(User.email == request.email).first()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Utilisateur non trouvé"
        )
    
    if user.is_active and user.email_verified:
        return {"message": "Compte déjà activé"}

    if user.email_verified and not user.is_active:
        vi = getattr(user, "validation_inscription", None) or ""
        if vi == "rejected":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Inscription refusée. L'activation est impossible.",
            )
        if vi == "approved":
            user.is_active = True
            db.commit()
            logger.info(f"Compte activé (e-mail déjà vérifié): {user.username} ({user.email})")
            return {"message": "Compte activé. Vous pouvez vous connecter."}
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Cette adresse e-mail est déjà vérifiée. Votre compte est en attente de validation."
            ),
        )

    # Vérifier le code dans Redis
    try:
        redis = get_redis()
        if redis is not None:
            try:
                redis_email_key = f"email_verification_email:{request.email}"
                stored_code = redis.get(redis_email_key)
                
                if not stored_code or stored_code != request.code:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Code de vérification invalide ou expiré"
                    )
                
                user.email_verified = True
                user.validation_inscription = "approved"
                user.is_active = True
                db.commit()
                
                # Supprimer le code pour éviter la réutilisation
                redis.delete(redis_email_key)
                redis.delete(f"email_verification:{user.id}:{request.code}")
                
                logger.info(f"Compte activé après vérification e-mail: {user.username} ({user.email})")
                
                return {
                    "message": "Compte activé. Vous pouvez vous connecter.",
                }
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"Erreur lors de la vérification du code dans Redis: {e}")
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Une erreur est survenue lors de la vérification du code"
                )
        else:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Service de vérification temporairement indisponible"
            )
    except HTTPException:
        raise
    except Exception as redis_init_error:
        logger.error(f"Redis non disponible (erreur d'initialisation): {redis_init_error}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service de vérification temporairement indisponible"
        )


@router.get("/verify-email-link")
async def verify_email_link(
    token: str = Query(..., description="Jeton reçu dans l'e-mail de vérification"),
    db: Session = Depends(get_db),
):
    """Active le compte en un clic (bouton ou lien dans l'e-mail). Redirige vers le site (login)."""
    site_base = (getattr(settings, "ASSURANCE_SITE_WEB", "") or "").strip().rstrip("/")

    def redirect_ok(message: str) -> RedirectResponse:
        if not site_base:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="ASSURANCE_SITE_WEB non configuré : impossible de rediriger après vérification.",
            )
        url = f"{site_base}/login.html?verified=1&message={quote_plus(message)}"
        return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)

    def redirect_err(message: str) -> RedirectResponse:
        if not site_base:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)
        url = f"{site_base}/login.html?verify_link_error=1&message={quote_plus(message)}"
        return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)

    decoded = decode_email_verification_token(token)
    if not decoded:
        return redirect_err(
            "Lien invalide ou expiré. Réessayez depuis la page de vérification ou demandez un nouveau code."
        )

    user_id, email_norm = decoded
    user = db.query(User).filter(User.id == user_id).first()
    if not user or (user.email or "").strip().lower() != email_norm:
        return redirect_err("Lien invalide. Demandez un nouveau code de vérification.")

    if user.is_active and user.email_verified:
        return redirect_ok("Votre compte est déjà activé. Vous pouvez vous connecter.")

    if user.email_verified and not user.is_active:
        vi = getattr(user, "validation_inscription", None) or ""
        if vi == "rejected":
            return redirect_err("Inscription refusée. L'activation est impossible.")
        return redirect_err(
            "Ce compte nécessite une autre étape d'activation. Consultez vos e-mails ou contactez le support."
        )

    user.email_verified = True
    user.validation_inscription = "approved"
    user.is_active = True
    db.commit()

    try:
        redis = get_redis()
        if redis is not None:
            try:
                redis.delete(f"email_verification_email:{user.email}")
            except Exception as e:
                logger.warning("Redis cleanup après lien e-mail: %s", e)
    except Exception:
        pass

    logger.info("Compte activé via lien e-mail pour user_id=%s", user.id)
    return redirect_ok("Compte activé. Vous pouvez vous connecter.")


@router.get("/confirm-inscription")
async def confirm_inscription(
    token: str = Query(..., description="Token d'activation finale d'inscription"),
    db: Session = Depends(get_db),
):
    """Ancien flux : activer un compte déjà approuvé (lien e-mail). Les nouvelles inscriptions passent par /verify-email."""
    site_base = (getattr(settings, "ASSURANCE_SITE_WEB", "") or "").strip().rstrip("/")

    def build_redirect(status_value: str, message: str) -> RedirectResponse:
        if site_base:
            url = f"{site_base}/confirm-inscription.html?status={quote_plus(status_value)}&message={quote_plus(message)}"
            return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)

    user_id = decode_inscription_activation_token(token)
    if user_id is None:
        return build_redirect("error", "Lien d'activation invalide ou expiré.")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        return build_redirect("error", "Utilisateur introuvable.")

    current_status = getattr(user, "validation_inscription", None)
    if current_status == "rejected":
        return build_redirect("error", "Votre inscription a été refusée. L'activation est impossible.")
    if current_status != "approved":
        return build_redirect("error", "Votre inscription n'est pas encore approuvée.")
    if user.is_active:
        return build_redirect("already_active", "Votre compte est déjà activé. Vous pouvez vous connecter sur l'application mobile.")

    user.is_active = True
    user.email_verified = True
    db.commit()

    logger.info("Compte activé via lien email pour user_id=%s", user.id)
    return build_redirect("success", "Votre compte est maintenant activé. Vous pouvez vous connecter sur l'application mobile.")


@router.post("/resend-verification-code")
async def resend_verification_code(
    request: ResendVerificationCodeRequest,
    db: Session = Depends(get_db)
):
    """Renvoyer le code de vérification par email"""
    user = db.query(User).filter(User.email == request.email).first()
    
    # Toujours retourner un succès pour éviter l'énumération d'emails
    if not user:
        return {"message": "Si cet email existe, un code de vérification a été envoyé"}
    
    if user.is_active:
        return {"message": "Compte déjà activé"}

    if user.email_verified and not user.is_active:
        # Ancien flux (e-mail déjà marqué vérifié avant activation) : ne pas envoyer de code piège
        return {"message": "Si cet email existe, un code de vérification a été envoyé"}

    canal = (request.channel or "email").strip().lower()
    try:
        _issue_verification_code(user, canal)
    except HTTPException as e:
        # Canal sans destination (SMS/WhatsApp sans numéro) : message neutre.
        # En revanche un échec d'envoi (5xx) doit remonter : sinon l'écran
        # mobile afficherait « code envoyé » alors que rien n'est parti.
        if e.status_code and e.status_code >= 500:
            raise
        return {"message": "Si cet email existe, un code de vérification a été envoyé"}

    return {"message": "Si cet email existe, un code de vérification a été envoyé"}


@router.post("/get-masked-email")
async def get_masked_email(
    request: GetMaskedEmailRequest,
    db: Session = Depends(get_db)
):
    """Récupérer l'email masqué depuis un username ou email"""
    # Chercher l'utilisateur par username ou email
    user = db.query(User).filter(
        (User.username == request.username_or_email) | (User.email == request.username_or_email)
    ).first()
    
    # Toujours retourner un résultat pour éviter l'énumération
    if not user:
        # Retourner un email masqué fictif pour éviter l'énumération
        if '@' in request.username_or_email:
            # C'est déjà un email, le masquer
            email_parts = request.username_or_email.split('@')
            if len(email_parts) == 2:
                local_part = email_parts[0]
                domain = email_parts[1]
                masked_local = local_part[:2] + '***' if len(local_part) > 2 else '***'
                masked_email = f"{masked_local}@{domain}"
                return {"masked_email": masked_email, "exists": False}
        return {"masked_email": "***@***", "exists": False}
    
    # Masquer l'email réel
    email_parts = user.email.split('@')
    if len(email_parts) == 2:
        local_part = email_parts[0]
        domain = email_parts[1]
        # Afficher les 2 premiers caractères, puis ***
        masked_local = local_part[:2] + '***' if len(local_part) > 2 else '***'
        masked_email = f"{masked_local}@{domain}"
        return {"masked_email": masked_email, "email": user.email, "exists": True}
    
    return {"masked_email": "***@***", "exists": False}

