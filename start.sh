#!/usr/bin/env bash
# start.sh — Levanta los contenedores Docker del proyecto.
# Si ya están corriendo, los baja primero y los vuelve a levantar.

set -euo pipefail

cd "$(dirname "$0")"

echo "==> Bajando contenedores existentes (si los hay)..."
docker compose down --remove-orphans 2>/dev/null || true

echo "==> Construyendo y levantando contenedores..."
docker compose up --build -d

echo "==> Estado de los servicios:"
docker compose ps

echo ""
echo "Backend:   http://localhost:8787"
echo "Frontend:  http://localhost:8080"
echo "Logs:      docker compose logs -f"
