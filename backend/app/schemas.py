"""Esquemas de entrada (Pydantic v2)."""
from __future__ import annotations

from datetime import date
from typing import Literal
from pydantic import BaseModel, ConfigDict, EmailStr, Field, create_model, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginIn(StrictModel):
    username: str = Field(min_length=2, max_length=80)
    password: str = Field(min_length=6, max_length=256)
    device_id: str = Field(default="web", max_length=64)


class RefreshIn(StrictModel):
    refresh_token: str


class LogoutIn(StrictModel):
    refresh_token: str | None = None


class MfaSetupIn(StrictModel):
    password: str


class MfaEnableIn(StrictModel):
    code: str = Field(min_length=6, max_length=8)


class MfaDisableIn(StrictModel):
    password: str
    code: str = Field(min_length=6, max_length=8)


class MfaVerifyIn(StrictModel):
    mfa_ticket: str
    code: str = Field(min_length=6, max_length=8)
    device_id: str = Field(default="web", max_length=64)


class BootstrapIn(StrictModel):
    bootstrap_token: str
    username: str = Field(min_length=2, max_length=80)
    full_name: str = Field(min_length=2, max_length=160)
    email: EmailStr
    password: str = Field(min_length=10, max_length=256)


class UserCreateIn(StrictModel):
    username: str = Field(min_length=2, max_length=80)
    full_name: str = Field(min_length=2, max_length=160)
    email: EmailStr
    password: str = Field(min_length=10, max_length=256)
    is_superadmin: bool = False
    is_active: bool = True
    department_id: str | None = None


class UserUpdateIn(StrictModel):
    full_name: str | None = None
    email: EmailStr | None = None
    password: str | None = Field(default=None, min_length=10, max_length=256)
    is_active: bool | None = None
    is_superadmin: bool | None = None
    department_id: str | None = None


class PermissionIn(StrictModel):
    user_id: str
    module: str
    action: str
    # O âmbito é obrigatório; em department o scope_key tem de ser explícito ('*' ou IDs).
    scope: Literal["global", "department", "self"]
    scope_key: str | None = Field(default=None, max_length=80)


class PermissionDeleteIn(StrictModel):
    user_id: str
    module: str
    action: str
    scope_key: str = "*"


class CatalogIn(StrictModel):
    code: str = Field(min_length=1, max_length=30)
    name: str = Field(min_length=1, max_length=160)
    department_id: str | None = None
    is_active: bool = True
    notes: str | None = None


class CatalogUpdateIn(StrictModel):
    name: str | None = None
    department_id: str | None = None
    is_active: bool | None = None
    notes: str | None = None


WORKER_COMMON_FIELDS = {
    "employee_no": (str | None, Field(default=None, max_length=40)),
    "full_name": (str | None, Field(default=None, max_length=200)),
    "sex": (Literal["M", "F"] | None, None),
    "birth_date": (date | None, None),
    "naturality": (str | None, Field(default=None, max_length=120)),
    "nationality": (str | None, Field(default=None, max_length=80)),
    "marital_status": (str | None, Field(default=None, max_length=30)),
    "photo_asset_id": (str | None, Field(default=None, max_length=36)),
    "id_type": (str | None, Field(default=None, max_length=40)),
    "id_number": (str | None, Field(default=None, max_length=60)),
    "id_issue_date": (date | None, None),
    "id_expiry_date": (date | None, None),
    "id_issuer": (str | None, Field(default=None, max_length=120)),
    "id_issue_place": (str | None, Field(default=None, max_length=120)),
    "phone": (str | None, Field(default=None, max_length=40)),
    "phone_alt": (str | None, Field(default=None, max_length=40)),
    "whatsapp": (str | None, Field(default=None, max_length=40)),
    "email": (str | None, Field(default=None, max_length=160)),
    "personal_email": (str | None, Field(default=None, max_length=160)),
    "institutional_email": (str | None, Field(default=None, max_length=160)),
    "province": (str | None, Field(default=None, max_length=100)),
    "municipality": (str | None, Field(default=None, max_length=100)),
    "address": (str | None, None),
    "emergency_contact": (str | None, Field(default=None, max_length=160)),
    "emergency_relation": (str | None, Field(default=None, max_length=80)),
    "agent_no": (str | None, Field(default=None, max_length=40)),
    "department_id": (str | None, Field(default=None, max_length=36)),
    "sector_id": (str | None, Field(default=None, max_length=36)),
    "category_id": (str | None, Field(default=None, max_length=36)),
    "job_function": (str | None, Field(default=None, max_length=160)),
    "admission_date": (date | None, None),
    "employment_status": (Literal["active", "suspended", "ceased"] | None, None),
    "contractual_regime": (str | None, Field(default=None, max_length=60)),
    "academic_qualification": (str | None, Field(default=None, max_length=140)),
    "academic_formation": (str | None, None),
    "professional_training": (str | None, None),
    "specialty": (str | None, Field(default=None, max_length=160)),
    "notes": (str | None, None),
    "bank_name": (str | None, Field(default=None, max_length=120)),
    "bank_account_holder": (str | None, Field(default=None, max_length=160)),
    "bank_iban": (str | None, Field(default=None, max_length=80)),
    "bank_other": (str | None, None),
    "bank_details": (str | None, None),
}


