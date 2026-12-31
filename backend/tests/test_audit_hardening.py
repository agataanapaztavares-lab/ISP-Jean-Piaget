"""Testes de regressão da auditoria completa: segredos, escopo, exports, storage e backups."""
from __future__ import annotations

import hashlib
import hmac
import inspect
import json
from datetime import timedelta
from io import BytesIO
from types import SimpleNamespace

from openpyxl import load_workbook

from app.backup import _dump_postgres, _pg_url
from app.export_utils import csv_safe
from app.personnel import luanda_today
from app.storage import S3PrivateStorage, _sigv4_key
from tests.conftest import auth


def _dep(client, token, code):
    r = client.post("/api/departments", headers=auth(token), json={"code": code, "name": f"Departamento {code}"})
    assert r.status_code == 201, r.text
    return r.json()


def _worker(client, token, dep, code, **extra):
    payload = {
        "employee_no": code, "full_name": f"Fictício {code}", "sex": "F",
        "department_id": dep["id"], **extra,
    }
    r = client.post("/api/workers", headers=auth(token), json=payload)
    assert r.status_code == 201, r.text
    return r.json()


def _login(client, username, password="SenhaFicticiaLonga2026!"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def test_auth_and_users_do_not_expose_secrets(client, admin_token, db_session):
    from app.models import AuditEvent

    h = auth(admin_token)
    me = client.get("/api/auth/me", headers=h)
    assert me.status_code == 200
    for secret in ("password_hash", "totp_secret"):
        assert secret not in me.json()["user"]

    login = client.post("/api/auth/login", json={"username": "admin_teste", "password": "SenhaFicticiaLonga2026!"})
    assert login.status_code == 200
    assert "password_hash" not in login.json()["user"]
    assert "totp_secret" not in login.json()["user"]
    h2 = auth(login.json()["access_token"])

    sessions = client.get("/api/auth/sessions", headers=h2)
    assert sessions.status_code == 200
    assert sessions.json()
    for s in sessions.json():
        assert "token_hash" not in s

    dep = _dep(client, admin_token, "HARD1")
    created = client.post("/api/users", headers=h, json={
        "username": "util_hard", "full_name": "Utilizador Hard", "email": "util.hard@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": dep["id"],
    })
    assert created.status_code == 201, created.text
    assert "password_hash" not in created.json()
    uid = created.json()["id"]

    users = client.get("/api/users", headers=h)
    assert users.status_code == 200
    assert all("password_hash" not in u and "totp_secret" not in u for u in users.json())

    upd = client.patch(f"/api/users/{uid}", headers=h, json={"full_name": "Utilizador Hard Actualizado"})
    assert upd.status_code == 200, upd.text
    assert "password_hash" not in upd.json()
    db_session.expire_all()
    ev = db_session.query(AuditEvent).filter(AuditEvent.action == "users.update").order_by(AuditEvent.seq.desc()).first()
    assert ev is not None
    assert "password_hash" not in (ev.before_json or "") and "password_hash" not in (ev.after_json or "")
    assert "totp_secret" not in (ev.before_json or "") and "totp_secret" not in (ev.after_json or "")


def test_main_does_not_log_bootstrap_token_and_spa_is_hardened(client):
    import app.main as main

    src = inspect.getsource(main.lifespan)
    assert '"Token de bootstrap: %s"' not in src
    assert client.get("/api/rota-inexistente").status_code == 404
    trav = client.get("/%2e%2e/%2e%2e/README.md")
    assert trav.status_code == 404
    assert "ISP_Piaget_RH" not in trav.text


def test_postgres_backup_url_conversion(monkeypatch):
    assert _pg_url("postgresql+psycopg://u:p@host/db") == "postgresql://u:p@host/db"
    assert _pg_url("postgresql+psycopg2://u:p@host/db") == "postgresql://u:p@host/db"
    calls = {}

    def fake_run(args, capture_output, check):
        calls["args"] = args
        return SimpleNamespace(stdout=b"SQL")

    monkeypatch.setattr("app.backup.subprocess.run", fake_run)
    assert _dump_postgres("postgresql+psycopg://u:p@host/db") == b"SQL"
    assert calls["args"][0] == "pg_dump"
    assert calls["args"][1:3] == ["--dbname", "postgresql://u:p@host/db"]


def test_s3_sigv4_signs_required_headers(monkeypatch):
    s3 = S3PrivateStorage("http://localhost:9000", "bucket", "us-east-1", "AKID", "SECRET", "documents")
    key = "documents/" + "a" * 64
    payload_hash = hashlib.sha256(b"conteudo").hexdigest()
    amz_date = "20261231T120000Z"
    headers = s3._signed_headers("PUT", key, payload_hash, amz_date)
    assert "SignedHeaders=host;x-amz-content-sha256;x-amz-date" in headers["Authorization"]
    assert headers["X-Amz-Date"] == amz_date
    assert headers["X-Amz-Content-Sha256"] == payload_hash

    canonical_headers = (
        f"host:localhost:9000\nx-amz-content-sha256:{payload_hash}\nx-amz-date:{amz_date}\n"
    )
    signed = "host;x-amz-content-sha256;x-amz-date"
    canonical_request = "\n".join(["PUT", f"/bucket/{key}", "", canonical_headers, signed, payload_hash])
    scope = f"{amz_date[:8]}/us-east-1/s3/aws4_request"
    sts = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical_request.encode()).hexdigest()])
    expected = hmac.new(_sigv4_key("SECRET", amz_date[:8], "us-east-1"), sts.encode(), hashlib.sha256).hexdigest()
    assert f"Signature={expected}" in headers["Authorization"]

    captured = {}

    class Resp:
        def raise_for_status(self):
            pass

    def fake_put(url, content, headers, timeout):
        captured.update(url=url, content=content, headers=headers)
        return Resp()

    monkeypatch.setattr("app.storage.httpx.put", fake_put)
    returned = s3.put("b" * 64, b"conteudo", "text/plain")
    assert returned == "documents/" + "b" * 64
    assert "Authorization" in captured["headers"]
    assert captured["headers"]["Content-Type"] == "text/plain"


