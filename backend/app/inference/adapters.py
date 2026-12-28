"""The wire protocol ends here. Transport errors are sanitized before leaving the adapter."""

import asyncio
import json
import os
from collections.abc import AsyncGenerator, AsyncIterator
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.config import Settings
from app.contracts import Chat
from app.db import Backend

from .ngram import LOCAL_MODEL, tokenize


class BackendError(Exception):
    """Retryable failure before the first event, terminal failure afterwards."""


class Rejection(Exception):
    """The upstream explicitly rejected this request."""


@dataclass(frozen=True)
class Counts:
    prompt: int
    completion: int

    def wire(self) -> dict[str, int]:
        return {
            "prompt_tokens": self.prompt,
            "completion_tokens": self.completion,
            "total_tokens": self.prompt + self.completion,
        }


@dataclass(frozen=True)
class Delta:
    text: str = ""
    finish: str | None = None
    usage: Counts | None = None


class Adapter(Protocol):
    async def models(self) -> list[str]: ...
    def generate(self, source: str, chat: Chat) -> AsyncGenerator[Delta]: ...


class Local:
    async def models(self) -> list[str]:
        return ["tiny-ngram"]

    async def generate(self, source: str, chat: Chat) -> AsyncGenerator[Delta]:
        if source != "tiny-ngram":
            raise BackendError
        prompt = sum(len(tokenize(m.content)) for m in chat.messages)
        n = 0
        text = ""
        for text in LOCAL_MODEL.complete(chat):
            n += 1
            if chat.stream:
                # The local model yields between tokens so cancellation is observable.
                await asyncio.sleep(0.018)
            yield Delta(text)
        yield Delta(finish="stop" if text.endswith(".") else "length", usage=Counts(prompt, n))


def endpoint(backend: Backend, settings: Settings) -> tuple[str, dict[str, str]]:
    if backend.kind == "ngram":
        if not settings.demo or backend.base_url or backend.secret_ref:
            raise ValueError("The local adapter is development only and takes no endpoint")
        return "", {}
    try:
        url = httpx.URL(backend.base_url or "")
        if (
            url.scheme not in {"https", "http"}
            or url.host not in settings.hosts
            or url.userinfo
            or url.query
            or url.fragment
        ):
            raise ValueError("Use an allowed HTTP(S) host without credentials, query or fragment")
        base = str(url).rstrip("/")
    except httpx.InvalidURL as exc:
        raise ValueError("Invalid endpoint") from exc
    headers = {}
    if ref := backend.secret_ref:
        key = os.getenv(ref)
        # Bind secrets to exact destinations to prevent credential forwarding.
        if (
            not ref.startswith("UPSTREAM_")
            or not key
            or os.getenv(f"{ref}_URL", "").rstrip("/") != base
        ):
            raise ValueError("The referenced secret is missing or bound to another URL")
        if not settings.demo and url.scheme != "https":
            raise ValueError("Production credentials require HTTPS")
        headers["Authorization"] = f"Bearer {key}"
    return base, headers


def decode(data: dict[str, Any], stream: bool) -> Delta:
    usage = None
    if u := data.get("usage"):
        prompt, completion = int(u["prompt_tokens"]), int(u["completion_tokens"])
        if not (0 <= prompt <= 100_000_000 and 0 <= completion <= 100_000_000):
            raise BackendError
        usage = Counts(prompt, completion)
    choices = data.get("choices")
    if not choices:
        if stream and usage:
            return Delta(usage=usage)
        raise BackendError
    first = choices[0]
    message = first["delta" if stream else "message"]
    content = message.get("content") or ""
    if not isinstance(content, str) or (not stream and not content):
        raise BackendError
    reason = first.get("finish_reason")
    if reason is not None and not isinstance(reason, str):
        raise BackendError
    return Delta(content, reason, usage)


async def limited(response: httpx.Response) -> AsyncIterator[bytes]:
    size = 0
    async for part in response.aiter_bytes():
        size += len(part)
        if size > 16 * 1024 * 1024:
            raise BackendError
        yield part


async def events(response: httpx.Response) -> AsyncIterator[Delta]:
    """Accept split UTF-8/CRLF packets, SSE comments and role-only deltas."""
    partial = bytearray()
    finished = False
    async for part in limited(response):
        partial.extend(part)
        while (idx := partial.find(b"\n")) >= 0:
            line = bytes(partial[:idx]).strip()
            del partial[: idx + 1]
            if not line.startswith(b"data:"):
                continue
            payload = line[5:].strip()
            if payload == b"[DONE]":
                if not finished:
                    yield Delta(finish="stop")
                return
            if not payload:
                continue
            delta = decode(json.loads(payload), True)
            finished = finished or delta.finish is not None
            if delta.text or delta.finish or delta.usage:
                yield delta
    # A missing [DONE] commonly means a broken connection.
    raise BackendError


class Compatible:
    """OpenAI text-only subset shared by vLLM, llama.cpp and compatible APIs."""

    def __init__(self, client: httpx.AsyncClient, backend: Backend, settings: Settings):
        self.client = client
        self.base, self.headers = endpoint(backend, settings)
        self.usage = backend.usage

    async def models(self) -> list[str]:
        try:
            async with self.client.stream(
                "GET", self.base + "/models", headers=self.headers, timeout=4
            ) as res:
                res.raise_for_status()
                result = json.loads(b"".join([part async for part in limited(res)]))
                ids = [item["id"] for item in result["data"]]
                if not all(isinstance(item, str) for item in ids):
                    raise BackendError
                return ids
        except (
            httpx.HTTPError,
            ValueError,
            TypeError,
            AttributeError,
            KeyError,
            IndexError,
        ) as exc:
            raise BackendError from exc

    async def generate(self, source: str, chat: Chat) -> AsyncGenerator[Delta]:
        params = chat.model_dump(exclude_none=True, exclude={"stream_options"})
        params["model"] = source
        if chat.stream and self.usage:
            params["stream_options"] = {"include_usage": True}
        try:
            async with self.client.stream(
                "POST", self.base + "/chat/completions", headers=self.headers, json=params
            ) as res:
                if res.status_code in {400, 413, 422}:
                    raise Rejection
                res.raise_for_status()
                if chat.stream:
                    async for delta in events(res):
                        yield delta
                else:
                    body = b"".join([part async for part in limited(res)])
                    yield decode(json.loads(body), False)
        except (
            httpx.HTTPError,
            ValueError,
            TypeError,
            AttributeError,
            KeyError,
            IndexError,
        ) as exc:
            raise BackendError from exc
