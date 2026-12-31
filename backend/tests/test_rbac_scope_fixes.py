"""Regressão RBAC: âmbitos globais/departamentais, sessões, revogação e duplicados legados."""
from __future__ import annotations

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.deps import allowed_department_ids, get_user_permission
from tests.conftest import auth


def _dep(client, token, code, name):
    r = client.post("/api/departments", headers=auth(token), json={"code": code, "name": name})
    assert r.status_code == 201, r.text
    return r.json()


def _worker(client, token, code, dep, name=None):
    r = client.post("/api/workers", headers=auth(token), json={
        "employee_no": code, "full_name": name or f"Fictício {code}", "sex": "M",
        "department_id": dep["id"], "id_number": f"BI-{code}",
    })
    assert r.status_code == 201, r.text
    return r.json()


def _user(client, token, username, *, department_id=None, email=None):
    r = client.post("/api/users", headers=auth(token), json={
        "username": username, "full_name": f"Utilizador {username}",
        "email": email or f"{username}@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": department_id,
    })
    assert r.status_code == 201, r.text
    return r.json()


def _grant(client, token, user_id, module, action, scope, scope_key):
    r = client.post("/api/permissions", headers=auth(token), json={
        "user_id": user_id, "module": module, "action": action,
        "scope": scope, "scope_key": scope_key,
    })
    assert r.status_code == 201, r.text
    return r.json()


def _login(client, username):
    r = client.post("/api/auth/login", json={"username": username, "password": "SenhaFicticiaLonga2026!"})
    assert r.status_code == 200, r.text
    return r.json()


def test_user_without_department_global_scope_accesses_all_departments(client, admin_token):
    d1 = _dep(client, admin_token, "G1", "Departamento Global 1")
    d2 = _dep(client, admin_token, "G2", "Departamento Global 2")
    w1 = _worker(client, admin_token, "GW1", d1)
    w2 = _worker(client, admin_token, "GW2", d2)
    u = _user(client, admin_token, "global_sem_dep")
    assert u["department_id"] is None
    _grant(client, admin_token, u["id"], "workers", "read", "global", "*")

    tokens = _login(client, "global_sem_dep")
    me = client.get("/api/auth/me", headers=auth(tokens["access_token"]))
    assert me.status_code == 200
    perms = [p for p in me.json()["permissions"] if p["module"] == "workers" and p["action"] == "read"]
    assert len(perms) == 1 and perms[0]["scope"] == "global" and perms[0]["scope_key"] == "*"

    rows = client.get("/api/workers", headers=auth(tokens["access_token"]))
    assert rows.status_code == 200, rows.text
    assert sorted(w["employee_no"] for w in rows.json()) == ["GW1", "GW2"]
    assert client.get(f"/api/workers/{w1['id']}", headers=auth(tokens["access_token"])).status_code == 200
    assert client.get(f"/api/workers/{w2['id']}", headers=auth(tokens["access_token"])).status_code == 200


def test_department_specific_scope_limits_to_selected_departments(client, admin_token):
    d1 = _dep(client, admin_token, "S1", "Departamento Específico 1")
    d2 = _dep(client, admin_token, "S2", "Departamento Específico 2")
    _worker(client, admin_token, "SW1", d1)
    w2 = _worker(client, admin_token, "SW2", d2)
    # Utilizador pertence a D2, mas a permissão é apenas para D1: o seu próprio departamento não é acrescentado.
    u = _user(client, admin_token, "especifico", department_id=d2["id"])
    _grant(client, admin_token, u["id"], "workers", "read", "department", d1["id"])
    _grant(client, admin_token, u["id"], "workers", "create", "department", d1["id"])
    tokens = _login(client, "especifico")

    rows = client.get("/api/workers", headers=auth(tokens["access_token"]))
    assert rows.status_code == 200
    assert [w["employee_no"] for w in rows.json()] == ["SW1"]
    assert client.get(f"/api/workers/{w2['id']}", headers=auth(tokens["access_token"])).status_code == 403

    allowed = client.post("/api/workers", headers=auth(tokens["access_token"]), json={
        "employee_no": "SW3", "full_name": "Fictício SW3", "sex": "F",
        "department_id": d1["id"],
    })
    assert allowed.status_code == 201, allowed.text
    denied = client.post("/api/workers", headers=auth(tokens["access_token"]), json={
        "employee_no": "SW4", "full_name": "Fictício SW4", "sex": "F",
        "department_id": d2["id"],
    })
    assert denied.status_code == 403


