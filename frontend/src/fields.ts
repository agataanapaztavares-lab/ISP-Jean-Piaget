import type { EntityName } from './types';

export interface FieldDef {
  key: string;
  label: string;
  type: 'text' | 'date' | 'number' | 'select' | 'textarea' | 'ref';
  options?: { value: string; label: string }[];
  ref?: EntityName;
  refLabel?: string;
  required?: boolean;
  sensitive?: boolean;
  bank?: boolean;
  group?: string;
  placeholder?: string;
  defaultValue?: string | number;
}

export interface EntityConfig {
  entity: EntityName;
  label: string;
  module: string;
  columns: string[];
  fields: FieldDef[];
}

const MODALITIES = [
  { value: 'full_time', label: 'Efectivo a tempo integral' },
  { value: 'part_time', label: 'Efectivo a tempo parcial' },
  { value: 'service_provision', label: 'Prestação de serviços' },
];
const SEX = [{ value: 'M', label: 'Masculino' }, { value: 'F', label: 'Feminino' }];
const STATUS = [
  { value: 'active', label: 'Activo' }, { value: 'suspended', label: 'Suspenso' }, { value: 'ceased', label: 'Cessado' },
];
const BOOLEAN_OPTS = [{ value: 'true', label: 'Sim' }, { value: 'false', label: 'Não (desactivar)' }];
const MARITAL = ['solteiro', 'casado', 'divorciado', 'viúvo', 'união de facto', 'outro']
  .map((v) => ({ value: v, label: v[0].toUpperCase() + v.slice(1) }));

