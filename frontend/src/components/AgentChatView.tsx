import { FormEvent, KeyboardEvent, useEffect, useRef, useState } from "react";
import { apiFetch, UnauthorizedError } from "../api";
import { ChatMessage, DOMAIN_SHORT, DomainKey, ModelInfo, ResearchSource } from "../types";
import BrandMark from "./BrandMark";
import ModelPicker from "./ModelPicker";

type Props = {
  conversationId: number | null;
  messages: ChatMessage[];
  models: ModelInfo[];
  selectedModel: string;
  onSelectModel: (modelId: string) => void;
  onMessagesChange: (next: ChatMessage[]) => void;
  onConversationCreated: (id: number, title: string, model: string) => void;
  onBriefsSaved: () => void;
  onUnauthorized: () => void;
  incomingPrompt?: { query: string; domain: DomainKey } | null;
  onIncomingPromptHandled?: () => void;
};

const SUGGESTIONS: { label: string; query: string; domain: DomainKey }[] = [
  {
    label: "Latest AI models",
    query: "What are the latest open-weight and frontier AI model releases and benchmarks?",
    domain: "ai",
  },
  {
    label: "Cyber breaches & CVEs",
    query: "Summarize recent major cybersecurity breaches, ransomware attacks, and critical CVEs.",
    domain: "cybersecurity",
  },
  {
    label: "Ethiopia tech & business",
    query: "What is happening in Ethiopia's tech, fintech, telecom, and startup ecosystem?",
    domain: "ethiopia_business",
  },
  {
    label: "Career mentor",
    query: "What AI and cybersecurity skills create the highest impact in Ethiopia right now?",
    domain: "ethiopia_business",
  },
];

function getGreeting(): string {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

function parseSseBlock(block: string): { event: string; data: string } | null {
  let event = "message";
  const dataLines: string[] = [];
  for (const rawLine of block.split("\n")) {
    const line = rawLine.trimEnd();
    if (!line || line.startsWith(":")) continue;
    if (line.startsWith("event:")) {
      event = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trim());
    }
  }
  if (dataLines.length === 0) return null;
  return { event, data: dataLines.join("\n") };
}

