/** A contents list ("Teams inside", "Guides") as rows with links, from the statements the server writes for assistants. */
import type { WikiSectionDTO } from "../types/api";
import { guideHref, pageHref, topicHref, type LinkIndex } from "./wikiLinks";

export interface ContentsEntry {
  title: string;
  about: string;
  /** Null for something this reader has no page for. */
  href: string | null;
}

export interface ContentsList {
  entries: ContentsEntry[];
  /** How many more there are than the list shows. */
  more: number;
}

const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** "[[unit:bu-credit]] Credit: Business unit: Credit" -> the page called Credit, with a short description. */
export function readContents(section: WikiSectionDTO, index: LinkIndex): ContentsList {
  const entries: ContentsEntry[] = [];
  let more = 0;
  for (const st of section.statements) {
    if (!st.link) {
      more += Number(/^\d+/.exec(st.text)?.[0] ?? 0);
      continue;
    }
    const text = st.text.replace(/^\[\[[^\]]*\]\]\s*/, "");
    const target = index.byKey.get(st.link);
    // Titles may hold a colon, so prefer the known title over guessing where it ends
    const known = target && (text === target.title || text.startsWith(`${target.title}: `)) ? target.title.length : -1;
    const at = known >= 0 ? known : text.lastIndexOf(": ");
    const title = at > 0 ? text.slice(0, at) : text;
    const about = at > 0 ? text.slice(at + 2) : "";
    entries.push({
      title,
      about: section.id === "guides" ? "" : capital(about.endsWith(`: ${title}`) ? about.slice(0, -title.length - 2) : about),
      href: target ? (target.kind === "topic" ? topicHref(target.key) : pageHref(target.key)) : section.id === "guides" ? guideHref(st.link) : null,
    });
  }
  return { entries, more };
}
