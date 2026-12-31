"""Testes de regressão: dedup de permissões, logout por refresh token e acesso autenticado."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt

from app.config import settings
from app.security import decode_token
from tests.conftest import auth


def _expired_access_token(user_id: str, sid: str, device_id: str = "web") -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id, "sid": sid, "typ": "access", "dev": device_id,
        "iat": int((now - timedelta(hours=2)).timestamp()),
        "exp": int((now - timedelta(hours=1)).timestamp()),
        "iss": "isp-jean-piaget-rh",
    }
    return jwt.encode(payload, settings.resolved_jwt_secret(), algorithm=settings.jwt_algorithm)


def _make_worker(client, admin_token, code, dep):
    r = client.post("/api/workers", headers=auth(admin_token), json={
        "employee_no": code, "full_name": f"Fictício {code}", "sex": "M",
        "department_id": dep["id"], "id_number": f"BI-{code}",
        "bank_details": "Conta fictícia", "phone": "+244900000000",
    })
    assert r.status_code == 201, r.text
    return r.json()


def test_permission_reassignment_updates_single_row(client, admin_token):
    """Reatribuir âmbito de uma mesma (utilizador, módulo, ação) atualiza a linha existente."""
    d1 = client.post("/api/departments", headers=auth(admin_token), json={"code": "D1", "name": "Departamento Um"}).json()
    _make_worker(client, admin_token, "W1", d1)
    u = client.post("/api/users", headers=auth(admin_token), json={
        "username": "rh_scope", "full_name": "RH Scope", "email": "rh.scope@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!",
    }).json()
    # Primeiro âmbito: global
    g = client.post("/api/permissions", headers=auth(admin_token), json={
        "user_id": u["id"], "module": "workers", "action": "read",
        "scope": "global", "scope_key": "*",
    })
    assert g.status_code == 201, g.text
    # Reatribuição do mesmo (user, module, action) com âmbito department
    g2 = client.post("/api/permissions", headers=auth(admin_token), json={
        "user_id": u["id"], "module": "workers", "action": "read",
        "scope": "department", "scope_key": "*",
    })
    assert g2.status_code == 201, g2.text
    assert g2.json()["id"] == g.json()["id"], "A mesma permissão deve ser reutilizada (uma linha por user+module+action)"
    assert g2.json()["scope"] == "department"
    # Lista de permissões deve conter exatamente uma linha para (workers, read)
    lst = client.get("/api/permissions", headers=auth(admin_token)).json()
    rows = [p for p in lst if p["user_id"] == u["id"] and p["module"] == "workers" and p["action"] == "read"]
    assert len(rows) == 1, rows
    # /api/auth/me deve refletir o âmbito atual
    token = client.post("/api/auth/login", json={"username": "rh_scope", "password": "SenhaFicticiaLonga2026!"}).json()["access_token"]
    me = client.get("/api/auth/me", headers=auth(token))
    perms = [p for p in me.json()["permissions"] if p["module"] == "workers" and p["action"] == "read"]
    assert len(perms) == 1
    assert perms[0]["scope"] == "department"


def test_reassigned_permission_scope_is_effective(client, admin_token):
    """A última atribuição de âmbito é a que vale na prática (acesso por departamento)."""
    d1 = client.post("/api/departments", headers=auth(admin_token), json={"code": "D1", "name": "Departamento Um"}).json()
    d2 = client.post("/api/departments", headers=auth(admin_token), json={"code": "D2", "name": "Departamento Dois"}).json()
    w1 = _make_worker(client, admin_token, "W1", d1)
    w2 = _make_worker(client, admin_token, "W2", d2)
    u = client.post("/api/users", headers=auth(admin_token), json={
        "username": "rh_scope2", "full_name": "RH Scope2", "email": "rh.scope2@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": d1["id"],
    }).json()
    # Âmbito global primeiro
    for payload in (
        {"user_id": u["id"], "module": "workers", "action": "read", "scope": "global", "scope_key": "*"},
    ):
        r = client.post("/api/permissions", headers=auth(admin_token), json=payload)
        assert r.status_code == 201, r.text
    token = client.post("/api/auth/login", json={"username": "rh_scope2", "password": "SenhaFicticiaLonga2026!"}).json()["access_token"]
    # Com âmbito global vê os dois departamentos
    vis = client.get("/api/workers", headers=auth(token)).json()
    assert sorted(w["employee_no"] for w in vis) == ["W1", "W2"]
    # Reatribuir para department específico (D1)
    r = client.post("/api/permissions", headers=auth(admin_token), json={
        "user_id": u["id"], "module": "workers", "action": "read",
        "scope": "department", "scope_key": d1["id"],
    })
    assert r.status_code == 201, r.text
    vis = client.get("/api/workers", headers=auth(token)).json()
    assert [w["employee_no"] for w in vis] == ["W1"]


def test_logout_with_refresh_token_revokes_session(client, admin_token):
    """Logout sem access token válido (apenas refresh token) revoga a sessão no servidor."""
    r = client.post("/api/auth/login", json={"username": "admin_teste", "password": "SenhaFicticiaLonga2026!"})
    tokens = r.json()
    out = client.post("/api/auth/logout", json={"refresh_token": tokens["refresh_token"]})
    assert out.status_code == 200, out.text
    assert client.get("/api/auth/me", headers=auth(tokens["access_token"])).status_code == 401
    rf = client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert rf.status_code == 401
    # A sessão também não pode ser revogada por sid inexistente
    out2 = client.post("/api/auth/logout", json={"refresh_token": "token-invalido"})
    assert out2.status_code == 401


def test_logout_with_expired_access_token_and_refresh_token(client, admin_token):
    """O logout revoga a sessão mesmo quando o Authorization contém um access token expirado."""
    tokens = client.post("/api/auth/login", json={
        "username": "admin_teste", "password": "SenhaFicticiaLonga2026!", "device_id": "expirado",
    }).json()
    sid = decode_token(tokens["refresh_token"])["sid"]
    expired = _expired_access_token(tokens["user"]["id"], sid, "expirado")
    assert client.get("/api/auth/me", headers=auth(expired)).status_code == 401
    out = client.post("/api/auth/logout", headers=auth(expired), json={"refresh_token": tokens["refresh_token"]})
    assert out.status_code == 200, out.text
    assert client.get("/api/auth/me", headers=auth(tokens["access_token"])).status_code == 401
    assert client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401


def test_no_permission_blocks_data_on_dashboard_alerts_and_sync(client, admin_token):
    """Sem workers:read não há fuga de dados no painel/alertas nem no sync; a última permissão é efetiva."""
    d1 = client.post("/api/departments", headers=auth(admin_token), json={"code": "D1", "name": "Departamento Um"}).json()
    d2 = client.post("/api/departments", headers=auth(admin_token), json={"code": "D2", "name": "Departamento Dois"}).json()
    _make_worker(client, admin_token, "W1", d1)
    _make_worker(client, admin_token, "W2", d2)
    u = client.post("/api/users", headers=auth(admin_token), json={
        "username": "sem_perm", "full_name": "Sem Permissões", "email": "sem.perm@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": d1["id"],
    }).json()
    tok = client.post("/api/auth/login", json={
        "username": "sem_perm", "password": "SenhaFicticiaLonga2026!",
    }).json()["access_token"]

    # Painel e alertas não podem expor trabalhadores sem workers:read
    dash = client.get("/api/dashboard", headers=auth(tok))
    assert dash.status_code == 200, dash.text
    assert dash.json()["total_workers"] == 0
    assert dash.json()["active_contracts"] == 0
    assert dash.json()["birthdays_today"] == [] and dash.json()["birthdays_week"] == []
    alerts = client.get("/api/alerts", headers=auth(tok))
    assert alerts.status_code == 200, alerts.text
    for key in ("contracts_expired", "contracts_expiring", "documents_expired",
                "documents_expiring", "missing_documents"):
        assert alerts.json()[key] == []

    # Endpoints protegidos continuam a negar acesso
    assert client.get("/api/workers", headers=auth(tok)).status_code == 403
    assert client.get("/api/sync/bootstrap", headers=auth(tok)).status_code == 403

    # Apenas sync:read: bootstrap vazio e pull não revela eventos de trabalhadores
    client.post("/api/permissions", headers=auth(admin_token), json={
        "user_id": u["id"], "module": "sync", "action": "read", "scope": "global", "scope_key": "*",
    })
    boot = client.get("/api/sync/bootstrap", headers=auth(tok))
    assert boot.status_code == 200, boot.text
    assert boot.json()["snapshot"]["workers"] == []
    assert boot.json()["snapshot"]["departments"] == []
    pushed = client.post("/api/sync/push", headers=auth(admin_token), json={"events": [{
        "event_id": "evt-leak-check-0001", "entity": "workers", "operation": "create",
        "payload": {"employee_no": "W3", "full_name": "Fictício W3", "sex": "M", "department_id": d2["id"]},
    }]})
    assert pushed.json()["results"][0]["status"] == "applied"
    changes = client.get("/api/sync/pull", headers=auth(tok), params={"since": 0}).json()["changes"]
    assert all(c["entity"] != "workers" for c in changes), changes

    # Reatribuir workers:read para department específico (D1) passa a mostrar apenas W1 no painel e no bootstrap
    client.post("/api/permissions", headers=auth(admin_token), json={
        "user_id": u["id"], "module": "workers", "action": "read", "scope": "department", "scope_key": d1["id"],
    })
    assert client.get("/api/dashboard", headers=auth(tok)).json()["total_workers"] == 1
    boot2 = client.get("/api/sync/bootstrap", headers=auth(tok)).json()
    assert [w["employee_no"] for w in boot2["snapshot"]["workers"]] == ["W1"]


def test_sync_pull_filters_sensitive_fields_by_permission(client, admin_token):
    """Eventos de sync guardados por um administrador não podem revelar campos sensíveis a quem não os pode ler."""
    d1 = client.post("/api/departments", headers=auth(admin_token), json={"code": "LS1", "name": "Leak Sync"}).json()
    pushed = client.post("/api/sync/push", headers=auth(admin_token), json={"events": [{
        "event_id": "evt-sensitive-pull-0001", "entity": "workers", "operation": "create",
        "payload": {
            "employee_no": "LS-W1", "full_name": "Fictício LS-W1", "sex": "M",
            "department_id": d1["id"], "id_number": "BI-LS-W1", "bank_details": "Conta fictícia",
        },
    }]})
    assert pushed.json()["results"][0]["status"] == "applied"
    admin_changes = client.get("/api/sync/pull", headers=auth(admin_token), params={"since": 0}).json()["changes"]
    admin_worker = next(c for c in admin_changes if c["entity"] == "workers" and c["payload"].get("employee_no") == "LS-W1")
    assert admin_worker["payload"]["id_number"] == "BI-LS-W1"
    assert admin_worker["payload"]["bank_details"] == "Conta fictícia"

    u = client.post("/api/users", headers=auth(admin_token), json={
        "username": "sync_sem_sensiveis", "full_name": "Sync Sem Sensíveis", "email": "sync.sem@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": d1["id"],
    }).json()
    client.post("/api/permissions", headers=auth(admin_token), json={
        "user_id": u["id"], "module": "sync", "action": "read", "scope": "global", "scope_key": "*",
    })
    client.post("/api/permissions", headers=auth(admin_token), json={
        "user_id": u["id"], "module": "workers", "action": "read", "scope": "global", "scope_key": "*",
    })
    tok = client.post("/api/auth/login", json={
        "username": "sync_sem_sensiveis", "password": "SenhaFicticiaLonga2026!",
    }).json()["access_token"]
    changes = client.get("/api/sync/pull", headers=auth(tok), params={"since": 0}).json()["changes"]
    worker_event = next(c for c in changes if c["entity"] == "workers" and c["payload"].get("employee_no") == "LS-W1")
    assert "id_number" not in worker_event["payload"]
    assert "bank_details" not in worker_event["payload"]
    assert worker_event["payload"]["full_name"] == "Fictício LS-W1"
