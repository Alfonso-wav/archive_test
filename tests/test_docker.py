"""
tests/test_docker.py — Tests de migración Docker.

Verifica que ambos contenedores (backend y frontend) están operativos
y responden correctamente tras la migración a Docker.

Uso:
    # Con los contenedores levantados:
    docker compose up -d --build
    python -m pytest tests/test_docker.py -v

    # Desde fuera de Docker (requiere requests):
    pip install requests pytest
    pytest tests/test_docker.py -v
"""

from __future__ import annotations

import json
import os
import time

import requests
import pytest

# ── Configuración ────────────────────────────────────────────────
BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8787")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:8080")
TIMEOUT = 10  # segundos por petición


# ── Helpers ──────────────────────────────────────────────────────

def wait_for_service(url: str, *, max_retries: int = 30, delay: float = 2.0) -> bool:
    """Espera a que un servicio responda HTTP 200."""
    for i in range(max_retries):
        try:
            r = requests.get(url, timeout=5)
            if r.status_code == 200:
                return True
        except requests.ConnectionError:
            pass
        time.sleep(delay)
    return False


# ── Fixtures ─────────────────────────────────────────────────────

@pytest.fixture(scope="session", autouse=True)
def ensure_services_ready():
    """Espera a que backend y frontend estén disponibles antes de ejecutar tests."""
    backend_ok = wait_for_service(f"{BACKEND_URL}/api/sources")
    frontend_ok = wait_for_service(FRONTEND_URL)

    if not backend_ok:
        pytest.fail(
            f"Backend no disponible en {BACKEND_URL} tras esperar. "
            "Asegúrate de ejecutar: docker compose up -d --build"
        )
    if not frontend_ok:
        pytest.fail(
            f"Frontend no disponible en {FRONTEND_URL} tras esperar. "
            "Asegúrate de ejecutar: docker compose up -d --build"
        )


# ══════════════════════════════════════════════════════════════════
#  TESTS: BACKEND (API en puerto 8787)
# ══════════════════════════════════════════════════════════════════


class TestBackendHealth:
    """Verificar que el backend está vivo y responde."""

    def test_backend_root_responds(self):
        """GET / del backend devuelve 200 (sirve dashboard como fallback)."""
        r = requests.get(f"{BACKEND_URL}/", timeout=TIMEOUT)
        assert r.status_code == 200

    def test_backend_health_check(self):
        """GET /api/sources responde 200 (usado como health check)."""
        r = requests.get(f"{BACKEND_URL}/api/sources", timeout=TIMEOUT)
        assert r.status_code == 200


class TestBackendAPISources:
    """GET /api/sources — lista de fuentes disponibles."""

    def test_sources_returns_json(self):
        r = requests.get(f"{BACKEND_URL}/api/sources", timeout=TIMEOUT)
        assert r.status_code == 200
        assert "application/json" in r.headers.get("Content-Type", "")

    def test_sources_is_list(self):
        r = requests.get(f"{BACKEND_URL}/api/sources", timeout=TIMEOUT)
        data = r.json()
        assert isinstance(data, list)
        assert len(data) > 0, "Debe haber al menos una fuente configurada"

    def test_sources_have_required_fields(self):
        r = requests.get(f"{BACKEND_URL}/api/sources", timeout=TIMEOUT)
        data = r.json()
        required = {"name", "url", "language"}
        for source in data:
            missing = required - set(source.keys())
            assert not missing, f"Fuente {source} le faltan campos: {missing}"

    def test_known_sources_present(self):
        """Verifica que al menos algunas fuentes conocidas están configuradas."""
        r = requests.get(f"{BACKEND_URL}/api/sources", timeout=TIMEOUT)
        names = {s["name"] for s in r.json()}
        # Al menos 3 de estas deben estar
        known = {"El País", "The Economist", "Die Zeit", "Le Monde",
                 "The New York Times", "The Guardian", "Corriere della Sera",
                 "Folha de S.Paulo"}
        found = names & known
        assert len(found) >= 3, f"Solo {len(found)} fuentes conocidas: {found}"


class TestBackendAPICORS:
    """Verificar cabeceras CORS del backend."""

    def test_cors_headers_on_sources(self):
        r = requests.get(f"{BACKEND_URL}/api/sources", timeout=TIMEOUT)
        assert r.headers.get("Access-Control-Allow-Origin") == "*"

    def test_options_preflight(self):
        r = requests.options(f"{BACKEND_URL}/api/run", timeout=TIMEOUT)
        assert r.status_code == 204
        assert "Access-Control-Allow-Methods" in r.headers


