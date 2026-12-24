/** The firm's hierarchies as the screens use them: flat lists, search by name or synonym, and paths. */
import type { HierarchiesDTO, HierarchyTopicDTO } from "../types/api";

export interface FlatTopic {
  topic: HierarchyTopicDTO;
  hierarchyId: string;
  hierarchyLabel: string;
  /** The topics above it, outermost first. */
  path: HierarchyTopicDTO[];
}

export function flatten(data: HierarchiesDTO | null): FlatTopic[] {
  const out: FlatTopic[] = [];
  for (const h of data?.hierarchies ?? []) {
    const walk = (topics: HierarchyTopicDTO[], path: HierarchyTopicDTO[]) => {
      for (const topic of topics) {
        out.push({ topic, hierarchyId: h.id, hierarchyLabel: h.label, path });
        walk(topic.children, [...path, topic]);
      }
    };
    walk(h.topics, []);
  }
  return out;
}

/** Every word has to appear in the name, or in one synonym, or in the description. */
export function matches(topic: HierarchyTopicDTO, query: string): boolean {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  return [topic.label, ...topic.synonyms, topic.description].some((text) => {
    const hay = text.toLowerCase();
    return words.every((w) => hay.includes(w));
  });
}

/** The synonym that made a topic match, when its name does not say why it is in the results. */
export function matchedSynonym(topic: HierarchyTopicDTO, query: string): string | null {
  const q = query.trim().toLowerCase();
  if (!q || topic.label.toLowerCase().includes(q)) return null;
  return topic.synonyms.find((s) => s.toLowerCase().includes(q)) ?? null;
}

export function countLabel(topic: { pages: number; guides?: number }): string {
  const parts = [];
  if (topic.pages > 0) parts.push(`${topic.pages} ${topic.pages === 1 ? "page" : "pages"}`);
  if (topic.guides) parts.push(`${topic.guides} ${topic.guides === 1 ? "guide" : "guides"}`);
  return parts.join(", ");
}