WORKER_REQUIRED_TYPES = {
    "employee_no": (str, Field(min_length=1, max_length=40)),
    "full_name": (str, Field(min_length=2, max_length=200)),
    "sex": (Literal["M", "F"], Field(...)),
    "department_id": (str, Field(min_length=1, max_length=36)),
}


def _worker_schema(name: str, *, required: bool):
    defs: dict = {}
    for key, (typ, constraint) in WORKER_COMMON_FIELDS.items():
        if required and key in WORKER_REQUIRED_TYPES:
            defs[key] = WORKER_REQUIRED_TYPES[key]
        elif constraint is not None:
            defs[key] = (typ, constraint)
        else:
            defs[key] = (typ, None)
    return create_model(name, __base__=StrictModel, **defs)


WorkerIn = _worker_schema("WorkerIn", required=True)
WorkerUpdateIn = _worker_schema("WorkerUpdateIn", required=False)


class ContractIn(StrictModel):
    worker_id: str
    modality: Literal["full_time", "part_time", "service_provision"]
    contract_type: str | None = None
    contract_number: str | None = None
    term: Literal["determined", "indeterminate"] = "indeterminate"
    start_date: date
    end_date: date | None = None
    contracted_function: str | None = Field(default=None, max_length=160)
    department_id: str | None = None
    remuneration: float | None = Field(default=None, ge=0)
    workload_hours: int | None = Field(default=None, ge=0, le=200)
    work_schedule: str | None = Field(default=None, max_length=160)
    status: Literal["active", "suspended", "ceased"] = "active"
    asset_id: str | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def validate_dates(self):
        if self.end_date and self.end_date < self.start_date:
            raise ValueError("A data de fim não pode ser anterior ao início")
        if self.term == "determined" and not self.end_date:
            raise ValueError("Contrato a prazo determinado exige data de fim")
        return self


class TeachingAssignmentIn(StrictModel):
    worker_id: str
    course_id: str
    curricular_unit_id: str
    academic_year: str = Field(min_length=4, max_length=20)
    semester: str = Field(default="1", max_length=10)
    class_name: str | None = None
    workload_hours: int | None = Field(default=None, ge=0, le=200)
    role: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    is_active: bool = True
    notes: str | None = None


class MovementIn(StrictModel):
    worker_id: str
    movement_date: date
    movement_type: str = Field(default="transferência de departamento", max_length=40)
    from_department_id: str | None = None
    to_department_id: str | None = None
    from_sector_id: str | None = None
    to_sector_id: str | None = None
    from_category_id: str | None = None
    to_category_id: str | None = None
    from_status: str | None = None
    to_status: str | None = None
    from_situation: str | None = None
    to_situation: str | None = None
    job_function: str | None = None
    to_function: str | None = None
    reason: str = Field(default="Registo de movimento", min_length=2, max_length=120)
    notes: str | None = None


class WorkerDocumentIn(StrictModel):
    worker_id: str
    doc_type: str = Field(min_length=1, max_length=80)
    document_number: str | None = Field(default=None, max_length=80)
    issue_date: date | None = None
    expiry_date: date | None = None
    doc_status: Literal["valid", "expired", "superseded"] = "valid"
    asset_id: str | None = None
    notes: str | None = None