def test_csv_and_xlsx_injection_neutralized(client, admin_token):
    assert csv_safe("=1+1") == "'=1+1"
    assert csv_safe("-2") == "'-2"
    assert csv_safe("texto normal") == "texto normal"
    dep = _dep(client, admin_token, "HARDCSV")
    _worker(client, admin_token, dep, "+CMD", full_name="=1+1")
    h = auth(admin_token)
    r = client.get("/api/reports/aggregate", headers=h, params={"format": "csv"})
    assert r.status_code == 200, r.text
    text = r.content.decode("utf-8-sig")
    assert "'=1+1" in text and ",=1+1" not in text
    assert "'+CMD" in text

    xlsx = client.get("/api/reports/aggregate", headers=h, params={"format": "xlsx"})
    assert xlsx.status_code == 200, xlsx.text
    wb = load_workbook(BytesIO(xlsx.content))
    ws = wb.active
    values = [str(cell.value) for row in ws.iter_rows() for cell in row if cell.value is not None]
    assert "'=1+1" in values
    assert all(cell.data_type != "f" for row in ws.iter_rows() for cell in row)

    exp = client.get("/api/workers/export", headers=h, params={"format": "csv"})
    assert exp.status_code == 200, exp.text
    etext = exp.content.decode("utf-8-sig")
    assert "'=1+1" in etext and "'+CMD" in etext


def test_superadmin_self_protection_and_department_validation(client, admin_token):
    h = auth(admin_token)
    admin_id = client.get("/api/auth/me", headers=h).json()["user"]["id"]
    assert client.patch(f"/api/users/{admin_id}", headers=h, json={"is_active": False}).status_code == 409
    assert client.patch(f"/api/users/{admin_id}", headers=h, json={"is_superadmin": False}).status_code == 409
    bad_dep = client.post("/api/users", headers=h, json={
        "username": "dep_invalido", "full_name": "Dep Inválido", "email": "dep.invalido@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": "dep-inexistente",
    })
    assert bad_dep.status_code == 422
    dep = _dep(client, admin_token, "HARDUSR")
    u = client.post("/api/users", headers=h, json={
        "username": "dep_valido", "full_name": "Dep Válido", "email": "dep.valido@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": dep["id"],
    }).json()
    assert client.patch(f"/api/users/{u['id']}", headers=h, json={"department_id": "dep-inexistente"}).status_code == 422


