"""Generate real local CPU traffic. Run only on a disposable development database."""

import os
import random
import time
from pathlib import Path

import httpx

client = httpx.Client(base_url="http://127.0.0.1:8100/v1/", trust_env=False)
password = os.environ.get("DEMO_PASSWORD") or Path("data/bootstrap.txt").read_text().strip()
auth = client.post("auth/login", json={"email": "admin@example.test", "password": password})
client.headers["Authorization"] = "Bearer " + auth.raise_for_status().json()["access_token"]
assert client.get("settings").raise_for_status().json()["demo_enabled"]
backend = next(b for b in client.get("backends").json() if b["kind"] == "ngram")
routes = ["tiny-ngram"]
for name, context in [("demo/latency", 512), ("demo/batch", 2048), ("demo/sandbox", 1024)]:
    result = client.post(
        "registry",
        json={
            "name": name,
            "source": routes[0],
            "version": "1.0-cpu",
            "backend_id": backend["id"],
            "context_length": context,
            "admin_only": name.endswith("sandbox"),
        },
    )
    if result.status_code != 409:
        result.raise_for_status()
    routes.append(name)

keys = [
    client.post("keys", json={"name": "Demo / " + service}).raise_for_status().json()
    for service in ("Search service", "Batch processor", "Notebook", "Release smoke")
]
try:
    for burst in range(int(os.environ.get("BURSTS", "1"))):
        for i in range(random.randint(4, 17)):
            key = random.choice(keys)
            response = client.post(
                "chat/completions",
                headers={"Authorization": "Bearer " + key["secret"]},
                json={
                    "model": random.choice(routes),
                    "max_tokens": random.randint(24, 128),
                    "messages": [{"role": "user", "content": "The gateway"}],
                    "stream": bool(i % 2),
                },
            )
            response.raise_for_status()
        print(f"Finished burst {burst + 1}", flush=True)
        if burst + 1 < int(os.environ.get("BURSTS", "1")):
            time.sleep(27)
finally:
    for key in keys:
        client.delete(f"keys/{key['id']}").raise_for_status()
    client.post("auth/logout")
    client.close()
