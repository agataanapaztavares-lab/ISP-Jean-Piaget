"""Modelo de dados relacional (PostgreSQL central / SQLite de desenvolvimento)."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class SyncBase:
    """Toda entidade editável tem identificador estável, versão e exclusão lógica."""

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    origin_node: Mapped[str] = mapped_column(String(64), nullable=False, default="server")


# ---------------------------------------------------------------------------
# Segurança e governança
# ---------------------------------------------------------------------------
class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    username: Mapped[str] = mapped_column(String(80), nullable=False, unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    email: Mapped[str] = mapped_column(String(160), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_superadmin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    department_id: Mapped[str | None] = mapped_column(ForeignKey("departments.id"), nullable=True)
    failed_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    totp_secret: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class Permission(Base):
    """Permissão individual por utilizador, módulo, operação e âmbito departamental."""

    __tablename__ = "permissions"
    # Uma única permissão efetiva por (utilizador, módulo, ação); o âmbito é reatribuído na mesma linha.
    __table_args__ = (UniqueConstraint("user_id", "module", "action", name="uq_permission"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    module: Mapped[str] = mapped_column(String(60), nullable=False)
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    scope: Mapped[str] = mapped_column(String(20), nullable=False, default="department")  # global | department | self
    scope_key: Mapped[str] = mapped_column(String(80), nullable=False, default="*")  # * ou lista de IDs separada por ','
    granted_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    device_id: Mapped[str] = mapped_column(String(64), nullable=False, default="web")
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditEvent(Base):
    """Trilho imutável com encadeamento por hash."""

    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_created", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, unique=True, index=True)
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actor_username: Mapped[str] = mapped_column(String(80), nullable=False, default="anonymous")
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    module: Mapped[str] = mapped_column(String(60), nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(60), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    result: Mapped[str] = mapped_column(String(20), nullable=False, default="success")  # success | denied | error
    before_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    after_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    device_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    offline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="0" * 64)
    hash: Mapped[str] = mapped_column(String(64), nullable=False, default="0" * 64)


class PlatformLicense(Base):
    __tablename__ = "platform_licenses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    kind: Mapped[str] = mapped_column(String(40), nullable=False, default="demo_7d")
    issued_to: Mapped[str] = mapped_column(String(160), nullable=False, default="ISP Jean Piaget de Benguela")
    issued_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")  # active | suspended | revoked | expired
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


# ---------------------------------------------------------------------------
# Estrutura institucional (catálogos desactiváveis, nunca apagados fisicamente)
# ---------------------------------------------------------------------------
class Department(SyncBase, Base):
    __tablename__ = "departments"

    code: Mapped[str] = mapped_column(String(30), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class Sector(SyncBase, Base):
    __tablename__ = "sectors"

    code: Mapped[str] = mapped_column(String(30), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    department_id: Mapped[str] = mapped_column(ForeignKey("departments.id"), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class Category(SyncBase, Base):
    __tablename__ = "categories"

    code: Mapped[str] = mapped_column(String(30), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


# ---------------------------------------------------------------------------
# Trabalhadores, contratos, documentos e movimentos
# ---------------------------------------------------------------------------
class Worker(SyncBase, Base):
    __tablename__ = "workers"
    __table_args__ = (
        UniqueConstraint("employee_no", name="uq_worker_employee_no"),
        Index("uq_worker_id_number", "id_number", unique=True),
        Index("ix_worker_department", "department_id"),
    )

    # A. Identificação pessoal
    employee_no: Mapped[str] = mapped_column(String(40), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    sex: Mapped[str] = mapped_column(String(1), nullable=False)  # M | F
    birth_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    naturality: Mapped[str | None] = mapped_column(String(120), nullable=True)
    nationality: Mapped[str | None] = mapped_column(String(80), nullable=True)
    marital_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    photo_asset_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    id_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    id_number: Mapped[str | None] = mapped_column(String(60), nullable=True)
    id_issue_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    id_expiry_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    id_issuer: Mapped[str | None] = mapped_column(String(120), nullable=True)
    id_issue_place: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # B. Contactos e residência (sensíveis)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    phone_alt: Mapped[str | None] = mapped_column(String(40), nullable=True)
    whatsapp: Mapped[str | None] = mapped_column(String(40), nullable=True)
    email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    personal_email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    institutional_email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    province: Mapped[str | None] = mapped_column(String(100), nullable=True)
    municipality: Mapped[str | None] = mapped_column(String(100), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    emergency_contact: Mapped[str | None] = mapped_column(String(160), nullable=True)
    emergency_relation: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # C. Dados profissionais
    agent_no: Mapped[str | None] = mapped_column(String(40), nullable=True)
    department_id: Mapped[str] = mapped_column(ForeignKey("departments.id"), nullable=False, index=True)
    sector_id: Mapped[str | None] = mapped_column(ForeignKey("sectors.id"), nullable=True)
    category_id: Mapped[str | None] = mapped_column(ForeignKey("categories.id"), nullable=True)
    job_function: Mapped[str | None] = mapped_column(String(160), nullable=True)
    admission_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    employment_status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")  # active | suspended | ceased
    contractual_regime: Mapped[str | None] = mapped_column(String(60), nullable=True)
    academic_qualification: Mapped[str | None] = mapped_column(String(140), nullable=True)
    academic_formation: Mapped[str | None] = mapped_column(Text, nullable=True)
    professional_training: Mapped[str | None] = mapped_column(Text, nullable=True)
    specialty: Mapped[str | None] = mapped_column(String(160), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # D. Dados bancários (permissão específica)
    bank_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    bank_account_holder: Mapped[str | None] = mapped_column(String(160), nullable=True)
    bank_iban: Mapped[str | None] = mapped_column(String(80), nullable=True)
    bank_other: Mapped[str | None] = mapped_column(Text, nullable=True)
    bank_details: Mapped[str | None] = mapped_column(Text, nullable=True)  # compatibilidade Missão 2


class Contract(SyncBase, Base):
    __tablename__ = "contracts"

    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.id"), nullable=False, index=True)
    modality: Mapped[str] = mapped_column(String(30), nullable=False)  # full_time | part_time | service_provision
    contract_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    contract_number: Mapped[str | None] = mapped_column(String(60), nullable=True)
    term: Mapped[str] = mapped_column(String(20), nullable=False, default="indeterminate")  # determined | indeterminate
    start_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    end_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    contracted_function: Mapped[str | None] = mapped_column(String(160), nullable=True)
    department_id: Mapped[str | None] = mapped_column(ForeignKey("departments.id"), nullable=True)
    remuneration: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)  # acesso restrito
    workload_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    work_schedule: Mapped[str | None] = mapped_column(String(160), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")  # active | suspended | ceased
    asset_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class WorkerMovement(SyncBase, Base):
    __tablename__ = "worker_movements"

    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.id"), nullable=False, index=True)
    movement_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    from_department_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    to_department_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    from_sector_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    to_sector_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    movement_type: Mapped[str] = mapped_column(String(40), nullable=False, default="transferência")
    from_situation: Mapped[str | None] = mapped_column(String(255), nullable=True)
    to_situation: Mapped[str | None] = mapped_column(String(255), nullable=True)
    from_category_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    to_category_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    from_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    to_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    to_function: Mapped[str | None] = mapped_column(String(160), nullable=True)
    job_function: Mapped[str | None] = mapped_column(String(160), nullable=True)
    reason: Mapped[str] = mapped_column(String(120), nullable=False, default="Registo de movimento")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class Course(SyncBase, Base):
    __tablename__ = "courses"

    code: Mapped[str] = mapped_column(String(30), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    department_id: Mapped[str] = mapped_column(ForeignKey("departments.id"), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class CurricularUnit(SyncBase, Base):
    __tablename__ = "curricular_units"

    code: Mapped[str] = mapped_column(String(30), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class TeachingAssignment(SyncBase, Base):
    """Lecção independente do departamento de vínculo do docente."""

    __tablename__ = "teaching_assignments"

    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.id"), nullable=False, index=True)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id"), nullable=False, index=True)
    curricular_unit_id: Mapped[str] = mapped_column(ForeignKey("curricular_units.id"), nullable=False)
    academic_year: Mapped[str] = mapped_column(String(20), nullable=False)
    semester: Mapped[str] = mapped_column(String(10), nullable=False, default="1")
    class_name: Mapped[str | None] = mapped_column(String(60), nullable=True)
    workload_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    role: Mapped[str | None] = mapped_column(String(80), nullable=True)
    start_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class DocumentAsset(Base):
    """Conteúdo endereçado por SHA-256 em armazenamento privado controlado."""

    __tablename__ = "document_assets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False)
    sensitive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    uploaded_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class WorkerDocument(SyncBase, Base):
    __tablename__ = "worker_documents"

    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.id"), nullable=False, index=True)
    doc_type: Mapped[str] = mapped_column(String(80), nullable=False)
    document_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    issue_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    asset_id: Mapped[str | None] = mapped_column(ForeignKey("document_assets.id"), nullable=True)
    doc_status: Mapped[str] = mapped_column(String(20), nullable=False, default="valid")  # valid | expired | superseded
    uploaded_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class AcademicQualification(SyncBase, Base):
    """Formação académica múltipla por trabalhador (relatório individual)."""

    __tablename__ = "academic_qualifications"

    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.id"), nullable=False, index=True)
    degree: Mapped[str] = mapped_column(String(160), nullable=False)
    institution: Mapped[str | None] = mapped_column(String(200), nullable=True)
    course: Mapped[str | None] = mapped_column(String(200), nullable=True)
    country: Mapped[str | None] = mapped_column(String(80), nullable=True)
    start_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    asset_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class ProfessionalTraining(SyncBase, Base):
    """Formação profissional múltipla por trabalhador (relatório individual)."""

    __tablename__ = "professional_trainings"

    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    institution: Mapped[str | None] = mapped_column(String(200), nullable=True)
    area: Mapped[str | None] = mapped_column(String(120), nullable=True)
    duration_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    asset_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class ReportDelivery(Base):
    """Estrutura preparada para registo de envio; sem envios simulados."""

    __tablename__ = "report_deliveries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.id"), nullable=False, index=True)
    channel: Mapped[str] = mapped_column(String(30), nullable=False)  # whatsapp | email
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending_integration")
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


# ---------------------------------------------------------------------------
# Sincronização
# ---------------------------------------------------------------------------
class SyncEvent(Base):
    """Registo idempotente de alterações aplicadas no servidor."""

    __tablename__ = "sync_events"
    __table_args__ = (Index("ix_sync_events_cursor", "cursor_seq"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    event_id: Mapped[str] = mapped_column(String(80), nullable=False, unique=True, index=True)
    cursor_seq: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    entity: Mapped[str] = mapped_column(String(60), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    operation: Mapped[str] = mapped_column(String(20), nullable=False)  # create | update | delete
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    device_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class WorkSchedule(SyncBase, Base):
    """Horário de trabalho com vigência e histórico de alterações preservado."""

    __tablename__ = "work_schedules"

    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.id"), nullable=False, index=True)
    weekday: Mapped[str] = mapped_column(String(20), nullable=False)  # segunda..domingo | seg_sab
    start_time: Mapped[str] = mapped_column(String(5), nullable=False)  # HH:MM
    end_time: Mapped[str] = mapped_column(String(5), nullable=False)
    break_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    effective_from: Mapped[datetime] = mapped_column(Date, nullable=False)
    effective_to: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    schedule_type: Mapped[str] = mapped_column(String(40), nullable=False, default="normal")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    changed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    change_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class LeaveBalance(SyncBase, Base):
    """Saldo anual de férias por trabalhador e ano de referência."""

    __tablename__ = "leave_balances"
    __table_args__ = (UniqueConstraint("worker_id", "reference_year", name="uq_leave_balance_year"),)

    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.id"), nullable=False, index=True)
    reference_year: Mapped[int] = mapped_column(Integer, nullable=False)
    entitled_days: Mapped[int] = mapped_column(Integer, nullable=False, default=22)
    carried_over_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class LeaveRequest(SyncBase, Base):
    """Férias, licenças e ausências com fluxo de parecer/aprovação configurável."""

    __tablename__ = "leave_requests"

    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.id"), nullable=False, index=True)
    reference_year: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # vacation | license | absence
    start_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    end_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    days_requested: Mapped[int] = mapped_column(Integer, nullable=False)
    contact_during_leave: Mapped[str | None] = mapped_column(String(160), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    document_asset_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending_chief")
    chief_decision: Mapped[str | None] = mapped_column(String(20), nullable=True)
    chief_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    rh_decision: Mapped[str | None] = mapped_column(String(20), nullable=True)
    rh_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    direction_decision: Mapped[str | None] = mapped_column(String(20), nullable=True)
    direction_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class PedagogicalRecord(SyncBase, Base):
    """Agregação pedagógica e reconhecimento de estudos do docente."""

    __tablename__ = "pedagogical_records"

    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.id"), nullable=False, unique=True, index=True)
    aggregation_status: Mapped[str] = mapped_column(String(20), nullable=False, default="Não")
    recognition_status: Mapped[str] = mapped_column(String(20), nullable=False, default="Não aplicável")
    institution: Mapped[str | None] = mapped_column(String(200), nullable=True)
    document_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    document_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    asset_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


ENTITY_MODELS: dict[str, type] = {
    "departments": Department,
    "sectors": Sector,
    "categories": Category,
    "workers": Worker,
    "contracts": Contract,
    "courses": Course,
    "curricular_units": CurricularUnit,
    "teaching_assignments": TeachingAssignment,
    "worker_movements": WorkerMovement,
    "worker_documents": WorkerDocument,
    "academic_qualifications": AcademicQualification,
    "professional_trainings": ProfessionalTraining,
    "work_schedules": WorkSchedule,
    "leave_balances": LeaveBalance,
    "leave_requests": LeaveRequest,
    "pedagogical_records": PedagogicalRecord,
}

# Campos sensíveis por entidade: exigem permissão <module>:read_sensitive
SENSITIVE_FIELDS: dict[str, set[str]] = {
    "workers": {
        "phone", "phone_alt", "whatsapp", "email", "personal_email", "institutional_email",
        "province", "municipality", "address", "emergency_contact", "emergency_relation",
        "id_type", "id_number", "id_issuer", "id_issue_date", "id_expiry_date", "id_issue_place",
        "photo_asset_id", "bank_details",
    },
    "worker_documents": {"document_number", "asset_id"},
    "contracts": {"contract_number", "notes"},
    "leave_requests": {"contact_during_leave", "reason", "document_asset_id"},
    "work_schedules": {"change_reason", "notes"},
}

# Subconjuntos com permissão dedicada (Missão 3 §10)
BANK_FIELDS: set[str] = {
    "bank_name", "bank_account_holder", "bank_iban", "bank_other", "bank_details",
}
SALARY_FIELDS: set[str] = {"remuneration"}

DOCUMENT_TYPES = [
    "BI", "Fotografia", "Certificado académico", "Certificado profissional",
    "Contrato", "Declaração", "Currículo", "Outro",
]
REQUIRED_DOC_TYPES = ["BI", "Fotografia", "Contrato"]
MOVEMENT_TYPES = [
    "admissão", "transferência de departamento", "mudança de categoria",
    "alteração de função", "alteração contratual", "promoção",
    "suspensão", "cessação de funções", "reintegração",
]
