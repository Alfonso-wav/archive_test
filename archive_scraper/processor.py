"""
processor.py - Procesamiento y almacenamiento de resultados.

Convierte los resultados del scraper (``ScrapedPage`` / ``Article``) en
DataFrames de Pandas y los guarda en CSV.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from archive_scraper.config import PROCESSED_DIR, RAW_DIR
from archive_scraper.scraper import ScrapedPage

logger = logging.getLogger(__name__)


# ── DataFrames ───────────────────────────────────────────────────


def pages_to_dataframe(pages: list[ScrapedPage]) -> pd.DataFrame:
    """DataFrame resumen: una fila por fuente."""
    records = [
        {
            "source_name": p.source_name,
            "source_url": p.source_url,
            "scraped_at": p.scraped_at,
            "homepage_title": p.homepage_title,
            "total_links_found": p.total_links_found,
            "articles_scraped": len(p.articles),
            "articles_successful": sum(1 for a in p.articles if a.success),
            "success": p.success,
            "error": p.error,
        }
        for p in pages
    ]
    df = pd.DataFrame(records)
    logger.info("DataFrame de fuentes creado: %s", df.shape)
    return df


def articles_to_dataframe(pages: list[ScrapedPage]) -> pd.DataFrame:
    """DataFrame de artículos: una fila por artículo con texto completo."""
    records = [
        {
            "source_name": p.source_name,
            "source_url": p.source_url,
            "article_title": art.title,
            "original_url": art.original_url,
            "archive_url": art.archive_url,
            "full_text": art.full_text,
            "full_text_length": len(art.full_text),
            "tokens_used": art.tokens_used,
            "success": art.success,
            "error": art.error,
            "scraped_at": p.scraped_at,
        }
        for p in pages
        for art in p.articles
    ]
    df = pd.DataFrame(records)
    logger.info("DataFrame de artículos creado: %s", df.shape)
    return df


# ── Persistencia ─────────────────────────────────────────────────


def save_results(
    pages: list[ScrapedPage],
    run_label: str | None = None,
) -> dict[str, Path]:
    """Guarda DataFrames en CSV y HTML crudo por artículo.

    Args:
        pages: Resultados del scraping.
        run_label: Etiqueta para los ficheros (default: timestamp UTC).

    Returns:
        Mapa ``nombre → ruta`` de los archivos generados.
    """
    if run_label is None:
        run_label = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    saved: dict[str, Path] = {}

    # CSV de fuentes
    df_pages = pages_to_dataframe(pages)
    path = PROCESSED_DIR / f"pages_{run_label}.csv"
    df_pages.to_csv(path, index=False)
    saved["pages_csv"] = path
    logger.info("Guardado: %s", path)

    # CSV de artículos
    df_articles = articles_to_dataframe(pages)
    if not df_articles.empty:
        path = PROCESSED_DIR / f"articles_{run_label}.csv"
        df_articles.to_csv(path, index=False)
        saved["articles_csv"] = path
        logger.info("Guardado: %s", path)

    # HTML crudo (un archivo por artículo exitoso, si disponible)
    for p in pages:
        if not p.success:
            continue
        slug = p.source_name.lower().replace(" ", "_").replace(".", "")
        for idx, art in enumerate(p.articles):
            if art.success and art.raw_html:
                raw_path = RAW_DIR / f"{slug}_art{idx:03d}_{run_label}.html"
                raw_path.write_text(art.raw_html, encoding="utf-8")
                saved[f"raw_{slug}_art{idx:03d}"] = raw_path

    return saved