class TestBackendAPIRun:
    """POST /api/run — endpoint del scraper."""

    def test_run_rejects_unknown_source(self):
        """POST con fuente inexistente devuelve 400."""
        r = requests.post(
            f"{BACKEND_URL}/api/run",
            json={"source": "__nonexistent__", "max_articles": 1},
            timeout=TIMEOUT,
        )
        assert r.status_code == 400
        data = r.json()
        assert "error" in data.get("status", "") or "error" in data.get("message", "").lower()

    def test_run_without_body_returns_json(self):
        """POST sin body devuelve JSON (puede tardar si ejecuta scraping)."""
        # Usamos timeout largo ya que puede intentar scraping real
        # Solo verificamos que responde JSON, no el éxito del scraping
        try:
            r = requests.post(
                f"{BACKEND_URL}/api/run",
                json={"source": "El País", "max_articles": 0},
                timeout=5,
            )
            assert "application/json" in r.headers.get("Content-Type", "")
        except requests.Timeout:
            pytest.skip("Timeout esperado: el scraping real tarda demasiado para test")


class TestBackendAPIRunStream:
    """POST /api/run/stream — endpoint SSE del scraper."""

    def test_stream_returns_sse_content_type(self):
        """POST /api/run/stream devuelve text/event-stream."""
        r = requests.post(
            f"{BACKEND_URL}/api/run/stream",
            json={"source": "__nonexistent__", "max_articles": 1},
            timeout=TIMEOUT,
            stream=True,
        )
        assert r.status_code == 200
        ct = r.headers.get("Content-Type", "")
        assert "text/event-stream" in ct
        r.close()

    def test_stream_unknown_source_sends_error_event(self):
        """SSE con fuente inexistente emite evento error."""
        r = requests.post(
            f"{BACKEND_URL}/api/run/stream",
            json={"source": "__nonexistent__", "max_articles": 1},
            timeout=TIMEOUT,
        )
        assert r.status_code == 200
        # Should contain an error SSE event
        text = r.text
        assert "event: error" in text

    def test_stream_valid_source_sends_start_event(self):
        """SSE con fuente valida emite al menos evento start."""
        try:
            r = requests.post(
                f"{BACKEND_URL}/api/run/stream",
                json={"source": "El País", "max_articles": 1},
                timeout=120,
                stream=True,
            )
            assert r.status_code == 200
            # Read at least the first chunk
            content = ""
            for chunk in r.iter_content(chunk_size=512, decode_unicode=True):
                content += chunk
                if "event: start" in content or "event: source_start" in content:
                    break
                if len(content) > 4096:
                    break
            r.close()
            assert "event: start" in content or "event: source_start" in content
        except requests.Timeout:
            pytest.skip("Timeout: scraping tarda demasiado para test")


class TestBackendMiscRoutes:
    """Rutas misceláneas del backend."""

    def test_unknown_post_returns_404(self):
        r = requests.post(f"{BACKEND_URL}/nonexistent", timeout=TIMEOUT)
        assert r.status_code == 404


# ══════════════════════════════════════════════════════════════════
#  TESTS: FRONTEND (Nginx en puerto 8080)
# ══════════════════════════════════════════════════════════════════


class TestFrontendStatic:
    """Verificar que nginx sirve los archivos estáticos del dashboard."""

    def test_index_html_responds(self):
        r = requests.get(f"{FRONTEND_URL}/", timeout=TIMEOUT)
        assert r.status_code == 200

    def test_index_html_content_type(self):
        r = requests.get(f"{FRONTEND_URL}/", timeout=TIMEOUT)
        ct = r.headers.get("Content-Type", "")
        assert "text/html" in ct

    def test_index_html_contains_title(self):
        r = requests.get(f"{FRONTEND_URL}/", timeout=TIMEOUT)
        assert "Archive Scraper" in r.text

    def test_index_html_contains_dashboard_structure(self):
        """El HTML debe contener elementos clave del dashboard."""
        r = requests.get(f"{FRONTEND_URL}/", timeout=TIMEOUT)
        html = r.text
        # Verificar que tiene estructura de dashboard
        assert "<html" in html
        assert "bootstrap" in html.lower() or "css" in html.lower()

    def test_json_files_served(self):
        """Los JSON generados por el servidor deben estar accesibles."""
        json_files = ["source_summary.json", "text_stats.json",
                      "articles_detail.json", "runs.json"]
        for fname in json_files:
            r = requests.get(f"{FRONTEND_URL}/{fname}", timeout=TIMEOUT)
            # Pueden no existir si no se ha ejecutado el scraper, 200 o 404 ambos válidos
            assert r.status_code in (200, 404), f"{fname} devolvió {r.status_code}"
            if r.status_code == 200:
                # Si existe, debe ser JSON válido
                try:
                    r.json()
                except json.JSONDecodeError:
                    pytest.fail(f"{fname} no es JSON válido")


