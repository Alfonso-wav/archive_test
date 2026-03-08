# start.ps1 — Levanta los contenedores Docker del proyecto.
# Si ya están corriendo, los baja primero y los vuelve a levantar.

Set-Location $PSScriptRoot

# Verificar que Docker daemon está corriendo
$dockerOk = docker info 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "==> Docker no esta corriendo. Iniciando Docker Desktop..." -ForegroundColor Cyan
    Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe"
    Write-Host "    Esperando a que Docker arranque..." -ForegroundColor Cyan
    $timeout = 60
    $elapsed = 0
    while ($elapsed -lt $timeout) {
        Start-Sleep -Seconds 3
        $elapsed += 3
        docker info 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) {
            Write-Host "    Docker listo." -ForegroundColor Green
            break
        }
        Write-Host "    Esperando... ($elapsed s)" -ForegroundColor DarkGray
    }
    if ($elapsed -ge $timeout) {
        Write-Host "ERROR: Docker no arranco en $timeout segundos. Abrelo manualmente." -ForegroundColor Red
        exit 1
    }
}

Write-Host "==> Bajando contenedores existentes (si los hay)..." -ForegroundColor Yellow
docker compose down --remove-orphans 2>$null

Write-Host "==> Construyendo y levantando contenedores..." -ForegroundColor Yellow
docker compose up --build -d

Write-Host "==> Estado de los servicios:" -ForegroundColor Green
docker compose ps

Write-Host ""
Write-Host "Backend:   http://localhost:8787"
Write-Host "Frontend:  http://localhost:8080"
Write-Host "Logs:      docker compose logs -f"
