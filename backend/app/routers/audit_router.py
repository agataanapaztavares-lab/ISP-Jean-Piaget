"""Consulta e verificação de integridade da auditoria (apenas leitura)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import verify_audit_chain
from ..database import get_db
from ..deps import model_to_dict, require_perm
from ..models import AuditEvent, Permission

router = APIRouter(prefix="/api/audit", tags=["audit"])


def _assert_audit_access(user, db: Session):
    if user.is_superadmin:
        return
    perm = db.execute(select(Permission).where(
        Permission.user_id == user.id, Permission.module == "audit", Permission.action == "read"
    )).scalar_one_or_none()
    if perm is None or perm.scope != "global":
        raise HTTPException(status_code=403, detail="Auditoria reservada ao Administrador Principal ou permissão global")


@router.get("")
def list_audit(
    ctx: tuple = Depends(require_perm("audit", "read", enforce_license=False)),
    db: Session = Depends(get_db),
    limit: int = 200,
    module: str | None = None,
):
    _assert_audit_access(ctx[0], db)
    stmt = select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(min(limit, 500))
    if module:
        stmt = stmt.where(AuditEvent.module == module)
    return [model_to_dict(e) for e in db.execute(stmt).scalars()]


@router.get("/verify")
def verify_audit(
    ctx: tuple = Depends(require_perm("audit", "read", enforce_license=False)),
    db: Session = Depends(get_db),
):
    if not ctx[0].is_superadmin:
        raise HTTPException(status_code=403, detail="Apenas Administrador Principal")
    ok, count, error = verify_audit_chain(db)
    return {"valid": ok, "events": count, "error": error}
