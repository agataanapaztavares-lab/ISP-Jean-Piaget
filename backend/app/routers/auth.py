"""Autenticação, sessões e criação do primeiro Administrador Principal."""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

import jwt
import pyotp
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..audit import record_audit, verify_audit_chain
from ..config import settings
from ..database import get_db
from ..deps import client_info, effective_license, ensure_utc, get_current_user, model_to_dict, utcnow
from ..models import AuditEvent, PlatformLicense, User, UserSession
from ..schemas import BootstrapIn, LoginIn, LogoutIn, MfaDisableIn, MfaEnableIn, MfaSetupIn, MfaVerifyIn, RefreshIn
from ..security import (
    bootstrap_token_path,
    create_token,
    decode_token,
    get_or_create_bootstrap_token,
    hash_password,
    hash_token,
    rotate_bootstrap_token,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _issue_session(db: Session, user: User, device_id: str, request: Request) -> dict:
    sid = secrets.token_urlsafe(24)
    access, access_exp = create_token(user.id, sid, "access", device_id)
    refresh, refresh_exp = create_token(user.id, sid, "refresh", device_id)
    dev, ip = client_info(request)
    db.add(UserSession(
        id=sid,
        user_id=user.id,
        token_hash=hash_token(refresh),
        device_id=device_id or "web",
        user_agent=(request.headers.get("user-agent") or "")[:255],
        ip_address=ip,
        expires_at=refresh_exp,
    ))
    record_audit(db, actor=user, action="auth.login", module="auth", device_id=dev, ip_address=ip,
                 after={"device_id": device_id})
    db.commit()
    return {
        "access_token": access,
        "refresh_token": refresh,
        "token_type": "bearer",
        "access_expires_at": access_exp.isoformat(),
        "refresh_expires_at": refresh_exp.isoformat(),
        "user": model_to_dict(user),
    }


@router.get("/bootstrap-status")
def bootstrap_status(db: Session = Depends(get_db)):
    count = db.execute(select(func.count(User.id))).scalar_one()
    return {"needs_bootstrap": count == 0, "token_file": bootstrap_token_path().name if count == 0 else None}


@router.post("/bootstrap", status_code=status.HTTP_201_CREATED)
def bootstrap(payload: BootstrapIn, request: Request, db: Session = Depends(get_db)):
    count = db.execute(select(func.count(User.id))).scalar_one()
    if count > 0:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Administrador Principal já existe")
    expected = get_or_create_bootstrap_token()
    if not expected or not secrets.compare_digest(payload.bootstrap_token, expected):
        record_audit(db, action="auth.bootstrap", module="auth", result="denied",
                     ip_address=request.client.host if request.client else None)
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Token de primeiro acesso inválido")
    user = User(
        username=payload.username.strip(),
        full_name=payload.full_name.strip(),
        email=str(payload.email).lower().strip(),
        password_hash=hash_password(payload.password),
        is_superadmin=True,
        is_active=True,
    )
    db.add(user)
    db.flush()
    now = utcnow()
    db.add(PlatformLicense(
        kind="demo_7d",
        issued_to="ISP Jean Piaget de Benguela",
        issued_by=user.id,
        starts_at=now,
        expires_at=now + timedelta(days=settings.license_demo_days),
        status="active",
        notes="Licença de demonstração emitida no primeiro acesso",
    ))
    record_audit(db, actor=user, action="auth.bootstrap", module="auth",
                 after={"username": user.username, "is_superadmin": True, "license_days": settings.license_demo_days},
                 device_id="bootstrap")
    db.commit()
    rotate_bootstrap_token()
    return _issue_session(db, user, "bootstrap-web", request)


@router.post("/login")
def login(payload: LoginIn, request: Request, db: Session = Depends(get_db)):
    user = db.execute(select(User).where(User.username == payload.username.strip())).scalar_one_or_none()
    dev, ip = client_info(request)
    if user is None or not user.is_active:
        record_audit(db, actor=user, action="auth.login", module="auth", result="denied",
                     device_id=payload.device_id, ip_address=ip, after={"username": payload.username})
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Credenciais inválidas")
    now = utcnow()
    if user.locked_until and ensure_utc(user.locked_until) > now:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Conta temporariamente bloqueada")
    if not verify_password(payload.password, user.password_hash):
        user.failed_attempts += 1
        if user.failed_attempts >= 5:
            user.locked_until = now + timedelta(minutes=15)
            user.failed_attempts = 0
        record_audit(db, actor=user, action="auth.login", module="auth", result="denied",
                     device_id=payload.device_id, ip_address=ip)
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Credenciais inválidas")
    user.failed_attempts = 0
    user.locked_until = None
    if user.mfa_enabled:
        now = datetime.now(timezone.utc)
        ticket = jwt.encode(
            {"sub": user.id, "typ": "mfa", "iat": int(now.timestamp()),
             "exp": int((now + timedelta(minutes=5)).timestamp()), "iss": "isp-jean-piaget-rh"},
            settings.resolved_jwt_secret(), algorithm=settings.jwt_algorithm,
        )
        record_audit(db, actor=user, action="auth.login.mfa_challenge", module="auth",
                     result="success", device_id=payload.device_id, ip_address=ip)
        db.commit()
        return {"mfa_required": True, "mfa_ticket": ticket}
    return _issue_session(db, user, payload.device_id, request)


@router.post("/mfa/verify")
def mfa_verify(payload: MfaVerifyIn, request: Request, db: Session = Depends(get_db)):
    try:
        decoded = decode_token(payload.mfa_ticket)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Ticket MFA inválido ou expirado") from exc
    if decoded.get("typ") != "mfa":
        raise HTTPException(status_code=401, detail="Tipo de ticket inválido")
    user = db.get(User, decoded.get("sub"))
    if user is None or not user.is_active or not user.mfa_enabled or not user.totp_secret:
        raise HTTPException(status_code=401, detail="MFA não configurado")
    if not pyotp.TOTP(user.totp_secret).verify(payload.code.strip(), valid_window=1):
        record_audit(db, actor=user, action="auth.mfa.verify", module="auth", result="denied",
                     device_id=payload.device_id, ip_address=request.client.host if request.client else None)
        db.commit()
        raise HTTPException(status_code=401, detail="Código MFA inválido")
    return _issue_session(db, user, payload.device_id, request)


@router.post("/refresh")
def refresh(payload: RefreshIn, request: Request, db: Session = Depends(get_db)):
    try:
        decoded = decode_token(payload.refresh_token)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token inválido") from exc
    if decoded.get("typ") != "refresh":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Tipo de token inválido")
    session = db.get(UserSession, decoded.get("sid"))
    if session is None or session.revoked_at is not None or hash_token(payload.refresh_token) != session.token_hash:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sessão revogada")
    user = db.get(User, decoded.get("sub"))
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Utilizador inactivo")
    session.revoked_at = utcnow()
    db.flush()
    return _issue_session(db, user, session.device_id, request)


@router.post("/logout")
def logout(request: Request, payload: LogoutIn | None = None, db: Session = Depends(get_db)):
    """Encerra a sessão identificada pelo access token ou pelo refresh token.

    Não exige access token válido: com o refresh token no corpo (ou Authorization),
    a sessão correspondente é revogada mesmo que o access token já tenha expirado.
    """
    sid = None
    auth = request.headers.get("authorization", "")
    if auth.startswith("Bearer "):
        token = auth.split(" ", 1)[1]
        try:
            sid = decode_token(token).get("sid")
        except Exception:
            sid = None
    if not sid and payload is not None and payload.refresh_token:
        try:
            decoded = decode_token(payload.refresh_token)
            if decoded.get("typ") == "refresh":
                sid = decoded.get("sid")
        except Exception:
            sid = None
    if not sid:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sessão não identificada")
    session = db.get(UserSession, sid)
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sessão não encontrada")
    session.revoked_at = utcnow()
    user = db.get(User, session.user_id)
    dev, ip = client_info(request)
    record_audit(db, actor=user, action="auth.logout", module="auth", device_id=dev, ip_address=ip,
                 after={"device_id": session.device_id, "revoked": True})
    db.commit()
    return {"detail": "Sessão encerrada"}


@router.get("/me")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from ..deps import effective_license, get_user_permission, ALL_ACTIONS, ALL_MODULES
    lic, state = effective_license(db)
    perms = []
    if not user.is_superadmin:
        from ..models import Permission
        perms = [model_to_dict(p) for p in db.execute(select(Permission).where(Permission.user_id == user.id)).scalars()]
    return {
        "user": {**model_to_dict(user), "mfa_enabled": user.mfa_enabled},
        "is_superadmin": user.is_superadmin,
        "permissions": perms,
        "available_modules": ALL_MODULES,
        "available_actions": ALL_ACTIONS,
        "license": {"state": state, **model_to_dict(lic)} if lic else {"state": state},
        "timezone": settings.timezone,
    }


@router.get("/sessions")
def my_sessions(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(UserSession).where(UserSession.user_id == user.id).order_by(UserSession.created_at.desc())).scalars()
    return [model_to_dict(s) for s in rows]


@router.delete("/sessions/{session_id}")
def revoke_session(session_id: str, request: Request,
                   user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    session = db.get(UserSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Sessão não encontrada")
    if session.user_id != user.id and not user.is_superadmin:
        raise HTTPException(status_code=403, detail="Não pode revogar sessão de outro utilizador")
    session.revoked_at = utcnow()
    dev, ip = client_info(request)
    record_audit(db, actor=user, action="auth.session.revoked", module="auth",
                 entity_type="UserSession", entity_id=session.id, device_id=dev, ip_address=ip)
    db.commit()
    return {"detail": "Sessão revogada", "id": session_id}


@router.post("/mfa/setup")
def mfa_setup(payload: MfaSetupIn, request: Request,
              user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=403, detail="Palavra-passe incorrecta")
    secret = pyotp.random_base32(160)
    user.totp_secret = secret
    user.mfa_enabled = False
    db.flush()
    dev, ip = client_info(request)
    record_audit(db, actor=user, action="mfa.setup", module="auth", device_id=dev, ip_address=ip)
    db.commit()
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name="ISP Jean Piaget de Benguela RH")
    return {"secret": secret, "provisioning_uri": uri, "issuer": "ISP Jean Piaget de Benguela RH", "enabled": False}


@router.post("/mfa/enable")
def mfa_enable(payload: MfaEnableIn, request: Request,
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not user.totp_secret or not pyotp.TOTP(user.totp_secret).verify(payload.code.strip(), valid_window=1):
        raise HTTPException(status_code=400, detail="Código MFA inválido ou configuração inexistente")
    user.mfa_enabled = True
    db.flush()
    dev, ip = client_info(request)
    record_audit(db, actor=user, action="mfa.enabled", module="auth", device_id=dev, ip_address=ip)
    db.commit()
    return {"detail": "MFA activado", "mfa_enabled": True}


@router.post("/mfa/disable")
def mfa_disable(payload: MfaDisableIn, request: Request,
                user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=403, detail="Palavra-passe incorrecta")
    if not user.totp_secret or not pyotp.TOTP(user.totp_secret).verify(payload.code.strip(), valid_window=1):
        raise HTTPException(status_code=400, detail="Código MFA inválido")
    user.mfa_enabled = False
    user.totp_secret = None
    db.flush()
    dev, ip = client_info(request)
    record_audit(db, actor=user, action="mfa.disabled", module="auth", device_id=dev, ip_address=ip)
    db.commit()
    return {"detail": "MFA desactivado", "mfa_enabled": False}


@router.get("/audit/check")
def audit_check(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not user.is_superadmin:
        raise HTTPException(status_code=403, detail="Apenas Administrador Principal")
    ok, count, error = verify_audit_chain(db)
    return {"valid": ok, "events": count, "error": error, "table": AuditEvent.__tablename__}
