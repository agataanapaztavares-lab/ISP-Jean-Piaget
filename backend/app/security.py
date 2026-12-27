"""Palavras-passe (Argon2id), tokens JWT e hash de sessões."""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError

from .config import DATA_DIR, settings

_hasher = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError):
        return False


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_token(user_id: str, session_id: str, token_type: str, device_id: str = "web") -> tuple[str, datetime]:
    now = datetime.now(timezone.utc)
    minutes = settings.access_token_minutes if token_type == "access" else settings.refresh_token_days * 24 * 60
    expires_at = now + timedelta(minutes=minutes)
    payload: dict[str, Any] = {
        "sub": user_id,
        "sid": session_id,
        "typ": token_type,
        "dev": device_id,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "iss": "isp-jean-piaget-rh",
    }
    return jwt.encode(payload, settings.resolved_jwt_secret(), algorithm=settings.jwt_algorithm), expires_at


def decode_token(token: str) -> dict[str, Any]:
    return jwt.decode(token, settings.resolved_jwt_secret(), algorithms=[settings.jwt_algorithm], issuer="isp-jean-piaget-rh")


def bootstrap_token_path():
    return DATA_DIR / ".bootstrap_token"


def get_or_create_bootstrap_token() -> str:
    path = bootstrap_token_path()
    if not path.exists():
        path.write_text(secrets.token_urlsafe(32), encoding="utf-8")
        try:
            path.chmod(0o600)
        except OSError:
            pass
    return path.read_text(encoding="utf-8").strip()


def rotate_bootstrap_token() -> str:
    path = bootstrap_token_path()
    token = secrets.token_urlsafe(32)
    path.write_text(token, encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return token
