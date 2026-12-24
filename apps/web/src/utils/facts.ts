import type { WikiStatementDTO } from "../types/api";

export interface FactValue {
  text: string;
  /** Period, plus the purpose where it tells two values apart: "2026-Q1, for legal vehicle". */
  detail: string;
  cites: number[];
  status: string | null;
}

export interface FactRow {
  label: string;
  values: FactValue[];
}

/** A trailing "(2026-Q1, for legal vehicle, disputed)" that the page builder adds to a value. */
const QUALIFIER_RE = /\s\((?=[^()]*(?:\bfor |disputed|\d{4}))([^()]*)\)$/;

const purposeOf = (detail: string) => detail.split(", ").find((part) => part.startsWith("for ")) ?? "";

/**
 * Turn "Admin code: ADM-904 (for legal vehicle)" statements into rows for a two-column table, one row
 * per label. Values that sources agree on come first. Returns null when a statement has no label.
 */
export function factRows(statements: WikiStatementDTO[]): FactRow[] | null {
  const rows = new Map<string, FactRow>();
  for (const st of statements) {
    const at = st.text.indexOf(": ");
    if (at <= 0) return null;
    const label = st.text.slice(0, at);
    const raw = st.text.slice(at + 2);
    const q = QUALIFIER_RE.exec(raw);
    const detail = q
      ? q[1]
          .split(", ")
          .filter((part) => part !== "disputed")
          .join(", ")
      : "";
    const row = rows.get(label) ?? { label, values: [] };
    row.values.push({ text: q ? raw.slice(0, q.index) : raw, detail, cites: st.cites, status: st.status });
    rows.set(label, row);
  }
  const settled = (v: FactValue) => (v.status === "disputed" ? 1 : 0);
  for (const row of rows.values()) {
    row.values.sort((a, b) => settled(a) - settled(b));
    const purposes = new Set(row.values.map((v) => purposeOf(v.detail)));
    if (purposes.size > 1) continue;
    for (const v of row.values) v.detail = v.detail.split(", ").filter((part) => !part.startsWith("for ")).join(", ");
  }
  return [...rows.values()];
}
