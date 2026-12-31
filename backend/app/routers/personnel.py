"""Gestão de Pessoal: cadastro completo, pesquisa, alertas, painel, movimentos e relatório individual."""
from __future__ import annotations

import csv
import hashlib
import io
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import Response
from pydantic import ValidationError
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..config import STORAGE_DIR, settings
from ..crud import _model_fields
from ..database import get_db
from ..deps import (
    BANK_FIELDS, SENSITIVE_FIELDS, check_department_access, client_info, get_user_permission,
    has_action, has_bank_access, has_salary_access, has_sensitive_access, log_sensitive_read,
    model_to_dict, require_license, require_perm, serialize, utcnow,
)
from ..export_utils import csv_safe
from ..models import (
    DOCUMENT_TYPES, MOVEMENT_TYPES, REQUIRED_DOC_TYPES, BANK_FIELDS as MODEL_BANK_FIELDS,
    AcademicQualification, Contract, Department, DocumentAsset, ProfessionalTraining,
    ReportDelivery, Worker, WorkerDocument, WorkerMovement,
)
from ..personnel import (
    EXPIRY_WARNING_DAYS, build_individual_report, contract_state, dashboard_data,
    doc_expiry_state, luanda_today, missing_doc_types, record_movement, situation_text,
)
from ..schemas import MovementIn, WorkerDocumentUpdateIn, WorkerIn, WorkerUpdateIn
from ..storage import get_storage
from ..upload_validation import IMAGE_CONTENT_TYPES, validate_upload_content

router = APIRouter(prefix="/api", tags=["personnel"])


def _validate_model(schema, payload: dict) -> dict:
    try:
        return schema.model_validate(payload).model_dump(exclude_unset=True)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=[
            {"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()
        ]) from exc


def _assert_worker_field_permissions(db: Session, user, data: dict, existing: Worker | None = None):
    bank_keys = MODEL_BANK_FIELDS & set(data)
    if bank_keys and not has_action(db, user, "workers", "bank_update"):
        raise HTTPException(status_code=403, detail="Sem permissão: workers:bank_update")
    sensitive_keys = SENSITIVE_FIELDS["workers"] & set(data)
    if sensitive_keys and not has_sensitive_access(db, user, "workers"):
        raise HTTPException(status_code=403, detail="Sem permissão: workers:read_sensitive")


def _assert_unique(db: Session, data: dict, exclude_id: str | None = None):
    if data.get("employee_no"):
        stmt = select(Worker.id).where(Worker.employee_no == data["employee_no"], Worker.deleted_at.is_(None))
        if exclude_id:
            stmt = stmt.where(Worker.id != exclude_id)
        if db.execute(stmt).scalar_one_or_none():
            raise HTTPException(status_code=409, detail="Número interno do trabalhador já existe")
    if data.get("id_number"):
        stmt = select(Worker.id).where(Worker.id_number == data["id_number"], Worker.deleted_at.is_(None))
        if exclude_id:
            stmt = stmt.where(Worker.id != exclude_id)
        if db.execute(stmt).scalar_one_or_none():
            raise HTTPException(status_code=409, detail="Bilhete de Identidade já registado")


def _get_worker(db: Session, user, worker_id: str) -> Worker:
    from ..deps import allowed_department_ids, get_user_permission
    worker = db.get(Worker, worker_id)
    if worker is None or worker.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Trabalhador não encontrado")
    perm = get_user_permission(db, user, "workers", "read")
    allowed = allowed_department_ids(db, user, perm)
    if allowed is not None and worker.department_id not in allowed:
        raise HTTPException(status_code=403, detail="Acesso restrito por departamento")
    return worker


@router.get("/meta/personnel")
def personnel_meta(user=Depends(require_license), db: Session = Depends(get_db)):
    return {
        "document_types": DOCUMENT_TYPES, "required_document_types": REQUIRED_DOC_TYPES,
        "movement_types": MOVEMENT_TYPES, "contract_modalities": ["full_time", "part_time", "service_provision"],
        "employment_statuses": ["active", "suspended", "ceased"],
        "marital_statuses": ["solteiro", "casado", "divorciado", "viúvo", "união de facto", "outro"],
        "warning_days": EXPIRY_WARNING_DAYS, "timezone": "Africa/Luanda",
        "permissions": {
            "sensitive": has_sensitive_access(db, user, "workers"),
            "bank_read": has_bank_access(db, user),
            "bank_update": has_action(db, user, "workers", "bank_update"),
            "salary_read": has_salary_access(db, user),
            "export": has_action(db, user, "workers", "export"),
            "report": has_action(db, user, "reports", "read"),
        },
    }


