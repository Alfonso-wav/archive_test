"""
server.py — Servidor local para el dashboard de Archive Scraper (Jina Reader).

Sirve archivos estáticos de ./dashboard y expone:
  POST /api/run        → lanza el scraper y devuelve resultados JSON
  POST /api/run/stream → lanza el scraper con logs en tiempo real (SSE)
  GET  /api/sources    → lista de fuentes disponibles

Uso:
    uv run server.py
    uv run server.py --port 8787
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import queue
import sys
import threading
import time
from http import HTTPStatus
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

# Forzar UTF-8 en Windows
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

from archive_scraper.config import load_sources
from archive_scraper.processor import save_results
from archive_scraper.scraper import scrape_source

logger = logging.getLogger("dashboard.server")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%H:%M:%S",
)

DASHBOARD_DIR = Path(__file__).parent / "dashboard"

# Guard against concurrent scraper runs
_scraper_lock = threading.Lock()
_cancel_event = threading.Event()


# ── SSE Log Handler ──────────────────────────────────────────────

class SSELogHandler(logging.Handler):
    """Intercepta mensajes de log y los envia a una cola SSE."""

    def __init__(self, log_queue: queue.Queue):
        super().__init__()
        self.log_queue = log_queue

    def emit(self, record: logging.LogRecord):
        try:
            level = record.levelname.lower()
            msg = self.format(record)
            self.log_queue.put({"type": "log", "level": level, "message": msg})
        except Exception:
            pass


class DashboardHandler(SimpleHTTPRequestHandler):
    """Serve static files from dashboard/ + API endpoints."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DASHBOARD_DIR), **kwargs)

    # ── Routing ──────────────────────────────────────────────────

    def do_GET(self):
        if self.path == "/api/sources":
            self._handle_sources()
        elif self.path == "/api/refresh":
            self._handle_refresh()
        else:
            super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/run":
            self._handle_run()
        elif parsed.path == "/api/run/stream":
            self._handle_run_stream()
        elif parsed.path == "/api/run/cancel":
            self._handle_cancel()
        else:
            self._json_response({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    def do_OPTIONS(self):
        """Handle CORS preflight."""
        self.send_response(HTTPStatus.NO_CONTENT)
        self._cors_headers()
        self.end_headers()

    # ── API handlers ─────────────────────────────────────────────

    def _handle_sources(self):
        """GET /api/sources → list of source names."""
        sources = load_sources()
        data = [{"name": s["name"], "url": s["url"], "language": s["language"]} for s in sources]
        self._json_response(data)

    def _handle_refresh(self):
        """GET /api/refresh → regenerate dashboard JSON from latest CSVs."""
        try:
            self._refresh_dashboard_json(results=None)
            self._json_response({"status": "ok", "message": "Dashboard JSON actualizado"})
        except Exception as exc:
            logger.exception("Error en /api/refresh")
            self._json_response(
                {"status": "error", "message": str(exc)},
                HTTPStatus.INTERNAL_SERVER_ERROR,
            )

    def _handle_run(self):
        """POST /api/run → execute scraper and return summary.

        Body (optional JSON):
            { "source": "El País", "max_articles": 1 }
        """
        # Parse body
        body = self._read_json_body()

        source_filter = body.get("source", None)
        sources_filter = body.get("sources", None)
        max_articles = body.get("max_articles", 1)

        logger.info(
            "API /run → body=%s, sources_filter=%s",
            json.dumps(body, ensure_ascii=False), sources_filter,
        )

        # Prevent concurrent runs
        if not _scraper_lock.acquire(blocking=False):
            self._json_response(
                {"status": "busy", "message": "Ya hay un scraping en curso. Espera a que termine."},
                HTTPStatus.TOO_MANY_REQUESTS,
            )
            return

        try:
            all_sources = load_sources()

            if sources_filter and isinstance(sources_filter, list):
                sources = [s for s in all_sources if s["name"] in sources_filter]
                if not sources:
                    self._json_response(
                        {"status": "error", "message": "Ninguna de las fuentes seleccionadas fue encontrada."},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
            elif source_filter:
                sources = [s for s in all_sources if s["name"] == source_filter]
                if not sources:
                    self._json_response(
                        {"status": "error", "message": f"Fuente '{source_filter}' no encontrada."},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
            else:
                sources = all_sources

            logger.info(
                "API /run → %d fuente(s), max_articles=%d", len(sources), max_articles
            )

            # Run scraper
            results = []
            for src in sources:
                logger.info("  Scraping: %s", src["name"])
                page = scrape_source(src, max_articles=max_articles)
                results.append(page)

            # Save CSVs + raw HTML
            saved = {}
            if results:
                saved = save_results(results)
                logger.info("Guardados %d ficheros", len(saved))

            # Re-export dashboard JSON
            self._refresh_dashboard_json(results)

            # Build response
            summary = {
                "status": "ok",
                "sources_total": len(sources),
                "sources_ok": sum(1 for r in results if r.success),
                "articles_total": sum(len(r.articles) for r in results),
                "articles_ok": sum(1 for r in results for a in r.articles if a.success),
                "files_saved": {k: str(v) for k, v in saved.items()},
                "details": [],
            }
            for r in results:
                detail = {
                    "source": r.source_name,
                    "success": r.success,
                    "links_found": r.total_links_found,
                    "articles_scraped": len(r.articles),
                    "articles_ok": sum(1 for a in r.articles if a.success),
                    "error": r.error,
                }
                summary["details"].append(detail)

            self._json_response(summary)

        except Exception as exc:
            logger.exception("Error en /api/run")
            self._json_response(
                {"status": "error", "message": str(exc)},
                HTTPStatus.INTERNAL_SERVER_ERROR,
            )
        finally:
            _scraper_lock.release()

    def _handle_cancel(self):
        """POST /api/run/cancel → cancela la ejecución en curso."""
        if _scraper_lock.locked():
            _cancel_event.set()
            self._json_response({"status": "ok", "message": "Cancelación solicitada."})
        else:
            self._json_response({"status": "noop", "message": "No hay ejecución en curso."})

    def _handle_run_stream(self):
        """POST /api/run/stream → SSE stream con logs en tiempo real.

        Envía eventos SSE mientras el scraper se ejecuta:
          event: log    → mensajes de progreso
          event: phase  → cambios de fase (A/B)
          event: source → inicio/fin de cada fuente
          event: result → resultado final JSON
        """
        # Parse body
        body = self._read_json_body()

        source_filter = body.get("source", None)
        sources_filter = body.get("sources", None)
        max_articles = body.get("max_articles", 1)

        logger.info(
            "SSE /run/stream → body=%s, sources_filter=%s",
            json.dumps(body, ensure_ascii=False), sources_filter,
        )

        # Prevent concurrent runs
        if not _scraper_lock.acquire(blocking=False):
            self.send_response(HTTPStatus.OK)
            self._cors_headers()
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            self._sse_event("error", {"message": "Ya hay un scraping en curso."})
            return

        try:
            all_sources = load_sources()
            if sources_filter and isinstance(sources_filter, list):
                sources = [s for s in all_sources if s["name"] in sources_filter]
                if not sources:
                    self.send_response(HTTPStatus.OK)
                    self._cors_headers()
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    self._sse_event("error", {"message": "Ninguna de las fuentes seleccionadas fue encontrada."})
                    return
            elif source_filter:
                sources = [s for s in all_sources if s["name"] == source_filter]
                if not sources:
                    self.send_response(HTTPStatus.OK)
                    self._cors_headers()
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    self._sse_event("error", {"message": f"Fuente '{source_filter}' no encontrada."})
                    return
            else:
                sources = all_sources

            # Send SSE headers — close connection when handler returns
            # so the browser's ReadableStream gets 'done'
            self.close_connection = True
            _cancel_event.clear()
            self.send_response(HTTPStatus.OK)
            self._cors_headers()
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            # Setup log interceptor
            log_queue: queue.Queue = queue.Queue()
            sse_handler = SSELogHandler(log_queue)
            sse_handler.setFormatter(logging.Formatter("%(name)s | %(message)s"))

            # Attach to scraper + server loggers
            scraper_logger = logging.getLogger("archive_scraper")
            server_log = logging.getLogger("dashboard.server")
            scraper_logger.addHandler(sse_handler)
            server_log.addHandler(sse_handler)

            start_time = time.time()
            total = len(sources)
            self._sse_event("start", {
                "sources_total": total,
                "max_articles": max_articles,
                "message": f"Iniciando scraping de {total} fuente(s), max {max_articles} articulo(s)...",
            })

            results = []
            cancelled = False
            for idx, src in enumerate(sources, 1):
                if _cancel_event.is_set():
                    cancelled = True
                    self._sse_event("cancelled", {"message": "Ejecución cancelada por el usuario."})
                    break

                self._sse_event("source_start", {
                    "index": idx,
                    "total": total,
                    "name": src["name"],
                    "url": src["url"],
                    "message": f"[{idx}/{total}] Procesando: {src['name']}",
                })

                self._sse_event("phase", {
                    "phase": "A",
                    "source": src["name"],
                    "message": f"Fase A: Descargando homepage de {src['name']}...",
                })

                # Drain log queue periodically while scraper runs
                page = scrape_source(src, max_articles=max_articles)
                results.append(page)

                # Flush intercepted log messages
                self._flush_log_queue(log_queue)

                if page.success:
                    ok = sum(1 for a in page.articles if a.success)
                    self._sse_event("source_done", {
                        "name": src["name"],
                        "success": True,
                        "links_found": page.total_links_found,
                        "articles_ok": ok,
                        "articles_total": len(page.articles),
                        "message": f"OK {src['name']}: {ok}/{len(page.articles)} articulos, {page.total_links_found} enlaces",
                    })
                else:
                    self._sse_event("source_done", {
                        "name": src["name"],
                        "success": False,
                        "links_found": page.total_links_found,
                        "articles_ok": 0,
                        "articles_total": len(page.articles),
                        "error": page.error or "Error desconocido",
                        "message": f"FALLO {src['name']}: {page.error}",
                    })

            # Save results
            if not cancelled:
                self._sse_event("phase", {
                    "phase": "save",
                    "source": "",
                    "message": "Guardando resultados en CSV y actualizando dashboard...",
                })

            saved = {}
            if results and not cancelled:
                saved = save_results(results)
                self._refresh_dashboard_json(results)

            elapsed = time.time() - start_time

            # Build final summary
            summary = {
                "status": "cancelled" if cancelled else "ok",
                "sources_total": len(sources),
                "sources_ok": sum(1 for r in results if r.success),
                "articles_total": sum(len(r.articles) for r in results),
                "articles_ok": sum(1 for r in results for a in r.articles if a.success),
                "files_saved": {k: str(v) for k, v in saved.items()},
                "elapsed": round(elapsed, 1),
                "details": [],
            }
            for r in results:
                detail = {
                    "source": r.source_name,
                    "success": r.success,
                    "links_found": r.total_links_found,
                    "articles_scraped": len(r.articles),
                    "articles_ok": sum(1 for a in r.articles if a.success),
                    "error": r.error,
                }
                summary["details"].append(detail)

            self._sse_event("result", summary)

            # Cleanup
            scraper_logger.removeHandler(sse_handler)
            server_log.removeHandler(sse_handler)

        except Exception as exc:
            logger.exception("Error en /api/run/stream")
            try:
                self._sse_event("error", {"message": str(exc)})
            except Exception:
                pass
        finally:
            _scraper_lock.release()

    # ── Dashboard JSON refresh ───────────────────────────────────

    def _refresh_dashboard_json(self, results):
        """Re-generate the JSON files that the dashboard reads."""
        try:
            import polars as pl

            processed = Path(__file__).parent / "data" / "processed"
            if not processed.exists():
                return

            pages_files = sorted(processed.glob("pages_*.csv"))
            articles_files = sorted(processed.glob("articles_*.csv"))

            # ── source_summary: latest row per source across ALL runs ──
            if pages_files:
                all_pages = pl.concat(
                    [pl.read_csv(f) for f in pages_files], how="diagonal"
                )
                # Keep most recent entry per source_name
                if "scraped_at" in all_pages.columns:
                    df_latest = (
                        all_pages
                        .sort("scraped_at", descending=True)
                        .unique(subset=["source_name"], keep="first")
                        .sort("source_name")
                    )
                else:
                    df_latest = all_pages.unique(subset=["source_name"], keep="last")

                wanted = ["source_name", "total_links_found", "articles_scraped",
                          "articles_successful", "success", "error"]
                select = [c for c in wanted if c in df_latest.columns]
                source_summary = df_latest.select(select).to_dicts()
                (DASHBOARD_DIR / "source_summary.json").write_text(
                    json.dumps(source_summary, ensure_ascii=False, indent=2), encoding="utf-8"
                )

            # ── articles_detail & text_stats: ALL articles, deduplicated ──
            if articles_files:
                all_articles = pl.concat(
                    [pl.read_csv(f) for f in articles_files], how="diagonal"
                )
                # Deduplicate: keep latest scrape per article URL
                if "scraped_at" in all_articles.columns and "original_url" in all_articles.columns:
                    all_articles = (
                        all_articles
                        .sort("scraped_at", descending=True)
                        .unique(subset=["original_url"], keep="first")
                        .sort("source_name", "scraped_at", descending=[False, True])
                    )

                # text_stats
                if "full_text_length" in all_articles.columns and "success" in all_articles.columns:
                    text_stats = (
                        all_articles
                        .filter(pl.col("success") == True)  # noqa: E712
                        .group_by("source_name")
                        .agg(
                            pl.col("full_text_length").min().alias("min_chars"),
                            pl.col("full_text_length").mean().cast(pl.Int64).alias("mean_chars"),
                            pl.col("full_text_length").max().alias("max_chars"),
                            pl.col("full_text_length").count().alias("n_articles"),
                        )
                        .sort("mean_chars", descending=True)
                        .to_dicts()
                    )
                    (DASHBOARD_DIR / "text_stats.json").write_text(
                        json.dumps(text_stats, ensure_ascii=False, indent=2), encoding="utf-8"
                    )

                # articles_detail
                exclude = {"raw_html"}
                keep = [c for c in all_articles.columns if c not in exclude]
                articles_detail = all_articles.select(keep).to_dicts()
                (DASHBOARD_DIR / "articles_detail.json").write_text(
                    json.dumps(articles_detail, ensure_ascii=False, indent=2), encoding="utf-8"
                )

            # ── runs (historical) ──
            if pages_files:
                all_pages_hist = pl.concat(
                    [pl.read_csv(f) for f in pages_files], how="diagonal"
                )
                if "scraped_at" in all_pages_hist.columns:
                    runs = (
                        all_pages_hist
                        .group_by("scraped_at")
                        .agg(
                            pl.col("source_name").count().alias("n_sources"),
                            pl.col("success").sum().alias("sources_ok"),
                            pl.col("total_links_found").sum().alias("total_links"),
                            pl.col("articles_successful").sum().alias("total_articles_ok"),
                        )
                        .sort("scraped_at")
                        .to_dicts()
                    )
                    (DASHBOARD_DIR / "runs.json").write_text(
                        json.dumps(runs, ensure_ascii=False, indent=2), encoding="utf-8"
                    )

            logger.info("Dashboard JSON actualizado")

        except Exception as exc:
            logger.warning("No se pudieron refrescar los JSON del dashboard: %s", exc)

    # ── Helpers ───────────────────────────────────────────────────

    def _sse_event(self, event: str, data: dict) -> None:
        """Send a single SSE event to the client."""
        try:
            payload = json.dumps(data, ensure_ascii=False)
            chunk = f"event: {event}\ndata: {payload}\n\n"
            self.wfile.write(chunk.encode("utf-8"))
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _flush_log_queue(self, log_queue: queue.Queue) -> None:
        """Drain all pending log messages and send as SSE events."""
        while not log_queue.empty():
            try:
                item = log_queue.get_nowait()
                self._sse_event("log", item)
            except queue.Empty:
                break

    def _json_response(self, data, status=HTTPStatus.OK):
        body = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self._cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _cors_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _read_json_body(self) -> dict:
        """Lee y parsea el body JSON de la petición."""
        content_length = int(self.headers.get("Content-Length", 0))
        if not content_length:
            return {}
        raw = self.rfile.read(content_length)
        try:
            return json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}

    def log_message(self, fmt, *args):
        """Redirect access log to logger."""
        logger.debug(fmt, *args)


def main():
    parser = argparse.ArgumentParser(description="Dashboard server for Archive Scraper")
    parser.add_argument("-p", "--port", type=int, default=8787, help="Puerto (default 8787)")
    parser.add_argument(
        "--host", type=str, default="127.0.0.1",
        help="Dirección de escucha (default 127.0.0.1, usar 0.0.0.0 para Docker)",
    )
    args = parser.parse_args()

    if not DASHBOARD_DIR.exists():
        print(f"[ERROR] No se encontró {DASHBOARD_DIR}. Ejecuta primero el notebook EDA.")
        sys.exit(1)

    server = HTTPServer((args.host, args.port), DashboardHandler)
    print(f"\n  Dashboard → http://localhost:{args.port}")
    print(f"  API       → http://localhost:{args.port}/api/run")
    print(f"  Fuentes   → http://localhost:{args.port}/api/sources")
    print(f"  Ctrl+C para parar\n")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")
        server.server_close()


if __name__ == "__main__":
    main()
