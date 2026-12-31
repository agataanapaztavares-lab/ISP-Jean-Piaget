"""Testes reais de PostgreSQL (activados com ISP_RH_TEST_PG_URL)."""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

pytestmark = pytest.mark.skipif(not os.environ.get("ISP_RH_TEST_PG_URL"), reason="Requer ISP_RH_TEST_PG_URL")

PG_URL = os.environ.get("ISP_RH_TEST_PG_URL")


@pytest.fixture()
def pg_client(monkeypatch):
    from app.database import get_db
    from app.main import app
    from app.routers import auth as auth_router

    monkeypatch.setattr(auth_router, "get_or_create_bootstrap_token", lambda: "pg-bootstrap-token")
    monkeypatch.setattr(auth_router, "rotate_bootstrap_token", lambda: "pg-rotated")

    engine = create_engine(PG_URL, pool_size=10, max_overflow=10, future=True)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    def override():
        with Session() as s:
            yield s

    app.dependency_overrides[get_db] = override
    yield TestClient(app), engine, Session
    app.dependency_overrides.clear()
    with engine.connect() as conn:
        conn.execute(text("TRUNCATE TABLE sync_events, audit_events, leave_requests, leave_balances, work_schedules, "
                          "pedagogical_records, teaching_assignments, worker_documents, worker_movements, "
                          "contracts, academic_qualifications, professional_trainings, report_deliveries, "
                          "workers, sectors, courses, curricular_units, categories, departments, "
                          "permissions, user_sessions, platform_licenses, users RESTART IDENTITY CASCADE"))
        conn.commit()
    engine.dispose()


def test_postgres_schema_indexes_constraints_and_workflows(pg_client):
    from app.models import AuditEvent, Department, User, Worker
    from app.audit import verify_audit_chain
    client, engine, Session = pg_client
    with engine.connect() as conn:
        tables = conn.execute(text("SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")).scalar()
        indexes = conn.execute(text("SELECT count(*) FROM pg_indexes WHERE schemaname='public'")).scalar()
        assert tables == 25 and indexes >= 30
        assert conn.execute(text("SELECT current_setting('TimeZone')")).scalar() is not None

    b = client.post("/api/auth/bootstrap", json={
        "bootstrap_token": "pg-bootstrap-token", "username": "pg_admin", "full_name": "Admin PG",
        "email": "pg.admin@isp-demo.org", "password": "SenhaFicticiaLonga2026!",
    })
    assert b.status_code == 201, b.text
    h = {"Authorization": f"Bearer {b.json()['access_token']}"}
    dep = client.post("/api/departments", headers=h, json={"code": "PG1", "name": "Departamento PG"}).json()
    w = client.post("/api/workers", headers=h, json={
        "employee_no": "PG-0001", "full_name": "Fictício PG", "sex": "M",
        "department_id": dep["id"], "id_number": "PG-BI-0001",
    })
    assert w.status_code == 201, w.text
    # Restrição UNIQUE de BI e número interno no PostgreSQL
    dup = client.post("/api/workers", headers=h, json={
        "employee_no": "PG-0002", "full_name": "Fictício PG 2", "sex": "F",
        "department_id": dep["id"], "id_number": "PG-BI-0001",
    })
    assert dup.status_code == 409

    with Session() as db:
        assert verify_audit_chain(db)[0] is True

    # Contrato, horário e pedido de férias no PostgreSQL
    assert client.post("/api/contracts", headers=h, json={
        "worker_id": w.json()["id"], "modality": "full_time", "start_date": "2026-01-01",
        "remuneration": 100000.25,
    }).status_code == 201
    assert client.post("/api/schedules", headers=h, json={
        "worker_id": w.json()["id"], "weekday": "segunda", "start_time": "08:00", "end_time": "16:00",
        "effective_from": "2026-01-01",
    }).status_code == 201
    assert client.get("/api/dashboard", headers=h).status_code == 200
    assert client.get("/api/reports/aggregate?format=xlsx", headers=h).content[:2] == b"PK"


