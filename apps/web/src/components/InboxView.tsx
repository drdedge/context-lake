import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Check, ChevronRight, Lock, Undo2 } from "lucide-react";
import { agentsApi, api, curationApi, proposalsApi, versionsApi } from "../api/client";
import type {
  AgentFindingDTO,
  EntitySummaryDTO,
  AuthContextState,
  ChangeSetDTO,
  ClaimDTO,
  ConflictSetDTO,
  CurationAutoMergeDTO,
  CurationAwaitingDTO,
  CurationConflictDTO,
  CurationInboxDTO,
  CurationSuggestionDTO,
  PageRefDTO,
  PrincipalMeDTO,
  ProposalSummaryDTO,
  SentChangeDTO,
  ChangeItemDTO,
  SuggestionAction,
} from "../types/api";
import type { RecordFields } from "../utils/records";
import { changeSourceLabel, formatDay, humanize, humanizeInline, suggestionLabel, typeLabel } from "../utils/labels";
import { pageHref, proposalHref } from "../utils/wikiLinks";
import { ChangedFields } from "./ChangedFields";
import { Redline } from "./HistoryPanel";
import { LinkedText } from "./LinkedText";
import { RecordView } from "./RecordFields";
import { Screen } from "./Screen";

interface InboxViewProps {
  /** Pages this person can read, to show names instead of ids. */
  entities: EntitySummaryDTO[];
  auth: AuthContextState;
  me: PrincipalMeDTO | null;
  dataEpoch: number;
  onMutated: () => void;
  /** Suggestion or change-set id from the URL (#/inbox/<id>): scrolled to and highlighted. */
  focusItem?: string;
}

const EMPTY: CurationInboxDTO = { suggestions: [], awaiting_approval: [], conflicts: [], recent_auto_merges: [] };

export function isStewardPrincipal(me: PrincipalMeDTO | null): boolean {
  return Boolean(
    (me?.steward_units?.length ?? 0) > 0 ||
      me?.roles?.includes("fund_steward") ||
      me?.roles?.includes("compliance_reviewer") ||
      me?.groups?.includes("fund-stewards") ||
      me?.groups?.includes("compliance-oversight"),
  );
}

function mergeById<T>(a: T[], b: T[], id: (x: T) => string): T[] {
  const seen = new Set(a.map(id));
  return [...a, ...b.filter((x) => !seen.has(id(x)))];
}

const CORROBORATORS = /^corroborators:(\d+)$/;

/** "3 teammates hold a similar note": counts only, never who (from the "corroborators:N" reason code). */
export function corroborationText(s: Pick<CurationSuggestionDTO, "reason_codes">): string | null {
  const code = (s.reason_codes ?? []).map((r) => CORROBORATORS.exec(r)).find(Boolean);
  const n = code ? Number(code[1]) : 0;
  if (!n) return null;
  return `${n} ${n === 1 ? "teammate holds" : "teammates hold"} a similar note`;
}

/** Plain-language result of accepting a suggestion. */
export function acceptNotice(result: { outcome?: string; approvers?: string[] } | undefined): string {
  if (!result) return "Suggestion accepted";
  if (result.outcome === "auto_merged") return "Done: merged into the shared notes. You can undo it below.";
  if (result.outcome === "awaiting") return "Sent to the stewards for review";
  return "Suggestion accepted";
}

function Section({
  id,
  title,
  count,
  empty,
  testId,
  children,
}: {
  id: string;
  title: string;
  count: number;
  empty: string;
  testId?: string;
  children: ReactNode;
}) {
  return (
    <section
      data-testid={`inbox-${id}`}
      aria-label={title}
      // Lists with something in them come first; empty ones shrink to one line below.
      className={count === 0 ? "order-2 border-t border-line/[0.06]" : "order-1 mb-6"}
    >
      {count === 0 ? (
        <div data-testid={testId} className="flex min-h-8 flex-wrap items-center gap-x-3 px-3">
          <h3 className="w-44 shrink-0 font-medium text-ink-secondary">{title}</h3>
          <p data-testid={`inbox-${id}-empty`} className="text-ink-muted">
            {empty}
          </p>
        </div>
      ) : (
        <>
          <h3 className="flex h-8 items-center gap-2 border-b bg-obsidian-surface px-3 font-semibold text-ink-strong">
            {title}
            <span className="font-normal tabular-nums text-ink-secondary">{count}</span>
          </h3>
          <ul data-testid={testId} className="divide-y divide-line/[0.06] border-b border-line/[0.06]">
            {children}
          </ul>
        </>
      )}
    </section>
  );
}

