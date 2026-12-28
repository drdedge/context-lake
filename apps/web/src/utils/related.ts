/** "Related pages" and "Recent changes" as rows, from the sentences the server writes for assistants. */
import type { WikiStatementDTO } from "../types/api";
import type { LinkIndex, LinkTarget } from "./wikiLinks";

export interface RelatedRow {
  target: LinkTarget;
  relation: string;
  /** "in": the other page says something about this one. */
  direction: "in" | "out";
  statement: WikiStatementDTO;
}

/**
 * "Harbourline committed to vehicle Alpha Offshore" on Alpha Offshore's page -> Harbourline, "committed to vehicle", in.
 * Returns null when any sentence does not name one known page and this one, so the caller can show them all as written.
 */
export function relatedRows(statements: WikiStatementDTO[], selfKey: string, index: LinkIndex): RelatedRow[] | null {
  const self = index.byKey.get(selfKey)?.title;
  const rows: RelatedRow[] = [];
  for (const statement of statements) {
    const text = statement.text.trim();
    if (text.includes("[[")) return null;
    const other = index.names.filter((n) => n.target.key !== selfKey); // longest name first
    const ending = other.find((n) => text.endsWith(` ${n.name}`));
    const starting = self && text.endsWith(` ${self}`) ? other.find((n) => text.startsWith(`${n.name} `)) : undefined;
    const match = starting ?? ending;
    if (!match) return null;
    const relation = starting && self ? text.slice(starting.name.length, -self.length).trim() : text.slice(0, -match.name.length).trim();
    if (!relation) return null;
    rows.push({ target: match.target, relation: relation[0].toLowerCase() + relation.slice(1), direction: starting ? "in" : "out", statement });
  }
  return rows;
}

/** "2026-03-14: Admin code recorded as X" -> its day and its words. Null when a line has no date. */
export function datedRows(statements: WikiStatementDTO[]): Array<{ day: string; text: string; statement: WikiStatementDTO }> | null {
  const rows = statements.map((statement) => {
    const m = /^(\d{4}-\d{2}-\d{2}): (.+)$/s.exec(statement.text);
    return m && { day: m[1], text: m[2], statement };
  });
  return rows.every((r) => r !== null) ? rows : null;
}
