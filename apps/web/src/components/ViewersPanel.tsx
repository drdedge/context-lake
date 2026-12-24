import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Eye, X } from "lucide-react";
import { ApiError, viewersApi } from "../api/client";
import type { AuthContextState, ViewerDTO, ViewerTargetDTO } from "../types/api";
import { formatDay, typeLabel } from "../utils/labels";

interface ViewersPanelProps {
  auth: AuthContextState;
  onClose: () => void;
}

const targetKey = (t: { target_type: string; target_id: string }) => `${t.target_type}|${t.target_id}`;

/** Stewards let someone read a team's pages, a topic or the whole firm, and end it again. */
export function ViewersPanel({ auth, onClose }: ViewersPanelProps) {
  const [viewers, setViewers] = useState<ViewerDTO[]>([]);
  const [targets, setTargets] = useState<ViewerTargetDTO[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [person, setPerson] = useState("");
  const [target, setTarget] = useState("");
  const [days, setDays] = useState("90");
  const [note, setNote] = useState("");

  const load = useCallback(async () => {
    try {
      const res = await viewersApi.list(auth);
      setViewers(res.assignments);
      setTargets(res.can_assign);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load the viewers");
    } finally {
      setLoading(false);
    }
  }, [auth]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const run = async (action: () => Promise<string>) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      setNotice(await action());
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "That did not work. Try again.");
    } finally {
      setBusy(false);
    }
  };

  const add = (e: FormEvent) => {
    e.preventDefault();
    const chosen = targets.find((t) => targetKey(t) === target);
    if (!person.trim() || !chosen) return;
    void run(async () => {
      const { assignment } = await viewersApi.add(auth, {
        person: person.trim(),
        target_type: chosen.target_type,
        target_id: chosen.target_id,
        note: note.trim(),
        ...(days ? { expires_in_days: Number(days) } : {}),
      });
      setPerson("");
      setTarget("");
      setNote("");
      return `${assignment.person_name} can now read ${assignment.target_name}.`;
    });
  };

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/60 p-4"
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Viewers"
        data-testid="viewers-panel"
        className="flex max-h-[85vh] w-full max-w-2xl flex-col rounded-lg border border-line/[0.12] bg-obsidian-canvas shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-line/[0.1] px-5 py-3.5">
          <h2 className="flex items-center gap-2 text-base font-semibold text-ink-strong">
            <Eye className="h-4 w-4 text-ink-secondary" aria-hidden="true" /> Viewers
          </h2>
          <button type="button" aria-label="Close" onClick={onClose} className="rounded p-1 text-ink-muted hover:bg-line/[0.08] hover:text-ink-strong">
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="space-y-5 overflow-y-auto p-5 text-[13px]">
          <p className="text-ink-secondary">
            Viewers can read the public side of what you share with them. They cannot change anything, and never see private-side pages.
          </p>
          {error && (
            <div role="alert" className="rounded-md border border-diag-conflict/40 bg-tint-conflict px-3 py-2 text-diag-conflict-soft">
              {error}
            </div>
          )}
          {notice && (
            <div role="status" className="rounded-md border border-diag-approved/30 bg-tint-approved px-3 py-2 text-diag-approved">
              {notice}
            </div>
          )}

          <form onSubmit={add} className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1 text-ink-primary">
              Work email
              <input type="email" required value={person} onChange={(e) => setPerson(e.target.value)} placeholder="name@company.com" data-testid="viewer-person" className="field w-full" />
            </label>
            <label className="space-y-1 text-ink-primary">
              Can read
              <select required value={target} onChange={(e) => setTarget(e.target.value)} data-testid="viewer-target" className="field w-full">
                <option value="">Choose a team or topic</option>
                {targets.map((t) => (
                  <option key={targetKey(t)} value={targetKey(t)}>
                    {t.name} ({typeLabel(t.kind).toLowerCase()})
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1 text-ink-primary">
              For how long
              <select value={days} onChange={(e) => setDays(e.target.value)} data-testid="viewer-days" className="field w-full">
                <option value="30">30 days</option>
                <option value="90">90 days</option>
                <option value="365">1 year</option>
                <option value="">No end date (colleagues only)</option>
              </select>
            </label>
            <label className="space-y-1 text-ink-primary">
              Why they need it (optional)
              <input type="text" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} data-testid="viewer-note" className="field w-full" />
            </label>
            <div className="sm:col-span-2">
              <button type="submit" disabled={busy || !person.trim() || !target} data-testid="viewer-add" className="btn btn-primary">
                Add viewer
              </button>
            </div>
          </form>

          <section aria-label="Current viewers">
            <h3 className="mb-2 text-sm font-semibold text-ink-strong">Current viewers</h3>
            {loading ? (
              <p className="text-ink-muted">Loading…</p>
            ) : viewers.length === 0 ? (
              <p className="text-ink-secondary">Nobody yet.</p>
            ) : (
              <ul className="divide-y divide-line/[0.1] rounded-lg border border-line/[0.14]">
                {viewers.map((v) => (
                  <li key={v.assignment_id} data-testid={`viewer-${v.person}`} className="flex items-center justify-between gap-3 px-3 py-2.5">
                    <div className="min-w-0">
                      <div className="font-medium text-ink-strong">{v.person_name}</div>
                      <div className="mt-0.5 text-xs text-ink-secondary">
                        Reads {v.target_name}
                        {v.expires_at ? ` until ${formatDay(v.expires_at)}` : ", no end date"}
                        {v.note ? `. ${v.note}` : ""}
                      </div>
                    </div>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void run(async () => {
                          await viewersApi.end(auth, v.assignment_id);
                          return `${v.person_name} can no longer read ${v.target_name}.`;
                        })
                      }
                      className="btn btn-secondary btn-sm shrink-0"
                    >
                      End access<span className="sr-only"> for {v.person_name}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
