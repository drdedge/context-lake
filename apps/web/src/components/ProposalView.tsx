import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Check, Eye, Lock, Pencil } from "lucide-react";
import { ApiError, proposalsApi } from "../api/client";
import type { AuthContextState, ProposalDecision, ProposalDTO, ProposalItemDTO } from "../types/api";
import { formatDay, humanize } from "../utils/labels";
import { fieldsOf, sharedFieldsOf, tidy, wordsOf, type FieldSpec, type RecordFields } from "../utils/records";
import { inboxHref, pageHref } from "../utils/wikiLinks";
import { RecordEditor, RecordView } from "./RecordFields";
import { Redline } from "./HistoryPanel";

interface ProposalViewProps {
  id: string;
  auth: AuthContextState;
  onMutated: () => void;
}

const KIND: Record<string, string> = {
  note: "Note",
  fact: "Fact",
  rule: "Rule",
  page: "Page",
  correct: "Correction",
  retire: "Removal",
  gap: "Gap",
  sop: "Procedure",
};

/** What became of an item, in the person's words. */
export function resultLabel(status: string): { text: string; tone: string } {
  switch (status) {
    case "saved":
      return { text: "Saved", tone: "tag-ok" };
    case "waiting_for_steward":
      return { text: "Waiting for a steward", tone: "tag-warn" };
    case "turned_down_by_steward":
      return { text: "Turned down by a steward", tone: "tag-bad" };
    case "declined":
      return { text: "Left out", tone: "tag-plain" };
    case "saving":
      return { text: "Being saved", tone: "tag-warn" };
    case "refused":
    case "failed":
      return { text: "Could not be saved", tone: "tag-bad" };
    default:
      return { text: humanize(status), tone: "tag-plain" };
  }
}

/** The line under the title once there is nothing to tick. Only a decision the person made is called one. */
export function closedLine(status: string): string {
  switch (status) {
    case "decided":
    case "declined":
      return "You have decided.";
    case "saving":
      return "You approved this and it is still being saved. If that was interrupted, wait five minutes and approve the rest here.";
    case "withdrawn":
      return "Your assistant took this back before you decided.";
    case "replaced":
      return "A newer request from your assistant replaced this one.";
    case "expired":
      return "This ran out before you decided.";
    default:
      return `${humanize(status)}.`;
  }
}

const NAME: FieldSpec = { key: "name", label: "Name", shape: "text" };

type Edit = { title?: string; text?: string; fields?: Record<string, unknown> };

/** Ticks and wording not yet sent. Kept in memory only, so looking at another page does not lose them. */
type Work = { items: ProposalItemDTO[]; ticked: ReadonlySet<string>; edits: Record<string, Edit>; editing: ReadonlySet<string> };
const unsent = new Map<string, Work>();

/** What to send: a decision for every open item, with only the words the person changed. */
export function decisionsFor(items: ProposalItemDTO[], ticked: ReadonlySet<string>, edits: Readonly<Record<string, Edit>>): ProposalDecision[] {
  return items
    .filter((i) => i.status === "ready")
    .map((i) => {
      const include = ticked.has(i.key);
      const edit = include ? edits[i.key] : undefined;
      const out: ProposalDecision = { key: i.key, include };
      if (edit?.title !== undefined && edit.title !== (i.title ?? "")) out.title = edit.title;
      if (edit?.text !== undefined && edit.text !== (i.text ?? "")) out.text = edit.text;
      if (edit?.fields && JSON.stringify(tidy(edit.fields)) !== JSON.stringify(tidy(i.fields ?? {}))) out.fields = tidy(edit.fields) as RecordFields;
      return out;
    });
}

/** Who reads it and what happens next, in the order it happens. */
export function whatNext(item: Pick<ProposalItemDTO, "personal" | "readers" | "next_step">): string {
  if (item.personal) return `Only you can read it. ${item.next_step ?? ""}.`;
  const wait = /^Then waits for (.+)$/.exec(item.next_step ?? "")?.[1];
  const readers = item.readers ?? "";
  return wait
    ? `${wait[0].toUpperCase()}${wait.slice(1)} decides first. ${readers[0]?.toUpperCase() ?? ""}${readers.slice(1)} can read it after that.`
    : `Read by ${readers}. ${item.next_step ?? ""}.`;
}