/** Access groups in words: "everyone in the firm", or the names of teams. */
function readersOf(groups: unknown, entities: EntitySummaryDTO[]): string {
  return ((groups as string[] | undefined) ?? [])
    .map((g) => (g === "firm-all" ? "everyone in the firm" : (entities.find((e) => e.canonical_key === g)?.display_name ?? humanize(g))))
    .join(", ");
}

/** The page an approved change can be seen on. */
function pageOf(change: ChangeSetDTO, entities: EntitySummaryDTO[]): { href: string; title: string } | null {
  const it = change.items[0];
  if (!it?.after) return null;
  if (it.record_type === "entity") return { href: pageHref(String(it.after.canonical_key)), title: String(it.after.display_name) };
  const page = it.record_type === "claim" ? entities.find((e) => e.entity_id === it.after?.subject_id) : undefined;
  return page ? { href: pageHref(page.canonical_key), title: page.display_name } : null;
}

/** A new or changed fact or rule: the words, the page it goes on and who will read it. */
function ClaimPreview({ item, entities }: { item: ChangeItemDTO; entities: EntitySummaryDTO[] }) {
  const claim = item.after ?? {};
  const page = entities.find((e) => e.entity_id === claim.subject_id);
  const readers = readersOf((claim.acl as { read_acl_groups?: string[] } | undefined)?.read_acl_groups, entities);
  return (
    <div className="space-y-1.5">
      {item.before_version === null ? (
        <p className="whitespace-pre-wrap text-ink-primary">{String(claim.object_value ?? "")}</p>
      ) : (
        <Redline segments={item.redline ?? []} />
      )}
      <p className="text-xs text-ink-secondary">
        {claim.channel === "directive" ? "A rule for assistants" : "A fact"}
        {page && (
          <>
            {" "}
            on{" "}
            <a href={pageHref(page.canonical_key)} className="link">
              {page.display_name}
            </a>
          </>
        )}
        {readers && `. Can be read by ${readers}`}.
      </p>
    </div>
  );
}

/** A page that does not exist yet: what it says, and who would be able to read it. */
function NewPagePreview({ page, entities }: { page: Record<string, unknown>; entities: EntitySummaryDTO[] }) {
  const readers = readersOf(page.read_acl_groups, entities);
  const record = (page.attributes as { record?: RecordFields } | undefined)?.record;
  const topics = ((page.attributes as { topics?: string[] } | undefined)?.topics ?? []).map(String);
  return (
    <div className="space-y-1.5">
      <p className="font-medium text-ink-strong">{String(page.display_name ?? "")}</p>
      {record ? <RecordView fields={record} /> : <p className="whitespace-pre-wrap text-ink-primary">{String(page.description ?? "")}</p>}
      <p className="text-xs text-ink-secondary">
        {typeLabel(String(page.entity_type ?? ""))}. Can be read by {readers}
        {page.wall_side === "public_side" ? "" : `, ${humanizeInline(String(page.wall_side))} only`}.
      </p>
      {topics.length > 0 && <p className="text-xs text-ink-secondary">Topics: {topics.map(humanize).join(", ")}</p>}
    </div>
  );
}

function PageRefs({ refs }: { refs: PageRefDTO[] }) {
  return refs.map(({ page, title }, i) => (
    <span key={page}>
      {i > 0 && ", "}
      <a href={pageHref(page)} className="link">
        {title}
      </a>
    </span>
  ));
}

