# Instruções de execução e verificação

## Pré-requisitos verificados
- Windows 11 IoT Enterprise LTSC Evaluation (activação até 16/03/2027)
- Python 3.12.0 em `C:\Users\Melas\AppData\Local\Programs\Python\Python312\python.exe`
- Node.js 26.15.1 / npm 11.21.3 em `C:\Program Files\nodejs\`
- Venv exclusivo em `C:\Users\Melas\Documents\Desenvolvimento\ISP_Piaget_RH\.venv`

## Passo 1 — arrancar API + PWA compilada
```powershell
cd 'C:\Users\Melas\Documents\Desenvolvimento\ISP_Piaget_RH\backend'
& 'C:\Users\Melas\Documents\Desenvolvimento\ISP_Piaget_RH\.venv\Scripts\python.exe' -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
Abrir `http://127.0.0.1:8000`. login: `admin` / `DemoISP2026!Ficticio`.

## Passo 2 — verificar saúde e dados
- `GET http://127.0.0.1:8000/api/health`
- `GET http://127.0.0.1:8000/api/auth/me` (com header `Authorization: Bearer <token>`)
- `GET http://127.0.0.1:8000/api/audit/verify`
- `GET http://127.0.0.1:8000/api/sync/bootstrap`

## Passo 3 — testes automatizados
```powershell
cd 'C:\Users\Melas\Documents\Desenvolvimento\ISP_Piaget_RH\backend'
& 'C:\Users\Melas\Documents\Desenvolvimento\ISP_Piaget_RH\.venv\Scripts\python.exe' -m pytest -q

cd 'C:\Users\Melas\Documents\Desenvolvimento\ISP_Piaget_RH\frontend'
npm.cmd test
npm.cmd run build
```

## Passo 3b — bases de dados e migração
```powershell
cd 'C:\Users\Melas\Documents\Desenvolvimento\ISP_Piaget_RH\backend'
& 'C:\Users\Melas\Documents\Desenvolvimento\ISP_Piaget_RH\.venv\Scripts\python.exe' -m alembic upgrade head
```
A base de demonstração está na revisão `0eac860b28d6 (head)`.

## Passo 4 — testes manuais sugeridos (Missão 3)
1. Abrir «Pesquisa e filtros»: combinar nome, número interno, BI (com permissão), departamento, categoria, situação e modalidade; ordenar, paginar e exportar CSV.
2. Abrir «Ficha» de um trabalhador: revisar groups A–D, editar (movimentos automáticos), carregar fotografia e documentos, gerar PDF do relatório individual.
3. Verificar «Painel» e alertas de contratos/documentos (valores vindos do SQL, janela de 30 dias).
4. Testar permissões: criar utilizador com `workers:read` e confirmar ocultação de BI/contactos/banco e remuneração; atribuir `workers:read_sensitive`, `workers:bank_read`, `bank_update`, `contracts:salary_read`, `reports:read` individualmente e confirmar auditoria `bank.read`, `salary.read`, `reports.generate`.
5. Missão 4: em «Segurança (MFA / Sessões)» configurar MFA TOTP e revogar uma sessão; em «Horários e férias» submeter e aprovar pedido pelos 3 passos; em «Relatórios agregados» exportar JSON/CSV/XLSX/PDF.
6. Backups cifrados: `python -m app.cli backup`, `backup-verify --file <caminho>`, `restore --file <caminho>`.
1. Criar utilizador comum em «Utilizadores»; atribuir apenas `workers:read`, `workers:create`, `workers:update`, `workers:delete` com âmbito `department` em «Permissões».
2. Iniciar sessão com esse utilizador: confirmar que vê só trabalhadores do seu departamento e sem campos sensíveis.
3. Conceder `workers:read_sensitive` e confirmar que BI/contactos/banco aparecem.
4. Em «Atribuições lectivas», confirmar que o docente fictício «Trabalhador Fictício Alfa» lecciona Matemática em Refinação (CT) e Economia (CESH).
5. Em «Trabalhadores» → «Transferir», transferir de departamento e confirmar que `employment_status` continua `active` e que surgiu um movimento.
6. Desactivar a rede no DevTools (offline), criar um trabalhador, voltar online e carregar em «Sincronizar agora».
7. Em «Auditoria» → «Verificar integridade», confirmar cadeia válida.

## Postgres central (quando o titular autorizar a conta Neon)
1. Criar projecto gratuito no Neon (pelo titular).
2. Definir `ISP_RH_DATABASE_URL` em `backend/.env` (nunca no código).
3. Executar `python -m alembic upgrade head` e `python -m app.cli bootstrap-admin`.
