"""Testes reais de autenticação, sessões, permissões, âmbito e campos sensíveis."""
from __future__ import annotations

from tests.conftest import auth


def test_bootstrap_and_single_admin(client):
    assert client.get("/api/auth/bootstrap-status").json()["needs_bootstrap"] is True
    bad = client.post("/api/auth/bootstrap", json={
        "bootstrap_token": "errado", "username": "util_x", "full_name": "Utilizador X",
        "email": "x@isp-demo.org", "password": "SenhaFicticiaLonga2026!",
    })
    assert bad.status_code == 403
    ok = client.post("/api/auth/bootstrap", json={
        "bootstrap_token": "test-bootstrap-token-123456", "username": "admin",
        "full_name": "Administrador", "email": "admin@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!",
    })
    assert ok.status_code == 201
    assert ok.json()["user"]["is_superadmin"] is True
    assert client.get("/api/auth/bootstrap-status").json()["needs_bootstrap"] is False
    again = client.post("/api/auth/bootstrap", json={
        "bootstrap_token": "test-bootstrap-token-123456", "username": "admin2",
        "full_name": "Administrador 2", "email": "admin2@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!",
    })
    assert again.status_code == 409


def test_login_refresh_logout_and_lockout(client, admin_token):
    bad = client.post("/api/auth/login", json={"username": "admin_teste", "password": "errada"})
    assert bad.status_code == 401
    ok = client.post("/api/auth/login", json={"username": "admin_teste", "password": "SenhaFicticiaLonga2026!", "device_id": "test-win"})
    assert ok.status_code == 200
    tokens = ok.json()
    assert tokens["access_token"] and tokens["refresh_token"]
    refreshed = client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 200
    assert refreshed.json()["access_token"] != tokens["access_token"]
    # Refresh antigo não pode ser reutilizado (rotação)
    assert client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401
    out = client.post("/api/auth/logout", headers=auth(refreshed.json()["access_token"]))
    assert out.status_code == 200
    assert client.get("/api/auth/me", headers=auth(refreshed.json()["access_token"])).status_code == 401

    for _ in range(5):
        client.post("/api/auth/login", json={"username": "admin_teste", "password": "errada"})
    assert client.post("/api/auth/login", json={"username": "admin_teste", "password": "SenhaFicticiaLonga2026!"}).status_code == 429


def test_department_scope_and_sensitive_fields(client, admin_token):
    # Criar dois departamentos e trabalhadores fictícios
    d1 = client.post("/api/departments", headers=auth(admin_token), json={"code": "D1", "name": "Departamento Um"}).json()
    d2 = client.post("/api/departments", headers=auth(admin_token), json={"code": "D2", "name": "Departamento Dois"}).json()
    for code, dep in [("W1", d1), ("W2", d2)]:
        r = client.post("/api/workers", headers=auth(admin_token), json={
            "employee_no": code, "full_name": f"Fictício {code}", "sex": "M",
            "department_id": dep["id"], "id_number": f"BI-{code}", "bank_details": "Conta fictícia",
            "phone": "+244900000000",
        })
        assert r.status_code == 201, r.text

    # Criar utilizador comum restrito ao departamento D1
    u = client.post("/api/users", headers=auth(admin_token), json={
        "username": "rh_d1", "full_name": "Utilizador D1", "email": "rh.d1@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": d1["id"],
    }).json()
    for action in ("read", "create", "update", "delete"):
        r = client.post("/api/permissions", headers=auth(admin_token), json={
            "user_id": u["id"], "module": "workers", "action": action,
            "scope": "department", "scope_key": d1["id"],
        })
        assert r.status_code == 201, r.text
    token = client.post("/api/auth/login", json={
        "username": "rh_d1", "password": "SenhaFicticiaLonga2026!",
    }).json()["access_token"]

    lista = client.get("/api/workers", headers=auth(token))
    assert lista.status_code == 200
    assert len(lista.json()) == 1
    w = lista.json()[0]
    assert w["employee_no"] == "W1"
    assert w["id_number"] is None and w["bank_details"] is None and w["phone"] is None
    assert w["_sensitive_masked"] is True and w["_bank_masked"] is True
    # Não pode aceder trabalhador de outro departamento
    w2 = client.get("/api/workers", headers=auth(admin_token)).json()
    other = next(x for x in w2 if x["employee_no"] == "W2")
    assert client.get(f"/api/workers/{other['id']}", headers=auth(token)).status_code == 403
    assert client.patch(f"/api/workers/{other['id']}", headers=auth(token), json={"full_name": "Alterado"}).status_code == 403
    # Não pode criar noutro departamento
    assert client.post("/api/workers", headers=auth(token), json={
        "employee_no": "W3", "full_name": "Fictício W3", "sex": "F", "department_id": d2["id"],
    }).status_code == 403
    # Não pode gerir utilizadores nem permissões
    assert client.get("/api/users", headers=auth(token)).status_code == 403
    assert client.post("/api/permissions", headers=auth(token), json={
        "user_id": u["id"], "module": "workers", "action": "read_sensitive",
        "scope": "global", "scope_key": "*",
    }).status_code == 403

    # Após concessão explícita de read_sensitive + bank_read (pelo Admin), campos ficam visíveis
    for action in ("read_sensitive", "bank_read"):
        grant = client.post("/api/permissions", headers=auth(admin_token), json={
            "user_id": u["id"], "module": "workers", "action": action,
            "scope": "department", "scope_key": d1["id"],
        })
        assert grant.status_code == 201
    visible = client.get(f"/api/workers/{w['id']}", headers=auth(token)).json()
    assert visible["id_number"] == "BI-W1"
    assert visible["bank_details"] == "Conta fictícia"
    assert visible.get("_sensitive_masked") is not True
    assert visible.get("_bank_masked") is not True

    # Auditoria registou negações e concessão
    audit = client.get("/api/audit", headers=auth(admin_token)).json()
    assert any(a["result"] == "denied" for a in audit)
    assert any(a["action"] == "permissions.grant" for a in audit)
    assert client.get("/api/audit/verify", headers=auth(admin_token)).json()["valid"] is True
