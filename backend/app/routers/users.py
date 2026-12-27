"""Gestão de utilizadores e atribuição individual de permissões."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..database import get_db
from ..deps import ALL_ACTIONS, ALL_MODULES, client_info, model_to_dict, require_perm, utcnow
from ..models import Permission, User, UserSession
from ..schemas import PermissionDeleteIn, PermissionIn, UserCreateIn, UserUpdateIn
from ..security import hash_password

router = APIRouter(prefix="/api", tags=["users"])


def _assert_superadmin(user: User):
    if not user.is_superadmin:
        raise HTTPException(status_code=403, detail="Operação reservada ao Administrador Principal")


@router.get("/users")
def list_users(
    ctx: tuple[User, Permission | None] = Depends(require_perm("users", "read")),
    db: Session = Depends(get_db),
):
    user, _ = ctx
    if not user.is_superadmin:
        raise HTTPException(status_code=403, detail="Gestão de utilizadores reservada ao Administrador Principal")
    rows = db.execute(select(User).order_by(User.username)).scalars()
    return [model_to_dict(u) for u in rows]


@router.post("/users", status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreateIn,
    request: Request,
    ctx: tuple[User, Permission | None] = Depends(require_perm("users", "create")),
    db: Session = Depends(get_db),
):
    actor, _ = ctx
    _assert_superadmin(actor)
    if db.execute(select(User).where(User.username == payload.username.strip())).scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Nome de utilizador já existe")
    if db.execute(select(User).where(User.email == str(payload.email).lower())).scalar_one_or_none():
        raise HTTPException(status_code=409, detail="E-mail já existe")
    obj = User(
        username=payload.username.strip(),
        full_name=payload.full_name.strip(),
        email=str(payload.email).lower(),
        password_hash=hash_password(payload.password),
        is_superadmin=payload.is_superadmin,
        is_active=payload.is_active,
        department_id=payload.department_id,
    )
    db.add(obj)
    db.flush()
    dev, ip = client_info(request)
    record_audit(db, actor=actor, action="users.create", module="users", entity_type="User", entity_id=obj.id,
                 after={"username": obj.username, "is_superadmin": obj.is_superadmin}, device_id=dev, ip_address=ip)
    db.commit()
    return model_to_dict(obj)


@router.patch("/users/{user_id}")
def update_user(
    user_id: str,
    payload: UserUpdateIn,
    request: Request,
    ctx: tuple[User, Permission | None] = Depends(require_perm("users", "update")),
    db: Session = Depends(get_db),
):
    actor, _ = ctx
    _assert_superadmin(actor)
    obj = db.get(User, user_id)
    if obj is None:
        raise HTTPException(status_code=404, detail="Utilizador não encontrado")
    before = model_to_dict(obj)
    for key, value in payload.model_dump(exclude_unset=True).items():
        if key == "password" and value:
            setattr(obj, "password_hash", hash_password(value))
        else:
            setattr(obj, key, value)
    obj.updated_at = utcnow()
    if not obj.is_active:
        for s in db.execute(select(UserSession).where(UserSession.user_id == obj.id)).scalars():
            s.revoked_at = utcnow()
    dev, ip = client_info(request)
    record_audit(db, actor=actor, action="users.update", module="users", entity_type="User", entity_id=obj.id,
                 before=before, after=model_to_dict(obj), device_id=dev, ip_address=ip)
    db.commit()
    return model_to_dict(obj)


@router.get("/permissions")
def list_permissions(
    ctx: tuple[User, Permission | None] = Depends(require_perm("permissions", "read")),
    db: Session = Depends(get_db),
):
    actor, _ = ctx
    _assert_superadmin(actor)
    rows = db.execute(select(Permission).order_by(Permission.user_id, Permission.module, Permission.action)).scalars()
    return [model_to_dict(p) for p in rows]


@router.get("/permissions/catalog")
def permission_catalog(ctx: tuple[User, Permission | None] = Depends(require_perm("permissions", "read", enforce_license=False))):
    _assert_superadmin(ctx[0])
    return {"modules": ALL_MODULES, "actions": ALL_ACTIONS, "scopes": ["global", "department", "self"]}


@router.post("/permissions", status_code=status.HTTP_201_CREATED)
def grant_permission(
    payload: PermissionIn,
    request: Request,
    ctx: tuple[User, Permission | None] = Depends(require_perm("permissions", "admin")),
    db: Session = Depends(get_db),
):
    actor, _ = ctx
    _assert_superadmin(actor)
    if payload.module not in ALL_MODULES or payload.action not in ALL_ACTIONS:
        raise HTTPException(status_code=422, detail="Módulo ou acção inválida")
    if db.get(User, payload.user_id) is None:
        raise HTTPException(status_code=404, detail="Utilizador não encontrado")
    existing = db.execute(select(Permission).where(
        Permission.user_id == payload.user_id,
        Permission.module == payload.module,
        Permission.action == payload.action,
        Permission.scope_key == payload.scope_key,
    )).scalar_one_or_none()
    before = model_to_dict(existing) if existing else None
    if existing is None:
        existing = Permission(
            user_id=payload.user_id, module=payload.module, action=payload.action,
            scope=payload.scope, scope_key=payload.scope_key, granted_by=actor.id,
        )
        db.add(existing)
    else:
        existing.scope = payload.scope
        existing.granted_by = actor.id
    db.flush()
    dev, ip = client_info(request)
    record_audit(db, actor=actor, action="permissions.grant", module="permissions", entity_type="Permission",
                 entity_id=existing.id, before=before, after=model_to_dict(existing), device_id=dev, ip_address=ip)
    db.commit()
    return model_to_dict(existing)


@router.delete("/permissions")
def revoke_permission(
    payload: PermissionDeleteIn,
    request: Request,
    ctx: tuple[User, Permission | None] = Depends(require_perm("permissions", "admin")),
    db: Session = Depends(get_db),
):
    actor, _ = ctx
    _assert_superadmin(actor)
    stmt = select(Permission).where(
        Permission.user_id == payload.user_id,
        Permission.module == payload.module,
        Permission.action == payload.action,
        Permission.scope_key == payload.scope_key,
    )
    obj = db.execute(stmt).scalar_one_or_none()
    if obj is None:
        raise HTTPException(status_code=404, detail="Permissão não encontrada")
    before = model_to_dict(obj)
    db.delete(obj)
    dev, ip = client_info(request)
    record_audit(db, actor=actor, action="permissions.revoke", module="permissions", entity_type="Permission",
                 entity_id=payload.user_id, before=before, device_id=dev, ip_address=ip)
    db.commit()
    return {"detail": "Permissão revogada"}
