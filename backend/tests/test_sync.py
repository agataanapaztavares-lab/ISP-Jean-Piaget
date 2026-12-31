"""Testes do motor de sincronização bidireccional (idempotência, conflitos, tombstones, âmbito)."""
from __future__ import annotations

from tests.conftest import auth


def test_bootstrap_pull_push_idempotency_conflict_and_tombstone(client, admin_token):
    d1 = client.post("/api/departments", headers=auth(admin_token), json={"code": "SYNC1", "name": "Sync Um"}).json()
    d2 = client.post("/api/departments", headers=auth(admin_token), json={"code": "SYNC2", "name": "Sync Dois"}).json()
    boot = client.get("/api/sync/bootstrap", headers=auth(admin_token)).json()
    assert boot["license_state"] == "active"
    assert len(boot["snapshot"]["departments"]) == 2

    # Push de criação offline de trabalhador no departamento D1
    ev_create = {
        "event_id": "evt-create-000001",
        "entity": "workers",
        "operation": "create",
        "entity_id": "11111111-1111-4111-8111-111111111111",
        "base_version": None,
        "payload": {
            "employee_no": "OFF-1", "full_name": "Fictício Offline", "sex": "F",
            "department_id": d1["id"], "id_number": "BI-OFF-1",
        },
        "device_id": "android-demo-01",
        "offline_at": "2026-12-27T10:00:00+00:00",
    }
    res = client.post("/api/sync/push", headers=auth(admin_token), json={"events": [ev_create], "device_id": "android-demo-01"})
    assert res.status_code == 200, res.text
    assert res.json()["results"][0]["status"] == "applied"
    worker_id = res.json()["results"][0]["entity_id"]

    # Reenvio do mesmo event_id é idempotente
    dup = client.post("/api/sync/push", headers=auth(admin_token), json={"events": [ev_create]})
    assert dup.json()["results"][0]["status"] == "duplicate"
    assert len(client.get("/api/workers", headers=auth(admin_token)).json()) == 1

    # Pull incremental devolve a alteração
    pulled = client.get("/api/sync/pull", headers=auth(admin_token), params={"since": boot["cursor"]}).json()
    assert any(c["entity_id"] == worker_id for c in pulled["changes"])
    cursor = pulled["cursor"]

    # Outro utilizador/dispositivo actualiza primeiro (versão 1 -> 2)
    client.post("/api/sync/push", headers=auth(admin_token), json={"events": [{
        "event_id": "evt-update-remote-0001b", "entity": "workers", "operation": "update",
        "entity_id": worker_id, "base_version": 1,
        "payload": {"full_name": "Versão do Servidor"}, "device_id": "outro-dispositivo",
    }]})
    # Conflito: base_version desactualizada (cliente ainda na versão 1)
    conflict = client.post("/api/sync/push", headers=auth(admin_token), json={"events": [{
        "event_id": "evt-update-stale-0002", "entity": "workers", "operation": "update",
        "entity_id": worker_id, "base_version": 1,
        "payload": {"full_name": "Versão Local Antiga"}, "device_id": "android-demo-01",
    }]})
    assert conflict.json()["results"][0]["status"] == "conflict"
    assert conflict.json()["results"][0]["server_payload"]["full_name"] == "Versão do Servidor"

    # Actualização com versão correcta (versão 2 -> 3)
    ok = client.post("/api/sync/push", headers=auth(admin_token), json={"events": [{
        "event_id": "evt-update-ok-0003", "entity": "workers", "operation": "update",
        "entity_id": worker_id, "base_version": 2,
        "payload": {"full_name": "Fictício Actualizado"}, "device_id": "android-demo-01",
    }]})
    assert ok.json()["results"][0]["status"] == "applied"
    assert ok.json()["results"][0]["version"] == 3

    # Eliminação lógica (tombstone) propagada no pull
    dele = client.post("/api/sync/push", headers=auth(admin_token), json={"events": [{
        "event_id": "evt-delete-0004", "entity": "workers", "operation": "delete",
        "entity_id": worker_id, "base_version": 3, "payload": {},
    }]})
    assert dele.json()["results"][0]["status"] == "applied"
    after = client.get("/api/sync/pull", headers=auth(admin_token), params={"since": cursor}).json()
    assert any(c["operation"] == "delete" and c["entity_id"] == worker_id for c in after["changes"])
    assert client.get("/api/workers", headers=auth(admin_token)).json() == []


def test_sync_scope_and_sensitive_filtering(client, admin_token):
    d1 = client.post("/api/departments", headers=auth(admin_token), json={"code": "SD1", "name": "Scope Um"}).json()
    d2 = client.post("/api/departments", headers=auth(admin_token), json={"code": "SD2", "name": "Scope Dois"}).json()
    u = client.post("/api/users", headers=auth(admin_token), json={
        "username": "sync_d1", "full_name": "Sync D1", "email": "sync.d1@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": d1["id"],
    }).json()
    for action in ("read", "create", "update", "delete"):
        client.post("/api/permissions", headers=auth(admin_token), json={
            "user_id": u["id"], "module": "workers", "action": action,
            "scope": "department", "scope_key": d1["id"],
        })
    client.post("/api/permissions", headers=auth(admin_token), json={
        "user_id": u["id"], "module": "sync", "action": "read", "scope": "global",
    })
    client.post("/api/permissions", headers=auth(admin_token), json={
        "user_id": u["id"], "module": "sync", "action": "create", "scope": "global",
    })
    tok = client.post("/api/auth/login", json={"username": "sync_d1", "password": "SenhaFicticiaLonga2026!"}).json()["access_token"]

    # Tentativa de criar noutro departamento é negada
    denied = client.post("/api/sync/push", headers=auth(tok), json={"events": [{
        "event_id": "evt-denied-0009", "entity": "workers", "operation": "create",
        "payload": {"employee_no": "X", "full_name": "Fictício X", "sex": "M", "department_id": d2["id"]},
    }]})
    assert denied.json()["results"][0]["status"] == "denied"

    # Criação permitida no próprio departamento com campos sensíveis removidos
    allowed = client.post("/api/sync/push", headers=auth(tok), json={"events": [{
        "event_id": "evt-allowed-0010", "entity": "workers", "operation": "create",
        "payload": {
            "employee_no": "Y", "full_name": "Fictício Y", "sex": "M",
            "department_id": d1["id"], "id_number": "NAO-DEVE-SER-GRAVADO", "bank_details": "SECRETO",
        },
    }]})
    assert allowed.json()["results"][0]["status"] == "applied"
    wid = allowed.json()["results"][0]["entity_id"]
    stored = next(w for w in client.get("/api/workers", headers=auth(admin_token)).json() if w["id"] == wid)
    assert stored["id_number"] is None and stored["bank_details"] is None

    # Admin vê ambos; utilizador D1 vê apenas o seu departamento e sem campos sensíveis
    assert len(client.get("/api/sync/bootstrap", headers=auth(admin_token)).json()["snapshot"]["workers"]) == 1
    boot = client.get("/api/sync/bootstrap", headers=auth(tok)).json()
    assert len(boot["snapshot"]["workers"]) == 1
    assert boot["snapshot"]["departments"] == []  # sem departments:read
    assert boot["snapshot"]["workers"][0]["id_number"] is None  # sem workers:read_sensitive
