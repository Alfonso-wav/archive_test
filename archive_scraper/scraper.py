"""
scraper.py - Motor de extraccion via Jina Reader API.

Fase A - Jina Reader con X-Target-Selector (headlines) para obtener
         los enlaces a articulos desde la homepage de cada medio.
Fase B - Para cada articulo, Jina Reader obtiene el texto completo
         en formato Markdown limpio.

Jina Reader convierte cualquier URL en Markdown limpio optimizado para
LLMs, manejando internamente JavaScript, Cloudflare y otros obstaculos
mediante su motor de navegacion (Puppeteer).
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests

from archive_scraper.config import (
    JINA_API_KEY,
    JINA_BASE_URL,
    JINA_MAX_RETRIES,
    JINA_REQUEST_DELAY,
    JINA_REQUEST_TIMEOUT,
    MAX_CONSECUTIVE_FAILURES,
    MIN_ARTICLE_TEXT_LENGTH,
    MIN_TITLE_LENGTH,
)

logger = logging.getLogger(__name__)


# -- Extensiones y rutas que nunca son articulos ------------------
_NON_ARTICLE_PREFIXES = (
    "/tag/", "/tags/", "/category/", "/categories/",
    "/author/", "/authors/", "/search", "/login", "/register",
    "/about", "/contact", "/privacy", "/terms",
    "/rss", "/feed", "/newsletter", "/subscribe",
    "/podcast", "/gallery", "/preference/",
)
_NON_ARTICLE_EXTENSIONS = (
    ".jpg", ".png", ".gif", ".pdf", ".xml",
    ".json", ".css", ".js", ".svg", ".webp",
)


# =================================================================
#  Modelos de datos
# =================================================================


@dataclass
class Article:
    """Articulo individual extraido via Jina Reader."""

    title: str
    original_url: str = ""
    archive_url: str = ""       # URL de Jina Reader usada
    full_text: str = ""         # Markdown limpio
    raw_html: str = ""          # Reservado (vacio con Jina)
    snippet: str = ""
    section: str = ""
    success: bool = False
    error: str = ""
    tokens_used: int = 0        # Tokens reportados por Jina


@dataclass
class ScrapedPage:
    """Resultado del scraping completo de una fuente."""

    source_name: str
    source_url: str
    scraped_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    homepage_title: str = ""
    total_links_found: int = 0
    articles: list[Article] = field(default_factory=list)
    success: bool = False
    error: str = ""


# =================================================================
#  Jina Reader helpers
# =================================================================


def _build_jina_session() -> requests.Session:
    """Crea una sesion HTTP con headers base para Jina Reader API."""
    session = requests.Session()
    session.headers.update({
        "Accept": "application/json",
        "User-Agent": "ArchiveScraper/0.2.0",
    })
    if JINA_API_KEY:
        session.headers["Authorization"] = f"Bearer {JINA_API_KEY}"
    return session


def _jina_delay() -> None:
    """Espera entre requests para respetar el rate limit de Jina."""
    time.sleep(JINA_REQUEST_DELAY)


def _jina_request(
    session: requests.Session,
    url: str,
    *,
    extra_headers: dict | None = None,
) -> dict | None:
    """Hace una peticion a Jina Reader API con reintentos ante rate limit.

    Returns:
        dict con ``data`` de la respuesta JSON de Jina, o None si falla.
    """
    headers = dict(extra_headers) if extra_headers else {}

    for attempt in range(1, JINA_MAX_RETRIES + 1):
        try:
            resp = session.get(url, headers=headers, timeout=JINA_REQUEST_TIMEOUT)

            if resp.status_code == 200:
                body = resp.json()
                if body.get("code") == 200:
                    return body.get("data", {})
                logger.warning("Jina code %s para %s", body.get("code"), url)
                return None

            if resp.status_code == 429:
                wait = 60 / (attempt + 1)
                logger.warning(
                    "Jina rate limit (429) -- reintento %d/%d, esperando %.0fs...",
                    attempt, JINA_MAX_RETRIES, wait,
                )
                time.sleep(wait)
                continue

            logger.warning("Jina HTTP %d para %s", resp.status_code, url)
            return None

        except requests.Timeout:
            logger.warning("Jina timeout para %s (intento %d/%d)", url, attempt, JINA_MAX_RETRIES)
            if attempt < JINA_MAX_RETRIES:
                time.sleep(5)
                continue
            return None
        except Exception as exc:
            logger.error("Error en Jina request %s: %s", url, exc)
            return None

    return None


# =================================================================
#  Fase A - Homepage -> enlaces a articulos
# =================================================================


def _is_article_url(url: str, base_url: str) -> bool:
    """Heuristica para decidir si *url* apunta a un articulo individual."""
    parsed = urlparse(url)
    base_parsed = urlparse(base_url)

    # Mismo dominio (acepta subdominios)
    base_domain = base_parsed.netloc.replace("www.", "")
    url_domain = parsed.netloc.replace("www.", "")
    if not url_domain.endswith(base_domain):
        return False

    path = parsed.path.rstrip("/")
    if not path or path == "/":
        return False

    path_lower = path.lower()
    for prefix in _NON_ARTICLE_PREFIXES:
        if path_lower == prefix.rstrip("/") or (
            prefix.endswith("/") and path_lower.startswith(prefix)
        ):
            return False

    if path_lower.endswith(_NON_ARTICLE_EXTENSIONS):
        return False

    # Minimo 2 segmentos de ruta (ej. /seccion/slug-articulo)
    segments = [s for s in path.split("/") if s]
    return len(segments) >= 2


def _extract_links_from_markdown(markdown: str, base_url: str) -> list[dict]:
    """Extrae enlaces [titulo](url) del Markdown devuelto por Jina.

    Filtra URLs que no parecen articulos (tags, authors, gallery, etc.).
    """
    pattern = r'\[([^\]]+)\]\((https?://[^)]+)\)'
    links: list[dict] = []
    seen_urls: set[str] = set()

    for match in re.finditer(pattern, markdown):
        title = match.group(1).strip()
        url = match.group(2).strip()

        if not title or len(title) < MIN_TITLE_LENGTH:
            continue
        if url in seen_urls:
            continue
        if not _is_article_url(url, base_url):
            continue

        links.append({"title": title, "url": url})
        seen_urls.add(url)

    return links


def _fetch_homepage_links(
    source: dict,
    session: requests.Session,
) -> tuple[str, list[dict]]:
    """Fase A: obtiene enlaces a articulos de la homepage via Jina Reader.

    Para la mayoria de fuentes usa ``X-Target-Selector`` con el selector
    ``headlines`` de sources.json.  The Guardian es la excepcion: timeout
    con selectores complejos, asi que se procesa sin selector.

    Returns:
        Tupla (homepage_title, lista de {title, url}).
    """
    jina_url = f"{JINA_BASE_URL}/{source['url']}"
    headlines_sel = source.get("selectors", {}).get("headlines", "")

    headers: dict[str, str] = {}
    # The Guardian: timeout con selectores CSS en Jina
    if headlines_sel and "theguardian" not in source["url"]:
        headers["X-Target-Selector"] = headlines_sel

    logger.info("Fase A: Obteniendo titulares de %s via Jina Reader", source["name"])
    data = _jina_request(session, jina_url, extra_headers=headers)

    if not data:
        logger.warning("Fase A fallida para %s", source["name"])
        return "", []

    homepage_title = data.get("title", "")
    content = data.get("content", "")
    tokens = data.get("usage", {}).get("tokens", 0)

    logger.info(
        "Fase A OK: %s -- %s chars Markdown, %d tokens",
        source["name"], f"{len(content):,}", tokens,
    )

    links = _extract_links_from_markdown(content, source["url"])
    logger.info("Extraidos %d enlaces de articulos de %s", len(links), source["name"])
    return homepage_title, links


# =================================================================
#  Fase B - Article URL -> texto completo via Jina Reader
# =================================================================


def _fetch_article_text(
    link_info: dict,
    source: dict,
    session: requests.Session,
) -> Article:
    """Fase B: obtiene el texto completo de un articulo via Jina Reader.

    Returns:
        Article con full_text en Markdown limpio.
    """
    article = Article(
        title=link_info["title"],
        original_url=link_info["url"],
    )

    jina_url = f"{JINA_BASE_URL}/{link_info['url']}"
    article.archive_url = jina_url

    data = _jina_request(session, jina_url)
    if not data:
        article.error = "Jina Reader no pudo obtener el articulo"
        return article

    jina_title = data.get("title", "")
    content = data.get("content", "")
    tokens = data.get("usage", {}).get("tokens", 0)

    if jina_title:
        article.title = jina_title
    article.full_text = content
    article.tokens_used = tokens

    if len(content) < MIN_ARTICLE_TEXT_LENGTH:
        article.error = f"Texto insuficiente ({len(content)} chars)"
        return article

    article.success = True
    logger.info("    OK -- %s chars, %d tokens", f"{len(content):,}", tokens)
    return article


# =================================================================
#  Orquestador principal
# =================================================================


def scrape_source(source: dict, *, max_articles: int = 0) -> ScrapedPage:
    """Pipeline completo para una fuente via Jina Reader API.

    1. **Fase A**: Jina Reader + headlines selector -> enlaces a articulos.
    2. **Fase B**: Jina Reader por articulo -> texto completo Markdown.
    """
    result = ScrapedPage(
        source_name=source["name"],
        source_url=source["url"],
    )

    session = _build_jina_session()

    # -- Fase A -------------------------------------------------------
    try:
        _jina_delay()
        homepage_title, article_links = _fetch_homepage_links(source, session)
        result.homepage_title = homepage_title
        result.total_links_found = len(article_links)

        if not article_links:
            result.error = "No se encontraron enlaces a articulos en la homepage"
            return result

        if max_articles > 0:
            article_links = article_links[:max_articles]
            logger.info(
                "Limitando a %d articulos (de %d encontrados)",
                max_articles, result.total_links_found,
            )
    except Exception as exc:
        result.error = f"Error en Fase A: {exc}"
        logger.error("[X] %s: %s", source["name"], result.error)
        return result

    # -- Fase B -------------------------------------------------------
    consecutive_failures = 0

    for i, link_info in enumerate(article_links, 1):
        logger.info("  [%d/%d] %s", i, len(article_links), link_info["title"][:70])

        _jina_delay()
        article = _fetch_article_text(link_info, source, session)
        result.articles.append(article)

        if article.success:
            consecutive_failures = 0
        else:
            consecutive_failures += 1
            if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                logger.warning(
                    "Abortando %s: %d fallos consecutivos",
                    source["name"], MAX_CONSECUTIVE_FAILURES,
                )
                break

    session.close()

    ok = sum(1 for a in result.articles if a.success)
    result.success = ok > 0
    if not result.success and not result.error and result.articles:
        first_err = next((a.error for a in result.articles if a.error), "")
        result.error = first_err or "Ningun articulo extraido correctamente"

    total_tokens = sum(a.tokens_used for a in result.articles)
    logger.info(
        "=> %s: %d/%d articulos extraidos (%d links, %d tokens)",
        source["name"], ok, len(result.articles),
        result.total_links_found, total_tokens,
    )
    return result
