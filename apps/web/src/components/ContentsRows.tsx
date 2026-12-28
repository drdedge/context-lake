import type { ReactNode } from "react";
import type { WikiSectionDTO } from "../types/api";
import { readContents } from "../utils/contents";
import { plainText } from "../utils/wikiLinks";
import { useLinkIndex } from "./LinkedText";

interface ContentsRowsProps {
  section: WikiSectionDTO;
  /** What to offer when the list was cut short. */
  renderMore: (count: number) => ReactNode;
}

/** One contents list: a title and a few words on each line. */
export function ContentsRows({ section, renderMore }: ContentsRowsProps) {
  const { entries, more } = readContents(section, useLinkIndex());
  return (
    <>
      <ul data-testid={`contents-${section.id}`} className="divide-y divide-line/[0.06]">
        {entries.map((e, i) => (
          <li key={i} className="flex min-h-8 flex-wrap items-baseline gap-x-3 py-1.5 sm:flex-nowrap">
            {e.href ? (
              <a href={e.href} className="name sm:shrink-0">
                {e.title}
              </a>
            ) : (
              <span className="font-medium text-ink-primary sm:shrink-0">{e.title}</span>
            )}
            {e.about && <span title={plainText(e.about)} className="min-w-0 text-ink-secondary sm:truncate">{plainText(e.about)}</span>}
          </li>
        ))}
      </ul>
      {more > 0 && <p className="mt-1">{renderMore(more)}</p>}
    </>
  );
}
