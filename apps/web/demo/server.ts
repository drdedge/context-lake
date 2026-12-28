/**
 * The lake's API for the demo, in the page. It plays back what the real server said about the invented firm
 * (data.json, made by build_data.py) and works out the rest from what the visitor has done since it opened.
 */
import type { ChangeItemDTO, ChangeSetDTO, ClaimDTO, EntityDTO, EntitySummaryDTO, FieldChangeDTO, HierarchyTopicDTO, MemoryDTO, ProposalDTO, ProposalDecision, WikiPageDTO, WikiSectionDTO } from "../src/types/api";
import { typeLabel } from "../src/utils/labels";
import { entryText, tidy, wordsOf, type RecordFields } from "../src/utils/records";
import { plainText } from "../src/utils/wikiLinks";

type Json = any; // recorded answers, in whatever shape the server gave them
type Paths = Record<string, number>;
interface Queue { awaiting: Json[]; changes: ChangeSetDTO[] }
export interface DemoData {
  built: string;
  proposal: { asked: ProposalDTO; listed: Json; done: ProposalDTO; change: Record<string, string>; refused: string };
  queue: { before: Record<string, Queue>; after: Record<string, Queue> };
  start: Record<string, Paths>;
  states: Record<string, Record<string, Paths>>;
  bodies: Json[];
}
interface Answer { status: number; body: Json }
/** A change in the queue, and what approving it does. */
interface Entry { change: ChangeSetDTO; /** the proposal item it came from */ item?: string; page?: EntityDTO; claim?: { id: string; value: string }; words?: Array<[string, string]> }

export const PRIYA = "user:priya";
export const OWEN = "user:owen";
const NAMES: Record<string, string> = { [PRIYA]: "Priya Anand", [OWEN]: "Owen Hartley" };

const ok = (body: Json, status = 200): Answer => ({ status, body });
const no = (status: number, code: string, message: string): Answer => ({ status, body: { error: { code, message } } });
const MISSING = no(404, "not_found", "There is nothing here in the demo.");
const LEFT_OUT = no(422, "not_in_demo", "This step is not part of the demo. It works in the real wiki.");

const copy = <T,>(value: T): T => structuredClone(value);
const slug = (text: string) => text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
const now = () => new Date().toISOString();
const topicsOf = (e: EntityDTO) => ((e.attributes?.topics as string[] | undefined) ?? []).slice();

const MOVES = /\b(AUM|assets under management|NAV|net asset value|performance|returns?|IRR|yield|exposure|leverage)\b[^.;\n]{0,60}?(?:[$£€]\s?\d|\b\d[\d,.]*\s?(?:%|(?:bps|x|m|mn|bn|million|billion)\b))/i;

/** The lake refuses a figure that keeps changing, and says where to find it instead. */
export function movingFigure(text: string, recorded: string): string | null {
  const name = MOVES.exec(text)?.[1];
  if (!name) return null;
  if (/^(AUM|assets under)/i.test(name)) return recorded;
  const refused = recorded.replace("(AUM)", `(${name})`);
  return /^(NAV|net asset)/i.test(name) ? refused : refused.replace(/ Point to the source.*$/, " Point to the source instead.");
}

/** A record as the sections of its page, in the server's words (records.py, sections). */
export function recordSections(record: RecordFields, link: (value: unknown) => string): WikiSectionDTO[] {
  const out: WikiSectionDTO[] = [];
  const add = (title: string, kind: string, lines: string[]) => {
    const kept = lines.filter(Boolean);
    if (kept.length > 0) out.push({ id: slug(title), title, kind, text: null, statements: kept.map((text) => ({ text, cites: [], status: null, link: null })), mermaid: null });
  };
  const fact = (label: string, key: string) => (record[key] ? `${label}: ${typeof record[key] === "object" ? link(record[key]) : wordsOf(record[key])}` : "");
  const rows = (key: string) => ((record[key] as unknown[] | undefined) ?? []).map((row) => entryText(key, row, link));
  const figures = () => {
    const main = (row: unknown) => {
      const { main: isMain, name, unit, ...rest } = row as Json;
      return entryText("figures", isMain ? { ...rest, name: `${name}${unit ? ` (${unit})` : ""}, main source` } : row, link);
    };
    return ((record.figures as unknown[] | undefined) ?? []).map(main);
  };
  switch (record.kind) {
    case "system":
      add("At a glance", "facts", [fact("Owner", "owner"), fact("Address", "url"), fact("How to get access", "access")]);
      break;
    case "data_source":
      add("Where to get it", "facts", [
        fact("Location", "location"), fact("System", "system"), fact("How to get it", "how_to_get"), fact("Which date to ask for", "as_of_rule"),
        fact("Refreshed", "refresh"), fact("Owner", "owner"), fact("Contact", "contact"), fact("How to get access", "access"), fact("Last checked", "last_checked"),
      ]);
      add("Figures it holds", "record", figures());
      break;
    case "sop":
      add("At a glance", "facts", [fact("Starts when", "trigger"), fact("How often", "frequency"), fact("Owner", "owner"), fact("Approved by", "approver")]);
      add("What you need", "record", rows("inputs"));
      add("Steps", "steps", rows("steps").map((text, i) => `${i + 1}. ${text}`));
      add("What it produces", "record", rows("outputs"));
      add("Exceptions", "record", rows("exceptions"));
      add("Teams that follow it", "record", rows("followed_by"));
      break;
    case "profile":
      add("Role", "record", record.role ? [wordsOf(record.role)] : []);
      add("Responsibilities", "record", rows("responsibilities"));
      add("Requests that come in", "record", rows("requests"));
      add("Works with", "record", rows("works_with"));
      add("Systems", "record", rows("systems"));
      add("Data sources", "record", rows("data_sources"));
      break;
  }
  return out;
}
const RECORD_SECTIONS = new Set(["At a glance", "Where to get it", "Figures it holds", "What you need", "Steps", "What it produces", "Exceptions", "Teams that follow it", "Role", "Responsibilities", "Requests that come in", "Works with", "Systems", "Data sources"].map(slug));

