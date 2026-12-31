"""Módulos complementares: horários, férias/licenças/ausências e agregação pedagógica."""
from __future__ import annotations

from datetime import date, timedelta

from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..database import get_db
from ..deps import (
    allowed_department_ids, check_department_access, client_info, get_user_permission,
    model_to_dict, require_perm, serialize, utcnow,
)
from ..models import (
    LeaveBalance, LeaveRequest, PedagogicalRecord, WorkSchedule, Worker,
)
from ..personnel import luanda_today
from ..schemas import (
    LeaveBalanceIn, LeaveDecisionIn, LeaveRequestIn, PedagogicalRecordIn, WorkScheduleIn,
)

router = APIRouter(prefix="/api", tags=["timekeeping"])

APPROVAL_CHAIN = ["chief", "rh", "direction"]


def _dummy_request():
    """Objeto mínimo para reutilizar crud.list_entities sem um Request HTTP."""
    return SimpleNamespace(state=SimpleNamespace(), client=None)
STEP_STATUS = {"chief": "pending_chief", "rh": "pending_rh", "direction": "pending_direction"}
STEP_FIELD = {"chief": "chief_decision", "rh": "rh_decision", "direction": "direction_decision"}
WORKDAYS = 0  # segunda=0 .. sexta=4


def _validate(schema, payload: dict) -> dict:
    try:
        return schema.model_validate(payload).model_dump()
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=[
            {"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()
        ]) from exc


def _get_worker(db: Session, user, worker_id: str) -> Worker:
    worker = db.get(Worker, worker_id)
    if worker is None or worker.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Trabalhador não encontrado")
    perm = get_user_permission(db, user, "workers", "read")
    allowed = allowed_department_ids(db, user, perm)
    if allowed is not None and worker.department_id not in allowed:
        raise HTTPException(status_code=403, detail="Acesso restrito por departamento")
    return worker


def _business_days(start: date, end: date) -> int:
    total = 0
    cur = start
    while cur <= end:
        if cur.weekday() <= 4:
            total += 1
        cur += timedelta(days=1)
    return total


def _balance(db: Session, worker_id: str, year: int) -> LeaveBalance:
    bal = db.execute(select(LeaveBalance).where(
        LeaveBalance.worker_id == worker_id, LeaveBalance.reference_year == year,
        LeaveBalance.deleted_at.is_(None),
    )).scalar_one_or_none()
    if bal is None:
        bal = LeaveBalance(worker_id=worker_id, reference_year=year, entitled_days=22, carried_over_days=0)
        db.add(bal)
        db.flush()
    return bal


def _used_vacation_days(db: Session, worker_id: str, year: int) -> int:
    rows = db.execute(select(LeaveRequest).where(
        LeaveRequest.worker_id == worker_id, LeaveRequest.reference_year == year,
        LeaveRequest.kind == "vacation", LeaveRequest.status == "approved",
        LeaveRequest.deleted_at.is_(None),
    )).scalars()
    return sum(r.days_requested for r in rows)


# ---------------------------------------------------------------------------
# Horários e histórico
# ---------------------------------------------------------------------------
@router.get("/schedules")
def list_schedules(
    ctx: tuple = Depends(require_perm("schedules", "read")),
    db: Session = Depends(get_db),
    worker_id: str | None = None,
    include_history: bool = False,
):
    from ..crud import list_entities
    rows = list_entities(db, ctx[0], "work_schedules", _dummy_request(), only_active=not include_history)
    if worker_id:
        rows = [r for r in rows if r["worker_id"] == worker_id]
    return rows


@router.post("/schedules", status_code=status.HTTP_201_CREATED)
def create_schedule(
    payload: dict,
    request: Request,
    ctx: tuple = Depends(require_perm("schedules", "create")),
    db: Session = Depends(get_db),
):
    from ..crud import _model_fields
    user = ctx[0]
    data = _validate(WorkScheduleIn, payload)
    worker = _get_worker(db, user, data["worker_id"])
    check_department_access(db, user, "schedules", "create", worker.department_id)
    # Encerrar horários anteriores activos do mesmo dia (preserva histórico)
    previous = db.execute(select(WorkSchedule).where(
        WorkSchedule.worker_id == worker.id, WorkSchedule.weekday == data["weekday"],
        WorkSchedule.is_active.is_(True), WorkSchedule.deleted_at.is_(None),
    )).scalars().all()
    for old in previous:
        old.is_active = False
        old.effective_to = data["effective_from"] - timedelta(days=1)
        old.version += 1
        old.updated_at = utcnow()
        old.changed_by = user.id
        old.change_reason = data.get("change_reason") or "Alteração de horário"
    clean = {k: v for k, v in data.items() if k in _model_fields(WorkSchedule)}
    obj = WorkSchedule(**clean, changed_by=user.id, origin_node=getattr(request.state, "device_id", "web"))
    db.add(obj)
    db.flush()
    dev, ip = client_info(request)
    record_audit(db, actor=user, action="schedules.create", module="schedules", entity_type="WorkSchedule",
                 entity_id=obj.id, before=[model_to_dict(p) for p in previous], after=model_to_dict(obj),
                 device_id=dev, ip_address=ip)
    db.commit()
    return model_to_dict(obj)


