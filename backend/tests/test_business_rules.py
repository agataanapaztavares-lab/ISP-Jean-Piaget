"""Testes das regras de negócio: catálogos, contratos, docência transversal, transferência, anexos."""
from __future__ import annotations

from datetime import date

from tests.conftest import auth


def _setup(client, token):
    ct = client.post("/api/departments", headers=auth(token), json={"code": "CT", "name": "Ciências e Tecnologias"}).json()
    cesh = client.post("/api/departments", headers=auth(token), json={"code": "CESH", "name": "CESH"}).json()
    sec = client.post("/api/sectors", headers=auth(token), json={
        "code": "CT-01", "name": "Matemática", "department_id": ct["id"],
    }).json()
    cat = client.post("/api/categories", headers=auth(token), json={"code": "AUX", "name": "Professor Auxiliar"}).json()
    c1 = client.post("/api/courses", headers=auth(token), json={
        "code": "REF", "name": "Refinação", "department_id": ct["id"],
    }).json()
    c2 = client.post("/api/courses", headers=auth(token), json={
        "code": "ECO", "name": "Economia", "department_id": cesh["id"],
    }).json()
    uc = client.post("/api/curricular-units", headers=auth(token), json={"code": "MAT", "name": "Matemática"}).json()
    return ct, cesh, sec, cat, c1, c2, uc


def test_catalog_deactivation_keeps_history(client, admin_token):
    dep = client.post("/api/departments", headers=auth(admin_token), json={"code": "RH", "name": "Recursos Humanos"}).json()
    worker = client.post("/api/workers", headers=auth(admin_token), json={
        "employee_no": "EMP-1", "full_name": "Fictício Um", "sex": "F", "department_id": dep["id"],
    }).json()
    off = client.patch(f"/api/departments/{dep['id']}", headers=auth(admin_token), json={"is_active": False})
    assert off.status_code == 200 and off.json()["is_active"] is False
    assert client.get("/api/departments", headers=auth(admin_token)).json() == []
    assert len(client.get("/api/departments", headers=auth(admin_token), params={"include_inactive": "true"}).json()) == 1
    assert client.get(f"/api/workers/{worker['id']}", headers=auth(admin_token)).json()["department_id"] == dep["id"]


def test_contracts_validation(client, admin_token):
    ct, *_ = _setup(client, admin_token)
    w = client.post("/api/workers", headers=auth(admin_token), json={
        "employee_no": "EMP-2", "full_name": "Fictício Dois", "sex": "M", "department_id": ct["id"],
    }).json()
    bad = client.post("/api/contracts", headers=auth(admin_token), json={
        "worker_id": w["id"], "modality": "full_time", "term": "determined", "start_date": "2026-01-01",
    })
    assert bad.status_code == 422
    bad_dates = client.post("/api/contracts", headers=auth(admin_token), json={
        "worker_id": w["id"], "modality": "service_provision", "term": "determined",
        "start_date": "2026-06-01", "end_date": "2026-01-01",
    })
    assert bad_dates.status_code == 422
    ok = client.post("/api/contracts", headers=auth(admin_token), json={
        "worker_id": w["id"], "modality": "full_time", "term": "indeterminate",
        "start_date": "2024-09-01", "contract_number": "CTR-FICT-1",
    })
    assert ok.status_code == 201
    assert len(client.get("/api/contracts", headers=auth(admin_token)).json()) == 1


