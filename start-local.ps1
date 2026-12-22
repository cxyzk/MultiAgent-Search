param([switch]$MilvusOnly)
$ErrorActionPreference = 'Stop'
$compose = Join-Path $PSScriptRoot 'compose.milvus.yaml'
docker compose -f $compose up -d --wait --wait-timeout 150
if ($LASTEXITCODE) { throw 'Milvus Standalone failed to start. Check Docker Desktop and Compose logs.' }
$reply = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:19530/v2/vectordb/collections/list' -Body '{"dbName":"default"}' -ContentType 'application/json' -TimeoutSec 10
if ($reply.code -ne 0) { throw 'Milvus REST check failed' }
Write-Host 'Milvus Standalone ready at http://127.0.0.1:19530'
if ($MilvusOnly) { return }
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
$backend = Join-Path $PSScriptRoot 'backend'
if (!(Test-Path -LiteralPath $python)) { throw 'Create .venv and install backend/requirements.txt first.' }
Push-Location $backend
try {
    & $python -m alembic upgrade head
    if ($LASTEXITCODE) { throw 'PostgreSQL migration failed' }
    if (Get-NetTCPConnection -State Listen -LocalPort 8001 -ErrorAction SilentlyContinue) {
        Write-Host 'Port 8001 is already in use. Leaving the existing backend running.'
        return
    }
    & $python run.py
} finally { Pop-Location }
