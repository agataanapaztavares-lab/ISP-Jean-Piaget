"""Gestão de utilizadores e atribuição individual de permissões."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..database import get_db
from ..deps import ALL_ACTIONS, ALL_MODULES, client_info, model_to_dict, require_perm, utcnow
from ..models import Department, Permission, User, UserSession
from ..schemas import PermissionDeleteIn, PermissionIn, UserCreateIn, UserUpdateIn
from ..security import hash_password

router = APIRouter(prefix="/api", tags=["users"])


def _assert_superadmin(user: User):
    if not user.is_superadmin:
        raise HTTPException(status_code=403, detail="Operação reservada ao Administrador Principal")


def _normalize_scope(db: Session, scope: str, raw_key: str | None) -> tuple[str, str]:
    """Valida e normaliza o âmbito. Nunca infere acesso global a partir de campos vazios."""
    key = (raw_key or "").strip()
    if scope == "global":
        if key not in ("*", ""):
            raise HTTPException(status_code=422, detail="Âmbito global exige scope_key='*'")
        return "global", "*"
    if scope == "self":
        if key not in ("*", ""):
            raise HTTPException(status_code=422, detail="Âmbito self exige scope_key='*'")
        return "self", "*"
    if scope == "department":
        if not key:
            raise HTTPException(status_code=422, detail="Indique pelo menos um departamento ou scope_key='*'")
        if key == "*":
            return "department", "*"
        ids = sorted({part.strip() for part in key.split(",") if part.strip()})
        if not ids:
            raise HTTPException(status_code=422, detail="Indique pelo menos um departamento ou scope_key='*'")
        found = set(db.execute(select(Department.id).where(
            Department.id.in_(ids), Department.deleted_at.is_(None),
        )).scalars().all())
        missing = [dep_id for dep_id in ids if dep_id not in found]
        if missing:
            raise HTTPException(status_code=422, detail=f"Departamento inexistente: {', '.join(missing)}")
        return "department", ",".join(ids)
    raise HTTPException(status_code=422, detail="Âmbito inválido")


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
    if payload.department_id is not None and db.get(Department, payload.department_id) is None:
        raise HTTPException(status_code=422, detail="Departamento inexistente")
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
    data = payload.model_dump(exclude_unset=True)
    if "email" in data and data["email"]:
        email = str(data["email"]).lower()
        other = db.execute(select(User).where(User.email == email, User.id != obj.id)).scalar_one_or_none()
        if other is not None:
            raise HTTPException(status_code=409, detail="E-mail já existe")
        data["email"] = email
    if "department_id" in data and data["department_id"] is not None:
        if db.get(Department, data["department_id"]) is None:
            raise HTTPException(status_code=422, detail="Departamento inexistente")
    removing_admin = obj.is_superadmin and (
        data.get("is_superadmin") is False or data.get("is_active") is False
    )
    if removing_admin:
        if obj.id == actor.id:
            raise HTTPException(status_code=409, detail="Não pode desactivar-se ou remover o próprio perfil de Administrador Principal")
        remaining = db.execute(select(func.count(User.id)).where(
            User.is_superadmin.is_(True), User.is_active.is_(True), User.id != obj.id,
        )).scalar_one()
        if remaining == 0:
            raise HTTPException(status_code=409, detail="O sistema deve manter pelo menos um Administrador Principal activo")
    before = model_to_dict(obj)
    for key, value in data.items():
        if key == "password" and value:
            setattr(obj, "password_hash", hash_password(value))
        elif key != "password":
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
    rows = db.execute(select(Permission).order_by(
        Permission.user_id, Permission.module, Permission.action,
        Permission.created_at.desc(), Permission.id.desc(),
    )).scalars()
    effective = []
    seen: set[tuple[str, str, str]] = set()
    for perm in rows:
        key = (perm.user_id, perm.module, perm.action)
        if key in seen:
            continue
        seen.add(key)
        effective.append(model_to_dict(perm))
    return effective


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
    scope, scope_key = _normalize_scope(db, payload.scope, payload.scope_key)
    # Uma permissão efetiva por (utilizador, módulo, ação): reatribuir o âmbito atualiza a linha
    # mais recente e consolida duplicados legados sem perder o registo de auditoria.
    rows = db.execute(select(Permission).where(
        Permission.user_id == payload.user_id,
        Permission.module == payload.module,
        Permission.action == payload.action,
    ).order_by(Permission.created_at.desc(), Permission.id.desc())).scalars().all()
    existing = rows[0] if rows else None
    before = model_to_dict(existing) if existing else None
    for duplicate in rows[1:]:
        db.delete(duplicate)
    if len(rows) > 1:
        db.flush()
    if existing is None:
        existing = Permission(
            user_id=payload.user_id, module=payload.module, action=payload.action,
            scope=scope, scope_key=scope_key, granted_by=actor.id,
        )
        db.add(existing)
    else:
        existing.scope = scope
        existing.scope_key = scope_key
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
    )
    objs = db.execute(stmt).scalars().all()
    if not objs:
        raise HTTPException(status_code=404, detail="Permissão não encontrada")
    before = model_to_dict(objs[0])
    for obj in objs:
        db.delete(obj)
    dev, ip = client_info(request)
    record_audit(db, actor=actor, action="permissions.revoke", module="permissions", entity_type="Permission",
                 entity_id=payload.user_id, before=before, device_id=dev, ip_address=ip)
    db.commit()
    return {"detail": "Permissão revogada"}
