import { useEffect, useRef, useState } from "react";
import { ArrowUp, Square, AudioLines, RotateCcw } from "lucide-react";
import { type Model, request, deltas, number } from "./api";
import { useData, CopyButton, Pending, Empty } from "./ui";

const now = () => performance.now();
type Turn = { role: "user" | "assistant"; content: string };
export function Playground() {
  const { data, error } = useData<Model[]>("registry");
  const [choice, choose] = useState(""),
    [turns, set] = useState<Turn[]>([]),
    [prompt, write] = useState(""),
    [stream, toggle] = useState(true),
    [busy, run] = useState(false),
    [warning, warn] = useState(""),
    [summary, stats] = useState(""),
    [tokens, limit] = useState(128),
    [temperature, temp] = useState("");
  const stop = useRef<AbortController | null>(null);
  useEffect(() => () => stop.current?.abort(), []);
  const models = data?.filter((m) => m.active) || [];
  const model = models.find((m) => m.name === choice) ?? models[0];
  const streaming = stream && model?.capabilities.streaming;
  function reset() {
    set([]);
    warn("");
    stats("");
  }
  async function send() {
    if (busy || !model || !prompt.trim()) return;
    const control = new AbortController();
    stop.current = control;
    const start = now();
    const messages: Turn[] = [
      ...turns,
      { role: "user", content: prompt.trim() },
    ];
    set(messages);
    write("");
    run(true);
    warn("");
    stats("");
    let content = "",
      usage: number | undefined;
    try {
      const response = await request(
        "chat/completions",
        "POST",
        {
          model: model.name,
          messages,
          stream: streaming,
          ...(streaming && model.capabilities.usage
            ? { stream_options: { include_usage: true } }
            : {}),
          max_tokens: tokens,
          ...(temperature && model.capabilities.temperature
            ? { temperature: Number(temperature) }
            : {}),
        },
        control.signal,
      );
      if (streaming && response.body) {
        for await (const part of deltas(response.body)) {
          content += part.text;
          usage = part.tokens ?? usage;
          set([...messages, { role: "assistant", content }]);
        }
      } else {
        const result = await response.json();
        content = result.choices[0].message.content;
        usage = result.usage?.total_tokens;
        set([...messages, { role: "assistant", content }]);
      }
      stats(
        [
          usage !== undefined ? usage + " tokens" : "",
          number(now() - start, 1) + " ms",
          streaming ? "Streamed" : "Standard",
        ]
          .filter(Boolean)
          .join(" · "),
      );
    } catch (e) {
      if (!content) {
        set(turns);
        write(prompt);
      }
      warn(
        control.signal.aborted ? "Generation stopped." : (e as Error).message,
      );
    } finally {
      run(false);
    }
  }
  return (
    <>
      <header className="heading">
        <div>
          <h1>Playground</h1>
          <p>Send chat completions through a registered model.</p>
        </div>
        <button disabled={busy} onClick={reset}>
          <RotateCcw size={14} /> Clear chat
        </button>
      </header>
      {!data ? (
        <Pending error={error} />
      ) : !model ? (
        <Empty>Activate a model to start a conversation.</Empty>
      ) : (
        <div className="lab">
          <div className="card conversation">
            <header>
              <h2>
                <AudioLines size={17} />
                {model.name}
              </h2>
              <span className="legend">{summary}</span>
            </header>
            <div className="transcript" aria-live="polite">
              {!turns.length ? (
                <Empty>Send a message to test this route</Empty>
              ) : (
                turns.map((t, i) => (
                  <div className="turn" key={i}>
                    <header>
                      <h3>{t.role === "user" ? "You" : model.name}</h3>
                      <CopyButton text={t.content} />
                    </header>
                    {t.content}
                  </div>
                ))
              )}
              {busy && <p>Generating…</p>}
              {warning && (
                <p className="notice" role="alert">
                  {warning}
                </p>
              )}
            </div>
            <div className="composer">
              <textarea
                placeholder="Message the model"
                aria-label="Message"
                value={prompt}
                onChange={(e) => write(e.target.value)}
                onKeyDown={(e) => {
                  if (
                    e.key === "Enter" &&
                    !e.shiftKey &&
                    !e.nativeEvent.isComposing
                  ) {
                    e.preventDefault();
                    void send();
                  }
                }}
              />
              {busy ? (
                <button aria-label="Stop" onClick={() => stop.current?.abort()}>
                  <Square size={17} />
                </button>
              ) : (
                <button
                  className="primary"
                  aria-label="Send message"
                  disabled={!prompt.trim()}
                  onClick={send}
                >
                  <ArrowUp size={18} />
                </button>
              )}
            </div>
          </div>
          <article className="card">
            <header>
              <h2>Parameters</h2>
            </header>
            <fieldset className="form" disabled={busy}>
              <label>
                Model
                <select
                  value={model.name}
                  onChange={(e) => {
                    choose(e.target.value);
                    reset();
                  }}
                >
                  {models.map((m) => (
                    <option key={m.id}>{m.name}</option>
                  ))}
                </select>
              </label>
              <label>
                Max output tokens
                <input
                  value={tokens}
                  min={1}
                  max={model.context_length}
                  type="number"
                  onChange={(e) => limit(+e.target.value)}
                />
              </label>
              <label>
                Temperature
                <input
                  type="number"
                  min={0}
                  max={2}
                  step={0.1}
                  disabled={!model.capabilities.temperature}
                  placeholder="Backend default"
                  value={temperature}
                  onChange={(e) => temp(e.target.value)}
                />
              </label>
              <label className="check">
                <input
                  type="checkbox"
                  disabled={!model.capabilities.streaming}
                  checked={streaming}
                  onChange={(e) => toggle(e.target.checked)}
                />{" "}
                Stream output
              </label>
              <p>Context · {number(model.context_length)} tokens</p>
              {model.source_kind === "builtin" && (
                <p className="hint">
                  CPU baseline · A small word model trained on the bundled
                  corpus. Use it to test the gateway and streaming.
                </p>
              )}
            </fieldset>
          </article>
        </div>
      )}
    </>
  );
}