/** The server names an existing page by its key; offer a link to it instead. */
function Refusal({ text }: { text: string }) {
  const key = /\bid=([\w:.-]*\w)/.exec(text)?.[1];
  return (
    <p className="text-diag-conflict-soft">
      {key ? text.replace(/\s*Update it with id=.*$/s, "") : text}{" "}
      {key && <a className="link" href={pageHref(key)}>Open that page to change it</a>}
    </p>
  );
}

/** Where a decided item can be seen now. */
function WhereNow({ item }: { item: ProposalItemDTO }) {
  const link = "link text-xs";
  if (item.status === "waiting_for_steward" || item.status === "turned_down_by_steward")
    return item.change_set_id ? <a className={link} href={inboxHref(item.change_set_id)}>Follow it in your inbox</a> : null;
  if (item.status === "saved" && item.kind === "note") return <a className={link} href="#/context">Open My notes</a>;
  return null;
}

/** The page where a person decides what their assistant asked for. Assistants cannot reach it with their token. */
export function ProposalView({ id, auth, onMutated }: ProposalViewProps) {
  const [proposal, setProposal] = useState<ProposalDTO | null>(null);
  const [missing, setMissing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set());
  const [edits, setEdits] = useState<Record<string, Edit>>({});
  const [editing, setEditing] = useState<ReadonlySet<string>>(new Set());

  const now = useRef<Work | null>(null);
  useEffect(() => {
    now.current = proposal && { items: proposal.items, ticked, edits, editing };
    if (now.current && proposal?.status === "waiting_for_you") unsent.set(proposal.proposal_id, now.current);
    else if (proposal) unsent.delete(proposal.proposal_id);
  }, [proposal, ticked, edits, editing]);

  const show = (p: ProposalDTO, work?: Work | null) => {
    setProposal(p);
    if (work) {
      // Something else changed meanwhile. Ticks and wording stay only on items that still say what the person saw.
      const seen = new Map(work.items.map((i) => [i.key, JSON.stringify(i)]));
      const still = new Set(p.items.filter((i) => i.status === "ready" && seen.get(i.key) === JSON.stringify(i)).map((i) => i.key));
      // Wording for an item that can no longer be sent is shown back, so it can be used elsewhere.
      const refused = new Set(p.items.filter((i) => i.status === "refused").map((i) => i.key));
      setEdits(Object.fromEntries(Object.entries(work.edits).filter(([k]) => still.has(k) || refused.has(k))));
      setTicked(new Set([...work.ticked].filter((k) => still.has(k))));
      setEditing(new Set([...work.editing].filter((k) => still.has(k))));
      return;
    }
    // Your own notes start ticked. Anything a team will read is a choice you make, one by one.
    setTicked(new Set(p.items.filter((i) => i.status === "ready" && i.personal).map((i) => i.key)));
    setEdits({});
    setEditing(new Set());
  };

  useEffect(() => {
    let cancelled = false;
    proposalsApi
      .get(auth, id)
      .then((p) => !cancelled && show(p, unsent.get(id)))
      .catch(() => !cancelled && setMissing(true));
    return () => {
      cancelled = true;
    };
  }, [auth, id]);

  const saving = proposal?.status === "saving";
  useEffect(() => {
    if (!saving) return;
    const timer = setInterval(() => void proposalsApi.get(auth, id).then((p) => show(p)).catch(() => undefined), 10_000);
    return () => clearInterval(timer);
  }, [saving, auth, id]);

  const open = useMemo(() => proposal?.items.filter((i) => i.status === "ready") ?? [], [proposal]);

  if (missing)
    return (
      <Frame>
        <h2 className="text-[26px] font-semibold tracking-tight text-ink-strong">Nothing to approve here</h2>
        <p className="mt-1 text-sm text-ink-secondary">
          This request does not exist, or it was made for someone else. <a className="link" href={inboxHref()}>Open your inbox</a>
        </p>
      </Frame>
    );
  if (!proposal)
    return (
      <Frame>
        <p className="text-sm text-ink-muted">Loading…</p>
      </Frame>
    );

  const waiting = proposal.status === "waiting_for_you";
  const chosen = open.filter((i) => ticked.has(i.key)).length;

  const decide = async (fn: () => Promise<ProposalDTO>) => {
    setBusy(true);
    setError(null);
    try {
      show(await fn());
      onMutated();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        try {
          show(await proposalsApi.get(auth, id), now.current);
        } catch {
          setMissing(true);
        }
      }
      setError(err instanceof Error ? err.message : "That did not work");
    } finally {
      setBusy(false);
    }
  };

  const toggle = (set: ReadonlySet<string>, key: string) => {
    const next = new Set(set);
    if (!next.delete(key)) next.add(key);
    return next;
  };
  const edit = (key: string, patch: Edit) => setEdits((cur) => ({ ...cur, [key]: { ...cur[key], ...patch } }));

  return (
    <Frame>
      <h2 className="text-[26px] font-semibold tracking-tight text-ink-strong">{proposal.title}</h2>
      <p className="mt-1 text-sm text-ink-secondary">
        {waiting
          ? `Your assistant is asking${proposal.skill ? `, from ${proposal.skill}` : ""}. Nothing is saved until you approve it.`
          : `${closedLine(proposal.status)} Asked for by your assistant on ${formatDay(proposal.created_at)}.`}
      </p>
      {proposal.reason && <p className="mt-3 whitespace-pre-wrap text-[13px] text-ink-secondary">Its reason: {proposal.reason}</p>}

      {error && (
        <div role="alert" className="mt-4 rounded-md border border-diag-conflict/40 bg-tint-conflict px-3 py-2 text-xs text-diag-conflict-soft">
          {error}
        </div>
      )}

      <ul className="mt-6 divide-y divide-line/[0.1] rounded-lg border border-line/[0.14]" data-testid="proposal-items">
        {proposal.items.map((item) => {
          const ready = waiting && item.status === "ready";
          const changed = edits[item.key] ?? {};
          const isEditing = editing.has(item.key);
          // A one-line fact or rule has no title: its own words are the label
          const inLabel = ready && !item.title && !item.is_record && !item.redline?.length && !!item.text;
          const written = changed.title || (item.is_record ? wordsOf(changed.fields?.name) : inLabel ? changed.text : "");
          const name = written || item.title || (inLabel && item.text) || item.label || item.key;
          const result = resultLabel(item.status);
          return (
            <li key={item.key} data-testid={`proposal-item-${item.key}`} className="flex gap-3 px-4 py-4 text-[13px]">
              {ready && (
                <input
                  type="checkbox"
                  id={`include-${item.key}`}
                  className="mt-0.5 h-4 w-4 shrink-0 accent-[rgb(var(--c-accent))]"
                  checked={ticked.has(item.key)}
                  onChange={() => setTicked((cur) => toggle(cur, item.key))}
                />
              )}
              <div className="min-w-0 flex-1 space-y-2">
                <div className="flex items-start gap-2">
                  <span className="tag tag-plain shrink-0">{KIND[item.kind] ?? humanize(item.kind)}</span>
                  {ready ? (
                    <label htmlFor={`include-${item.key}`} className="min-w-0 break-words font-medium text-ink-strong">
                      {name}
                    </label>
                  ) : (
                    <span className="font-medium text-ink-strong">{name}</span>
                  )}
                  {!ready && <span className={`tag ${result.tone} ml-auto`}>{result.text}</span>}
                </div>

                {ready && isEditing && (
                  <div className="space-y-2">
                    {item.title !== "" && !item.is_record && (
                      <input aria-label="Title" className="field w-full" value={changed.title ?? item.title ?? ""} onChange={(e) => edit(item.key, { title: e.target.value })} />
                    )}
                    {item.is_record ? (
                      <RecordEditor id={`field-${item.key}`} fields={changed.fields ?? item.fields ?? {}} specs={[NAME, ...(item.personal ? fieldsOf : sharedFieldsOf)(item.fields?.kind)]} onChange={(fields) => edit(item.key, { fields })} />
                    ) : (
                      <textarea aria-label="Text" className="field w-full" rows={4} value={changed.text ?? item.text ?? ""} onChange={(e) => edit(item.key, { text: e.target.value })} />
                    )}
                  </div>
                )}
                {ready && !isEditing && item.is_record && <RecordView fields={item.fields ?? {}} />}
                {ready && !isEditing && !item.is_record && (
                  <>
                    {item.redline?.length ? (
                      <Redline segments={item.redline} />
                    ) : (
                      !inLabel && item.text && <p className="whitespace-pre-wrap break-words leading-relaxed text-ink-primary">{item.text}</p>
                    )}
                  </>
                )}
                {item.reasons?.map((r) => <Refusal key={r} text={r} />)}
                {item.status === "refused" && (changed.fields || changed.text) && (
                  <div className="rounded-md bg-obsidian-surface p-3" data-testid={`unsent-${item.key}`}>
                    <p className="mb-2 text-ink-secondary">What you had written, to copy from:</p>
                    {changed.fields ? <RecordView fields={changed.fields} /> : <p className="whitespace-pre-wrap text-ink-primary">{changed.text}</p>}
                  </div>
                )}
                {!ready && <WhereNow item={item} />}

                {ready && (
                  <>
                    {(item.reason || item.evidence) && (
                      <p className="text-ink-secondary">
                        Your assistant says: {[item.reason, item.evidence].filter(Boolean).join(" ")}
                        {item.evidence && <span className="text-ink-muted"> Nobody has checked where this comes from.</span>}
                      </p>
                    )}
                    {item.proof && (
                      <figure className="border-l-2 border-line/[0.2] pl-3" data-testid={`proof-${item.key}`}>
                        <blockquote className="break-words text-ink-primary">“{item.proof.quote}”</blockquote>
                        <figcaption className="mt-0.5 text-xs text-ink-secondary">
                          Checked: these words are on <a className="link" href={pageHref(item.proof.page)}>{item.proof.title}</a>
                        </figcaption>
                      </figure>
                    )}
                    {item.notes?.map((n) => (
                      <p key={n} className="text-ink-secondary">
                        {n}
                      </p>
                    ))}
                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-secondary">
                      <span className="inline-flex items-center gap-1.5">
                        {item.personal ? <Lock className="h-3.5 w-3.5" aria-hidden="true" /> : <Eye className="h-3.5 w-3.5" aria-hidden="true" />}
                        {whatNext(item)}
                      </span>
                      {item.can_edit && (
                        <button
                          type="button"
                          className="btn btn-quiet btn-sm ml-auto"
                          onClick={() => {
                            if (isEditing) setEdits(({ [item.key]: _dropped, ...rest }) => rest);
                            else setTicked((cur) => new Set(cur).add(item.key));
                            setEditing((cur) => toggle(cur, item.key));
                          }}
                        >
                          <Pencil className="h-3.5 w-3.5" aria-hidden="true" /> {isEditing ? "Undo my changes" : "Edit"}
                        </button>
                      )}
                    </div>
                  </>
                )}
              </div>
            </li>
          );
        })}
      </ul>

      {waiting ? (
        <div className="sticky bottom-0 mt-4 flex items-center gap-3 border-t border-line/[0.14] bg-obsidian-canvas py-4">
          <span className="mr-auto text-[13px] text-ink-secondary" role="status">
            {chosen} of {open.length} ticked. The rest will be left out.
          </span>
          <button type="button" className="btn btn-secondary" disabled={busy} data-testid="proposal-decline" onClick={() => void decide(() => proposalsApi.decline(auth, id))}>
            Decline all
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy || chosen === 0}
            data-testid="proposal-approve"
            onClick={() => void decide(() => proposalsApi.approve(auth, id, proposal.version, decisionsFor(proposal.items, ticked, edits)))}
          >
            <Check className="h-4 w-4" aria-hidden="true" /> {busy ? "Saving…" : `Approve ${chosen || ""}`.trim()}
          </button>
        </div>
      ) : (
        <p className="mt-4 text-[13px] text-ink-secondary" role="status">
          {!saving && "You can go back to your assistant. It can see these results. "}
          <a className="link" href={inboxHref()}>Open your inbox</a>
        </p>
      )}
    </Frame>
  );
}

function Frame({ children }: { children: ReactNode }) {
  return (
    <div data-testid="proposal-view" className="min-w-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-4xl px-8 py-8">{children}</div>
    </div>
  );
}
