"""rbac_permissao_unica_por_modulo_acao

Consolida duplicados legados de permissões (mantendo a atribuição mais recente)
e garante uma única permissão efetiva por (user_id, module, action).

Revision ID: b7c4e2a91f30
Revises: e175532bd47d
Create Date: 2026-12-31 17:00:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "b7c4e2a91f30"
down_revision = "e175532bd47d"
branch_labels = None
depends_on = None


def _deduplicate_permissions() -> None:
    bind = op.get_bind()
    rows = bind.execute(sa.text(
        "SELECT id, user_id, module, action FROM permissions "
        "ORDER BY user_id, module, action, created_at DESC, id DESC"
    )).mappings().all()
    seen: set[tuple[str, str, str]] = set()
    for row in rows:
        key = (row["user_id"], row["module"], row["action"])
        if key in seen:
            # Duplicado legado: remove apenas a permissão redundante, preservando a mais recente.
            bind.execute(sa.text("DELETE FROM permissions WHERE id = :id"), {"id": row["id"]})
        else:
            seen.add(key)


def upgrade() -> None:
    _deduplicate_permissions()
    with op.batch_alter_table("permissions") as batch_op:
        batch_op.drop_constraint("uq_permission", type_="unique")
        batch_op.create_unique_constraint("uq_permission", ["user_id", "module", "action"])


def downgrade() -> None:
    with op.batch_alter_table("permissions") as batch_op:
        batch_op.drop_constraint("uq_permission", type_="unique")
        batch_op.create_unique_constraint("uq_permission", ["user_id", "module", "action", "scope_key"])
