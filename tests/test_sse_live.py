"""Quick scraping test via SSE endpoint."""
import requests
import time

print("Testing SSE scraping with El Pais, max 1 article...")
start = time.time()
r = requests.post(
    "http://localhost:8787/api/run/stream",
    json={"source": "El País", "max_articles": 1},
    stream=True,
    timeout=180,
)
print(f"Status: {r.status_code}")
ct = r.headers.get("Content-Type", "")
print(f"Content-Type: {ct}")
for chunk in r.iter_content(chunk_size=512, decode_unicode=True):
    print(chunk, end="", flush=True)
    if time.time() - start > 120:
        break
r.close()
elapsed = time.time() - start
print(f"\nTotal time: {elapsed:.1f}s")
