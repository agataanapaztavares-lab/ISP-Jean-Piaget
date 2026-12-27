# Deploy online — Render Postgres + serviço Docker (Render)

Plataforma completa (API FastAPI + PWA React) alojada online, tudo na conta do Render, usando o **Render Postgres** (free) como base de dados.

O PC local continua a funcionar com SQLite (desenvolvimento/offline). Para trabalhar online e sincronizar dados entre o PC e o servidor, basta apontar o frontend local para a API online (`VITE_API_URL`).

## Passo 1 — Criar conta no Render

1. Ir a <https://render.com> e criar conta (GitHub/Google/email).
2. **New + → Blueprint** e selecionar o repositório `ISP_Piaget_RH`.
3. O Blueprint (`render.yaml`) cria:
   - **Base de dados:** `isp-rh-db` (Render Postgres, free).
   - **Serviço web:** `isp-rh` (runtime Docker, Dockerfile `./Dockerfile`), ligado à base acima.

Não precisas de copiar a connection string: o Blueprint define `ISP_RH_DATABASE_URL` automaticamente a partir da propriedade `connectionString` do banco.

> Nota: a connection string fornecida pelo Render usa o esquema `postgresql://...`. A aplicação aceita esse formato e converte automaticamente para `postgresql+psycopg://...` (ver `backend/app/config.py`).

### Criar a base de dados manualmente (sem Blueprint)

1. No dashboard do Render, clicar em **New +** (canto superior direito).
2. Escolher **PostgreSQL**.
3. Definir um nome (ex.: `isp-rh-db`) e confirmar (plano free: 0.1 CPU / 256 MB / 1 GB).
4. Após criação, copiar a *Connection string* (ex.: `postgresql://USER:PASS@HOST:PORT/DATABASE?sslmode=require`).

Não precisas de copiar a connection string se usar o Blueprint (o `render.yaml` liga a base ao serviço automaticamente).

## Passo 2 — Variáveis de ambiente

O Blueprint define:
- `ISP_RH_DATABASE_URL` — ligada ao Render Postgres (via `fromDatabase`).
- `ISP_RH_JWT_SECRET` — gerada automaticamente (`generateValue: true`).
- `ISP_RH_ENVIRONMENT=production`
- `ISP_RH_TIMEZONE=Africa/Luanda`

## Passo 3 — Deploy

O deploy constrói duas etapas:

1. **frontend-build**: `npm ci` + `npm run build` (PWA em `frontend/dist`).
2. **runtime**: instala `backend/requirements.txt`, copia o código e roda `alembic upgrade head` (migrações no Postgres) e depois o uvicorn.

Health check: `GET /api/health`.

Após o deploy, o serviço está em `https://isp-rh.onrender.com` (frontend + API na mesma origem).

## Passo 4 — Dados de demonstração (opcional)

Com o `ISP_RH_DATABASE_URL` definido (mesmo formato `postgresql://...`), a partir de um terminal:

```powershell
cd C:\Users\Melas\Documents\Desenvolvimento\ISP_Piaget_RH\backend
$env:ISP_RH_DATABASE_URL = '<connectionString do Render Postgres>'
& "$ROOT\.venv\Scripts\python.exe" -m app.cli bootstrap-admin --password 'SenhaFicticiaLonga2026!'
& "$ROOT\.venv\Scripts\python.exe" -m app.cli seed-demo
& "$ROOT\.venv\Scripts\python.exe" -m app.cli seed-m4
```

Ou usar o fluxo de bootstrap pela API (`POST /api/auth/bootstrap`).

## Passo 5 — Sincronização entre o PC local e o online

O frontend usa `VITE_API_URL` (ver `frontend/src/api.ts`) para escolher a API. Para trabalhar contra o servidor online a partir do PC:

1. Criar (ou editar) `frontend/.env.local` com:
   ```
   VITE_API_URL=https://isp-rh.onrender.com
   ```
2. Reiniciar o dev server do frontend (`npm run dev`).
3. O PWA passa a usar a API online; alterações locais são enviadas (`/api/sync/push`) e o servidor online sincroniza; pull (`/api/sync/pull?since=<cursor>`) traz dados do online.

Quando estiver offline, o PWA usa o SQLite local (outbox) e sincroniza ao voltar online.

## Notas

- A BD online é a autoridade (Render Postgres). O SQLite local é só para desenvolvimento/offline.
- Backups cifrados (`app.cli backup`) aplicam-se ao SQLite local; não são replicados para o Postgres.
- Se preferir outra stack (ex.: Neon), basta ajustar o `render.yaml`.
- Alternativa: para criar o serviço manualmente no dashboard (New + → Web Service → Docker), use o ficheiro `render.env` (raiz) como template das variáveis de ambiente.
