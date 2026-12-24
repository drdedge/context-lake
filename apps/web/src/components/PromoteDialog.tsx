import { useMemo, useState } from "react";
import { Send, X } from "lucide-react";
import { api, ApiError } from "../api/client";
import { promotionTargets } from "../utils/layers";
import type {
  AuthContextState,
  MemoryDTO,
  PrincipalMeDTO,
  PromotionResponseDTO,
} from "../types/api";

interface PromoteDialogProps {
  auth: AuthContextState;
  me: PrincipalMeDTO | null;
  note: MemoryDTO;
  onClose: () => void;
}

export function PromoteDialog({ auth, me, note, onClose }: PromoteDialogProps) {
  const targets = useMemo(() => promotionTargets(me?.units), [me?.units]);
  const [targetIdx, setTargetIdx] = useState(0);
  const [channel, setChannel] = useState<"fact" | "directive">(
    note.memory_type === "feedback" ? "directive" : "fact",
  );
  const [statement, setStatement] = useState(note.content);
  const [predicate, setPredicate] = useState("");
  const [rationale, setRationale] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<PromotionResponseDTO | null>(null);
  const [error, setError] = useState<string | null>(null);

  const target = targets[targetIdx];
  const canSubmit = !!target && rationale.trim().length > 0 && statement.trim().length > 0 && !submitting;

  const submit = async () => {
    if (!target) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await api.createPromotion(auth, {
        source: { kind: "memory", id: note.memory_id },
        target: { scope_type: target.scope_type, scope_id: target.scope_id },
        channel,
        ...(channel === "fact" && predicate.trim() ? { predicate: predicate.trim() } : {}),
        statement: statement.trim(),
        rationale: rationale.trim(),
      });
      setResult(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "This could not be shared");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/60 p-4"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Share with your team"
        data-testid="promote-dialog"
        className="flex max-h-[85vh] w-full max-w-lg flex-col rounded-lg border border-line/[0.08] bg-obsidian-surface shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-line/[0.08] px-4 py-3">
          <span className="flex items-center gap-2 text-sm font-medium text-ink-strong">
            <Send className="h-3.5 w-3.5 text-diag-downstream-soft" />
            Share with your team
          </span>
          <button
            type="button"
            aria-label="Close"
            onClick={onClose}
            className="rounded p-1 text-ink-muted hover:bg-line/[0.08] hover:text-ink-strong"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="space-y-3 overflow-y-auto p-4 text-[13px]">
          {result ? (
            <div
              role="status"
              data-testid="promote-result"
              className="space-y-1 rounded-md border border-diag-approved/30 bg-tint-approved p-3 text-diag-approved"
            >
              <div className="font-medium">{result.status === "merged" ? "Shared with your team." : "Sent for approval."}</div>
              <div className="text-xs">
                {result.status === "merged" ? "You can undo this from the page history." : `Waiting for: ${result.approvers.length ? result.approvers.join(", ") : "a steward"}`}
              </div>
            </div>
          ) : targets.length === 0 ? (
            <div className="rounded-md border border-line/[0.08] bg-obsidian-canvas p-3 text-ink-secondary">
              You are not in a team yet, so there is nowhere to share this. Ask an administrator to add you.
            </div>
          ) : (
            <>
              <label className="flex flex-col gap-1 text-xs text-ink-secondary">
                Share with
                {targets.length > 1 ? (
                  <select
                    value={targetIdx}
                    onChange={(e) => setTargetIdx(Number(e.target.value))}
                    data-testid="promote-target-select"
                    className="rounded border border-line/[0.12] bg-obsidian-canvas px-2 py-1.5 text-xs text-ink-strong"
                  >
                    {targets.map((t, i) => (
                      <option key={t.scope_id} value={i}>
                        {t.name}
                      </option>
                    ))}
                  </select>
                ) : (
                  <span
                    data-testid="promote-target"
                    className="rounded border border-line/[0.08] bg-obsidian-canvas px-2 py-1.5 text-xs text-ink-strong"
                  >
                    {target.name}
                  </span>
                )}
              </label>

              <div className="flex items-center gap-3 text-xs text-ink-secondary">
                <span>This is a</span>
                {(["fact", "directive"] as const).map((c) => (
                  <label key={c} className="flex items-center gap-1 text-ink-primary">
                    <input
                      type="radio"
                      name="promote-channel"
                      checked={channel === c}
                      onChange={() => setChannel(c)}
                    />
                    {c === "fact" ? "fact people can look up" : "rule assistants should follow"}
                  </label>
                ))}
              </div>

              {channel === "fact" && (
                <label className="flex flex-col gap-1 text-xs text-ink-secondary">
                  Short label, such as "reporting deadline" (optional)
                  <input
                    type="text"
                    value={predicate}
                    onChange={(e) => setPredicate(e.target.value)}
                    className="rounded border border-line/[0.12] bg-obsidian-canvas px-2 py-1.5 text-xs text-ink-strong"
                  />
                </label>
              )}

              <label className="flex flex-col gap-1 text-xs text-ink-secondary">
                What the team will see (keep it general, with no names of people)
                <textarea
                  rows={4}
                  value={statement}
                  onChange={(e) => setStatement(e.target.value)}
                  data-testid="promote-statement"
                  className="rounded border border-line/[0.12] bg-obsidian-canvas p-2 text-xs text-ink-strong"
                />
              </label>

              <label className="flex flex-col gap-1 text-xs text-ink-secondary">
                Why this helps the team
                <textarea
                  rows={3}
                  value={rationale}
                  onChange={(e) => setRationale(e.target.value)}
                  data-testid="promote-rationale"
                  className="rounded border border-line/[0.12] bg-obsidian-canvas p-2 text-xs text-ink-strong"
                />
              </label>

              {error && (
                <div
                  role="alert"
                  data-testid="promote-error"
                  className="rounded-md border border-diag-conflict/40 bg-tint-conflict px-3 py-2 text-diag-conflict-soft"
                >
                  {error}
                </div>
              )}
            </>
          )}
        </div>

        <div className="flex justify-end gap-2 border-t border-line/[0.08] px-4 py-3">
          <button
            type="button"
            onClick={onClose}
            className="h-8 rounded border border-line/[0.12] px-3 text-xs text-ink-primary hover:bg-line/[0.06]"
          >
            {result ? "Close" : "Cancel"}
          </button>
          {!result && targets.length > 0 && (
            <button
              type="button"
              data-testid="promote-submit"
              disabled={!canSubmit}
              onClick={() => void submit()}
              className="h-8 rounded bg-accent px-3 text-xs font-medium text-accent-ink hover:bg-accent-hover disabled:opacity-40"
            >
              {submitting ? "Sending…" : "Share"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
