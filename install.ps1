# install.ps1 — Instalação automática do projeto ISP RH no Windows
$ErrorActionPreference = "Stop"
$ROOT = Split-Path -Parent $MyInvocation.MyCommand.Path

function Assert-Command($name) {
    if (-not (Get-Command $name -ErrorAction SilentlyContinue)) {
        throw "$name não encontrado no PATH. Instale Python 3.12 e Node.js."
    }
}

# 1. Pré-requisitos
Write-Host "==> Verificando pré-requisitos (Python 3.12, Node.js)..."
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "Python 3.12 ou superior é necessário."
}
Assert-Command "npm"

# 2. Venv (se ainda não existir)
if (-not (Test-Path "$ROOT\.venv")) {
    Write-Host "==> A criar venv em $ROOT\.venv"
    python -m venv "$ROOT\.venv"
}

# 3. Dependências do backend
Write-Host "==> Instalando dependências do backend"
& "$ROOT\.venv\Scripts\python.exe" -m pip install -r "$ROOT\backend\requirements.txt"

# 4. Frontend: npm ci (se necessário) + build
if (-not (Test-Path "$ROOT\frontend\node_modules")) {
    Write-Host "==> A instalar dependências do frontend (npm ci)"
    Set-Location "$ROOT\frontend"
    npm ci
}
Write-Host "==> Compilando frontend (npm run build)"
Set-Location "$ROOT\frontend"
npm run build

# 5. Resultado
Write-Host ""
Write-Host "Instalação concluída."
Write-Host "Para arrancar o backend (em uma nova janela, a partir de backend):"
Write-Host "  & `"$ROOT\.venv\Scripts\python.exe`" -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
Write-Host "Para arrancar o frontend (hot reload):"
Write-Host "  cd `"$ROOT\frontend`"; npm run dev"
Write-Host "Abrir: http://127.0.0.1:8000 (PWA servida pelo backend)"
