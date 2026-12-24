import { useCallback, useEffect, useState } from "react";
import { Copy, KeyRound, Trash2, X } from "lucide-react";
import { api, ApiError } from "../api/client";
import { formatExpiry } from "../utils/layers";
import type {
  AccessTokenDTO,
  AuthContextState,
  CreatedAccessTokenDTO,
} from "../types/api";

interface TokensPanelProps {
  auth: AuthContextState;
  onClose: () => void;
}

export function TokensPanel({ auth, onClose }: TokensPanelProps) {
  const [tokens, setTokens] = useState<AccessTokenDTO[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [days, setDays] = useState("90");
  const [creating, setCreating] = useState(false);
  const [created, setCreated] = useState<CreatedAccessTokenDTO | null>(null);
  const [copied, setCopied] = useState(false);
  const [confirmId, setConfirmId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setTokens(await api.listTokens(auth));
      setError(null);
    } catch (err) {
      setTokens([]);
      setError(err instanceof ApiError ? err.message : "Could not load tokens");
    } finally {
      setLoading(false);
    }
  }, [auth]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const handleCreate = async () => {
    if (!name.trim()) return;
    setCreating(true);
    setError(null);
    try {
      const n = parseInt(days, 10);
      const res = await api.createToken(auth, {
        name: name.trim(),
        ...(Number.isFinite(n) && n > 0 ? { expires_in_days: n } : {}),
      });
      setCreated(res);
      setCopied(false);
      setName("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create token");
    } finally {
      setCreating(false);
    }
  };

  const handleRevoke = async (id: string) => {
    try {
      await api.revokeToken(auth, id);
      setConfirmId(null);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not revoke token");
    }
  };

  const copy = async () => {
    if (!created) return;
    try {
      await navigator.clipboard.writeText(created.token);
      setCopied(true);
    } catch {
      setCopied(false);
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
        aria-label="Connect your assistant"
        data-testid="tokens-panel"
        className="flex max-h-[85vh] w-full max-w-2xl flex-col rounded-lg border border-line/[0.08] bg-obsidian-surface shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-line/[0.08] px-4 py-3">
          <span className="flex items-center gap-2 text-sm font-medium text-ink-strong">
            <KeyRound className="h-4 w-4 text-ink-secondary" />
            Connect your assistant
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

        <div className="space-y-4 overflow-y-auto p-4 text-[13px]">
          <p className="text-ink-secondary">
            Create an access token and give it to your assistant, such as Claude Code or Codex. It then reads and suggests changes as you, with your access and nothing more. Treat the token like a password.
          </p>

          {error && (
            <div role="alert" className="rounded-md border border-diag-conflict/40 bg-tint-conflict px-3 py-2 text-diag-conflict-soft">
              {error}
            </div>
          )}

          {created && (
            <div className="space-y-2 rounded-md border border-diag-downstream/40 bg-tint-warn p-3">
              <div className="font-medium text-diag-downstream-soft">
                Copy your new token now. It will not be shown again.
              </div>
              <div className="flex items-center gap-2">
                <code
                  data-testid="token-plaintext"
                  className="min-w-0 flex-1 break-all rounded border border-line/[0.08] bg-obsidian-canvas px-2 py-1.5 text-xs text-ink-strong"
                >
                  {created.token}
                </code>
                <button
                  type="button"
                  onClick={() => void copy()}
                  className="flex h-7 items-center gap-1 rounded border border-line/[0.12] bg-obsidian-elevated px-2.5 font-medium text-ink-strong hover:bg-obsidian-hover"
                >
                  <Copy className="h-3 w-3" />
                  {copied ? "Copied" : "Copy"}
                </button>
              </div>
              <button
                type="button"
                onClick={() => setCreated(null)}
                className="text-xs text-ink-secondary underline hover:text-ink-strong"
              >
                I have saved it
              </button>
            </div>
          )}

          <div className="flex flex-wrap items-end gap-2">
            <label className="flex min-w-[180px] flex-1 flex-col gap-1 text-xs text-ink-secondary">
              Name
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. laptop claude-code"
                data-testid="token-name-input"
                className="rounded border border-line/[0.12] bg-obsidian-canvas px-2 py-1.5 text-xs text-ink-strong"
              />
            </label>
            <label className="flex w-28 flex-col gap-1 text-xs text-ink-secondary">
              Expires (days)
              <input
                type="number"
                min={1}
                value={days}
                onChange={(e) => setDays(e.target.value)}
                className="rounded border border-line/[0.12] bg-obsidian-canvas px-2 py-1.5 text-xs text-ink-strong"
              />
            </label>
            <button
              type="button"
              data-testid="token-create"
              disabled={creating || !name.trim()}
              onClick={() => void handleCreate()}
              className="h-8 rounded bg-accent px-3 font-medium text-accent-ink hover:bg-accent-hover disabled:opacity-40"
            >
              {creating ? "Creating…" : "Create token"}
            </button>
          </div>

          <div className="overflow-hidden rounded-md border border-line/[0.08]">
            <table className="w-full text-left">
              <thead className="bg-obsidian-canvas text-xs text-ink-muted">
                <tr>
                  <th className="px-3 py-2 font-medium">Name</th>
                  <th className="px-3 py-2 font-medium">Created</th>
                  <th className="px-3 py-2 font-medium">Expires</th>
                  <th className="px-3 py-2 font-medium">Last used</th>
                  <th className="px-3 py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-line/[0.06]">
                {loading && tokens.length === 0 ? (
                  <tr><td colSpan={5} className="px-3 py-3 text-ink-muted">Loading…</td></tr>
                ) : tokens.length === 0 ? (
                  <tr><td colSpan={5} className="px-3 py-3 text-ink-muted">No tokens yet</td></tr>
                ) : (
                  tokens.map((t) => (
                    <tr key={t.token_id} className={t.revoked_at ? "opacity-50" : ""}>
                      <td className="px-3 py-2 text-ink-strong">{t.name}</td>
                      <td className="px-3 py-2 tabular-nums text-ink-secondary">{t.created_at.slice(0, 10)}</td>
                      <td className="px-3 py-2 tabular-nums text-ink-secondary">{formatExpiry(t.expires_at)}</td>
                      <td className="px-3 py-2 tabular-nums text-ink-secondary">
                        {t.last_used_at ? t.last_used_at.slice(0, 10) : "never"}
                      </td>
                      <td className="px-3 py-2 text-right">
                        {t.revoked_at ? (
                          <span className="text-ink-muted">revoked</span>
                        ) : confirmId === t.token_id ? (
                          <span className="inline-flex items-center gap-1.5">
                            <button
                              type="button"
                              data-testid={`token-revoke-confirm-${t.token_id}`}
                              onClick={() => void handleRevoke(t.token_id)}
                              className="rounded bg-diag-conflict px-2 py-0.5 font-medium text-obsidian-canvas"
                            >
                              Confirm revoke
                            </button>
                            <button
                              type="button"
                              onClick={() => setConfirmId(null)}
                              className="text-ink-secondary hover:text-ink-strong"
                            >
                              Cancel
                            </button>
                          </span>
                        ) : (
                          <button
                            type="button"
                            aria-label={`Revoke ${t.name}`}
                            onClick={() => setConfirmId(t.token_id)}
                            className="inline-flex items-center gap-1 text-ink-muted hover:text-diag-conflict-soft"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                            Revoke
                          </button>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
