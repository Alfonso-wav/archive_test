# Reporte Detallado: Jina Reader API

**Fecha:** 8 de marzo de 2026  
**Versión probada:** r.jina.ai (API pública, sin API key)  
**Fuentes testeadas:** 11 sitios de noticias de `sources.json`

---

## 1. ¿Qué es Jina Reader?

Jina Reader es una API que convierte cualquier URL en texto Markdown limpio optimizado para LLMs. Se accede simplemente anteponiendo `r.jina.ai/` a cualquier URL:

```
https://r.jina.ai/https://elpais.com
```

También ofrece búsqueda web via `s.jina.ai` y un MCP server en `mcp.jina.ai`.

---

## 2. Resultados de Pruebas Reales (11 fuentes de sources.json)

### 2.1 Test de Conectividad y Rendimiento (todas las fuentes)

| Fuente | Status | Tamaño MD | Líneas | Tiempo | Tokens |
|--------|--------|-----------|--------|--------|--------|
| El País | ✅ OK | 68.8 KB | 1,036 | 587ms | 24,009 |
| The Economist | ✅ OK | 41.5 KB | 878 | 352ms | 12,747 |
| Die Zeit | ✅ OK | 54.5 KB | 767 | 9,057ms | 18,679 |
| Le Monde | ✅ OK | 30.0 KB | 391 | 881ms | 9,222 |
| NYT | ✅ OK | 100.2 KB | 1,484 | 606ms | 30,161 |
| The Guardian | ✅ OK | 79.9 KB | 681 | 1,397ms | 15,983 |
| Corriere della Sera | ✅ OK | 231.0 KB | 2,351 | 2,521ms | 86,913 |
| Folha de S.Paulo | ✅ OK | 98.2 KB | 1,462 | 2,181ms | 34,948 |
| El Mundo | ✅ OK | 69.9 KB | 986 | 550ms | 22,789 |
| ABC | ✅ OK | 77.6 KB | 894 | 521ms | 22,407 |
| OKDiario | ✅ OK | 213.0 KB | 2,490 | 2,640ms | 53,966 |

**Tasa de éxito: 11/11 (100%)**  
**Velocidad promedio: 1,936ms**  
**Tokens totales por ciclo: ~331,824 tokens**

> **Nota importante:** The Economist (protegido por Cloudflare) funcionó correctamente con Jina Reader, mientras que las peticiones HTTP directas devuelven 403. Jina maneja internamente el bypass con su motor de browser (Puppeteer).

### 2.2 Distribución de Tokens por Fuente

```
Corriere     ████████████████████████████████████████████  86,913 tok (26.2%)
OKDiario     ██████████████████████████                    53,966 tok (16.3%)
Folha        █████████████████                             34,948 tok (10.5%)
NYT          ███████████████                               30,161 tok  (9.1%)
El País      ████████████                                  24,009 tok  (7.2%)
El Mundo     ███████████                                   22,789 tok  (6.9%)
ABC          ███████████                                   22,407 tok  (6.8%)
Die Zeit     █████████                                     18,679 tok  (5.6%)
Guardian     ████████                                      15,983 tok  (4.8%)
Economist    ██████                                        12,747 tok  (3.8%)
Le Monde     █████                                          9,222 tok  (2.8%)
             ─────────────────────────────────────────────
TOTAL                                                     331,824 tok/ciclo
```

---

## 3. Features Probados

### 3.1 Modo JSON (`Accept: application/json`)

Devuelve un objeto JSON estructurado con estos campos:

```json
{
  "code": 200,
  "status": 20000,
  "data": {
    "title": "EL PAÍS Edición US: el periódico global",
    "description": "...",
    "url": "https://elpais.com/",
    "content": "... (Markdown limpio) ...",
    "publishedTime": "Sun, 08 Mar 2026 20:19:20 GMT",
    "metadata": { ... },
    "usage": { "tokens": 24009 }
  }
}
```

**Campos útiles:**
- `title` — título extraído de la página
- `publishedTime` — fecha de publicación (cuando está disponible)
- `content` — contenido Markdown limpio
- `usage.tokens` — tokens consumidos por esta request

### 3.2 Extracción con Selectores CSS (`X-Target-Selector`)

Se pueden usar los selectores de `sources.json` directamente como header:

```
X-Target-Selector: h2 a, h2.c_t a, header h2
```

**Resultados de extracción de titulares:**

