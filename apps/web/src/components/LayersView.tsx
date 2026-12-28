import { useEffect, useMemo, useState } from "react";
import { ChevronDown, ChevronRight, Copy } from "lucide-react";
import { api, ApiError } from "../api/client";
import { Screen } from "./Screen";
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
    <Screen testId="layers-view" title="Rules" count={sections.reduce((n, l) => n + l.directives.length, 0) || undefined} narrow>
          <p className="mb-4 max-w-3xl text-ink-secondary">
            Your assistant reads these at the start of every session. The most specific level wins, except for rules that always apply.
          </p>
          {!loading && !error && units.length === 0 && (
            <div data-testid="layers-empty" className="notice mb-4">
              You are not in any team yet. Rules follow your firm, business unit and team, so ask an administrator to add you.
            </div>
          )}

          {error && (
            <div role="alert" className="notice notice-bad">
              {error}
            </div>
          )}

          {sections.map((s) => (
            <div
              key={`${s.scope_type}:${s.scope_id}`}
              data-testid={`layer-section-${s.scope_type}-${s.scope_id}`}
              className={s.directives.length > 0 ? "mb-5" : "border-b border-line/[0.06]"}
            >
              <div className={`flex h-8 items-center gap-2 px-3 ${s.directives.length > 0 ? "border-b bg-obsidian-surface" : ""}`}>
                <span className={s.directives.length > 0 ? "font-semibold text-ink-strong" : "w-32 shrink-0 truncate font-medium text-ink-secondary sm:w-44"}>{s.scope_type === "user" ? "You" : s.name}</span>
                <span className="tabular-nums text-ink-secondary">{s.directives.length || "No rules"}</span>
                <span className="ml-auto whitespace-nowrap text-xs text-ink-secondary">
                  {s.scope_type === "user" ? "Private to you" : sectionKindLabel(s.scope_type)}
                </span>
              </div>
              {s.directives.length > 0 && (
                <ul className="divide-y divide-line/[0.06] border-b border-line/[0.06]">
                  {s.directives.map((d) => (
                    <li key={d.claim_id} className="flex items-start gap-4 px-3 py-1.5">
                      <div className="min-w-0 flex-1">
                        <div className="text-ink-primary">{d.text}</div>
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
            <div className="text-ink-secondary">No rules apply to you yet.</div>
          )}

          {/* CLAUDE.md preview */}
          <div className="mt-3">
            <button
              type="button"
              aria-expanded={mdOpen}
              onClick={() => setMdOpen((v) => !v)}
              className="btn btn-quiet pl-2"
            >
              {mdOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
              See exactly what your assistant reads
            </button>
            {mdOpen && (
              <div className="mt-2">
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
                        className="btn btn-secondary"
                      >
                        <Copy className="h-3 w-3" />
                        {copied ? "Copied" : "Copy"}
                      </button>
                    </div>
                    <pre
                      data-testid="claude-md-preview"
                      className="max-h-96 overflow-auto whitespace-pre-wrap rounded-md bg-obsidian-surface p-3 font-mono text-xs leading-relaxed text-ink-soft"
                    >
                      {claudeMd ?? "Loading…"}
                    </pre>
                  </>
                )}
              </div>
            )}
          </div>
    </Screen>
  );
}
