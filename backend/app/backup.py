"""Backups cifrados (Fernet + gzip) e restauro verificado para SQLite/PostgreSQL."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from .config import DATA_DIR, settings
from .database import SessionLocal
from .audit import record_audit

BACKUP_DIR = DATA_DIR / "backups"


def _key_path() -> Path:
    return DATA_DIR / ".backup_key"


def get_backup_key() -> bytes:
    env = os.environ.get("ISP_RH_BACKUP_KEY")
    if env:
        return env.encode("utf-8")
    path = _key_path()
    if not path.exists():
        path.write_bytes(Fernet.generate_key())
        try:
            path.chmod(0o600)
        except OSError:
            pass
    return path.read_bytes().strip()


def _db_type(url: str) -> str:
    return "postgresql" if url.startswith("postgresql") else "sqlite"


def _pg_url(url: str) -> str:
    """Converte URL SQLAlchemy (postgresql+psycopg://) para URL aceite por pg_dump/psql."""
    for prefix in ("postgresql+psycopg://", "postgresql+psycopg2://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql://" + url[len(prefix):]
    if url.startswith("postgresql+") and "://" in url:
        return "postgresql://" + url.split("://", 1)[1]
    return url


def _sqlite_path(url: str) -> Path:
    # sqlite:///./data/isp_rh_dev.db ou sqlite:///C:/... (SQLAlchemy pode percent-encodar)
    from urllib.parse import unquote
    raw = unquote(url.split("sqlite:///", 1)[1])
    p = Path(raw)
    return p if p.is_absolute() else (DATA_DIR.parent / p).resolve()


def _dump_sqlite(url: str) -> bytes:
    src = _sqlite_path(url)
    if not src.exists():
        raise FileNotFoundError(f"Base SQLite não encontrada: {src}")
    tmp = src.with_suffix(".backup-tmp.db")
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(str(src))
    dst = sqlite3.connect(str(tmp))
    try:
        con.backup(dst)
    finally:
        dst.close()
        con.close()
    data = tmp.read_bytes()
    tmp.unlink()
    return data


def _dump_postgres(url: str) -> bytes:
    r = subprocess.run(
        ["pg_dump", "--dbname", _pg_url(url), "--format=plain", "--no-owner", "--no-acl"],
        capture_output=True, check=True,
    )
    return r.stdout


def create_backup(db_url: str | None = None, out_dir: Path | None = None) -> dict:
    url = db_url or settings.database_url
    dtype = _db_type(url)
    raw = _dump_postgres(url) if dtype == "postgresql" else _dump_sqlite(url)
    compressed = gzip.compress(raw, compresslevel=6)
    blob = Fernet(get_backup_key()).encrypt(compressed)
    target_dir = Path(out_dir) if out_dir else BACKUP_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    path = target_dir / f"isp_rh_{stamp}.enc"
    path.write_bytes(blob)
    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "database_type": dtype,
        "sha256_ciphertext": hashlib.sha256(blob).hexdigest(),
        "plain_bytes": len(raw),
        "cipher_bytes": len(blob),
        "file": str(path),
    }
    (target_dir / f"isp_rh_{stamp}.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    try:
        with SessionLocal() as db:
            record_audit(db, action="backup.created", module="backups", after={
                "file": str(path), "database_type": dtype, "plain_bytes": len(raw)}, device_id="cli")
            db.commit()
    except Exception:
        pass  # backup não depende da base estar acessível para auditoria
    return manifest


def decrypt_backup(path: Path, verify_manifest: bool = True) -> tuple[bytes, dict]:
    blob = path.read_bytes()
    manifest_path = path.with_suffix(".json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    if verify_manifest and manifest.get("sha256_ciphertext"):
        if hashlib.sha256(blob).hexdigest() != manifest["sha256_ciphertext"]:
            raise ValueError("Integridade do ficheiro de backup comprometida (SHA-256 diverge)")
    try:
        compressed = Fernet(get_backup_key()).decrypt(blob)
    except InvalidToken as exc:
        raise ValueError("Não foi possível decryptar o backup (chave incorrecta ou ficheiro alterado)") from exc
    return gzip.decompress(compressed), manifest


def verify_backup(path: Path) -> dict:
    raw, manifest = decrypt_backup(path)
    info = {"valid": True, "plain_bytes": len(raw), "sha256_plain": hashlib.sha256(raw).hexdigest(),
            "manifest": manifest}
    if raw[:16] == b"SQLite format 3\x00":
        tmp = path.with_suffix(".verify.db")
        tmp.write_bytes(raw)
        try:
            con = sqlite3.connect(str(tmp))
            info["integrity_check"] = con.execute("PRAGMA integrity_check").fetchone()[0]
            info["tables"] = con.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
            con.close()
        finally:
            if tmp.exists():
                tmp.unlink()
    return info


def restore_backup(path: Path, target_db_url: str | None = None) -> dict:
    url = target_db_url or settings.database_url
    raw, manifest = decrypt_backup(path)
    dtype = _db_type(url)
    if dtype == "postgresql":
        r = subprocess.run(["psql", "--dbname", _pg_url(url), "-v", "ON_ERROR_STOP=1"], input=raw,
                           capture_output=True, check=True)
        result = {"restored": True, "database_type": "postgresql", "bytes": len(raw)}
    else:
        target = _sqlite_path(url)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".restore-tmp.db")
        tmp.write_bytes(raw)
        con = sqlite3.connect(str(tmp))
        check = con.execute("PRAGMA integrity_check").fetchone()[0]
        tables = con.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
        con.close()
        if check != "ok":
            tmp.unlink()
            raise ValueError(f"Backup corrompido: integrity_check={check}")
        for suffix in ("-wal", "-shm"):
            side = Path(str(target) + suffix)
            if side.exists():
                side.unlink()
        os.replace(tmp, target)
        result = {"restored": True, "database_type": "sqlite", "target": str(target),
                  "integrity_check": check, "tables": tables, "bytes": len(raw), "manifest": manifest}
    try:
        with SessionLocal() as db:
            record_audit(db, action="backup.restored", module="backups", after=result, device_id="cli")
            db.commit()
    except Exception:
        pass
    return result
