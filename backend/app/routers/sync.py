"""Motor de sincronização bidireccional: bootstrap, push com idempotência/conflitos e pull incremental."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import next_cursor_seq, record_audit
from ..crud import WORKER_LINKED
from ..database import get_db
from ..deps import (
    allowed_department_ids,
    client_info,
    effective_license,
    get_user_permission,
    model_to_dict,
    require_perm,
    serialize,
    utcnow,
)
from ..models import BANK_FIELDS, ENTITY_MODELS, SALARY_FIELDS, SENSITIVE_FIELDS, SyncEvent, Worker
from ..schemas import SyncPushEventIn

router = APIRouter(prefix="/api/sync", tags=["sync"])


class SyncPushIn(BaseModel):
    events: list[SyncPushEventIn] = Field(default_factory=list, max_length=200)
    device_id: str | None = Field(default=None, max_length=64)


def _serialize_for_client(db: Session, user: Any, entity: str, obj: Any, operation: str) -> dict[str, Any]:
    if operation == "delete":
        return {"id": getattr(obj, "id", None), "deleted_at": utcnow().isoformat()}
    return serialize(db, user, entity, obj)


def _scope_department(db: Session, entity: str, obj: Any, data: dict | None = None) -> str | None:
    if entity == "departments":
        return obj.get("id") if isinstance(obj, dict) else getattr(obj, "id", None)
    if entity in WORKER_LINKED:
        worker_id = (data or {}).get("worker_id") or getattr(obj, "worker_id", None)
        worker = db.get(Worker, worker_id) if worker_id else None
        return worker.department_id if worker else None
    if isinstance(obj, dict):
        return obj.get("department_id")
    if data is not None and "department_id" in data:
        return data.get("department_id")
    return getattr(obj, "department_id", None)


def _visible(db: Session, user: Any, entity: str, action: str, payload: dict | None) -> bool:
    perm = get_user_permission(db, user, entity, action)
    allowed = allowed_department_ids(db, user, perm)
    if allowed is None:
        return True
    return (_scope_department(db, entity, payload or {}) in allowed)


def _filter_sensitive(db: Session, user: Any, entity: str, payload: dict) -> dict:
    if user.is_superadmin:
        return payload
    blocked: set[str] = set()
    if entity in SENSITIVE_FIELDS and get_user_permission(db, user, entity, "read_sensitive") is None:
        blocked |= SENSITIVE_FIELDS[entity]
    if entity == "workers" and get_user_permission(db, user, "workers", "bank_read") is None:
        blocked |= BANK_FIELDS
    if entity == "contracts" and get_user_permission(db, user, "contracts", "salary_read") is None:
        blocked |= SALARY_FIELDS
    return {k: v for k, v in payload.items() if k not in blocked}


@router.get("/bootstrap")
def bootstrap(
    ctx: tuple = Depends(require_perm("sync", "read")),
    db: Session = Depends(get_db),
):
    user = ctx[0]
    snapshot: dict[str, list[dict]] = {}
    for entity, model in ENTITY_MODELS.items():
        perm = get_user_permission(db, user, entity, "read")
        if not user.is_superadmin and perm is None:
            snapshot[entity] = []
            continue
        allowed = allowed_department_ids(db, user, perm)
        stmt = select(model).where(model.deleted_at.is_(None))
        if allowed is not None:
            if entity in WORKER_LINKED:
                stmt = stmt.join(Worker, model.worker_id == Worker.id).where(Worker.department_id.in_(allowed or {"__none__"}))
            elif hasattr(model, "department_id"):
                stmt = stmt.where(model.department_id.in_(allowed or {"__none__"}))
            elif entity == "departments":
                stmt = stmt.where(model.id.in_(allowed or {"__none__"}))
        snapshot[entity] = [serialize(db, user, entity, obj) for obj in db.execute(stmt).scalars()]
    max_cursor = db.execute(select(SyncEvent.cursor_seq).order_by(SyncEvent.cursor_seq.desc()).limit(1)).scalars().first() or 0
    lic, state = effective_license(db)
    return {
        "server_time": utcnow().isoformat(),
        "cursor": max_cursor,
        "license_state": state,
        "license_expires_at": lic.expires_at.isoformat() if lic else None,
        "snapshot": snapshot,
    }


@router.get("/pull")
def pull(
    since: int = 0,
    limit: int = 500,
    ctx: tuple = Depends(require_perm("sync", "read")),
    db: Session = Depends(get_db),
):
    user = ctx[0]
    rows = db.execute(
        select(SyncEvent).where(SyncEvent.cursor_seq > since).order_by(SyncEvent.cursor_seq).limit(min(limit, 1000))
    ).scalars().all()
    changes = []
    max_cursor = since
    for ev in rows:
        max_cursor = max(max_cursor, ev.cursor_seq)
        if ev.entity not in ENTITY_MODELS:
            continue
        payload = json.loads(ev.payload_json) if ev.payload_json else {}
        if not _visible(db, user, ev.entity, "read", payload):
            continue
        payload = _filter_sensitive(db, user, ev.entity, payload)
        changes.append({
            "event_id": ev.event_id,
            "cursor_seq": ev.cursor_seq,
            "entity": ev.entity,
            "operation": ev.operation,
            "entity_id": ev.entity_id,
            "version": ev.version,
            "payload": payload,
            "device_id": ev.device_id,
            "created_at": ev.created_at.isoformat(),
        })
    return {
        "server_time": utcnow().isoformat(),
        "cursor": max_cursor,
        "changes": changes,
        "has_more": len(rows) == min(limit, 1000),
    }


@router.post("/push")
def push(
    body: SyncPushIn,
    request: Request,
    ctx: tuple = Depends(require_perm("sync", "create")),
    db: Session = Depends(get_db),
):
    user = ctx[0]
    dev, ip = client_info(request)
    device_id = body.device_id or dev or "web"
    results = []

    for item in body.events:
        if db.execute(select(SyncEvent.id).where(SyncEvent.event_id == item.event_id)).scalar_one_or_none():
            results.append({"event_id": item.event_id, "status": "duplicate"})
            continue
        if item.entity not in ENTITY_MODELS:
            results.append({"event_id": item.event_id, "status": "denied", "detail": "Entidade desconhecida"})
            continue
        model = ENTITY_MODELS[item.entity]
        action = {"create": "create", "update": "update", "delete": "delete"}[item.operation]
        perm = get_user_permission(db, user, item.entity, action)
        allowed = allowed_department_ids(db, user, perm)
        if not user.is_superadmin and perm is None:
            results.append({"event_id": item.event_id, "status": "denied", "detail": f"Sem permissão {item.entity}:{action}"})
            continue

        obj = db.get(model, item.entity_id) if item.entity_id else None
        payload = _filter_sensitive(db, user, item.entity, dict(item.payload))
        if item.entity == "workers" and not user.is_superadmin and get_user_permission(db, user, "workers", "bank_update") is None:
            payload = {k: v for k, v in payload.items() if k not in BANK_FIELDS}
        target_dep = _scope_department(db, item.entity, obj if obj is not None else payload, payload)
        if allowed is not None and target_dep not in allowed:
            results.append({"event_id": item.event_id, "status": "denied", "detail": "Âmbito departamental"})
            continue

        if item.operation != "create":
            if obj is None or obj.deleted_at is not None:
                results.append({"event_id": item.event_id, "status": "denied", "detail": "Registo não encontrado"})
                continue
            if item.base_version is not None and item.base_version != obj.version:
                results.append({
                    "event_id": item.event_id, "status": "conflict",
                    "entity": item.entity, "entity_id": obj.id, "version": obj.version,
                    "server_payload": serialize(db, user, item.entity, obj),
                    "detail": "Versão divergente: resolver conflito explicitamente",
                })
                continue
            before = model_to_dict(obj)
            if item.operation == "update":
                for k, v in payload.items():
                    if hasattr(obj, k) and k not in (
                        "id", "version", "created_at", "updated_at", "deleted_at", "origin_node", "_sensitive_masked"
                    ):
                        setattr(obj, k, v)
                obj.version += 1
                obj.updated_at = utcnow()
                obj.origin_node = device_id
            else:
                obj.deleted_at = utcnow()
                obj.version += 1
                obj.origin_node = device_id
            after = model_to_dict(obj)
            db.flush()
            snapshot = _serialize_for_client(db, user, item.entity, obj, item.operation)
        else:
            if item.entity_id:
                payload["id"] = item.entity_id
            payload.pop("_sensitive_masked", None)
            fields = set(model.__table__.columns.keys())
            clean = {k: v for k, v in payload.items() if k in fields and k not in (
                "version", "created_at", "updated_at", "deleted_at", "origin_node"
            )}
            obj = model(**clean, origin_node=device_id)
            db.add(obj)
            db.flush()
            before = None
            after = model_to_dict(obj)
            snapshot = serialize(db, user, item.entity, obj)

        offline_at = None
        if item.offline_at:
            try:
                offline_at = datetime.fromisoformat(item.offline_at.replace("Z", "+00:00"))
            except ValueError:
                offline_at = None
        cursor_seq = next_cursor_seq(db)
        ev = SyncEvent(
            event_id=item.event_id,
            cursor_seq=cursor_seq,
            entity=item.entity,
            entity_id=obj.id,
            operation=item.operation,
            actor_id=user.id,
            device_id=device_id,
            version=obj.version,
            payload_json=json.dumps(snapshot, ensure_ascii=False, default=str),
        )
        db.add(ev)
        record_audit(db, actor=user, action=f"sync.{item.operation}", module="sync", entity_type=item.entity,
                     entity_id=obj.id, before=before, after=after, device_id=device_id, ip_address=ip,
                     offline_at=offline_at)
        db.commit()
        results.append({
            "event_id": item.event_id, "status": "applied",
            "entity": item.entity, "entity_id": obj.id, "version": obj.version,
            "cursor_seq": cursor_seq,
        })

    return {"server_time": utcnow().isoformat(), "device_id": device_id, "results": results}