| Fuente | Titulares encontrados | Tiempo | Tokens |
|--------|----------------------|--------|--------|
| El País | ~31 | 507ms | 871 |
| The Economist | ~86 | 391ms | — |
| NYT | ~96 | 1,008ms | — |
| OKDiario | ~223 | 586ms | — |

**Ejemplo de output con selector (El País):**

```markdown
[Israel lanza ataques contra infraestructuras petroleras y de suministro de Irán](https://elpais.com/internacional/2026-03-08/...)
[Varios clérigos iraníes aseguran que el sucesor de Jameneí ya ha sido elegido...](https://elpais.com/internacional/2026-03-08/...)
[Un nuevo mundo sin reglas: el asalto de Trump, Putin y Netanyahu...](https://elpais.com/internacional/2026-03-08/...)
```

### 3.3 Ahorro de Tokens con Selectores CSS

| Modo | Tokens | Ahorro |
|------|--------|--------|
| Página completa (El País) | 24,009 | — |
| Solo titulares (`h2 a`) | 871 | **96.4%** |
| Solo titulares (`h2 a`) 2ª prueba | 794 | **96.7%** |

> **Usar selectores CSS reduce el consumo de tokens en ~96-97%**, lo cual es crítico para mantener el proyecto dentro del free tier.

### 3.4 Sistema de Caché

| Tipo de request | Tiempo |
|----------------|--------|
| Con caché (default, 300s TTL) | **374ms** |
| Sin caché (`X-No-Cache: true`) | 5,239ms |
| Cache tolerance 0 (`X-Cache-Tolerance: 0`) | 4,998ms |

**El caché acelera las respuestas ~13x** (374ms vs ~5s). Por defecto, el contenido se cachea durante 300 segundos (5 minutos).

Para noticias que se actualizan frecuentemente, se puede ajustar:
- `X-Cache-Tolerance: 3600` — aceptar caché de hasta 1 hora
- `X-No-Cache: true` — siempre contenido fresco

---

## 4. Rate Limiting

### 4.1 Límites por Tier

| Tier | RPM | Costo |
|------|-----|-------|
| Sin API key (por IP) | **20 RPM** | Gratis |
| API key gratuita (10M tokens) | **500 RPM** | $0 |
| Premium ($50 / 1B tokens) | **500 RPM** | $0.05/1M tok |
| Enterprise ($500 / 11B tokens) | **5,000 RPM** | $0.045/1M tok |

### 4.2 Prueba Real del Rate Limit

Se dispararon 25 requests secuenciales rápidas después de esperar reset:

```
Req 1-20:  ✅ OK (262-852ms cada una)
Req 21-25: ❌ BLOCKED (151-171ms, respuesta instantánea de rechazo)
```

**Confirmado: exactamente 20 RPM sin API key.** El límite se resetea cada ~60 segundos.

### 4.3 Comportamiento al Exceder el Límite

- Respuesta inmediata (~150ms) con error
- No hay penalización extra (no banning)
- Se recupera completamente en ~60 segundos
- No se cobran tokens por requests bloqueadas

---

## 5. Análisis de Costos

### 5.1 Escenario: Scraping de las 11 fuentes cada hora

| Concepto | Valor |
|----------|-------|
| Tokens por ciclo (11 fuentes completas) | ~331,824 |
| Ciclos por día (cada hora) | 24 |
| Tokens/día | ~7,963,776 |
| Tokens/mes | ~238,913,280 (~239M) |

### 5.2 Con Selectores CSS (solo titulares)

| Concepto | Valor |
|----------|-------|
| Tokens por ciclo estimado (~96% ahorro) | ~13,273 |
| Ciclos por día | 24 |
| Tokens/día | ~318,552 |
| Tokens/mes | ~9,556,560 (~9.6M) |

### 5.3 Tabla de Costos por Plan

| Plan | Tokens incluidos | Alcanza para... | Costo |
|------|-----------------|-----------------|-------|
| **Free (sin key)** | — | 20 RPM, sin límite de tokens | **$0** |
| **Free (API key)** | 10M tokens | ~1 mes (solo titulares) / ~1.3 días (full) | **$0** |
| **Prototype** | 1B tokens | ~4 años (titulares) / ~4 meses (full) | **$50** (único pago) |
| **Production** | 11B tokens | ~44 años (titulares) / ~46 meses (full) | **$500** (único pago) |

### 5.4 Recomendación de Plan