@router.get("/dashboard")
def dashboard(request: Request, user=Depends(require_license), db: Session = Depends(get_db)):
    return dashboard_data(db, user, request)


@router.get("/alerts")
def alerts(request: Request, user=Depends(require_license), db: Session = Depends(get_db)):
    from ..personnel import scoped_contracts, scoped_documents, scoped_workers
    today = luanda_today()
    workers = {w.id: w for w in scoped_workers(db, user)}
    contracts = scoped_contracts(db, user)
    documents = scoped_documents(db, user)
    docs_by_worker: dict[str, list[WorkerDocument]] = {}
    for d in documents:
        docs_by_worker.setdefault(d.worker_id, []).append(d)
    return {
        "generated_at": utcnow().isoformat(),
        "warning_days": EXPIRY_WARNING_DAYS,
        "contracts_expired": [
            {"id": c.id, "worker_id": c.worker_id, "worker_name": workers[c.worker_id].full_name,
             "contract_number": c.contract_number, "end_date": c.end_date}
            for c in contracts if c.status == "active" and contract_state(c, today) == "expired"
        ],
        "contracts_expiring": [
            {"id": c.id, "worker_id": c.worker_id, "worker_name": workers[c.worker_id].full_name,
             "contract_number": c.contract_number, "end_date": c.end_date}
            for c in contracts if c.status == "active" and contract_state(c, today) == "a_expirar"
        ],
        "documents_expired": [
            {"id": d.id, "worker_id": d.worker_id, "worker_name": workers[d.worker_id].full_name,
             "doc_type": d.doc_type, "expiry_date": d.expiry_date}
            for d in documents if doc_expiry_state(d, today) == "expirado"
        ],
        "documents_expiring": [
            {"id": d.id, "worker_id": d.worker_id, "worker_name": workers[d.worker_id].full_name,
             "doc_type": d.doc_type, "expiry_date": d.expiry_date}
            for d in documents if doc_expiry_state(d, today) == "a_expirar"
        ],
        "missing_documents": [
            {"worker_id": w.id, "worker_name": w.full_name, "employee_no": w.employee_no,
             "missing_types": missing_doc_types(docs_by_worker.get(w.id, []))}
            for w in workers.values() if w.employment_status == "active" and missing_doc_types(docs_by_worker.get(w.id, []))
        ],
    }


@router.get("/workers/search")
def search_workers(
    request: Request,
    q: str | None = None,
    employee_no: str | None = None,
    id_number: str | None = None,
    department_id: str | None = None,
    category_id: str | None = None,
    employment_status: str | None = None,
    modality: str | None = None,
    sort_by: str = "full_name",
    sort_dir: str = "asc",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    ctx: tuple = Depends(require_perm("workers", "read")),
    db: Session = Depends(get_db),
):
    user = ctx[0]
    perm = ctx[1]
    from ..deps import allowed_department_ids
    allowed = allowed_department_ids(db, user, perm)
    can_bi = has_sensitive_access(db, user, "workers")

    stmt = select(Worker).where(Worker.deleted_at.is_(None))
    if allowed is not None:
        stmt = stmt.where(Worker.department_id.in_(allowed or {"__none__"}))
    if q:
        like = f"%{q.strip()}%"
        conds = [Worker.full_name.ilike(like), Worker.employee_no.ilike(like)]
        if can_bi:
            conds.append(Worker.id_number.ilike(like))
        stmt = stmt.where(or_(*conds))
    if employee_no:
        stmt = stmt.where(Worker.employee_no.ilike(f"%{employee_no.strip()}%"))
    if id_number:
        if not can_bi:
            raise HTTPException(status_code=403, detail="Permissão necessária para pesquisa por BI")
        stmt = stmt.where(Worker.id_number.ilike(f"%{id_number.strip()}%"))
    if department_id:
        stmt = stmt.where(Worker.department_id == department_id)
    if category_id:
        stmt = stmt.where(Worker.category_id == category_id)
    if employment_status:
        stmt = stmt.where(Worker.employment_status == employment_status)
    if modality:
        stmt = stmt.join(Contract, Contract.worker_id == Worker.id).where(
            Contract.modality == modality, Contract.deleted_at.is_(None)
        )

    sort_col = {
        "full_name": Worker.full_name, "employee_no": Worker.employee_no,
        "admission_date": Worker.admission_date, "created_at": Worker.created_at,
        "employment_status": Worker.employment_status,
    }.get(sort_by, Worker.full_name)
    stmt = stmt.order_by(sort_col.desc() if sort_dir.lower() == "desc" else sort_col.asc())
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(stmt.offset((page - 1) * page_size).limit(page_size)).scalars()
    dev, ip = client_info(request)
    record_audit(db, actor=user, action="workers.search", module="workers",
                 after={"q": q, "department_id": department_id, "category_id": category_id,
                        "employment_status": employment_status, "modality": modality,
                        "page": page, "page_size": page_size, "total": total},
                 device_id=dev, ip_address=ip)
    db.commit()
    return {
        "items": [serialize(db, user, "workers", w) for w in rows],
        "total": total, "page": page, "page_size": page_size,
        "pages": (total + page_size - 1) // page_size,
    }


