export type User = {
  id: number;
  email: string;
  role: "admin" | "user";
  active: boolean;
  rpm: number;
  daily_quota: number;
};
export type Backend = {
  id: number;
  name: string;
  kind: string;
  base_url: string | null;
  secret_ref: string | null;
  active: boolean;
  healthy: boolean;
  latency_ms: number | null;
  capabilities: { streaming: boolean; usage: boolean; temperature: boolean };
};
export type Model = {
  id: number;
  name: string;
  source: string;
  source_kind: string;
  capabilities: Backend["capabilities"];
  version: string;
  backend_id: number;
  fallback_id: number | null;
  context_length: number;
  quantization: string | null;
  admin_only: boolean;
  active: boolean;
  status: string;
};
export type Key = {
  id: number;
  name: string;
  prefix: string;
  created_at: string;
  revoked_at: string | null;
  requests: number;
  tokens: number;
  user_id: number;
};
export type Point = {
  time: string;
  requests: number;
  tokens: number;
  errors: number;
  latency_ms: number;
};
export type Overview = {
  active_models: number;
  healthy_backends: number;
  rpm: number;
  tokens_per_second: number;
  avg_latency_ms: number;
  p95_latency_ms: number;
  error_rate: number;
  requests: number;
  tokens: number;
  prompt_tokens: number;
  completion_tokens: number;
  in_flight: number;
  series: Point[];
  by_model: {
    model: string;
    requests: number;
    tokens: number;
    errors: number;
  }[];
};
export type History = {
  total: number;
  items: {
    request_id: string;
    created_at: string;
    user_id: number;
    key_id: number | null;
    model: string;
    backend: string | null;
    usage_source: string;
    model_version: string | null;
    status: number;
    latency_ms: number;
    prompt_tokens: number;
    completion_tokens: number;
    stream: boolean;
  }[];
};
export type Resources = {
  cpu_percent: number;
  cpu_count: number;
  ram_used_mb: number;
  ram_total_mb: number;
  gpus: {
    name: string;
    utilization: number;
    memory_used_mb: number;
    memory_total_mb: number;
  }[];
};
export type Settings = {
  mode: string;
  timeout_seconds: number;
  max_body_bytes: number;
  max_concurrency: number;
  rate_limiter: string;
  session_hours: number;
  allowed_backend_hosts: string[];
  demo_enabled: boolean;
};
export type Audit = {
  created_at: string;
  user_id: number;
  action: string;
  target: string;
  request_id: string;
};
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}
export function describe(body: unknown): string {
  if (!body || typeof body !== "object") return "Request failed.";
  const { detail, error } = body as {
    detail?: unknown;
    error?: { message: string };
  };
  if (Array.isArray(detail))
    return detail
      .map((d) => d.loc?.slice(1).join(".") + " " + d.msg)
      .join(", ");
  return (
    (typeof detail === "string" ? detail : error?.message) || "Request failed."
  );
}
export async function request(
  path: string,
  method = "GET",
  body?: unknown,
  signal?: AbortSignal,
) {
  const response = await fetch("/gateway/" + path, {
    method,
    signal,
    cache: "no-store",
    headers: { "X-Relay": "console", "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    if (response.status === 401 && path !== "auth/login")
      window.dispatchEvent(new Event("session-ended"));
    throw new ApiError(
      describe(await response.json().catch(() => null)),
      response.status,
    );
  }
  return response;
}
export async function api<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  const response = await request(path, method, body);
  return response.status === 204 ? (undefined as T) : response.json();
}
export async function* deltas(stream: ReadableStream<Uint8Array>) {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) throw new Error("Stream closed before the end marker.");
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop()!;
      for (const line of lines) {
        if (!line.startsWith("data:")) continue;
        const payload = line.slice(5).trim();
        if (payload === "[DONE]") return;
        const event = JSON.parse(payload);
        if (event.error) throw new Error(describe(event));
        yield {
          text: (event.choices?.[0]?.delta?.content ?? "") as string,
          tokens: event.usage?.total_tokens as number | undefined,
        };
      }
    }
  } finally {
    await reader.cancel();
  }
}
export const number = (v: number, maximumFractionDigits = 0) =>
  v.toLocaleString("en-US", { maximumFractionDigits });
export const clock = (date: string, seconds = false) =>
  new Date(date).toLocaleTimeString("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    second: seconds ? "2-digit" : undefined,
  });
export const stamp = (date: string) =>
  new Date(date).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
