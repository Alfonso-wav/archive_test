"""
config.py - Configuración global y gestión de fuentes.

Centraliza rutas, constantes de red y parámetros de Jina Reader API.
Carga las fuentes desde ``sources.json``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

# ── Rutas del proyecto ───────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SOURCES_FILE = PROJECT_ROOT / "sources.json"
DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"

# Crear directorios de datos si no existen
for _d in (DATA_DIR, RAW_DIR, PROCESSED_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# ── Jina Reader API ─────────────────────────────────────────────
JINA_BASE_URL = "https://r.jina.ai"
JINA_API_KEY = os.getenv("JINA_API_KEY", "")

# Rate limit: 20 RPM sin API key, 500 RPM con API key.
# Delay entre requests (segundos): 3s seguro para free tier (20 RPM).
JINA_REQUEST_DELAY = float(os.getenv("JINA_REQUEST_DELAY", "3"))
JINA_REQUEST_TIMEOUT = 30     # Timeout por petición (segundos)
JINA_MAX_RETRIES = 2          # Reintentos ante 429

# ── Extracción ──────────────────────────────────────────────────
MIN_ARTICLE_TEXT_LENGTH = 50  # Chars mínimos para considerar texto válido
MIN_TITLE_LENGTH = 5         # Chars mínimos para considerar un título válido
MAX_CONSECUTIVE_FAILURES = 3  # Fallos seguidos antes de abortar fuente


# ── Funciones de carga ───────────────────────────────────────────

def load_sources() -> list[dict]:
    """Carga la lista de fuentes desde sources.json."""
    with open(SOURCES_FILE, encoding="utf-8") as f:
        data = json.load(f)
    return data["sources"]


def get_source_by_name(name: str) -> dict | None:
    """Devuelve una fuente por su nombre (case-insensitive)."""
    for src in load_sources():
        if src["name"].lower() == name.lower():
            return src
    return None
