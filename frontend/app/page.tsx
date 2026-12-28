"use client";
import { useEffect, useState } from "react";
import {
  PanelsTopLeft,
  AudioLines,
  Boxes,
  Server,
  KeyRound,
  UsersRound,
  History,
  ChartNoAxesCombined,
  Cpu,
  Settings2,
  LogOut,
  Menu,
  ChevronRight,
  RefreshCw,
  CheckCircle2,
} from "lucide-react";
import { api, ApiError, type User } from "./api";
import { Context, Form, Pending } from "./ui";
import { Dashboard, Requests, Resources } from "./monitor";
import { Registry, Backends, Keys, Users, Settings } from "./management";
import { Playground } from "./playground";

const navigation = [
  {
    label: "Workspace",
    items: [
      ["Overview", PanelsTopLeft, Dashboard],
      ["Playground", AudioLines, Playground],
      ["Models", Boxes, Registry],
      ["Backends", Server, Backends, true],
    ],
  },
  {
    label: "Access",
    items: [
      ["API keys", KeyRound, Keys],
      ["Users & roles", UsersRound, Users, true],
    ],
  },
  {
    label: "Observe",
    items: [
      ["Requests", History, Requests],
      ["Analytics", ChartNoAxesCombined, Dashboard],
      ["Resources", Cpu, Resources, true],
    ],
  },
  { label: "System", items: [["Settings", Settings2, Settings]] },
] as const;
function Brand() {
  return (
    <div className="brand">
      <svg viewBox="0 0 36 36" width="32" height="32" aria-hidden="true">
        <rect width="36" height="36" rx="9" fill="#6273ff" />
        <path d="M7 25 17 8h6L13 25zm10 0 7-12 5 9-2 3z" fill="#fff" />
      </svg>
      Relay
    </div>
  );
}
export default function Console() {
  const [user, setUser] = useState<User | null>(),
    [page, setPage] = useState("Overview"),
    [error, setError] = useState(""),
    [mobile, open] = useState(false),
    [version, bump] = useState(0),
    [message, notify] = useState("");
  useEffect(() => {
    const ended = () => {
      setUser(null);
      notify("");
      setPage("Overview");
    };
    const readHash = () =>
      setPage(decodeURIComponent(location.hash.slice(1)) || "Overview");
    window.addEventListener("session-ended", ended);
    window.addEventListener("hashchange", readHash);
    api<User>("auth/me")
      .then((u) => {
        setUser(u);
        readHash();
      })
      .catch((e) => {
        if (e instanceof ApiError && e.status === 401) setUser(null);
        else setError(e.message);
      });
    return () => {
      window.removeEventListener("session-ended", ended);
      window.removeEventListener("hashchange", readHash);
    };
  }, []);
  useEffect(() => {
    if (!message) return;
    const id = setTimeout(() => notify(""), 3200);
    return () => clearTimeout(id);
  }, [message]);
  if (user === undefined) return <Pending error={error} />;
  if (!user)
    return (
      <div className="login">
        <div className="card">
          <Brand />
          <h1>Sign in</h1>
          <p>Access your inference console.</p>
          <Form
            label="Sign in"
            submit={async (form) => {
              setUser(
                await api<User>("auth/login", "POST", Object.fromEntries(form)),
              );
              history.replaceState(null, "", "#Overview");
              setPage("Overview");
            }}
          >
            <label>
              Email address
              <input
                name="email"
                type="email"
                autoComplete="username"
                required
              />
            </label>
            <label>
              Password
              <input
                name="password"
                type="password"
                autoComplete="current-password"
                required
              />
            </label>
          </Form>
        </div>
      </div>
    );
  function go(name: string) {
    history.pushState(null, "", "#" + encodeURIComponent(name));
    setPage(name);
    open(false);
  }
  function refresh() {
    bump((v) => v + 1);
  }
  const links = navigation.map((group) => ({
    ...group,
    items: group.items.filter((item) => !item[3] || user.role === "admin"),
  }));
  const [current, , View] =
    links.flatMap((g) => g.items).find(([name]) => name === page) ??
    navigation[0].items[0];
  return (
    <Context.Provider value={{ user, refresh, version, go, notify }}>
      <div className="shell">
        {mobile && (
          <button
            className="backdrop"
            onClick={() => open(false)}
            aria-label="Close navigation"
          />
        )}
        <aside className={mobile ? "visible" : ""}>
          <Brand />
          <nav>
            {links.map(({ label, items }) => (
              <section key={label}>
                <h3>{label}</h3>
                {items.map(([name, Icon]) => (
                  <button
                    key={name}
                    aria-current={current === name ? "page" : undefined}
                    onClick={() => go(name)}
                  >
                    <Icon size={17} />
                    {name}
                  </button>
                ))}
              </section>
            ))}
          </nav>
          <div className="identity">
            <div className="avatar">
              {user.email.substring(0, 2).toUpperCase()}
            </div>
            <div>
              <b title={user.email}>{user.email}</b>
              <span>{user.role === "admin" ? "Administrator" : "Member"}</span>
            </div>
            <button
              className="icon"
              aria-label="Sign out"
              onClick={async () => {
                try {
                  await api("auth/logout", "POST");
                  setUser(null);
                  setPage("Overview");
                } catch (e) {
                  notify((e as Error).message);
                }
              }}
            >
              <LogOut size={16} />
            </button>
          </div>
        </aside>
        <main>
          <div className="top">
            <button
              className="icon menu"
              aria-label="Open navigation"
              onClick={() => open(true)}
            >
              <Menu size={19} />
            </button>
            <span>Inference console</span>
            <ChevronRight size={14} />
            <strong>{current}</strong>
            <div className="grow" />
            <button
              className="icon"
              onClick={refresh}
              aria-label="Refresh data"
              title="Refresh data"
            >
              <RefreshCw size={16} />
            </button>
          </div>
          <div className="content">
            <View key={current} analytics={current === "Analytics"} />
          </div>
          {message && (
            <div className="toast" role="status">
              <CheckCircle2 size={16} />
              {message}
            </div>
          )}
        </main>
      </div>
    </Context.Provider>
  );
}
