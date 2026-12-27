"""Testes de licenciamento não destrutivo e integridade da auditoria."""
from __future__ import annotations

from datetime import timedelta

from tests.conftest import auth
from app.deps import utcnow
from app.models import AuditEvent, PlatformLicense


def test_license_expiry_blocks_without_deleting_data(client, admin_token, db_session):
    dep = client.post("/api/departments", headers=auth(admin_token), json={"code": "RH", "name": "RH"}).json()
    w = client.post("/api/workers", headers=auth(admin_token), json={
        "employee_no": "LIC-1", "full_name": "Fictício Licença", "sex": "F", "department_id": dep["id"],
    }).json()
    u = client.post("/api/users", headers=auth(admin_token), json={
        "username": "util_lic", "full_name": "Utilizador Licença", "email": "util.lic@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": dep["id"],
    }).json()
    client.post("/api/permissions", headers=auth(admin_token), json={
        "user_id": u["id"], "module": "workers", "action": "read", "scope": "global",
    })
    tok = client.post("/api/auth/login", json={"username": "util_lic", "password": "SenhaFicticiaLonga2026!"}).json()["access_token"]
    assert client.get("/api/workers", headers=auth(tok)).status_code == 200

    lic = db_session.query(PlatformLicense).order_by(PlatformLicense.created_at.desc()).first()
    lic.expires_at = utcnow() - timedelta(minutes=1)
    db_session.commit()

    blocked = client.get("/api/workers", headers=auth(tok))
    assert blocked.status_code == 403
    assert "LICENSA_INACTIVA" in blocked.json()["detail"]
    assert client.get("/api/licenses/current", headers=auth(tok)).json()["state"] == "expired"
    # Administrador Principal continua a gerir licenças e os dados permanecem intactos
    assert client.get("/api/workers", headers=auth(admin_token)).status_code == 200
    assert client.get(f"/api/workers/{w['id']}", headers=auth(admin_token)).status_code == 200
    nova = client.post("/api/licenses", headers=auth(admin_token), json={"kind": "demo_7d"})
    assert nova.status_code == 201
    assert client.get("/api/workers", headers=auth(tok)).status_code == 200
    assert client.get(f"/api/workers/{w['id']}", headers=auth(tok)).status_code == 200


def test_audit_chain_detects_tampering(client, admin_token, db_session):
    client.post("/api/departments", headers=auth(admin_token), json={"code": "AUD", "name": "Auditoria"})
    assert client.get("/api/audit/verify", headers=auth(admin_token)).json()["valid"] is True
    ev = db_session.query(AuditEvent).order_by(AuditEvent.seq.desc()).first()
    ev.action = "audit.tampered"
    db_session.commit()
    result = client.get("/api/audit/verify", headers=auth(admin_token)).json()
    assert result["valid"] is False
    assert "Quebra de cadeia" in result["error"]
    # Não existem rotas de alteração ou eliminação de auditoria
    paths = client.get("/openapi.json").json()["paths"]["/api/audit"]
    assert list(paths.keys()) == ["get"]
