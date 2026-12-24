/** Plain-English names for system values, so screens never show keys such as `approved_fact`. */

// The first two parts match link keys, web addresses and mailboxes, which must stay as written.
const ACRONYMS = /\[\[[^\]|]*|\S*[/@]\S*|\b(ebitda|gips|nav|lme|crm|kyc|esg|fy\d{2,4})\b/gi;

/** Finance shorthand keeps its capitals: "management ebitda guidance fy26" -> "management EBITDA guidance FY26". */
export function withAcronyms(text: string): string {
  return text.replace(ACRONYMS, (m, acronym) => (acronym ? m.toUpperCase() : m));
}

/** A system key in the middle of a sentence: "has_admin_code" -> "admin code". */
export function humanizeInline(key: string): string {
  return withAcronyms(key.replace(/^has_/, "").replace(/[_:.-]+/g, " ").trim().toLowerCase());
}

/** A system key as a label: "has_admin_code" -> "Admin code". */
export function humanize(key: string): string {
  const words = withAcronyms(key.replace(/^has_/, "").replace(/[_:.-]+/g, " ").trim());
  return words ? words[0].toUpperCase() + words.slice(1) : "";
}

const STATUS_LABELS: Record<string, string> = {
  approved_fact: "Approved",
  convention: "Convention",
  disputed: "Disputed",
  unverified_observation: "Not verified",
  personal_preference: "Personal preference",
  candidate_sop: "Suggested way of working",
  revoked: "Withdrawn",
};

export function statusLabel(status: string | null | undefined): string {
  return status ? (STATUS_LABELS[status] ?? humanize(status)) : "";
}

/** Classes for a status tag (written out in full so Tailwind keeps them). */
export const TONE_CLASS: Record<StatusTone, string> = {
  ok: "tag tag-ok",
  warn: "tag tag-warn",
  bad: "tag tag-bad",
  plain: "tag tag-plain",
};

export type StatusTone = "ok" | "warn" | "bad" | "plain";

export function statusTone(status: string | null | undefined): StatusTone {
  if (status === "approved_fact" || status === "convention") return "ok";
  if (status === "disputed" || status === "revoked") return "bad";
  return status ? "warn" : "plain";
}

const SOURCE_LABELS: Record<string, string> = {
  harness: "through an assistant",
  agent: "through an assistant",
  ui: "in the wiki",
  upload: "from an upload",
  api: "through the API",
};

/** Where a change was made, for bylines: "Elena Rostova, through an assistant". */
export function changeSourceLabel(source: string | null | undefined, authorId?: string | null): string {
  if (authorId?.startsWith("agent:")) return "(hosted agent)";
  return source ? (SOURCE_LABELS[source] ?? humanizeInline(source)) : "";
}

const SUGGESTION_LABELS: Record<string, string> = {
  promote_corroborated: "Share more widely",
  promote_feedback: "Share more widely",
  roll_up: "Share more widely",
  share_procedure: "Share your procedure",
  roll_up_procedure: "Share a procedure more widely",
  demote: "Narrow who it applies to",
  already_covered: "Already covered",
  shadowed: "Already covered",
  conflict: "Possible disagreement",
  origin_retracted: "Check it still holds",
};

/** What a suggestion in the Inbox asks you to do. */
export function suggestionLabel(kind: string): string {
  return SUGGESTION_LABELS[kind] ?? humanize(kind);
}

const TYPE_LABELS: Record<string, string> = {
  app: "System",
  pe_sponsor: "Sponsor",
  data_source: "Data source",
  sop: "Procedure",
  legal_vehicle: "Fund vehicle",
  reporting_group: "Reporting group",
  bu: "Business unit",
};

/** Names the firm gave to its own kinds of page. */
const firmTypeLabels = new Map<string, string>();

export function nameTypes(terms: Array<{ key: string; label: string }>): void {
  for (const t of terms) if (t.label) firmTypeLabels.set(t.key, t.label);
}

export function typeLabel(entityType: string): string {
  return TYPE_LABELS[entityType] ?? firmTypeLabels.get(entityType) ?? humanize(entityType);
}

export function formatDay(iso?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

/** When a fact applies: "since 1 Jul 2024", or "1 Jul 2024 to 31 Dec 2025". */
export function formatPeriod(from?: string | null, to?: string | null): string {
  if (!from) return to ? `until ${formatDay(to)}` : "";
  return to ? `${formatDay(from)} to ${formatDay(to)}` : `since ${formatDay(from)}`;
}

/** "415000000" with unit "usd" -> "415,000,000 USD". Text that is not a plain number is left alone. */
export function formatAmount(text: string, unit?: string | null): string {
  if (!/^-?\d+(\.\d+)?$/.test(text.trim())) return text;
  const [whole, decimals] = text.trim().split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+$)/g, ",");
  const suffix = !unit ? "" : unit === "pct" ? "%" : ` ${/^[a-z]{3}$/.test(unit) ? unit.toUpperCase() : unit}`;
  return `${grouped}${decimals ? `.${decimals}` : ""}${suffix}`;
}

/** "Marcus Vance (PM — Credit)" -> "MV". */
export function initials(name: string): string {
  const parts = name.replace(/\(.*\)/, "").trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}
