"""Comandos administrativos: bootstrap, dados fictícios de demonstração, licença e auditoria."""
from __future__ import annotations

import argparse
import getpass
import os
import sys
from datetime import date, timedelta

from sqlalchemy import select

from .audit import record_audit, verify_audit_chain
from .database import Base, SessionLocal, engine
from .deps import effective_license, utcnow
from .models import (
    AcademicQualification, Category, Contract, Course, CurricularUnit, Department,
    PlatformLicense, ProfessionalTraining, Sector, TeachingAssignment, User,
    Worker, WorkerDocument, WorkerMovement,
)
from .security import hash_password

DEMO_PASSWORD_ENV = "ISP_RH_ADMIN_PASSWORD"


def bootstrap_admin(username: str, full_name: str, email: str, password: str | None) -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        if db.execute(select(User.id).limit(1)).scalar_one_or_none():
            print("Já existe pelo menos um utilizador; bootstrap ignorado.")
            return
        pwd = password or os.environ.get(DEMO_PASSWORD_ENV)
        if not pwd:
            pwd = getpass.getpass("Palavra-passe do Administrador Principal (mín. 10 caracteres): ")
        if len(pwd) < 10:
            raise SystemExit("A palavra-passe deve ter pelo menos 10 caracteres")
        admin = User(
            username=username, full_name=full_name, email=email.lower(),
            password_hash=hash_password(pwd), is_superadmin=True, is_active=True,
        )
        db.add(admin)
        db.flush()
        now = utcnow()
        db.add(PlatformLicense(
            kind="demo_7d", issued_to="ISP Jean Piaget de Benguela", issued_by=admin.id,
            starts_at=now, expires_at=now + timedelta(days=7), status="active",
            notes="Licença de demonstração de 7 dias",
        ))
        record_audit(db, actor=admin, action="cli.bootstrap_admin", module="auth",
                     after={"username": username, "license_days": 7}, device_id="cli")
        db.commit()
        print(f"Administrador Principal criado: {username} | licença de demonstração: 7 dias")


