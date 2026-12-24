/**
 * Wiki link handling: `[[canonical_key]]` and `[[canonical_key|label]]` syntax, numbered
 * citation markers (`[3]`, `[1, 2]`), automatic linking of known page titles, and the
 * hash routes used to navigate between pages.
 */

export interface LinkTarget {
  kind: "entity" | "topic";
  /** Canonical key for entities, slug for topics. */
  key: string;
  title: string;
}

export interface LinkIndex {
  byKey: Map<string, LinkTarget>;
  /** Page titles to auto-link in plain text, longest first. */
  names: Array<{ name: string; target: LinkTarget }>;
}

export type Segment =
  | { type: "text"; text: string }
  | { type: "link"; target: LinkTarget; label: string }
  | { type: "missing"; key: string; label: string }
  | { type: "cite"; nums: number[] };

export type Route =
  | { name: "home" }
  | { name: "page"; key: string }
  | { name: "topics"; hierarchy?: string }
  | { name: "topic"; slug: string }
  | { name: "guide"; id: string }
  | { name: "graph" }
  | { name: "inbox"; item?: string }
  /** What an assistant asked for, waiting for the person's approval. */
  | { name: "proposal"; id: string }
  | { name: "layers" }
  | { name: "context" }
  /** One line to paste into your own assistant, to share what you know. */
  | { name: "contribute" }
  /** What assistants and hosted agents can call. */
  | { name: "tools" }
  /** Stewards only: which pages get used. */
  | { name: "usage" }
  /** Stewards only: hosted agents, their keys and what they did. */
  | { name: "agents" };

const TOKEN_RE = /\[\[([^\][|]+?)(?:\|([^\][]+?))?\]\]|\[(\d+(?:,\s*\d+)*)\]/g;

export function emptyIndex(): LinkIndex {
  return { byKey: new Map(), names: [] };
}

export function buildLinkIndex(
  entities: Array<{ entity_id?: string; canonical_key: string; display_name: string }>,
  topics: Array<{ slug: string; pref_label: string; alt_labels?: string[] }>,
): LinkIndex {
  const byKey = new Map<string, LinkTarget>();
  const names: Array<{ name: string; target: LinkTarget }> = [];
  for (const t of topics) {
    const target: LinkTarget = { kind: "topic", key: t.slug, title: t.pref_label };
    byKey.set(t.slug, target);
    byKey.set(`topic:${t.slug}`, target);
    names.push({ name: t.pref_label, target });
  }
  for (const e of entities) {
    const target: LinkTarget = { kind: "entity", key: e.canonical_key, title: e.display_name };
    byKey.set(e.canonical_key, target);
    if (e.entity_id) byKey.set(e.entity_id, target);
    names.push({ name: e.display_name, target });
  }
  const usable = names.filter((n) => n.name.trim().length >= 3);
  usable.sort((a, b) => b.name.length - a.name.length);
  return { byKey, names: usable };
}

export function resolveLink(index: LinkIndex, key: string): LinkTarget | null {
  const k = key.trim();
  return index.byKey.get(k) ?? index.byKey.get(k.replace(/^topic:/, "")) ?? null;
}

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/**
 * A one-word title such as "Credit" is also an ordinary word inside longer names ("Alpha Credit Fund").
 * It only counts as a mention of the page when no capitalised word sits next to it.
 */
function isPartOfLongerName(text: string, start: number, end: number): boolean {
  if (/\s/.test(text.slice(start, end))) return false;
  return /[A-Z][\w&.-]*\s+$/.test(text.slice(0, start)) || /^\s+(?:&\s+)?[A-Z]/.test(text.slice(end));
}

function autoLink(text: string, index: LinkIndex, selfKey?: string): Segment[] {
  // The page's own title stays a candidate, so that shorter titles inside it are not linked.
  const candidates = index.names;
  if (!text || candidates.length === 0) return text ? [{ type: "text", text }] : [];
  const re = new RegExp(
    `(?<![\\w])(${candidates.map((n) => escapeRegExp(n.name)).join("|")})(?![\\w])`,
    "g",
  );
  const byName = new Map(candidates.map((n) => [n.name, n.target] as const));
  const out: Segment[] = [];
  let last = 0;
  for (const m of text.matchAll(re)) {
    const at = m.index ?? 0;
    const target = byName.get(m[1]);
    if (!target || target.key === selfKey || isPartOfLongerName(text, at, at + m[1].length)) continue;
    if (at > last) out.push({ type: "text", text: text.slice(last, at) });
    out.push({ type: "link", target, label: m[1] });
    last = at + m[1].length;
  }
  if (last < text.length) out.push({ type: "text", text: text.slice(last) });
  return out;
}

