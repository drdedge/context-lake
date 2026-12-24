import { createContext, useContext, useMemo } from "react";
import type { WikiCitationDTO } from "../types/api";
import { formatDay, humanize } from "../utils/labels";
import { emptyIndex, targetHref, tokenize, type LinkIndex } from "../utils/wikiLinks";

/** Known pages and topics, so `[[key]]` links and page titles resolve anywhere in the tree. */
export const LinkIndexContext = createContext<LinkIndex>(emptyIndex());

export function useLinkIndex(): LinkIndex {
  return useContext(LinkIndexContext);
}

interface LinkedTextProps {
  text: string;
  /** Page the text appears on; its own title is not linked to itself. */
  selfKey?: string;
  citations?: Map<number, WikiCitationDTO>;
  autoLink?: boolean;
}

function sourceLabel(c: WikiCitationDTO): string {
  const where = c.evidence_restricted
    ? "document restricted"
    : c.evidence_uri
      ? `${c.evidence_uri}${c.span_locator ? ` (${c.span_locator})` : ""}`
      : "no document linked";
  return [humanize(c.source_system), c.recorded_at && `recorded ${formatDay(c.recorded_at)}`, where].filter(Boolean).join(" · ");
}

/** Text with hyperlinks: `[[key|label]]`, known page titles, and numbered citation markers. */
export function LinkedText({ text, selfKey, citations, autoLink = true }: LinkedTextProps) {
  const index = useLinkIndex();
  const segments = useMemo(
    () => tokenize(text, index, { selfKey, autoLink }),
    [text, index, selfKey, autoLink],
  );
  return (
    <>
      {segments.map((seg, i) => {
        switch (seg.type) {
          case "text":
            return <span key={i}>{seg.text}</span>;
          case "link":
            return (
              <a
                key={i}
                href={targetHref(seg.target)}
                data-testid="wiki-link"
                data-target={seg.target.key}
                className="link"
              >
                {seg.label}
              </a>
            );
          case "missing":
            return (
              <span
                key={i}
                data-testid="wiki-link-missing"
                title={`No page for ${seg.key}`}
                className="cursor-help text-diag-conflict-soft underline decoration-dashed underline-offset-2"
              >
                {seg.label}
              </span>
            );
          case "cite":
            return seg.nums.map((n) => {
              const c = citations?.get(n);
              return (
                <sup
                  key={`${i}-${n}`}
                  className="ml-0.5 cursor-help text-[10px] text-diag-upstream-soft"
                  title={c ? `Source: ${sourceLabel(c)}` : undefined}
                  data-testid="wiki-cite"
                >
                  {n}
                </sup>
              );
            });
        }
      })}
    </>
  );
}

export { sourceLabel };