/** The fields that differ, as the server lists them. */
function changesBetween(before: EntityDTO | null, after: EntityDTO): FieldChangeDTO[] {
  const flat = (e: EntityDTO | null): Record<string, unknown> => {
    if (!e) return {};
    const { record, ...rest } = (e.attributes ?? {}) as Record<string, unknown>;
    return {
      description: e.description,
      ...Object.fromEntries(Object.entries(rest).map(([k, v]) => [`attributes.${k}`, v])),
      ...Object.fromEntries(Object.entries((record as RecordFields | undefined) ?? {}).filter(([k]) => k !== "summary").map(([k, v]) => [`attributes.record.${k}`, v])),
    };
  };
  const [a, b] = [flat(before), flat(after)];
  return [...new Set([...Object.keys(a), ...Object.keys(b)])]
    .filter((field) => JSON.stringify(a[field] ?? null) !== JSON.stringify(b[field] ?? null))
    .map((field) => ({ field, kind: a[field] === undefined ? "added" : b[field] === undefined ? "removed" : "changed", old: a[field] ?? null, new: b[field] ?? null }));
}

/** Other pages quote a page's name and summary, so both change there too. */
function renamed(before: EntityDTO, after: EntityDTO): Array<[string, string]> {
  const pairs = [[before.display_name, after.display_name], [before.description, after.description]].map(([a, b]) => [a.replace(/\.$/, ""), b.replace(/\.$/, "")] as [string, string]);
  return pairs.filter(([a, b]) => a.length > 10 && b && a !== b);
}

export class DemoServer {
  /** Who the visitor is. */
  user = PRIYA;
  private readonly data: DemoData;
  private readonly approved = new Set<string>();
  private winner: string | null = null;
  private queue: Entry[] = [];
  private proposal: ProposalDTO;
  private readonly pages = new Map<string, EntityDTO>();
  private readonly added = new Set<string>();
  private readonly claims = new Map<string, string>();
  private words: Array<[string, string]> = [];
  private readonly notes: Record<string, MemoryDTO[]> = {};
  private readonly watching: Record<string, Json> = {};
  /** Pages people asked for that no steward has closed yet. */
  private wanted: ClaimDTO[] = [];
  private counter = 0;

  /** `text` is data.json. What was recorded on the day it was built reads as today. */
  constructor(text: string, today = now().slice(0, 10)) {
    const built = /"built":"([\d-]{10})"/.exec(text)?.[1];
    this.data = JSON.parse(built ? text.replaceAll(built, today) : text) as DemoData;
    this.proposal = copy(this.data.proposal.asked);
    this.queue = this.data.queue.before[OWEN].changes.map((change) => ({ change: copy(change), page: change.items[0].after as unknown as EntityDTO }));
    const saved = this.data.proposal.done.items.find((i) => i.personal || i.kind === "note")?.label;
    for (const who of [PRIYA, OWEN]) {
      this.notes[who] = this.recorded("/api/v1/memory/notes", who).items.filter((n: MemoryDTO) => n.key !== saved);
      this.watching[who] = this.recorded("/api/v1/memory/watchlist", who);
    }
  }

  get refusedFigure(): string {
    return this.data.proposal.refused;
  }
  get proposalId(): string {
    return this.data.proposal.asked.proposal_id;
  }

  // -- what was recorded, for the decisions made so far ---------------------------------------------------------

  private recorded(path: string, who = this.user): Json {
    const name = [...[...this.approved].sort(), ...(this.winner ? [this.winner] : [])].join(",");
    const index = this.data.states[name]?.[who]?.[path] ?? this.data.start[who][path];
    if (index === undefined) return undefined;
    if (this.words.length === 0) return copy(this.data.bodies[index]);
    const inJson = (s: string) => JSON.stringify(s).slice(1, -1);
    return JSON.parse(this.words.reduce((text, [from, to]) => text.replaceAll(inJson(from), inJson(to)), JSON.stringify(this.data.bodies[index])));
  }

