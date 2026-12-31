"""Endpoints RESTful de catálogos, trabalhadores, contratos, movimentos e docência."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..crud import create_entity, delete_entity, get_entity, list_entities, update_entity
from ..database import get_db
from ..deps import (
    allowed_department_ids, client_info, get_user_permission, model_to_dict, require_perm,
    serialize, utcnow,
)
from ..models import Department, Sector, Worker, WorkerMovement
from ..schemas import (
    AcademicQualificationIn, CatalogIn, CatalogUpdateIn, ContractIn, MovementIn,
    ProfessionalTrainingIn, TeachingAssignmentIn, WorkerIn, WorkerUpdateIn,
)

router = APIRouter(prefix="/api", tags=["entities"])


def _register(module: str, path: str, create_schema, update_schema, *, list_active: bool = True,
              register_create: bool = True, register_update: bool = True):
    @router.get(f"/{path}", name=f"{module}_list")
    def _list(
        request: Request,
        ctx: tuple = Depends(require_perm(module, "read")),
        db: Session = Depends(get_db),
        include_inactive: bool = False,
    ):
        return list_entities(db, ctx[0], module, request, only_active=list_active and not include_inactive)

    @router.get(f"/{path}/{{entity_id}}", name=f"{module}_get")
    def _get(
        entity_id: str,
        ctx: tuple = Depends(require_perm(module, "read")),
        db: Session = Depends(get_db),
    ):
        return get_entity(db, ctx[0], module, entity_id)

    if register_create:
        @router.post(f"/{path}", status_code=status.HTTP_201_CREATED, name=f"{module}_create")
        def _create(
            payload: dict,
            request: Request,
            ctx: tuple = Depends(require_perm(module, "create")),
            db: Session = Depends(get_db),
        ):
            try:
                data = create_schema.model_validate(payload).model_dump()
            except ValidationError as exc:
                raise HTTPException(status_code=422, detail=[
                    {"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()
                ]) from exc
            device_id = getattr(request.state, "device_id", None)
            return create_entity(db, ctx[0], module, data, request, device_id=device_id)

    if register_update:
        @router.patch(f"/{path}/{{entity_id}}", name=f"{module}_update")
        def _update(
            entity_id: str,
            payload: dict,
            request: Request,
            ctx: tuple = Depends(require_perm(module, "update")),
            db: Session = Depends(get_db),
        ):
            try:
                data = update_schema.model_validate(payload).model_dump(exclude_unset=True)
            except ValidationError as exc:
                raise HTTPException(status_code=422, detail=[
                    {"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()
                ]) from exc
            device_id = getattr(request.state, "device_id", None)
            return update_entity(db, ctx[0], module, entity_id, data, request, device_id=device_id)

    @router.delete(f"/{path}/{{entity_id}}", name=f"{module}_delete")
    def _delete(
        entity_id: str,
        request: Request,
        ctx: tuple = Depends(require_perm(module, "delete")),
        db: Session = Depends(get_db),
    ):
        device_id = getattr(request.state, "device_id", None)
        return delete_entity(db, ctx[0], module, entity_id, request, device_id=device_id)


_register("departments", "departments", CatalogIn, CatalogUpdateIn)
_register("sectors", "sectors", CatalogIn, CatalogUpdateIn)
_register("categories", "categories", CatalogIn, CatalogUpdateIn)
_register("courses", "courses", CatalogIn, CatalogUpdateIn)
_register("curricular_units", "curricular-units", CatalogIn, CatalogUpdateIn)
# Workers têm criação/edição especializadas em routers/personnel.py (movimentos automáticos e permissões bancárias)
_register("workers", "workers", WorkerIn, WorkerUpdateIn, list_active=False, register_create=False, register_update=False)
_register("contracts", "contracts", ContractIn, ContractIn, list_active=False)
_register("teaching_assignments", "teaching-assignments", TeachingAssignmentIn, TeachingAssignmentIn, list_active=False)
_register("worker_movements", "movements", MovementIn, MovementIn, list_active=False)
_register("academic_qualifications", "academic-qualifications", AcademicQualificationIn, AcademicQualificationIn, list_active=False)
_register("professional_trainings", "professional-trainings", ProfessionalTrainingIn, ProfessionalTrainingIn, list_active=False)
# worker_documents: listagem/edição em routers/personnel.py e upload/delete em routers/documents.py


@router.patch("/workers/{worker_id}/department")
def transfer_worker(
    worker_id: str,
    to_department_id: str,
    request: Request,
    to_sector_id: str | None = None,
    job_function: str | None = None,
    reason: str = "Transferência de departamento",
    movement_date: date | None = None,
    ctx: tuple = Depends(require_perm("workers", "update")),
    db: Session = Depends(get_db),
):
    """Transferência preserva o vínculo laboral e regista movimento no histórico."""
    actor = ctx[0]
    worker = db.get(Worker, worker_id)
    if worker is None or worker.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Trabalhador não encontrado")
    perm = get_user_permission(db, actor, "workers", "update")
    allowed = allowed_department_ids(db, actor, perm)
    if allowed is not None and worker.department_id not in allowed:
        raise HTTPException(status_code=403, detail="Acesso restrito por departamento")
    if worker.employment_status == "ceased":
        raise HTTPException(status_code=409, detail="Não é possível transferir um vínculo cessado")
    target_dep = db.get(Department, to_department_id)
    if target_dep is None or target_dep.deleted_at is not None:
        raise HTTPException(status_code=422, detail="Departamento de destino inexistente")
    if allowed is not None and to_department_id not in allowed:
        raise HTTPException(status_code=403, detail="Departamento de destino fora do âmbito autorizado")
    if to_sector_id is not None:
        sector = db.get(Sector, to_sector_id)
        if sector is None or sector.deleted_at is not None or sector.department_id != to_department_id:
            raise HTTPException(status_code=422, detail="Sector de destino inválido para o departamento")
    before = model_to_dict(worker)
    from_department_id, from_sector_id = worker.department_id, worker.sector_id
    worker.department_id = to_department_id
    if to_sector_id is not None:
        worker.sector_id = to_sector_id
    if job_function is not None:
        worker.job_function = job_function
    worker.version += 1
    worker.updated_at = utcnow()
    movement = WorkerMovement(
        worker_id=worker.id,
        movement_date=movement_date or date.today(),
        movement_type="transferência de departamento",
        from_situation=f"departamento={from_department_id}; função={before.get('job_function')}; situação={before.get('employment_status')}",
        to_situation=f"departamento={to_department_id}; função={worker.job_function}; situação={worker.employment_status}",
        from_status=before.get("employment_status"),
        to_status=worker.employment_status,
        job_function=before.get("job_function"),
        to_function=worker.job_function,
        from_category_id=before.get("category_id"),
        to_category_id=worker.category_id,
        from_department_id=from_department_id,
        to_department_id=to_department_id,
        from_sector_id=from_sector_id,
        to_sector_id=to_sector_id or worker.sector_id,
        reason=reason,
        recorded_by=actor.id,
    )
    db.add(movement)
    dev, ip = client_info(request)
    record_audit(db, actor=actor, action="workers.transfer", module="workers", entity_type="Worker",
                 entity_id=worker.id, before=before, after=model_to_dict(worker), device_id=dev, ip_address=ip)
    db.commit()
    return {"worker": serialize(db, actor, "workers", worker), "movement": model_to_dict(movement)}