/**
 * Split text into plain, link, missing-link and citation segments. Explicit `[[...]]` links
 * win; known page titles in the remaining plain text are linked automatically.
 */
export function tokenize(
  text: string,
  index: LinkIndex,
  opts: { selfKey?: string; autoLink?: boolean } = {},
): Segment[] {
  const out: Segment[] = [];
  let last = 0;
  const plain = (chunk: string) => {
    if (!chunk) return;
    if (opts.autoLink === false) out.push({ type: "text", text: chunk });
    else out.push(...autoLink(chunk, index, opts.selfKey));
  };
  for (const m of text.matchAll(TOKEN_RE)) {
    const at = m.index ?? 0;
    plain(text.slice(last, at));
    last = at + m[0].length;
    if (m[3] !== undefined) {
      out.push({ type: "cite", nums: m[3].split(/,\s*/).map(Number) });
      continue;
    }
    const key = m[1].trim();
    const label = m[2]?.trim();
    const target = resolveLink(index, key);
    if (target) out.push({ type: "link", target, label: label || target.title });
    else out.push({ type: "missing", key, label: label || key });
  }
  plain(text.slice(last));
  return out;
}

/** The text without link or citation markup, for one-line summaries in lists. */
export function plainText(text: string): string {
  return text
    .replace(TOKEN_RE, (_m, key: string | undefined, label: string | undefined) => label ?? key ?? "")
    .replace(/\s+([.,;:])/g, "$1")
    .trim();
}

/** All canonical keys / slugs explicitly referenced with `[[...]]` in the text. */
export function extractLinkKeys(text: string): string[] {
  const keys: string[] = [];
  for (const m of text.matchAll(TOKEN_RE)) {
    if (m[1]) keys.push(m[1].trim());
  }
  return keys;
}

// ---------------------------------------------------------------------------
// Hash routes (work under any base path, no server-side fallback needed)
// ---------------------------------------------------------------------------

export function pageHref(key: string): string {
  return `#/page/${encodeURIComponent(key)}`;
}

export function topicHref(slug: string): string {
  return `#/topic/${encodeURIComponent(slug)}`;
}

export function guideHref(id: string): string {
  return `#/guide/${encodeURIComponent(id)}`;
}

export function targetHref(target: LinkTarget): string {
  return target.kind === "topic" ? topicHref(target.key) : pageHref(target.key);
}

/** The Topics screen, opened at one of the firm's hierarchies. */
export function topicsHref(hierarchy?: string): string {
  return hierarchy ? `#/topics/${encodeURIComponent(hierarchy)}` : "#/topics";
}

/** An inbox item (suggestion or change set id); the backend links here from MCP results. */
export function inboxHref(item?: string): string {
  return item ? `#/inbox/${encodeURIComponent(item)}` : "#/inbox";
}

/** The approval page for a proposal; assistants link here. */
export function proposalHref(id: string): string {
  return `#/proposal/${encodeURIComponent(id)}`;
}

export function routeHref(route: Route): string {
  switch (route.name) {
    case "home":
      return "#/";
    case "page":
      return pageHref(route.key);
    case "topic":
      return topicHref(route.slug);
    case "topics":
      return topicsHref(route.hierarchy);
    case "guide":
      return guideHref(route.id);
    case "inbox":
      return inboxHref(route.item);
    case "proposal":
      return proposalHref(route.id);
    default:
      return `#/${route.name}`;
  }
}

export function parseHash(hash: string): Route {
  const h = hash.replace(/^#\/?/, "");
  const [head, ...rest] = h.split("/");
  const tail = rest.join("/");
  const dec = (s: string) => {
    try {
      return decodeURIComponent(s);
    } catch {
      return s;
    }
  };
  switch (head) {
    case "page":
      return tail ? { name: "page", key: dec(tail) } : { name: "home" };
    case "topic":
      return tail ? { name: "topic", slug: dec(tail) } : { name: "topics" };
    case "inbox":
      return tail ? { name: "inbox", item: dec(tail) } : { name: "inbox" };
    case "proposal":
      return tail ? { name: "proposal", id: dec(tail) } : { name: "inbox" };
    case "topics":
      return tail ? { name: "topics", hierarchy: dec(tail) } : { name: "topics" };
    case "guide":
      return tail ? { name: "guide", id: dec(tail) } : { name: "home" };
    case "graph":
    case "layers":
    case "context":
    case "contribute":
    case "tools":
    case "usage":
    case "agents":
      return { name: head };
    default:
      return { name: "home" };
  }
}