/** What a waiting change would do, loaded when the steward asks to see it. */
function ChangePreview({ auth, changeId, entities }: { auth: AuthContextState; changeId: string; entities: EntitySummaryDTO[] }) {
  const [change, setChange] = useState<ChangeSetDTO | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let cancelled = false;
    versionsApi
      .getChangeSet(auth, changeId)
      .then((c) => !cancelled && setChange(c))
      .catch(() => !cancelled && setFailed(true));
    return () => {
      cancelled = true;
    };
  }, [auth, changeId]);

  if (failed) return <p className="mt-2 text-ink-secondary">The change could not be loaded.</p>;
  if (!change) return <p className="mt-2 text-ink-muted">Loading…</p>;
  return (
    <div data-testid={`change-preview-${changeId}`} className="mb-1 mt-1 max-w-4xl space-y-2 border-l-2 py-1 pl-4">
      {change.items.map((it) =>
        it.record_type === "entity" && it.before_version === null && it.after ? (
          <NewPagePreview key={it.seq} page={it.after} entities={entities} />
        ) : it.record_type === "claim" && it.after ? (
          <ClaimPreview key={it.seq} item={it} entities={entities} />
        ) : it.record_type === "entity" && it.changes?.length ? (
          <ChangedFields key={it.seq} changes={it.changes} />
        ) : it.redline && it.redline.length > 0 ? (
          <Redline key={it.seq} segments={it.redline} />
        ) : (
          <p key={it.seq} className="text-ink-secondary">
            {it.label || "No text change"}
          </p>
        ),
      )}
      {change.agent_reviews?.map((r) => (
        <p key={`${r.agent_name}${r.at}`} className="text-ink-secondary">
          <span className="font-medium text-ink-primary">{r.agent_name} (hosted agent):</span>{" "}
          {r.verdict === "concerns" ? r.note : `Compared it with what is on file and found nothing to question. This is not an approval. ${r.note}`}
          {r.evidence.length > 0 && (
            <>
              {" "}
              See <PageRefs refs={r.evidence} />.
            </>
          )}
        </p>
      ))}
      {change.notes?.map((note) => (
        <p key={note} className="text-ink-secondary">
          <span className="font-medium text-ink-primary">Check:</span> {note}.
        </p>
      ))}
      {change.reason && (
        <p className="text-ink-secondary">
          <span className="font-medium text-ink-primary">Reason:</span> {change.reason}
        </p>
      )}
      {!!change.agent_evidence?.length && (
        <p className="text-ink-secondary">
          <span className="font-medium text-ink-primary">Based on:</span> <PageRefs refs={change.agent_evidence} />
        </p>
      )}
    </div>
  );
}

const SENT_STATUS: Record<string, [string, string]> = {
  proposed: ["Waiting for a steward", "tag-warn"],
  rejected: ["Turned down", "tag-bad"],
  conflict: ["Out of date", "tag-plain"],
  merged: ["Approved", "tag-ok"],
};

/** Waiting, or answered in the last two weeks by someone else. */
export function isNews(c: Pick<SentChangeDTO, "status" | "author_id" | "approvals" | "created_at">, now = Date.now()): boolean {
  if (c.status === "proposed") return true;
  if (c.approvals.some((a) => a.decision === "reject" && a.approver_id === c.author_id)) return false;
  if (c.status === "merged" && !c.approvals.some((a) => a.decision === "approve" && a.approver_id !== c.author_id)) return false;
  return now - Date.parse(c.created_at) < 14 * 86_400_000;
}

const btnPrimary = "btn btn-secondary";
const btnQuiet = "btn btn-quiet";
/** What it is on the left, what you can do about it on the right; details open underneath. */
const rowBase = "scroll-mt-4 px-3 py-2 outline-none";
const rowMain = "flex flex-wrap items-start gap-x-4 gap-y-1";
const rowText = "min-w-0 flex-1 basis-80 py-1";
const rowActions = "ml-auto flex shrink-0 flex-wrap items-center justify-end gap-1";

/** The line below the title already says how many teammates hold it. */
export function shortSummary(summary: string, corroboration: string | null): string {
  if (!corroboration || !summary.toLowerCase().startsWith(`${corroboration.toLowerCase()}; `)) return summary;
  const rest = summary.slice(corroboration.length + 2);
  return rest[0].toUpperCase() + rest.slice(1);
}

/** "Auto-merged into Credit: Promote to team Credit: Monthly packs are published" -> what was added. The line below says where. */
export function addedText(summary: string): string {
  return summary.replace(/^Auto-merged into [^:]+: /, "").replace(/^Promote to (?:team|business unit|firm)[^:]*: /, "");
}

function PreviewToggle({ id, open, onToggle }: { id?: string; open: boolean; onToggle: () => void }) {
  return (
    <button type="button" aria-expanded={open} data-testid={id} onClick={onToggle} className={btnQuiet}>
      <ChevronRight className={`h-3 w-3 transition-transform ${open ? "rotate-90" : ""}`} aria-hidden="true" />
      {open ? "Hide the change" : "See the change"}
    </button>
  );
}