def test_postgres_concurrent_unique_constraints(pg_client):
    from app.models import Department, Worker, new_uuid, utcnow
    client, engine, Session = pg_client
    b = client.post("/api/auth/bootstrap", json={
        "bootstrap_token": "pg-bootstrap-token", "username": "pg_admin2", "full_name": "Admin PG 2",
        "email": "pg.admin2@isp-demo.org", "password": "SenhaFicticiaLonga2026!",
    })
    h = {"Authorization": f"Bearer {b.json()['access_token']}"}
    dep = client.post("/api/departments", headers=h, json={"code": "PG2", "name": "Departamento PG2"}).json()

    def insert(emp_no: str):
        with Session() as db:
            try:
                db.add(Worker(id=new_uuid(), employee_no=emp_no, full_name="Concorrente", sex="M",
                              department_id=dep["id"], created_at=utcnow(), updated_at=utcnow()))
                db.commit()
                return "ok"
            except IntegrityError:
                db.rollback()
                return "conflict"

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(insert, ["PG-CONC", "PG-CONC", "PG-CONC", "PG-CONC"]))
    assert results.count("ok") == 1 and results.count("conflict") == 3


def test_postgres_rbac_scopes_sessions_revocation_and_persistence(pg_client):
    """RBAC real em PostgreSQL: âmbitos, login/logout/refresh, revogação e persistência."""
    client, engine, Session = pg_client
    b = client.post("/api/auth/bootstrap", json={
        "bootstrap_token": "pg-bootstrap-token", "username": "pg_rbac_admin", "full_name": "Admin RBAC PG",
        "email": "pg.rbac.admin@isp-demo.org", "password": "SenhaFicticiaLonga2026!",
    })
    assert b.status_code == 201, b.text
    admin = b.json()["access_token"]
    h = {"Authorization": f"Bearer {admin}"}

    d1 = client.post("/api/departments", headers=h, json={"code": "PRB1", "name": "RBAC PG 1"}).json()
    d2 = client.post("/api/departments", headers=h, json={"code": "PRB2", "name": "RBAC PG 2"}).json()
    for code, dep in (("PRBW1", d1), ("PRBW2", d2)):
        r = client.post("/api/workers", headers=h, json={
            "employee_no": code, "full_name": f"Fictício {code}", "sex": "M",
            "department_id": dep["id"], "id_number": f"BI-{code}",
        })
        assert r.status_code == 201, r.text

    def create_user(username: str, department_id=None):
        r = client.post("/api/users", headers=h, json={
            "username": username, "full_name": f"Utilizador {username}",
            "email": f"{username}@isp-demo.org", "password": "SenhaFicticiaLonga2026!",
            "department_id": department_id,
        })
        assert r.status_code == 201, r.text
        return r.json()

    def grant(user_id, action, scope, key):
        r = client.post("/api/permissions", headers=h, json={
            "user_id": user_id, "module": "workers", "action": action,
            "scope": scope, "scope_key": key,
        })
        assert r.status_code == 201, r.text
        return r.json()

    def login(username):
        r = client.post("/api/auth/login", json={"username": username, "password": "SenhaFicticiaLonga2026!"})
        assert r.status_code == 200, r.text
        return r.json()

    # 1) Utilizador sem departamento com acesso global: vê os dois departamentos.
    u_global = create_user("pg_global")
    g_global = grant(u_global["id"], "read", "global", "*")
    t_global = login("pg_global")
    me_g = client.get("/api/auth/me", headers={"Authorization": f"Bearer {t_global['access_token']}"})
    assert me_g.status_code == 200
    assert any(p["id"] == g_global["id"] and p["scope"] == "global" for p in me_g.json()["permissions"])
    rows_g = client.get("/api/workers", headers={"Authorization": f"Bearer {t_global['access_token']}"}).json()
    assert sorted(w["employee_no"] for w in rows_g) == ["PRBW1", "PRBW2"]

    # 2) Departamento específico: restringe ao departamento indicado.
    u_spec = create_user("pg_spec", department_id=d2["id"])
    grant(u_spec["id"], "read", "department", d1["id"])
    t_spec = login("pg_spec")
    rows_s = client.get("/api/workers", headers={"Authorization": f"Bearer {t_spec['access_token']}"})
    assert rows_s.status_code == 200
    assert [w["employee_no"] for w in rows_s.json()] == ["PRBW1"]

    # 3) department + "*" = todos os departamentos.
    u_all = create_user("pg_all")
    grant(u_all["id"], "read", "department", "*")
    t_all = login("pg_all")
    rows_all = client.get("/api/workers", headers={"Authorization": f"Bearer {t_all['access_token']}"}).json()
    assert sorted(w["employee_no"] for w in rows_all) == ["PRBW1", "PRBW2"]

    # 4) Refresh do token mantém permissões e acesso real.
    rf = client.post("/api/auth/refresh", json={"refresh_token": t_global["refresh_token"]})
    assert rf.status_code == 200, rf.text
    refreshed = rf.json()
    me_r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {refreshed['access_token']}"})
    assert me_r.status_code == 200 and any(p["id"] == g_global["id"] for p in me_r.json()["permissions"])
    assert client.get("/api/workers", headers={"Authorization": f"Bearer {refreshed['access_token']}"}).status_code == 200

    # 5) Logout + novo login preserva permissões.
    out = client.post("/api/auth/logout", json={"refresh_token": refreshed["refresh_token"]})
    assert out.status_code == 200, out.text
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {refreshed['access_token']}"}).status_code == 401
    t_relogin = login("pg_global")
    assert any(
        p["id"] == g_global["id"]
        for p in client.get("/api/auth/me", headers={"Authorization": f"Bearer {t_relogin['access_token']}"}).json()["permissions"]
    )
    assert client.get("/api/workers", headers={"Authorization": f"Bearer {t_relogin['access_token']}"}).status_code == 200

    # 6) Revogação durante sessão ativa é aplicada imediatamente no backend.
    rev = client.request("DELETE", "/api/permissions", headers=h, json={
        "user_id": u_global["id"], "module": "workers", "action": "read", "scope_key": "*",
    })
    assert rev.status_code == 200, rev.text
    assert client.get("/api/workers", headers={"Authorization": f"Bearer {t_relogin['access_token']}"}).status_code == 403
    t_after = login("pg_global")
    assert client.get("/api/workers", headers={"Authorization": f"Bearer {t_after['access_token']}"}).status_code == 403

    # 7) Persistência PostgreSQL confirmada diretamente na tabela.
    with Session() as db:
        from app.models import Permission
        from sqlalchemy import select
        row = db.execute(select(Permission).where(
            Permission.user_id == u_spec["id"], Permission.module == "workers", Permission.action == "read",
        )).scalar_one()
        assert row.scope == "department" and row.scope_key == d1["id"]
        assert db.query(Permission).filter(Permission.user_id == u_global["id"]).count() == 0

        # A restrição única (user_id, module, action) impede duplicados mesmo com scope_key diferente.
        from app.models import new_uuid
        db.add(Permission(
            id=new_uuid(), user_id=u_spec["id"], module="workers", action="read",
            scope="global", scope_key="*",
        ))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


