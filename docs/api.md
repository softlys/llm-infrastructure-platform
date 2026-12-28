# Follow a request through Relay

[Interactive API](http://127.0.0.1:8100/docs) · [OpenAPI JSON](http://127.0.0.1:8100/openapi.json) · [Register a runtime](../backend/CONFIG.md#registering-real-deployments)

The examples use a fresh development profile, Bash, curl 7.82+ and Python 3 available as `python`. Run each block in the same shell with tracing disabled. The login uses a password prompt or the private environment variable `E2E_PASSWORD`. Never paste a real token into a committed command or log.

## 1. Start a management session

```bash
set -euo pipefail
api=http://127.0.0.1:8100/v1
curl -fsS http://127.0.0.1:8100/health/ready

field() {
  python -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"
}

session=$(
  python -c '
import getpass,json,os
password = os.getenv("E2E_PASSWORD") or getpass.getpass("Administrator password: ")
print(json.dumps({"email":"admin@example.test","password":password}))
' | curl -fsS "$api/auth/login" --json @- | field access_token
)

manage() {
  printf 'Authorization: Bearer %s\n' "$session" | curl -fsS --header @- "$@"
}
manage "$api/auth/me"
manage "$api/backends"
manage "$api/registry"
```

On an empty development deployment the built-in backend advertises `tiny-ngram`. Only administrator sessions can modify the registry. A model's source must match an ID returned by a probe. Version and quantization describe the upstream deployment.

## 2. Issue an inference credential

```bash
issued=$(manage "$api/keys" --json '{"name":"Demo / curl"}')
kid=$(field id <<<"$issued")
key=$(field secret <<<"$issued")
unset issued
infer() {
  printf 'Authorization: Bearer %s\n' "$key" | curl -fsS --header @- "$@"
}
infer "$api/models"
```

The secret is returned once. Management routes require a session even when the key belongs to an administrator.

## 3. Generate and stream

```bash
infer "$api/chat/completions" --json '{
  "model":"tiny-ngram","messages":[{"role":"user","content":"The gateway"}],
  "temperature":0,"max_tokens":40
}'

infer -N "$api/chat/completions" --json '{
  "model":"tiny-ngram","messages":[{"role":"user","content":"The gateway"}],
  "max_tokens":40,"stream":true,"stream_options":{"include_usage":true}
}'
```

A plain response has `choices[0].message.content` and `usage`. Streaming returns SSE lines with `choices[0].delta.content`, an optional final usage event with an empty choices array, and `data: [DONE]`. Handle an error event even after HTTP 200. The supported OpenAI subset is text chat and model discovery. Unknown options fail validation.

## 4. Check accounting and revoke

```bash
manage "$api/history?page=1&size=5&model=tiny-ngram"
manage "$api/overview?minutes=15" | field requests
manage -X DELETE "$api/keys/$kid"
manage -X POST "$api/auth/logout"
unset key session kid
```

Inspect the history row for `usage_source`, `model_version` and `request_id`. An interrupted request can finish after the client disconnects. Quotas are per account. A newly issued key cannot bypass them.

| Operation | Session scope |
| --- | --- |
| `POST /v1/auth/password` | Owner, revokes sessions |
| `GET/POST /v1/keys`, `DELETE /v1/keys/{id}` | Owner |
| `GET /v1/registry`, `GET /v1/history`, `GET /v1/overview` | Visible models and own usage, or full admin view |
| `POST /v1/registry`, `PATCH /v1/registry/{id}`, `GET /v1/registry/{id}/versions` | Admin |
| `GET/POST /v1/backends`, `PATCH /v1/backends/{id}`, `POST /v1/backends/{id}/probe` | Admin |
| `GET/POST /v1/users`, `PATCH /v1/users/{id}`, `GET /v1/audit` | Admin |
| `GET /v1/settings`, `GET /v1/resources` | Signed-in user, endpoint allowlist restricted to admins |

Inspect the response request ID for troubleshooting. Common errors include invalid credentials (401), insufficient permissions (403), duplicate identifiers (409), oversized bodies (413), invalid options (422), admission limits (429) and upstream or timeout failures (5xx).
