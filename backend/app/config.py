"""Configuração da aplicação. Nenhuma credencial é fixada em código."""
from __future__ import annotations

import secrets
from pathlib import Path
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "data"
STORAGE_DIR = BACKEND_DIR / "storage"
DATA_DIR.mkdir(parents=True, exist_ok=True)
STORAGE_DIR.mkdir(parents=True, exist_ok=True)


def _load_or_create_secret() -> str:
    env = __import__("os").environ.get("ISP_RH_JWT_SECRET")
    if env:
        return env
    secret_file = DATA_DIR / ".jwt_secret"
    if not secret_file.exists():
        secret_file.write_text(secrets.token_hex(48), encoding="utf-8")
        try:
            secret_file.chmod(0o600)
        except OSError:
            pass
    return secret_file.read_text(encoding="utf-8").strip()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ISP_RH_", env_file=".env", extra="ignore")

    app_name: str = "ISP Jean Piaget de Benguela — Plataforma RH"
    environment: str = "development"
    database_url: str = f"sqlite:///{DATA_DIR / 'isp_rh_dev.db'}"
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 30
    refresh_token_days: int = 7
    timezone: str = "Africa/Luanda"
    license_demo_days: int = 7
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    max_upload_bytes: int = 10 * 1024 * 1024

    @field_validator("database_url", mode="before")
    @classmethod
    def _normalize_database_url(cls, v: object) -> object:
        """Aceita `postgresql://` (Neon/Render/Supabase) e converte para `postgresql+psycopg://`."""
        if isinstance(v, str) and v.startswith("postgresql://"):
            return "postgresql+psycopg://" + v[len("postgresql://"):]
        return v

    def resolved_jwt_secret(self) -> str:
        return self.jwt_secret or _load_or_create_secret()

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
