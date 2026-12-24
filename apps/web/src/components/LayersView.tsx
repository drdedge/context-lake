import { useEffect, useMemo, useState } from "react";
import { ChevronDown, ChevronRight, Copy } from "lucide-react";
import { api, ApiError } from "../api/client";
import { normalizeUnits, orderSections, sectionKindLabel } from "../utils/layers";
import type { AuthContextState, LayersMeDTO } from "../types/api";

interface LayersViewProps {
  auth: AuthContextState;
  dataEpoch: number;
}

export function LayersView({ auth, dataEpoch }: LayersViewProps) {
  const [layers, setLayers] = useState<LayersMeDTO | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [claudeMd, setClaudeMd] = useState<string | null>(null);
  const [mdError, setMdError] = useState<string | null>(null);
  const [mdOpen, setMdOpen] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    api
      .getLayersMe(auth)
      .then((res) => {
        if (cancelled) return;
        setLayers(res);
        setError(null);
      })
      .catch((err) => {
        if (cancelled) return;
        setLayers(null);
        setError(err instanceof ApiError ? err.message : "Could not load the rules");
      })
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [auth, dataEpoch]);

  useEffect(() => {
    if (!mdOpen || claudeMd !== null) return;
    api
      .getLayersClaudeMd(auth)
      .then((t) => {
        setClaudeMd(t);
        setMdError(null);
      })
      .catch((err) => setMdError(err instanceof ApiError ? err.message : "Could not load CLAUDE.md"));
  }, [mdOpen, claudeMd, auth]);

  useEffect(() => {
    setClaudeMd(null);
  }, [auth, layers?.etag]);

  const units = useMemo(() => normalizeUnits(layers?.units), [layers]);
  const sections = useMemo(() => orderSections(layers?.sections ?? []), [layers]);

  const copy = async () => {
    if (claudeMd == null) return;
    try {
      await navigator.clipboard.writeText(claudeMd);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div data-testid="layers-view" className="flex h-full min-h-0 w-full overflow-hidden bg-obsidian-canvas">
      <section className="flex min-w-0 flex-1 flex-col overflow-y-auto p-6">
        <div className="mx-auto w-full max-w-4xl space-y-4">
          <div className="pb-2">
            <h2 className="text-[26px] font-semibold tracking-tight text-ink-strong">Rules your assistant follows</h2>
            <p className="mt-1 text-sm text-ink-secondary">
              They are read at the start of every session. The most specific level wins, except for rules that
              always apply.
            </p>
          </div>
          {!loading && !error && units.length === 0 && (
            <div data-testid="layers-empty" className="rounded-md border border-line/[0.12] p-3 text-[13px] text-ink-secondary">
              You are not in any team yet. Rules follow your firm, business unit and team, so ask an administrator to add you.
            </div>
          )}

          {error && (
            <div role="alert" className="rounded-md border border-diag-conflict/40 bg-tint-conflict px-3 py-2 text-xs text-diag-conflict-soft">
              {error}
            </div>
          )}

          {sections.map((s) => (
            <div
              key={`${s.scope_type}:${s.scope_id}`}
              data-testid={`layer-section-${s.scope_type}-${s.scope_id}`}
              className="rounded-lg border border-line/[0.08] bg-obsidian-surface"
            >
              <div className="flex items-center justify-between border-b border-line/[0.08] px-4 py-2">
                <span className="text-sm font-medium text-ink-strong">{s.scope_type === "user" ? "You" : s.name}</span>
                <span className="text-xs text-ink-secondary">
                  {s.scope_type === "user" ? "Private to you" : sectionKindLabel(s.scope_type)}
                </span>
              </div>
              {s.directives.length === 0 ? (
                <div className="px-4 py-3 text-xs text-ink-muted">No rules at this level.</div>
              ) : (
                <ul className="divide-y divide-line/[0.06]">
                  {s.directives.map((d) => (
                    <li key={d.claim_id} className="flex items-start gap-3 px-4 py-2.5">
                      <div className="min-w-0 flex-1">
                        <div className="text-[13px] leading-snug text-ink-primary">{d.text}</div>
                      </div>
                      {d.mandatory && (
                        <span className="tag tag-warn">
                          Always applies
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ))}

          {!loading && !error && sections.length === 0 && units.length > 0 && (
            <div className="text-xs text-ink-muted">No rules apply to you yet.</div>
          )}

          {/* CLAUDE.md preview */}
          <div className="rounded-lg border border-line/[0.08] bg-obsidian-surface">
            <button
              type="button"
              aria-expanded={mdOpen}
              onClick={() => setMdOpen((v) => !v)}
              className="flex w-full items-center gap-2 px-4 py-2 text-left text-sm font-medium text-ink-strong"
            >
              {mdOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
              See exactly what your assistant reads
            </button>
            {mdOpen && (
              <div className="border-t border-line/[0.08] p-3">
                {mdError ? (
                  <div role="alert" className="text-xs text-diag-conflict-soft">{mdError}</div>
                ) : (
                  <>
                    <div className="mb-2 flex justify-end">
                      <button
                        type="button"
                        data-testid="claude-md-copy"
                        disabled={claudeMd == null}
                        onClick={() => void copy()}
                        className="flex h-7 items-center gap-1 rounded border border-line/[0.12] bg-obsidian-elevated px-2.5 text-xs font-medium text-ink-strong hover:bg-obsidian-hover disabled:opacity-40"
                      >
                        <Copy className="h-3 w-3" />
                        {copied ? "Copied" : "Copy"}
                      </button>
                    </div>
                    <pre
                      data-testid="claude-md-preview"
                      className="max-h-96 overflow-auto whitespace-pre-wrap rounded border border-line/[0.08] bg-obsidian-canvas p-3 font-mono text-xs leading-relaxed text-ink-soft"
                    >
                      {claudeMd ?? "Loading…"}
                    </pre>
                  </>
                )}
              </div>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
