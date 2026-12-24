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
      <ul data-testid={`contents-${section.id}`} className="divide-y divide-line/[0.08] border-y border-line/[0.08]">
        {entries.map((e, i) => (
          <li key={i} className="py-2 text-sm">
            {e.href ? (
              <a href={e.href} className="font-medium text-diag-upstream-soft hover:underline">
                {e.title}
              </a>
            ) : (
              <span className="font-medium text-ink-primary">{e.title}</span>
            )}
            {e.about && <p className="mt-0.5 text-[13px] text-ink-secondary">{plainText(e.about)}</p>}
          </li>
        ))}
      </ul>
      {more > 0 && <p className="mt-2 text-[13px]">{renderMore(more)}</p>}
    </>
  );
}
