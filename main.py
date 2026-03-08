"""
main.py - Punto de entrada CLI del Archive Scraper.

Ejemplos::

    uv run main.py                             # Todas las fuentes
    uv run main.py -s "El País"                # Solo una fuente
    uv run main.py -m 3                        # Max 3 artículos por fuente
    uv run main.py --list                      # Lista de fuentes
    uv run main.py --dry-run                   # Simulación
"""

from __future__ import annotations

import argparse
import io
import logging
import sys

# Forzar UTF-8 en stdout/stderr (Windows usa cp1252 por defecto)
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

from archive_scraper.config import get_source_by_name, load_sources
from archive_scraper.processor import save_results
from archive_scraper.scraper import ScrapedPage, scrape_source

SEPARATOR = "─" * 60

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("archive_scraper")


# ── Comandos ─────────────────────────────────────────────────────


def list_sources() -> None:
    """Imprime la tabla de fuentes configuradas."""
    sources = load_sources()
    print(f"\n{SEPARATOR}")
    print(f" {'Nombre':<25} {'Idioma':<8} {'URL'}")
    print(SEPARATOR)
    for s in sources:
        print(f" {s['name']:<25} {s['language']:<8} {s['url']}")
    print(SEPARATOR)
    print(f" Total: {len(sources)} fuentes\n")


def run_scraper(
    sources: list[dict],
    *,
    dry_run: bool = False,
    max_articles: int = 0,
) -> list[ScrapedPage]:
    """Ejecuta el scraper para las fuentes indicadas."""
    if dry_run:
        print("\n[DRY RUN] Se procesarian las siguientes fuentes:")
        for s in sources:
            print(f"  - {s['name']} -> {s['url']}")
        if max_articles:
            print(f"  (limite: {max_articles} articulos por fuente)")
        return []

    total = len(sources)
    print(f"\n>>> Iniciando scraping de {total} fuente(s)...")
    if max_articles:
        print(f"    Limite: {max_articles} articulos por fuente")
    print()

    results: list[ScrapedPage] = []
    for i, source in enumerate(sources, 1):
        print(f"[{i}/{total}] Procesando: {source['name']} ({source['url']})")
        print("  Fase A: Descargando homepage y extrayendo enlaces...")

        page = scrape_source(source, max_articles=max_articles)
        results.append(page)

        if page.success:
            ok = sum(1 for a in page.articles if a.success)
            print(
                f"  [OK] {page.total_links_found} enlaces encontrados, "
                f"{ok}/{len(page.articles)} articulos extraidos via Jina Reader"
            )
        else:
            print(f"  [ERROR] {page.error}")

    # Resumen
    ok_sources = sum(1 for r in results if r.success)
    total_articles = sum(len(r.articles) for r in results)
    ok_articles = sum(1 for r in results for a in r.articles if a.success)
    print(f"\n{SEPARATOR}")
    print(f" Fuentes: {ok_sources}/{total} exitosas")
    print(f" Articulos: {ok_articles}/{total_articles} textos extraidos")
    print(SEPARATOR)

    return results


# ── CLI ──────────────────────────────────────────────────────────


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Archive Scraper — Extrae contenido de medios via Jina Reader API",
    )
    parser.add_argument("-s", "--source", type=str, help="Nombre de una fuente")
    parser.add_argument("-l", "--list", action="store_true", help="Listar fuentes")
    parser.add_argument("-d", "--dry-run", action="store_true", help="Simular")
    parser.add_argument("--label", type=str, default=None, help="Etiqueta de salida")
    parser.add_argument(
        "-m", "--max-articles", type=int, default=0,
        help="Max articulos por fuente (0 = sin limite)",
    )
    return parser


def main() -> None:
    args = _build_parser().parse_args()

    if args.list:
        list_sources()
        return

    # Seleccionar fuentes
    if args.source:
        source = get_source_by_name(args.source)
        if not source:
            print(f"\n[ERROR] Fuente '{args.source}' no encontrada. Usa --list.")
            sys.exit(1)
        sources = [source]
    else:
        sources = load_sources()

    results = run_scraper(sources, dry_run=args.dry_run, max_articles=args.max_articles)

    if results:
        print("\n>>> Guardando resultados...")
        saved = save_results(results, run_label=args.label)
        print(f"\nArchivos generados ({len(saved)}):")
        for name, path in saved.items():
            print(f"  - {name}: {path}")
        print()


if __name__ == "__main__":
    main()
