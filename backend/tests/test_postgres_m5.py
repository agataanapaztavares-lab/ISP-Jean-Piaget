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
