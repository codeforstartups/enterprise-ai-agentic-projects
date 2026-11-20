"use client";

import { useRef, useState, type FormEvent } from "react";
import { readEventStream, type Citation, type AguiEvent } from "@/lib/agui";
import { PERSONAS, DEFAULT_PERSONA, type Persona } from "@/lib/personas";
import Citations from "./Citations";

type Trace = { candidates: number; search_type: string; reranked: boolean; department: string };

type Msg = {
  role: "user" | "assistant";
  content: string;
  citations?: Citation[];
  trace?: Trace;
  streaming?: boolean;
};

// Render answer text with [n] markers turned into citation chips.
function renderContent(text: string) {
  return text.split(/(\[\d+\])/g).map((part, i) => {
    const m = part.match(/^\[(\d+)\]$/);
    return m ? (
      <span className="cite-ref" key={i}>
        {m[1]}
      </span>
    ) : (
      <span key={i}>{part}</span>
    );
  });
}

export default function Chat() {
  const [persona, setPersona] = useState<Persona>(DEFAULT_PERSONA);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  const scrollDown = () =>
    requestAnimationFrame(() => {
      scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
    });

  async function ask(question: string) {
    if (!question.trim() || busy) return;
    setBusy(true);
    setInput("");

    const history: Msg[] = [...messages, { role: "user", content: question }];
    const assistantIdx = history.length;
    setMessages([...history, { role: "assistant", content: "", streaming: true }]);
    scrollDown();

    const patch = (fn: (m: Msg) => Msg) =>
      setMessages((prev) => prev.map((m, i) => (i === assistantIdx ? fn(m) : m)));

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          messages: history.map((m) => ({ role: m.role, content: m.content })),
          context: { tenant_id: "icici", department: persona.department, roles: persona.roles },
        }),
      });

      await readEventStream(res, (e: AguiEvent) => {
        if (e.type === "TEXT_MESSAGE_CONTENT") {
          patch((m) => ({ ...m, content: m.content + e.delta }));
          scrollDown();
        } else if (e.type === "CUSTOM" && e.name === "retrieval") {
          patch((m) => ({ ...m, trace: e.value as Trace }));
        } else if (e.type === "CUSTOM" && e.name === "citations") {
          patch((m) => ({ ...m, citations: e.value as Citation[] }));
        } else if (e.type === "RUN_FINISHED") {
          patch((m) => ({ ...m, streaming: false }));
        } else if (e.type === "RUN_ERROR") {
          patch((m) => ({ ...m, content: m.content || `Error: ${e.message}`, streaming: false }));
        }
      });
    } catch (err) {
      patch((m) => ({ ...m, content: `Request failed: ${String(err)}`, streaming: false }));
    } finally {
      patch((m) => ({ ...m, streaming: false }));
      setBusy(false);
      scrollDown();
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    ask(input);
  }

  return (
    <div className="main">
      <aside className="sidebar">
        <h2>Ask as</h2>
        {PERSONAS.map((p) => (
          <button
            key={p.id}
            className={`persona ${p.id === persona.id ? "active" : ""}`}
            onClick={() => setPersona(p)}
            type="button"
          >
            <div className="name">{p.label}</div>
            <div className="blurb">{p.blurb}</div>
          </button>
        ))}
      </aside>

      <section className="chat">
        <div className="messages" ref={scrollRef}>
          {messages.length === 0 ? (
            <div className="empty">
              <h3>Ask a question about ICICI policies</h3>
              <p>
                Answers are grounded in your uploaded documents and scoped to the{" "}
                <strong>{persona.label}</strong> view. Every claim is cited.
              </p>
              <div className="samples">
                {persona.samples.map((s) => (
                  <button key={s} className="sample" onClick={() => ask(s)} type="button">
                    {s}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((m, i) => (
              <div className={`msg ${m.role}`} key={i}>
                <div className="avatar">{m.role === "user" ? "You" : "R"}</div>
                <div className="body">
                  <div className="role">{m.role === "user" ? "You" : "Assistant"}</div>
                  {m.trace && (
                    <div className="trace">
                      <span className="chip">dept: {m.trace.department}</span>
                      <span className="chip">{m.trace.search_type}</span>
                      {m.trace.reranked && <span className="chip">reranked</span>}
                      <span className="chip">{m.trace.candidates} candidates</span>
                    </div>
                  )}
                  <div className="content">
                    {renderContent(m.content)}
                    {m.streaming && <span className="cursor" />}
                  </div>
                  {m.citations && <Citations items={m.citations} />}
                </div>
              </div>
            ))
          )}
        </div>

        <div className="composer">
          <form onSubmit={onSubmit}>
            <textarea
              rows={1}
              placeholder={`Ask as ${persona.label}…`}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  ask(input);
                }
              }}
            />
            <button className="send" type="submit" disabled={busy || !input.trim()}>
              {busy ? "…" : "Send"}
            </button>
          </form>
          <div className="hint">
            Enter to send · Shift+Enter for a new line · retrieval is filtered to your department
          </div>
        </div>
      </section>
    </div>
  );
}