  private mayRead(e: EntityDTO): boolean {
    const groups = this.recorded("/api/v1/me").groups as string[];
    return (e.read_acl_groups ?? []).some((g) => groups.includes(g));
  }

  private entities(): { items: EntitySummaryDTO[]; total: number } {
    const res = this.recorded("/api/v1/entities?limit=500");
    const known = new Set(res.items.map((e: EntitySummaryDTO) => e.canonical_key));
    res.items = res.items.map((e: EntitySummaryDTO) => {
      const mine = this.pages.get(e.canonical_key);
      return mine ? { ...e, display_name: mine.display_name, description: mine.description, topics: topicsOf(mine).map((t) => (e.topics?.[0]?.startsWith("topic:") ? `topic:${t}` : t)) } : e;
    });
    for (const e of this.pages.values()) if (!known.has(e.canonical_key) && this.added.has(e.canonical_key) && this.mayRead(e)) res.items.push({ ...e, topics: topicsOf(e), edge_count: 0, has_conflict: false });
    res.total = res.items.length;
    return res;
  }

  private find(key: string): EntitySummaryDTO | undefined {
    return this.entities().items.find((e) => e.canonical_key === key || e.entity_id === key);
  }

  private topicList(): Json[] {
    return this.recorded("/api/v1/topics").topics;
  }

  private detail(key: string): Json {
    const known = this.find(key);
    if (!known) return undefined;
    const mine = this.pages.get(known.canonical_key);
    const out = this.recorded(`/api/v1/entities/${encodeURIComponent(known.canonical_key)}`) ??
      { entity: mine, identifiers: [], lineage: [], facts: [], directives: [], conflicts: [], positions: [], coverages: [], skill_bindings: [], topics: [], backlinks: [], receipt_id: "demo" };
    if (mine) {
      out.entity = { ...out.entity, ...mine };
      out.topics = this.topicList().filter((t) => topicsOf(mine).includes(t.slug));
    }
    const now = (c: ClaimDTO) => (this.claims.has(c.claim_id) ? { ...c, object_value: this.claims.get(c.claim_id)! } : c);
    out.facts = out.facts.map(now);
    out.conflicts = out.conflicts.map((c: Json) => ({ ...c, claims: c.claims?.map(now) }));
    return out;
  }

  private link = (value: unknown): string => {
    const ref = value as { ref?: string; name?: string } | string | null;
    if (!ref || typeof ref === "string") return wordsOf(ref);
    const page = this.entities().items.find((e) => (ref.ref ? e.canonical_key === ref.ref : e.display_name.toLowerCase() === ref.name?.toLowerCase()));
    return page ? `[[${page.canonical_key}|${ref.name ?? page.display_name}]]` : (ref.name ?? "");
  };

  private wiki(key: string): { page: WikiPageDTO } | undefined {
    const known = this.find(key);
    if (!known) return undefined;
    const mine = this.pages.get(known.canonical_key);
    const page: WikiPageDTO = this.recorded(`/api/v1/wiki/pages/${encodeURIComponent(known.canonical_key)}`)?.page ?? {
      entity_id: known.entity_id, canonical_key: known.canonical_key, title: known.display_name, entity_type: known.entity_type, side: "public_side", template_id: "default",
      sections: [], citations: [], narrator: "deterministic", fingerprint: "", narration_cached: false, generated_at: "",
    };
    const record = mine?.attributes?.record as RecordFields | undefined;
    if (mine) page.title = mine.display_name;
    if (record) page.sections = [...page.sections.filter((s) => s.kind === "overview"), ...recordSections(record, this.link), ...page.sections.filter((s) => s.kind !== "overview" && !RECORD_SECTIONS.has(s.id))];
    for (const c of page.citations) {
      const [was, is] = [this.claimWas(c.claim_id), this.claims.get(c.claim_id)];
      if (was && is) for (const s of page.sections) for (const st of s.statements) if (st.cites.includes(c.n)) st.text = st.text.replace(was, is);
    }
    return { page };
  }

  private allClaims(): ClaimDTO[] {
    return this.entities().items.flatMap((e) => this.recorded(`/api/v1/entities/${encodeURIComponent(e.canonical_key)}`)?.facts ?? []);
  }
  private claimWas(id: string): string | undefined {
    return this.claims.has(id) ? this.allClaims().find((c) => c.claim_id === id)?.object_value : undefined;
  }

  // -- topics ------------------------------------------------------------------------------------------------

  /** Pages a visitor filed differently change the counts and lists, so they are worked out again. */
  private get refiled(): boolean {
    return this.pages.size > 0;
  }

  private hierarchies(): Json {
    const res = this.recorded("/api/v1/hierarchies");
    if (!this.refiled) return res;
    const filed = this.entities().items.map((e) => new Set((e.topics ?? []).map((t) => t.replace(/^topic:/, ""))));
    const count = (t: HierarchyTopicDTO): Set<string> => {
      const inside = new Set([t.id, ...t.children.flatMap((c) => [...count(c)])]);
      t.pages = filed.filter((topics) => [...topics].some((x) => inside.has(x))).length;
      return inside;
    };
    for (const h of res.hierarchies) h.topics.forEach(count);
    return res;
  }

