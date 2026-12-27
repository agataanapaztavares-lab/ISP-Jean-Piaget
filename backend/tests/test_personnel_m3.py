"""Testes reais da Missão 3 — Gestão de Pessoal completa."""
from __future__ import annotations

import hashlib
from datetime import date, timedelta

from tests.conftest import auth
from app.personnel import luanda_today


def _structure(client, token):
    ct = client.post("/api/departments", headers=auth(token), json={"code": "CT", "name": "Ciências e Tecnologias"}).json()
    rh = client.post("/api/departments", headers=auth(token), json={"code": "RH", "name": "Recursos Humanos"}).json()
    sec = client.post("/api/sectors", headers=auth(token), json={"code": "CT-01", "name": "Matemática", "department_id": ct["id"]}).json()
    cat1 = client.post("/api/categories", headers=auth(token), json={"code": "AUX", "name": "Professor Auxiliar"}).json()
    cat2 = client.post("/api/categories", headers=auth(token), json={"code": "ASS", "name": "Professor Associado"}).json()
    return {"ct": ct, "rh": rh, "sec": sec, "cat1": cat1, "cat2": cat2}


def _worker_payload(s: dict, code="M3-0001", bi="M3-BI-0001", name="Trabalhador Fictício M3"):
    return {
        "employee_no": code, "full_name": name, "sex": "M",
        "birth_date": "1990-05-12", "naturality": "Benguela (fictício)", "nationality": "Angolana (fictício)",
        "marital_status": "casado", "id_type": "BI (fictício)", "id_number": bi,
        "id_issue_date": "2019-01-10", "id_expiry_date": "2029-01-10",
        "id_issuer": "Emissão Fictícia", "id_issue_place": "Benguela (fictício)",
        "phone": "+244 900 000 101", "phone_alt": "+244 900 000 102",
        "personal_email": "m3.pessoal@isp-demo.org", "institutional_email": "m3@isp-demo.org",
        "province": "Benguela", "municipality": "Benguela", "address": "Morada fictícia M3",
        "emergency_contact": "Fictício 101", "emergency_relation": "cônjuge",
        "agent_no": "AG-M3-001", "department_id": s["ct"]["id"], "sector_id": s["sec"]["id"],
        "category_id": s["cat1"]["id"], "job_function": "Professor Auxiliar",
        "admission_date": "2022-09-01", "employment_status": "active",
        "contractual_regime": "Efectivo", "academic_qualification": "Licenciatura",
        "academic_formation": "Matemática (fictício)", "professional_training": "Formação Pedagógica (fictícia)",
        "specialty": "Matemática", "notes": "Sintético M3",
        "bank_name": "Banco Fictício M3", "bank_account_holder": name,
        "bank_iban": "AO00 FICT M3 0000 0000 0001", "bank_other": "Sem outros dados",
    }


def test_worker_registration_validation_uniqueness_and_structure(client, admin_token):
    s = _structure(client, admin_token)
    payload = _worker_payload(s)
    r = client.post("/api/workers", headers=auth(admin_token), json=payload)
    assert r.status_code == 201, r.text
    w = r.json()
    for key in ("marital_status", "id_issue_place", "phone_alt", "personal_email",
                "institutional_email", "province", "municipality", "emergency_contact",
                "emergency_relation", "agent_no", "contractual_regime", "bank_iban"):
        assert w[key] is not None, key
    assert w["department_id"] == s["ct"]["id"]
    assert w["sector_id"] == s["sec"]["id"]
    assert w["category_id"] == s["cat1"]["id"]
    assert w.get("_bank_masked") is not True  # superadmin

    # Campos obrigatórios
    bad = client.post("/api/workers", headers=auth(admin_token), json={"full_name": "Sem Dados"})
    assert bad.status_code == 422
    # Duplicação de número interno
    dup_no = client.post("/api/workers", headers=auth(admin_token), json=payload)
    assert dup_no.status_code == 409 and "número interno" in dup_no.json()["detail"].lower()
    # Duplicação de BI
    dup_bi = client.post("/api/workers", headers=auth(admin_token), json=_worker_payload(s, code="M3-0002"))
    assert dup_bi.status_code == 409 and "Bilhete de Identidade" in dup_bi.json()["detail"]
    # Movimento de admissão criado automaticamente
    movs = client.get("/api/movements", headers=auth(admin_token)).json()
    assert len(movs) == 1 and movs[0]["movement_type"] == "admissão"
    assert movs[0]["recorded_by"] is not None


