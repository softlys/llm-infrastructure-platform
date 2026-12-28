"""Measure streamed responses over HTTP. Models are gateway aliases, supplied explicitly."""

import argparse
import asyncio
import json
import math
import os
from collections import Counter
from dataclasses import dataclass
from time import perf_counter
from typing import Any

import httpx


@dataclass
class Sample:
    status: str
    latency: float = 0
    first: float = 0
    tokens: int = 0


async def run_one(client: httpx.AsyncClient, model: str, prompt: str, maximum: int) -> Sample:
    params = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": maximum,
    }
    start = perf_counter()
    first = None
    tokens = 0
    try:
        async with client.stream("POST", "chat/completions", json=params) as response:
            if response.status_code != 200:
                return Sample(f"http_{response.status_code}")
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    if first and tokens:
                        return Sample("ok", perf_counter() - start, first, tokens)
                    return Sample("missing_content_or_usage")
                item = json.loads(payload)
                if "error" in item:
                    return Sample("generation_error")
                if item.get("usage"):
                    tokens = int(item["usage"]["completion_tokens"])
                if (
                    item.get("choices")
                    and item["choices"][0]["delta"].get("content")
                    and first is None
                ):
                    first = perf_counter() - start
        return Sample("stream_interrupted")
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
        return Sample(type(exc).__name__)


def percentile(samples: list[float], q: float) -> float | None:
    return round(sorted(samples)[math.ceil(len(samples) * q) - 1] * 1000, 3) if samples else None


async def measure(
    client: httpx.AsyncClient, model: str, concurrency: int, args: argparse.Namespace
) -> dict[str, Any]:
    slots = asyncio.Semaphore(concurrency)

    async def request() -> Sample:
        async with slots:
            return await run_one(client, model, args.prompt, args.max_tokens)

    for _ in range(args.warmup):
        await request()
    start = perf_counter()
    samples = await asyncio.gather(*(request() for _ in range(args.requests)))
    seconds = perf_counter() - start
    successes = [s for s in samples if s.status == "ok"]
    first = [s.first for s in successes]
    latencies = [s.latency for s in successes]
    return {
        "model": model,
        "concurrency": concurrency,
        "attempts": len(samples),
        "responses": Counter(s.status for s in samples),
        "wall_seconds": round(seconds, 3),
        "requests_per_second": round(len(successes) / seconds, 3),
        "completion_tokens_per_second": round(sum(s.tokens for s in successes) / seconds, 3),
        "ttft_p50_ms": percentile(first, 0.50),
        "ttft_p95_ms": percentile(first, 0.95),
        "latency_p50_ms": percentile(latencies, 0.50),
        "latency_p95_ms": percentile(latencies, 0.95),
    }


async def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base-url", default="http://127.0.0.1:8100/v1/")
    p.add_argument("--models", nargs="+", default=["tiny-ngram"])
    p.add_argument("--prompt", default="The gateway")
    p.add_argument("--requests", type=int, default=10)
    p.add_argument("--warmup", type=int, default=1)
    p.add_argument("--max-tokens", type=int, default=64)
    p.add_argument("--concurrency", nargs="+", type=int, default=[1, 4])
    args = p.parse_args()
    key = os.environ.get("GATEWAY_API_KEY")
    if not key:
        p.error("Export GATEWAY_API_KEY")
    if (
        not 0 < args.requests <= 10000
        or not 0 <= args.warmup <= 100
        or not all(0 < c <= 256 for c in args.concurrency)
    ):
        p.error("Set 1..10000 requests, 0..100 warmups and concurrency 1..256")
    async with httpx.AsyncClient(
        base_url=args.base_url,
        headers={"Authorization": "Bearer " + key},
        timeout=180,
        limits=httpx.Limits(max_connections=max(args.concurrency)),
        trust_env=False,
    ) as client:
        for model in args.models:
            for concurrency in args.concurrency:
                print(json.dumps(await measure(client, model, concurrency, args)), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
