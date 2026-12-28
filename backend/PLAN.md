# Gateway design and implementation plan

**Scope.** The gateway owns access, admission and routing. Each inference
runtime owns model weights, process lifecycle and hardware scheduling. Registering
an endpoint must never execute commands or initiate a model download. Keep
the development path reproducible offline by fitting a small count-based
word model to a bundled corpus.

```mermaid
flowchart LR
  Client --> Guard[ASGI limits and IDs]
  Guard --> Auth[API key or opaque session]
  Auth --> ACL[Model policy]
  ACL --> Budget[Rate, quota and slot]
  Budget --> Router[Primary then explicit fallback]
  Router --> CPU[Word trigram]
  Router --> HTTP[OpenAI wire adapters]
  HTTP --> Runtimes[vLLM / llama.cpp / remote]
  Router --> Ledger[Usage ledger]
  Auth --> DB[(PostgreSQL / SQLite)]
  Ledger --> DB
  Budget --> Redis[(Redis / local)]
  Ledger --> Metrics[Prometheus]
```

## Delivery sequence

1. Lock dependencies. Define typed settings and an Alembic migration.
2. Build identity, hashed credentials, audit and role boundaries. Never
   put prompts, completions or credentials in the ledger.
3. Build typed adapters, startup probes, capability validation and bounded
   streaming. Probe the standby before routing. Never retry after output.
4. Implement request accounting, statistics and resource collection with
   process-local concurrency limits and shared Redis quotas.
5. Exercise the API via ASGI, test transport behavior independently, add
   migration and opt-in real endpoint checks, then measure end-to-end timings.
6. Build a non-root image and write the operating contract, including what a
   process restart resets and what requires a separate deployment.

## Trade-offs

A short-lived database session per operation keeps remote streams from
pinning pool connections. Metrics expose names from the administrator's
registry only. Metrics, circuit state and capacity slots belong to a worker,
so run a single worker per container. Persist abuse-prevention counters in Redis
when scaling out. The local profile deliberately trades cross-replica
coordination for zero service dependencies.