def test_worker_edit_automatic_movements_and_history(client, admin_token):
    s = _structure(client, admin_token)
    w = client.post("/api/workers", headers=auth(admin_token), json=_worker_payload(s)).json()
    # Transferência + categoria + função + suspensão via edição
    upd = client.patch(f"/api/workers/{w['id']}", headers=auth(admin_token), json={
        "department_id": s["rh"]["id"], "category_id": s["cat2"]["id"],
        "job_function": "Professor Associado", "employment_status": "suspended",
    })
    assert upd.status_code == 200, upd.text
    assert upd.json()["employment_status"] == "suspended"
    movs = client.get("/api/movements", headers=auth(admin_token)).json()
    types = {m["movement_type"] for m in movs}
    assert {"admissão", "transferência de departamento", "mudança de categoria",
            "alteração de função", "suspensão"}.issubset(types)
    assert all(m["from_situation"] and m["to_situation"] for m in movs)
    # Reintegração via desactivação/activação: usar PATCH para active gera reintegração
    client.patch(f"/api/workers/{w['id']}", headers=auth(admin_token), json={"employment_status": "active"})
    # Desactivar (cessação) com permissão dedicada
    deact = client.post(f"/api/workers/{w['id']}/deactivate", headers=auth(admin_token), params={"reason": "Cessação sintética"})
    assert deact.status_code == 200 and deact.json()["employment_status"] == "ceased"
    movs2 = client.get("/api/movements", headers=auth(admin_token)).json()
    assert "reintegração" in {m["movement_type"] for m in movs2}
    assert "cessação de funções" in {m["movement_type"] for m in movs2}
    assert len(movs2) > len(movs)  # histórico nunca apagado


def test_search_filters_sort_pagination_and_export(client, admin_token):
    from app.models import Permission
    s = _structure(client, admin_token)
    w1 = client.post("/api/workers", headers=auth(admin_token), json=_worker_payload(s)).json()
    w2 = client.post("/api/workers", headers=auth(admin_token), json=_worker_payload(
        s, code="M3-0002", bi="M3-BI-0002", name="Trabalhadora Fictícia Zeta")).json()
    client.patch(f"/api/workers/{w2['id']}", headers=auth(admin_token), json={"employment_status": "suspended"})
    client.post("/api/contracts", headers=auth(admin_token), json={
        "worker_id": w1["id"], "modality": "full_time", "start_date": "2022-09-01",
    })
    client.post("/api/contracts", headers=auth(admin_token), json={
        "worker_id": w2["id"], "modality": "service_provision", "start_date": "2023-01-01",
    })
    h = auth(admin_token)
    assert client.get("/api/workers/search", headers=h, params={"q": "Zeta"}).json()["total"] == 1
    assert client.get("/api/workers/search", headers=h, params={"employee_no": "M3-0001"}).json()["total"] == 1
    assert client.get("/api/workers/search", headers=h, params={"id_number": "M3-BI-0002"}).json()["total"] == 1
    assert client.get("/api/workers/search", headers=h, params={"department_id": s["ct"]["id"]}).json()["total"] == 2
    assert client.get("/api/workers/search", headers=h, params={"category_id": s["cat1"]["id"]}).json()["total"] == 2
    assert client.get("/api/workers/search", headers=h, params={"employment_status": "suspended"}).json()["total"] == 1
    assert client.get("/api/workers/search", headers=h, params={"modality": "service_provision"}).json()["total"] == 1
    combined = client.get("/api/workers/search", headers=h, params={
        "department_id": s["ct"]["id"], "employment_status": "active", "modality": "full_time",
        "sort_by": "employee_no", "sort_dir": "desc", "page": 1, "page_size": 1,
    }).json()
    assert combined["total"] == 1 and combined["pages"] == 1 and len(combined["items"]) == 1

    csv = client.get("/api/workers/export", headers=h, params={"format": "csv"})
    assert csv.status_code == 200 and "M3-0001" in csv.text
    # Utilizador sem workers:export não exporta
    u = client.post("/api/users", headers=h, json={
        "username": "sem_exportar", "full_name": "Sem Exportar", "email": "sem.exportar@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": s["ct"]["id"],
    }).json()
    client.post("/api/permissions", headers=h, json={
        "user_id": u["id"], "module": "workers", "action": "read", "scope": "global",
    })
    utok = client.post("/api/auth/login", json={"username": "sem_exportar", "password": "SenhaFicticiaLonga2026!"}).json()["access_token"]
    assert client.get("/api/workers/export", headers=auth(utok)).status_code == 403
    assert client.get("/api/workers/search", headers=auth(utok), params={"id_number": "M3-BI-0001"}).status_code == 403