| Estrategia | Plan recomendado | Costo |
|------------|-----------------|-------|
| Solo titulares, cada hora | **Free API key** (10M tokens) | **$0/mes** |
| Páginas completas, cada hora | **Prototype** (1B tokens) | **$50 único** (~4 meses) |
| Solo titulares con márgenes | **Free API key** sobra | **$0/mes** |

---

## 6. Compatibilidad con sources.json

### 6.1 ¿Funcionan los selectores CSS de sources.json?

| Fuente | Selector de headlines | ¿Funciona con Jina? | Nota |
|--------|----------------------|---------------------|------|
| El País | `h2 a, h2.c_t a, header h2` | ✅ Excelente | 31 titulares extraídos |
| The Economist | `h3 a, .headline a, .teaser__headline a` | ✅ Excelente | 86 titulares |
| Die Zeit | `h2 a, h3 a, .teaser-small__heading a` | ✅ Funciona | — |
| Le Monde | `h3 a, h4 a, [class*='article'] a` | ✅ Funciona | — |
| NYT | `[class*='story'] a, h2 a, h3 a` | ✅ Excelente | 96 titulares |
| The Guardian | `h3 a, [data-link-name='article'] a` | ⚠️ Timeout con selector | Funciona sin selector |
| Corriere | `h2 a, h3 a, .title a, .media-news__title a` | ✅ Funciona | — |
| Folha | `h2 a, h3 a, .c-headline__title a` | ✅ Funciona | — |
| El Mundo | `h2 a, h3 a, .ue-c-cover-content__headline a` | ✅ Funciona | — |
| ABC | `h2 a, h3 a, .voc-item__title a, .titular a` | ✅ Funciona | — |
| OKDiario | `h2 a, h3 a, .entry-title a, .td-module-title a` | ✅ Excelente | 223 titulares |

**Compatibilidad: 10/11 (91%)** — The Guardian tiene timeout con selectores complejos pero funciona al 100% sin selector.

### 6.2 Estrategia Recomendada por Fuente

```
Para 10 fuentes: usar X-Target-Selector con el selector "headlines" de sources.json
Para The Guardian: scrape sin selector, luego parsear el Markdown localmente
```

---

## 7. Headers HTTP Disponibles (Features)

| Header | Función | Probado |
|--------|---------|---------|
| `Accept: application/json` | Respuesta JSON estructurada | ✅ |
| `X-Target-Selector` | Extraer solo contenido de esos CSS selectors | ✅ |
| `X-Remove-Images: true` | Eliminar imágenes del output | ✅ (sin efecto en homepages) |
| `X-No-Cache: true` | Obtener contenido fresco (bypass caché) | ✅ |
| `X-Cache-Tolerance: N` | Aceptar caché de N segundos | ✅ |
| `X-Wait-For-Selector` | Esperar a que un elemento aparezca (JS dynamic) | Disponible |
| `X-Exclude-Selector` | Excluir elementos (nav, footer, ads) | Disponible |
| `X-Proxy-Url` | Usar proxy propio | Disponible |
| `X-Locale` | Forzar idioma del browser | Disponible |
| `X-Set-Cookie` | Enviar cookies personalizadas | Disponible |
| `X-With-Links-Summary` | Añadir sección de enlaces al final | Disponible |
| `X-With-Images-Summary` | Añadir sección de imágenes al final | Disponible |
| `X-Timeout` | Timeout personalizado (default 10s) | Disponible |
| `X-Token-Budget` | Limitar tokens máximos por request | Disponible |

---

## 8. Ventajas para tu Proyecto

1. **Tasa de éxito 100%** — Funcionó con las 11 fuentes, incluyendo The Economist (Cloudflare)
2. **Output para LLMs** — Markdown limpio, ideal si el downstream es procesamiento con IA
3. **Selectores CSS nativos** — Los selectores de `sources.json` funcionan directamente como header
4. **Ahorro del 96%+ en tokens** — Usando selectores solo para titulares
5. **Caché inteligente** — 13x más rápido en requests repetidas
6. **Multi-idioma** — Funciona perfecto con es, en, de, fr, it, pt
7. **JSON estructurado** — `title`, `publishedTime`, `content`, `usage.tokens` en un solo request
8. **MCP Server** — Se puede conectar directamente a Claude/Cursor para análisis en tiempo real
9. **Gratuito viable** — 10M tokens gratis cubren ~1 mes de titulares cada hora

