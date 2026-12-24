import { useEffect, useState } from "react";
import { hierarchiesApi } from "../api/client";
import type { AuthContextState, HierarchiesDTO } from "../types/api";
import { flatten } from "../utils/hierarchies";
import { pageHref } from "../utils/wikiLinks";

interface NarrowedPagesProps {
  auth: AuthContextState;
  hierarchies: HierarchiesDTO | null;
  slug: string;
  dataEpoch: number;
  /** Told when a choice is made or cleared, so the page can put these results in place of its full list. */
  onNarrow: (narrowed: boolean) => void;
}

/** Kept with this step of the browser's history, so going back finds the list as it was left. */
const remembered = () => (window.history.state as { narrowed?: Record<string, string> } | null)?.narrowed ?? {};

/** Combine a topic with the firm's other hierarchies, such as loans in Europe. Hidden when there is only one. */
export function NarrowedPages({ auth, hierarchies, slug, dataEpoch, onNarrow }: NarrowedPagesProps) {
  const [chosen, setChosen] = useState<Record<string, string>>(remembered);
  const [found, setFound] = useState<Awaited<ReturnType<typeof hierarchiesApi.pages>> | "failed" | null>(null);
  const all = flatten(hierarchies);
  const here = all.find((f) => f.topic.id === slug);
  const others = (hierarchies?.hierarchies ?? []).filter((h) => h.id !== here?.hierarchyId && h.topics.length > 0);
  const picked = Object.values(chosen).filter(Boolean).join(",");

  useEffect(() => setChosen(remembered()), [slug]);
  const choose = (hierarchy: string, topic: string) => {
    const next = { ...chosen, [hierarchy]: topic };
    window.history.replaceState({ ...window.history.state, narrowed: next }, "");
    setChosen(next);
  };
  useEffect(() => onNarrow(picked !== ""), [picked, onNarrow]);
  useEffect(() => {
    let cancelled = false;
    setFound(null);
    if (!picked) return;
    hierarchiesApi
      .pages(auth, [slug, ...picked.split(",")])
      .then((res) => !cancelled && setFound(res))
      .catch(() => !cancelled && setFound("failed"));
    return () => {
      cancelled = true;
    };
  }, [auth, slug, picked, dataEpoch]);

  if (!here || others.length === 0) return null;
  return (
    <section aria-label="Narrow by" data-testid="narrow-by" className="mt-5 text-[13px]">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-md border border-line/[0.12] p-3">
        <span className="font-medium text-ink-strong">Narrow by</span>
        {others.map((h) => (
          <label key={h.id} className="flex items-center gap-1.5 text-ink-secondary">
            {h.label}
            <select
              value={chosen[h.id] ?? ""}
              onChange={(e) => choose(h.id, e.target.value)}
              data-testid={`narrow-${h.id}`}
              className="field max-w-48 py-1"
            >
              <option value="">Any</option>
              {all
                .filter((f) => f.hierarchyId === h.id)
                .map((f) => (
                  <option key={f.topic.id} value={f.topic.id}>
                    {"\u00a0\u00a0".repeat(f.path.length)}
                    {f.topic.label}
                  </option>
                ))}
            </select>
          </label>
        ))}
      </div>
      {picked && (
        <div role="status" className="mt-6" data-testid="narrowed-pages">
          <h3 className="mb-3 text-lg font-semibold text-ink-strong">Pages under all of these</h3>
          {found === null ? (
            <p className="text-ink-muted">Looking…</p>
          ) : found === "failed" ? (
            <p className="text-ink-primary">The pages could not be loaded. Try again.</p>
          ) : found.pages.length === 0 ? (
            <p className="text-ink-secondary">No page is filed under all of these.</p>
          ) : (
            <>
              <ul className="divide-y divide-line/[0.08] border-y border-line/[0.08]">
                {found.pages.map((p) => (
                  <li key={p.canonical_key} className="py-2 text-sm">
                    <a href={pageHref(p.canonical_key)} className="font-medium text-diag-upstream-soft hover:underline">
                      {p.title}
                    </a>
                  </li>
                ))}
              </ul>
              {found.total > found.pages.length && (
                <p className="mt-2 text-ink-secondary">
                  The first {found.pages.length} of {found.total} pages.
                </p>
              )}
            </>
          )}
        </div>
      )}
    </section>
  );
}