def test_contracts_history_and_alerts(client, admin_token):
    s = _structure(client, admin_token)
    w = client.post("/api/workers", headers=auth(admin_token), json=_worker_payload(s)).json()
    today = luanda_today()
    h = auth(admin_token)
    c1 = client.post("/api/contracts", headers=h, json={
        "worker_id": w["id"], "modality": "full_time", "contract_number": "CTR-M3-001",
        "term": "determined", "start_date": "2022-09-01", "end_date": (today + timedelta(days=10)).isoformat(),
        "contracted_function": "Professor Auxiliar", "department_id": s["ct"]["id"],
        "remuneration": 120000.50, "workload_hours": 40, "work_schedule": "Seg-Sex", "status": "active",
    })
    assert c1.status_code == 201, c1.text
    c2 = client.post("/api/contracts", headers=h, json={
        "worker_id": w["id"], "modality": "service_provision", "contract_number": "CTR-M3-000",
        "term": "determined", "start_date": "2020-01-01", "end_date": (today - timedelta(days=5)).isoformat(),
        "status": "ceased",
    })
    assert c2.status_code == 201
    contracts = client.get("/api/contracts", headers=h).json()
    assert len(contracts) == 2  # histórico preservado
    alerts = client.get("/api/alerts", headers=h).json()
    assert any(a["contract_number"] == "CTR-M3-001" for a in alerts["contracts_expiring"])
    dash = client.get("/api/dashboard", headers=h).json()
    assert dash["active_contracts"] == 1
    assert dash["expiring_contracts"] == 1


def test_documents_upload_sha256_status_and_missing(client, admin_token):
    s = _structure(client, admin_token)
    w = client.post("/api/workers", headers=auth(admin_token), json=_worker_payload(s)).json()
    h = auth(admin_token)
    # Sem documentos: BI, Fotografia, Contrato em falta
    initial = client.get("/api/worker-documents", headers=h).json()
    assert set(initial["missing"][0]["missing_types"]) == {"BI", "Fotografia", "Contrato"}
    content = b"DOCUMENTO FICTICIO M3 - INTEGRIDADE\n"
    upload = client.post("/api/documents/upload", headers=h,
                         data={"worker_id": w["id"], "doc_type": "BI", "document_number": "M3-BI-0001",
                               "issue_date": "2019-01-10", "expiry_date": (luanda_today() - timedelta(days=2)).isoformat()},
                         files={"file": ("bi_ficticio.txt", content, "text/plain")})
    assert upload.status_code == 201, upload.text
    asset = upload.json()["asset"]
    assert asset["sha256"] == hashlib.sha256(content).hexdigest()
    assert client.get(f"/api/documents/{asset['id']}", headers=h).content == content
    docs = client.get("/api/worker-documents", headers=h).json()
    doc = next(d for d in docs["items"] if d["doc_type"] == "BI")
    assert doc["calculated_status"] == "expirado" and doc["doc_status"] == "valid"
    assert "BI" not in docs["missing"][0]["missing_types"]
    dash = client.get("/api/dashboard", headers=h).json()
    assert dash["expired_documents"] == 1
    assert dash["missing_documents"] == 2  # Fotografia + Contrato
    # Edição de metadados
    upd = client.patch(f"/api/worker-documents/{doc['id']}", headers=h, json={"doc_status": "superseded"})
    assert upd.status_code == 200 and upd.json()["doc_status"] == "superseded"