def test_department_star_scope_means_all_departments(client, admin_token):
    d1 = _dep(client, admin_token, "A1", "Departamento Todos 1")
    d2 = _dep(client, admin_token, "A2", "Departamento Todos 2")
    _worker(client, admin_token, "AW1", d1)
    _worker(client, admin_token, "AW2", d2)
    # Sem departamento associado, department/* continua a significar todos os departamentos (decisão funcional).
    u = _user(client, admin_token, "todos_dep")
    _grant(client, admin_token, u["id"], "workers", "read", "department", "*")
    tokens = _login(client, "todos_dep")
    rows = client.get("/api/workers", headers=auth(tokens["access_token"]))
    assert rows.status_code == 200, rows.text
    assert sorted(w["employee_no"] for w in rows.json()) == ["AW1", "AW2"]

    # Utilizador com departamento próprio também vê todos os departamentos com department/*.
    u2 = _user(client, admin_token, "todos_dep2", department_id=d1["id"])
    _grant(client, admin_token, u2["id"], "workers", "read", "department", "*")
    tok2 = _login(client, "todos_dep2")["access_token"]
    rows2 = client.get("/api/workers", headers=auth(tok2))
    assert sorted(w["employee_no"] for w in rows2.json()) == ["AW1", "AW2"]


def test_self_scope_limits_to_own_department(client, admin_token):
    d1 = _dep(client, admin_token, "P1", "Departamento Próprio 1")
    d2 = _dep(client, admin_token, "P2", "Departamento Próprio 2")
    _worker(client, admin_token, "PW1", d1)
    _worker(client, admin_token, "PW2", d2)
    u = _user(client, admin_token, "proprio", department_id=d1["id"])
    _grant(client, admin_token, u["id"], "workers", "read", "self", "*")
    tok = _login(client, "proprio")["access_token"]
    rows = client.get("/api/workers", headers=auth(tok))
    assert [w["employee_no"] for w in rows.json()] == ["PW1"]
    # Sem departamento, self não concede acesso.
    u2 = _user(client, admin_token, "proprio_sem_dep")
    _grant(client, admin_token, u2["id"], "workers", "read", "self", "*")
    tok2 = _login(client, "proprio_sem_dep")["access_token"]
    assert client.get("/api/workers", headers=auth(tok2)).json() == []


def test_login_logout_refresh_relogin_keep_persisted_permissions(client, admin_token):
    d1 = _dep(client, admin_token, "L1", "Departamento Login")
    _worker(client, admin_token, "LW1", d1)
    u = _user(client, admin_token, "login_rbac")
    _grant(client, admin_token, u["id"], "workers", "read", "global", "*")
    assert client.post("/api/auth/logout", headers=auth(admin_token), json={}).status_code == 200
    assert client.get("/api/auth/me", headers=auth(admin_token)).status_code == 401

    tokens = _login(client, "login_rbac")
    assert client.get("/api/auth/me", headers=auth(tokens["access_token"])).json()["permissions"]
    assert client.get("/api/workers", headers=auth(tokens["access_token"])).status_code == 200

    rf = client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert rf.status_code == 200, rf.text
    refreshed = rf.json()
    assert client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401
    me2 = client.get("/api/auth/me", headers=auth(refreshed["access_token"]))
    assert me2.status_code == 200 and len(me2.json()["permissions"]) == 1
    assert client.get("/api/workers", headers=auth(refreshed["access_token"])).status_code == 200

    assert client.post("/api/auth/logout", json={"refresh_token": refreshed["refresh_token"]}).status_code == 200
    assert client.get("/api/auth/me", headers=auth(refreshed["access_token"])).status_code == 401
    tokens3 = _login(client, "login_rbac")
    me3 = client.get("/api/auth/me", headers=auth(tokens3["access_token"]))
    assert me3.status_code == 200 and len(me3.json()["permissions"]) == 1
    assert client.get("/api/workers", headers=auth(tokens3["access_token"])).status_code == 200


def test_revocation_during_active_session_is_enforced_immediately(client, admin_token):
    d1 = _dep(client, admin_token, "R1", "Departamento Revogação")
    _worker(client, admin_token, "RW1", d1)
    u = _user(client, admin_token, "revogado")
    _grant(client, admin_token, u["id"], "workers", "read", "global", "*")
    _grant(client, admin_token, u["id"], "workers", "export", "global", "*")
    tok = _login(client, "revogado")["access_token"]
    assert client.get("/api/workers", headers=auth(tok)).status_code == 200

    revoke = client.request("DELETE", "/api/permissions", headers=auth(admin_token), json={
        "user_id": u["id"], "module": "workers", "action": "read", "scope_key": "*",
    })
    assert revoke.status_code == 200, revoke.text
    # O mesmo access token deixa de poder ler imediatamente (o backend consulta a BD em cada pedido).
    assert client.get("/api/workers", headers=auth(tok)).status_code == 403
    me = client.get("/api/auth/me", headers=auth(tok)).json()
    assert not any(p["module"] == "workers" and p["action"] == "read" for p in me["permissions"])
    assert any(p["module"] == "workers" and p["action"] == "export" for p in me["permissions"])
    tok2 = _login(client, "revogado")["access_token"]
    assert client.get("/api/workers", headers=auth(tok2)).status_code == 403