# ---------------------------------------------------------------------------
# Férias, licenças e ausências
# ---------------------------------------------------------------------------
@router.get("/leave/balances")
def list_balances(ctx: tuple = Depends(require_perm("leave", "read")), db: Session = Depends(get_db)):
    user = ctx[0]
    perm = get_user_permission(db, user, "leave", "read")
    allowed = allowed_department_ids(db, user, perm)
    stmt = select(LeaveBalance).where(LeaveBalance.deleted_at.is_(None))
    if allowed is not None:
        stmt = stmt.join(Worker, LeaveBalance.worker_id == Worker.id).where(Worker.department_id.in_(allowed or {"__none__"}))
    rows = db.execute(stmt).scalars()
    return [{**model_to_dict(b),
             "used_days": _used_vacation_days(db, b.worker_id, b.reference_year),
             "remaining_days": b.entitled_days + b.carried_over_days - _used_vacation_days(db, b.worker_id, b.reference_year)}
            for b in rows]


@router.get("/leave/requests")
def list_leave_requests(
    ctx: tuple = Depends(require_perm("leave", "read")),
    db: Session = Depends(get_db),
    worker_id: str | None = None,
    status_filter: str | None = None,
    year: int | None = None,
):
    from ..crud import list_entities
    rows = list_entities(db, ctx[0], "leave_requests", _dummy_request(), only_active=False)
    if worker_id:
        rows = [r for r in rows if r["worker_id"] == worker_id]
    if status_filter:
        rows = [r for r in rows if r["status"] == status_filter]
    if year:
        rows = [r for r in rows if r["reference_year"] == year]
    return rows


@router.post("/leave/requests", status_code=status.HTTP_201_CREATED)
def create_leave_request(
    payload: dict,
    request: Request,
    ctx: tuple = Depends(require_perm("leave", "create")),
    db: Session = Depends(get_db),
):
    user = ctx[0]
    data = _validate(LeaveRequestIn, payload)
    today = luanda_today()
    allowed_years = {today.year, data["start_date"].year, data["end_date"].year}
    if data["reference_year"] not in allowed_years:
        raise HTTPException(status_code=422, detail="Ano de referência incompatível com o período solicitado")
    worker = _get_worker(db, user, data["worker_id"])
    check_department_access(db, user, "leave", "create", worker.department_id)
    days = _business_days(data["start_date"], data["end_date"])
    if days < 1:
        raise HTTPException(status_code=422, detail="Período sem dias úteis")
    # Sobreposição com pedidos activos
    active = db.execute(select(LeaveRequest).where(
        LeaveRequest.worker_id == worker.id,
        LeaveRequest.deleted_at.is_(None),
        LeaveRequest.status.notin_(["rejected", "cancelled"]),
    )).scalars()
    for other in active:
        if data["start_date"] <= other.end_date and other.start_date <= data["end_date"]:
            raise HTTPException(status_code=409, detail="Sobreposição com pedido existente")
    bal = _balance(db, worker.id, data["reference_year"])
    if data["kind"] == "vacation":
        remaining = bal.entitled_days + bal.carried_over_days - _used_vacation_days(db, worker.id, data["reference_year"])
        pending = sum(r.days_requested for r in db.execute(select(LeaveRequest).where(
            LeaveRequest.worker_id == worker.id, LeaveRequest.reference_year == data["reference_year"],
            LeaveRequest.kind == "vacation", LeaveRequest.status.in_(list(STEP_STATUS.values()) + ["approved"]),
            LeaveRequest.deleted_at.is_(None),
        )).scalars())
        if days > remaining - pending:
            raise HTTPException(status_code=409, detail="Saldo de férias insuficiente")
    obj = LeaveRequest(**data, days_requested=days, status="pending_chief",
                       created_by=user.id, origin_node=getattr(request.state, "device_id", "web"))
    db.add(obj)
    db.flush()
    dev, ip = client_info(request)
    record_audit(db, actor=user, action="leave.request.create", module="leave", entity_type="LeaveRequest",
                 entity_id=obj.id, after=model_to_dict(obj), device_id=dev, ip_address=ip)
    db.commit()
    return serialize(db, user, "leave_requests", obj)


