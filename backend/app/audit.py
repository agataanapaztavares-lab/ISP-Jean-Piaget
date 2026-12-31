"""Registo de auditoria imutável com encadeamento SHA-256."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

_AUDIT_LOCK_KEY = 728391
_SYNC_LOCK_KEY = 728392


def _postgres_lock(db: Session, key: int) -> None:
    """Serializa secções críticas no PostgreSQL sem bloquear SQLite."""
    try:
        if db.get_bind().dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})
    except Exception:
        pass

from .models import AuditEvent, SyncEvent, utcnow


def _json_default(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _dumps(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=_json_default)


def record_audit(
    db: Session,
    *,
    actor: Any | None = None,
    action: str,
    module: str,
    entity_type: str | None = None,
    entity_id: str | None = None,
    result: str = "success",
    before: Any = None,
    after: Any = None,
    device_id: str | None = None,
    ip_address: str | None = None,
    offline_at: datetime | None = None,
) -> AuditEvent:
    _postgres_lock(db, _AUDIT_LOCK_KEY)
    stmt = select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(1)
    if db.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    last = db.execute(stmt).scalar_one_or_none()
    seq = (last.seq + 1) if last else 1
    prev_hash = last.hash if last else "0" * 64
    payload = {
        "seq": seq,
        "actor": actor.username if actor else "anonymous",
        "action": action,
        "module": module,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "result": result,
        "before": _dumps(before),
        "after": _dumps(after),
        "device_id": device_id,
        "created_at": utcnow().isoformat(),
    }
    now = utcnow()
    payload["created_at"] = now.isoformat()
    digest = hashlib.sha256((prev_hash + json.dumps(payload, sort_keys=True, ensure_ascii=False)).encode("utf-8")).hexdigest()
    event = AuditEvent(
        created_at=now,
        seq=seq,
        actor_id=actor.id if actor else None,
        actor_username=actor.username if actor else "anonymous",
        action=action,
        module=module,
        entity_type=entity_type,
        entity_id=entity_id,
        result=result,
        before_json=payload["before"],
        after_json=payload["after"],
        device_id=device_id,
        ip_address=ip_address,
        offline_at=offline_at,
        prev_hash=prev_hash,
        hash=digest,
    )
    db.add(event)
    db.flush()
    return event


def verify_audit_chain(db: Session) -> tuple[bool, int, str | None]:
    events = db.execute(select(AuditEvent).order_by(AuditEvent.seq)).scalars().all()
    prev_hash = "0" * 64
    from datetime import timezone as _tz
    for ev in events:
        ts = ev.created_at.replace(tzinfo=_tz.utc) if ev.created_at.tzinfo is None else ev.created_at
        payload = {
            "seq": ev.seq,
            "actor": ev.actor_username,
            "action": ev.action,
            "module": ev.module,
            "entity_type": ev.entity_type,
            "entity_id": ev.entity_id,
            "result": ev.result,
            "before": ev.before_json,
            "after": ev.after_json,
            "device_id": ev.device_id,
            "created_at": ts.isoformat(),
        }
        expected = hashlib.sha256((prev_hash + json.dumps(payload, sort_keys=True, ensure_ascii=False)).encode("utf-8")).hexdigest()
        if ev.prev_hash != prev_hash or ev.hash != expected:
            return False, len(events), f"Quebra de cadeia no evento seq={ev.seq}"
        prev_hash = ev.hash
    return True, len(events), None


def next_cursor_seq(db: Session) -> int:
    """Próximo número de cursor de sincronização (thread-safe ao nível da transacção)."""
    # Bloqueio consultivo no PostgreSQL evita corridas; SQLite serializa escritas.
    _postgres_lock(db, _SYNC_LOCK_KEY)
    max_seq = db.execute(select(func.max(SyncEvent.cursor_seq))).scalar()
    return (int(max_seq) + 1) if max_seq is not None else 1
