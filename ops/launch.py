"""Resolve volume credentials at runtime, then replace this process with the service."""

import os
import sys
from pathlib import Path

password = Path("/run/db/password").read_text().strip()
os.environ["DATABASE_URL"] = f"postgresql+asyncpg://relay:{password}@db/relay"
for key in ("ADMIN_PASSWORD", "OTEL_EXPORTER_OTLP_ENDPOINT"):
    if not os.getenv(key):
        os.environ.pop(key, None)
os.execvp(sys.argv[1], sys.argv[1:])
