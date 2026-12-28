import { useContext, useState } from "react";
import {
  Boxes,
  Plus,
  SlidersHorizontal,
  Radio,
  KeyRound,
  Search,
  ShieldCheck,
} from "lucide-react";
import {
  api,
  number,
  stamp,
  clock,
  type User,
  type Key,
  type Backend,
  type Model,
  type Audit,
  type Settings as Config,
} from "./api";
import {
  Status,
  Modal,
  Form,
  Empty,
  Pending,
  useData,
  Context,
  CopyButton,
} from "./ui";

function useEditor<T extends { id: number }>(path: string) {
  const { refresh, notify } = useContext(Context);
  const [item, select] = useState<T | "new">();
  const edit = item === "new" ? undefined : item;
  const close = () => select(undefined);
  const save = async (values: object) => {
    await api(
      edit ? path + "/" + edit.id : path,
      edit ? "PATCH" : "POST",
      values,
    );
    close();
    refresh();
    notify("Changes saved");
  };
  return { item, edit, select, close, save };
}
function Active({ value }: { value: boolean }) {
  return (
    <label className="check">
      <input type="checkbox" name="active" defaultChecked={value} /> Active
    </label>
  );
}
function Heading({
  title,
  subtitle,
  action,
  label,
}: {
  title: string;
  subtitle: string;
  action?: () => void;
  label?: string;
}) {
  return (
    <header className="heading">
      <div>
        <h1>{title}</h1>
        <p>{subtitle}</p>
      </div>
      {action && (
        <button className="primary" onClick={action}>
          <Plus size={16} />
          {label}
        </button>
      )}
    </header>
  );
}
type Revision = {
  revision: number;
  created_at: string;
  user_id: number | null;
  config: Pick<
    Model,
    | "version"
    | "source"
    | "backend_id"
    | "fallback_id"
    | "context_length"
    | "active"
    | "quantization"
    | "admin_only"
  >;
};
function Revisions({ model, close }: { model: Model; close: () => void }) {
  const { data, error } = useData<Revision[]>(
    "registry/" + model.id + "/versions",
  );
  return (
    <Modal title={model.name + " · History"} close={close}>
      {!data ? (
        <Pending error={error} />
      ) : !data.length ? (
        <Empty>No revisions recorded</Empty>
      ) : (
        data.map(({ revision, created_at, user_id, config }) => (
          <section className="pad" key={revision}>
            <h2>
              {config.version} · Revision {revision}
            </h2>
            <p>
              {stamp(created_at)} · {clock(created_at, true)} ·{" "}
              {user_id ? "Account " + user_id : "System"}
            </p>
            <dl>
              {Object.entries(config).map(([field, value]) => (
                <div key={field} className="contents">
                  <dt className="capitalize">{field.replaceAll("_", " ")}</dt>
                  <dd>{value === null ? "—" : String(value)}</dd>
                </div>
              ))}
            </dl>
          </section>
        ))
      )}
    </Modal>
  );
}
export function Registry() {
  const [history, inspect] = useState<Model>();
  const { user } = useContext(Context),
    admin = user.role === "admin";
  const { data, error } = useData<Model[]>("registry", 15000);
  const backends = useData<Backend[]>(admin ? "backends" : "");
  const { item, edit: m, select, save, close } = useEditor<Model>("registry");
  const [search, filter] = useState(""),
    [status, setStatus] = useState("");
  const filtered = data?.filter(
    (r) =>
      (r.name + " " + r.source).toLowerCase().includes(search.toLowerCase()) &&
      (!status || status === r.status),
  );
  const options = backends.data?.map((b) => (
    <option key={b.id} value={b.id}>
      {b.name}
    </option>
  ));
  return (
    <>
      <Heading
        title="Models"
        subtitle="Manage model versions, context windows and serving routes."
        label="Register model"
        action={admin ? () => select("new") : undefined}
      />
      <article className="card">
        <header>
          <div className="search">
            <Search size={16} />
            <input
              aria-label="Search models"
              placeholder="Search models"
              value={search}
              onChange={(e) => filter(e.target.value)}
            />
          </div>
          <select
            aria-label="Status"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            <option value="">All statuses</option>
            {["ready", "loading", "unavailable", "inactive"].map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </header>
        {!filtered ? (
          <Pending error={error} />
        ) : !filtered.length ? (
          <Empty>No matching models</Empty>
        ) : (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Model ID</th>
                  <th>Status</th>
                  <th>Backend</th>
                  <th>Version</th>
                  <th>Context</th>
                  <th>Quantization</th>
                  <th>Access</th>
                  {admin && <th />}
                </tr>
              </thead>
              <tbody>
                {filtered.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <div className="title">
                        <Boxes size={17} />
                        <div>
                          <strong>{r.name}</strong>
                          <small>{r.source}</small>
                        </div>
                      </div>
                    </td>
                    <td>
                      <Status value={r.status} />
                    </td>
                    <td>
                      {backends.data?.find((b) => b.id === r.backend_id)
                        ?.name ?? "#" + r.backend_id}
                    </td>
                    <td>
                      {admin ? (
                        <button
                          className="text"
                          title="Revision history"
                          onClick={() => inspect(r)}
                        >
                          {r.version}
                        </button>
                      ) : (
                        r.version
                      )}
                    </td>
                    <td>{number(r.context_length)}</td>
                    <td>{r.quantization || "—"}</td>
                    <td>{r.admin_only ? "Admin" : "All users"}</td>
                    {admin && (
                      <td>
                        <button onClick={() => select(r)}>
                          <SlidersHorizontal size={14} /> Edit
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </article>
      {history && (
        <Revisions model={history} close={() => inspect(undefined)} />
      )}
      {item && (
        <Modal title={m ? "Edit model" : "Register model"} close={close}>
          {!options ? (
            <Pending error={backends.error} />
          ) : (
            <Form
              label="Save model"
              submit={async (f) =>
                save({
                  ...Object.fromEntries(f),
                  backend_id: Number(f.get("backend_id")),
                  fallback_id: Number(f.get("fallback_id")) || null,
                  context_length: Number(f.get("context_length")),
                  quantization: f.get("quantization") || null,
                  admin_only: f.has("admin_only"),
                  active: f.has("active"),
                })
              }
            >
              <label>
                Model ID
                <input
                  name="name"
                  disabled={!!m}
                  defaultValue={m?.name}
                  required
                  placeholder="support-small"
                />
              </label>
              <label>
                Upstream ID or path
                <input name="source" required defaultValue={m?.source} />
              </label>
              <div className="pair">
                <label>
                  Backend
                  <select
                    name="backend_id"
                    required
                    defaultValue={m?.backend_id}
                  >
                    {options}
                  </select>
                </label>
                <label>
                  Fallback
                  <select
                    name="fallback_id"
                    defaultValue={m?.fallback_id ?? ""}
                  >
                    <option value="">None</option>
                    {options}
                  </select>
                </label>
              </div>
              <div className="pair">
                <label>
                  Version
                  <input
                    name="version"
                    defaultValue={m?.version || "1"}
                    required
                  />
                </label>
                <label>
                  Context length
                  <input
                    type="number"
                    min="32"
                    name="context_length"
                    defaultValue={m?.context_length ?? 4096}
                    required
                  />
                </label>
              </div>
              <label>
                Quantization
                <input
                  name="quantization"
                  defaultValue={m?.quantization || ""}
                  placeholder="Optional"
                />
              </label>
              <div className="pair">
                <Active value={m?.active ?? true} />
                <label className="check">
                  <input
                    name="admin_only"
                    type="checkbox"
                    defaultChecked={m?.admin_only}
                  />{" "}
                  Admin only
                </label>
              </div>
            </Form>
          )}
        </Modal>
      )}
    </>
  );
}
export function Backends() {
  const { refresh } = useContext(Context);
  const { data, error } = useData<Backend[]>("backends", 15000);
  const { item, edit: b, select, save, close } = useEditor<Backend>("backends");
  const [report, setReport] = useState("");
  return (
    <>
      <Heading
        title="Backends"
        subtitle="Connect inference servers and check their capabilities."
        label="Connect backend"
        action={() => select("new")}
      />
      {!data ? (
        <Pending error={error} />
      ) : (
        <div className="split">
          {data.map((r) => (
            <article key={r.id} className="card">
              <header>
                <h2>
                  <Radio size={17} />
                  {r.name}
                </h2>
                <Status
                  value={
                    !r.active
                      ? "Inactive"
                      : r.healthy
                        ? "Healthy"
                        : "Unavailable"
                  }
                />
              </header>
              <dl>
                <dt>Runtime</dt>
                <dd>{r.kind}</dd>
                <dt>Endpoint</dt>
                <dd>{r.base_url || "In process"}</dd>
                <dt>Probe latency</dt>
                <dd>
                  {r.latency_ms === null
                    ? "—"
                    : number(r.latency_ms, 1) + " ms"}
                </dd>
                <dt>Capabilities</dt>
                <dd>
                  {Object.entries(r.capabilities)
                    .filter((x) => x[1])
                    .map((x) => x[0])
                    .join(", ") || "Basic"}
                </dd>
              </dl>
              <footer>
                <button onClick={() => select(r)}>Configure</button>
                <button
                  onClick={async () => {
                    setReport("Checking endpoint…");
                    try {
                      const result = await api<Backend & { models: string[] }>(
                        "backends/" + r.id + "/probe",
                        "POST",
                      );
                      setReport(
                        result.healthy
                          ? "Available models · " +
                              (result.models.join(", ") || "None advertised")
                          : "Endpoint unavailable",
                      );
                      refresh();
                    } catch (e) {
                      setReport((e as Error).message);
                    }
                  }}
                >
                  Probe endpoint
                </button>
              </footer>
            </article>
          ))}
        </div>
      )}
      {report && (
        <Modal title="Health check" close={() => setReport("")}>
          <p className="pad">{report}</p>
        </Modal>
      )}
      {item && (
        <Modal
          title={b ? "Configure backend" : "Connect backend"}
          close={close}
        >
          <Form
            label="Save backend"
            submit={async (f) =>
              save({
                ...Object.fromEntries(f),
                ...(b?.kind === "ngram"
                  ? {}
                  : { secret_ref: f.get("secret_ref") || null }),
                active: f.has("active"),
                streaming: f.has("streaming"),
                temperature: f.has("temperature"),
                usage: f.has("usage"),
              })
            }
          >
            <label>
              Name
              <input
                name="name"
                required
                disabled={!!b}
                defaultValue={b?.name}
              />
            </label>
            {!b && (
              <label>
                Runtime
                <select name="kind">
                  <option value="vllm">vLLM</option>
                  <option value="llamacpp">llama.cpp</option>
                  <option value="openai">OpenAI compatible</option>
                </select>
              </label>
            )}
            {b?.kind !== "ngram" && (
              <>
                <label>
                  Base URL
                  <input
                    type="url"
                    required
                    name="base_url"
                    placeholder="http://llama:8080/v1"
                    defaultValue={b?.base_url || ""}
                  />
                </label>
                <label>
                  Secret environment variable
                  <input
                    name="secret_ref"
                    pattern="UPSTREAM_[A-Z0-9_]+"
                    defaultValue={b?.secret_ref || ""}
                    placeholder="UPSTREAM_API_KEY"
                  />
                </label>
                <p>
                  Enter the variable name only. Keep the token on the server.
                </p>
              </>
            )}
            {(["streaming", "usage", "temperature"] as const).map((c) => (
              <label className="check capitalize" key={c}>
                <input
                  name={c}
                  type="checkbox"
                  defaultChecked={b?.capabilities[c] ?? true}
                />
                {c}
              </label>
            ))}
            <Active value={b?.active ?? true} />
          </Form>
        </Modal>
      )}
    </>
  );
}
export function Keys() {
  const [prefixes, show] = useState(false);
  const { refresh, notify } = useContext(Context);
  const { data: allKeys, error } = useData<Key[]>("keys");
  const [filter, applyFilter] = useState("all");
  const data = allKeys?.filter(
    (key) =>
      filter === "all" ||
      (filter === "active" ? !key.revoked_at : !!key.revoked_at),
  );
  const [create, set] = useState(false),
    [secret, reveal] = useState(""),
    [revoking, revoke] = useState<Key>();
  return (
    <>
      <Heading
        title="API keys"
        subtitle="Issue scoped credentials and review per-key consumption."
        label="Create key"
        action={() => set(true)}
      />
      <article className="card">
        <header>
          <div className="actions">
            <h2>Credentials</h2>
            <select
              aria-label="Key status"
              value={filter}
              onChange={(e) => applyFilter(e.target.value)}
            >
              <option value="all">All statuses</option>
              <option value="active">Active</option>
              <option value="revoked">Revoked</option>
            </select>
          </div>
          <span className="legend">
            <label className="check">
              <input
                type="checkbox"
                checked={prefixes}
                onChange={(e) => show(e.target.checked)}
              />{" "}
              Show prefixes
            </label>{" "}
            <ShieldCheck size={15} /> Stored as hashes
          </span>
        </header>
        {!data ? (
          <Pending error={error} />
        ) : !data.length ? (
          <Empty>No matching API keys</Empty>
        ) : (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Key prefix</th>
                  <th>Status</th>
                  <th>Created</th>
                  <th>Requests</th>
                  <th>Tokens</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {data.map((k) => (
                  <tr key={k.id}>
                    <td>
                      <div className="title">
                        <KeyRound size={16} />
                        <strong>{k.name}</strong>
                      </div>
                    </td>
                    <td className="mono">
                      {prefixes ? k.prefix : "••••••"}••••
                    </td>
                    <td>
                      <Status value={k.revoked_at ? "Revoked" : "Active"} />
                    </td>
                    <td>{stamp(k.created_at)}</td>
                    <td>{number(k.requests)}</td>
                    <td>{number(k.tokens)}</td>
                    <td>
                      {!k.revoked_at && (
                        <button className="danger" onClick={() => revoke(k)}>
                          Revoke
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </article>
      {create && (
        <Modal title="Create API key" close={() => set(false)}>
          <Form
            label="Generate key"
            submit={async (f) => {
              const key = await api<Key & { secret: string }>(
                "keys",
                "POST",
                Object.fromEntries(f),
              );
              reveal(key.secret);
              set(false);
              refresh();
            }}
          >
            <label>
              Key name
              <input name="name" required maxLength={100} />
            </label>
            <p>The key inherits your account permissions and quotas.</p>
          </Form>
        </Modal>
      )}
      {secret && (
        <Modal title="Save your key now" close={() => reveal("")}>
          <div className="pad">
            <p>This is the only time the full key will be shown.</p>
            <div className="actions mt-4">
              <code>{secret}</code>
              <CopyButton text={secret} />
            </div>
          </div>
        </Modal>
      )}
      {revoking && (
        <Modal title="Revoke key" close={() => revoke(undefined)}>
          <Form
            label="Revoke permanently"
            submit={async () => {
              await api("keys/" + revoking.id, "DELETE");
              revoke(undefined);
              refresh();
              notify("Key revoked");
            }}
          >
            Clients using {revoking.name} will lose access immediately.
          </Form>
        </Modal>
      )}
    </>
  );
}
export function Users() {
  const { data, error } = useData<User[]>("users");
  const { item, edit: u, select, save, close } = useEditor<User>("users");
  return (
    <>
      <Heading
        title="Users & roles"
        subtitle="Manage access and request budgets."
        action={() => select("new")}
        label="Add user"
      />
      <article className="card">
        {!data ? (
          <Pending error={error} />
        ) : (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Account</th>
                  <th>Role</th>
                  <th>Status</th>
                  <th>Requests / min</th>
                  <th>Daily quota</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {data.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <strong>{r.email}</strong>
                    </td>
                    <td>{r.role}</td>
                    <td>
                      <Status value={r.active ? "Active" : "Inactive"} />
                    </td>
                    <td>{number(r.rpm)}</td>
                    <td>{number(r.daily_quota)}</td>
                    <td>
                      <button onClick={() => select(r)}>Edit</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </article>
      {item && (
        <Modal title={u ? "Edit account" : "Add user"} close={close}>
          <Form
            label="Save account"
            submit={async (f) =>
              save({
                ...Object.fromEntries(f),
                rpm: Number(f.get("rpm")),
                daily_quota: Number(f.get("daily_quota")),
                ...(u ? { active: f.has("active") } : {}),
              })
            }
          >
            <label>
              Email address
              <input
                name="email"
                type="email"
                required
                disabled={!!u}
                defaultValue={u?.email}
              />
            </label>
            {!u && (
              <label>
                Initial password
                <input
                  name="password"
                  autoComplete="new-password"
                  type="password"
                  minLength={12}
                  required
                />
              </label>
            )}
            <label>
              Role
              <select name="role" defaultValue={u?.role}>
                <option value="user">User</option>
                <option value="admin">Administrator</option>
              </select>
            </label>
            <div className="pair">
              <label>
                Requests / minute
                <input
                  type="number"
                  min={1}
                  required
                  name="rpm"
                  defaultValue={u?.rpm ?? 60}
                />
              </label>
              <label>
                Daily quota
                <input
                  type="number"
                  min={1}
                  required
                  name="daily_quota"
                  defaultValue={u?.daily_quota ?? 1000}
                />
              </label>
            </div>
            {u && <Active value={u.active} />}
          </Form>
        </Modal>
      )}
    </>
  );
}
export function Settings() {
  const { user } = useContext(Context),
    admin = user.role === "admin";
  const config = useData<Config>(admin ? "settings" : ""),
    audit = useData<Audit[]>(admin ? "audit" : "");
  return (
    <>
      <Heading
        title="Settings"
        subtitle="Review account security and server configuration."
      />
      <div className="split">
        <article className="card">
          <header>
            <h2>Change password</h2>
          </header>
          <Form
            label="Change password and sign out"
            submit={async (f) => {
              await api("auth/password", "POST", Object.fromEntries(f));
              window.dispatchEvent(new Event("session-ended"));
            }}
          >
            <label>
              Current password
              <input
                name="current_password"
                type="password"
                autoComplete="current-password"
                required
              />
            </label>
            <label>
              New password
              <input
                name="new_password"
                type="password"
                minLength={12}
                autoComplete="new-password"
                required
              />
            </label>
            <p>Use at least twelve characters.</p>
          </Form>
        </article>
        {admin && (
          <article className="card">
            <header>
              <h2>Runtime configuration</h2>
            </header>
            {config.data ? (
              <dl>
                {Object.entries(config.data).map(([k, v]) => (
                  <div className="contents" key={k}>
                    <dt className="capitalize">{k.replaceAll("_", " ")}</dt>
                    <dd>{Array.isArray(v) ? v.join(", ") : String(v)}</dd>
                  </div>
                ))}
              </dl>
            ) : (
              <Pending error={config.error} />
            )}
          </article>
        )}
      </div>
      {admin && (
        <article className="card">
          <header>
            <h2>Audit events</h2>
          </header>
          {audit.data ? (
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>Time</th>
                    <th>Account ID</th>
                    <th>Action</th>
                    <th>Target</th>
                  </tr>
                </thead>
                <tbody>
                  {audit.data.map((a, i) => (
                    <tr key={i}>
                      <td>
                        {stamp(a.created_at)} · {clock(a.created_at, true)}
                      </td>
                      <td>{a.user_id ?? "—"}</td>
                      <td>{a.action}</td>
                      <td>{a.target}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Pending error={audit.error} />
          )}
        </article>
      )}
    </>
  );
}
