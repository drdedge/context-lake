import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { ApiError, versionsApi } from "../api/client";
import type { AuthContextState, ChangeSetDTO, EntityDTO } from "../types/api";
import { sharedFieldsOf, tidy, type RecordFields } from "../utils/records";
import { inboxHref } from "../utils/wikiLinks";
import { RecordEditor } from "./RecordFields";

interface PageEditDialogProps {
  auth: AuthContextState;
  page: EntityDTO;
  /** Their own approval is enough, so the button says Save. */
  steward: boolean;
  /** Called with what to tell the person when it took effect at once. */
  onSaved: (notice: string | null) => void;
  onClose: () => void;
}

/** Edit a page's summary and, on a procedure, data source, system or profile, everything it says. */
export function PageEditDialog({ auth, page, steward, onSaved, onClose }: PageEditDialogProps) {
  const record = page.attributes?.record as RecordFields | undefined;
  const start: RecordFields = record ? { ...record, summary: record.summary || page.description } : { summary: page.description };
  const [fields, setFields] = useState(start);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState<ChangeSetDTO | null>(null);
  const changed = JSON.stringify(tidy(fields)) !== JSON.stringify(tidy(start));

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !changed && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, changed]);

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const description = String(tidy(fields.summary ?? ""));
      const change = await versionsApi.proposePageEdit(
        auth,
        page,
        record ? { description, attributes: { ...page.attributes, record: tidy(fields) as RecordFields } } : { description },
        reason.trim(),
      );
      const live = change.status === "merged";
      onSaved(live ? "Saved. The earlier version is kept in the history." : null);
      if (live) onClose();
      else setSent(change);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "That did not work. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/40 p-4" onMouseDown={(e) => e.target === e.currentTarget && !changed && onClose()}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Edit page"
        data-testid="page-edit-dialog"
        className="flex max-h-[88vh] w-full max-w-3xl flex-col rounded-lg border border-line/[0.14] bg-obsidian-canvas shadow-xl"
      >
        <div className="flex h-12 shrink-0 items-center justify-between gap-3 border-b pl-4 pr-2">
          <h2 className="min-w-0 truncate text-sm font-semibold text-ink-strong">Edit {page.display_name}</h2>
          <button type="button" aria-label="Close" onClick={onClose} className="btn-icon">
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
        {sent ? (
          <div role="status" className="space-y-4 p-4 text-[13px]">
            <p className="text-ink-primary">
              {sent.can_approve ? "This is waiting in your " : "Sent to a steward. The page changes once they approve it. You can follow it in your "}
              <a href={inboxHref(sent.change_id)} onClick={onClose} className="link">
                inbox
              </a>
              {sent.can_approve ? ". It takes effect once you approve it there." : "."}
            </p>
            <button type="button" onClick={onClose} className="btn btn-primary">
              Done
            </button>
          </div>
        ) : (
          <>
            <div className="overflow-y-auto p-4 text-[13px]">
              <RecordEditor id="page" fields={fields} specs={record ? sharedFieldsOf(record.kind) : [{ key: "summary", label: "Summary", shape: "text" }]} onChange={setFields} />
              <div className="mt-3 grid gap-x-4 gap-y-1 border-t border-line/[0.1] pt-4 sm:grid-cols-[9rem_1fr]">
                <label htmlFor="page-reason" className="pt-1.5 text-ink-secondary">
                  Why the change
                </label>
                <input id="page-reason" className="field w-full" placeholder={steward ? "Optional. Kept in the history." : "Optional. The steward sees it."} value={reason} onChange={(e) => setReason(e.target.value)} />
              </div>
            </div>
            <div className="border-t px-4 py-3 text-[13px]">
              {error && (
                <div role="alert" className="mb-3 notice notice-bad">
                  {error}
                </div>
              )}
              <div className="flex justify-end gap-2">
                <button type="button" onClick={onClose} className="btn btn-secondary">
                  Cancel
                </button>
                <button type="button" disabled={busy || !changed} onClick={() => void save()} data-testid="page-edit-save" className="btn btn-primary">
                  {steward ? (busy ? "Saving…" : "Save") : busy ? "Sending…" : "Send"}
                </button>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
