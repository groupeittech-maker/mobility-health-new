import time
from datetime import datetime

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from sqlalchemy import text

from app.core.database import SessionLocal
from app.models.audit import AuditLog
from app.core.security import decode_token

_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class AuditMiddleware(BaseHTTPMiddleware):
    """Persiste dans `audit_logs` les requêtes mutantes (POST/PUT/PATCH/DELETE).

    Les GET ne sont pas journalisés (volume) ; les mutations admin sensibles
    restent de plus tracées finement par les AuditLog explicites des routers.
    Ne doit jamais faire échouer la requête : toute erreur d'audit est ignorée.
    """

    async def dispatch(self, request: Request, call_next):
        method = request.method.upper()
        path = request.url.path
        should_audit = method in _MUTATING_METHODS and path.startswith("/api/")

        user_id = None
        user_role = None
        if should_audit:
            auth_header = request.headers.get("Authorization")
            if auth_header and auth_header.startswith("Bearer "):
                payload = decode_token(auth_header.split(" ", 1)[1])
                username = payload.get("sub") if payload else None
                if username:
                    user_id, db_role = self._resolve_user(username)
                    user_role = db_role or (payload.get("role") if payload else None)

        started = time.perf_counter()
        response = await call_next(request)
        duration_ms = int((time.perf_counter() - started) * 1000)

        if should_audit:
            try:
                client_ip = (
                    request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
                    or (request.client.host if request.client else None)
                )
                db = SessionLocal()
                try:
                    db.add(AuditLog(
                        timestamp=datetime.utcnow(),
                        method=method,
                        path=path,
                        query_params=str(request.query_params) if request.query_params else None,
                        user_id=user_id,
                        user_role=user_role,
                        client_ip=client_ip,
                        user_agent=request.headers.get("user-agent"),
                        status_code=response.status_code,
                        duration_ms=duration_ms,
                    ))
                    db.commit()
                finally:
                    db.close()
            except Exception:
                pass

        return response

    @staticmethod
    def _resolve_user(username: str):
        """(id, role) depuis la base — le rôle du JWT peut être périmé."""
        db = SessionLocal()
        try:
            row = db.execute(
                text("SELECT id, COALESCE(CAST(role AS TEXT), 'user') AS role_str "
                     "FROM users WHERE username = :u LIMIT 1"),
                {"u": username},
            ).fetchone()
            return (row.id, row.role_str) if row else (None, None)
        except Exception:
            return (None, None)
        finally:
            db.close()