def seed_demo() -> None:
    """Apenas dados sintéticos (nomes fictícios, sem qualquer dado pessoal real)."""
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        if db.execute(select(Department.id).limit(1)).scalar_one_or_none():
            print("Catálogos já têm dados; seed ignorado (não duplicar).")
            return
        deps = {
            "RH": Department(code="RH", name="Recursos Humanos"),
            "CT": Department(code="CT", name="Ciências e Tecnologias"),
            "CESH": Department(code="CESH", name="Ciências Económicas, Sociais e Humanas"),
            "ACAD": Department(code="ACAD", name="Secretaria Académica"),
            "FIN": Department(code="FIN", name="Financeiro"),
        }
        db.add_all(deps.values())
        db.flush()
        sectors = [
            Sector(code="RH-01", name="Pessoal e Recrutamento", department_id=deps["RH"].id),
            Sector(code="CT-01", name="Matemática e Informática", department_id=deps["CT"].id),
            Sector(code="CESH-01", name="Economia e Gestão", department_id=deps["CESH"].id),
            Sector(code="ACAD-01", name="Registo e Inscrições", department_id=deps["ACAD"].id),
        ]
        cats = [
            Category(code="CAT-01", name="Professor Auxiliar"),
            Category(code="CAT-02", name="Professor Associado"),
            Category(code="CAT-03", name="Técnico Superior"),
            Category(code="CAT-04", name="Assistente Administrativo"),
        ]
        db.add_all(sectors + cats)
        db.flush()
        courses = [
            Course(code="CUR-REF", name="Refinação (Ciências e Tecnologias)", department_id=deps["CT"].id),
            Course(code="CUR-ECO", name="Economia (CESH)", department_id=deps["CESH"].id),
            Course(code="CUR-INF", name="Informática (Ciências e Tecnologias)", department_id=deps["CT"].id),
        ]
        ucs = [
            CurricularUnit(code="UC-MAT", name="Matemática"),
            CurricularUnit(code="UC-ALG", name="Álgebra Linear"),
            CurricularUnit(code="UC-eco", name="Introdução à Economia"),
            CurricularUnit(code="UC-PROG", name="Programação"),
        ]
        db.add_all(courses + ucs)
        db.flush()

        # Trabalhadores fictícios (nomes inventados exclusivamente para demonstração)
        today = date.today()
        w1 = Worker(
            employee_no="DEMO-0001", full_name="Trabalhador Fictício Alfa", sex="M",
            birth_date=date(1988, 4, 12), naturality="Benguela (fictício)", nationality="Angolana (fictício)",
            marital_status="casado", phone="+244 900 000 001", phone_alt="+244 900 000 011",
            whatsapp="+244 900 000 001", email="alfa.ficticio@isp-demo.org",
            personal_email="alfa.pessoal@isp-demo.org", institutional_email="alfa@institucional.isp-demo.org",
            province="Benguela", municipality="Benguela", address="Morada fictícia n.º 1",
            emergency_contact="Contacto Fictício 001", emergency_relation="cônjuge",
            id_type="BI (fictício)", id_number="DEMO-BI-0001", id_issue_date=date(2018, 3, 10),
            id_expiry_date=date(2028, 3, 10), id_issuer="Emissão Fictícia", id_issue_place="Benguela (fictício)",
            agent_no="AG-FICT-001", contractual_regime="Efectivo",
            academic_qualification="Licenciatura", academic_formation="Matemática (fictício)",
            professional_training="Formação Pedagógica (fictícia)", specialty="Matemática",
            bank_name="Banco FictícioDemo", bank_account_holder="Trabalhador Fictício Alfa",
            bank_iban="AO00 FICT 0000 0000 0000 0001", bank_other="Não aplicável (fictício)",
            department_id=deps["CT"].id, sector_id=sectors[1].id, category_id=cats[0].id,
            job_function="Professor Auxiliar", admission_date=date(2020, 9, 1), employment_status="active",
            notes="Registo sintético para demonstração",
        )
        w2 = Worker(
            employee_no="DEMO-0002", full_name="Trabalhadora Fictícia Beta", sex="F",
            birth_date=date(1992, 11, 3), naturality="Lobito (fictício)", nationality="Angolana (fictício)",
            marital_status="solteiro", phone="+244 900 000 002", email="beta.ficticia@isp-demo.org",
            institutional_email="beta@institucional.isp-demo.org",
            province="Benguela", municipality="Lobito", address="Morada fictícia n.º 2",
            emergency_contact="Contacto Fictício 002", emergency_relation="irmão",
            id_type="BI (fictício)", id_number="DEMO-BI-0002", id_issue_date=date(2019, 6, 1),
            id_expiry_date=date(2026, 12, 5), id_issuer="Emissão Fictícia", id_issue_place="Lobito (fictício)",
            agent_no="AG-FICT-002", contractual_regime="Efectivo a tempo parcial",
            academic_qualification="Bacharelato", specialty="Gestão de Pessoal",
            department_id=deps["RH"].id, sector_id=sectors[0].id, category_id=cats[2].id,
            job_function="Técnica Superior de RH", admission_date=date(2022, 2, 15), employment_status="active",
            notes="Registo sintético para demonstração",
        )
        w3 = Worker(
            employee_no="DEMO-0003", full_name="Colaborador Fictício Gama", sex="M",
            birth_date=date(1995, 12, 27), naturality="Benguela (fictício)", nationality="Angolana (fictício)",
            marital_status="solteiro", phone="+244 900 000 003",
            id_type="BI (fictício)", id_number="DEMO-BI-0003", id_issue_date=date(2020, 1, 15),
            id_expiry_date=date(2030, 1, 15), id_issuer="Emissão Fictícia", id_issue_place="Benguela (fictício)",
            contractual_regime="Prestação de serviços",
            department_id=deps["FIN"].id, category_id=cats[3].id, job_function="Assistente Administrativo",
            admission_date=today - timedelta(days=300), employment_status="active",
            notes="Registo sintético com contrato a expirar e documentos em falta",
        )
        db.add_all([w1, w2, w3])
        db.flush()

        db.add_all([
            Contract(worker_id=w1.id, modality="full_time", contract_type="Contrato de trabalho",
                     contract_number="DEMO-CTR-001", term="indeterminate", start_date=date(2020, 9, 1),
                     contracted_function="Professor Auxiliar", department_id=deps["CT"].id,
                     remuneration=125000.00, workload_hours=40, work_schedule="Seg-Sex 08:00-16:00",
                     status="active", notes="Sintético"),
            Contract(worker_id=w2.id, modality="part_time", contract_type="Contrato de trabalho",
                     contract_number="DEMO-CTR-002", term="determined", start_date=date(2022, 2, 15),
                     end_date=date(2027, 2, 14), contracted_function="Técnica Superior de RH",
                     department_id=deps["RH"].id, remuneration=85000.00, workload_hours=20,
                     status="active", notes="Sintético"),
            Contract(worker_id=w3.id, modality="service_provision", contract_type="Prestação de serviços",
                     contract_number="DEMO-CTR-003", term="determined", start_date=today - timedelta(days=300),
                     end_date=today + timedelta(days=15), contracted_function="Assistente Administrativo",
                     department_id=deps["FIN"].id, remuneration=60000.00, workload_hours=40,
                     status="active", notes="Contrato sintético próximo do fim"),
            Contract(worker_id=w3.id, modality="service_provision", contract_type="Prestação de serviços",
                     contract_number="DEMO-CTR-000", term="determined", start_date=today - timedelta(days=500),
                     end_date=today - timedelta(days=130), status="ceased",
                     notes="Contrato anterior sintético (histórico)"),
        ])
        db.add_all([
            WorkerDocument(worker_id=w1.id, doc_type="BI", document_number="DEMO-BI-0001",
                           issue_date=date(2018, 3, 10), expiry_date=date(2028, 3, 10), doc_status="valid"),
            WorkerDocument(worker_id=w1.id, doc_type="Fotografia", doc_status="valid"),
            WorkerDocument(worker_id=w1.id, doc_type="Contrato", document_number="DEMO-CTR-001", doc_status="valid"),
            WorkerDocument(worker_id=w1.id, doc_type="Certificado académico",
                           issue_date=date(2015, 7, 1), doc_status="valid"),
            WorkerDocument(worker_id=w2.id, doc_type="BI", document_number="DEMO-BI-0002",
                           issue_date=date(2019, 6, 1), expiry_date=date(2026, 12, 5), doc_status="valid"),
            WorkerDocument(worker_id=w2.id, doc_type="Fotografia", doc_status="valid"),
            WorkerDocument(worker_id=w2.id, doc_type="Contrato", document_number="DEMO-CTR-002", doc_status="valid"),
            WorkerDocument(worker_id=w3.id, doc_type="BI", document_number="DEMO-BI-0003",
                           issue_date=date(2020, 1, 15), expiry_date=date(2030, 1, 15), doc_status="valid"),
            WorkerDocument(worker_id=w3.id, doc_type="Contrato", document_number="DEMO-CTR-003", doc_status="valid"),
        ])
        db.add_all([
            AcademicQualification(worker_id=w1.id, degree="Licenciatura",
                                  institution="Instituto Fictício de Ensino Superior", course="Matemática",
                                  country="Angola", end_date=date(2015, 7, 1)),
            AcademicQualification(worker_id=w2.id, degree="Bacharelato",
                                  institution="Instituto Fictício de Gestão", course="Gestão de Pessoal",
                                  country="Angola", end_date=date(2016, 7, 1)),
            ProfessionalTraining(worker_id=w1.id, name="Formação Pedagógica",
                                 institution="Centro Fictício de Formação", area="Docência",
                                 duration_hours=120, completion_date=date(2021, 8, 20)),
        ])
        db.add_all([
            WorkerMovement(worker_id=w1.id, movement_date=date(2020, 9, 1),
                           movement_type="admissão", reason="Admissão sintética",
                           to_department_id=deps["CT"].id, to_category_id=cats[0].id,
                           to_status="active", to_situation="Admissão no departamento CT"),
            WorkerMovement(worker_id=w2.id, movement_date=date(2022, 2, 15),
                           movement_type="admissão", reason="Admissão sintética",
                           to_department_id=deps["RH"].id, to_category_id=cats[2].id,
                           to_status="active", to_situation="Admissão no departamento RH"),
            WorkerMovement(worker_id=w3.id, movement_date=today - timedelta(days=300),
                           movement_type="admissão", reason="Admissão sintética",
                           to_department_id=deps["FIN"].id, to_status="active"),
        ])
        # Docente vinculado a Ciências e Tecnologias lecciona em cursos de CT e CESH,
        # incluindo a mesma UC (Matemática) em dois cursos diferentes.
        db.add_all([
            TeachingAssignment(worker_id=w1.id, course_id=courses[0].id, curricular_unit_id=ucs[0].id,
                               academic_year="2026/2027", semester="1", class_name="A", workload_hours=60,
                               role="Regente", is_active=True),
            TeachingAssignment(worker_id=w1.id, course_id=courses[1].id, curricular_unit_id=ucs[0].id,
                               academic_year="2026/2027", semester="1", class_name="B", workload_hours=45,
                               role="Regente", is_active=True),
            TeachingAssignment(worker_id=w1.id, course_id=courses[2].id, curricular_unit_id=ucs[3].id,
                               academic_year="2026/2027", semester="2", class_name="A", workload_hours=45,
                               role="Regente", is_active=True),
        ])
        db.add(WorkerMovement(
            worker_id=w1.id, movement_date=date(2023, 9, 1),
            movement_type="transferência de departamento",
            from_department_id=deps["ACAD"].id, to_department_id=deps["CT"].id,
            reason="Transferência sintética; vínculo preservado",
        ))
        admin = db.execute(select(User).where(User.is_superadmin.is_(True)).limit(1)).scalar_one_or_none()
        record_audit(db, actor=admin, action="cli.seed_demo", module="data", device_id="cli",
                     after={"departments": len(deps), "workers": 3, "teaching_assignments": 3,
                            "contracts": 4, "documents": 9})
        db.commit()
        print("Dados fictícios inseridos: 5 departamentos, 4 sectores, 4 categorias, 3 cursos, 4 UCs, 3 trabalhadores, 4 contratos, 9 documentos, 2 formações académicas, 1 formação profissional, 4 movimentos, 3 atribuições lectivas.")


