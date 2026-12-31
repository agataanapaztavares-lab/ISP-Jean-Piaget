"""Autenticação, licença, permissões por módulo/acção/âmbito e protecção de campos sensíveis."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .audit import record_audit
from .database import get_db
from .models import BANK_FIELDS, SALARY_FIELDS, Permission, PlatformLicense, SENSITIVE_FIELDS, User, UserSession, utcnow
from .security import decode_token

bearer = HTTPBearer(auto_error=False)

ALL_MODULES = [
    "users", "permissions", "departments", "sectors", "categories", "workers",
    "contracts", "courses", "curricular_units", "teaching_assignments",
    "worker_movements", "worker_documents", "documents", "audit", "licenses", "sync", "reports",
    "schedules", "leave", "pedagogical",
]
ALL_ACTIONS = [
    "read", "create", "update", "delete", "deactivate", "export", "approve",
    "read_sensitive", "bank_read", "bank_update", "salary_read", "generate", "admin",
]


def ensure_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def effective_license(db: Session) -> tuple[PlatformLicense | None, str]:
    lic = db.execute(select(PlatformLicense).order_by(PlatformLicense.created_at.desc()).limit(1)).scalar_one_or_none()
    if lic is None:
        return None, "missing"
    if lic.status in ("suspended", "revoked"):
        return lic, lic.status
    if ensure_utc(lic.expires_at) <= utcnow():
        return lic, "expired"
    return lic, "active"


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Autenticação necessária")
    try:
        payload = decode_token(credentials.credentials)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token inválido ou expirado") from exc
    if payload.get("typ") != "access":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Tipo de token inválido")
    session = db.get(UserSession, payload.get("sid"))
    if session is None or session.revoked_at is not None or ensure_utc(session.expires_at) <= utcnow():
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sessão revogada ou expirada")
    user = db.get(User, payload.get("sub"))
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Utilizador inactivo ou inexistente")
    request.state.device_id = payload.get("dev") or session.device_id
    return user


def require_license(
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """Bloqueia funcionalidades protegidas sem apagar nem alterar dados."""
    lic, state = effective_license(db)
    if state != "active" and not user.is_superadmin:
        record_audit(
            db, actor=user, action="license.blocked", module="licenses",
            result="denied", after={"license_state": state},
            device_id=getattr(request.state, "device_id", None),
            ip_address=request.client.host if request.client else None,
        )
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"LICENSA_INACTIVA:{state}")
    return user


def get_user_permission(db: Session, user: User, module: str, action: str) -> Permission | None:
    """Devolve a permissão efetiva. Em bases legadas com duplicados, vence a mais recente."""
    if user.is_superadmin:
        return Permission(user_id=user.id, module=module, action=action, scope="global", scope_key="*")
    stmt = select(Permission).where(
        Permission.user_id == user.id,
        Permission.module == module,
        Permission.action == action,
    ).order_by(Permission.created_at.desc(), Permission.id.desc()).limit(1)
    return db.execute(stmt).scalars().first()


def get_user_permissions(db: Session, user: User) -> list[Permission]:
    """Lista efetiva de permissões (uma por módulo/ação), tolerante a duplicados legados."""
    if user.is_superadmin:
        return []
    stmt = select(Permission).where(Permission.user_id == user.id).order_by(
        Permission.created_at.desc(), Permission.id.desc(),
    )
    effective: dict[tuple[str, str], Permission] = {}
    for perm in db.execute(stmt).scalars():
        key = (perm.module, perm.action)
        if key not in effective:
            effective[key] = perm
    return sorted(effective.values(), key=lambda p: (p.module, p.action))


def allowed_department_ids(db: Session, user: User, permission: Permission | None) -> set[str] | None:
    """None = acesso a todos os departamentos; conjunto = apenas os departamentos autorizados; vazio = sem acesso."""
    if user.is_superadmin:
        return None
    if permission is None:
        return set()
    if permission.scope == "global":
        return None
    if permission.scope == "self":
        return {user.department_id} if user.department_id else set()
    if permission.scope == "department":
        # Decisão funcional: department + "*" significa todos os departamentos.
        if (permission.scope_key or "").strip() == "*":
            return None
        return {part.strip() for part in (permission.scope_key or "").split(",") if part.strip()}
    # Âmbito desconhecido: negar por omissão (fail closed).
    return set()


def check_department_access(db: Session, user: User, module: str, action: str, department_id: str | None) -> None:
    perm = get_user_permission(db, user, module, action)
    allowed = allowed_department_ids(db, user, perm)
    if allowed is None:
        return
    if department_id not in allowed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acesso restrito por departamento")


def require_perm(module: str, action: str, *, enforce_license: bool = True) -> Callable:
    base_dep = require_license if enforce_license else get_current_user

    def dependency(
        request: Request,
        user: User = Depends(base_dep),
        db: Session = Depends(get_db),
    ) -> tuple[User, Permission | None]:
        perm = get_user_permission(db, user, module, action)
        if user.is_superadmin or perm is not None:
            return user, perm
        record_audit(
            db, actor=user, action=f"{module}.{action}", module=module,
            result="denied", device_id=getattr(request.state, "device_id", None),
            ip_address=request.client.host if request.client else None,
        )
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Sem permissão: {module}:{action}")

    return dependency


def has_action(db: Session, user: User, module: str, action: str) -> bool:
    if user.is_superadmin:
        return True
    return get_user_permission(db, user, module, action) is not None


def has_sensitive_access(db: Session, user: User, entity: str) -> bool:
    return has_action(db, user, entity, "read_sensitive")


def has_bank_access(db: Session, user: User) -> bool:
    return has_action(db, user, "workers", "bank_read")


def has_salary_access(db: Session, user: User) -> bool:
    return has_action(db, user, "contracts", "salary_read")


def log_sensitive_read(db: Session, user: User, action: str, module: str, entity_id: str, request: Request, detail: dict | None = None):
    dev, ip = client_info(request)
    record_audit(db, actor=user, action=action, module=module, entity_type=module,
                 entity_id=entity_id, after=detail, device_id=dev, ip_address=ip)
    db.commit()


REDACTED_FIELDS = {"password_hash", "totp_secret", "token_hash"}


def model_to_dict(obj: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for column in obj.__table__.columns:
        if column.name in REDACTED_FIELDS:
            continue
        value = getattr(obj, column.name)
        if isinstance(value, datetime):
            value = value.isoformat()
        elif hasattr(value, "isoformat"):
            value = value.isoformat()
        out[column.name] = value
    return out


def serialize(db: Session, user: User, entity: str, obj: Any, *, sensitive: bool = True) -> dict[str, Any]:
    data = model_to_dict(obj)
    if sensitive:
        if entity in SENSITIVE_FIELDS and not has_sensitive_access(db, user, entity):
            for field in SENSITIVE_FIELDS[entity]:
                if field in data:
                    data[field] = None
            data["_sensitive_masked"] = True
        if entity == "workers" and not has_bank_access(db, user):
            for field in BANK_FIELDS:
                if field in data:
                    data[field] = None
            data["_bank_masked"] = True
        if entity == "contracts" and not has_salary_access(db, user):
            for field in SALARY_FIELDS:
                if field in data:
                    data[field] = None
            data["_salary_masked"] = True
    return data


def client_info(request: Request) -> tuple[str | None, str | None]:
    dev = getattr(request.state, "device_id", None)
    ip = request.client.host if request.client else None
    return dev, ip


def parse_iso_date(value: str | None):
    if not value:
        return None
    return datetime.fromisoformat(value).date()