def test_bank_salary_permissions_and_audit(client, admin_token, db_session):
    from app.models import AuditEvent
    s = _structure(client, admin_token)
    w = client.post("/api/workers", headers=auth(admin_token), json=_worker_payload(s)).json()
    h = auth(admin_token)
    client.post("/api/contracts", headers=h, json={
        "worker_id": w["id"], "modality": "full_time", "start_date": "2022-09-01", "remuneration": 99999.99,
    })
    u = client.post("/api/users", headers=h, json={
        "username": "rh_sem_banco", "full_name": "RH Sem Banco", "email": "rh.sem.banco@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": s["ct"]["id"],
    }).json()
    client.post("/api/permissions", headers=h, json={"user_id": u["id"], "module": "workers", "action": "read", "scope": "global"})
    utok = client.post("/api/auth/login", json={"username": "rh_sem_banco", "password": "SenhaFicticiaLonga2026!"}).json()["access_token"]
    uh = auth(utok)
    seen = client.get(f"/api/workers/{w['id']}", headers=uh).json()
    assert seen["bank_iban"] is None and seen["_bank_masked"] is True
    assert client.post("/api/permissions", headers=h, json={
        "user_id": u["id"], "module": "contracts", "action": "read", "scope": "global",
    }).status_code == 201
    assert client.get("/api/contracts", headers=uh).json()[0]["remuneration"] is None
    # Não pode alterar dados bancários
    assert client.patch(f"/api/workers/{w['id']}", headers=uh, json={"bank_iban": "AO99 FICT"}).status_code == 403
    # Relatório sem bancário nem remuneração
    rep = client.get(f"/api/workers/{w['id']}/report", headers=uh)
    assert rep.status_code == 403  # sem reports:read

    # Conceder permissões individuais
    for module, action in [("workers", "read_sensitive"), ("workers", "bank_read"),
                           ("contracts", "read"), ("contracts", "salary_read"), ("reports", "read")]:
        assert client.post("/api/permissions", headers=h, json={
            "user_id": u["id"], "module": module, "action": action, "scope": "global",
        }).status_code == 201
    seen2 = client.get(f"/api/workers/{w['id']}", headers=uh).json()
    assert seen2["bank_iban"] == "AO00 FICT M3 0000 0000 0001"
    assert client.get("/api/contracts", headers=uh).json()[0]["remuneration"] == 99999.99
    rep2 = client.get(f"/api/workers/{w['id']}/report", headers=uh)
    assert rep2.status_code == 200 and rep2.json()["permissions"]["bank"] is True
    # Auditoria registou consultas bancárias, salariais e relatório
    actions = {e.action for e in db_session.query(AuditEvent).all()}
    assert {"bank.read", "salary.read", "reports.generate"}.issubset(actions)
    # bank_update continua negado
    assert client.patch(f"/api/workers/{w['id']}", headers=uh, json={"bank_name": "Outro"}).status_code == 403
    for action in ("workers:update", "workers:bank_update"):
        module, act = action.split(":")
        assert client.post("/api/permissions", headers=h, json={
            "user_id": u["id"], "module": module, "action": act, "scope": "global",
        }).status_code == 201
    assert client.patch(f"/api/workers/{w['id']}", headers=uh, json={"bank_name": "Banco Autorizado"}).status_code == 200