def seed_m4() -> None:
    """Dados sintéticos da Missão 4 (horários, férias e agregação pedagógica)."""
    from datetime import timedelta
    from .models import LeaveBalance, LeaveRequest, PedagogicalRecord, WorkSchedule
    from .personnel import luanda_today
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        if db.execute(select(WorkSchedule.id).limit(1)).scalar_one_or_none():
            print("Dados M4 já existem; seed ignorado.")
            return
        w1 = db.execute(select(Worker).where(Worker.employee_no == "DEMO-0001")).scalar_one_or_none()
        if w1 is None:
            raise SystemExit("Executar primeiro: python -m app.cli seed-demo")
        today = luanda_today()
        db.add_all([
            WorkSchedule(worker_id=w1.id, weekday="segunda", start_time="08:00", end_time="16:00",
                         break_minutes=60, effective_from=today - timedelta(days=120),
                         schedule_type="normal", change_reason="Horário inicial sintético"),
            WorkSchedule(worker_id=w1.id, weekday="terça", start_time="08:00", end_time="16:00",
                         break_minutes=60, effective_from=today - timedelta(days=120),
                         schedule_type="normal", change_reason="Horário inicial sintético"),
            LeaveBalance(worker_id=w1.id, reference_year=today.year, entitled_days=22, carried_over_days=2),
            LeaveRequest(worker_id=w1.id, reference_year=today.year, kind="vacation",
                         start_date=today + timedelta(days=20), end_date=today + timedelta(days=24),
                         days_requested=5, contact_during_leave="+244 900 000 001",
                         reason="Férias sintéticas de demonstração", status="pending_chief"),
            PedagogicalRecord(worker_id=w1.id, aggregation_status="Em curso",
                              recognition_status="Não aplicável",
                              institution="Instituto Fictício de Agregação",
                              document_number="FICT-AGG-001", document_date=today - timedelta(days=30)),
        ])
        admin = db.execute(select(User).where(User.is_superadmin.is_(True)).limit(1)).scalar_one_or_none()
        record_audit(db, actor=admin, action="cli.seed_m4", module="data", device_id="cli",
                     after={"schedules": 2, "leave_balances": 1, "leave_requests": 1, "pedagogical_records": 1})
        db.commit()
        print("Dados sintéticos M4 inseridos: 2 horários, 1 saldo, 1 pedido de férias pendente, 1 registo pedagógico.")


