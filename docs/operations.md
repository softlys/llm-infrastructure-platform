# Relay operations

## First start

Copy `.env.example` to `.env` and follow the [quick start](../README.md#quick-start). Compose enables the development profile by default through this file. Services bind to IPv4 loopback. Do not copy the root file into the backend. The local API reads a separate configuration when run outside Compose.

| Service | Address or role |
| --- | --- |
| web | [Console](http://localhost:3100), same-origin HTTP proxy |
| api | [OpenAPI](http://127.0.0.1:8100/docs), [readiness](http://127.0.0.1:8100/health/ready), [metrics](http://127.0.0.1:8100/metrics) |
| db | Internal PostgreSQL 16 |
| redis | Internal fixed-window limits |
| llama, vllm, traces | Optional profiles |
| prometheus | [Targets](http://localhost:9091/targets), 10-second scrape interval |
| grafana | [Provisioned dashboard](http://localhost:3101/d/relay-overview), generated password |

`initialize` creates independent random service credentials on dedicated volumes only when absent. PostgreSQL initializes a non-superuser application role on its first start. The migration service waits for database readiness and applies Alembic before the application starts. Keep credential volumes paired with their corresponding data volumes. Regenerating a password file alone does not reset a database user.

```bash
docker compose config -q
docker compose up -d --build
docker compose ps -a
docker compose logs --tail=80 api migrate
python ops/check.py
docker compose exec grafana cat /run/dash/password
```

Run the last command in a private terminal. Sign in as `admin` and rotate the password. Restart with `docker compose up -d`; keep data with `docker compose down`. Avoid volume deletion unless disposing of a test environment.

## Model servers

The CPU baseline is ready on first development startup. Neural inference requires a model you have permission to use. Runtime containers load weights on startup. A registry change affects routing and metadata only.

| Runtime | Opt-in preparation | Backend URL | Source ID |
| --- | --- | --- | --- |
| llama.cpp | Put a supported GGUF at `models/model.gguf` or change `GGUF_FILE` | `http://llama:8080/v1` | `local-gguf` |
| vLLM | Place a complete supported local model directory at `models/model` or change `VLLM_DIR` | `http://vllm:8000/v1` | `local-gpu` |
| External | Set `ALLOWED_BACKEND_HOSTS`, `UPSTREAM_API_KEY` and matching `UPSTREAM_API_KEY_URL` privately | Approved HTTPS base ending in `/v1` | Use the predicted server ID only after probing |

```bash
# Choose one deployment. These commands assume the development .env.
docker compose --profile llama up -d
docker compose -f compose.yaml -f compose.gpu.yaml --profile gpu up -d
```

Use a Linux Docker host with a compatible NVIDIA driver, CUDA runtime and NVIDIA Container Toolkit for GPU inference. Check host and container device visibility with `nvidia-smi`. The GPU overlay also grants the API utility access to read device counters. Model support depends on architecture, precision, available VRAM and context length. Check compatibility for the selected image on the target hardware. vLLM runs with offline Hub access. GGUF and vLLM weights are never built into the application images. Pin the llama.cpp image to a tested digest for deployment.

In **Backends**, add the runtime and probe its models. Select only capabilities supported by the upstream. For an authenticated external server use the variable name `UPSTREAM_API_KEY` under **Secret environment variable**. Register the source in **Models**, configure context length and a version, then test in **Playground**. Follow [a curl example](../backend/CONFIG.md#registering-real-deployments) to automate registration.

For optional traces set `OTEL_EXPORTER_OTLP_ENDPOINT=http://traces:4318` and run `docker compose --profile tracing up -d`. The [collector](../ops/collector.yaml) batches traces and emits basic summaries. Configure a persistent exporter for trace retention. JSON logs go to stdout or stderr. Forward them through the existing log agent if needed.

## Production-oriented deployment

Use a separate environment and empty volumes. Set `COMPOSE_PROFILES=production` and `COOKIE_SECURE=true` in a private environment file. Also set `MODE=production`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `CORS_ORIGINS` and a narrowly scoped `ALLOWED_BACKEND_HOSTS`. Production mode disables built-in inference. Configure a real server. [Helm deployment](../ops/helm/README.md) is available for externally managed databases and Redis.

Terminate TLS in a reverse proxy, disable buffering on event streams, retain `X-Request-ID`, enforce body limits and configure idle timeouts above the generation deadline. Use secret injection, private authenticated Redis, off-host backups and access-controlled observability. The production profile shares the single-host service topology. It does not provide replication or automatic failover.

CI tests CPU containers on pushes and pull requests. A version tag beginning with `v` publishes backend and frontend images to the repository's GHCR namespace after the quality jobs succeed. Review registry access and pin image digests before deploying.

## Backup and recovery

Use a protected Bash shell and an encrypted, access-controlled backup location. Pause writes before a consistent snapshot. The example uses the Compose service account for a custom-format dump and a temporary directory outside the checkout. Preserve the environment, credential volumes and external model manifests separately. Copy backups off-host and test restoration regularly.

```bash
umask 077
backup=$(mktemp -d)
docker compose stop web api
docker compose exec -T db pg_dump -U postgres -d relay -Fc > "$backup/database.dump"
docker compose start api web
printf 'Protected snapshot in %s\n' "$backup"
```

Restore **only into a new empty project** on an isolated host, using the same database major version and compatible service images. Set `backup` to the protected snapshot directory. The initialization hook prepares the application role. Do not start the API before the restore finishes.

```bash
docker compose up -d --wait db
docker compose exec -T db pg_restore --exit-on-error -U postgres -d relay < "$backup/database.dump"
docker compose up -d --build
python ops/check.py
```

Verify login, permissions and one model route and its history. Restoring database state may restore active sessions. Revoke stale credentials. Redis state is outside the SQL dump, so admission counters start fresh.

## Troubleshooting

| Symptom | First action |
| --- | --- |
| No services selected | Copy the environment file or pass `--profile development`. |
| Migration fails | Check `docker compose logs db migrate` and compare the schema revision with the image. Keep the paired credentials. |
| Login does not persist | Use a single host name throughout. Only enable secure cookies behind HTTPS. |
| Empty charts | Generate traffic, wait two scrapes, then inspect the Prometheus targets. Counters reset on process restart. |
| 429 or 503 | Check quotas, peer limits, Redis readiness and available serving capacity. |
| Backend unavailable | Check that the host is allowed, its base includes `/v1`, the secret binding matches and its probe advertises the exact source. |
| GPU list empty | Verify access from the API container. Device access in the inference container alone does not expose samples to the API. |
| Stream stalls | Disable reverse proxy buffering. Check upstream timeout and the ledger's terminal status. |

[Prometheus alert rules](../ops/alerts.yml) illustrate initial thresholds. Tune them against actual workloads. Add Alertmanager and delivery routing to send notifications.
