# Security policy

## Reporting

Use the repository's private vulnerability reporting channel if available. Otherwise request a private contact from a maintainer without disclosing sensitive details. Share the affected revision, impact and a minimal reproduction with synthetic data. Never include a real credential, production log or customer document. Security fixes target the main branch.

## Trust boundaries

Opaque session tokens authorize administration. API keys authorize inference and model discovery. Both use a one-way digest in SQL. Passwords use Argon2. Model visibility is enforced by the API. A user with permission to configure a backend can direct model traffic to an approved host. Limit the administrator role accordingly.

URLs require explicit hostnames and bound secret references. Redirects and environment proxy discovery are disabled on upstream calls. The hostname allowlist does not pin DNS. Enforce egress rules against the network, restrict metadata services and use HTTPS for credentials. External servers receive prompts and may retain them.

The gateway omits prompts, completions and authorization headers from its ledger. Names, upstream IDs, emails, request IDs, timings and usage remain sensitive. Quota counters span credentials per account. The application cannot prevent distributed floods at the network edge.

## Deployment checklist

- [ ] Keep the initial setup private. Rotate the bootstrap password and remove the bootstrap file.
- [ ] Use TLS with `COOKIE_SECURE=true`. Restrict allowed origins. Keep database, Redis, dashboards, metrics, admin paths and API docs away from public ingress.
- [ ] Apply request and connection limits at the edge. The browser proxy can cause multiple clients to share a peer-IP limit.
- [ ] Inject secrets at runtime and protect Docker access. Local credential volumes are readable by the containers that mount them. Rotate credentials separately from volume backups.
- [ ] Restrict data retention and exports, encrypt backups, test recovery and review administrator activity.
- [ ] Review dependency advisories, model licenses and release artifacts. Pin reviewed images by digest for a controlled rollout.
- [ ] If a credential escapes, revoke it at its issuer immediately, replace dependent secrets and investigate access logs before any history cleanup.