def expire_license() -> None:
    with SessionLocal() as db:
        lic, state = effective_license(db)
        if lic is None:
            raise SystemExit("Sem licença activa")
        lic.expires_at = utcnow() - timedelta(minutes=1)
        record_audit(db, action="cli.expire_license", module="licenses", entity_id=lic.id,
                     after={"previous_state": state, "new_expires_at": lic.expires_at.isoformat()}, device_id="cli")
        db.commit()
        print(f"Licença {lic.id} expirada para teste. Nenhum dado foi apagado.")


def verify_audit() -> None:
    with SessionLocal() as db:
        ok, count, error = verify_audit_chain(db)
        print(f"Auditoria: válida={ok}, eventos={count}, erro={error}")
        if not ok:
            sys.exit(1)


def backup_cmd() -> None:
    from .backup import create_backup
    m = create_backup()
    print(f"Backup cifrado criado: {m['file']} ({m['cipher_bytes']:,} bytes, SHA-256 {m['sha256_ciphertext'][:16]}…)")


def backup_verify_cmd(file_path: str) -> None:
    from pathlib import Path
    from .backup import verify_backup
    info = verify_backup(Path(file_path))
    print(f"Backup válido={info['valid']} · bytes={info['plain_bytes']:,} · "
          f"integridade={info.get('integrity_check', '—')} · tabelas={info.get('tables', '—')}")