def test_cross_department_teaching_and_transfer(client, admin_token):
    ct, cesh, sec, cat, c1, c2, uc = _setup(client, admin_token)
    w = client.post("/api/workers", headers=auth(admin_token), json={
        "employee_no": "DOC-1", "full_name": "Docente Fictício", "sex": "M",
        "department_id": ct["id"], "sector_id": sec["id"], "category_id": cat["id"],
        "employment_status": "active",
    }).json()
    # Mesma UC (Matemática) em dois cursos de departamentos diferentes
    a1 = client.post("/api/teaching-assignments", headers=auth(admin_token), json={
        "worker_id": w["id"], "course_id": c1["id"], "curricular_unit_id": uc["id"],
        "academic_year": "2026/2027", "semester": "1", "workload_hours": 60,
    })
    a2 = client.post("/api/teaching-assignments", headers=auth(admin_token), json={
        "worker_id": w["id"], "course_id": c2["id"], "curricular_unit_id": uc["id"],
        "academic_year": "2026/2027", "semester": "1", "workload_hours": 45,
    })
    assert a1.status_code == 201 and a2.status_code == 201
    assignments = client.get("/api/teaching-assignments", headers=auth(admin_token)).json()
    assert len(assignments) == 2
    assert {a["course_id"] for a in assignments} == {c1["id"], c2["id"]}
    assert all(a["curricular_unit_id"] == uc["id"] for a in assignments)

    # Transferência preserva vínculo activo e cria movimento
    tr = client.patch(f"/api/workers/{w['id']}/department", headers=auth(admin_token),
                      params={"to_department_id": cesh["id"], "reason": "transferência"})
    assert tr.status_code == 200
    assert tr.json()["worker"]["employment_status"] == "active"
    assert tr.json()["worker"]["department_id"] == cesh["id"]
    assert tr.json()["movement"]["from_department_id"] == ct["id"]
    assert tr.json()["movement"]["to_department_id"] == cesh["id"]
    movements = client.get("/api/movements", headers=auth(admin_token)).json()
    assert len(movements) == 2  # admissão automática + transferência
    assert {m["movement_type"] for m in movements} == {"admissão", "transferência de departamento"}


def test_document_sha256_and_permission_gate(client, admin_token, db_session):
    from app.models import Permission
    ct, *_ = _setup(client, admin_token)
    w = client.post("/api/workers", headers=auth(admin_token), json={
        "employee_no": "DOC-2", "full_name": "Fictício Anexo", "sex": "F", "department_id": ct["id"],
    }).json()
    payload = b"CONTEUDO FICTICIO DE DEMONSTRACAO\n"
    up = client.post("/api/documents/upload", headers=auth(admin_token),
                     data={"worker_id": w["id"], "doc_type": "Bilhete de Identidade (fictício)"},
                     files={"file": ("ficticio.txt", payload, "text/plain")})
    assert up.status_code == 201, up.text
    asset = up.json()["asset"]
    import hashlib
    assert asset["sha256"] == hashlib.sha256(payload).hexdigest()
    assert client.get(f"/api/documents/{asset['id']}", headers=auth(admin_token)).content == payload
    # Upload repetido reutiliza o mesmo asset (deduplicação por SHA-256)
    up2 = client.post("/api/documents/upload", headers=auth(admin_token),
                      data={"worker_id": w["id"], "doc_type": "Cópia"},
                      files={"file": ("copia.txt", payload, "text/plain")})
    assert up2.json()["asset"]["id"] == asset["id"]

    # Utilizador sem documents:read_sensitive não descarrega
    u = client.post("/api/users", headers=auth(admin_token), json={
        "username": "sem_anexo", "full_name": "Sem Anexo", "email": "sem.anexo@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": ct["id"],
    }).json()
    for action in ("read", "create", "update", "delete"):
        client.post("/api/permissions", headers=auth(admin_token), json={
            "user_id": u["id"], "module": "documents", "action": action, "scope": "global",
        })
    tok = client.post("/api/auth/login", json={"username": "sem_anexo", "password": "SenhaFicticiaLonga2026!"}).json()["access_token"]
    assert client.get(f"/api/documents/{asset['id']}", headers=auth(tok)).status_code == 403
    client.post("/api/permissions", headers=auth(admin_token), json={
        "user_id": u["id"], "module": "documents", "action": "read_sensitive", "scope": "global",
    })
    assert client.get(f"/api/documents/{asset['id']}", headers=auth(tok)).content == payload