export const ENTITY_CONFIGS: Record<EntityName, EntityConfig> = {
  departments: {
    entity: 'departments', label: 'Departamentos', module: 'departments',
    columns: ['code', 'name', 'is_active'],
    fields: [
      { key: 'code', label: 'Código', type: 'text', required: true },
      { key: 'name', label: 'Designação', type: 'text', required: true },
      { key: 'is_active', label: 'Activo', type: 'select', defaultValue: 'true', options: BOOLEAN_OPTS },
      { key: 'notes', label: 'Observações', type: 'textarea' },
    ],
  },
  sectors: {
    entity: 'sectors', label: 'Sectores', module: 'sectors',
    columns: ['code', 'name', 'department_id', 'is_active'],
    fields: [
      { key: 'code', label: 'Código', type: 'text', required: true },
      { key: 'name', label: 'Designação', type: 'text', required: true },
      { key: 'department_id', label: 'Departamento', type: 'ref', ref: 'departments', refLabel: 'name', required: true },
      { key: 'is_active', label: 'Activo', type: 'select', defaultValue: 'true', options: BOOLEAN_OPTS },
    ],
  },
  categories: {
    entity: 'categories', label: 'Categorias profissionais', module: 'categories',
    columns: ['code', 'name', 'is_active'],
    fields: [
      { key: 'code', label: 'Código', type: 'text', required: true },
      { key: 'name', label: 'Designação', type: 'text', required: true },
      { key: 'is_active', label: 'Activo', type: 'select', defaultValue: 'true', options: BOOLEAN_OPTS },
    ],
  },
  workers: {
    entity: 'workers', label: 'Trabalhadores', module: 'workers',
    columns: ['employee_no', 'full_name', 'sex', 'department_id', 'category_id', 'job_function', 'employment_status'],
    fields: [
      // A. Identificação pessoal
      { key: 'employee_no', label: 'Número interno do trabalhador', type: 'text', required: true, group: 'A. Identificação pessoal' },
      { key: 'full_name', label: 'Nome completo', type: 'text', required: true, group: 'A. Identificação pessoal' },
      { key: 'sex', label: 'Sexo', type: 'select', options: SEX, required: true, group: 'A. Identificação pessoal' },
      { key: 'birth_date', label: 'Data de nascimento', type: 'date', group: 'A. Identificação pessoal' },
      { key: 'naturality', label: 'Naturalidade', type: 'text', group: 'A. Identificação pessoal' },
      { key: 'nationality', label: 'Nacionalidade', type: 'text', group: 'A. Identificação pessoal' },
      { key: 'marital_status', label: 'Estado civil', type: 'select', options: MARITAL, group: 'A. Identificação pessoal' },
      { key: 'id_type', label: 'Tipo de documento', type: 'text', sensitive: true, group: 'A. Identificação pessoal' },
      { key: 'id_number', label: 'Número do Bilhete de Identidade', type: 'text', sensitive: true, group: 'A. Identificação pessoal' },
      { key: 'id_issue_date', label: 'Data de emissão do BI', type: 'date', sensitive: true, group: 'A. Identificação pessoal' },
      { key: 'id_expiry_date', label: 'Validade do BI', type: 'date', sensitive: true, group: 'A. Identificação pessoal' },
      { key: 'id_issuer', label: 'Entidade de emissão', type: 'text', sensitive: true, group: 'A. Identificação pessoal' },
      { key: 'id_issue_place', label: 'Local de emissão', type: 'text', sensitive: true, group: 'A. Identificação pessoal' },
      // B. Contactos e residência
      { key: 'phone', label: 'Telefone principal', type: 'text', sensitive: true, group: 'B. Contactos e residência' },
      { key: 'phone_alt', label: 'Telefone alternativo', type: 'text', sensitive: true, group: 'B. Contactos e residência' },
      { key: 'whatsapp', label: 'WhatsApp', type: 'text', sensitive: true, group: 'B. Contactos e residência' },
      { key: 'personal_email', label: 'E-mail pessoal', type: 'text', sensitive: true, group: 'B. Contactos e residência' },
      { key: 'institutional_email', label: 'E-mail institucional', type: 'text', sensitive: true, group: 'B. Contactos e residência' },
      { key: 'province', label: 'Província', type: 'text', sensitive: true, group: 'B. Contactos e residência' },
      { key: 'municipality', label: 'Município', type: 'text', sensitive: true, group: 'B. Contactos e residência' },
      { key: 'address', label: 'Morada', type: 'textarea', sensitive: true, group: 'B. Contactos e residência' },
      { key: 'emergency_contact', label: 'Contacto de emergência', type: 'text', sensitive: true, group: 'B. Contactos e residência' },
      { key: 'emergency_relation', label: 'Relação com o contacto', type: 'text', sensitive: true, group: 'B. Contactos e residência' },
      // C. Dados profissionais
      { key: 'agent_no', label: 'Número de agente ou funcionário', type: 'text', group: 'C. Dados profissionais' },
      { key: 'department_id', label: 'Departamento de vínculo', type: 'ref', ref: 'departments', refLabel: 'name', required: true, group: 'C. Dados profissionais' },
      { key: 'sector_id', label: 'Sector', type: 'ref', ref: 'sectors', refLabel: 'name', group: 'C. Dados profissionais' },
      { key: 'category_id', label: 'Categoria profissional', type: 'ref', ref: 'categories', refLabel: 'name', group: 'C. Dados profissionais' },
      { key: 'job_function', label: 'Cargo ou função', type: 'text', group: 'C. Dados profissionais' },
      { key: 'admission_date', label: 'Data de admissão', type: 'date', group: 'C. Dados profissionais' },
      { key: 'employment_status', label: 'Situação profissional', type: 'select', options: STATUS, defaultValue: 'active', group: 'C. Dados profissionais' },
      { key: 'contractual_regime', label: 'Regime contratual', type: 'text', group: 'C. Dados profissionais' },
      { key: 'academic_qualification', label: 'Habilitações literárias', type: 'text', group: 'C. Dados profissionais' },
      { key: 'academic_formation', label: 'Formação académica', type: 'textarea', group: 'C. Dados profissionais' },
      { key: 'professional_training', label: 'Formação profissional', type: 'textarea', group: 'C. Dados profissionais' },
      { key: 'specialty', label: 'Especialidade', type: 'text', group: 'C. Dados profissionais' },
      { key: 'notes', label: 'Observações', type: 'textarea', group: 'C. Dados profissionais' },
      // D. Dados bancários
      { key: 'bank_name', label: 'Banco', type: 'text', bank: true, group: 'D. Dados bancários' },
      { key: 'bank_account_holder', label: 'Titular da conta', type: 'text', bank: true, group: 'D. Dados bancários' },
      { key: 'bank_iban', label: 'IBAN ou número de conta', type: 'text', bank: true, group: 'D. Dados bancários' },
      { key: 'bank_other', label: 'Outros dados salariais', type: 'textarea', bank: true, group: 'D. Dados bancários' },
    ],
  },
  contracts: {
    entity: 'contracts', label: 'Contratos', module: 'contracts',
    columns: ['worker_id', 'modality', 'contract_number', 'contracted_function', 'start_date', 'end_date', 'remuneration', 'status'],
    fields: [
      { key: 'worker_id', label: 'Trabalhador', type: 'ref', ref: 'workers', refLabel: 'full_name', required: true },
      { key: 'modality', label: 'Modalidade contratual', type: 'select', options: MODALITIES, required: true },
      { key: 'contract_type', label: 'Tipo de contrato', type: 'text' },
      { key: 'contract_number', label: 'Número do contrato', type: 'text', sensitive: true },
      { key: 'term', label: 'Prazo', type: 'select', options: [{ value: 'indeterminate', label: 'Indeterminado' }, { value: 'determined', label: 'Determinado' }], defaultValue: 'indeterminate' },
      { key: 'start_date', label: 'Data de início', type: 'date', required: true },
      { key: 'end_date', label: 'Data de fim (quando aplicável)', type: 'date' },
      { key: 'contracted_function', label: 'Função contratada', type: 'text' },
      { key: 'department_id', label: 'Departamento', type: 'ref', ref: 'departments', refLabel: 'name' },
      { key: 'remuneration', label: 'Remuneração (acesso restrito)', type: 'number' },
      { key: 'workload_hours', label: 'Carga horária semanal (h)', type: 'number' },
      { key: 'work_schedule', label: 'Horário ou distribuição', type: 'text' },
      { key: 'status', label: 'Estado do contrato', type: 'select', options: STATUS, defaultValue: 'active' },
      { key: 'notes', label: 'Observações', type: 'textarea', sensitive: true },
    ],
  },
  courses: {
    entity: 'courses', label: 'Cursos', module: 'courses',
    columns: ['code', 'name', 'department_id', 'is_active'],
    fields: [
      { key: 'code', label: 'Código', type: 'text', required: true },
      { key: 'name', label: 'Designação', type: 'text', required: true },
      { key: 'department_id', label: 'Departamento responsável', type: 'ref', ref: 'departments', refLabel: 'name', required: true },
      { key: 'is_active', label: 'Activo', type: 'select', defaultValue: 'true', options: BOOLEAN_OPTS },
    ],
  },
  curricular_units: {
    entity: 'curricular_units', label: 'Unidades curriculares', module: 'curricular_units',
    columns: ['code', 'name', 'is_active'],
    fields: [
      { key: 'code', label: 'Código', type: 'text', required: true },
      { key: 'name', label: 'Designação', type: 'text', required: true },
      { key: 'is_active', label: 'Activa', type: 'select', defaultValue: 'true', options: BOOLEAN_OPTS },
    ],
  },
  teaching_assignments: {
    entity: 'teaching_assignments', label: 'Atribuições lectivas (docência transversal)', module: 'teaching_assignments',
    columns: ['worker_id', 'course_id', 'curricular_unit_id', 'academic_year', 'semester', 'workload_hours'],
    fields: [
      { key: 'worker_id', label: 'Docente (vínculo independente)', type: 'ref', ref: 'workers', refLabel: 'full_name', required: true },
      { key: 'course_id', label: 'Curso (pode ser de outro departamento)', type: 'ref', ref: 'courses', refLabel: 'name', required: true },
      { key: 'curricular_unit_id', label: 'Unidade curricular', type: 'ref', ref: 'curricular_units', refLabel: 'name', required: true },
      { key: 'academic_year', label: 'Ano lectivo', type: 'text', defaultValue: '2026/2027', required: true },
      { key: 'semester', label: 'Semestre', type: 'select', options: [{ value: '1', label: '1.º' }, { value: '2', label: '2.º' }], defaultValue: '1' },
      { key: 'class_name', label: 'Turma', type: 'text' },
      { key: 'workload_hours', label: 'Carga horária (h)', type: 'number' },
      { key: 'role', label: 'Função lectiva', type: 'text' },
      { key: 'start_date', label: 'Início', type: 'date' },
      { key: 'end_date', label: 'Fim', type: 'date' },
      { key: 'is_active', label: 'Activa', type: 'select', defaultValue: 'true', options: BOOLEAN_OPTS },
    ],
  },
  worker_movements: {
    entity: 'worker_movements', label: 'Movimentos e histórico', module: 'worker_movements',
    columns: ['worker_id', 'movement_date', 'movement_type', 'from_department_id', 'to_department_id', 'reason'],
    fields: [
      { key: 'worker_id', label: 'Trabalhador', type: 'ref', ref: 'workers', refLabel: 'full_name', required: true },
      { key: 'movement_date', label: 'Data do movimento', type: 'date', required: true },
      { key: 'movement_type', label: 'Tipo de movimento', type: 'select', defaultValue: 'transferência de departamento',
        options: ['admissão', 'transferência de departamento', 'mudança de categoria', 'alteração de função',
          'alteração contratual', 'promoção', 'suspensão', 'cessação de funções', 'reintegração']
          .map((v) => ({ value: v, label: v[0].toUpperCase() + v.slice(1) })) },
      { key: 'from_department_id', label: 'Departamento anterior', type: 'ref', ref: 'departments', refLabel: 'name' },
      { key: 'to_department_id', label: 'Novo departamento', type: 'ref', ref: 'departments', refLabel: 'name' },
      { key: 'from_category_id', label: 'Categoria anterior', type: 'ref', ref: 'categories', refLabel: 'name' },
      { key: 'to_category_id', label: 'Nova categoria', type: 'ref', ref: 'categories', refLabel: 'name' },
      { key: 'from_status', label: 'Situação anterior', type: 'select', options: STATUS },
      { key: 'to_status', label: 'Nova situação', type: 'select', options: STATUS },
      { key: 'job_function', label: 'Função anterior', type: 'text' },
      { key: 'to_function', label: 'Nova função', type: 'text' },
      { key: 'reason', label: 'Motivo', type: 'text', required: true },
      { key: 'notes', label: 'Observações', type: 'textarea' },
    ],
  },
  worker_documents: {
    entity: 'worker_documents', label: 'Documentos dos trabalhadores', module: 'worker_documents',
    columns: ['worker_id', 'doc_type', 'document_number', 'issue_date', 'expiry_date', 'doc_status'],
    fields: [
      { key: 'worker_id', label: 'Trabalhador', type: 'ref', ref: 'workers', refLabel: 'full_name', required: true },
      { key: 'doc_type', label: 'Tipo de documento', type: 'text', required: true },
      { key: 'document_number', label: 'Número ou referência', type: 'text', sensitive: true },
      { key: 'issue_date', label: 'Data de emissão', type: 'date' },
      { key: 'expiry_date', label: 'Data de validade', type: 'date' },
      { key: 'doc_status', label: 'Estado', type: 'select', defaultValue: 'valid',
        options: [{ value: 'valid', label: 'Válido' }, { value: 'expired', label: 'Expirado' }, { value: 'superseded', label: 'Substituído' }] },
      { key: 'notes', label: 'Observações', type: 'textarea' },
    ],
  },
  work_schedules: {
    entity: 'work_schedules', label: 'Horários de trabalho', module: 'schedules',
    columns: ['worker_id', 'weekday', 'start_time', 'end_time', 'effective_from', 'is_active'],
    fields: [
      { key: 'worker_id', label: 'Trabalhador', type: 'ref', ref: 'workers', refLabel: 'full_name', required: true },
      { key: 'weekday', label: 'Dia da semana', type: 'text', required: true },
      { key: 'start_time', label: 'Entrada (HH:MM)', type: 'text', required: true },
      { key: 'end_time', label: 'Saída (HH:MM)', type: 'text', required: true },
      { key: 'break_minutes', label: 'Intervalo (min)', type: 'number', defaultValue: 0 },
      { key: 'effective_from', label: 'Vigência desde', type: 'date', required: true },
      { key: 'effective_to', label: 'Vigência até', type: 'date' },
      { key: 'schedule_type', label: 'Tipo', type: 'text', defaultValue: 'normal' },
      { key: 'change_reason', label: 'Motivo da alteração', type: 'text', sensitive: true },
    ],
  },
  leave_requests: {
    entity: 'leave_requests', label: 'Férias, licenças e ausências', module: 'leave',
    columns: ['worker_id', 'kind', 'start_date', 'end_date', 'days_requested', 'status'],
    fields: [
      { key: 'worker_id', label: 'Trabalhador', type: 'ref', ref: 'workers', refLabel: 'full_name', required: true },
      { key: 'reference_year', label: 'Ano de referência', type: 'number', defaultValue: 2026 },
      { key: 'kind', label: 'Tipo', type: 'select', options: [
        { value: 'vacation', label: 'Férias' }, { value: 'license', label: 'Licença' }, { value: 'absence', label: 'Ausência' }] },
      { key: 'start_date', label: 'Início', type: 'date', required: true },
      { key: 'end_date', label: 'Fim', type: 'date', required: true },
      { key: 'contact_during_leave', label: 'Contacto durante o período', type: 'text', sensitive: true },
      { key: 'reason', label: 'Motivo', type: 'textarea', sensitive: true },
    ],
  },
  leave_balances: {
    entity: 'leave_balances', label: 'Saldos de férias', module: 'leave',
    columns: ['worker_id', 'reference_year', 'entitled_days', 'carried_over_days'],
    fields: [
      { key: 'worker_id', label: 'Trabalhador', type: 'ref', ref: 'workers', refLabel: 'full_name', required: true },
      { key: 'reference_year', label: 'Ano', type: 'number', required: true },
      { key: 'entitled_days', label: 'Dias a que tem direito', type: 'number', defaultValue: 22 },
      { key: 'carried_over_days', label: 'Dias transitados', type: 'number', defaultValue: 0 },
    ],
  },
  pedagogical_records: {
    entity: 'pedagogical_records', label: 'Agregação e reconhecimento', module: 'pedagogical',
    columns: ['worker_id', 'aggregation_status', 'recognition_status', 'institution'],
    fields: [
      { key: 'worker_id', label: 'Trabalhador', type: 'ref', ref: 'workers', refLabel: 'full_name', required: true },
      { key: 'aggregation_status', label: 'Agregação pedagógica', type: 'select',
        options: ['Sim', 'Não', 'Em curso'].map((v) => ({ value: v, label: v })) },
      { key: 'recognition_status', label: 'Reconhecimento de estudos', type: 'select',
        options: ['Sim', 'Não', 'Em curso', 'Não aplicável'].map((v) => ({ value: v, label: v })) },
      { key: 'institution', label: 'Instituição responsável', type: 'text' },
      { key: 'document_number', label: 'Número do documento', type: 'text', sensitive: true },
      { key: 'document_date', label: 'Data do documento', type: 'date' },
    ],
  },
  academic_qualifications: {
    entity: 'academic_qualifications', label: 'Formação académica', module: 'workers',
    columns: ['worker_id', 'degree', 'institution', 'course', 'end_date'],
    fields: [
      { key: 'worker_id', label: 'Trabalhador', type: 'ref', ref: 'workers', refLabel: 'full_name', required: true },
      { key: 'degree', label: 'Grau / habilitação', type: 'text', required: true },
      { key: 'institution', label: 'Instituição', type: 'text' },
      { key: 'course', label: 'Curso / área', type: 'text' },
      { key: 'country', label: 'País', type: 'text' },
      { key: 'start_date', label: 'Início', type: 'date' },
      { key: 'end_date', label: 'Conclusão', type: 'date' },
      { key: 'notes', label: 'Observações', type: 'textarea' },
    ],
  },
  professional_trainings: {
    entity: 'professional_trainings', label: 'Formação profissional', module: 'workers',
    columns: ['worker_id', 'name', 'institution', 'duration_hours', 'completion_date'],
    fields: [
      { key: 'worker_id', label: 'Trabalhador', type: 'ref', ref: 'workers', refLabel: 'full_name', required: true },
      { key: 'name', label: 'Formação', type: 'text', required: true },
      { key: 'institution', label: 'Instituição formadora', type: 'text' },
      { key: 'area', label: 'Área', type: 'text' },
      { key: 'duration_hours', label: 'Duração (h)', type: 'number' },
      { key: 'completion_date', label: 'Data de conclusão', type: 'date' },
      { key: 'notes', label: 'Observações', type: 'textarea' },
    ],
  },
};