---

## 9. Limitaciones y Riesgos

1. **Rate limit estricto sin API key** — 20 RPM, lo que significa que 11 fuentes = 11 requests, viable pero ajustado si hay retries
2. **Velocidad variable** — Desde 352ms (Economist desde caché) hasta 9,057ms (Die Zeit sin caché). Promedio ~2s
3. **The Guardian + selectores** — Timeout cuando se usan selectores CSS complejos; requiere estrategia alternativa
4. **Contenido con cookies gates** — El País devuelve primero el aviso de cookies en el Markdown, no el contenido real
5. **Sin garantía de uptime** — No hay SLA en el tier gratuito
6. **Tokens son pre-pago** — Los paquetes no son mensuales, se compran y se consumen; sin caducidad clara en la documentación
7. **Depende de un servicio externo** — Si Jina cae, tu pipeline se detiene (mitigar con Fetch API como fallback)
8. **Corriere consume 86K tokens** — Un solo sitio consume el 26% del total; considerar usar selector para esta fuente

---

## 10. Ejemplo de Implementación

### Request básica (solo titulares, El País):

```bash
curl -H "Accept: application/json" \
     -H "X-Target-Selector: h2 a, h2.c_t a, header h2" \
     "https://r.jina.ai/https://elpais.com"
```

### Request con API key (mayor rate limit):

```bash
curl -H "Accept: application/json" \
     -H "Authorization: Bearer jina_xxxxxxxxxxxxx" \
     -H "X-Target-Selector: h2 a, h2.c_t a, header h2" \
     "https://r.jina.ai/https://elpais.com"
```

### Pipeline sugerida para las 11 fuentes:

```python
import requests, json, time

SOURCES = json.load(open("sources.json"))["sources"]
JINA_BASE = "https://r.jina.ai/"
# API_KEY = "jina_xxxxxxxxxxxxx"  # Opcional, para 500 RPM

results = []
for source in SOURCES:
    headers = {
        "Accept": "application/json",
        "X-Target-Selector": source["selectors"]["headlines"],
        # "Authorization": f"Bearer {API_KEY}",  # Descomentar para 500 RPM
    }
    # Guardian: sin selector por timeout
    if "theguardian" in source["url"]:
        del headers["X-Target-Selector"]

    resp = requests.get(f"{JINA_BASE}{source['url']}", headers=headers, timeout=30)
    data = resp.json()["data"]
    results.append({
        "name": source["name"],
        "title": data["title"],
        "content": data["content"],
        "tokens": data["usage"]["tokens"],
        "published": data.get("publishedTime"),
    })
    time.sleep(3)  # Respetar rate limit sin API key (20 RPM)

# Total tokens usados
total_tokens = sum(r["tokens"] for r in results)
print(f"Ciclo completado: {len(results)} fuentes, {total_tokens} tokens")
```

---

## 11. Veredicto Final

| Criterio | Puntuación | Nota |
|----------|-----------|------|
| Tasa de éxito | ⭐⭐⭐⭐⭐ | 11/11 fuentes (100%), incluyendo Cloudflare |
| Velocidad | ⭐⭐⭐ | ~2s promedio; rápido con caché (374ms), lento sin él (~5s) |
| Calidad del output | ⭐⭐⭐⭐⭐ | Markdown limpio, JSON estructurado, perfecto para LLMs |
| Costo | ⭐⭐⭐⭐⭐ | $0 viable para titulares cada hora durante ~1 mes |
| Rate limit | ⭐⭐⭐ | 20 RPM gratis (suficiente pero ajustado), 500 RPM con API key |
| Features | ⭐⭐⭐⭐ | Selectores CSS, caché, JSON, multi-idioma, PDF, búsqueda web |
| Estabilidad | ⭐⭐⭐ | Generalmente estable, algunos timeouts en sitios pesados/protegidos |
| Documentación | ⭐⭐⭐⭐ | API bien documentada con playground interactivo |
| **TOTAL** | **⭐⭐⭐⭐** | **Excelente opción gratuita para scraping de noticias para LLMs** |

**Jina Reader es la opción más rentable para tu proyecto:** cubre el 100% de las fuentes, es gratuita en el uso proyectado, y produce output limpio ideal para procesamiento con LLMs. La principal precaución es la velocidad y los rate limits, que se resuelven con una API key gratuita ($0) que sube de 20 a 500 RPM.