@router.get("/workers/export")
def export_workers(
    request: Request,
    format: str = Query(default="csv", pattern="^(csv|json)$"),
    ctx: tuple = Depends(require_perm("workers", "export")),
    db: Session = Depends(get_db),
):
    user = ctx[0]
    from ..personnel import scoped_workers
    rows = [serialize(db, user, "workers", w) for w in scoped_workers(db, user)]
    log_sensitive_read(db, user, "workers.export", "workers", "*", request,
                       {"format": format, "rows": len(rows),
                        "sensitive": has_sensitive_access(db, user, "workers"),
                        "bank": has_bank_access(db, user)})
    if format == "json":
        return Response(content=__import__("json").dumps(rows, ensure_ascii=False, default=str),
                        media_type="application/json; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="trabalhadores.json"'})
    columns = ["employee_no", "full_name", "sex", "birth_date", "department_id", "category_id",
               "job_function", "employment_status", "phone", "institutional_email", "id_number",
               "bank_name", "bank_iban"]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for r in rows:
        writer.writerow({c: csv_safe(r.get(c)) for c in columns})
    return Response(content=("\ufeff" + buf.getvalue()).encode("utf-8"),
                    media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="trabalhadores.csv"'})


@router.post("/workers", status_code=status.HTTP_201_CREATED)
def create_worker(
    payload: dict,
    request: Request,
    ctx: tuple = Depends(require_perm("workers", "create")),
    db: Session = Depends(get_db),
):
    user = ctx[0]
    data = _validate_model(WorkerIn, payload)
    _assert_worker_field_permissions(db, user, data)
    _assert_unique(db, data)
    check_department_access(db, user, "workers", "create", data["department_id"])
    if db.get(Department, data["department_id"]) is None:
        raise HTTPException(status_code=422, detail="Departamento inexistente")
    worker = Worker(**data, origin_node=getattr(request.state, "device_id", "web"))
    db.add(worker)
    db.flush()
    record_movement(db, user, worker, "admissão", "Sem registo anterior (admissão)",
                    reason="Admissão registada no cadastro",
                    from_status="none", to_status=worker.employment_status)
    dev, ip = client_info(request)
    record_audit(db, actor=user, action="workers.create", module="workers", entity_type="Worker",
                 entity_id=worker.id, after=model_to_dict(worker), device_id=dev, ip_address=ip)
    db.commit()
    return serialize(db, user, "workers", worker)


@router.patch("/workers/{worker_id}")
def update_worker(
    worker_id: str,
    payload: dict,
    request: Request,
    ctx: tuple = Depends(require_perm("workers", "update")),
    db: Session = Depends(get_db),
):
    user = ctx[0]
    data = _validate_model(WorkerUpdateIn, payload)
    worker = _get_worker(db, user, worker_id)
    _assert_worker_field_permissions(db, user, data, worker)
    _assert_unique(db, data, exclude_id=worker.id)
    if "department_id" in data:
        check_department_access(db, user, "workers", "update", data["department_id"])
        if db.get(Department, data["department_id"]) is None:
            raise HTTPException(status_code=422, detail="Departamento inexistente")
    before = model_to_dict(worker)
    before_situation = situation_text(db, worker)
    fields = _model_fields(Worker)
    for key, value in data.items():
        if key in fields and key not in ("id", "version", "created_at", "updated_at", "deleted_at"):
            setattr(worker, key, value)
    worker.version += 1
    worker.updated_at = utcnow()
    worker.origin_node = getattr(request.state, "device_id", "web")
    db.flush()

    changes: list[tuple[str, str]] = []
    if data.get("department_id") and data["department_id"] != before["department_id"]:
        changes.append(("transferência de departamento", "Transferência registada na edição do trabalhador"))
    if data.get("category_id") and data["category_id"] != before["category_id"]:
        changes.append(("mudança de categoria", "Alteração de categoria profissional"))
    if data.get("job_function") and data["job_function"] != before["job_function"]:
        changes.append(("alteração de função", "Alteração de cargo/função"))
    if data.get("employment_status") and data["employment_status"] != before["employment_status"]:
        old, new = before["employment_status"], data["employment_status"]
        mtype = ("suspensão" if new == "suspended" else
                 "cessação de funções" if new == "ceased" else "reintegração")
        changes.append((mtype, f"Situação profissional: {old} → {new}"))
    for mtype, reason in changes:
        record_movement(db, user, worker, mtype, before_situation,
                        reason=reason, from_status=before["employment_status"],
                        to_status=worker.employment_status,
                        from_category_id=before["category_id"], to_category_id=worker.category_id,
                        from_function=before["job_function"], to_function=worker.job_function,
                        from_department_id=before["department_id"], to_department_id=worker.department_id)

    dev, ip = client_info(request)
    record_audit(db, actor=user, action="workers.update", module="workers", entity_type="Worker",
                 entity_id=worker.id, before=before, after=model_to_dict(worker), device_id=dev, ip_address=ip)
    db.commit()
    return serialize(db, user, "workers", worker)


@router.post("/workers/{worker_id}/deactivate")
def deactivate_worker(
    worker_id: str,
    request: Request,
    reason: str = "Cessação de funções",
    ctx: tuple = Depends(require_perm("workers", "deactivate")),
    db: Session = Depends(get_db),
):
    user = ctx[0]
    worker = _get_worker(db, user, worker_id)
    if worker.employment_status == "ceased":
        raise HTTPException(status_code=409, detail="O vínculo já está cessado")
    before = model_to_dict(worker)
    before_situation = situation_text(db, worker)
    worker.employment_status = "ceased"
    worker.version += 1
    worker.updated_at = utcnow()
    record_movement(db, user, worker, "cessação de funções", before_situation,
                    reason=reason, from_status=before["employment_status"], to_status="ceased")
    dev, ip = client_info(request)
    record_audit(db, actor=user, action="workers.deactivate", module="workers", entity_type="Worker",
                 entity_id=worker.id, before=before, after=model_to_dict(worker), device_id=dev, ip_address=ip)
    db.commit()
    return serialize(db, user, "workers", worker)


@router.post("/workers/{worker_id}/movements", status_code=status.HTTP_201_CREATED)
def create_movement(
    worker_id: str,
    payload: dict,
    request: Request,
    ctx: tuple = Depends(require_perm("worker_movements", "create")),
    db: Session = Depends(get_db),
):
    user = ctx[0]
    data = _validate_model(MovementIn, payload)
    if data["worker_id"] != worker_id:
        raise HTTPException(status_code=422, detail="Trabalhador divergente")
    worker = _get_worker(db, user, worker_id)
    before_situation = data.get("from_situation") or situation_text(db, worker)
    mov = record_movement(
        db, user, worker, data["movement_type"], before_situation,
        reason=data["reason"], movement_date=data["movement_date"],
        from_department_id=data.get("from_department_id"), to_department_id=data.get("to_department_id"),
        from_category_id=data.get("from_category_id"), to_category_id=data.get("to_category_id"),
        from_status=data.get("from_status"), to_status=data.get("to_status"),
        from_function=data.get("job_function"), to_function=data.get("to_function"),
        notes=data.get("notes"),
    )
    dev, ip = client_info(request)
    record_audit(db, actor=user, action="worker_movements.create", module="worker_movements",
                 entity_type="WorkerMovement", entity_id=mov.id, after=model_to_dict(mov),
                 device_id=dev, ip_address=ip)
    db.commit()
    return model_to_dict(mov)


@router.post("/workers/{worker_id}/photo", status_code=status.HTTP_201_CREATED)
async def upload_photo(
    worker_id: str,
    file: UploadFile = File(...),
    request: Request = None,
    ctx: tuple = Depends(require_perm("documents", "create")),
    db: Session = Depends(get_db),
):
    user = ctx[0]
    worker = _get_worker(db, user, worker_id)
    if file.content_type not in IMAGE_CONTENT_TYPES:
        raise HTTPException(status_code=415, detail="Apenas JPEG, PNG ou WebP")
    content = await file.read()
    if not content or len(content) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="Ficheiro vazio ou acima de 10 MB")
    if not validate_upload_content(content, file.content_type):
        raise HTTPException(status_code=415, detail="Conteúdo do ficheiro não corresponde ao tipo declarado")
    digest = hashlib.sha256(content).hexdigest()
    asset = db.execute(select(DocumentAsset).where(DocumentAsset.sha256 == digest)).scalar_one_or_none()
    if asset is None:
        storage_key = get_storage(default_root=STORAGE_DIR).put(digest, content, file.content_type)
        asset = DocumentAsset(sha256=digest, filename=(file.filename or "fotografia")[:255],
                              content_type=file.content_type, size_bytes=len(content),
                              storage_key=storage_key, sensitive=False, uploaded_by=user.id)
        db.add(asset)
        db.flush()
    before = model_to_dict(worker)
    worker.photo_asset_id = asset.id
    worker.version += 1
    worker.updated_at = utcnow()
    dev, ip = client_info(request)
    record_audit(db, actor=user, action="workers.photo", module="documents", entity_type="Worker",
                 entity_id=worker.id, before=before, after={"photo_asset_id": asset.id, "sha256": digest},
                 device_id=dev, ip_address=ip)
    db.commit()
    return {"asset": model_to_dict(asset), "photo_asset_id": asset.id}


@router.get("/worker-documents")
def list_worker_documents(
    ctx: tuple = Depends(require_perm("worker_documents", "read")),
    db: Session = Depends(get_db),
):
    from ..personnel import scoped_documents, scoped_workers
    user = ctx[0]
    today = luanda_today()
    docs_by_worker: dict[str, list[WorkerDocument]] = {}
    for d in scoped_documents(db, user):
        docs_by_worker.setdefault(d.worker_id, []).append(d)
    return {
        "items": [
            {**serialize(db, user, "worker_documents", d), "calculated_status": doc_expiry_state(d, today)}
            for docs in docs_by_worker.values() for d in docs
        ],
        "missing": [
            {"worker_id": w.id, "worker_name": w.full_name, "missing_types": missing_doc_types(docs_by_worker.get(w.id, []))}
            for w in scoped_workers(db, user) if w.employment_status == "active"
            and missing_doc_types(docs_by_worker.get(w.id, []))
        ],
    }


@router.patch("/worker-documents/{doc_id}")
def update_worker_document(
    doc_id: str,
    payload: dict,
    request: Request,
    ctx: tuple = Depends(require_perm("worker_documents", "update")),
    db: Session = Depends(get_db),
):
    user = ctx[0]
    data = _validate_model(WorkerDocumentUpdateIn, payload)
    doc = db.get(WorkerDocument, doc_id)
    if doc is None or doc.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Documento não encontrado")
    worker = _get_worker(db, user, doc.worker_id)
    check_department_access(db, user, "worker_documents", "update", worker.department_id)
    before = model_to_dict(doc)
    fields = _model_fields(WorkerDocument)
    for k, v in data.items():
        if k in fields and k not in ("id", "worker_id", "asset_id", "version", "created_at", "updated_at", "deleted_at"):
            setattr(doc, k, v)
    doc.version += 1
    doc.updated_at = utcnow()
    dev, ip = client_info(request)
    record_audit(db, actor=user, action="worker_documents.update", module="worker_documents",
                 entity_type="WorkerDocument", entity_id=doc.id, before=before, after=model_to_dict(doc),
                 device_id=dev, ip_address=ip)
    db.commit()
    return {**serialize(db, user, "worker_documents", doc), "calculated_status": doc_expiry_state(doc)}


@router.get("/workers/{worker_id}/report")
def individual_report(
    worker_id: str,
    request: Request,
    ctx: tuple = Depends(require_perm("reports", "read")),
    db: Session = Depends(get_db),
):
    user = ctx[0]
    worker = _get_worker(db, user, worker_id)
    return build_individual_report(db, user, worker, request)


def _pdf_report(data: dict) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title="Relatório Individual do Trabalhador",
                            leftMargin=42, rightMargin=42, topMargin=42, bottomMargin=42)
    styles = getSampleStyleSheet()
    h1, h2, body = styles["Title"], styles["Heading3"], styles["BodyText"]
    body.fontSize = 8.5
    h2.fontSize = 11
    story = [Paragraph("ISP Jean Piaget de Benguela — Relatório Individual", h1),
             Paragraph(f"Gerado em: {xml_escape(data['generated_at'])} · {data['timezone']} · Dados fictícios de demonstração", body),
             Spacer(1, 10)]

    def add_table(title: str, pairs: list[tuple[str, Any]]):
        story.append(Paragraph(title, h2))
        table = Table([[Paragraph(f"<b>{xml_escape(str(k))}</b>", body),
                        Paragraph(xml_escape("—" if v is None else str(v)), body)] for k, v in pairs],
                      colWidths=[165, 340])
        table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d6e4")),
            ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#edf3f8")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("FONTSIZE", (0, 0), (-1, -1), 8),
        ]))
        story.append(table)
        story.append(Spacer(1, 8))

    def flat(title: str, obj: dict, keys: list[str] | None = None):
        items = [(k.replace("_", " "), obj.get(k)) for k in (keys or obj.keys())]
        add_table(title, items)

    flat("Identificação pessoal", data["identification"])
    flat("Contactos e residência", data["contacts"])
    flat("Dados profissionais", data["professional"])
    if data["permissions"]["bank"]:
        flat("Dados bancários (acesso autorizado)", data["bank"],
             ["bank_name", "bank_account_holder", "bank_iban", "bank_other"])
    else:
        story.append(Paragraph("Dados bancários: omitidos (sem permissão workers:bank_read).", body))
        story.append(Spacer(1, 8))

    add_table("Contratos", [("Contratos registados", len(data["contracts"])),
                            ("Estado calculado", ", ".join(f"{c.get('contract_number') or c['id'][:8]}: {c['calculated_status']}" for c in data["contracts"]) or "—"),
                            ("Remunerações", "incluídas" if data["permissions"]["salary"] else "omitidas (sem permissão)")])
    add_table("Documentos", [("Existentes", len(data["documents"]["existing"])),
                             ("Em falta", ", ".join(data["documents"]["missing"]) or "Nenhum"),
                             ("Expirados", ", ".join(data["documents"]["expired"]) or "Nenhum"),
                             ("A expirar", ", ".join(data["documents"]["expiring"]) or "Nenhum")])
    add_table("Formação", [("Graus académicos", len(data["academic_qualifications"])),
                           ("Formações profissionais", len(data["professional_trainings"])),
                           ("Atribuições lectivas", len(data["teaching_assignments"]))])
    add_table("Movimentos profissionais", [("Total de movimentos", len(data["movements"])),
                                           ("Situação actual", data["current_situation"])])
    sl = data["schedules_and_leave"]
    add_table("Horários, férias e ausências", [
        ("Horários registados", len(sl.get("schedules", []))),
        ("Saldos anuais", len(sl.get("leave_balances", []))),
        ("Pedidos de férias/licenças/ausências", len(sl.get("leave_requests", []))),
        ("Agregação pedagógica", (data.get("pedagogical") or {}).get("aggregation_status", "Não registado")),
        ("Reconhecimento de estudos", (data.get("pedagogical") or {}).get("recognition_status", "Não registado")),
    ])
    story.append(Paragraph(f"<i>{xml_escape(data['external_delivery']['note'])}</i>", body))
    doc.build(story)
    return buf.getvalue()


@router.get("/workers/{worker_id}/report.pdf")
def individual_report_pdf(
    worker_id: str,
    request: Request,
    ctx: tuple = Depends(require_perm("reports", "generate")),
    db: Session = Depends(get_db),
):
    user = ctx[0]
    worker = _get_worker(db, user, worker_id)
    data = build_individual_report(db, user, worker, request)
    pdf = _pdf_report(data)
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="relatorio-{worker.employee_no}.pdf"'})


@router.get("/reports/deliveries")
def report_deliveries(ctx: tuple = Depends(require_perm("reports", "read")), db: Session = Depends(get_db)):
    rows = db.execute(select(ReportDelivery).order_by(ReportDelivery.created_at.desc())).scalars()
    return [model_to_dict(r) for r in rows]