class WorkerDocumentUpdateIn(StrictModel):
    doc_type: str | None = Field(default=None, max_length=80)
    document_number: str | None = Field(default=None, max_length=80)
    issue_date: date | None = None
    expiry_date: date | None = None
    doc_status: Literal["valid", "expired", "superseded"] | None = None
    notes: str | None = None


class AcademicQualificationIn(StrictModel):
    worker_id: str
    degree: str = Field(min_length=2, max_length=160)
    institution: str | None = Field(default=None, max_length=200)
    course: str | None = Field(default=None, max_length=200)
    country: str | None = Field(default=None, max_length=80)
    start_date: date | None = None
    end_date: date | None = None
    asset_id: str | None = None
    notes: str | None = None


class ProfessionalTrainingIn(StrictModel):
    worker_id: str
    name: str = Field(min_length=2, max_length=200)
    institution: str | None = Field(default=None, max_length=200)
    area: str | None = Field(default=None, max_length=120)
    duration_hours: int | None = Field(default=None, ge=0, le=5000)
    completion_date: date | None = None
    asset_id: str | None = None
    notes: str | None = None


class WorkScheduleIn(StrictModel):
    worker_id: str
    weekday: str = Field(
        pattern=r"^(segunda|terça|terca|quarta|quinta|sexta|sábado|sabado|domingo|seg_sab)$",
        max_length=20,
    )
    start_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    break_minutes: int = Field(default=0, ge=0, le=240)
    effective_from: date
    effective_to: date | None = None
    schedule_type: str = Field(default="normal", max_length=40)
    is_active: bool = True
    change_reason: str | None = Field(default=None, max_length=200)
    notes: str | None = None

    @model_validator(mode="after")
    def validate_times(self):
        if self.end_time <= self.start_time:
            raise ValueError("A hora de saída deve ser posterior à entrada")
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("A vigência final não pode ser anterior ao início")
        return self


class LeaveBalanceIn(StrictModel):
    worker_id: str
    reference_year: int = Field(ge=2020, le=2100)
    entitled_days: int = Field(default=22, ge=0, le=90)
    carried_over_days: int = Field(default=0, ge=0, le=90)
    notes: str | None = None


class LeaveRequestIn(StrictModel):
    worker_id: str
    reference_year: int = Field(ge=2020, le=2100)
    kind: Literal["vacation", "license", "absence"]
    start_date: date
    end_date: date
    contact_during_leave: str | None = Field(default=None, max_length=160)
    reason: str | None = None
    document_asset_id: str | None = None

    @model_validator(mode="after")
    def validate_dates(self):
        if self.end_date < self.start_date:
            raise ValueError("A data de fim não pode ser anterior ao início")
        return self


class LeaveDecisionIn(StrictModel):
    step: Literal["chief", "rh", "direction"]
    decision: Literal["approve", "reject"]
    comment: str | None = None


class PedagogicalRecordIn(StrictModel):
    worker_id: str
    aggregation_status: Literal["Sim", "Não", "Em curso"] = "Não"
    recognition_status: Literal["Sim", "Não", "Em curso", "Não aplicável"] = "Não aplicável"
    institution: str | None = Field(default=None, max_length=200)
    document_number: str | None = Field(default=None, max_length=80)
    document_date: date | None = None
    asset_id: str | None = None
    notes: str | None = None


class LicenseIn(StrictModel):
    kind: Literal["demo_7d", "days_15", "days_30", "quarterly_90", "semestral_180", "annual_365", "custom"] = "demo_7d"
    duration_days: int | None = Field(default=None, ge=1, le=3650)
    status: Literal["active", "suspended", "revoked"] = "active"
    notes: str | None = None


class SyncPushEventIn(StrictModel):
    event_id: str = Field(min_length=6, max_length=80)
    entity: str
    operation: Literal["create", "update", "delete"]
    entity_id: str | None = None
    base_version: int | None = None
    payload: dict = Field(default_factory=dict)
    device_id: str | None = None
    offline_at: str | None = None
