"""Operações CRUD genéricas com verificação de permissão, âmbito departamental e auditoria."""
from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .audit import record_audit
from .deps import (
    allowed_department_ids,
    client_info,
    get_user_permission,
    model_to_dict,
    serialize,
    utcnow,
)
from .models import (
    ENTITY_MODELS, AcademicQualification, Contract, LeaveBalance, LeaveRequest,
    PedagogicalRecord, ProfessionalTraining, TeachingAssignment, WorkSchedule,
    Worker, WorkerDocument, WorkerMovement,
)

WORKER_LINKED = {
    "contracts": Contract,
    "teaching_assignments": TeachingAssignment,
    "worker_movements": WorkerMovement,
    "worker_documents": WorkerDocument,
    "academic_qualifications": AcademicQualification,
    "professional_trainings": ProfessionalTraining,
    "work_schedules": WorkSchedule,
    "leave_balances": LeaveBalance,
    "leave_requests": LeaveRequest,
    "pedagogical_records": PedagogicalRecord,
}


def _department_of(db: Session, entity: str, obj: Any, data: dict | None = None) -> str | None:
    if entity == "departments":
        return obj.id if isinstance(obj, dict) else getattr(obj, "id", None)
    if entity in WORKER_LINKED:
        worker_id = (data or {}).get("worker_id") or getattr(obj, "worker_id", None)
        worker = db.get(Worker, worker_id) if worker_id else None
        return worker.department_id if worker else None
    if data is not None and "department_id" in data:
        return data["department_id"]
    if hasattr(obj, "department_id"):
        return getattr(obj, "department_id")
    return None


def _check_scope(db: Session, user: Any, entity: str, action: str, obj: Any, data: dict | None = None):
    perm = get_user_permission(db, user, entity, action)
    allowed = allowed_department_ids(db, user, perm)
    if allowed is None:
        return
    dep = _department_of(db, entity, obj, data)
    if dep not in allowed:
        raise HTTPException(status_code=403, detail="Acesso restrito por departamento")


def list_entities(db: Session, user: Any, entity: str, request: Request, *, only_active: bool = True) -> list[dict]:
    model = ENTITY_MODELS[entity]
    perm = get_user_permission(db, user, entity, "read")
    allowed = allowed_department_ids(db, user, perm)
    stmt = select(model).where(model.deleted_at.is_(None))
    if allowed is not None:
        if entity in WORKER_LINKED:
            stmt = stmt.join(Worker, model.worker_id == Worker.id).where(Worker.department_id.in_(allowed or {"__none__"}))
        elif hasattr(model, "department_id"):
            stmt = stmt.where(model.department_id.in_(allowed or {"__none__"}))
        elif entity == "departments":
            stmt = stmt.where(model.id.in_(allowed or {"__none__"}))
    if only_active and hasattr(model, "is_active"):
        stmt = stmt.where(model.is_active.is_(True))
    rows = db.execute(stmt.order_by(model.created_at)).scalars()
    return [serialize(db, user, entity, obj) for obj in rows]


def get_entity(db: Session, user: Any, entity: str, entity_id: str) -> dict:
    model = ENTITY_MODELS[entity]
    obj = db.get(model, entity_id)
    if obj is None or obj.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Registo não encontrado")
    _check_scope(db, user, entity, "read", obj)
    return serialize(db, user, entity, obj)


def _model_fields(model) -> set[str]:
    return set(model.__table__.columns.keys())


def create_entity(db: Session, user: Any, entity: str, data: dict, request: Request, *, device_id: str | None = None) -> dict:
    model = ENTITY_MODELS[entity]
    _check_scope(db, user, entity, "create", None, data)
    fields = _model_fields(model)
    clean = {k: v for k, v in data.items() if k in fields and k not in ("id", "version", "created_at", "updated_at", "deleted_at")}
    try:
        obj = model(**clean, origin_node=device_id or "web")
        db.add(obj)
        db.flush()
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=f"Não foi possível criar o registo: {exc.__class__.__name__}") from exc
    dev, ip = client_info(request)
    record_audit(db, actor=user, action=f"{entity}.create", module=entity, entity_type=model.__name__,
                 entity_id=obj.id, after=model_to_dict(obj), device_id=dev or device_id, ip_address=ip)
    db.commit()
    return serialize(db, user, entity, obj)


def update_entity(db: Session, user: Any, entity: str, entity_id: str, data: dict, request: Request, *, device_id: str | None = None) -> dict:
    model = ENTITY_MODELS[entity]
    obj = db.get(model, entity_id)
    if obj is None or obj.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Registo não encontrado")
    _check_scope(db, user, entity, "update", obj, data)
    before = model_to_dict(obj)
    fields = _model_fields(model)
    for key, value in data.items():
        if key in fields and key not in ("id", "version", "created_at", "updated_at", "deleted_at"):
            setattr(obj, key, value)
    obj.version += 1
    obj.updated_at = utcnow()
    obj.origin_node = device_id or "web"
    db.flush()
    dev, ip = client_info(request)
    record_audit(db, actor=user, action=f"{entity}.update", module=entity, entity_type=model.__name__,
                 entity_id=obj.id, before=before, after=model_to_dict(obj), device_id=dev or device_id, ip_address=ip)
    db.commit()
    return serialize(db, user, entity, obj)


def delete_entity(db: Session, user: Any, entity: str, entity_id: str, request: Request, *, device_id: str | None = None) -> dict:
    model = ENTITY_MODELS[entity]
    obj = db.get(model, entity_id)
    if obj is None or obj.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Registo não encontrado")
    _check_scope(db, user, entity, "delete", obj)
    before = model_to_dict(obj)
    obj.deleted_at = utcnow()
    obj.version += 1
    obj.origin_node = device_id or "web"
    db.flush()
    dev, ip = client_info(request)
    record_audit(db, actor=user, action=f"{entity}.delete", module=entity, entity_type=model.__name__,
                 entity_id=obj.id, before=before, after={"deleted_at": obj.deleted_at.isoformat()},
                 device_id=dev or device_id, ip_address=ip)
    db.commit()
    return {"detail": "Registo eliminado logicamente", "id": entity_id}
