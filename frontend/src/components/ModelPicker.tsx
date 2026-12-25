import { useEffect, useMemo, useRef, useState } from "react";
import { ModelInfo } from "../types";

type Props = {
  models: ModelInfo[];
  selectedModel: string;
  onSelect: (modelId: string) => void;
  direction?: "up" | "down";
};

const PROVIDER_ORDER = ["gemini", "openai", "deepseek", "anthropic"];
const PROVIDER_LABELS: Record<string, string> = {
  gemini: "Google Gemini",
  openai: "OpenAI ChatGPT",
  deepseek: "DeepSeek",
  anthropic: "Anthropic Claude",
};

export default function ModelPicker({
  models,
  selectedModel,
  onSelect,
  direction = "up",
}: Props) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);

  const active =
    models.find((m) => m.id === selectedModel) ||
    models.find((m) => m.is_default) ||
    models[0];

  const grouped = useMemo(() => {
    const map = new Map<string, ModelInfo[]>();
    for (const m of models) {
      const list = map.get(m.provider) ?? [];
      list.push(m);
      map.set(m.provider, list);
    }
    const keys = Array.from(map.keys()).sort((a, b) => {
      const ia = PROVIDER_ORDER.indexOf(a);
      const ib = PROVIDER_ORDER.indexOf(b);
      return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
    });
    return keys.map((key) => ({
      provider: key,
      label: PROVIDER_LABELS[key] || key,
      items: map.get(key) ?? [],
    }));
  }, [models]);

  useEffect(() => {
    if (!open) return;
    function handleOutside(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    function handleEscape(e: KeyboardEvent) {
      if (e.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", handleOutside);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [open]);

  if (!active) return null;

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-medium transition cursor-pointer hover:opacity-85"
        style={{
          color: "var(--ink-secondary)",
          backgroundColor: open ? "var(--bg-soft)" : "transparent",
        }}
        title={`Model: ${active.name}`}
        aria-haspopup="listbox"
        aria-expanded={open}
      >
        <span>{active.short_label}</span>
        <svg
          width="12"
          height="12"
          viewBox="0 0 12 12"
          fill="none"
          className={`transition-transform ${open ? "rotate-180" : ""}`}
        >
          <path
            d="M3 4.5L6 7.5L9 4.5"
            stroke="currentColor"
            strokeWidth="1.4"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </button>

      {open && (
        <div
          role="listbox"
          className={`absolute right-0 z-50 w-80 rounded-2xl border p-1.5 shadow-lg ${
            direction === "up" ? "bottom-full mb-2" : "top-full mt-2"
          }`}
          style={{
            backgroundColor: "var(--bg-card)",
            borderColor: "var(--border-strong)",
          }}
        >
          <div className="max-h-[420px] overflow-y-auto space-y-2 p-0.5">
            {grouped.map((group) => (
              <div key={group.provider}>
                <div
                  className="px-2.5 pt-1.5 pb-1 text-[10px] font-semibold uppercase tracking-wider flex items-center justify-between"
                  style={{ color: "var(--ink-muted)" }}
                >
                  <span>{group.label}</span>
                  {group.items.some((i) => !i.configured) && (
                    <span className="normal-case font-normal">
                      {group.items[0]?.env_var}
                    </span>
                  )}
                </div>

                <div className="space-y-0.5">
                  {group.items.map((m) => {
                    const isSelected = m.id === active.id;
                    const disabled = !m.configured;
                    return (
                      <button
                        key={m.id}
                        type="button"
                        role="option"
                        aria-selected={isSelected}
                        disabled={disabled}
                        onClick={() => {
                          onSelect(m.id);
                          setOpen(false);
                        }}
                        className="w-full text-left rounded-xl px-2.5 py-2 transition disabled:opacity-45 cursor-pointer disabled:cursor-not-allowed"
                        style={{
                          backgroundColor: isSelected ? "var(--bg-soft)" : "transparent",
                        }}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-1.5 min-w-0">
                            <span
                              className="text-xs font-semibold truncate"
                              style={{ color: "var(--ink)" }}
                            >
                              {m.name}
                            </span>
                            <span
                              className="rounded px-1.5 py-0.5 text-[10px] font-medium shrink-0"
                              style={{
                                backgroundColor: isSelected
                                  ? "var(--accent-soft)"
                                  : "var(--bg-soft)",
                                color: isSelected ? "var(--accent)" : "var(--ink-muted)",
                              }}
                            >
                              {m.tier}
                            </span>
                            {m.key_source === "byok" && (
                              <span
                                className="rounded px-1.5 py-0.5 text-[10px] font-medium shrink-0"
                                style={{
                                  backgroundColor: "var(--accent-soft)",
                                  color: "var(--accent)",
                                }}
                              >
                                BYOK
                              </span>
                            )}
                          </div>
                          {isSelected && (
                            <span
                              className="text-xs font-bold"
                              style={{ color: "var(--accent)" }}
                            >
                              ✓
                            </span>
                          )}
                        </div>
                        <p
                          className="text-[11px] mt-0.5 leading-snug"
                          style={{ color: "var(--ink-muted)" }}
                        >
                          {m.configured
                            ? m.description
                            : `Add your key in Settings or set ${m.env_var}`}
                        </p>
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
