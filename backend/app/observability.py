import asyncio
import csv
import json
import logging
import os
import subprocess
from typing import Any

import psutil
from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .db import Usage, utcnow

logger = logging.getLogger("gateway")
logger.addHandler(logging.StreamHandler())
logger.setLevel(logging.INFO)
logger.propagate = False


def log(event: str, **fields: object) -> None:
    trace_id = trace.get_current_span().get_span_context().trace_id
    logger.info(
        json.dumps(
            {
                "time": utcnow().isoformat(),
                "event": event,
                "trace_id": f"{trace_id:032x}" if trace_id else None,
                **fields,
            }
        )
    )


def tracing(app: FastAPI, endpoint: str | None) -> TracerProvider | None:
    if not endpoint:
        return None
    provider = TracerProvider(resource=Resource.create({"service.name": "inference-gateway"}))
    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint.rstrip("/") + "/v1/traces"))
    )
    FastAPIInstrumentor.instrument_app(
        app, tracer_provider=provider, excluded_urls="health/live,health/ready,metrics"
    )
    return provider


class Envelope:
    """Bound even chunked request bodies before JSON parsing. Keep disconnect events live."""

    def __init__(self, app: ASGIApp, limit: int):
        self.app = app
        self.limit = limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = asyncio.get_running_loop().time()
        uid = os.urandom(16).hex()
        scope.setdefault("state", {})["request_id"] = uid
        status = 500
        body_received = False

        async def emit(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message["headers"].extend(
                    [
                        (b"x-request-id", uid.encode()),
                        (b"cache-control", b"no-store"),
                        (b"x-content-type-options", b"nosniff"),
                    ]
                )
            await send(message)

        try:
            body = bytearray()
            async with asyncio.timeout(30):
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        status = 499
                        return
                    body.extend(message.get("body", b""))
                    if len(body) > self.limit:
                        await JSONResponse({"detail": "Payload too large"}, 413)(
                            scope, receive, emit
                        )
                        return
                    if not message.get("more_body"):
                        break
            body_received = True
            pending = True

            async def replay() -> Message:
                nonlocal pending
                if pending:
                    pending = False
                    return {"type": "http.request", "body": bytes(body), "more_body": False}
                return await receive()

            await self.app(scope, replay, emit)
        except TimeoutError:
            if body_received:
                raise
            await JSONResponse({"detail": "Request body timed out"}, 408)(scope, receive, emit)
        finally:
            if scope["path"].startswith("/v1/"):
                elapsed = asyncio.get_running_loop().time() - started
                log(
                    "request",
                    request_id=uid,
                    method=scope["method"],
                    path=getattr(scope.get("route"), "path", "unknown"),
                    status=status,
                    duration_ms=round(elapsed * 1000, 1),
                )


def gpu_devices() -> list[dict[str, Any]]:
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            timeout=3,
            check=True,
            capture_output=True,
            text=True,
        )
        return [
            {
                "name": name.strip(),
                "utilization": float(util),
                "memory_used_mb": float(used),
                "memory_total_mb": float(total),
            }
            for name, util, used, total in csv.reader(result.stdout.splitlines())
        ]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


class Metrics:
    def __init__(self) -> None:
        registry = self.registry = CollectorRegistry()
        self.requests = Counter(
            "gateway_requests_total",
            "Admitted inference attempts, including failures",
            ["model", "status"],
            registry=registry,
        )
        self.duration = Histogram(
            "gateway_request_duration_seconds",
            "End-to-end inference time",
            ["model"],
            buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 20, 30, 60, 90, 120, 300),
            registry=registry,
        )
        self.tokens = Counter(
            "gateway_tokens_total",
            "Reported or estimated tokens",
            ["model", "kind"],
            registry=registry,
        )
        self.backend_errors = Counter(
            "gateway_backend_errors_total",
            "Failed predictions or probes",
            ["backend"],
            registry=registry,
        )
        self.backend_up = Gauge(
            "gateway_backend_up", "Last model-list health probe", ["backend"], registry=registry
        )
        self.model_ready = Gauge(
            "gateway_model_ready", "At least one ready route", ["model"], registry=registry
        )
        self.in_flight = Gauge("gateway_in_flight", "Admitted generations", registry=registry)
        self.cpu = Gauge("gateway_cpu_percent", "System CPU utilization", registry=registry)
        self.ram = Gauge("gateway_ram_percent", "System memory pressure", registry=registry)
        self.gpu = Gauge(
            "gateway_gpu_percent", "NVIDIA GPU utilization", ["gpu"], registry=registry
        )
        self.vram = Gauge(
            "gateway_gpu_memory_percent", "NVIDIA memory utilization", ["gpu"], registry=registry
        )
        self.resources: dict[str, Any] = {}

    async def sample(self) -> None:
        devices = await asyncio.to_thread(gpu_devices)
        memory = psutil.virtual_memory()
        cpu = psutil.cpu_percent()
        self.resources = {
            "cpu_percent": cpu,
            "cpu_count": psutil.cpu_count(),
            "ram_used_mb": round((memory.total - memory.available) / 2**20),
            "ram_total_mb": round(memory.total / 2**20),
            "gpus": devices,
        }
        self.cpu.set(cpu)
        self.ram.set(memory.percent)
        self.gpu.clear()
        self.vram.clear()
        for i, device in enumerate(devices):
            name = f"{i}: {device['name']}"
            self.gpu.labels(name).set(device["utilization"])
            self.vram.labels(name).set(
                100 * device["memory_used_mb"] / max(1, device["memory_total_mb"])
            )

    def observe(self, row: Usage) -> None:
        self.duration.labels(row.model).observe(row.latency_ms / 1000)
        self.requests.labels(row.model, str(row.status)).inc()
        self.tokens.labels(row.model, "prompt").inc(row.prompt_tokens)
        self.tokens.labels(row.model, "completion").inc(row.completion_tokens)