  /** A topic and everything under it. */
  private inside(id: string): Set<string> {
    const all = this.recorded("/api/v1/hierarchies").hierarchies.flatMap((h: Json) => h.topics) as HierarchyTopicDTO[];
    const walk = (t: HierarchyTopicDTO, within: boolean): string[] => [...(within || t.id === id ? [t.id] : []), ...t.children.flatMap((c) => walk(c, within || t.id === id))];
    return new Set(all.flatMap((t) => walk(t, false)));
  }

  private filedUnder(ids: string): EntitySummaryDTO[] {
    const wanted = ids.split(",").map((id) => this.inside(id));
    return this.entities().items.filter((e) => wanted.every((set) => (e.topics ?? []).some((t) => set.has(t.replace(/^topic:/, "")))));
  }

  private topicItems(id: string): Json {
    const res = this.recorded(`/api/v1/topics/${id}/items`);
    if (res && this.refiled) res.entities = this.entities().items.filter((e) => (e.topics ?? []).some((t) => t.replace(/^topic:/, "") === id));
    return res;
  }

  private topicContents(id: string): Json {
    const res = this.recorded(`/api/v1/topics/${id}/contents`) ?? (this.refiled && { topic: this.topicList().find((t) => t.slug === id), sections: [] });
    if (!res || !this.refiled) return res || undefined;
    const kept = (res.sections as WikiSectionDTO[]).filter((s) => ["guides", "subtopics", "topics", "topics-inside"].includes(s.id) || s.statements.some((st) => st.link?.startsWith("topic:")));
    const groups = new Map<string, EntitySummaryDTO[]>();
    for (const e of this.topicItems(id).entities as EntitySummaryDTO[]) groups.set(e.entity_type, [...(groups.get(e.entity_type) ?? []), e]);
    res.sections = [...kept, ...[...groups].map(([type, pages]) => ({
      id: slug(type), title: `${typeLabel(type)}${pages.length > 1 ? "s" : ""}`, kind: "contents", text: null, mermaid: null,
      statements: pages.map((p) => ({ text: `[[${p.canonical_key}]] ${p.display_name}: ${p.description}`, cites: [], status: null, link: p.canonical_key })),
    }))];
    return res.sections.length > 0 ? res : undefined;
  }

  // -- search and graph ----------------------------------------------------------------------------------------

  private search(q: string, limit: number): Json {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const hits: Array<Json & { score: number }> = [];
    const offer = (title: string, names: string[], text: string, hit: Json) => {
      const [head, all] = [[title, ...names].join(" ").toLowerCase(), [title, ...names, text].join(" ").toLowerCase()];
      if (!words.every((w) => all.includes(w))) return;
      const score = words.reduce((n, w) => n + (title.toLowerCase().startsWith(w) ? 5 : head.includes(w) ? 3 : 1), 0);
      hits.push({ title, display_name: title, has_conflict: false, ...hit, score });
    };
    for (const e of this.entities().items) {
      const lines = (this.wiki(e.canonical_key)?.page.sections ?? []).filter((s) => !["overview", "recent_changes", "diagram"].includes(s.kind)).flatMap((s) => s.statements.map((st) => plainText(st.text)));
      const holds = lines.find((l) => words.every((w) => l.toLowerCase().includes(w)));
      offer(e.display_name, e.aliases ?? [], [e.description, ...lines].join(" "), { kind: "entity", id: e.entity_id, canonical_key: e.canonical_key, entity_type: e.entity_type, subtitle: holds ?? e.description, has_conflict: e.has_conflict });
    }
    for (const t of this.topicList()) offer(t.pref_label, t.alt_labels, t.description ?? "", { kind: "topic", id: t.topic_id, canonical_key: t.slug, subtitle: "" });
    for (const path of Object.keys(this.data.start[this.user]).filter((p) => p.startsWith("/api/v1/guides/"))) {
      const g = this.recorded(path).guide;
      offer(g.title, [], g.markdown, { kind: "knowledge_item", id: g.id, subtitle: "" });
    }
    for (const n of this.notes[this.user]) offer(n.key, [], n.content, { kind: "memory", id: n.memory_id, subtitle: n.content });
    hits.sort((a, b) => b.score - a.score || a.title.localeCompare(b.title));
    return { hits: hits.slice(0, limit), total: hits.length, receipt_id: "demo" };
  }

