/** Structured pages (systems, data sources, procedures, profiles): the same words and order on every screen. */

export type RecordFields = Record<string, unknown>;

export interface Column {
  key: string;
  label: string;
  /** Holds a link to a page or team: { ref, name }. */
  link?: boolean;
}

export interface FieldSpec {
  key: string;
  label: string;
  shape: "text" | "lines" | "links" | "rows";
  columns?: Column[];
  /** What one row is called on its Add button. */
  row?: string;
}

const text = (key: string, label: string): FieldSpec => ({ key, label, shape: "text" });
const lines = (key: string, label: string): FieldSpec => ({ key, label, shape: "lines" });
const links = (key: string, label: string): FieldSpec => ({ key, label, shape: "links" });
const rows = (key: string, label: string, row: string, columns: Column[]): FieldSpec => ({ key, label, row, columns, shape: "rows" });

const SUMMARY = text("summary", "Summary");
const LAST = [lines("also_called", "Also called"), lines("questions", "Questions to answer")];

const FIELDS: Record<string, FieldSpec[]> = {
  system: [SUMMARY, text("owner", "Owner"), text("url", "Address"), text("access", "How to get access"), ...LAST],
  data_source: [
    SUMMARY,
    text("location", "Location"),
    { ...text("system", "System"), shape: "links" },
    text("how_to_get", "How to get it"),
    text("as_of_rule", "Which date to ask for"),
    text("refresh", "Refreshed"),
    text("owner", "Owner"),
    text("contact", "Contact"),
    text("access", "How to get access"),
    text("last_checked", "Last checked"),
    rows("figures", "Figures it holds", "figure", [
      { key: "name", label: "Figure" },
      { key: "definition", label: "What it means" },
      { key: "how_to_get", label: "How to get it" },
      { key: "unit", label: "Unit" },
    ]),
    ...LAST,
  ],
  sop: [
    SUMMARY,
    text("trigger", "Starts when"),
    text("frequency", "How often"),
    text("owner", "Owner"),
    text("approver", "Approved by"),
    rows("inputs", "What you need", "item", [
      { key: "what", label: "What" },
      { key: "source", label: "From which source", link: true },
      { key: "from_team", label: "Sent by which team", link: true },
      { key: "how", label: "How to get it" },
    ]),
    rows("steps", "Steps", "step", [
      { key: "do", label: "What to do" },
      { key: "system", label: "In which system", link: true },
      { key: "check", label: "Check" },
    ]),
    rows("outputs", "What it produces", "item", [
      { key: "what", label: "What" },
      { key: "to_team", label: "For which team", link: true },
    ]),
    lines("exceptions", "Exceptions"),
    links("followed_by", "Teams that follow it"),
    ...LAST,
  ],
  profile: [
    SUMMARY,
    text("role", "Role"),
    lines("responsibilities", "Responsibilities"),
    rows("requests", "Requests that come in", "request", [
      { key: "ask", label: "What is asked" },
      { key: "from_team", label: "By which team", link: true },
      { key: "frequency", label: "How often" },
      { key: "sop", label: "Which procedure", link: true },
    ]),
    rows("works_with", "Works with", "team", [
      { key: "team", label: "Team", link: true },
      { key: "about", label: "About" },
    ]),
    links("systems", "Systems"),
    links("data_sources", "Data sources"),
    ...LAST,
  ],
};

export function fieldsOf(kind: unknown): FieldSpec[] {
  return FIELDS[String(kind)] ?? [];
}

/** What a person can write on a shared page. Open questions stay in private notes. */
export function sharedFieldsOf(kind: unknown): FieldSpec[] {
  return fieldsOf(kind).filter((f) => f.key !== "questions");
}

const isObject = (v: unknown): v is RecordFields => typeof v === "object" && v !== null && !Array.isArray(v);

/** The words of a value: a link shows its name. */
export function wordsOf(value: unknown): string {
  if (value === null || value === undefined) return "";
  return isObject(value) ? String(value.name ?? "") : String(value);
}

/** A link with its words changed is a new name; the server finds the page it means. */
export function relink(old: unknown, words: string): unknown {
  return wordsOf(old) === words ? old : { name: words };
}

/** Without blanks: empty fields, and rows or lines nobody filled in. */
export function tidy(value: unknown): unknown {
  if (typeof value === "string") return value.trim();
  const blank = (v: unknown) => v === "" || v === null || v === undefined || (Array.isArray(v) && v.length === 0) || (isObject(v) && Object.keys(v).length === 0);
  if (Array.isArray(value)) return value.map(tidy).filter((v) => !blank(v));
  if (isObject(value)) return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, tidy(v)]).filter(([, v]) => !blank(v)));
  return value;
}

/** A link in the form LinkedText reads, when the reader can open the page; otherwise its plain name. */
export type ShowLink = (link: unknown) => string;

/** One entry of a list, in the words the page itself uses. */
export function entryText(field: string, entry: unknown, show: ShowLink): string {
  if (!isObject(entry)) return wordsOf(entry);
  const t = (key: string) => wordsOf(entry[key]);
  const with_ = (before: string, key: string) => (t(key) ? `${before}${isObject(entry[key]) ? show(entry[key]) : t(key)}` : "");
  switch (field) {
    case "figures":
      return `${t("name")}${t("unit") ? ` (${t("unit")})` : ""}${with_(": ", "definition")}${with_(". ", "how_to_get")}`;
    case "inputs":
      return `${t("what")}${with_(" from ", "source")}${with_(", sent by ", "from_team")}${with_(": ", "how")}`;
    case "steps":
      return `${t("do")}${with_(" in ", "system")}${with_(". Check: ", "check")}`;
    case "outputs":
      return `${t("what")}${with_(", for ", "to_team")}`;
    case "requests":
      return `${t("ask")}${with_(", from ", "from_team")}${with_(", ", "frequency")}${with_(". Procedure: ", "sop")}`;
    case "works_with":
      return `${show(entry.team)}${with_(": ", "about")}`;
    default:
      return show(entry);
  }
}