@router.post("/leave/requests/{request_id}/decision")
def decide_leave_request(
    request_id: str,
    payload: dict,
    request: Request,
    ctx: tuple = Depends(require_perm("leave", "approve")),
    db: Session = Depends(get_db),
):
    user = ctx[0]
    data = _validate(LeaveDecisionIn, payload)
    obj = db.get(LeaveRequest, request_id)
    if obj is None or obj.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Pedido não encontrado")
    worker = _get_worker(db, user, obj.worker_id)
    check_department_access(db, user, "leave", "approve", worker.department_id)
    step = data["step"]
    if obj.status != STEP_STATUS[step]:
        raise HTTPException(status_code=409, detail=f"O pedido não aguarda decisão de {step} (estado actual: {obj.status})")
    decision = data["decision"]
    setattr(obj, STEP_FIELD[step], decision)
    if step == "chief":
        obj.chief_comment = data.get("comment")
    elif step == "rh":
        obj.rh_comment = data.get("comment")
    else:
        obj.direction_comment = data.get("comment")
    obj.status = "rejected" if decision == "reject" else (
        "approved" if step == APPROVAL_CHAIN[-1] else STEP_STATUS[APPROVAL_CHAIN[APPROVAL_CHAIN.index(step) + 1]]
    )
    obj.version += 1
    obj.updated_at = utcnow()
    dev, ip = client_info(request)
    record_audit(db, actor=user, action=f"leave.decision.{step}", module="leave", entity_type="LeaveRequest",
                 entity_id=obj.id, after={"step": step, "decision": decision, "status": obj.status,
                                          "comment": data.get("comment")}, device_id=dev, ip_address=ip)
    db.commit()
    return serialize(db, user, "leave_requests", obj)


@router.get("/alerts/timekeeping")
def timekeeping_alerts(user=Depends(require_perm("schedules", "read")), db: Session = Depends(get_db)):
    from ..crud import list_entities
    req_obj = _dummy_request()
    requests = list_entities(db, user[0], "leave_requests", req_obj, only_active=False)
    today = luanda_today()
    horizon = today + timedelta(days=30)
    return {
        "approval_chain": APPROVAL_CHAIN,
        "pending_approvals": [r for r in requests if str(r["status"]).startswith("pending_")],
        "upcoming_leave": [r for r in requests if r["status"] == "approved"
                           and str(r["start_date"]) <= str(horizon) and str(r["end_date"]) >= str(today)],
        "warning_days": 30,
    }


# ---------------------------------------------------------------------------
# Agregação pedagógica e reconhecimento de estudos
# ---------------------------------------------------------------------------
@router.get("/pedagogical-records")
def list_pedagogical(ctx: tuple = Depends(require_perm("pedagogical", "read")), db: Session = Depends(get_db)):
    from ..crud import list_entities
    return list_entities(db, ctx[0], "pedagogical_records", _dummy_request(), only_active=False)


@router.post("/pedagogical-records", status_code=status.HTTP_201_CREATED)
def upsert_pedagogical(
    payload: dict,
    request: Request,
    ctx: tuple = Depends(require_perm("pedagogical", "create")),
    db: Session = Depends(get_db),
):
    user = ctx[0]
    data = _validate(PedagogicalRecordIn, payload)
    worker = _get_worker(db, user, data["worker_id"])
    check_department_access(db, user, "pedagogical", "create", worker.department_id)
    obj = db.execute(select(PedagogicalRecord).where(PedagogicalRecord.worker_id == worker.id)).scalar_one_or_none()
    before = model_to_dict(obj) if obj else None
    if obj is None:
        obj = PedagogicalRecord(**data, origin_node=getattr(request.state, "device_id", "web"))
        db.add(obj)
    else:
        for k, v in data.items():
            if k != "worker_id":
                setattr(obj, k, v)
        obj.version += 1
        obj.updated_at = utcnow()
    db.flush()
    dev, ip = client_info(request)
    record_audit(db, actor=user, action="pedagogical.upsert", module="pedagogical",
                 entity_type="PedagogicalRecord", entity_id=obj.id, before=before, after=model_to_dict(obj),
                 device_id=dev, ip_address=ip)
    db.commit()
    return model_to_dict(obj)