  private graph(params: URLSearchParams): Json {
    const res = this.recorded(`/api/v1/graph?lens=${params.get("lens")}`);
    if (!res) return res;
    const focus = params.get("focus_id");
    const topic = params.get("topic")?.replace(/^topic:/, "");
    let keep: Set<string> | null = null;
    if (focus) {
      const start = res.nodes.find((n: Json) => n.id === focus || n.canonical_key === focus)?.id ?? focus;
      const way = params.get("direction") ?? "both";
      keep = new Set([start]);
      for (let hop = Number(params.get("hops") ?? 2); hop > 0; hop--) {
        const seen = new Set(keep);
        for (const e of res.edges) {
          if (way !== "in" && seen.has(e.source)) keep.add(e.target);
          if (way !== "out" && seen.has(e.target)) keep.add(e.source);
        }
      }
    } else if (topic) keep = new Set(this.filedUnder(topic).map((e) => e.entity_id));
    if (keep) {
      const kept = keep;
      res.nodes = res.nodes.filter((n: Json) => kept.has(n.id));
      res.edges = res.edges.filter((e: Json) => kept.has(e.source) && kept.has(e.target));
      res.stats = { ...res.stats, node_count: res.nodes.length, edge_count: res.edges.length };
    }
    res.data_epoch = this.counter;
    return res;
  }

  // -- changes -------------------------------------------------------------------------------------------------

  private see(change: ChangeSetDTO): ChangeSetDTO {
    return { ...copy(change), can_approve: this.user === OWEN && change.status === "proposed" };
  }

  /** File a change. It is saved at once when a steward made it and nothing says it must wait. */
  private file(entry: Omit<Entry, "change">, title: string, reason: string, item: Partial<ChangeItemDTO>, wait = false): ChangeSetDTO {
    const at = now();
    const change: ChangeSetDTO = {
      change_id: `cs-demo-${++this.counter}`, title, reason, notes: [], kind: "change", source: "ui", author_id: this.user, author_name: NAMES[this.user], agent_id: null, run_id: null,
      status: "proposed", approval: "review", rule_ids: [], approvers: ["steward"], min_approvals: 1, approvals: [], created_at: at, merged_at: null, reverts_change_id: null, reverted_by_change_id: null, error: null, can_approve: false,
      items: [{ seq: 0, record_type: "entity", op: "upsert", record_id: null, label: title, before_version: 1, applied_version: null, rule_id: null, ...item }],
    };
    const filed = { ...entry, change };
    this.queue.push(filed);
    if (this.user === OWEN && !wait) this.merge(filed);
    return this.see(change);
  }

  private merge(entry: Entry): void {
    entry.change.status = "merged";
    entry.change.merged_at = now();
    if (entry.words) this.words.push(...entry.words);
    if (entry.item) {
      this.approved.add(entry.item);
      const item = this.proposal.items.find((i) => i.change_set_id === entry.change.change_id);
      if (item) item.status = "saved";
    }
    if (entry.page) {
      if (entry.change.items[0].before_version === null && !entry.item) this.added.add(entry.page.canonical_key);
      this.pages.set(entry.page.canonical_key, entry.page);
    }
    if (entry.claim) this.claims.set(entry.claim.id, entry.claim.value);
  }

  private decide(id: string, verb: string, comment: string): Answer {
    const entry = this.queue.find((e) => e.change.change_id === id);
    if (!entry) return MISSING;
    const { change } = entry;
    if (change.status !== "proposed") return no(409, "conflict", "This has already been decided.");
    if (this.user !== OWEN && !(verb === "reject" && change.author_id === this.user)) return no(403, "forbidden", "A steward decides this.");
    change.approvals.push({ approver_id: this.user, approver_name: NAMES[this.user], decision: verb === "approve" ? "approve" : "reject", comment, at: now() });
    if (verb === "approve") this.merge(entry);
    else {
      change.status = "rejected";
      const item = this.proposal.items.find((i) => i.change_set_id === id);
      if (item) item.status = "turned_down_by_steward";
    }
    return ok({ change_set: this.see(change) });
  }

  private editPage(id: string, payload: Json, title: string, reason: string, wait = false): Answer {
    const key = this.find(id)?.canonical_key;
    if (!key) return MISSING;
    const before = this.detail(key).entity as EntityDTO;
    const record = payload.attributes?.record as RecordFields | undefined;
    const refused = movingFigure(JSON.stringify([payload.description, record]), this.refusedFigure);
    if (refused) return no(422, "validation_error", refused);
    const after: EntityDTO = { ...before, ...payload, attributes: { ...before.attributes, ...payload.attributes }, updated_at: now() };
    return ok({ change_set: this.file({ page: after, words: renamed(before, after) }, title, reason, { record_id: before.entity_id, changes: changesBetween(before, after), after: after as unknown as Record<string, unknown> }, wait) }, 201);
  }

  private newPage(b: { title: string; summary: string; kind: string; unit_id: string; topics?: string[] }): Answer {
    const refused = movingFigure(`${b.title}. ${b.summary}`, this.refusedFigure);
    if (refused) return no(422, "validation_error", refused);
    const key = `${b.kind}:${slug(b.title)}`;
    if (this.find(key)) return no(422, "validation_error", "There is already a page with that title.");
    const readers = [b.unit_id === "firm" ? "firm-all" : `unit:${b.unit_id}`];
    const page: EntityDTO = {
      entity_id: `ent-${slug(key)}`, entity_type: b.kind, canonical_key: key, display_name: b.title, aliases: [], description: b.summary, owner_group: "fund-stewards", wall_side: "public_side",
      read_acl_groups: readers, write_acl_groups: ["fund-stewards"], attributes: { home_unit_id: b.unit_id, topics: b.topics ?? [] }, status: "active", created_at: now(), updated_at: now(),
    };
    return ok({ change_set: this.file({ page }, `New page: ${b.title}`, "", { record_id: page.entity_id, before_version: null, after: page as unknown as Record<string, unknown> }, true) }, 202);
  }

