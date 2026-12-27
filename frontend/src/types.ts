export type EntityName =
  | 'departments' | 'sectors' | 'categories' | 'workers' | 'contracts'
  | 'courses' | 'curricular_units' | 'teaching_assignments'
  | 'worker_movements' | 'worker_documents'
  | 'academic_qualifications' | 'professional_trainings'
  | 'work_schedules' | 'leave_balances' | 'leave_requests' | 'pedagogical_records';

export interface User {
  id: string;
  username: string;
  full_name: string;
  email: string;
  is_superadmin: boolean;
  is_active: boolean;
  department_id: string | null;
}

export interface Permission {
  id: string;
  user_id: string;
  module: string;
  action: string;
  scope: string;
  scope_key: string;
}

export interface License {
  state: 'active' | 'expired' | 'suspended' | 'revoked' | 'missing';
  id?: string;
  kind?: string;
  expires_at?: string;
  starts_at?: string;
  status?: string;
}

export interface AuthState {
  user: User;
  permissions: Permission[];
  license: License;
  available_modules: string[];
  available_actions: string[];
  timezone: string;
}

export interface Tokens {
  access_token: string;
  refresh_token: string;
  access_expires_at: string;
  refresh_expires_at: string;
  user: User;
}

export type EntityRecord = Record<string, unknown> & {
  id: string;
  version?: number;
  deleted_at?: string | null;
  _sensitive_masked?: boolean;
  _bank_masked?: boolean;
  _salary_masked?: boolean;
};

export interface SyncEventLocal {
  event_id: string;
  entity: EntityName;
  operation: 'create' | 'update' | 'delete';
  entity_id: string | null;
  base_version: number | null;
  payload: Record<string, unknown>;
  device_id: string;
  offline_at: string;
}

export interface SyncResult {
  event_id: string;
  status: 'applied' | 'duplicate' | 'conflict' | 'denied';
  entity?: string;
  entity_id?: string;
  version?: number;
  cursor_seq?: number;
  server_payload?: EntityRecord;
  detail?: string;
}

export interface SyncConflict {
  event_id: string;
  entity: string;
  entity_id: string;
  local_payload: Record<string, unknown>;
  server_payload: EntityRecord;
}

export interface DashboardData {
  generated_at: string;
  timezone: string;
  license_state: string;
  total_workers: number;
  active_workers: number;
  suspended_workers: number;
  ceased_workers: number;
  by_department: Record<string, number>;
  by_category: Record<string, number>;
  active_contracts: number;
  expired_contracts: number;
  expiring_contracts: number;
  missing_documents: number;
  expired_documents: number;
  expiring_documents: number;
  birthdays_today: Array<{ id: string; full_name: string; employee_no: string; age: number }>;
  birthdays_week: Array<{ id: string; full_name: string; employee_no: string; in_days?: number; age: number }>;
  warning_days: number;
  required_doc_types: string[];
}

export interface AlertsData {
  generated_at: string;
  warning_days: number;
  contracts_expired: Array<Record<string, unknown>>;
  contracts_expiring: Array<Record<string, unknown>>;
  documents_expired: Array<Record<string, unknown>>;
  documents_expiring: Array<Record<string, unknown>>;
  missing_documents: Array<{ worker_id: string; worker_name: string; employee_no: string; missing_types: string[] }>;
}

export interface PersonnelMeta {
  document_types: string[];
  required_document_types: string[];
  movement_types: string[];
  contract_modalities: string[];
  employment_statuses: string[];
  marital_statuses: string[];
  warning_days: number;
  timezone: string;
  permissions: Record<string, boolean>;
}

export interface IndividualReport {
  generated_at: string;
  timezone: string;
  permissions: { sensitive: boolean; bank: boolean; salary: boolean };
  identification: Record<string, unknown>;
  contacts: Record<string, unknown>;
  professional: Record<string, unknown>;
  bank: Record<string, unknown> & { included: boolean };
  contracts: EntityRecord[];
  teaching_assignments: EntityRecord[];
  academic_qualifications: EntityRecord[];
  professional_trainings: EntityRecord[];
  documents: {
    existing: EntityRecord[];
    missing: string[];
    expired: string[];
    expiring: string[];
    required_types: string[];
  };
  movements: EntityRecord[];
  pedagogical?: Record<string, unknown> | null;
  current_situation: string;
  schedules_and_leave: { implemented: boolean; note: string };
  external_delivery: { implemented: boolean; note: string };
}
