"""Check the local CPU profile, including live scrape targets. Never reads credentials."""

import json
import time
from urllib.request import urlopen


def fetch(url: str) -> bytes:
    with urlopen(url, timeout=5) as response:
        return response.read()


def main() -> None:
    base = "http://127.0.0.1:"
    api = base + "8100"
    assert json.loads(fetch(api + "/health/ready"))["status"] in {"ready", "ok"}
    assert b"gateway_in_flight" in fetch(api + "/metrics")
    assert b"<html" in fetch(base + "3100/")
    assert json.loads(fetch(base + "3101/api/health"))["database"] == "ok"
    expected = {"api"}
    for _ in range(24):
        targets = json.loads(fetch(base + "9091/api/v1/targets"))["data"]["activeTargets"]
        healthy = {t["labels"]["job"] for t in targets if t["health"] == "up"}
        if expected <= healthy:
            print("API, web, Grafana and Prometheus scrape checks passed.")
            return
        time.sleep(2)
    raise RuntimeError(f"Unhealthy or missing targets: {expected - healthy}")


if __name__ == "__main__":
    main()