  private askForPage(b: { words: string; unit_id: string }): Answer {
    const home = this.recorded("/api/v1/new-page").homes.find((h: Json) => h.unit_id === b.unit_id);
    if (!home) return no(403, "forbidden", "You can only ask your own teams, where a steward can read it");
    const words = b.words.replace(/[[\]]/g, " ").trim().replace(/\s+/g, " ");
    if (!words) return no(422, "validation_error", "Say what the page should be about");
    if (movingFigure(words, this.refusedFigure)) return no(422, "validation_error", "Leave figures out: say what the page should be about");
    if (!this.wanted.some((c) => c.scope_id === b.unit_id && c.object_value.toLowerCase() === words.toLowerCase())) {
      const page = this.find(`unit:${b.unit_id}`);
      const id = `clm-demo-${++this.counter}`;
      this.wanted.unshift({
        claim_id: id, subject_id: page?.entity_id ?? b.unit_id, subject_canonical_key: page?.canonical_key, subject_display_name: home.name, predicate: "page_request", object_value: words,
        context_purpose: `page-request:${id}`, scope_type: home.kind, scope_id: b.unit_id, channel: "fact", epistemic_status: "unverified_observation", is_mandatory: false,
        provenance: { source_system: "web:page-request", excerpt: `Asked for by ${NAMES[this.user]}` } as ClaimDTO["provenance"], valid_from: now(), recorded_at: now(), created_by: this.user, evidence_redacted: false,
      });
    }
    return ok({ sent: true }, 201);
  }

  /** What waits to be checked: the recorded facts and the pages asked for in the visitor's own units. */
  private unverified(): Json {
    const res = this.recorded("/api/v1/inbox");
    const units = new Set(this.recorded("/api/v1/me").units.map((u: Json) => u.unit_id));
    res.items = [...this.wanted.filter((c) => units.has(c.scope_id)).map(copy), ...res.items];
    return res;
  }

  private editClaim(id: string, value: string, title: string, reason: string): Answer {
    const claim = this.allClaims().find((c) => c.claim_id === id);
    if (!claim) return MISSING;
    const refused = movingFigure(`${claim.predicate.replaceAll("_", " ")}: ${value}`, this.refusedFigure);
    if (refused) return no(422, "validation_error", refused);
    const old = this.claims.get(id) ?? claim.object_value;
    const change = this.file({ claim: { id, value } }, title, reason, {
      record_type: "claim", op: "claim_update", record_id: id, after: { ...claim, object_value: value }, redline: [{ op: "delete", text: old }, { op: "insert", text: value }],
    });
    return ok({ change_set: change, claim: { ...claim, object_value: value }, data_epoch: this.counter }, 201);
  }

  // -- what the assistant asked for ------------------------------------------------------------------------------

  private approveProposal(decisions: ProposalDecision[]): Answer {
    if (this.proposal.status !== "waiting_for_you") return no(409, "conflict", "This has already been decided.");
    const { done, change } = this.data.proposal;
    for (const d of decisions) {
      const refused = d.include ? movingFigure(JSON.stringify([d.title, d.text, d.fields]), this.refusedFigure) : null;
      if (refused) return no(422, "validation_error", refused);
    }
    const items = this.proposal.items.map((item) => {
      const d = decisions.find((x) => x.key === item.key);
      const base = { key: item.key, kind: item.kind, to: item.to, label: d?.title || wordsOf(d?.fields?.name) || (item.title ? item.title : d?.text || item.text) };
      if (!d?.include) return { ...base, status: "declined" };
      const text = d.text ?? item.text ?? "";
      if (item.kind === "note") {
        this.saveNote({ key: d.title ?? item.title ?? item.key, content: text, memory_type: "note", origin: "mcp" });
        return { ...base, status: "saved" };
      }
      const id = change[item.key];
      const sent = copy(this.data.queue.after[OWEN].changes.find((c) => c.change_id === id)!);
      sent.created_at = now();
      const entry: Entry = { change: sent, item: item.key };
      const after = sent.items[0].after as Json;
      if (d.fields) {
        const was = copy(after) as EntityDTO;
        const record: RecordFields = { ...(tidy(d.fields) as RecordFields), kind: after.attributes.record.kind };
        Object.assign(after, { display_name: wordsOf(record.name) || after.display_name, description: wordsOf(record.summary), attributes: { ...after.attributes, record } });
        entry.page = after as EntityDTO;
        entry.words = renamed(was, entry.page);
        sent.title = sent.title.replace(/: .*$/, `: ${after.display_name}`);
      } else if (d.text !== undefined && item.text && d.text !== item.text) {
        after.object_value = d.text;
        entry.words = [[item.text, d.text]];
        sent.title = `New fact: ${d.text}`.slice(0, 80);
      }
      this.queue.push(entry);
      return { ...base, status: "waiting_for_steward", change_set_id: id };
    });
    this.proposal = { ...copy(done), items };
    return ok(copy(this.proposal));
  }

