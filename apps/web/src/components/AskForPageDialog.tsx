import { useEffect, useState, type FormEvent } from "react";
import { X } from "lucide-react";
import { ApiError, newPageApi } from "../api/client";
import type { AuthContextState, NewPageOptionsDTO } from "../types/api";
import { plainRefusal } from "./NewPageDialog";

/** Someone could not find a page. They choose the words, who to ask, and whether to send it at all. */
export function AskForPageDialog({ auth, words, onClose }: { auth: AuthContextState; words: string; onClose: () => void }) {
  const [text, setText] = useState(words);
  const [homes, setHomes] = useState<NewPageOptionsDTO["homes"] | null>(null);
  const [home, setHome] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);

  useEffect(() => {
    let cancelled = false;
    newPageApi
      .options(auth)
      .then((o) => {
        if (cancelled) return;
        setHomes(o.homes);
        setHome(o.homes[0]?.unit_id ?? ""); // narrowest first
      })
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

  const name = homes?.find((h) => h.unit_id === home)?.name;

  const send = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await newPageApi.ask(auth, { words: text.trim(), unit_id: home });
      setSent(true);
    } catch (err) {
      setError(err instanceof ApiError ? plainRefusal(err.message) : "That did not work. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/40 p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Ask for a page"
        data-testid="ask-dialog"
        className="w-full max-w-md rounded-lg border border-line/[0.14] bg-obsidian-canvas text-[13px] shadow-xl"
      >
        <div className="flex h-12 shrink-0 items-center justify-between gap-3 border-b pl-4 pr-2">
          <h2 className="min-w-0 truncate text-sm font-semibold text-ink-strong">Ask for a page</h2>
          <button type="button" aria-label="Close" onClick={onClose} className="btn-icon">
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
        <div className="p-4">
          {error && (
            <div role="alert" className="mb-4 notice notice-bad">
              {error}
            </div>
          )}
          {sent ? (
            <div role="status" className="space-y-4">
              <p className="text-ink-primary">Sent. The stewards of {name} have it in their inbox.</p>
              <button type="button" onClick={onClose} className="btn btn-primary">
                Done
              </button>
            </div>
          ) : homes && homes.length === 0 ? (
            <p className="text-ink-primary">None of your teams has a steward who can take this yet.</p>
          ) : (
            <form onSubmit={(e) => void send(e)} className="space-y-4">
              <label className="block">
                <span className="mb-1 block font-medium text-ink-strong">What should it be about?</span>
                <input autoFocus data-testid="ask-words" value={text} maxLength={300} onChange={(e) => setText(e.target.value)} className="field w-full" />
              </label>
              <label className="block">
                <span className="mb-1 block font-medium text-ink-strong">Who should write it?</span>
                <select data-testid="ask-home" value={home} onChange={(e) => setHome(e.target.value)} className="field w-full">
                  {(homes ?? []).map((h) => (
                    <option key={h.unit_id} value={h.unit_id}>
                      {h.name}
                    </option>
                  ))}
                </select>
              </label>
              <p className="text-ink-secondary">
                Everyone who can read {name ? `${name}'s` : "the team's"} page can read this, with your name. That includes people from outside who were given access to it. Leave out anything they should not know. Your searches are never sent unless you
                press Send.
              </p>
              <button type="submit" data-testid="ask-send" disabled={busy || !home || !text.trim()} className="btn btn-primary ml-auto flex">
                Send
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
