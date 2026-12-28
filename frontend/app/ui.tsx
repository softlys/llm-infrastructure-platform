import { useEffect, useRef, useState, createContext, useContext } from "react";
import {
  Check,
  Copy,
  X,
  Inbox,
  ChevronLeft,
  ChevronRight,
  LoaderCircle,
} from "lucide-react";
import { api, type User } from "./api";

export const Context = createContext<{
  user: User;
  refresh: () => void;
  version: number;
  go: (page: string) => void;
  notify: (message: string) => void;
}>(null!);
export function useData<T>(
  path: string,
  interval = 0,
): { data?: T; error?: string } {
  const { version } = useContext(Context);
  const [result, set] = useState<{ path: string; data?: T; error?: string }>();
  useEffect(() => {
    let current = true,
      timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const data = await api<T>(path);
        if (current) set({ path, data });
      } catch (e) {
        if (current) set({ path, error: (e as Error).message });
      }
      if (current && interval) timer = setTimeout(load, interval);
    }
    if (path) void load();
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [path, version, interval]);
  return result?.path === path ? result : {};
}
export function Pending({ error }: { error?: string }) {
  return error ? (
    <p className="notice" role="alert">
      {error}
    </p>
  ) : (
    <div className="loading">
      <LoaderCircle className="animate-spin" size={18} /> Loading
    </div>
  );
}
export function Empty({ children }: { children: React.ReactNode }) {
  return (
    <div className="empty">
      <Inbox size={24} />
      {children}
    </div>
  );
}
export function Status({ value }: { value: string }) {
  return (
    <span className={"status " + value.toLowerCase()}>
      <i />
      {value}
    </span>
  );
}
export function Modal({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog ref={ref} aria-label={title} onCancel={close}>
      <header>
        <h2>{title}</h2>
        <button className="icon" aria-label="Close dialog" onClick={close}>
          <X size={17} />
        </button>
      </header>
      {children}
    </dialog>
  );
}
export function CopyButton({ text }: { text: string }) {
  const [state, set] = useState("");
  return (
    <button
      className="icon"
      type="button"
      aria-label="Copy to clipboard"
      title="Copy"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          set("Copied");
        } catch {
          set("Copy manually");
        }
        setTimeout(() => set(""), 2500);
      }}
    >
      {state === "Copied" ? <Check size={16} /> : <Copy size={16} />}
      {state}
    </button>
  );
}
export function Pager({
  page,
  total,
  set,
  size = 20,
}: {
  page: number;
  total: number;
  set: (p: number) => void;
  size?: number;
}) {
  return (
    <footer>
      <span>{total.toLocaleString("en-US")} results</span>
      <div className="actions">
        <button
          aria-label="Previous page"
          disabled={page <= 1}
          onClick={() => set(page - 1)}
        >
          <ChevronLeft size={15} />
        </button>
        {page} / {Math.max(1, Math.ceil(total / size))}
        <button
          aria-label="Next page"
          disabled={page * size >= total}
          onClick={() => set(page + 1)}
        >
          <ChevronRight size={15} />
        </button>
      </div>
    </footer>
  );
}
export function Form({
  children,
  submit,
  label,
}: {
  children: React.ReactNode;
  submit: (form: FormData) => Promise<void>;
  label: string;
}) {
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  return (
    <form
      className="form"
      onSubmit={async (e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        setBusy(true);
        setError("");
        try {
          await submit(f);
        } catch (err) {
          setError((err as Error).message);
        } finally {
          setBusy(false);
        }
      }}
    >
      {children}
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      <button disabled={busy} className="primary">
        {busy && <LoaderCircle className="animate-spin" size={15} />}
        {label}
      </button>
    </form>
  );
}
