"""Testes reais da Missão 4: MFA, sessões, horários/férias, agregação e backups cifrados."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pyotp
import pytest

from tests.conftest import auth
from app.backup import create_backup, restore_backup, verify_backup
from app.personnel import luanda_today


def _dep_worker(client, token):
    dep = client.post("/api/departments", headers=auth(token), json={"code": "M4", "name": "Departamento M4"}).json()
    w = client.post("/api/workers", headers=auth(token), json={
        "employee_no": "M4-0001", "full_name": "Fictício M4", "sex": "F",
        "department_id": dep["id"], "bank_iban": "AO00 M4 FICTICIO",
    }).json()
    return dep, w


def test_mfa_setup_enable_challenge_disable_and_session_revocation(client, admin_token):
    h = auth(admin_token)
    setup = client.post("/api/auth/mfa/setup", headers=h, json={"password": "SenhaFicticiaLonga2026!"})
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    assert setup.json()["provisioning_uri"].startswith("otpauth://totp/")
    totp = pyotp.TOTP(secret)
    assert client.post("/api/auth/mfa/enable", headers=h, json={"code": "000000"}).status_code == 400
    assert client.post("/api/auth/mfa/enable", headers=h, json={"code": totp.now()}).status_code == 200
    assert client.get("/api/auth/me", headers=h).json()["user"]["mfa_enabled"] is True

    # Login exige MFA e não emite access_token antes da verificação
    login = client.post("/api/auth/login", json={"username": "admin_teste", "password": "SenhaFicticiaLonga2026!"})
    assert login.status_code == 200 and login.json()["mfa_required"] is True
    ticket = login.json()["mfa_ticket"]
    assert client.post("/api/auth/mfa/verify", json={"mfa_ticket": ticket, "code": "000000"}).status_code == 401
    verified = client.post("/api/auth/mfa/verify", json={"mfa_ticket": ticket, "code": totp.now(), "device_id": "android-mfa"})
    assert verified.status_code == 200 and verified.json()["access_token"]
    h2 = auth(verified.json()["access_token"])
    assert client.get("/api/auth/me", headers=h2).status_code == 200
    # Revogar a sessão criada invalida o token imediatamente
    sessions = client.get("/api/auth/sessions", headers=h2).json()
    current = next(s for s in sessions if s["device_id"] == "android-mfa")
    assert client.delete(f"/api/auth/sessions/{current['id']}", headers=h2).status_code == 200
    assert client.get("/api/auth/me", headers=h2).status_code == 401

    assert client.post("/api/auth/mfa/disable", headers=h, json={
        "password": "errada", "code": totp.now()}).status_code == 403
    assert client.post("/api/auth/mfa/disable", headers=h, json={
        "password": "SenhaFicticiaLonga2026!", "code": totp.now()}).status_code == 200
    assert client.get("/api/auth/me", headers=h).json()["user"]["mfa_enabled"] is False


def test_schedules_history_and_leave_approval_workflow(client, admin_token):
    h = auth(admin_token)
    dep, w = _dep_worker(client, admin_token)
    today = luanda_today()

    # Horários: criação e alteração preservando histórico
    s1 = client.post("/api/schedules", headers=h, json={
        "worker_id": w["id"], "weekday": "segunda", "start_time": "08:00", "end_time": "16:00",
        "break_minutes": 60, "effective_from": today.isoformat(), "change_reason": "Horário inicial",
    })
    assert s1.status_code == 201, s1.text
    assert client.post("/api/schedules", headers=h, json={
        "worker_id": w["id"], "weekday": "segunda", "start_time": "09:00", "end_time": "17:00",
        "effective_from": (today + timedelta(days=7)).isoformat(), "change_reason": "Ajuste de serviço",
    }).status_code == 201
    history = client.get("/api/schedules", headers=h, params={"include_history": "true"}).json()
    assert len(history) == 2
    inactive = next(s for s in history if not s["is_active"])
    assert inactive["change_reason"] == "Ajuste de serviço" and inactive["effective_to"] is not None

    # Pedido de férias + validações
    # Saldo é criado automaticamente no primeiro pedido (22 dias por ano)
    start = today + timedelta(days=40)
    end = start + timedelta(days=4)  # 5 dias úteis
    lr = client.post("/api/leave/requests", headers=h, json={
        "worker_id": w["id"], "reference_year": today.year, "kind": "vacation",
        "start_date": start.isoformat(), "end_date": end.isoformat(),
        "contact_during_leave": "+244900000999", "reason": "Férias fictícias",
    })
    assert lr.status_code == 201, lr.text
    req = lr.json()
    expected_days = sum(1 for i in range(5) if (start + timedelta(days=i)).weekday() <= 4)
    assert req["days_requested"] == expected_days and req["status"] == "pending_chief"
    # Sobreposição impedida
    assert client.post("/api/leave/requests", headers=h, json={
        "worker_id": w["id"], "reference_year": today.year, "kind": "vacation",
        "start_date": (start + timedelta(days=1)).isoformat(), "end_date": (end + timedelta(days=1)).isoformat(),
    }).status_code == 409
    # Passo fora de ordem impedido
    assert client.post(f"/api/leave/requests/{req['id']}/decision", headers=h, json={
        "step": "direction", "decision": "approve"}).status_code == 409
    for step, expected in [("chief", "pending_rh"), ("rh", "pending_direction"), ("direction", "approved")]:
        r = client.post(f"/api/leave/requests/{req['id']}/decision", headers=h, json={
            "step": step, "decision": "approve", "comment": f"Parecer {step}"})
        assert r.status_code == 200 and r.json()["status"] == expected, r.text
    balances = client.get("/api/leave/balances", headers=h).json()
    assert balances[0]["used_days"] == expected_days and balances[0]["remaining_days"] == 22 - expected_days
    alerts = client.get("/api/alerts/timekeeping", headers=h).json()
    assert alerts["approval_chain"] == ["chief", "rh", "direction"]
    assert len(alerts["upcoming_leave"]) == 0  # pedido a 40 dias está fora da janela de 30 dias
    # Pedido dentro da janela de 30 dias detectado como férias próximas
    near = today + timedelta(days=10)
    lr_near = client.post("/api/leave/requests", headers=h, json={
        "worker_id": w["id"], "reference_year": today.year, "kind": "license",
        "start_date": near.isoformat(), "end_date": (near + timedelta(days=1)).isoformat(),
    }).json()
    for step in ("chief", "rh", "direction"):
        client.post(f"/api/leave/requests/{lr_near['id']}/decision", headers=h, json={"step": step, "decision": "approve"})
    assert len(client.get("/api/alerts/timekeeping", headers=h).json()["upcoming_leave"]) == 1

    # Rejeição num segundo pedido
    start2 = today + timedelta(days=60)
    lr2 = client.post("/api/leave/requests", headers=h, json={
        "worker_id": w["id"], "reference_year": today.year, "kind": "license",
        "start_date": start2.isoformat(), "end_date": (start2 + timedelta(days=1)).isoformat(),
    }).json()
    rej = client.post(f"/api/leave/requests/{lr2['id']}/decision", headers=h, json={
        "step": "chief", "decision": "reject", "comment": "Não autorizado"})
    assert rej.status_code == 200 and rej.json()["status"] == "rejected"
    assert client.get("/api/audit/verify", headers=h).json()["valid"] is True


def test_leave_permissions_and_pedagogical_record(client, admin_token):
    h = auth(admin_token)
    dep, w = _dep_worker(client, admin_token)
    u = client.post("/api/users", headers=h, json={
        "username": "sem_aprovar", "full_name": "Sem Aprovar", "email": "sem.aprovar@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": dep["id"],
    }).json()
    for module, action in [("workers", "read"), ("leave", "read"), ("leave", "create"), ("schedules", "read")]:
        client.post("/api/permissions", headers=h, json={"user_id": u["id"], "module": module, "action": action, "scope": "global"})
    utok = client.post("/api/auth/login", json={"username": "sem_aprovar", "password": "SenhaFicticiaLonga2026!"}).json()["access_token"]
    uh = auth(utok)
    today = luanda_today()
    lr = client.post("/api/leave/requests", headers=uh, json={
        "worker_id": w["id"], "reference_year": today.year, "kind": "absence",
        "start_date": (today + timedelta(days=5)).isoformat(), "end_date": (today + timedelta(days=5)).isoformat(),
    })
    assert lr.status_code == 201
    assert client.post(f"/api/leave/requests/{lr.json()['id']}/decision", headers=uh, json={
        "step": "chief", "decision": "approve"}).status_code == 403
    ped = client.post("/api/pedagogical-records", headers=h, json={
        "worker_id": w["id"], "aggregation_status": "Em curso",
        "recognition_status": "Não aplicável", "institution": "Instituto Fictício M4",
    })
    assert ped.status_code == 201 and ped.json()["aggregation_status"] == "Em curso"
    upd = client.post("/api/pedagogical-records", headers=h, json={
        "worker_id": w["id"], "aggregation_status": "Sim", "recognition_status": "Em curso",
    })
    assert upd.status_code == 201 and upd.json()["aggregation_status"] == "Sim"
    assert len(client.get("/api/pedagogical-records", headers=h).json()) == 1  # upsert, sem duplicação


def test_aggregate_reports_formats_filters_and_permissions(client, admin_token):
    h = auth(admin_token)
    dep, w = _dep_worker(client, admin_token)
    client.post("/api/contracts", headers=h, json={
        "worker_id": w["id"], "modality": "full_time", "start_date": "2025-01-01",
    })
    for fmt, magic in [("json", b"{"), ("csv", b"\xef\xbb\xbf"), ("xlsx", b"PK"), ("pdf", b"%PDF")]:
        r = client.get("/api/reports/aggregate", headers=h, params={"format": fmt})
        assert r.status_code == 200 and r.content.startswith(magic), (fmt, r.status_code, r.text[:200])
    r_json = client.get("/api/reports/aggregate", headers=h, params={
        "format": "json", "department_id": dep["id"], "employment_status": "active", "modality": "full_time",
    })
    assert r_json.status_code == 200
    assert r_json.json()["summary"]["total"] == 1
    assert r_json.json()["items"][0]["bank_iban"] == "AO00 M4 FICTICIO"

    # Utilizador sem reports:read ou read_sensitive/bank_read
    u = client.post("/api/users", headers=h, json={
        "username": "relatorio_limitado", "full_name": "Relatório Limitado",
        "email": "rel.limitado@isp-demo.org", "password": "SenhaFicticiaLonga2026!",
        "department_id": dep["id"],
    }).json()
    client.post("/api/permissions", headers=h, json={"user_id": u["id"], "module": "workers", "action": "read", "scope": "global"})
    utok = client.post("/api/auth/login", json={"username": "relatorio_limitado", "password": "SenhaFicticiaLonga2026!"}).json()["access_token"]
    assert client.get("/api/reports/aggregate", headers=auth(utok)).status_code == 403
    client.post("/api/permissions", headers=h, json={"user_id": u["id"], "module": "reports", "action": "read", "scope": "global"})
    limited = client.get("/api/reports/aggregate", headers=auth(utok), params={"format": "json"}).json()
    assert limited["items"][0]["id_number"] is None and limited["items"][0]["bank_iban"] is None
    assert limited["summary"]["sensitive_included"] is False and limited["summary"]["bank_included"] is False


def test_encrypted_backup_integrity_and_restore(client, admin_token, tmp_path, db_engine, monkeypatch):
    import sqlite3
    from sqlalchemy.orm import sessionmaker
    from app import backup as backup_module

    # Isola a auditoria dos backups na base temporária do teste (nunca na base de desenvolvimento/produção)
    test_session = sessionmaker(bind=db_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    monkeypatch.setattr(backup_module, "SessionLocal", test_session)

    h = auth(admin_token)
    dep, w = _dep_worker(client, admin_token)
    source = Path(str(db_engine.url).split("sqlite:///", 1)[1])
    manifest = create_backup(db_url=f"sqlite:///{source}", out_dir=tmp_path)
    backup_path = Path(manifest["file"])
    assert backup_path.exists() and backup_path.read_bytes()[:5] != b"SQLite"  # cifrado
    info = verify_backup(backup_path)
    assert info["valid"] is True and info["integrity_check"] == "ok" and info["tables"] >= 15
    # Restauro para base nova e verificação dos dados
    target = tmp_path / "restored.db"
    res = restore_backup(backup_path, target_db_url=f"sqlite:///{target}")
    assert res["restored"] is True and res["integrity_check"] == "ok"
    con = sqlite3.connect(str(target))
    assert con.execute("SELECT count(*) FROM workers WHERE employee_no = ?", ("M4-0001",)).fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM audit_events").fetchone()[0] >= 1
    con.close()
    # Adulteração detectada por SHA-256
    tampered = tmp_path / "adulterado.enc"
    tampered.write_bytes(backup_path.read_bytes() + b"X")
    tampered.with_suffix(".json").write_text(backup_path.with_suffix(".json").read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(ValueError, match="Integridade"):
        verify_backup(tampered)
    tampered.with_suffix(".json").unlink()
    with pytest.raises(ValueError, match="decryptar"):
        verify_backup(tampered)
    assert client.get("/api/audit/verify", headers=h).json()["valid"] is True