def restore_cmd(file_path: str, target: str | None = None) -> None:
    from pathlib import Path
    from .backup import restore_backup
    r = restore_backup(Path(file_path), target)
    print(f"Restauro concluído: {r['database_type']} · integridade={r.get('integrity_check', '—')} · "
          f"tabelas={r.get('tables', '—')} · destino={r.get('target', 'PostgreSQL')}")


def main() -> None:
    parser = argparse.ArgumentParser(description="ISP RH — comandos administrativos")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("bootstrap-admin")
    p.add_argument("--username", default="admin")
    p.add_argument("--full-name", default="Administrador Principal (Demo)")
    p.add_argument("--email", default="admin.demo@isp-demo.org")
    p.add_argument("--password", default=None, help="Opcional; usar ISP_RH_ADMIN_PASSWORD ou prompt")
    sub.add_parser("seed-demo")
    sub.add_parser("seed-m4")
    sub.add_parser("expire-license")
    sub.add_parser("audit-verify")
    sub.add_parser("backup")
    p = sub.add_parser("backup-verify")
    p.add_argument("--file", required=True)
    p = sub.add_parser("restore")
    p.add_argument("--file", required=True)
    p.add_argument("--target", default=None)
    args = parser.parse_args()
    if args.cmd == "backup":
        backup_cmd()
    elif args.cmd == "backup-verify":
        backup_verify_cmd(args.file)
    elif args.cmd == "restore":
        restore_cmd(args.file, args.target)
    elif args.cmd == "bootstrap-admin":
        bootstrap_admin(args.username, args.full_name, args.email, args.password)
    elif args.cmd == "seed-demo":
        seed_demo()
    elif args.cmd == "seed-m4":
        seed_m4()
    elif args.cmd == "expire-license":
        expire_license()
    elif args.cmd == "audit-verify":
        verify_audit()


if __name__ == "__main__":
    main()
