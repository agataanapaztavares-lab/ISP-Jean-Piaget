# ISP Jean Piaget de Benguela — Plataforma de Gestão de Recursos Humanos

Plataforma funcional (Missão 4 — Segurança, Continuidade e Módulos Complementares) construída de raiz, com dados **fictícios** inseridos apenas para demonstração. Nenhum registo antigo foi importado.

## Arquitectura

- **Backend:** Python 3.12 + FastAPI + SQLAlchemy 2.0 + Alembic
- **Base central:** PostgreSQL (Neon Free) via `ISP_RH_DATABASE_URL`; SQLite local para desenvolvimento/offline (sem PostgreSQL nem Docker instalados no Windows)
- **Frontend:** React + TypeScript + Vite, PWA instalável (Windows / Android)
- **Offline:** SQLite WASM (`sql.js`) persistido em OPFS, com fallback IndexedDB
- **Sincronização:** bidireccional por API HTTPS (`/api/sync/bootstrap`, `/api/sync/push`, `/api/sync/pull`), com `outbox`, `event_id` idempotente, versões optimistas e *tombstones*
- **Anexos:** armazenamento privado em `backend/storage`, endereçado por SHA-256, com permissões e auditoria
- **Fuso horário:** `Africa/Luanda`

## Execução rápida (Windows)

```powershell
$ROOT = 'C:\Users\Melas\Documents\Desenvolvimento\ISP_Piaget_RH'
& "$ROOT\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Abrir: `http://127.0.0.1:8000`

Ou execute `.\install.ps1` na raiz do projeto para instalar automaticamente (venv, dependências do backend e build do frontend).

Credenciais de demonstração (fictícias, base local):
- Utilizador: `admin`
- Palavra-passe: `DemoISP2026!Ficticio`

Para arranque em dois processos (frontend com hot reload):
```powershell
& "$ROOT\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# noutro terminal:
cd "$ROOT\frontend"; npm.cmd run dev
# abrir http://127.0.0.1:5173
```

## Comandos administrativos

```powershell
cd "$ROOT\backend"
$env:ISP_RH_ADMIN_PASSWORD = 'SenhaFicticiaLonga2026!'
& "$ROOT\.venv\Scripts\python.exe" -m app.cli bootstrap-admin
& "$ROOT\.venv\Scripts\python.exe" -m app.cli seed-demo
& "$ROOT\.venv\Scripts\python.exe" -m app.cli audit-verify
& "$ROOT\.venv\Scripts\python.exe" -m app.cli expire-license   # teste não destrutivo
```

## Testes

```powershell
cd "$ROOT\backend"; & "$ROOT\.venv\Scripts\python.exe" -m pytest -q
cd "$ROOT\frontend"; npm.cmd test; npm.cmd run build
```

## Migrações e PostgreSQL central (Neon)

A criação da conta/projecto Neon requer acesso e consentimento explícitos do titular. Depois de fornecida a string de ligação:

```powershell
cd "$ROOT\backend"
$env:ISP_RH_DATABASE_URL = 'postgresql+psycopg://...?sslmode=require'
& "$ROOT\.venv\Scripts\python.exe" -m alembic upgrade head
& "$ROOT\.venv\Scripts\python.exe" -m app.cli bootstrap-admin
```

## Deploy online (Render Postgres + Docker)

Para funcionar também online (API + PWA numa única URL, com base de dados PostgreSQL no Render), usar o Dockerfile na raiz e o Blueprint `render.yaml`. Passo a passo: `docs/DEPLOY_RENDER.md`.

## Missão 3 — Gestão de Pessoal

- Cadastro completo (A. Identificação, B. Contactos/residência, C. Profissionais, D. Bancários com permissão dedicada), BI e número interno únicos, fotografia SHA-256.
- Contratos múltiplos por trabalhador (3 modalidades, remuneração restrita, carga horária/horário, anexo) e alertas de fim/expiração.
- Área documental individual (tipos, validade, estados calculados, documentos em falta, download com permissão e SHA-256).
- Movimentos automáticos (admissão, transferência, mudança de categoria, alteração de função, suspensão, cessação, reintegração) e manuais, sempre com situação anterior/nova e histórico preservado.
- Pesquisa/filtros combinados, ordenação, paginação, exportação CSV/JSON e relatório individual (JSON + PDF real via ReportLab).
- Painel e alertas alimentados por consultas SQL reais (`/api/dashboard`, `/api/alerts`).
- Permissões adicionais: `workers:deactivate`, `workers:bank_read`, `workers:bank_update`, `contracts:salary_read`, `workers:export`, `reports:read`, `reports:generate`.

## Missão 4 — Segurança, continuidade e módulos complementares

- MFA TOTP (`pyotp`): configuração, activação, desactivação, desafio no login e verificação; gestão e revogação de sessões/dispositivos.
- Horários de trabalho com vigência e histórico de alterações; férias/licenças/ausências com saldo anual, prevenção de sobreposição e fluxo Chefe → RH → Direcção.
- Agregação pedagógica e reconhecimento de estudos (registo único por trabalhador,histórico preservado na auditoria).
- Relatório individual integrado com horários/férias e agregação (dados reais; sem dados fictícios preenchidos).
- Relatórios agregados JSON/CSV/XLSX/PDF com filtros, permissões e auditoria.
- Backups cifrados (Fernet + gzip) e restauro verificado com SHA-256 e `PRAGMA integrity_check`.
- Endpoint `GET /api/schedule-presets` com escalas pré-definidas (ex.: turno por módulos com blocos de 08:00 a 22:10).

```powershell
cd "$ROOT\backend"
& "$ROOT\.venv\Scripts\python.exe" -m app.cli seed-m4
& "$ROOT\.venv\Scripts\python.exe" -m app.cli backup
& "$ROOT\.venv\Scripts\python.exe" -m app.cli backup-verify --file "$ROOT\backend\data\backups\<ficheiro>.enc"
& "$ROOT\.venv\Scripts\python.exe" -m app.cli restore --file "$ROOT\backend\data\backups\<ficheiro>.enc"
```

Ver `docs/ARQUITECTURA.md`, `docs/EXECUCAO.md` e os relatórios HTML em `C:\Users\Melas\AppData\Local\Temp\opencode\`.