def test_individual_report_json_pdf_and_dashboard(client, admin_token):
    s = _structure(client, admin_token)
    w = client.post("/api/workers", headers=auth(admin_token), json=_worker_payload(s)).json()
    h = auth(admin_token)
    up = client.post("/api/documents/upload", headers=h,
                     data={"worker_id": w["id"], "doc_type": "BI"},
                     files={"file": ("bi.txt", b"FICTICIO", "text/plain")})
    assert up.status_code == 201, up.text
    client.post("/api/academic-qualifications", headers=h, json={
        "worker_id": w["id"], "degree": "Licenciatura", "institution": "Instituto Fictício",
    })
    client.post("/api/professional-trainings", headers=h, json={
        "worker_id": w["id"], "name": "Formação Pedagógica", "duration_hours": 80,
    })
    client.post("/api/teaching-assignments", headers=h, json={
        "worker_id": w["id"], "course_id": client.post("/api/courses", headers=h, json={
            "code": "C-M3", "name": "Curso Fictício", "department_id": s["ct"]["id"],
        }).json()["id"],
        "curricular_unit_id": client.post("/api/curricular-units", headers=h, json={
            "code": "UC-M3", "name": "Matemática",
        }).json()["id"],
        "academic_year": "2026/2027",
    })
    rep = client.get(f"/api/workers/{w['id']}/report", headers=h)
    assert rep.status_code == 200, rep.text
    data = rep.json()
    assert data["identification"]["id_number"] == "M3-BI-0001"
    assert data["bank"]["bank_iban"] == "AO00 FICT M3 0000 0000 0001"
    assert len(data["contracts"]) == 0
    assert data["documents"]["missing"] == ["Fotografia", "Contrato"]
    assert len(data["academic_qualifications"]) == 1 and len(data["professional_trainings"]) == 1
    assert len(data["teaching_assignments"]) == 1
    assert len(data["movements"]) == 1
    assert data["schedules_and_leave"]["implemented"] is True  # Missão 4: secção real, sem dados inventados
    assert data["schedules_and_leave"]["schedules"] == []
    assert data["schedules_and_leave"]["leave_requests"] == []
    assert data["external_delivery"]["implemented"] is False
    assert client.get("/api/reports/deliveries", headers=h).json() == []
    pdf = client.get(f"/api/workers/{w['id']}/report.pdf", headers=h)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF" and len(pdf.content) > 1500
    dash = client.get("/api/dashboard", headers=h).json()
    assert dash["total_workers"] == 1 and dash["active_workers"] == 1
    assert dash["by_department"][s["ct"]["name"]] == 1
    assert dash["by_category"][s["cat1"]["name"]] == 1
    assert isinstance(dash["birthdays_today"], list) and isinstance(dash["birthdays_week"], list)


def test_sync_compatibility_with_new_fields_and_bank_filtering(client, admin_token):
    s = _structure(client, admin_token)
    w = client.post("/api/workers", headers=auth(admin_token), json=_worker_payload(s)).json()
    boot = client.get("/api/sync/bootstrap", headers=auth(admin_token)).json()
    assert "marital_status" in boot["snapshot"]["workers"][0]
    assert "remuneration" in boot["snapshot"]["contracts"][0] if boot["snapshot"]["contracts"] else True
    u = client.post("/api/users", headers=auth(admin_token), json={
        "username": "sync_sem_banco", "full_name": "Sync Sem Banco", "email": "sync.sem.banco@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!", "department_id": s["ct"]["id"],
    }).json()
    for module, action in [("workers", "read"), ("workers", "create"), ("sync", "read"), ("sync", "create")]:
        client.post("/api/permissions", headers=auth(admin_token), json={
            "user_id": u["id"], "module": module, "action": action, "scope": "global",
        })
    utok = client.post("/api/auth/login", json={"username": "sync_sem_banco", "password": "SenhaFicticiaLonga2026!"}).json()["access_token"]
    res = client.post("/api/sync/push", headers=auth(utok), json={"events": [{
        "event_id": "m3-evt-bank-0001", "entity": "workers", "operation": "create",
        "payload": {
            "employee_no": "M3-SYNC", "full_name": "Sintético Sync", "sex": "F",
            "department_id": s["ct"]["id"], "bank_iban": "NAO-DEVE-GRAVAR", "phone": "+244900000999",
        },
    }]}).json()
    assert res["results"][0]["status"] == "applied"
    stored = next(x for x in client.get("/api/workers", headers=auth(admin_token)).json() if x["employee_no"] == "M3-SYNC")
    assert stored["bank_iban"] is None and stored["phone"] is None  # sem read_sensitive
    assert client.get("/api/audit/verify", headers=auth(admin_token)).json()["valid"] is True
