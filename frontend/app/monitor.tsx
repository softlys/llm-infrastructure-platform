import { useContext, useState } from "react";
import {
  Activity,
  ArrowUpRight,
  Boxes,
  Server,
  Cpu,
  Clock3,
  Layers3,
  TriangleAlert,
  MemoryStick,
  Microchip,
  Radio,
  ChevronRight,
  type LucideIcon,
} from "lucide-react";
import {
  type Overview,
  type History,
  type Resources as Sample,
  type Point,
  clock,
  stamp,
  number,
} from "./api";
import { Context, Pending, useData, Empty, Pager, Status } from "./ui";

function Stat({
  title,
  value,
  suffix,
  icon: Icon,
}: {
  title: string;
  value: string | number;
  suffix?: string;
  icon: LucideIcon;
}) {
  return (
    <div className="card stat">
      <div>
        <Icon size={16} />
        {title}
      </div>
      <b>{value}</b> {suffix && <small>{suffix}</small>}
    </div>
  );
}
function Plot({
  series,
  metric,
  label,
  color,
  unit = "",
}: {
  series: Point[];
  metric: Exclude<keyof Point, "time">;
  label: string;
  color: string;
  unit?: string;
}) {
  const [hover, set] = useState<number>();
  const values = series.map((item) => item[metric]),
    peak = Math.max(1, ...values),
    step = Math.max(1, Math.ceil(peak / 4)),
    max = step * 4;
  const x = (i: number) => (1000 * i) / Math.max(1, values.length - 1);
  const y = (v: number) => 180 * (1 - v / max);
  const line = values.map((v, i) => x(i) + "," + y(v)).join(" ");
  const idx =
    hover === undefined ? undefined : Math.min(hover, series.length - 1);
  return (
    <article className="card plot">
      <header>
        <h2>{label}</h2>
        <span className="legend">
          <i style={{ background: color }} /> {unit || "per interval"}
        </span>
      </header>
      {!series.length || values.every((v) => v === 0) ? (
        <Empty>No samples in this interval</Empty>
      ) : (
        <div
          className="chart"
          role="img"
          aria-label={label + ", peak " + number(peak, 1)}
          onPointerLeave={() => set(undefined)}
          onPointerMove={(e) => {
            const box = e.currentTarget.getBoundingClientRect();
            set(
              Math.max(
                0,
                Math.round(
                  ((e.clientX - box.left) / box.width) * (values.length - 1),
                ),
              ),
            );
          }}
        >
          {[0, 1, 2, 3, 4].map((i) => (
            <div key={i} style={{ top: 25 * i + "%" }} className="gridline">
              <span>{number(max - step * i)}</span>
            </div>
          ))}
          <svg viewBox="0 0 1000 180" preserveAspectRatio="none">
            <defs>
              <linearGradient id={metric} x1="0" x2="0" y1="0" y2="1">
                <stop offset="0%" stopColor={color} stopOpacity=".33" />
                <stop offset="100%" stopColor={color} stopOpacity=".015" />
              </linearGradient>
            </defs>
            <polygon
              points={"0,180 " + line + " 1000,180"}
              fill={"url(#" + metric + ")"}
            />
            <polyline
              points={line}
              fill="none"
              stroke={color}
              vectorEffect="non-scaling-stroke"
              strokeWidth="2"
              strokeLinejoin="round"
            />
          </svg>
          {[0, 1, 2, 3, 4].map((i) => (
            <span key={i} style={{ left: i * 25 + "%" }}>
              {clock(series[Math.round(((series.length - 1) * i) / 4)].time)}
            </span>
          ))}
          {idx !== undefined && (
            <div className="pointer" style={{ left: x(idx) / 10 + "%" }}>
              <b style={idx > series.length / 2 ? { right: 4 } : { left: 4 }}>
                {clock(series[idx].time)} · {number(values[idx], 2)}
              </b>
            </div>
          )}
        </div>
      )}
    </article>
  );
}
export function Dashboard({ analytics = false }: { analytics?: boolean }) {
  const [minutes, set] = useState(60);
  const { go } = useContext(Context);
  const { data: d, error } = useData<Overview>(
    "overview?minutes=" + minutes,
    15000,
  );
  return (
    <>
      <header className="heading">
        <div>
          <h1>{analytics ? "Usage analytics" : "Overview"}</h1>
          <p>
            {analytics
              ? "Token allocation and traffic by model."
              : "Inference activity across your model routes."}
          </p>
        </div>
        <div className="actions">
          <span className="live">
            <Radio size={14} /> 15s refresh
          </span>
          <select
            aria-label="Time range"
            value={minutes}
            onChange={(e) => set(+e.target.value)}
          >
            <option value="15">Last 15 minutes</option>
            <option value="60">Last hour</option>
            <option value="360">Last 6 hours</option>
            <option value="1440">Last 24 hours</option>
          </select>
        </div>
      </header>
      {!d ? (
        <Pending error={error} />
      ) : (
        <>
          <section className="stats">
            {analytics ? (
              <>
                <Stat
                  title="Total requests"
                  icon={Activity}
                  value={number(d.requests)}
                />
                <Stat
                  title="Total tokens"
                  icon={Layers3}
                  value={number(d.tokens)}
                />
                <Stat
                  title="Input tokens"
                  icon={ArrowUpRight}
                  value={number(d.prompt_tokens)}
                />
                <Stat
                  title="Output tokens"
                  icon={ArrowUpRight}
                  value={number(d.completion_tokens)}
                />
              </>
            ) : (
              <>
                <Stat
                  title="Active models"
                  icon={Boxes}
                  value={d.active_models}
                />
                <Stat
                  title="Healthy backends"
                  icon={Server}
                  value={d.healthy_backends}
                />
                <Stat
                  title="Request rate"
                  icon={Activity}
                  value={number(d.rpm, 2)}
                  suffix="req/min"
                />
                <Stat
                  title="Token throughput"
                  icon={Layers3}
                  value={number(d.tokens_per_second, 2)}
                  suffix="tok/s"
                />
              </>
            )}
          </section>
          <div className="split">
            <Plot
              series={d.series}
              metric={analytics ? "tokens" : "requests"}
              label={analytics ? "Token volume" : "Request volume"}
              color="#8798ff"
            />
            <Plot
              series={d.series}
              metric={analytics ? "errors" : "latency_ms"}
              label={analytics ? "Errors" : "Mean latency"}
              unit={analytics ? "" : "milliseconds"}
              color="#52d4c2"
            />
          </div>
          <div className="strip card">
            {[
              [Clock3, "Avg latency", number(d.avg_latency_ms, 1) + " ms"],
              [Activity, "P95 latency", number(d.p95_latency_ms, 1) + " ms"],
              [
                TriangleAlert,
                "Error rate",
                number(d.error_rate * 100, 2) + "%",
              ],
              [Radio, "In flight", d.in_flight],
            ].map(([Icon, label, val]) => {
              const Glyph = Icon as LucideIcon;
              return (
                <div key={String(label)}>
                  <Glyph size={16} />
                  <span>{String(label)}</span>
                  <b>{String(val)}</b>
                </div>
              );
            })}
          </div>
          {analytics ? (
            <article className="card">
              <header>
                <h2>Usage by model</h2>
              </header>
              {!d.by_model.length ? (
                <Empty>Send a request to measure usage</Empty>
              ) : (
                <div className="scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>Model</th>
                        <th>Requests</th>
                        <th>Errors</th>
                        <th>Tokens</th>
                        <th>Token share</th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.by_model.map((m) => (
                        <tr key={m.model}>
                          <td>{m.model}</td>
                          <td>{number(m.requests)}</td>
                          <td>{m.errors}</td>
                          <td>{number(m.tokens)}</td>
                          <td>
                            <meter value={m.tokens} max={d.tokens || 1} />{" "}
                            {number((100 * m.tokens) / (d.tokens || 1), 1)}%
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </article>
          ) : (
            <article className="card">
              <header>
                <h2>Recent requests</h2>
                <button className="text" onClick={() => go("Requests")}>
                  View all <ChevronRight size={14} />
                </button>
              </header>
              <HistoryTable path="history?size=5" compact />
            </article>
          )}
        </>
      )}
    </>
  );
}
function HistoryTable({
  path,
  compact = false,
  page = 1,
  set,
}: {
  path: string;
  compact?: boolean;
  page?: number;
  set?: (p: number) => void;
}) {
  const { data, error } = useData<History>(path, 15000);
  if (!data) return <Pending error={error} />;
  if (!data.items.length) return <Empty>No matching requests</Empty>;
  return (
    <>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Time</th>
              <th>Model</th>
              <th>Backend</th>
              <th>Status</th>
              <th>Mode</th>
              <th>Tokens</th>
              <th>Latency</th>
              {!compact && (
                <>
                  <th>Key ID</th>
                  <th>Request ID</th>
                </>
              )}
            </tr>
          </thead>
          <tbody>
            {data.items.map((r) => (
              <tr key={r.request_id}>
                <td className="mono">
                  {!compact && stamp(r.created_at) + " "}
                  {clock(r.created_at, true)}
                </td>
                <td>
                  <strong>{r.model}</strong>
                  {!compact && r.model_version && (
                    <small>Version {r.model_version}</small>
                  )}
                </td>
                <td>{r.backend || "—"}</td>
                <td>
                  <span className={"code " + (r.status >= 400 ? "bad" : "")}>
                    {r.status}
                  </span>
                </td>
                <td>{r.stream ? "Stream" : "Standard"}</td>
                <td>
                  {number(r.prompt_tokens + r.completion_tokens)}
                  {!compact && <small>{r.usage_source}</small>}
                </td>
                <td>{number(r.latency_ms, 1)} ms</td>
                {!compact && (
                  <>
                    <td>{r.key_id ?? "Session"}</td>
                    <td className="mono">{r.request_id}</td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {set && <Pager page={page} total={data.total} set={set} />}
    </>
  );
}
export function Requests() {
  const [model, setModel] = useState(""),
    [status, setStatus] = useState(""),
    [page, set] = useState(1);
  const params = new URLSearchParams({
    page: String(page),
    size: "20",
    ...(model ? { model } : {}),
    ...(status ? { status } : {}),
  });
  return (
    <>
      <header className="heading">
        <div>
          <h1>Requests</h1>
          <p>Inspect traffic without exposing prompt content.</p>
        </div>
      </header>
      <article className="card">
        <header>
          <form
            className="actions"
            onSubmit={(e) => {
              e.preventDefault();
              setModel(
                String(new FormData(e.currentTarget).get("model")).trim(),
              );
              set(1);
            }}
          >
            <input
              placeholder="Exact model ID"
              aria-label="Model ID"
              name="model"
            />
            <button>Filter</button>
          </form>
          <select
            aria-label="Status"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              set(1);
            }}
          >
            <option value="">All statuses</option>
            <option value="success">Success</option>
            <option value="error">Error</option>
          </select>
        </header>
        <HistoryTable path={"history?" + params} page={page} set={set} />
      </article>
    </>
  );
}
export function Resources() {
  const [detail, details] = useState(false);
  const { data: d, error } = useData<Sample>("resources", 5000);
  return (
    <>
      <header className="heading">
        <div>
          <h1>Resources</h1>
          <p>System counters visible to the gateway process.</p>
        </div>
        <label className="check">
          <input
            type="checkbox"
            checked={detail}
            onChange={(e) => details(e.target.checked)}
          />{" "}
          Show hardware details
        </label>
        <span className="live">
          <Radio size={14} />
          5s refresh
        </span>
      </header>
      {!d ? (
        <Pending error={error} />
      ) : (
        <>
          <div className="split">
            <Stat
              icon={Cpu}
              title={
                detail
                  ? "CPU · " + d.cpu_count + " logical cores"
                  : "CPU utilization"
              }
              value={number(d.cpu_percent, 1)}
              suffix="%"
            />
            <Stat
              icon={MemoryStick}
              title="RAM in use"
              value={
                detail
                  ? number(d.ram_used_mb / 1024, 1)
                  : number(
                      (100 * d.ram_used_mb) / Math.max(1, d.ram_total_mb),
                      1,
                    )
              }
              suffix={
                detail ? "/ " + number(d.ram_total_mb / 1024, 1) + " GB" : "%"
              }
            />
          </div>
          <article className="card">
            <header>
              <h2>Accelerators</h2>
              <Status value={d.gpus.length ? "Detected" : "CPU only"} />
            </header>
            {d.gpus.length ? (
              d.gpus.map((gpu, i) => (
                <div key={i} className="device">
                  <h2>
                    <Microchip size={17} />{" "}
                    {detail ? gpu.name : "GPU " + (i + 1)}
                  </h2>
                  <label>
                    Compute · {gpu.utilization}%
                    <meter value={gpu.utilization} max={100} />
                  </label>
                  <label>
                    Memory ·{" "}
                    {detail
                      ? number(gpu.memory_used_mb) +
                        " / " +
                        number(gpu.memory_total_mb) +
                        " MB"
                      : number(
                          (100 * gpu.memory_used_mb) /
                            Math.max(1, gpu.memory_total_mb),
                          1,
                        ) + "%"}
                    <meter
                      value={gpu.memory_used_mb}
                      max={gpu.memory_total_mb}
                    />
                  </label>
                </div>
              ))
            ) : (
              <Empty>No NVIDIA devices visible to this process</Empty>
            )}
          </article>
          <article className="card">
            <header>
              <h2>Live inference activity</h2>
            </header>
            <Live />
          </article>
        </>
      )}
    </>
  );
}
function Live() {
  const { data, error } = useData<Overview>("overview?minutes=15", 5000);
  return data ? (
    <div className="split">
      <Plot
        label="Tokens"
        series={data.series}
        metric="tokens"
        color="#8798ff"
      />
      <Plot
        label="Requests"
        series={data.series}
        metric="requests"
        color="#52d4c2"
      />
    </div>
  ) : (
    <Pending error={error} />
  );
}