export function InboxView({ auth, me, entities, dataEpoch, onMutated, focusItem }: InboxViewProps) {
  const steward = isStewardPrincipal(me);
  const [inbox, setInbox] = useState<CurationInboxDTO>(EMPTY);
  const [proposed, setProposed] = useState<ProposalSummaryDTO[]>([]);
  const [sent, setSent] = useState<SentChangeDTO[]>([]);
  /** The change being turned down, and why. */
  const [refusing, setRefusing] = useState<{ id: string; why: string } | null>(null);
  const [findings, setFindings] = useState<AgentFindingDTO[]>([]);
  const [quarantine, setQuarantine] = useState<ClaimDTO[]>([]);
  const [conflictPages, setConflictPages] = useState<ReadonlyMap<string, ConflictSetDTO>>(new Map());
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<ReactNode>(null);
  const [error, setError] = useState<string | null>(null);
  const [previews, setPreviews] = useState<ReadonlySet<string>>(new Set());
  const focused = useRef<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setProposed(await proposalsApi.list(auth));
    } catch {
      setProposed([]);
    }
    try {
      setSent((await versionsApi.sent(auth)).filter(isNews));
    } catch {
      setSent([]);
    }
    try {
      setFindings(steward ? await agentsApi.findings(auth) : []);
    } catch {
      setFindings([]);
    }
    try {
      const mine = await curationApi.inbox(auth, "mine");
      const stew = steward ? await curationApi.inbox(auth, "steward") : EMPTY;
      setInbox({
        suggestions: mergeById(mine.suggestions, stew.suggestions, (s) => s.id),
        awaiting_approval: mergeById(mine.awaiting_approval, stew.awaiting_approval, (c) => c.change_set_id),
        conflicts: mergeById(mine.conflicts, stew.conflicts, (c) => c.id),
        recent_auto_merges: mergeById(mine.recent_auto_merges, stew.recent_auto_merges, (c) => c.change_set_id),
      });
    } catch (err) {
      setInbox(EMPTY);
      setError(err instanceof Error ? err.message : "Could not load the inbox");
    }
    try {
      setQuarantine((await api.getInbox(auth)).items || []);
    } catch {
      setQuarantine([]);
    }
    try {
      // Which page each disagreement is about, so the row can lead there
      const { conflicts } = await api.getConflicts(auth, { status: "open" });
      setConflictPages(new Map(conflicts.map((c) => [c.conflict_set_id, c] as const)));
    } catch {
      setConflictPages(new Map());
    }
    setLoading(false);
  }, [auth, steward]);

  useEffect(() => {
    void load();
  }, [load, dataEpoch]);

  // Links from assistants open #/inbox/<id>: bring that item into view once it has loaded.
  useEffect(() => {
    if (loading || !focusItem || focused.current === focusItem) return;
    const el = document.querySelector<HTMLElement>(`[data-inbox-item="${CSS.escape(focusItem)}"]`);
    if (!el) return;
    focused.current = focusItem;
    el.scrollIntoView({ block: "center" });
    el.focus({ preventScroll: true });
  }, [loading, focusItem, inbox]);

  const run = async (id: string, label: string | ((out: unknown) => ReactNode), fn: () => Promise<unknown>) => {
    setBusy(id);
    setNotice(null);
    setError(null);
    try {
      const out = await fn();
      setNotice(typeof label === "string" ? label : label(out));
      await load();
      onMutated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not work");
    } finally {
      setBusy(null);
    }
  };

  const act = (s: CurationSuggestionDTO, action: SuggestionAction) =>
    run(
      `s:${s.id}`,
      (out) => {
        const result = (out as { result?: { outcome?: string; approvers?: string[] } }).result;
        return action === "accept" ? acceptNotice(result) : action === "snooze" ? "Suggestion snoozed" : "Suggestion dismissed";
      },
      async () => {
        const out = await curationApi.actOnSuggestion(auth, s.id, action);
        if (out.result?.outcome === "rejected") {
          throw new Error(`Not accepted: ${(out.result.reasons ?? []).join("; ") || "a content check failed"}`);
        }
        return out;
      },
    );

  const isFocus = (id: string) => focusItem === id;
  const rowClass = (id: string) => `${rowBase} ${isFocus(id) ? "bg-tint-accent" : ""}`;
  const togglePreview = (id: string) =>
    setPreviews((cur) => {
      const next = new Set(cur);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  const approved = (out: unknown): ReactNode => {
    const change = out as ChangeSetDTO;
    if (change.status !== "merged") return "Approved. It still waits for someone else to approve it.";
    const page = pageOf(change, entities);
    return page ? (
      <>
        Approved. See it on{" "}
        <a href={page.href} className="link">
          {page.title}
        </a>
        .
      </>
    ) : (
      "Approved."
    );
  };

  const refuseForm = (id: string) =>
    refusing?.id === id && (
      <form
        className="my-1 flex max-w-3xl flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          void run(id, "Turned down. The person who sent it can see your reason.", () => versionsApi.reject(auth, id, refusing.why.trim())).then(() => setRefusing(null));
        }}
      >
        <input
          autoFocus
          aria-label="Why you are turning it down"
          placeholder="Why? The person who sent it will see this."
          className="field min-w-0 flex-1"
          value={refusing.why}
          onChange={(e) => setRefusing({ id, why: e.target.value })}
        />
        <button type="button" className={btnQuiet} onClick={() => setRefusing(null)}>
          Cancel
        </button>
        <button type="submit" disabled={busy === id} data-testid={`change-reject-confirm-${id}`} className="btn btn-primary">
          Turn down
        </button>
      </form>
    );

  const sentRow = (c: SentChangeDTO) => {
    const no = c.approvals.find((a) => a.decision === "reject");
    const yes = c.status === "merged" ? c.approvals.filter((a) => a.decision === "approve").at(-1) : undefined;
    const [label, tone] = SENT_STATUS[c.status] ?? [humanize(c.status), "tag-plain"];
    return (
      <li key={c.change_id} data-testid={`sent-${c.change_id}`} data-inbox-item={c.change_id} data-focused={isFocus(c.change_id) || undefined} tabIndex={-1} className={rowClass(c.change_id)}>
        <div className={rowMain}>
          <div className={rowText}>
            <div className="flex flex-wrap items-baseline gap-x-3 font-medium text-ink-strong">
              <LinkedText text={c.title} autoLink={false} />
              <span className={`tag ${tone}`}>{c.status === "proposed" && c.approvers.includes("group:compliance-oversight") ? "Waiting for compliance and a steward" : label}</span>
            </div>
            <div className="text-xs text-ink-secondary">
              Sent {formatDay(c.created_at)}
              {yes && `, approved by ${yes.approver_name || "a steward"}. It is in the wiki now.`}
              {no && `, turned down by ${no.approver_name || "a steward"}${no.comment ? `: ${no.comment}` : ""}`}
              {c.status === "conflict" && ". Someone changed the same thing first. Send it again if it is still needed."}
            </div>
          </div>
          <div className={rowActions}>
            <PreviewToggle open={previews.has(c.change_id)} onToggle={() => togglePreview(c.change_id)} />
            {c.status === "proposed" && (
              <button type="button" disabled={busy === c.change_id} onClick={() => void run(c.change_id, "Withdrawn", () => versionsApi.reject(auth, c.change_id))} className={btnPrimary}>
                Withdraw
              </button>
            )}
          </div>
        </div>
        {previews.has(c.change_id) && <ChangePreview auth={auth} changeId={c.change_id} entities={entities} />}
      </li>
    );
  };

  const awaitingRow = (c: CurationAwaitingDTO) => (
    <li
      key={c.change_set_id}
      data-testid={`change-${c.change_set_id}`}
      data-inbox-item={c.change_set_id}
      data-focused={isFocus(c.change_set_id) || undefined}
      tabIndex={-1}
      className={rowClass(c.change_set_id)}
    >
      <div className={rowMain}>
        <div className={rowText}>
          <div className="font-medium text-ink-strong">
            <LinkedText text={c.title} autoLink={false} />
          </div>
          <div className="text-xs text-ink-secondary">
            Suggested by {c.author_name || c.author_id} {changeSourceLabel(c.source, c.author_id)}, {formatDay(c.created_at)}
          </div>
        </div>
        <div className={rowActions}>
          <PreviewToggle id={`change-preview-toggle-${c.change_set_id}`} open={previews.has(c.change_set_id)} onToggle={() => togglePreview(c.change_set_id)} />
          {refusing?.id !== c.change_set_id && (
            <>
              {!c.can_approve && (
                <span className="max-w-xs text-xs text-ink-secondary">
                  {c.needs_another_steward ? "You made this agent's key, so another steward decides. If there is none, turn it down and make the change yourself." : "Waiting for a steward"}
                </span>
              )}
              {(c.can_approve || c.needs_another_steward) && (
                <button
                  type="button"
                  disabled={busy === c.change_set_id}
                  data-testid={`change-reject-${c.change_set_id}`}
                  onClick={() => setRefusing({ id: c.change_set_id, why: "" })}
                  className={btnQuiet}
                >
                  Turn down
                </button>
              )}
              {c.can_approve && (
                <button
                  type="button"
                  disabled={busy === c.change_set_id}
                  data-testid={`change-approve-${c.change_set_id}`}
                  onClick={() => void run(c.change_set_id, approved, () => versionsApi.approve(auth, c.change_set_id))}
                  className={btnPrimary}
                >
                  <Check className="h-3.5 w-3.5 text-accent" aria-hidden="true" /> Approve
                </button>
              )}
            </>
          )}
        </div>
      </div>
      {previews.has(c.change_set_id) && <ChangePreview auth={auth} changeId={c.change_set_id} entities={entities} />}
      {refuseForm(c.change_set_id)}
    </li>
  );

  const mergedRow = (c: CurationAutoMergeDTO) => (
    <li
      key={c.change_set_id}
      data-testid={`change-${c.change_set_id}`}
      data-inbox-item={c.change_set_id}
      data-focused={isFocus(c.change_set_id) || undefined}
      tabIndex={-1}
      className={rowClass(c.change_set_id)}
    >
      <div className={rowMain}>
      <div className={rowText}>
      <div className="font-medium text-ink-strong">
        <LinkedText text={addedText(c.summary || c.title)} />
      </div>
      <div className="text-xs text-ink-secondary">
        {/^Auto-merged into ([^:]+): /.exec(c.summary ?? "")?.[1] ? <>Added to <LinkedText text={/^Auto-merged into ([^:]+): /.exec(c.summary ?? "")![1]} /> for </> : "Added for "}{c.author_name || c.author_id || "a colleague"} {changeSourceLabel(c.source)}, {formatDay(c.merged_at ?? c.created_at)}
        {c.reverted_by_change_id ? " (undone)" : ""}
      </div>
      </div>
      {!c.reverted_by_change_id && c.status !== "reverted" && (
        <div className={rowActions}>
          <button
            type="button"
            disabled={busy === c.change_set_id}
            data-testid={`change-revert-${c.change_set_id}`}
            onClick={() => void run(c.change_set_id, "Undone", () => versionsApi.revert(auth, c.change_set_id, "Reverted from inbox"))}
            className={btnQuiet}
          >
            <Undo2 className="h-3.5 w-3.5" aria-hidden="true" /> Undo
          </button>
        </div>
      )}
      </div>
    </li>
  );

  const conflictRow = (c: CurationConflictDTO) => {
    const about = conflictPages.get(c.id);
    const page = about && entities.find((e) => e.entity_id === about.subject_id);
    return (
    <li
      key={c.id}
      data-testid="inbox-conflict"
      data-inbox-item={c.id}
      tabIndex={-1}
      className={rowClass(c.id)}
    >
      <div className="flex items-center justify-between gap-3">
        <span className="font-medium text-ink-strong">
          {about ? `${page ? `${page.display_name}: ` : ""}${page ? humanizeInline(about.predicate) : humanize(about.predicate)}` : "Possible contradiction"}
        </span>
        {page && (
          <a href={pageHref(page.canonical_key)} data-testid={`conflict-open-${c.id}`} className={btnPrimary}>
            Open the page
          </a>
        )}
      </div>
      {c.summary && (
        <p className="text-xs text-ink-secondary">
          <LinkedText text={c.summary} />
        </p>
      )}
    </li>
    );
  };

  const inQueue = new Set(inbox.awaiting_approval.map((c) => c.change_set_id));
  const toDecide =
    proposed.length + inbox.suggestions.length + inbox.awaiting_approval.filter((c) => c.can_approve).length + findings.length + (steward ? quarantine.length : 0);
  const sentElsewhere = sent.filter((c) => !inQueue.has(c.change_id));

  return (
    <Screen testId="inbox-view" title="Inbox" count={loading ? undefined : toDecide > 0 ? `${toDecide} to decide` : "Nothing to decide"}>
        {error && (
          <div role="alert" className="mb-4 notice notice-bad">
            {error}
          </div>
        )}
        {notice && (
          <div role="status" className="mb-4 notice notice-ok">
            {notice}
          </div>
        )}

        {loading ? (
          <p className="text-ink-muted">Loading…</p>
        ) : (
          <div className="flex flex-col">
            <Section id="proposals" title="Your assistant is asking" count={proposed.length} empty="Nothing to approve for your assistant.">
              {proposed.map((p) => (
                <li key={p.proposal_id} data-testid={`proposal-${p.proposal_id}`} className={`${rowBase} ${rowMain} items-center`}>
                  <div className={rowText}>
                    <div className="font-medium text-ink-strong">{p.title}</div>
                    <div className="text-xs text-ink-secondary">
                      {p.item_count} {p.item_count === 1 ? "item" : "items"}
                      {p.skill ? ` from ${p.skill}` : ""}, {formatDay(p.created_at)}
                      {p.status === "saving" ? ". You approved this and it is still being saved." : ""}
                    </div>
                  </div>
                  <a href={proposalHref(p.proposal_id)} className="btn btn-primary">
                    {p.status === "saving" ? "Open" : "Review"}
                  </a>
                </li>
              ))}
            </Section>

            <Section id="suggestions" title="Suggestions for you" count={inbox.suggestions.length} empty="None right now. Ideas from your assistant appear here.">
              {inbox.suggestions.map((s) => {
                const corroboration = corroborationText(s);
                return (
                  <li
                    key={s.id}
                    data-testid={`suggestion-${s.id}`}
                    data-inbox-item={s.id}
                    data-focused={isFocus(s.id) || undefined}
                    tabIndex={-1}
                    className={rowClass(s.id)}
                  >
                    <div className={rowMain}>
                    <div className={rowText}>
                      <div className="font-medium text-ink-strong">
                        <LinkedText text={shortSummary(s.summary, corroboration)} />
                      </div>
                      <div className="flex flex-wrap items-center gap-x-3 text-xs text-ink-secondary">
                        <span>{suggestionLabel(s.kind)}</span>
                        {corroboration && <span data-testid="corroboration">{corroboration}</span>}
                      </div>
                    </div>
                    <div className={rowActions}>
                      <button type="button" disabled={busy === `s:${s.id}`} data-testid={`suggestion-dismiss-${s.id}`} onClick={() => void act(s, "dismiss")} className={btnQuiet}>
                        Dismiss
                      </button>
                      <button type="button" disabled={busy === `s:${s.id}`} data-testid={`suggestion-snooze-${s.id}`} onClick={() => void act(s, "snooze")} className={btnQuiet}>
                        Snooze
                      </button>
                      <button type="button" disabled={busy === `s:${s.id}`} data-testid={`suggestion-accept-${s.id}`} onClick={() => void act(s, "accept")} className={btnPrimary}>
                        <Check className="h-3.5 w-3.5 text-accent" aria-hidden="true" /> Accept
                      </button>
                    </div>
                    </div>
                  </li>
                );
              })}
            </Section>

            <Section id="awaiting" title="Waiting for approval" count={inbox.awaiting_approval.length} empty="Nothing for you to approve.">
              {inbox.awaiting_approval.map(awaitingRow)}
            </Section>

            {(findings.length > 0 || steward) && (
              <Section id="findings" title="Found by agents" count={findings.length} empty="Nothing reported by hosted agents.">
                {findings.map((f) => (
                  <li key={f.id} data-testid={`finding-${f.id}`} data-inbox-item={f.id} tabIndex={-1} className={rowClass(f.id)}>
                    <div className={rowMain}>
                    <div className={rowText}>
                    <div className="font-medium text-ink-strong">{f.title}</div>
                    <div className="text-xs text-ink-secondary">
                      {f.agent_name} for {f.unit_name}, {formatDay(f.created_at)}. About{" "}
                      {f.about.map((a, i) => (
                        <span key={a.id}>
                          {i > 0 && " and "}
                          {a.page ? (
                            <a href={pageHref(a.page)} className="link">
                              {a.title}
                            </a>
                          ) : (
                            a.title
                          )}
                        </span>
                      ))}
                    </div>
                    </div>
                    <div className={rowActions}>
                      <button
                        type="button"
                        disabled={busy === f.id}
                        data-testid={`finding-dismiss-${f.id}`}
                        onClick={() => void run(f.id, "Dismissed. It comes back only if the page changes.", () => agentsApi.decide(auth, f.id, "dismiss"))}
                        className={btnQuiet}
                      >
                        Not a problem
                      </button>
                      <button
                        type="button"
                        disabled={busy === f.id}
                        data-testid={`finding-done-${f.id}`}
                        onClick={() => void run(f.id, "Marked as dealt with", () => agentsApi.decide(auth, f.id, "done"))}
                        className={btnPrimary}
                      >
                        <Check className="h-3.5 w-3.5 text-accent" aria-hidden="true" /> Dealt with
                      </button>
                    </div>
                    </div>
                    {f.changed ? (
                      <p className="mt-1 max-w-3xl text-ink-secondary">This has changed since it was reported. See whether it is still needed.</p>
                    ) : (
                      <>
                        <p className="mt-1 max-w-3xl text-ink-primary">{f.summary}</p>
                        {f.evidence.map((e, i) => (
                          <blockquote key={`${e.id}${i}`} className="mt-1 max-w-3xl border-l-2 pl-3 text-ink-secondary">
                            {e.quote}
                          </blockquote>
                        ))}
                      </>
                    )}
                  </li>
                ))}
              </Section>
            )}

            <Section id="quarantine" testId="triage-queue" title="Not yet verified" count={quarantine.length} empty="No unverified facts.">
              {quarantine.map((item) => (
                <li key={item.claim_id} data-testid={`triage-item-${item.claim_id}`} className={rowClass(item.claim_id)}>
                  <div className={rowMain}>
                  <div className={rowText}>
                  <div className="font-medium text-ink-strong">
                    {item.predicate === "page_request" ? "Page wanted" : humanize(item.predicate)}: {item.object_value}
                  </div>
                  <div className="text-xs text-ink-secondary">
                    About{" "}
                    {item.subject_canonical_key ? (
                      <a href={pageHref(item.subject_canonical_key)} className="link">
                        {item.subject_display_name || item.subject_canonical_key}
                      </a>
                    ) : (
                      item.subject_id
                    )}
                    , from{" "}
                    {item.predicate === "page_request" && item.provenance?.excerpt
                      ? item.provenance.excerpt.replace(/^Asked for by /, "")
                      : humanizeInline(item.provenance?.source_system ?? "an unknown source")}
                    , {formatDay(item.recorded_at)}
                  </div>
                  {item.evidence_redacted && (
                    <div data-testid="redacted-evidence-stub" className="mt-1 flex items-center gap-1.5 text-xs text-ink-secondary">
                      <Lock className="h-3 w-3" aria-hidden="true" />
                      {item.evidence_redaction_label || "Restricted — Request Access"}
                    </div>
                  )}
                  </div>
                  <div className={rowActions}>
                    {steward ? (
                      <>
                        <button
                          type="button"
                          disabled={busy === item.claim_id}
                          data-testid={`triage-reject-${item.claim_id}`}
                          onClick={() =>
                            void run(item.claim_id, item.predicate === "page_request" ? "Closed" : "Turned down", () =>
                              api.rejectInboxClaim(auth, item.claim_id, {
                                rationale: item.predicate === "page_request" ? "Request for a page closed" : "Rejected during steward triage",
                                expected_data_epoch: dataEpoch,
                              }),
                            )
                          }
                          className={btnQuiet}
                        >
                          {item.predicate === "page_request" ? "Done" : "Turn down"}
                        </button>
                        {item.predicate !== "page_request" && (
                          <button
                            type="button"
                            disabled={busy === item.claim_id}
                            data-testid={`triage-approve-${item.claim_id}`}
                            onClick={() =>
                              void run(item.claim_id, "Approved", () =>
                                api.approveInboxClaim(auth, item.claim_id, {
                                  rationale: "Approved from inbox triage queue",
                                  expected_data_epoch: dataEpoch,
                                }),
                              )
                            }
                            className={btnPrimary}
                          >
                            <Check className="h-3.5 w-3.5 text-accent" aria-hidden="true" /> Approve
                          </button>
                        )}
                      </>
                    ) : (
                      <span className="text-xs text-ink-muted">Waiting for a steward</span>
                    )}
                  </div>
                  </div>
                </li>
              ))}
            </Section>

            <Section id="sent" title="Sent by you" count={sentElsewhere.length} empty="Nothing sent lately.">
              {sentElsewhere.map(sentRow)}
            </Section>

            <Section id="conflicts" title="Sources disagree" count={inbox.conflicts.length} empty="None in your team's notes. Pages with a warning sign show their own.">
              {inbox.conflicts.map(conflictRow)}
            </Section>

            <Section id="automerges" title="Added automatically" count={inbox.recent_auto_merges.length} empty="Nothing recently.">
              {inbox.recent_auto_merges.map(mergedRow)}
            </Section>

          </div>
        )}
    </Screen>
  );
}
