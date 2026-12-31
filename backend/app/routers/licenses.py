"""Licenciamento de demonstração e continuidade (reservado ao Administrador Principal)."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..database import get_db
from ..deps import client_info, effective_license, get_current_user, model_to_dict, require_perm, utcnow
from ..models import PlatformLicense
from ..schemas import LicenseIn

router = APIRouter(prefix="/api/licenses", tags=["licenses"])

KIND_DAYS = {
    "demo_7d": 7,
    "days_15": 15,
    "days_30": 30,
    "quarterly_90": 90,
    "semestral_180": 180,
    "annual_365": 365,
}


@router.get("/current")
def current_license(user=Depends(get_current_user), db: Session = Depends(get_db)):
    lic, state = effective_license(db)
    return {"state": state, **(model_to_dict(lic) if lic else {})}


@router.get("")
def list_licenses(
    ctx: tuple = Depends(require_perm("licenses", "read", enforce_license=False)),
    db: Session = Depends(get_db),
):
    if not ctx[0].is_superadmin:
        raise HTTPException(status_code=403, detail="Apenas Administrador Principal")
    rows = db.execute(select(PlatformLicense).order_by(PlatformLicense.created_at.desc())).scalars()
    return [model_to_dict(r) for r in rows]


@router.post("", status_code=201)
def issue_license(
    payload: LicenseIn,
    request: Request,
    ctx: tuple = Depends(require_perm("licenses", "admin", enforce_license=False)),
    db: Session = Depends(get_db),
):
    actor = ctx[0]
    if not actor.is_superadmin:
        raise HTTPException(status_code=403, detail="Apenas Administrador Principal")
    now = utcnow()
    days = payload.duration_days if payload.kind == "custom" else KIND_DAYS[payload.kind]
    if days is None:
        raise HTTPException(status_code=422, detail="Período personalizado exige duration_days")
    # Suspender licenças activas anteriores apenas quando a nova licença é activa
    if payload.status == "active":
        for old in db.execute(select(PlatformLicense).where(PlatformLicense.status == "active")).scalars():
            old.status = "suspended"
    lic = PlatformLicense(
        kind=payload.kind,
        issued_to="ISP Jean Piaget de Benguela",
        issued_by=actor.id,
        starts_at=now,
        expires_at=now + timedelta(days=days),
        status=payload.status,
        notes=payload.notes,
    )
    db.add(lic)
    db.flush()
    dev, ip = client_info(request)
    record_audit(db, actor=actor, action="licenses.issue", module="licenses", entity_type="PlatformLicense",
                 entity_id=lic.id, after={"kind": lic.kind, "days": days, "status": lic.status},
                 device_id=dev, ip_address=ip)
    db.commit()
    return model_to_dict(lic)