export const LABELS: Record<string, string> = {
  code: 'Código', name: 'Designação', is_active: 'Activo', department_id: 'Departamento',
  employee_no: 'N.º interno', full_name: 'Nome completo', sex: 'Sexo',
  category_id: 'Categoria', job_function: 'Função', employment_status: 'Situação',
  worker_id: 'Trabalhador', modality: 'Modalidade', contract_number: 'N.º contrato',
  contracted_function: 'Função contratada', term: 'Prazo', start_date: 'Início',
  end_date: 'Fim', remuneration: 'Remuneração', status: 'Estado', course_id: 'Curso',
  curricular_unit_id: 'Unidade curricular', academic_year: 'Ano lectivo',
  semester: 'Semestre', workload_hours: 'Horas', movement_date: 'Data',
  movement_type: 'Tipo', from_department_id: 'Origem', to_department_id: 'Destino',
  reason: 'Motivo', doc_type: 'Tipo', document_number: 'Número', expiry_date: 'Validade',
  doc_status: 'Estado', degree: 'Grau', institution: 'Instituição', course: 'Curso',
};

export function displayValue(value: unknown, field: FieldDef, lookup: Record<string, string>): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'boolean') return value ? 'Sim' : 'Não';
  if (field?.type === 'select' && field.options) {
    const opt = field.options.find((o) => o.value === String(value));
    if (opt) return opt.label;
  }
  if (field?.ref && typeof value === 'string') return lookup[`${field.ref}:${value}`] || value.slice(0, 8);
  return String(value);
}
