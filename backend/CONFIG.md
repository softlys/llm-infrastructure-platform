# Inference gateway operations

Run these commands from `backend/` with Python 3.12 and uv available.

```bash
uv sync --frozen --python 3.12
uv run alembic upgrade head
uv run uvicorn app.main:app --host 127.0.0.1 --port 8100 --no-access-log
```

Open [the REST contract](http://127.0.0.1:8100/docs). The database starts with
an administrator and, in development, a real word trigram model trained on
[short original passages](app/inference/corpus.txt). Its tokenizer splits words
and punctuation. It continues the last message using trigram counts, backs off
to the final word and then samples sentence starts. Temperature zero chooses
the most frequent continuation. Output is short and sometimes ungrammatical.
It exercises routing without a GPU, external services or weight downloads.

On an empty development database, read `data/bootstrap.txt` privately if
`ADMIN_PASSWORD` was unset. Rotate the password via the dashboard, then
remove that file. Keep the data directory private. Creating a second empty
database with the same bootstrap path fails if the old password file still
exists. Changing an environment variable never resets an existing account.
Use a new database for production.

## Configuration

Set environment variables before launching the server. Pydantic also loads
`backend/.env` for direct runs. Compose supplies the environment independently.

| Variable | Local default | Effect |
| --- | --- | --- |
| `MODE` | `development` | `production` requires PostgreSQL, Redis and an administrator password. Startup deactivates existing CPU demo backends and models assigned to them. |
| `DATABASE_URL` | `sqlite+aiosqlite:///./gateway.db` | Use `postgresql+asyncpg://` in production. Percent-encode URL credentials. |
| `REDIS_URL` | empty | Shared counters, for example `redis://redis:6379/0`. Use a private Redis database. |
| `ADMIN_EMAIL` | `admin@example.test` | First administrator only. |
| `ADMIN_PASSWORD` | empty | 12–256 characters. Inject a generated secret. |
| `BOOTSTRAP_FILE` | `data/bootstrap.txt` | Development only. Persist a private directory if the container may be replaced before first sign-in. |
| `CORS_ORIGINS` | localhost and 127.0.0.1 on port 3100 | Comma-separated explicit browser origins. |
| `ALLOWED_BACKEND_HOSTS` | `localhost,127.0.0.1,llama,vllm,api.openai.com` | Comma-separated exact hostnames. Narrow this list in production. |
| `MAX_CONCURRENCY` | 16 | Inference slots per process. Overflow returns 429. |
| `TIMEOUT_SECONDS` | 90 | Generation deadline shared across primary and standby attempts. |
| `MAX_BODY_BYTES` | 1048576 | Buffered body limit, including chunked requests. |
| `PROBE_SECONDS` | 30 | Approximate model-list refresh interval and circuit cooldown. |
| `SESSION_HOURS` | 8 | Absolute session lifetime. |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | empty | Optional HTTP collector base URL. The exporter appends `/v1/traces`. |

Use one worker per container. Run migrations once in a release job before
scaling horizontally and bootstrap the first account with one replica.
The included image migrates automatically for a single-instance deployment.
Use `uv run alembic check` to detect schema drift. Back up the database before
a deployment. A downgrade across the revision-history migration discards
recorded model versions and usage provenance.

## Registering real deployments

A runtime must already serve `GET /v1/models` and `POST /v1/chat/completions`.
The gateway manages admission and routing. Runtime configuration, model
loading, quantization and GPU allocation belong to the runtime operator.
Use a serving alias when the runtime gives a local file or model a different ID.
The source must exactly match an advertised ID. For example, a local
directory such as `/models/assistant` and a Hugging Face identifier such as
`organization/assistant` work when served under those names. Source kind is a
syntax hint. The gateway never reads local model files or downloads weights.

The following Bash examples require curl and jq. Set `TOKEN` privately to an
administrator session returned by `POST /v1/auth/login`. Replace the URL with a
reachable, allowlisted address. Use service names on the Compose network.

```bash
API=http://127.0.0.1:8100/v1
auth=(-H "Authorization: Bearer $TOKEN")
backend=$(curl -fsS "${auth[@]}" "$API/backends" --json \
  '{"kind":"vllm","name":"Accelerated","base_url":"http://vllm:8000/v1"}')
bid=$(jq -er .id <<<"$backend")
probe=$(curl -fsS "${auth[@]}" -X POST "$API/backends/$bid/probe")
jq .models <<<"$probe"
source=$(jq -er '.models[0]' <<<"$probe")
jq -n --arg src "$source" --argjson bid "$bid" \
  '{name:"assistant",source:$src,backend_id:$bid,version:"1",context_length:2048}' |
  curl -fsS "${auth[@]}" "$API/registry" --json @-
```

For llama.cpp use `kind=llamacpp`. For external providers use `kind=openai`.
All three share the text-only wire protocol. Each deployment can independently
disable `streaming`, `temperature` or `usage` via POST or PATCH. Disable
`usage` when the endpoint rejects streaming `stream_options.include_usage`.
Unknown generation options are rejected. Tool calls, multimodal inputs and
provider-specific sampling fields are outside this subset.

For authenticated endpoints, pass an environment reference such as
`"secret_ref":"UPSTREAM_PROVIDER"`. Inject both `UPSTREAM_PROVIDER` (the
credential) and `UPSTREAM_PROVIDER_URL` (the exact canonical base URL) into the
gateway process. Bind the credential to HTTPS in production. Redirections and
environment proxies are disabled. Keep addresses and secrets separate.
Hostnames are an allowlist, not DNS pinning. Apply network egress controls
and restrict administrator access. Limit metrics and the API docs to internal
networks. Terminate TLS at a trusted proxy and disable buffering for SSE.

## Semantics worth verifying

- API keys authorize model discovery and inference. Management requires an
  opaque dashboard session. Only administrators mutate deployments and users.
  Users see their own keys, requests and usage. Password changes end all
  sessions. Key revocation blocks subsequent calls. In-flight requests finish.
- `GET /v1/registry/{id}/versions` lists immutable configuration snapshots
  newest first. `user_id=null` marks a system-created snapshot. The version
  label is operator-supplied. Keep a separate manifest of weight hashes.
- A healthy probe means the endpoint listed models. A model becomes ready
  only when its source is advertised by an active route. Loading can also
  mean a typo or mismatched serving alias. Capability metadata on a model
  describes its primary. Both routes are checked separately at admission.
- A failed transport can switch once to the configured standby serving the
  same source. The gateway never replays after the first generation event.
  A partial stream ends with an SSE error and `[DONE]`. Inspect the ledger
  for the final status because the HTTP headers may already be committed.
  Three failures trigger a worker-local cooldown. No retries occur for
  upstream validation rejections.
- Fixed UTC minute and day request budgets are shared across a user's keys.
  Requests can burst across window boundaries. The local limiter resets on
  restart. Redis errors fail admission closed. Keep Redis persistent and
  avoid eviction. A completed request log is separate from the quota counter.
- The ledger stores IDs, timings, aliases, version, counts and status.
  It excludes prompts and responses. Acknowledged upstream usage takes
  precedence. When missing, estimates use roughly four characters per token
  plus message overhead. The model runtime enforces its actual tokenizer
  limit. The `usage_source` field identifies reported, estimated, absent or
  legacy unknown counts. Aggregates include estimates and cannot support
  exact billing. A crash before finalization can lose a ledger row.
- Overview rates average the selected aligned buckets including the current
  partial bucket. Output tokens per second include idle time. P95 uses
  nearest rank over admitted rows. History timestamps represent completion.
  Use a retention policy for the request and audit tables.
- CPU and RAM come from psutil and can reflect the host rather than container
  limits. GPU samples require a working `nvidia-smi` visible to the gateway.
  No devices yields an empty list. A GPU assigned only to another container
  requires separate exporter monitoring. Resource sampling runs about every
  five seconds. Scrape `/metrics` for `gateway_requests_total`,
  `gateway_request_duration_seconds`, `gateway_tokens_total`,
  `gateway_backend_errors_total`, `gateway_backend_up`,
  `gateway_model_ready`, `gateway_in_flight`, `gateway_cpu_percent`,
  `gateway_ram_percent`, `gateway_gpu_percent` and
  `gateway_gpu_memory_percent`. Counters reset on process restart.

## Verification and benchmarking

```bash
uv run ruff format --check
uv run ruff check
uv run mypy
uv run pytest -m 'not integration and not infra and not hardware'
uv run pytest -m integration
uv run pytest --cov=app --cov-report=term-missing --cov-report=xml
```

Set `TEST_DATABASE_URL` to a disposable empty PostgreSQL database and
`TEST_REDIS_URL` to an isolated Redis service. Run `uv run pytest -m infra`.
The PostgreSQL test migrates the database and leaves its test records for
inspection. The Redis test races two clients against one temporary key.

Set `TEST_BACKEND_URL` (including `/v1`) and `TEST_BACKEND_MODEL` to run
`uv run pytest -m hardware`. Optionally set `TEST_BACKEND_SECRET_REF` and
the corresponding URL-bound variables above. Set `TEST_STREAM_USAGE=0` for
a deployment that cannot accept it. This test generates actual requests
and can incur provider charges. Unconfigured external tests skip explicitly.

With a short-lived API key exported privately as `GATEWAY_API_KEY`, run

```bash
uv run python benchmark.py --models tiny-ngram --requests 10 --concurrency 1 4
```

To compare runtimes, register two aliases with identical weights, token limits
and no standby, then list both after `--models`. Each alias/concurrency pair
gets one warmup by default. JSON lines report outcomes, successful requests
and completion tokens per wall second, and nearest-rank p50/p95 in milliseconds.
Time to first token starts before the HTTP request and ends at the first
nonempty content delta. Total latency ends at `[DONE]`. Both exclude waiting
for a client slot. Failures count separately. Record host, runtime versions,
precision, prompt, output lengths and warmup conditions. The development
model deliberately yields for 18 ms between tokens so streams can be observed
and cancelled. Its timings have no predictive value for GPU throughput.
