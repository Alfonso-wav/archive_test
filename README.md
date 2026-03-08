# Archive Scraper — Proof of Concept

Scraper que extrae contenido textual completo de artículos de grandes medios de comunicación internacionales utilizando **archive.is** como intermediario para eludir muros de pago y bloqueos.

## Requisitos previos

- Python ≥ 3.10
- [uv](https://docs.astral.sh/uv/) (gestor de paquetes)
- Chromium (se instala con `playwright install chromium`)

## Instalación

```bash
uv sync
uv run playwright install chromium
```

## Uso

```bash
# Ver fuentes disponibles
uv run main.py --list

# Scrapear todas las fuentes
uv run main.py

# Scrapear una fuente específica
uv run main.py -s "El País"

# Limitar a N artículos por fuente
uv run main.py -m 3

# Simular sin ejecutar (dry run)
uv run main.py --dry-run

# Con etiqueta personalizada para el nombre de los ficheros
uv run main.py --label mi_test
```

> **Nota sobre CAPTCHA:** La primera vez que se accede a archive.is puede
> aparecer un reCAPTCHA en la ventana del navegador. Resuélvelo manualmente
> una sola vez; las cookies se guardan en `.browser_data/` y se reutilizan
> en futuras ejecuciones.

## Estructura

```
archive_test/
├── archive_scraper/          # Paquete principal
│   ├── __init__.py
│   ├── config.py             # Configuración y constantes centralizadas
│   ├── scraper.py            # Motor de extracción (Fase A + Fase B)
│   └── processor.py          # DataFrames (Pandas) y persistencia CSV
├── data/
│   ├── raw/                  # HTML crudo de cada artículo archivado
│   └── processed/            # CSVs procesados (fuentes + artículos)
├── notebooks/                # Jupyter Notebooks para EDA
├── sources.json              # Configuración de fuentes y selectores
├── main.py                   # Punto de entrada CLI
└── pyproject.toml
```

## Flujo de extracción

| Fase | Herramienta | Qué hace |
|------|-------------|----------|
| **A** | curl_cffi | Descarga la homepage original → extrae URLs de artículos |
| **B** | Playwright (Chromium) | Cada URL → `archive.is/newest/<url>` → texto completo |

## Datos de salida

Cada ejecución genera:

| Archivo | Descripción |
|---------|-------------|
| `pages_*.csv` | Resumen por fuente (enlaces encontrados, artículos extraídos, éxito) |
| `articles_*.csv` | Un artículo por fila con `full_text`, `original_url`, `archive_url` |
| `data/raw/*.html` | HTML crudo de archive.is por artículo |

## Fuentes configuradas

| Medio | Idioma | País |
|-------|--------|------|
| El País | es | ES |
| The Economist | en | GB |
| Die Zeit | de | DE |
| Le Monde | fr | FR |
| The New York Times | en | US |
| The Guardian | en | GB |
| Corriere della Sera | it | IT |
| Folha de S.Paulo | pt | BR |

## Añadir una nueva fuente

Añade una entrada en `sources.json`:

```json
{
  "name": "Nombre del Medio",
  "url": "https://www.ejemplo.com",
  "language": "es",
  "country": "ES",
  "selectors": {
    "articles": "article",
    "headlines": "h2 a, h3 a",
    "main_content": "main, article"
  }
}
```
