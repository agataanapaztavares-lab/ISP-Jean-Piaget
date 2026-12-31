"""Armazenamento privado de anexos com SHA-256 e controlo de permissões."""
from __future__ import annotations

import hashlib
from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..config import STORAGE_DIR, settings
from ..crud import delete_entity
from ..database import get_db
from ..deps import check_department_access, client_info, model_to_dict, require_perm
from ..models import DocumentAsset, Worker, WorkerDocument
from ..storage import get_storage
from ..upload_validation import DOCUMENT_CONTENT_TYPES, validate_upload_content

router = APIRouter(prefix="/api", tags=["documents"])

ALLOWED_CONTENT_TYPES = DOCUMENT_CONTENT_TYPES


@router.post("/documents/upload", status_code=status.HTTP_201_CREATED)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    worker_id: str = Form(...),
    doc_type: str = Form(...),
    document_number: str | None = Form(default=None),
    issue_date: date | None = Form(default=None),
    expiry_date: date | None = Form(default=None),
    notes: str | None = Form(default=None),
    ctx: tuple = Depends(require_perm("documents", "create")),
    db: Session = Depends(get_db),
):
    actor = ctx[0]
    worker = db.get(Worker, worker_id)
    if worker is None or worker.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Trabalhador não encontrado")
    check_department_access(db, actor, "worker_documents", "create", worker.department_id)
    check_department_access(db, actor, "documents", "create", worker.department_id)
    content_type = file.content_type or "application/octet-stream"
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(status_code=415, detail="Tipo de ficheiro não permitido")
    content = await file.read()
    if len(content) == 0 or len(content) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="Ficheiro vazio ou acima do limite de 10 MB")
    if not validate_upload_content(content, content_type):
        raise HTTPException(status_code=415, detail="Conteúdo do ficheiro não corresponde ao tipo declarado")
    digest = hashlib.sha256(content).hexdigest()
    asset = db.execute(select(DocumentAsset).where(DocumentAsset.sha256 == digest)).scalar_one_or_none()
    if asset is None:
        storage = get_storage(default_root=STORAGE_DIR)
        storage_key = storage.put(digest, content, content_type)
        asset = DocumentAsset(
            sha256=digest,
            filename=(file.filename or "documento")[:255],
            content_type=content_type,
            size_bytes=len(content),
            storage_key=storage_key,
            sensitive=True,
            uploaded_by=actor.id,
        )
        db.add(asset)
        db.flush()
    doc = WorkerDocument(
        worker_id=worker.id,
        doc_type=doc_type[:80],
        document_number=document_number,
        issue_date=issue_date,
        expiry_date=expiry_date,
        asset_id=asset.id,
        doc_status="valid",
        uploaded_by=actor.id,
        notes=notes,
        origin_node=getattr(request.state, "device_id", "web"),
    )
    db.add(doc)
    db.flush()
    dev, ip = client_info(request)
    record_audit(db, actor=actor, action="documents.upload", module="documents", entity_type="WorkerDocument",
                 entity_id=doc.id, after={"sha256": digest, "worker_id": worker.id, "doc_type": doc.doc_type},
                 device_id=dev, ip_address=ip)
    db.commit()
    return {"document": model_to_dict(doc), "asset": model_to_dict(asset)}


@router.get("/documents/{asset_id}")
def download_document(
    asset_id: str,
    request: Request,
    ctx: tuple = Depends(require_perm("documents", "read")),
    db: Session = Depends(get_db),
):
    actor = ctx[0]
    asset = db.get(DocumentAsset, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Anexo não encontrado")
    link = db.execute(select(WorkerDocument).where(WorkerDocument.asset_id == asset.id).limit(1)).scalar_one_or_none()
    if link is not None:
        worker = db.get(Worker, link.worker_id)
        check_department_access(db, actor, "documents", "read", worker.department_id if worker else None)
    if asset.sensitive and not actor.is_superadmin:
        from ..deps import get_user_permission
        if get_user_permission(db, actor, "documents", "read_sensitive") is None:
            dev, ip = client_info(request)
            record_audit(db, actor=actor, action="documents.download", module="documents", result="denied",
                         entity_id=asset.id, device_id=dev, ip_address=ip)
            db.commit()
            raise HTTPException(status_code=403, detail="Permissão de campos sensíveis necessária")
    try:
        content = get_storage(default_root=STORAGE_DIR).get(asset.storage_key)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Conteúdo do anexo ausente") from exc
    dev, ip = client_info(request)
    record_audit(db, actor=actor, action="documents.download", module="documents", entity_type="DocumentAsset",
                 entity_id=asset.id, after={"sha256": asset.sha256}, device_id=dev, ip_address=ip)
    db.commit()
    safe_name = asset.filename.replace('"', "").replace("\r", "").replace("\n", "")
    return Response(
        content=content,
        media_type=asset.content_type,
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@router.delete("/worker-documents/{doc_id}")
def delete_worker_document(
    doc_id: str,
    request: Request,
    ctx: tuple = Depends(require_perm("worker_documents", "delete")),
    db: Session = Depends(get_db),
):
    device_id = getattr(request.state, "device_id", None)
    return delete_entity(db, ctx[0], "worker_documents", doc_id, request, device_id=device_id)