def test_permission_assignment_requires_explicit_scope_and_valid_key(client, admin_token):
    d1 = _dep(client, admin_token, "V1", "Departamento Validação")
    u = _user(client, admin_token, "validacao")
    payload = {"user_id": u["id"], "module": "workers", "action": "read"}

    # Sem scope/scope_key explícitos não há concessão implícita.
    assert client.post("/api/permissions", headers=auth(admin_token), json=payload).status_code == 422
    assert client.post("/api/permissions", headers=auth(admin_token), json={
        **payload, "scope": "department",
    }).status_code == 422
    assert client.post("/api/permissions", headers=auth(admin_token), json={
        **payload, "scope": "global", "scope_key": d1["id"],
    }).status_code == 422
    assert client.post("/api/permissions", headers=auth(admin_token), json={
        **payload, "scope": "department", "scope_key": "dep-inexistente",
    }).status_code == 422
    assert client.post("/api/permissions", headers=auth(admin_token), json={
        **payload, "scope": "department", "scope_key": "",
    }).status_code == 422
    assert client.get("/api/permissions", headers=auth(admin_token)).json() == []

    # Chaves múltiplas são normalizadas e ordenadas.
    g = _grant(client, admin_token, u["id"], "workers", "read", "department", f"{d1['id']},{d1['id']}")
    assert g["scope_key"] == d1["id"]
    # Reatribuição explícita para department/* é aceite.
    g2 = _grant(client, admin_token, u["id"], "workers", "read", "department", "*")
    assert g2["id"] == g["id"] and g2["scope_key"] == "*"


def test_legacy_duplicate_effective_permission_selection(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}", future=True)
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE permissions (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL,
                module VARCHAR(60) NOT NULL,
                action VARCHAR(30) NOT NULL,
                scope VARCHAR(20) NOT NULL,
                scope_key VARCHAR(80) NOT NULL,
                granted_by VARCHAR(36),
                created_at DATETIME NOT NULL
            )
        """))
        conn.execute(text("""
            INSERT INTO permissions (id, user_id, module, action, scope, scope_key, granted_by, created_at) VALUES
            ('old', 'u1', 'workers', 'read', 'department', 'dep-old', NULL, '2026-01-01 10:00:00'),
            ('new', 'u1', 'workers', 'read', 'global', '*', NULL, '2026-01-02 10:00:00')
        """))
    Session = sessionmaker(bind=engine, future=True)
    with Session() as db:
        class LegacyUser:
            id = "u1"
            is_superadmin = False
            department_id = "dep-own"

        user = LegacyUser()
        effective = get_user_permission(db, user, "workers", "read")
        assert effective is not None
        assert effective.id == "new"
        assert allowed_department_ids(db, user, effective) is None


def test_grant_consolidates_legacy_duplicate_rows(client, admin_token, db_engine):
    d1 = _dep(client, admin_token, "C1", "Departamento Consolidação")
    d2 = _dep(client, admin_token, "C2", "Departamento Consolidação 2")
    u = _user(client, admin_token, "consolidar")
    # Simula uma tabela legada (restrição antiga incluía scope_key e permitia duplicados por módulo/ação).
    with db_engine.begin() as conn:
        conn.execute(text("DROP TABLE permissions"))
        conn.execute(text("""
            CREATE TABLE permissions (
                id VARCHAR(36) PRIMARY KEY,
                user_id VARCHAR(36) NOT NULL,
                module VARCHAR(60) NOT NULL,
                action VARCHAR(30) NOT NULL,
                scope VARCHAR(20) NOT NULL,
                scope_key VARCHAR(80) NOT NULL,
                granted_by VARCHAR(36),
                created_at DATETIME NOT NULL,
                CONSTRAINT uq_permission UNIQUE (user_id, module, action, scope_key)
            )
        """))
        conn.execute(text("""
            INSERT INTO permissions (id, user_id, module, action, scope, scope_key, granted_by, created_at)
            VALUES
            ('dup-old', :uid, 'workers', 'read', 'department', :d1, NULL, '2026-01-01 10:00:00'),
            ('dup-new', :uid, 'workers', 'read', 'global', '*', NULL, '2026-01-02 10:00:00')
        """), {"uid": u["id"], "d1": d1["id"]})

    updated = _grant(client, admin_token, u["id"], "workers", "read", "department", d2["id"])
    assert updated["id"] == "dup-new"
    assert updated["scope"] == "department" and updated["scope_key"] == d2["id"]
    rows = client.get("/api/permissions", headers=auth(admin_token)).json()
    assert [(p["id"], p["scope_key"]) for p in rows if p["user_id"] == u["id"]] == [("dup-new", d2["id"])]
    with db_engine.connect() as conn:
        count = conn.execute(text(
            "SELECT count(*) FROM permissions WHERE user_id = :uid AND module = 'workers' AND action = 'read'"
        ), {"uid": u["id"]}).scalar()
    assert count == 1
    tok = _login(client, "consolidar")["access_token"]
    me = client.get("/api/auth/me", headers=auth(tok)).json()
    assert [(p["id"], p["scope_key"]) for p in me["permissions"]] == [("dup-new", d2["id"])]
    assert client.get("/api/workers", headers=auth(tok)).status_code == 200
