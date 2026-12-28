# Relay on Kubernetes

This optional chart installs two internal Services and Deployments. The Next.js
console proxies API calls to the in-cluster gateway. A pre-install and
pre-upgrade Job runs Alembic once per release operation. API containers start
Uvicorn directly. All three workloads run as non-root users without Kubernetes
API tokens. The chart always uses production mode, so register a real inference
runtime before attempting a completion.

## Prepare a namespace

Provide external PostgreSQL, Redis and an inference endpoint accessible from
the cluster. Start with a dedicated database and a role allowed to create
tables and indexes. Use a private Redis database. Configure network policy,
database TLS and backups according to your environment.

Provision a Secret named `relay-runtime` in the release namespace before the
first install. Change `existingSecret` if your secret manager uses another name.
The API and migration Job read these keys.

| Secret key | Expected value |
| --- | --- |
| `DATABASE_URL` | SQLAlchemy URL using the `postgresql+asyncpg` driver |
| `REDIS_URL` | Redis connection URL, preferably `rediss` over untrusted networks |
| `ADMIN_PASSWORD` | Random 12–256 character initial administrator password |

For manual provisioning, use a protected directory outside the checkout with
one file per key and no trailing newline. Set `SECRET_DIR` to that directory.

```bash
kubectl create namespace relay
kubectl create secret generic relay-runtime -n relay \
  --from-file=DATABASE_URL="$SECRET_DIR/DATABASE_URL" \
  --from-file=REDIS_URL="$SECRET_DIR/REDIS_URL" \
  --from-file=ADMIN_PASSWORD="$SECRET_DIR/ADMIN_PASSWORD"
```

## Render and install

Run these commands from the repository root. The default images are
`relay-api:local` and `relay-web:local`. Build both and make them available
to every worker. For a local kind cluster using the default cluster name, run

```bash
docker build -t relay-api:local backend
docker build -t relay-web:local frontend
kind load docker-image relay-api:local relay-web:local
helm lint ops/helm --strict
helm template relay ops/helm -n relay
helm upgrade --install relay ops/helm -n relay --wait --timeout 6m
kubectl -n relay get deploy,svc
kubectl -n relay port-forward svc/relay-api 8100:8100
```

In another terminal, `curl -fsS http://127.0.0.1:8100/health/ready` should
return `{"status":"ok"}`. Keep the API private. Route HTTPS traffic to
`relay-web` on port 3100 through your ingress controller. Disable proxy
buffering for streamed responses. The console uses secure cookies by default.
For isolated loopback testing without TLS only, set `web.cookieSecure=false`
and use `kubectl -n relay port-forward svc/relay-web 3100:3100`.

For a registry deployment, set `api.repository` and `web.repository` to your
published image paths. Set `api.tag` and `web.tag` to immutable release tags
using `--set-string`. Configure `imagePullSecrets` for private registries.
Use a values file for `api.allowedBackendHosts` because its value is a
comma-separated list of exact hostnames. The default accepts `vllm` and
`llama`. See [gateway configuration](../../backend/CONFIG.md) for runtime
semantics.

## Operations

Start the initial deployment with one API replica so only one process
bootstraps the administrator. After readiness, tune `api.replicas`,
`web.replicas`, `api.maxConcurrency` and the respective `resources` blocks.
Concurrency and circuit state are per pod. Redis coordinates request budgets.

Back up PostgreSQL before an upgrade and use backward-compatible migrations
while older pods are still running. Helm rollback cannot undo SQL changes.
Inspect a failed hook with `kubectl -n relay logs job/relay-migrate`. Successful
hooks are removed. A failed hook is replaced on the next release attempt.

Restart the API deployment after rotating connection secrets. Changing
`ADMIN_PASSWORD` alone does not reset an existing user. Uninstalling the
release leaves the externally managed Secret, databases and inference
runtimes intact.