def test_transfer_and_generic_update_respect_department_scope(client, admin_token):
    h = auth(admin_token)
    d1 = _dep(client, admin_token, "SCOPE1")
    d2 = _dep(client, admin_token, "SCOPE2")
    d3 = _dep(client, admin_token, "SCOPE3")
    w2 = _worker(client, admin_token, d2, "SCOPE-W2")
    u = client.post("/api/users", headers=h, json={
        "username": "scope_user", "full_name": "Scope User", "email": "scope.user@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": d1["id"],
    }).json()
    for module, action in [("workers", "update"), ("sectors", "read"), ("sectors", "update")]:
        client.post("/api/permissions", headers=h, json={
            "user_id": u["id"], "module": module, "action": action,
            "scope": "department", "scope_key": d1["id"],
        })
    tok = _login(client, "scope_user")
    uh = auth(tok)
    assert client.patch(f"/api/workers/{w2['id']}/department", headers=uh,
                        params={"to_department_id": d3["id"]}).status_code == 403
    assert client.patch(f"/api/workers/{w2['id']}/department", headers=h,
                        params={"to_department_id": "dep-inexistente"}).status_code == 422
    ok = client.patch(f"/api/workers/{w2['id']}/department", headers=h,
                      params={"to_department_id": d3["id"], "reason": "Transferência válida"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["worker"]["department_id"] == d3["id"]

    sec = client.post("/api/sectors", headers=h, json={
        "code": "SCOPE-SEC", "name": "Sector Scope", "department_id": d1["id"],
    }).json()
    upd = client.patch(f"/api/sectors/{sec['id']}", headers=uh, json={"department_id": d2["id"]})
    assert upd.status_code == 403


def test_sync_scope_bank_field_and_report_masking(client, admin_token, db_session):
    h = auth(admin_token)
    d1 = _dep(client, admin_token, "SYH1")
    d2 = _dep(client, admin_token, "SYH2")
    w = _worker(client, admin_token, d1, "SYH-W1", id_number="BI-SYH-1", bank_iban="AO00 ANTIGO")
    u = client.post("/api/users", headers=h, json={
        "username": "synch_user", "full_name": "Sync Hard", "email": "synch.user@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": d1["id"],
    }).json()
    for module, action in [("workers", "read"), ("workers", "update")]:
        client.post("/api/permissions", headers=h, json={
            "user_id": u["id"], "module": module, "action": action,
            "scope": "department", "scope_key": d1["id"],
        })
    for action in ("read", "create"):
        client.post("/api/permissions", headers=h, json={
            "user_id": u["id"], "module": "sync", "action": action,
            "scope": "global", "scope_key": "*",
        })
    tok = _login(client, "synch_user")
    uh = auth(tok)
    moved = client.post("/api/sync/push", headers=uh, json={"events": [{
        "event_id": "syh-move-0001", "entity": "workers", "operation": "update",
        "entity_id": w["id"], "base_version": 1, "payload": {"department_id": d2["id"]},
    }]})
    assert moved.json()["results"][0]["status"] == "denied"

    # Sem workers:bank_update, campos bancários enviados pelo sync são removidos
    ub = client.post("/api/users", headers=h, json={
        "username": "synch_bank", "full_name": "Sync Bank", "email": "synch.bank@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": d1["id"],
    }).json()
    for module, action in [
        ("workers", "read"), ("workers", "update"), ("workers", "read_sensitive"), ("workers", "bank_read"),
    ]:
        client.post("/api/permissions", headers=h, json={
            "user_id": ub["id"], "module": module, "action": action,
            "scope": "department", "scope_key": d1["id"],
        })
    client.post("/api/permissions", headers=h, json={
        "user_id": ub["id"], "module": "sync", "action": "create",
        "scope": "global", "scope_key": "*",
    })
    tok_b = _login(client, "synch_bank")
    pushed = client.post("/api/sync/push", headers=auth(tok_b), json={"events": [{
        "event_id": "syh-bank-0002", "entity": "workers", "operation": "update",
        "entity_id": w["id"], "base_version": 1, "payload": {"bank_iban": "AO00 NOVO"},
    }]})
    assert pushed.json()["results"][0]["status"] == "applied"
    stored = client.get(f"/api/workers/{w['id']}", headers=h).json()
    assert stored["bank_iban"] == "AO00 ANTIGO"

    # Relatório individual mascara notas de horário e motivo/contacto de férias sem read_sensitive
    today = luanda_today()
    assert client.post("/api/schedules", headers=h, json={
        "worker_id": w["id"], "weekday": "segunda", "start_time": "08:00", "end_time": "16:00",
        "effective_from": today.isoformat(), "notes": "SEGREDO_HORARIO", "change_reason": "SEGREDO_MUDANCA",
    }).status_code == 201
    start = today + timedelta(days=40)
    assert client.post("/api/leave/requests", headers=h, json={
        "worker_id": w["id"], "reference_year": today.year, "kind": "vacation",
        "start_date": start.isoformat(), "end_date": (start + timedelta(days=4)).isoformat(),
        "reason": "SEGREDO_FERIAS", "contact_during_leave": "SEGREDO_CONTACTO",
    }).status_code == 201
    ur = client.post("/api/users", headers=h, json={
        "username": "report_user", "full_name": "Report User", "email": "report.user@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": d1["id"],
    }).json()
    for module, action in [("workers", "read"), ("reports", "read")]:
        client.post("/api/permissions", headers=h, json={
            "user_id": ur["id"], "module": module, "action": action, "scope": "global",
        })
    tok_r = _login(client, "report_user")
    rep = client.get(f"/api/workers/{w['id']}/report", headers=auth(tok_r))
    assert rep.status_code == 200, rep.text
    body = rep.json()
    assert body["schedules_and_leave"]["schedules"][0]["notes"] is None
    assert body["schedules_and_leave"]["schedules"][0]["change_reason"] is None
    lr = body["schedules_and_leave"]["leave_requests"][0]
    assert lr["reason"] is None and lr["contact_during_leave"] is None


def test_upload_magic_bytes_and_photo_validation(client, admin_token):
    h = auth(admin_token)
    dep = _dep(client, admin_token, "HARDDOC")
    w = _worker(client, admin_token, dep, "HARDDOC-1")
    bad = client.post("/api/documents/upload", headers=h,
                      data={"worker_id": w["id"], "doc_type": "BI"},
                      files={"file": ("falso.pdf", b"nao e um pdf", "application/pdf")})
    assert bad.status_code == 415
    png = b"\x89PNG\r\n\x1a\nFICTICIO"
    ok = client.post("/api/documents/upload", headers=h,
                     data={"worker_id": w["id"], "doc_type": "Fotografia"},
                     files={"file": ("foto.png", png, "image/png")})
    assert ok.status_code == 201, ok.text
    asset = ok.json()["asset"]
    assert client.get(f"/api/documents/{asset['id']}", headers=h).content == png
    bad_photo = client.post(f"/api/workers/{w['id']}/photo", headers=h,
                            files={"file": ("falsa.jpg", b"nao e jpeg", "image/jpeg")})
    assert bad_photo.status_code == 415
    good_photo = client.post(f"/api/workers/{w['id']}/photo", headers=h,
                             files={"file": ("foto.png", png, "image/png")})
    assert good_photo.status_code == 201, good_photo.text


def test_leave_reference_year_and_schedule_validation(client, admin_token):
    h = auth(admin_token)
    dep = _dep(client, admin_token, "HARDTIME")
    w = _worker(client, admin_token, dep, "HARDTIME-1")
    today = luanda_today()
    bad_year = client.post("/api/leave/requests", headers=h, json={
        "worker_id": w["id"], "reference_year": 2021, "kind": "vacation",
        "start_date": (today + timedelta(days=1)).isoformat(),
        "end_date": (today + timedelta(days=1)).isoformat(),
    })
    assert bad_year.status_code == 422
    assert "Ano de referência" in bad_year.text
    assert client.post("/api/schedules", headers=h, json={
        "worker_id": w["id"], "weekday": "feira", "start_time": "08:00", "end_time": "09:00",
        "effective_from": today.isoformat(),
    }).status_code == 422
    assert client.post("/api/schedules", headers=h, json={
        "worker_id": w["id"], "weekday": "segunda", "start_time": "25:00", "end_time": "26:00",
        "effective_from": today.isoformat(),
    }).status_code == 422
    assert client.post("/api/schedules", headers=h, json={
        "worker_id": w["id"], "weekday": "segunda", "start_time": "08:00", "end_time": "09:00",
        "effective_from": today.isoformat(),
    }).status_code == 201
