# Inference control plane

One stateless HTTP interface handles model administration and OpenAI-style calls. Separate the durable registry and accounting ledger from ephemeral scheduling decisions. Operators own model servers and their weights. A small corpus-trained language model exercises the inference path on CPU with no downloaded weights.

```mermaid
flowchart LR
  Console[Next.js] --> API[FastAPI gateway]
  Client[SDK] --> API
  API --> Auth[Sessions and hashed API keys]
  Auth --> Limits[Quota and concurrency]
  Limits --> Router[Policy and health checks]
  Router --> CPU[Local n-gram]
  Router --> HTTP[OpenAI transport]
  HTTP --> vLLM
  HTTP --> llama.cpp
  HTTP --> External[External endpoint]
  API --> DB[(PostgreSQL)]
  Limits --> Redis
  Prometheus --> API
  Grafana --> Prometheus
```

## Component responsibilities

| Component | Decision |
| --- | --- |
| [access](../backend/app/access.py) | Separate expiring dashboard sessions from revocable inference keys. Obtain roles from SQL when authenticating. |
| [registry](../backend/app/registry.py) | Store metadata and immutable configuration history together, and expose health as an observation of the running process. |
| [router](../backend/app/inference/routing.py) | Choose only active, compatible routes. Retry a transport failure on the configured standby before handing off any generation event. |
| [generation](../backend/app/generation.py) | Retain capacity through streaming, finalize usage after cancellation and distinguish reported from estimated tokens. |
| [reporting](../backend/app/reporting.py) | Use caller-scoped ledger queries, aligned time buckets and nearest-rank p95. |

## Request lifecycle

```mermaid
sequenceDiagram
  participant U as API client
  participant A as Admission
  participant R as Router
  participant S as Model server
  participant L as Ledger
  U->>A: Credential, alias, messages
  A->>A: Authorize, charge quota, reserve slot
  A->>R: Model and request capabilities
  R->>S: Open completion
  alt No event and retryable failure
    R->>S: Open eligible standby
  end
  S-->>U: SSE via gateway
  alt Client disconnects
    A->>L: Record cancellation
  else Normal completion
    A->>L: Record tokens, status and revision
  end
  A->>A: Release capacity
```

## Deployment topology

```mermaid
flowchart TB
  Browser --> Edge[TLS reverse proxy]
  Edge --> Web[Console proxy]
  Web --> API[API process]
  subgraph PrivateNetwork[Private service network]
    Init[Credential initializer] --> DB[(PostgreSQL)]
    Migrate[Migration job] --> DB
    API --> DB
    API --> Redis[(Redis)]
    API --> Serving[Optional runtime]
    API -. OTLP .-> Collector[Optional collector]
    Prometheus --> API
    Grafana --> Prometheus
  end
```

Compose binds user-facing ports to loopback. The TLS proxy is supplied by the operator. [Operations](operations.md) describes migrations, monitoring, recovery and configuration. See the [README](../README.md#data-flow) for the high-level data flow.

## Scaling and failure boundaries

Run one API worker per container. Redis coordinates request budgets across processes. Circuit state, health probes, in-flight limits and Prometheus counters belong to each process. Aggregate counters across replicas and account for a per-process limit when setting concurrency. A worker crash can leave an admitted request without a terminal record. Reconcile against provider records before treating usage as billable.