  private saveNote(note: Partial<MemoryDTO>, id?: string): MemoryDTO {
    const list = this.notes[this.user];
    const old = list.find((n) => n.memory_id === id);
    const saved: MemoryDTO = { memory_id: `note-demo-${++this.counter}`, scope_type: "user", key: "", content: "", tags: [], linked_entity_ids: [], linked_topic_ids: [], created_at: now(), ...old, ...note, updated_at: now() };
    this.notes[this.user] = old ? list.map((n) => (n === old ? saved : n)) : [saved, ...list];
    return saved;
  }

  private history(kind: string, id: string): Json {
    const res = this.recorded(`/api/v1/history/${kind}/${encodeURIComponent(id)}`) ?? { record_type: kind, record_id: id, label: id, head_version: null, versions: [], proposals: [] };
    for (const { change, item } of this.queue) {
      if (kind !== "entity" || item || change.items[0].record_id !== id) continue;
      if (change.status === "proposed") res.proposals.push({ change_id: change.change_id, title: change.title, status: "proposed", base_version: res.head_version, author_name: change.author_name, source: change.source, created_at: change.created_at, approvers: change.approvers, approvals: [] });
      if (change.status !== "merged") continue;
      res.head_version = (res.head_version ?? 0) + 1;
      for (const v of res.versions) v.is_head = false;
      res.versions.unshift({
        version_no: res.head_version, op: change.items[0].before_version === null ? "create" : "update", recorded_at: change.merged_at, label: change.title, change_id: change.change_id, title: change.title, reason: change.reason,
        author_id: change.author_id, author_name: change.author_name, source: change.source, agent_id: null, run_id: null, kind: "change", approvals: change.approvals, reverted_by_change_id: null, reverts_change_id: null, is_head: true,
      });
    }
    return res;
  }

  private diff(kind: string, id: string, to: number | null): Json {
    const path = `/api/v1/history/${kind}/${encodeURIComponent(id)}`;
    const recorded = this.recorded(`${path}/diff`);
    const version = this.history(kind, id).versions.find((v: Json) => (to === null ? v.is_head : v.version_no === to));
    const entry = this.queue.find((e) => e.change.change_id === version?.change_id && !e.item);
    if (entry) {
      const fresh = entry.change.items[0].before_version === null;
      return { record_type: kind, record_id: id, from_version: fresh ? null : version.version_no - 1, to_version: version.version_no, restricted: false, message: null, changes: entry.change.items[0].changes ?? [], redline: [], text_field: null };
    }
    if (recorded && (to === null || recorded.to_version === to)) return recorded;
    return { record_type: kind, record_id: id, from_version: null, to_version: to ?? 1, restricted: false, message: null, changes: [], redline: [{ op: "equal", text: "This is how the page started." }], text_field: null };
  }

  // -- the routes ------------------------------------------------------------------------------------------------

