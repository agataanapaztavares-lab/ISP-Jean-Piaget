# Arquitectura técnica — Missão 2

## Componentes

| Camada | Implementação | Ficheiros principais |
|---|---|---|
| API | FastAPI, 42 paths OpenAPI | `backend/app/main.py`, `backend/app/routers/` |
| Modelo de dados | SQLAlchemy 2.0, UUID, `version`, `deleted_at`, `origin_node` | `backend/app/models.py` |
| Migrações | Alembic (`0001_initial_schema`) | `backend/migrations/` |
| Autenticação | Argon2id + JWT (access/refresh) + sessões revogáveis com hash SHA-256 | `backend/app/security.py`, `routers/auth.py` |
| Autorização | Permissões individuais por módulo/acção/âmbito + campos sensíveis | `backend/app/deps.py`, `routers/users.py` |
| Auditoria | Append-only com cadeia SHA-256 e verificação de integridade | `backend/app/audit.py`, `routers/audit_router.py` |
| Licenças | Validação no servidor; expiração bloqueia sem apagar dados | `backend/app/routers/licenses.py` |
| Anexos | SHA-256, ficheiro privado, permissão `documents:read_sensitive` | `backend/app/routers/documents.py` |
| Sync | Bootstrap, push idempotente/conflitos, pull incremental | `backend/app/routers/sync.py` |
| PWA / UI | React + TypeScript + Vite, Service Worker, manifesto | `frontend/src/`, `frontend/public/` |
| Offline | SQLite WASM (`sql.js`) + OPFS, fallback IndexedDB, outbox | `frontend/src/offline/sqlite.ts`, `syncEngine.ts` |

## Regras de segurança efectivas

1. Toda permissão é verificada no backend (`require_perm`, `allowed_department_ids`, `check_department_access`). A UI apenas esconde acções.
2. Campos sensíveis (`SENSITIVE_FIELDS`) são removidos da resposta e de escritas via sync quando falta `read_sensitive`.
3. A auditoria não tem endpoints de alteração ou eliminação; a cadeia SHA-256 detecta alterações directas na base.
4. Nenhuma palavra-passe, segredo ou chave está no código: o segredo JWT é gerado em `backend/data/.jwt_secret` ou fornecido por `ISP_RH_JWT_SECRET`.
5. O Service Worker não cacheia `/api/`.

## Sincronização bidireccional

- Cada alteração offline entra em `outbox` no SQLite local com `event_id` único.
- `POST /api/sync/push`: valida permissão, âmbito, licença, `base_version` e regista `SyncEvent` + `AuditEvent`.
- Resultados: `applied`, `duplicate` (idempotência), `conflict` (com `server_payload`), `denied`.
- `GET /api/sync/pull?since=<cursor>` devolve o delta autorizado e *tombstones*.
- `GET /api/sync/bootstrap` reconstrói a cache local após login ou mudança de permissões.
- O servidor é a autoridade para permissões, licenças, auditoria e aprovações.

## Extensões da Missão 3 (Gestão de Pessoal)

- Migração `0eac860b28d6_gestao_pessoal_campos_e_entidades` aplicada sobre `9c7225b538a8_initial_schema`.
- Novas tabelas: `academic_qualifications`, `professional_trainings`, `report_deliveries` (estrutura preparada, sem envios simulados).
- Campos adicionais em `workers` (identificação, contactos, residência, profissionais, bancários), `contracts` (função contratada, departamento, remuneração, carga horária, horário), `worker_documents` (`doc_status`, `uploaded_by`) e `worker_movements` (`movement_type`, situações anterior/nova, categoria, estado, função).
- `app/personnel.py`: regras de movimentos, cálculo de alertas (30 dias), aniversários em `Africa/Luanda`, painel e relatório individual.
- `app/routers/personnel.py`: endpoints de cadastro, pesquisa, exportação, dashboard, alertas, movimentos, foto, documentos e relatório JSON/PDF.
- Permissões de campos: `BANK_FIELDS` exige `workers:bank_read` (leitura) e `workers:bank_update` (escrita); `remuneration` exige `contracts:salary_read`; consultas sensíveis geram eventos `bank.read`, `salary.read`, `reports.generate` na auditoria.

## Extensões da Missão 4

- Migração `e175532bd47d_m4_horarios_ferias_mfa_agregacao`: tabelas `work_schedules`, `leave_balances`, `leave_requests`, `pedagogical_records` e coluna `users.mfa_enabled`.
- MFA TOTP em `routers/auth.py`: `mfa/setup`, `mfa/enable`, `mfa/disable`, `mfa/verify` e desafio no login (`mfa_required` + ticket de 5 min); revogação de sessões em `DELETE /api/auth/sessions/{session_id}`.
- `routers/timekeeping.py`: horários com encerramento de vigência anterior, férias com dias úteis, bloqueio de sobreposição e saldo insuficiente, fluxo configurável `chief → rh → direction`, alertas e agregação pedagógica.
- `routers/aggregate_reports.py`: `GET /api/reports/aggregate` em JSON/CSV/XLSX/PDF com RBAC, âmbito departamental e mascaramento de campos sensíveis.
- `app/backup.py` + CLI `backup`, `backup-verify`, `restore`: cifragem Fernet + gzip, chave em `backend/data/.backup_key` ou `ISP_RH_BACKUP_KEY`, manifesto SHA-256, verificação `PRAGMA integrity_check` antes de substituir a base.

## Limitações conhecidas da demonstração

- Base local SQLite em desenvolvimento; PostgreSQL Neon aguarda credenciais do titular da conta (aplicação pronta via `ISP_RH_DATABASE_URL` + Alembic).
- Anexos em armazenamento local privado (`backend/storage`); object storage S3/OCI é o passo de produção.
- Cifragem adicional do ficheiro SQLite local, empacotamento nativo Windows/Android e integrações externas (WhatsApp/e-mail/Meta) são fases seguintes.
- O segredo JWT gerado localmente é adequado para demonstração; em produção usar cofre de segredos e HTTPS obrigatório.
