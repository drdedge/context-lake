import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { ApiError, hierarchiesApi } from "../api/client";
import type { AuthContextState, ChangeSetDTO, HierarchiesDTO } from "../types/api";
import { inboxHref } from "../utils/wikiLinks";
import { TopicPicker } from "./TopicPicker";

interface FilingDialogProps {
  auth: AuthContextState;
  hierarchies: HierarchiesDTO | null;
  pageKey: string;
  pageTitle: string;
  current: string[];
  onClose: () => void;
  /** Called with what to tell the person when it took effect at once. */
  onSaved: (notice: string | null) => void;
}

/** Choose the topics a page is filed under. It follows the approval rules like any other edit. */
export function FilingDialog({ auth, hierarchies, pageKey, pageTitle, current, onClose, onSaved }: FilingDialogProps) {
  const [chosen, setChosen] = useState(current);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState<ChangeSetDTO | null>(null);
  const changed = [...chosen].sort().join() !== [...current].sort().join();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const change = await hierarchiesApi.file(auth, pageKey, chosen);
      const live = change.status === "merged";
      onSaved(live ? "Topics saved. The page is listed there now." : null);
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
        aria-label="Edit topics"
        data-testid="filing-dialog"
        className="flex max-h-[85vh] w-full max-w-lg flex-col rounded-lg border border-line/[0.14] bg-obsidian-canvas shadow-xl"
      >
        <div className="flex h-12 shrink-0 items-center justify-between gap-3 border-b pl-4 pr-2">
          <h2 className="min-w-0 truncate text-sm font-semibold text-ink-strong">Topics for {pageTitle}</h2>
          <button type="button" aria-label="Close" onClick={onClose} className="btn-icon">
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
        <div className="space-y-4 overflow-y-auto p-4 text-[13px]">
          {error && (
            <div role="alert" className="notice notice-bad">
              {error}
            </div>
          )}
          {sent ? (
            <div role="status" className="space-y-4">
              <p className="text-ink-primary">
                {sent.can_approve ? (
                  <>
                    This is waiting in your{" "}
                    <a href={inboxHref(sent.change_id)} onClick={onClose} className="link">
                      inbox
                    </a>
                    . It takes effect once you approve it there.
                  </>
                ) : (
                  "Sent to a steward. The page moves once they approve it."
                )}
              </p>
              <button type="button" onClick={onClose} className="btn btn-primary">
                Done
              </button>
            </div>
          ) : (
            <>
              <TopicPicker hierarchies={hierarchies} value={chosen} onChange={setChosen} />
              <div className="flex justify-end gap-2">
                <button type="button" onClick={onClose} className="btn btn-secondary">
                  Cancel
                </button>
                <button type="button" disabled={busy || !changed} onClick={() => void save()} data-testid="filing-save" className="btn btn-primary">
                  Save topics
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