def test_postgres_concurrent_sync_events_cursor(pg_client):
    client, engine, Session = pg_client
    b = client.post("/api/auth/bootstrap", json={
        "bootstrap_token": "pg-bootstrap-token", "username": "pg_sync", "full_name": "Sync PG",
        "email": "pg.sync@isp-demo.org", "password": "SenhaFicticiaLonga2026!",
    })
    h = {"Authorization": f"Bearer {b.json()['access_token']}"}
    dep = client.post("/api/departments", headers=h, json={"code": "PGS", "name": "Sync PG"}).json()

    def push(i: int):
        r = client.post("/api/sync/push", headers=h, json={"events": [{
            "event_id": f"pg-concurrent-evt-{i:04d}", "entity": "sectors", "operation": "create",
            "payload": {"code": f"PGS-{i}", "name": f"Sector {i}", "department_id": dep["id"]},
        }]})
        return r.status_code, r.json()

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(push, range(6)))
    assert all(code == 200 for code, _ in results), results
    assert all(body["results"][0]["status"] == "applied" for _, body in results), results
    with Session() as db:
        from app.models import SyncEvent
        seqs = [r[0] for r in db.execute(select(SyncEvent.cursor_seq)).all()]
        assert len(seqs) == 6 and len(set(seqs)) == 6
