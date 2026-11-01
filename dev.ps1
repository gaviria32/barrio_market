# dev.ps1 - Enciende BarrioMarket completo en desarrollo
$root = $PSScriptRoot
Set-Location $root

$python  = Join-Path $root ".venv\Scripts\python.exe"
$envFile = Join-Path $root ".env"
$logs    = Join-Path $root "logs"
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$procs = @()

function Stop-All {
    foreach ($p in $script:procs) {
        if ($p -and -not $p.HasExited) { taskkill /PID $p.Id /T /F | Out-Null }
    }
}

# 1. Docker: PostgreSQL y Redis
docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Docker Desktop no está activo. Ábralo, espere a que arranque y repita." -ForegroundColor Red
    exit 1
}
docker compose up -d --wait postgres redis
if ($LASTEXITCODE -ne 0) { Write-Host "No se pudo iniciar PostgreSQL/Redis." -ForegroundColor Red; exit 1 }

# 2. Migraciones (si ya están al día, no hace nada)
Push-Location (Join-Path $root "backend")
& $python -m alembic upgrade head
Pop-Location

# Localizar cloudflared por su ruta completa
$cf = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
if (-not $cf) {
    Write-Host "No se encontró cloudflared. Instálelo con: winget install Cloudflare.cloudflared" -ForegroundColor Red
    exit 1
}

try {
    # 3. Backend
    Write-Host "Iniciando backend..." -ForegroundColor Cyan
    $procs += Start-Process -FilePath $python `
        -ArgumentList "-m","uvicorn","app.main:app","--app-dir","backend","--host","0.0.0.0","--port","8000","--reload" `
        -WorkingDirectory $root -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput "$logs\backend.log" -RedirectStandardError "$logs\backend.err.log"

    # 4. Frontend
    Write-Host "Iniciando frontend..." -ForegroundColor Cyan
    $procs += Start-Process -FilePath "npm.cmd" -ArgumentList "run","dev" `
        -WorkingDirectory (Join-Path $root "frontend") -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput "$logs\frontend.log" -RedirectStandardError "$logs\frontend.err.log"

    # 5. Túnel HTTPS
    Write-Host "Creando túnel HTTPS..." -ForegroundColor Cyan
    $tunnelLog = "$logs\tunnel.err.log"
    $procs += Start-Process -FilePath $cf `
        -ArgumentList "tunnel","--url","http://localhost:5173" `
        -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput "$logs\tunnel.log" -RedirectStandardError $tunnelLog

    # 6. Leer la URL del túnel
    $url = $null
    for ($i = 0; $i -lt 40 -and -not $url; $i++) {
        Start-Sleep -Seconds 1
        if (Test-Path $tunnelLog) {
            $m = Select-String -Path $tunnelLog -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($m) { $url = $m.Matches[0].Value }
        }
    }
    if (-not $url) {
        Write-Host "No se pudo obtener la URL del túnel. Revise logs\tunnel.err.log" -ForegroundColor Red
        Stop-All
        exit 1
    }
    Start-Sleep -Seconds 3

    # 7. Poner la URL en el .env (sin BOM, para no romper la lectura)
    $lines = [System.IO.File]::ReadAllLines($envFile)
    $found = $false
    $lines = $lines | ForEach-Object {
        if ($_ -match '^MINIAPP_URL=') { $found = $true; "MINIAPP_URL=$url" } else { $_ }
    }
    if (-not $found) { $lines += "MINIAPP_URL=$url" }
    [System.IO.File]::WriteAllLines($envFile, $lines)

    Write-Host ""
    Write-Host "Todo listo. Mini App: $url" -ForegroundColor Green
    Write-Host "En Telegram escriba /menu para ver el botón actualizado." -ForegroundColor Green
    Write-Host "Para apagar todo, presione Ctrl + C." -ForegroundColor Yellow
    Write-Host ""

    # 8. Bot en primer plano: aquí ve sus registros
    & $python run_polling.py
}
finally {
    Write-Host "Apagando servicios..." -ForegroundColor Yellow
    Stop-All
}