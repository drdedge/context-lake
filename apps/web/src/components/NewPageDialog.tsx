import { useEffect, useMemo, useState, type FormEvent } from "react";
import { FilePlus, X } from "lucide-react";
import { ApiError, newPageApi } from "../api/client";
import type { AuthContextState, ChangeSetDTO, HierarchiesDTO, NewPageOptionsDTO } from "../types/api";
import { typeLabel } from "../utils/labels";
import { groupKinds } from "../utils/pageTree";
import { inboxHref } from "../utils/wikiLinks";
import { TopicPicker } from "./TopicPicker";

interface NewPageDialogProps {
  auth: AuthContextState;
  typeParents: ReadonlyMap<string, string | null>;
  hierarchies: HierarchiesDTO | null;
  onClose: () => void;
  onSent: () => void;
}

/** The content check in plain words: "Content check failed: sensitive topic: health (…)". */
export function plainRefusal(message: string): string {
  const found = message.match(/^Content check failed: (.*)$/s)?.[1];
  return found ? `This cannot go in the shared wiki. Remove: ${found.replace(/sensitive topic: /g, "")}.` : message;
}

/** A few fields, like a new page in any wiki. A steward approves it before anyone sees it. */
export function NewPageDialog({ auth, typeParents, hierarchies, onClose, onSent }: NewPageDialogProps) {
  const [options, setOptions] = useState<NewPageOptionsDTO | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [title, setTitle] = useState("");
  const [summary, setSummary] = useState("");
  const [kind, setKind] = useState("");
  const [home, setHome] = useState("");
  const [topics, setTopics] = useState<string[]>([]);
  const [sent, setSent] = useState<ChangeSetDTO | null>(null);

  useEffect(() => {
    let cancelled = false;
    newPageApi
      .options(auth)
      .then((o) => !cancelled && setOptions(o))
      .catch(() => !cancelled && setError("The form could not be loaded. Close it and try again."));
    return () => {
      cancelled = true;
    };
  }, [auth]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const kinds = useMemo(() => groupKinds(options?.kinds ?? [], typeParents), [options, typeParents]);
  const homeName = options?.homes.find((h) => h.unit_id === home)?.name;
  const ready = Boolean(title.trim() && summary.trim() && kind && home);

  const send = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready) return;
    setBusy(true);
    setError(null);
    try {
      setSent(await newPageApi.propose(auth, { title: title.trim(), summary: summary.trim(), kind, unit_id: home, topics }));
      onSent();
    } catch (err) {
      setError(err instanceof ApiError ? plainRefusal(err.message) : "That did not work. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/40 p-4"
      onMouseDown={(e) => e.target === e.currentTarget && !title && !summary && onClose()}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="New page"
        data-testid="new-page-dialog"
        className="flex max-h-[85vh] w-full max-w-lg flex-col rounded-lg border border-line/[0.14] bg-obsidian-canvas shadow-xl"
      >
        <div className="flex h-12 shrink-0 items-center justify-between gap-3 border-b pl-4 pr-2">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-ink-strong">
            <FilePlus className="h-4 w-4 text-ink-secondary" aria-hidden="true" /> New page
          </h2>
          <button type="button" aria-label="Close" onClick={onClose} className="btn-icon">
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="overflow-y-auto p-4 text-[13px]">
          {error && (
            <div role="alert" className="mb-4 notice notice-bad">
              {error}
            </div>
          )}
          {sent ? (
            <div role="status" className="space-y-4">
              <p className="text-ink-primary">
                {sent.can_approve ? (
                  <>
                    <span className="font-medium text-ink-strong">{title.trim()}</span> is waiting in your{" "}
                    <a href={inboxHref(sent.change_id)} onClick={onClose} className="link">
                      inbox
                    </a>
                    . It appears once you approve it there.
                  </>
                ) : (
                  <>
                    <span className="font-medium text-ink-strong">{title.trim()}</span> was sent to the stewards of {homeName}. It appears once one of them approves it.
                  </>
                )}
              </p>
              <button type="button" onClick={onClose} className="btn btn-primary">
                Done
              </button>
            </div>
          ) : !options ? (
            !error && <p className="text-ink-muted">Loading…</p>
          ) : options.homes.length === 0 ? (
            <p className="text-ink-secondary">
              You cannot add a page yet, because none of your teams has a steward who could approve it. Ask an administrator to name one.
            </p>
          ) : (
            <form onSubmit={(e) => void send(e)} className="space-y-4">
              <label className="flex flex-col gap-1 text-ink-primary">
                Title
                <input type="text" required autoFocus maxLength={120} value={title} onChange={(e) => setTitle(e.target.value)} data-testid="new-page-title" className="field w-full" />
              </label>
              <label className="flex flex-col gap-1 text-ink-primary">
                What it is about
                <textarea required rows={4} maxLength={4000} value={summary} onChange={(e) => setSummary(e.target.value)} data-testid="new-page-summary" className="field h-auto w-full py-2" />
              </label>
              <div className="grid gap-4 sm:grid-cols-2">
                <label className="flex flex-col gap-1 text-ink-primary">
                  Kind of page
                  <select required value={kind} onChange={(e) => setKind(e.target.value)} data-testid="new-page-kind" className="field w-full">
                    <option value="">Choose a kind</option>
                    {kinds.map((g) => (
                      <optgroup key={g.id} label={g.title}>
                        {g.kinds.map((k) => (
                          <option key={k} value={k}>
                            {typeLabel(k)}
                          </option>
                        ))}
                      </optgroup>
                    ))}
                  </select>
                </label>
                <label className="flex flex-col gap-1 text-ink-primary">
                  Who can read it
                  <select required value={home} onChange={(e) => setHome(e.target.value)} data-testid="new-page-home" className="field w-full">
                    <option value="">Choose a team</option>
                    {options.homes.map((h) => (
                      <option key={h.unit_id} value={h.unit_id}>
                        {h.kind === "firm" ? "Everyone in the firm" : `${h.name} (${typeLabel(h.kind).toLowerCase()})`}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              {hierarchies?.hierarchies.some((h) => h.topics.length > 0) && (
                <div className="flex flex-col gap-1 text-ink-primary">
                  <p>Topics (optional)</p>
                  <TopicPicker hierarchies={hierarchies} value={topics} onChange={setTopics} />
                </div>
              )}
              <p className="text-ink-secondary">
                A steward approves every new page before it appears.
                {options.wall_side === "private_side" && " Only private-side colleagues will be able to read this one."}
                {options.wall_side === "above_the_wall" && " Because of your compliance role, only colleagues above the wall will be able to read this one."}
              </p>
              <div className="flex justify-end gap-2">
                <button type="button" onClick={onClose} className="btn btn-secondary">
                  Cancel
                </button>
                <button type="submit" disabled={busy || !ready} data-testid="new-page-send" className="btn btn-primary">
                  Send for approval
                </button>
              </div>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