  answer(method: string, url: string, body: Json = {}): Answer {
    const at = new URL(url, "http://demo");
    const path = at.pathname.replace(/^.*?(?=\/(?:api\/v1|healthz)(?:\/|$))/, "");
    const parts = path.replace(/^\/api\/v1\//, "").split("/").map(decodeURIComponent);
    const [area, id = "", verb = ""] = parts;
    const found = (value: Json) => (value === undefined || value === false ? MISSING : ok(value));
    const get = method === "GET";

    switch (area) {
      case "personas":
        return no(404, "not_found", "The bar above the wiki changes who you are."); // so the wiki hides its own list of people
      case "entities":
        return found(id ? this.detail(id) : this.entities());
      case "wiki":
        if (verb) return found(this.wiki(verb));
        return ok(((pages) => ({ total: pages.length, groups: [{ pages: pages.map((p) => ({ canonical_key: p.canonical_key, title: p.display_name })) }] }))(this.filedUnder(at.searchParams.get("topics") ?? "")));
      case "search":
        return ok(this.search(at.searchParams.get("q") ?? "", Number(at.searchParams.get("limit") ?? 20)));
      case "graph":
        return found(this.graph(at.searchParams));
      case "hierarchies":
        return ok(this.hierarchies());
      case "topics":
        if (!get) return LEFT_OUT;
        return id ? found(verb === "items" ? this.topicItems(id) : this.topicContents(id)) : ok(this.recorded("/api/v1/topics"));
      case "proposals": {
        const mine = this.user === PRIYA;
        if (!id) return ok({ proposals: mine && this.proposal.status === "waiting_for_you" ? [this.data.proposal.listed] : [] });
        if (!mine || id !== this.proposal.proposal_id) return MISSING;
        if (get) return ok(copy(this.proposal));
        return this.approveProposal(verb === "approve" ? body.items : this.proposal.items.map((i) => ({ key: i.key, include: false })));
      }
      case "change-sets": {
        if (get && id) {
          const entry = this.queue.find((e) => e.change.change_id === id);
          return entry ? ok({ change_set: this.see(entry.change) }) : MISSING;
        }
        if (get) {
          const wanted = (at.searchParams.get("status") ?? "").split(",");
          return ok({ change_sets: this.queue.filter((e) => e.change.author_id === this.user && wanted.includes(e.change.status)).map((e) => ({ ...this.see(e.change), item_count: e.change.items.length })) });
        }
        if (id) return verb === "revert" ? LEFT_OUT : this.decide(id, verb, body.comment ?? "");
        const [item] = body.items;
        if (item.op === "claim_update") return this.editClaim(item.payload.claim_id, item.payload.object_value, body.title, body.reason);
        return this.editPage(item.record_id, item.payload, body.title, body.reason);
      }
      case "filing":
        return this.editPage(id, { attributes: { topics: body.topics } }, `File ${this.find(id)?.display_name ?? "page"} under topics`, "");
      case "new-page":
        return get ? found(this.recorded(path)) : this.newPage(body);
      case "page-requests":
        return this.askForPage(body);
      case "inbox": {
        if (get) return ok(this.unverified());
        const asked = this.wanted.find((c) => c.claim_id === id);
        if (!asked || verb !== "reject") return LEFT_OUT;
        if (this.user !== OWEN) return no(403, "forbidden", "A steward decides this.");
        this.wanted = this.wanted.filter((c) => c !== asked);
        return ok({ claim: { ...copy(asked), epistemic_status: "revoked" }, data_epoch: ++this.counter });
      }
      case "claims":
        return method === "PATCH" ? this.editClaim(id, body.object_value, "Change a fact", body.rationale ?? "") : LEFT_OUT;
      case "curation": {
        if (!get) return LEFT_OUT;
        const waiting = this.user === OWEN ? this.queue.filter((e) => e.change.status === "proposed").map((e) => this.see(e.change)).reverse() : [];
        return ok({
          suggestions: [], conflicts: [], recent_auto_merges: [], // the web app reads disagreements from /conflicts
          awaiting_approval: waiting.map((c) => ({ change_set_id: c.change_id, title: c.title, author_id: c.author_id, author_name: c.author_name, source: c.source, rule_ids: c.rule_ids, created_at: c.created_at, can_approve: true, approve_via: "web", web_url: `#/inbox/${c.change_id}` })),
        });
      }
      case "conflicts": {
        if (get) return found(this.recorded("/api/v1/conflicts"));
        if (this.user !== OWEN) return no(403, "forbidden", "A steward decides this.");
        this.winner = body.winning_claim_id;
        return ok({ conflict: null, approved_claim: null, affected_skills: [], data_epoch: ++this.counter });
      }
      case "memory": {
        if (id === "watchlist") {
          if (!get) this.watching[this.user] = { ...this.watching[this.user], ...body };
          return ok(copy(this.watching[this.user]));
        }
        if (get) return ok({ memory_enabled: true, items: copy(this.notes[this.user]) });
        if (parts[3] === "compare") {
          const note = this.notes[this.user].find((n) => n.memory_id === verb);
          return ok({ note, matching_firm_claims: [], divergence_summary: "Nothing in the shared wiki says the same or the opposite.", can_promote: false, receipt_id: "demo" });
        }
        if (method === "DELETE") {
          this.notes[this.user] = this.notes[this.user].filter((n) => n.memory_id !== verb);
          return ok({ deleted: true });
        }
        return ok({ memory: this.saveNote(body, verb || undefined) });
      }
      case "history": {
        if (id === "claim-slots") return ok(this.recorded(path.replace(/[^/]+$/, encodeURIComponent(verb))) ?? { slots: [] });
        const to = at.searchParams.get("to");
        return parts.at(-1) === "diff" ? ok(this.diff(id, verb, to ? Number(to) : null)) : ok(this.history(id, verb));
      }
      case "map":
        return found(this.recorded(`/api/v1/map/impact/${encodeURIComponent(verb)}`));
      case "guides":
        return found(this.recorded(`/api/v1/guides/${encodeURIComponent(id)}`));
      default:
        return get ? found(this.recorded(path)) : LEFT_OUT;
    }
  }

  /** Stand in for the network: everything the web app asks of its server is answered here. */
  install(target: { fetch: typeof fetch }): void {
    const network = target.fetch.bind(target);
    target.fetch = async (input, init) => {
      const url = input instanceof Request ? input.url : String(input);
      if (!/\/(api\/v1\/|healthz)/.test(url)) return network(input, init);
      const { status, body } = this.answer(init?.method ?? "GET", url, typeof init?.body === "string" && init.body ? JSON.parse(init.body) : {});
      return new Response(typeof body === "string" ? body : JSON.stringify(body), { status, headers: { "Content-Type": typeof body === "string" ? "text/markdown" : "application/json" } });
    };
  }
}
