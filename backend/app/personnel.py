"""Regras de negócio da Gestão de Pessoal: movimentos, alertas, painel e relatório individual."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .audit import record_audit
from .deps import (
    client_info, effective_license, has_action, has_bank_access, has_salary_access,
    has_sensitive_access, model_to_dict, serialize,
)
from .models import (
    REQUIRED_DOC_TYPES, AcademicQualification, Category, Contract, Department,
    LeaveBalance, LeaveRequest, PedagogicalRecord, ProfessionalTraining,
    TeachingAssignment, WorkSchedule, Worker, WorkerDocument, WorkerMovement, utcnow,
)

LUANDA = ZoneInfo("Africa/Luanda")
EXPIRY_WARNING_DAYS = 30


def luanda_today() -> date:
    return datetime.now(LUANDA).date()


def situation_text(db: Session, worker: Worker) -> str:
    dep = db.get(Department, worker.department_id)
    cat = db.get(Category, worker.category_id) if worker.category_id else None
    parts = [
        f"departamento={dep.name if dep else worker.department_id}",
        f"categoria={cat.name if cat else '—'}",
        f"função={worker.job_function or '—'}",
        f"situação={worker.employment_status}",
    ]
    return "; ".join(parts)


def record_movement(
    db: Session,
    actor,
    worker: Worker,
    movement_type: str,
    before_situation: str,
    *,
    reason: str,
    movement_date: date | None = None,
    from_department_id: str | None = None,
    to_department_id: str | None = None,
    from_category_id: str | None = None,
    to_category_id: str | None = None,
    from_status: str | None = None,
    to_status: str | None = None,
    from_function: str | None = None,
    to_function: str | None = None,
    notes: str | None = None,
) -> WorkerMovement:
    mov = WorkerMovement(
        worker_id=worker.id,
        movement_date=movement_date or luanda_today(),
        movement_type=movement_type,
        from_situation=before_situation,
        to_situation=situation_text(db, worker),
        from_department_id=from_department_id or worker.department_id,
        to_department_id=to_department_id or worker.department_id,
        from_category_id=from_category_id,
        to_category_id=to_category_id,
        from_status=from_status or "active",
        to_status=to_status or worker.employment_status,
        from_sector_id=None,
        to_sector_id=worker.sector_id,
        job_function=from_function,
        to_function=to_function or worker.job_function,
        reason=reason,
        notes=notes,
        recorded_by=actor.id if actor else None,
    )
    db.add(mov)
    db.flush()
    dev, ip = (None, None)
    record_audit(db, actor=actor, action="workers.movement", module="worker_movements",
                 entity_type="WorkerMovement", entity_id=mov.id,
                 after={"worker_id": worker.id, "movement_type": movement_type,
                        "from": before_situation, "to": mov.to_situation},
                 device_id=dev, ip_address=ip)
    return mov


def doc_expiry_state(doc: WorkerDocument, today: date | None = None) -> str:
    today = today or luanda_today()
    if doc.doc_status == "superseded":
        return "substituído"
    if doc.expiry_date:
        expiry = doc.expiry_date.date() if isinstance(doc.expiry_date, datetime) else doc.expiry_date
        if expiry < today:
            return "expirado"
        if expiry <= today + timedelta(days=EXPIRY_WARNING_DAYS):
            return "a_expirar"
    return "válido"


def contract_state(contract: Contract, today: date | None = None) -> str:
    today = today or luanda_today()
    if contract.status in ("ceased", "suspended"):
        return contract.status
    if contract.end_date:
        end = contract.end_date.date() if isinstance(contract.end_date, datetime) else contract.end_date
        if end < today:
            return "expirado"
        if end <= today + timedelta(days=EXPIRY_WARNING_DAYS):
            return "a_expirar"
    return "activo"


def missing_doc_types(docs: list[WorkerDocument]) -> list[str]:
    present = {d.doc_type for d in docs if d.doc_status != "superseded"}
    return [t for t in REQUIRED_DOC_TYPES if t not in present]


def birthday_buckets(workers: list[Worker], today: date | None = None) -> dict[str, list[dict]]:
    today = today or luanda_today()
    day_list: list[dict] = []
    week_list: list[dict] = []
    for w in workers:
        if not w.birth_date or w.deleted_at or w.employment_status == "ceased":
            continue
        b = w.birth_date.date() if isinstance(w.birth_date, datetime) else w.birth_date
        try:
            b_this_year = b.replace(year=today.year)
        except ValueError:  # 29 de Fevereiro
            b_this_year = date(today.year, 3, 1)
        diff = (b_this_year - today).days
        if diff == 0:
            item = {"id": w.id, "full_name": w.full_name, "employee_no": w.employee_no, "age": today.year - b.year}
            day_list.append(item)
            week_list.append(item)
        elif 0 < diff <= 7:
            week_list.append({"id": w.id, "full_name": w.full_name, "employee_no": w.employee_no,
                              "in_days": diff, "age": today.year - b.year})
    return {"today": day_list, "week": week_list}


def scoped_workers(db: Session, user) -> list[Worker]:
    from .crud import allowed_department_ids
    from .deps import get_user_permission
    perm = get_user_permission(db, user, "workers", "read")
    allowed = allowed_department_ids(db, user, perm)
    stmt = select(Worker).where(Worker.deleted_at.is_(None))
    if allowed is not None:
        stmt = stmt.where(Worker.department_id.in_(allowed or {"__none__"}))
    return list(db.execute(stmt.order_by(Worker.full_name)).scalars())


def scoped_contracts(db: Session, user) -> list[Contract]:
    workers = {w.id for w in scoped_workers(db, user)}
    return list(db.execute(select(Contract).where(Contract.deleted_at.is_(None), Contract.worker_id.in_(workers or {"__none__"}))).scalars())


def scoped_documents(db: Session, user) -> list[WorkerDocument]:
    workers = {w.id for w in scoped_workers(db, user)}
    return list(db.execute(select(WorkerDocument).where(WorkerDocument.deleted_at.is_(None), WorkerDocument.worker_id.in_(workers or {"__none__"}))).scalars())


def dashboard_data(db: Session, user, request: Request) -> dict:
    """Todos os indicadores resultam de consultas à base de dados."""
    dep, ip = client_info(request)
    workers = scoped_workers(db, user)
    contracts = scoped_contracts(db, user)
    documents = scoped_documents(db, user)
    deps = db.execute(select(Department).where(Department.deleted_at.is_(None))).scalars()
    cats = db.execute(select(Category).where(Category.deleted_at.is_(None))).scalars()
    today = luanda_today()
    docs_by_worker: dict[str, list[WorkerDocument]] = {}
    for d in documents:
        docs_by_worker.setdefault(d.worker_id, []).append(d)

    by_dept = {d.name: sum(1 for w in workers if w.department_id == d.id) for d in deps}
    by_cat = {c.name: sum(1 for w in workers if w.category_id == c.id) for c in cats}
    active_contracts = [c for c in contracts if c.status == "active"]
    expired_contracts = [c for c in active_contracts if contract_state(c, today) == "expired"]
    expiring_contracts = [c for c in active_contracts if contract_state(c, today) == "a_expirar"]
    expired_docs = [d for d in documents if doc_expiry_state(d, today) == "expirado"]
    expiring_docs = [d for d in documents if doc_expiry_state(d, today) == "a_expirar"]
    missing = {w.id: missing_doc_types(docs_by_worker.get(w.id, [])) for w in workers}
    _, license_state = effective_license(db)
    bdays = birthday_buckets(workers, today)

    result = {
        "generated_at": utcnow().isoformat(),
        "timezone": "Africa/Luanda",
        "license_state": license_state,
        "total_workers": len(workers),
        "active_workers": sum(1 for w in workers if w.employment_status == "active"),
        "suspended_workers": sum(1 for w in workers if w.employment_status == "suspended"),
        "ceased_workers": sum(1 for w in workers if w.employment_status == "ceased"),
        "by_department": by_dept,
        "by_category": by_cat,
        "active_contracts": len(active_contracts),
        "expired_contracts": len(expired_contracts),
        "expiring_contracts": len(expiring_contracts),
        "missing_documents": sum(len(v) for v in missing.values()),
        "expired_documents": len(expired_docs),
        "expiring_documents": len(expiring_docs),
        "birthdays_today": bdays["today"],
        "birthdays_week": bdays["week"],
        "warning_days": EXPIRY_WARNING_DAYS,
        "required_doc_types": REQUIRED_DOC_TYPES,
    }
    # Registo de acesso ao painel (sem expor valores sensíveis)
    record_audit(db, actor=user, action="dashboard.read", module="reports",
                 after={"total_workers": result["total_workers"], "license": license_state},
                 device_id=dep, ip_address=ip)
    db.commit()
    return result


def build_individual_report(db: Session, user, worker: Worker, request: Request) -> dict:
    """Relatório individual completo, filtrado pelas permissões do utilizador."""
    from .deps import log_sensitive_read
    dev, ip = client_info(request)
    sensitive = has_sensitive_access(db, user, "workers")
    bank = has_bank_access(db, user)
    salary = has_salary_access(db, user)

    if bank:
        log_sensitive_read(db, user, "bank.read", "workers", worker.id, request,
                           {"fields": sorted({"bank_name", "bank_account_holder", "bank_iban", "bank_other"})})
    if salary:
        log_sensitive_read(db, user, "salary.read", "contracts", worker.id, request)

    worker_data = serialize(db, user, "workers", worker)
    contracts = db.execute(select(Contract).where(Contract.worker_id == worker.id, Contract.deleted_at.is_(None))).scalars()
    movements = db.execute(select(WorkerMovement).where(WorkerMovement.worker_id == worker.id, WorkerMovement.deleted_at.is_(None)).order_by(WorkerMovement.movement_date)).scalars()
    doc_rows = list(db.execute(select(WorkerDocument).where(
        WorkerDocument.worker_id == worker.id, WorkerDocument.deleted_at.is_(None)
    )).scalars())
    quals = db.execute(select(AcademicQualification).where(AcademicQualification.worker_id == worker.id, AcademicQualification.deleted_at.is_(None))).scalars()
    trainings = db.execute(select(ProfessionalTraining).where(ProfessionalTraining.worker_id == worker.id, ProfessionalTraining.deleted_at.is_(None))).scalars()
    assignments = db.execute(select(TeachingAssignment).where(TeachingAssignment.worker_id == worker.id, TeachingAssignment.deleted_at.is_(None))).scalars()
    schedules = list(db.execute(select(WorkSchedule).where(WorkSchedule.worker_id == worker.id, WorkSchedule.deleted_at.is_(None)).order_by(WorkSchedule.weekday)).scalars())
    balances = list(db.execute(select(LeaveBalance).where(LeaveBalance.worker_id == worker.id, LeaveBalance.deleted_at.is_(None))).scalars())
    leaves = list(db.execute(select(LeaveRequest).where(LeaveRequest.worker_id == worker.id, LeaveRequest.deleted_at.is_(None)).order_by(LeaveRequest.start_date)).scalars())
    pedagogical = db.execute(select(PedagogicalRecord).where(PedagogicalRecord.worker_id == worker.id, PedagogicalRecord.deleted_at.is_(None))).scalar_one_or_none()

    today = luanda_today()
    docs_list = []
    for d in doc_rows:
        item = serialize(db, user, "worker_documents", d)
        item["calculated_status"] = doc_expiry_state(d, today)
        docs_list.append(item)
    contracts_list = []
    for c in contracts:
        item = serialize(db, user, "contracts", c)
        item["calculated_status"] = contract_state(c, today)
        contracts_list.append(item)

    dep = db.get(Department, worker.department_id)
    cat = db.get(Category, worker.category_id) if worker.category_id else None

    log_sensitive_read(db, user, "reports.generate", "reports", worker.id, request,
                       {"sections": ["identification", "contacts", "professional", "contracts",
                                     "documents", "formations", "movements", "teaching"],
                        "sensitive_included": sensitive, "bank_included": bank, "salary_included": salary})

    return {
        "generated_at": utcnow().isoformat(),
        "timezone": "Africa/Luanda",
        "permissions": {"sensitive": sensitive, "bank": bank, "salary": salary},
        "identification": {
            "employee_no": worker_data["employee_no"], "full_name": worker_data["full_name"],
            "sex": worker_data["sex"], "birth_date": worker_data["birth_date"],
            "naturality": worker_data["naturality"], "nationality": worker_data["nationality"],
            "marital_status": worker_data["marital_status"], "photo_asset_id": worker_data["photo_asset_id"],
            "id_type": worker_data["id_type"], "id_number": worker_data["id_number"],
            "id_issue_date": worker_data["id_issue_date"], "id_expiry_date": worker_data["id_expiry_date"],
            "id_issuer": worker_data["id_issuer"], "id_issue_place": worker_data["id_issue_place"],
        },
        "contacts": {
            "phone": worker_data["phone"], "phone_alt": worker_data["phone_alt"],
            "whatsapp": worker_data["whatsapp"], "email": worker_data["email"],
            "personal_email": worker_data["personal_email"], "institutional_email": worker_data["institutional_email"],
            "province": worker_data["province"], "municipality": worker_data["municipality"],
            "address": worker_data["address"], "emergency_contact": worker_data["emergency_contact"],
            "emergency_relation": worker_data["emergency_relation"],
        },
        "professional": {
            "department": dep.name if dep else worker.department_id,
            "category": cat.name if cat else None,
            "sector_id": worker.sector_id, "agent_no": worker_data["agent_no"],
            "job_function": worker.job_function, "admission_date": worker_data["admission_date"],
            "employment_status": worker.employment_status, "contractual_regime": worker_data["contractual_regime"],
            "academic_qualification": worker_data["academic_qualification"],
            "academic_formation": worker_data["academic_formation"],
            "professional_training": worker_data["professional_training"],
            "specialty": worker_data["specialty"], "notes": worker.notes,
        },
        "bank": {
            "bank_name": worker_data["bank_name"], "bank_account_holder": worker_data["bank_account_holder"],
            "bank_iban": worker_data["bank_iban"], "bank_other": worker_data["bank_other"],
            "bank_details": worker_data["bank_details"], "included": bank,
        },
        "contracts": contracts_list,
        "teaching_assignments": [model_to_dict(a) for a in assignments],
        "academic_qualifications": [model_to_dict(q) for q in quals],
        "professional_trainings": [model_to_dict(t) for t in trainings],
        "documents": {
            "existing": docs_list,
            "missing": missing_doc_types(doc_rows),
            "expired": [d["doc_type"] for d in docs_list if d["calculated_status"] == "expirado"],
            "expiring": [d["doc_type"] for d in docs_list if d["calculated_status"] == "a_expirar"],
            "required_types": REQUIRED_DOC_TYPES,
        },
        "movements": [model_to_dict(m) for m in movements],
        "current_situation": situation_text(db, worker),
        "pedagogical": model_to_dict(pedagogical) if pedagogical else None,
        "schedules_and_leave": {
            "implemented": True,
            "timezone": "Africa/Luanda",
            "schedules": [serialize(db, user, "work_schedules", s) for s in schedules],
            "leave_balances": [{
                **model_to_dict(b),
                "used_days": sum(r.days_requested for r in leaves if r.kind == "vacation" and r.status == "approved" and r.reference_year == b.reference_year),
            } for b in balances],
            "leave_requests": [serialize(db, user, "leave_requests", r) for r in leaves],
        },
        "external_delivery": {
            "implemented": False,
            "note": "Estrutura de registo preparada; envio por WhatsApp/e-mail depende de credenciais e autorização.",
        },
    }