export default function AgentChatView({
  conversationId,
  messages,
  models,
  selectedModel,
  onSelectModel,
  onMessagesChange,
  onConversationCreated,
  onBriefsSaved,
  onUnauthorized,
  incomingPrompt,
  onIncomingPromptHandled,
}: Props) {
  const [query, setQuery] = useState("");
  const [domainFocus, setDomainFocus] = useState<DomainKey>("all");
  const [saveBriefs, setSaveBriefs] = useState(true);
  const [loading, setLoading] = useState(false);
  const [statusText, setStatusText] = useState("");
  const [copiedId, setCopiedId] = useState<string | number | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, loading, statusText]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [query]);

  async function sendQuery(text: string, focus: DomainKey = domainFocus) {
    const trimmed = text.trim();
    if (trimmed.length < 2 || loading) return;

    const tempUser: ChatMessage = {
      id: `u-${Date.now()}`,
      role: "user",
      content: trimmed,
    };
    const streamId = `a-${Date.now()}`;
    const baseMessages = [...messages, tempUser];
    let streamedContent = "";
    let previewSources: ResearchSource[] = [];
    let convNotified = false;

    const updateAssistant = (patch: Partial<ChatMessage>) => {
      const assistantMsg: ChatMessage = {
        id: streamId,
        role: "assistant",
        content: streamedContent,
        ...patch,
      };
      onMessagesChange([...baseMessages, assistantMsg]);
    };

    onMessagesChange(baseMessages);
    setQuery("");
    setLoading(true);
    setStatusText("Searching live web and your briefs…");

    try {
      const res = await apiFetch("/api/agent/research/stream", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "text/event-stream",
        },
        body: JSON.stringify({
          query: trimmed,
          domain_focus: focus,
          save_briefs: saveBriefs,
          conversation_id: conversationId,
          model: selectedModel || undefined,
        }),
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `HTTP ${res.status}`);
      }

      if (!res.body) {
        throw new Error("Streaming is not supported in this browser.");
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        let sepIndex: number;
        while ((sepIndex = buffer.indexOf("\n\n")) !== -1) {
          const rawBlock = buffer.slice(0, sepIndex);
          buffer = buffer.slice(sepIndex + 2);
          const parsed = parseSseBlock(rawBlock);
          if (!parsed) continue;

          let payload: Record<string, any> = {};
          try {
            payload = JSON.parse(parsed.data);
          } catch {
            continue;
          }

          if (parsed.event === "status") {
            setStatusText(payload.message || "Working…");
          } else if (parsed.event === "sources") {
            previewSources = payload.sources || [];
            if (!convNotified && conversationId === null && payload.conversation_id) {
              convNotified = true;
              onConversationCreated(
                payload.conversation_id,
                payload.conversation_title || trimmed,
                payload.model_used || selectedModel
              );
            }
          } else if (parsed.event === "token") {
            setStatusText("");
            streamedContent += payload.text || "";
            updateAssistant({
              content: streamedContent,
              research:
                previewSources.length > 0
                  ? {
                      conversation_id: conversationId || 0,
                      conversation_title: trimmed,
                      query: trimmed,
                      saved_briefs: 0,
                      answer: streamedContent,
                      key_takeaways: [],
                      recommended_next_steps: [],
                      sources: previewSources,
                    }
                  : null,
            });
          } else if (parsed.event === "done") {
            setStatusText("");
            if (!convNotified && conversationId === null && payload.conversation_id) {
              convNotified = true;
              onConversationCreated(
                payload.conversation_id,
                payload.conversation_title || trimmed,
                payload.model_used || selectedModel
              );
            }
            streamedContent = payload.answer || streamedContent;
            updateAssistant({
              content: streamedContent,
              research: payload as any,
            });
            if (payload.saved_briefs > 0) {
              onBriefsSaved();
            }
          } else if (parsed.event === "error") {
            throw new Error(payload.detail || "Something went wrong while researching.");
          }
        }
      }
    } catch (err) {
      if (err instanceof UnauthorizedError) {
        onUnauthorized();
        return;
      }
      updateAssistant({
        content: "",
        research: null,
        error: err instanceof Error ? err.message : "Something went wrong while researching.",
      });
    } finally {
      setLoading(false);
      setStatusText("");
    }
  }

  useEffect(() => {
    if (incomingPrompt) {
      setDomainFocus(incomingPrompt.domain);
      sendQuery(incomingPrompt.query, incomingPrompt.domain);
      onIncomingPromptHandled?.();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [incomingPrompt]);

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    sendQuery(query, domainFocus);
  }

  function handleKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendQuery(query, domainFocus);
    }
  }

  async function handleCopy(msg: ChatMessage) {
    try {
      await navigator.clipboard.writeText(msg.content);
      setCopiedId(msg.id);
      setTimeout(() => setCopiedId(null), 1600);
    } catch {
      // ignore clipboard errors
    }
  }

  const composer = (
    <form
      onSubmit={handleSubmit}
      className="w-full max-w-3xl mx-auto rounded-3xl border shadow-sm transition focus-within:shadow-md"
      style={{
        backgroundColor: "var(--bg-card)",
        borderColor: "var(--border-strong)",
      }}
    >
      <textarea
        ref={textareaRef}
        rows={messages.length === 0 ? 2 : 1}
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        onKeyDown={handleKeyDown}
        placeholder={
          messages.length === 0
            ? "How can I help you research today?"
            : "Ask a follow-up question…"
        }
        className="w-full resize-none bg-transparent px-5 pt-4 pb-2 text-[15px] leading-relaxed focus:outline-none placeholder:opacity-60"
        style={{ color: "var(--ink)" }}
      />

      <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 pb-3 pt-1">
        <div className="flex items-center gap-2">
          <select
            value={domainFocus}
            onChange={(e) => setDomainFocus(e.target.value as DomainKey)}
            className="rounded-lg border px-2.5 py-1 text-xs font-medium focus:outline-none cursor-pointer"
            style={{
              backgroundColor: "var(--bg-soft)",
              borderColor: "var(--border)",
              color: "var(--ink-secondary)",
            }}
            aria-label="Topic focus"
          >
            {(Object.keys(DOMAIN_SHORT) as DomainKey[]).map((key) => (
              <option key={key} value={key}>
                {DOMAIN_SHORT[key]}
              </option>
            ))}
          </select>

          <label
            className="flex items-center gap-1.5 text-xs cursor-pointer select-none px-1"
            style={{ color: "var(--ink-muted)" }}
          >
            <input
              type="checkbox"
              checked={saveBriefs}
              onChange={(e) => setSaveBriefs(e.target.checked)}
              className="accent-[var(--accent)]"
            />
            Save to feed
          </label>
        </div>

        <div className="flex items-center gap-2">
          <ModelPicker
            models={models}
            selectedModel={selectedModel}
            onSelect={onSelectModel}
            direction={messages.length === 0 ? "down" : "up"}
          />
          <button
            type="submit"
            disabled={loading || query.trim().length < 2}
            className="h-8 w-8 rounded-full flex items-center justify-center transition disabled:opacity-35 cursor-pointer disabled:cursor-default"
            style={{
              backgroundColor: "var(--accent)",
              color: "var(--accent-ink)",
            }}
            title="Send message"
            aria-label="Send message"
          >
            {loading ? (
              <span className="h-3 w-3 rounded-full border-2 border-current border-t-transparent animate-spin" />
            ) : (
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
                <path
                  d="M8 13V3M8 3L4 7M8 3L12 7"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            )}
          </button>
        </div>
      </div>
    </form>
  );

  // Calm centered home screen like Claude
  if (messages.length === 0) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center px-4 pb-12">
        <div className="w-full max-w-3xl flex flex-col items-center">
          <div className="flex items-center gap-3 mb-7 text-center">
            <BrandMark size={30} />
            <h1
              className="font-serif-display text-3xl sm:text-4xl font-normal tracking-tight"
              style={{ color: "var(--ink)" }}
            >
              {getGreeting()}, what shall we explore?
            </h1>
          </div>

          {composer}

          <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
            {SUGGESTIONS.map((item) => (
              <button
                key={item.label}
                type="button"
                onClick={() => {
                  setDomainFocus(item.domain);
                  sendQuery(item.query, item.domain);
                }}
                className="rounded-full border px-3.5 py-1.5 text-xs font-medium transition cursor-pointer hover:shadow-xs"
                style={{
                  backgroundColor: "var(--bg-card)",
                  borderColor: "var(--border)",
                  color: "var(--ink-secondary)",
                }}
              >
                {item.label}
              </button>
            ))}
          </div>

          <p className="mt-8 text-xs text-center" style={{ color: "var(--ink-muted)" }}>
            Searches live web news &amp; your saved briefs on AI, cybersecurity, and Ethiopia.
          </p>
        </div>
      </div>
    );
  }

  // Reading-width conversation view like Claude
  return (
    <div className="flex-1 flex flex-col min-h-0">
      <div className="flex-1 overflow-y-auto px-4 pt-6 pb-8">
        <div className="max-w-3xl mx-auto space-y-8">
          {messages.map((msg, i) =>
            msg.role === "user" ? (
              <div key={msg.id} className="flex justify-end">
                <div
                  className="max-w-[82%] rounded-2xl px-4 py-3 text-[15px] leading-relaxed"
                  style={{
                    backgroundColor: "var(--bg-soft)",
                    color: "var(--ink)",
                  }}
                >
                  {msg.content}
                </div>
              </div>
            ) : (
              <div key={msg.id} className="flex gap-3.5 items-start group">
                <div className="pt-1 shrink-0">
                  <BrandMark size={20} />
                </div>

                <div className="flex-1 min-w-0 space-y-4">
                  {msg.error ? (
                    <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-600">
                      {msg.error}
                    </div>
                  ) : (
                    <>
                      <div
                        className="text-[15px] leading-[1.7] whitespace-pre-line"
                        style={{ color: "var(--ink)" }}
                      >
                        {msg.content}
                        {loading && i === messages.length - 1 && (
                          <span
                            className="inline-block w-1.5 h-4 ml-0.5 align-middle animate-pulse"
                            style={{ backgroundColor: "var(--accent)" }}
                          />
                        )}
                      </div>

                      {msg.research && (
                        <div className="space-y-4 pt-1">
                          {(msg.research.key_takeaways?.length > 0 ||
                            msg.research.recommended_next_steps?.length > 0) && (
                            <div
                              className="grid gap-4 sm:grid-cols-2 rounded-2xl border p-4"
                              style={{
                                backgroundColor: "var(--bg-card)",
                                borderColor: "var(--border)",
                              }}
                            >
                              {msg.research.key_takeaways?.length > 0 && (
                                <div>
                                  <h4
                                    className="text-xs font-semibold mb-2"
                                    style={{ color: "var(--ink)" }}
                                  >
                                    Key takeaways
                                  </h4>
                                  <ul
                                    className="space-y-1.5 text-[13px] leading-relaxed list-disc list-inside"
                                    style={{ color: "var(--ink-secondary)" }}
                                  >
                                    {msg.research.key_takeaways.map((t, idx) => (
                                      <li key={idx}>{t}</li>
                                    ))}
                                  </ul>
                                </div>
                              )}
                              {msg.research.recommended_next_steps?.length > 0 && (
                                <div>
                                  <h4
                                    className="text-xs font-semibold mb-2"
                                    style={{ color: "var(--accent)" }}
                                  >
                                    What to explore next
                                  </h4>
                                  <ul
                                    className="space-y-1.5 text-[13px] leading-relaxed list-disc list-inside"
                                    style={{ color: "var(--ink-secondary)" }}
                                  >
                                    {msg.research.recommended_next_steps.map((s, idx) => (
                                      <li key={idx}>{s}</li>
                                    ))}
                                  </ul>
                                </div>
                              )}
                            </div>
                          )}

                          {msg.research.sources?.length > 0 && (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span
                                className="text-[11px] font-medium mr-1"
                                style={{ color: "var(--ink-muted)" }}
                              >
                                Sources:
                              </span>
                              {msg.research.sources.slice(0, 6).map((src, idx) => (
                                <a
                                  key={idx}
                                  href={src.url}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="rounded-full border px-2.5 py-0.5 text-[11px] transition truncate max-w-[200px] hover:underline"
                                  style={{
                                    backgroundColor: "var(--bg-card)",
                                    borderColor: "var(--border)",
                                    color: "var(--ink-secondary)",
                                  }}
                                  title={src.title}
                                >
                                  {src.source}
                                </a>
                              ))}
                            </div>
                          )}

                          <div
                            className="flex flex-wrap items-center gap-3 text-xs"
                            style={{ color: "var(--ink-muted)" }}
                          >
                            <button
                              type="button"
                              onClick={() => handleCopy(msg)}
                              className="transition hover:underline cursor-pointer"
                            >
                              {copiedId === msg.id ? "Copied" : "Copy"}
                            </button>
                            {msg.research.model_label && (
                              <span>· {msg.research.model_label}</span>
                            )}
                            {msg.research.saved_briefs > 0 && (
                              <span style={{ color: "var(--accent)" }}>
                                +{msg.research.saved_briefs} saved to feed
                              </span>
                            )}
                          </div>

                          {msg.research.follow_up_questions &&
                            msg.research.follow_up_questions.length > 0 && (
                              <div className="flex flex-wrap gap-2 pt-1">
                                {msg.research.follow_up_questions.map((fq, idx) => (
                                  <button
                                    key={idx}
                                    type="button"
                                    disabled={loading}
                                    onClick={() => sendQuery(fq, domainFocus)}
                                    className="rounded-full border px-3 py-1 text-xs transition cursor-pointer disabled:opacity-50"
                                    style={{
                                      backgroundColor: "transparent",
                                      borderColor: "var(--border-strong)",
                                      color: "var(--ink-secondary)",
                                    }}
                                  >
                                    {fq}
                                  </button>
                                ))}
                              </div>
                            )}
                        </div>
                      )}
                    </>
                  )}
                </div>
              </div>
            )
          )}

          {loading && statusText && (
            <div className="flex gap-3.5 items-center">
              <BrandMark size={20} className="animate-pulse" />
              <span className="text-sm" style={{ color: "var(--ink-muted)" }}>
                {statusText}
              </span>
            </div>
          )}

          <div ref={bottomRef} />
        </div>
      </div>

      <div className="px-4 pb-5 pt-2">
        {composer}
        <p className="text-[11px] text-center mt-2" style={{ color: "var(--ink-muted)" }}>
          Enter to send · Shift+Enter for new line
        </p>
      </div>
    </div>
  );
}
