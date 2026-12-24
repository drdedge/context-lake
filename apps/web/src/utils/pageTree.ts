/** The page tree in the sidebar: pages grouped into a few familiar sections, driven by the type tree. */
import { typeLabel } from "./labels";

export interface TreePage {
  entity_id: string;
  canonical_key: string;
  display_name: string;
  entity_type: string;
  wall_side?: string;
  has_conflict?: boolean;
}

export interface TreeSection<T extends TreePage = TreePage> {
  id: string;
  title: string;
  pages: T[];
}

/** Parent type (from the entity-type vocabulary) -> section heading, in the order shown. */
const SECTIONS: Array<[id: string, title: string]> = [
  ["org_unit", "Organisation"],
  ["sop", "Procedures"],
  ["data_source", "Data sources"],
  ["product", "Funds and strategies"],
  ["organisation", "Companies and clients"],
  ["instrument", "Loans and bonds"],
  ["agreement", "Deals and commitments"],
  ["initiative", "Projects"],
  ["document", "Documents"],
  ["system", "Systems and skills"],
  ["person", "People"],
];

const OTHER = "other";
const UNIT_RANK: Record<string, number> = { firm: 0, business_unit: 1, team: 2 };

/** Walk up the type tree until a type that has its own section; anything else is "Other". */
export function sectionIdForType(entityType: string, parentOf: ReadonlyMap<string, string | null>): string {
  // Viewers cannot read the vocabulary, so each kind of page is its own section for them.
  if (parentOf.size === 0) return entityType;
  const known = new Set(SECTIONS.map(([id]) => id));
  const seen = new Set<string>();
  let cur: string | null | undefined = entityType;
  while (cur && !seen.has(cur)) {
    if (known.has(cur)) return cur;
    seen.add(cur);
    cur = parentOf.get(cur);
  }
  return OTHER;
}

export function sectionTitle(id: string): string {
  return SECTIONS.find(([key]) => key === id)?.[1] ?? (id === OTHER ? "Other" : typeLabel(id));
}

/** Group pages into sections. Empty sections are left out; teams run firm, unit, team; the rest A to Z. */
export function buildPageTree<T extends TreePage>(
  pages: T[],
  parentOf: ReadonlyMap<string, string | null>,
): TreeSection<T>[] {
  const bySection = new Map<string, T[]>();
  for (const p of pages) {
    const id = sectionIdForType(p.entity_type, parentOf);
    const list = bySection.get(id);
    if (list) list.push(p);
    else bySection.set(id, [p]);
  }
  const named = [...SECTIONS.map(([id]) => id), OTHER];
  const ids = [...named, ...[...bySection.keys()].filter((id) => !named.includes(id)).sort((a, b) => sectionTitle(a).localeCompare(sectionTitle(b)))];
  return ids
    .filter((id) => bySection.has(id))
    .map((id) => ({
      id,
      title: sectionTitle(id),
      pages: bySection
        .get(id)!
        .sort(
          (a, b) =>
            (UNIT_RANK[a.entity_type] ?? 0) - (UNIT_RANK[b.entity_type] ?? 0) ||
            a.display_name.localeCompare(b.display_name),
        ),
    }));
}

/** Kinds of page under the same headings as the tree, for a picker. */
export function groupKinds(
  kinds: string[],
  parentOf: ReadonlyMap<string, string | null>,
): Array<{ id: string; title: string; kinds: string[] }> {
  const known = new Set(SECTIONS.map(([id]) => id));
  const sectionOf = (k: string) => {
    const id = sectionIdForType(k, parentOf);
    return known.has(id) ? id : OTHER;
  };
  return [...known, OTHER]
    .map((id) => ({
      id,
      title: sectionTitle(id),
      kinds: kinds
        .filter((k) => sectionOf(k) === id)
        .sort((a, b) => typeLabel(a).localeCompare(typeLabel(b))),
    }))
    .filter((g) => g.kinds.length > 0);
}