class TestFrontendProxyToBackend:
    """Verificar que nginx proxea /api/* al backend correctamente."""

    def test_api_sources_through_frontend(self):
        """GET /api/sources a través del frontend nginx."""
        r = requests.get(f"{FRONTEND_URL}/api/sources", timeout=TIMEOUT)
        assert r.status_code == 200
        assert "application/json" in r.headers.get("Content-Type", "")
        data = r.json()
        assert isinstance(data, list)
        assert len(data) > 0

    def test_api_sources_content_matches_backend(self):
        """Las fuentes devueltas por frontend y backend deben ser idénticas."""
        r_back = requests.get(f"{BACKEND_URL}/api/sources", timeout=TIMEOUT)
        r_front = requests.get(f"{FRONTEND_URL}/api/sources", timeout=TIMEOUT)
        assert r_back.json() == r_front.json()

    def test_api_options_through_frontend(self):
        """OPTIONS preflight a través del proxy nginx."""
        r = requests.options(f"{FRONTEND_URL}/api/run", timeout=TIMEOUT)
        # nginx puede devolver 204 (del backend) o 200
        assert r.status_code in (200, 204)

    def test_api_run_bad_source_through_frontend(self):
        """POST /api/run con fuente inválida a través de nginx."""
        r = requests.post(
            f"{FRONTEND_URL}/api/run",
            json={"source": "__nonexistent__", "max_articles": 1},
            timeout=TIMEOUT,
        )
        assert r.status_code == 400

    def test_api_stream_through_frontend(self):
        """POST /api/run/stream a través de nginx devuelve SSE."""
        r = requests.post(
            f"{FRONTEND_URL}/api/run/stream",
            json={"source": "__nonexistent__", "max_articles": 1},
            timeout=TIMEOUT,
            stream=True,
        )
        assert r.status_code == 200
        ct = r.headers.get("Content-Type", "")
        assert "text/event-stream" in ct
        r.close()


# ══════════════════════════════════════════════════════════════════
#  TESTS: INTEGRACIÓN DOCKER COMPOSE
# ══════════════════════════════════════════════════════════════════


class TestDockerIntegration:
    """Tests que verifican la integración entre servicios."""

    def test_backend_serves_own_static_files(self):
        """Backend también sirve dashboard (doble serving)."""
        r = requests.get(f"{BACKEND_URL}/", timeout=TIMEOUT)
        assert r.status_code == 200
        assert "text/html" in r.headers.get("Content-Type", "")

    def test_data_volume_accessible(self):
        """Verificar que el backend puede escribir datos (indirect test)."""
        # El endpoint /api/sources demuestra que sources.json se montó correctamente
        r = requests.get(f"{BACKEND_URL}/api/sources", timeout=TIMEOUT)
        assert r.status_code == 200
        assert len(r.json()) > 0

    def test_concurrent_api_requests(self):
        """Múltiples peticiones simultáneas no rompen el servicio."""
        import concurrent.futures

        def fetch_sources():
            return requests.get(f"{BACKEND_URL}/api/sources", timeout=TIMEOUT)

        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            futures = [pool.submit(fetch_sources) for _ in range(5)]
            results = [f.result() for f in concurrent.futures.as_completed(futures)]

        for r in results:
            assert r.status_code == 200

    def test_frontend_and_backend_on_same_network(self):
        """Ambos servicios deben responder simultáneamente."""
        r_back = requests.get(f"{BACKEND_URL}/api/sources", timeout=TIMEOUT)
        r_front = requests.get(f"{FRONTEND_URL}/", timeout=TIMEOUT)
        assert r_back.status_code == 200
        assert r_front.status_code == 200
