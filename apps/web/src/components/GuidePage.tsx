import { useEffect, useMemo, useState } from "react";
import { ChevronRight, Lock } from "lucide-react";
import { api, ApiError } from "../api/client";
import type { AuthContextState, GuideDTO, TopicDTO } from "../types/api";
import { formatWallSideLabel } from "../utils/platform";
import { readInline, readMarkdown } from "../utils/markdown";
import { resolveLink, topicHref } from "../utils/wikiLinks";
import { LinkedText, useLinkIndex } from "./LinkedText";

function Words({ text }: { text: string }) {
  const index = useLinkIndex();
  return (
    <>
      {readInline(text).map((part, i) => {
        if (part.type === "strong") return <strong key={i} className="font-semibold text-ink-strong"><LinkedText text={part.text} /></strong>;
        if (part.type === "text") return <LinkedText key={i} text={part.text} />;
        // A page's own name for assistants reads better as its title
        return resolveLink(index, part.text) ? (
          <LinkedText key={i} text={`[[${part.text}]]`} />
        ) : (
          <code key={i} className="rounded bg-obsidian-surface px-1 font-mono text-[0.9em]">{part.text}</code>
        );
      })}
    </>
  );
}

/** A guide (playbook, policy or skill), laid out like any other page. */
export function GuidePage({ id, auth, topics, dataEpoch }: { id: string; auth: AuthContextState; topics: TopicDTO[]; dataEpoch: number }) {
  const [guide, setGuide] = useState<GuideDTO | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    setError(null);
    api
      .getGuide(auth, id)
      .then((g) => !cancelled && setGuide(g))
      .catch((err: unknown) => {
        if (cancelled) return;
        setGuide(null);
        setError(err instanceof ApiError && err.status === 404 ? "There is no guide here, or you do not have access to it." : "Could not load the guide.");
      });
    return () => {
      cancelled = true;
    };
  }, [id, auth, dataEpoch]);
  const blocks = useMemo(() => readMarkdown(guide?.markdown ?? "").filter((b, i) => !(i === 0 && b.type === "heading" && b.level === 1)), [guide]);

  if (error)
    return (
      <div role="alert" className="p-8 text-sm text-ink-primary">
        {error}
        <div className="mt-2">
          <a href="#/" className="link">Back to all pages</a>
        </div>
      </div>
    );
  if (!guide) return <div className="p-8 text-sm text-ink-muted">Loading guide…</div>;
  const filed = topics.filter((t) => guide.topics.includes(t.slug));
  return (
    <article data-testid="guide-page" className="min-w-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-4xl px-8 py-8">
        <nav aria-label="Breadcrumb" className="flex items-center gap-1 text-[13px] text-ink-secondary">
          <a href="#/" className="hover:text-ink-strong hover:underline">Home</a>
          <ChevronRight className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
          <span>Guides</span>
        </nav>
        <h2 className="mt-3 text-[28px] font-semibold leading-tight tracking-tight text-ink-strong">{guide.title}</h2>
        <div className="mt-2 flex flex-wrap items-center gap-2 text-[13px]">
          <span className="tag tag-plain">Guide</span>
          <span className={`tag ${guide.wall_side === "private_side" ? "tag-warn" : "tag-plain"}`}>
            {guide.wall_side === "private_side" && <Lock className="h-3 w-3" aria-hidden="true" />}
            {formatWallSideLabel(guide.wall_side)}
          </span>
        </div>
        {filed.length > 0 && (
          <nav aria-label="Topics" className="mt-3 flex flex-wrap gap-1.5">
            {filed.map((t) => (
              <a key={t.topic_id} href={topicHref(t.slug)} className="chip">{t.pref_label}</a>
            ))}
          </nav>
        )}
        <div className="mt-6 space-y-4 break-words text-[15px] leading-relaxed text-ink-primary">
          {blocks.map((b, i) => {
            if (b.type === "heading")
              return <h3 key={i} className={`pt-3 font-semibold text-ink-strong ${b.level <= 2 ? "text-lg" : "text-[15px]"}`}><Words text={b.text} /></h3>;
            if (b.type === "code")
              return <pre key={i} tabIndex={0} className="overflow-x-auto rounded-md bg-obsidian-surface p-3 font-mono text-xs">{b.text}</pre>;
            if (b.type === "text") return <p key={i}><Words text={b.text} /></p>;
            const List = b.ordered ? "ol" : "ul";
            return (
              <List key={i} className={`space-y-1.5 pl-5 ${b.ordered ? "list-decimal" : "list-disc"}`}>
                {b.items.map((t, n) => <li key={n}><Words text={t} /></li>)}
              </List>
            );
          })}
        </div>
      </div>
    </article>
  );
}
