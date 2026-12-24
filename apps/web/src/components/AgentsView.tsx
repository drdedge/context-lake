import { useCallback, useEffect, useMemo, useState } from "react";
import { Copy, KeyRound } from "lucide-react";
import { agentsApi, ApiError } from "../api/client";
import type { AgentDTO, AgentKeyDTO, AgentLogDTO, AuthContextState, NewAgentKeyDTO, PrincipalMeDTO } from "../types/api";
import { keyFileLines, logWords, whatItMayDo } from "../utils/agents";
import { formatDay } from "../utils/labels";

const KEY_STATUS: Record<AgentKeyDTO["status"], [string, string]> = {
  active: ["Works", "tag-ok"],
  stopped: ["Stopped", "tag-bad"],
  expired: ["Expired", "tag-warn"],
  revoked: ["Revoked", "tag-plain"],
};
/** Log lines shown before "Show more". */
const FIRST = 15;

const said = (err: unknown, otherwise: string) => (err instanceof ApiError ? err.message : otherwise);

/** For stewards: the hosted agents that may work for their units, the keys that let them in, and what they did. */
export function AgentsView({ auth, me }: { auth: AuthContextState; me: PrincipalMeDTO | null }) {
  const reader = me?.user_id;
  const [agents, setAgents] = useState<AgentDTO[] | null>(null);
  const [log, setLog] = useState<AgentLogDTO[]>([]);
  const [made, setMade] = useState<NewAgentKeyDTO[] | null>(null);
  const [copied, setCopied] = useState(false);
  const [confirm, setConfirm] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [all, setAll] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [list, done] = await Promise.all([agentsApi.list(auth), agentsApi.log(auth)]);
    setAgents(list.agents);
    setLog(done);
  }, [auth]);

  useEffect(() => {
    if (!reader) return; // the answer depends on who is asking
    setAgents(null);
    setMade(null);
    setError(null);
    load().catch((err: unknown) => setError(said(err, "Could not load the agents. Reload the page to try again.")));
  }, [load, reader]);

  const act = async (work: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await work();
      await load();
    } catch (err) {
      setError(said(err, "That did not work. Try again."));
    } finally {
      setBusy(false);
      setConfirm(null);
    }
  };
  const makeKeys = (unitId: string, agentId?: string) =>
    act(async () => {
      setMade(await agentsApi.createKeys(auth, unitId, agentId));
      setCopied(false);
    });

  const units = useMemo(() => {
    const out = new Map<string, AgentDTO[]>();
    for (const a of agents ?? []) out.set(a.unit_id, [...(out.get(a.unit_id) ?? []), a]);
    return [...out.values()];
  }, [agents]);
  const nameOf = (id: string) => agents?.find((a) => a.agent_id === id)?.name ?? id;
  const unitOf = (id: string) => agents?.find((a) => a.unit_id === id)?.unit_name ?? id;

  return (
    <div data-testid="agents-view" className="min-w-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-5xl px-8 py-8">
        <h2 className="text-[26px] font-semibold tracking-tight text-ink-strong">Agents</h2>
        <p className="mt-1 max-w-3xl text-sm text-ink-secondary">
          Hosted agents look through your part of the wiki for what is out of date, contradictory or missing. They report and propose. You decide, in your{" "}
          <a href="#/inbox" className="link">
            Inbox
          </a>
          .
        </p>

        {error && (
          <p role="alert" className="mt-4 rounded-md border border-diag-conflict/40 bg-tint-conflict px-3 py-2 text-[13px] text-diag-conflict-soft">
            {error}
          </p>
        )}

        {made && (
          <div data-testid="agent-keys-made" className="mt-5 space-y-2.5 rounded-md border border-diag-downstream/40 bg-tint-warn p-4 text-[13px]">
            <p className="font-medium text-diag-downstream-soft">Copy {made.length === 1 ? "this key" : "these keys"} now. {made.length === 1 ? "It" : "They"} will not be shown again.</p>
            <p className="text-ink-secondary">Give {made.length === 1 ? "it" : "them"} to whoever hosts the agents, for the runner's key file. Anyone who holds a key can read what the agent reads.</p>
            <pre data-testid="agent-key-lines" className="overflow-x-auto rounded border border-line/[0.1] bg-obsidian-canvas p-3 text-xs text-ink-strong">
              {keyFileLines(made)}
            </pre>
            <div className="flex gap-2">
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() =>
                  void navigator.clipboard.writeText(keyFileLines(made)).then(
                    () => setCopied(true),
                    () => setCopied(false),
                  )
                }
              >
                <Copy className="h-3.5 w-3.5" aria-hidden="true" /> {copied ? "Copied" : "Copy"}
              </button>
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => setMade(null)}>
                I have saved {made.length === 1 ? "it" : "them"}
              </button>
            </div>
          </div>
        )}

        {agents === null ? (
          !error && <p className="mt-6 text-sm text-ink-muted">Loading…</p>
        ) : agents.length === 0 ? (
          <p data-testid="agents-none" className="mt-6 text-sm text-ink-secondary">
            No agents are set up for the teams you look after. Whoever runs the wiki can add them to the organisation file.
          </p>
        ) : (
          units.map((rows) => (
            <section key={rows[0].unit_id} data-testid={`agents-unit-${rows[0].unit_id}`} className="mt-8">
              <div className="flex items-center justify-between gap-4">
                <h3 className="text-lg font-semibold text-ink-strong">{rows[0].unit_name}</h3>
                {rows.length > 1 && rows.every((a) => !a.keys.some((k) => k.status === "active")) && (
                  <button type="button" disabled={busy} data-testid={`agent-keys-all-${rows[0].unit_id}`} onClick={() => void makeKeys(rows[0].unit_id)} className="btn btn-primary btn-sm">
                    <KeyRound className="h-3.5 w-3.5" aria-hidden="true" /> Make a key for each
                  </button>
                )}
              </div>
              <ul className="mt-3 divide-y divide-line/[0.1] rounded-lg border border-line/[0.14]">
                {rows.map((a) => {
                  const keys = a.keys.filter((k) => k.status !== "revoked");
                  return (
                    <li key={a.agent_id} data-testid={`agent-${a.agent_id}-${a.unit_id}`} className="px-4 py-3 text-[13px]">
                      <div className="flex items-start justify-between gap-4">
                        <div>
                          <span className="font-medium text-ink-strong">{a.name}</span>
                          {a.wall_side === "private_side" && <span className="tag tag-warn ml-2">Private side</span>}
                          <p className="mt-0.5 text-ink-secondary">{whatItMayDo(a.may)}</p>
                        </div>
                        <button type="button" disabled={busy} data-testid={`agent-key-new-${a.agent_id}-${a.unit_id}`} onClick={() => void makeKeys(a.unit_id, a.agent_id)} className="btn btn-secondary btn-sm shrink-0">
                          New key
                        </button>
                      </div>
                      <p className="mt-1.5 text-xs text-ink-secondary">
                        {a.last_run ? `Last run ${formatDay(a.last_run)}` : "Has not run yet"}. {a.open_items} of at most {a.open_limit} waiting for you.
                        {a.resting_until && ` Paused until ${formatDay(a.resting_until)}, because its last five were declined.`}
                      </p>
                      {keys.map((k) => {
                        const [label, tone] = KEY_STATUS[k.status];
                        return (
                          <div key={k.key_id} data-testid={`agent-key-${k.key_id}`} className="mt-2 flex flex-wrap items-center gap-2 text-xs text-ink-secondary">
                            <span className={`tag ${tone}`}>{label}</span>
                            <span>
                              Key made {formatDay(k.created_at)}, {k.status === "expired" ? "expired" : "expires"} {formatDay(k.expires_at)},{" "}
                              {k.last_used_at ? `last used ${formatDay(k.last_used_at)}` : "not used yet"}.{k.why && ` ${k.why}. Make a new key.`}
                            </span>
                            {confirm === k.key_id ? (
                              <>
                                <button type="button" disabled={busy} data-testid={`agent-key-revoke-confirm-${k.key_id}`} onClick={() => void act(() => agentsApi.revokeKey(auth, k.key_id))} className="btn btn-primary btn-sm">
                                  Revoke it
                                </button>
                                <button type="button" onClick={() => setConfirm(null)} className="btn btn-quiet btn-sm">
                                  Cancel
                                </button>
                              </>
                            ) : (
                              <button type="button" onClick={() => setConfirm(k.key_id)} className="btn btn-quiet btn-sm" aria-label={`Revoke this key of ${a.name}`}>
                                Revoke
                              </button>
                            )}
                          </div>
                        );
                      })}
                    </li>
                  );
                })}
              </ul>
            </section>
          ))
        )}

        {log.length > 0 && (
          <section data-testid="agents-log" className="mt-9">
            <h3 className="text-lg font-semibold text-ink-strong">What they did</h3>
            <p className="mt-0.5 text-[13px] text-ink-secondary">Every call an agent makes is listed here for 180 days, without the words it read or searched for.</p>
            <table className="mt-3 w-full text-left text-[13px]">
              <thead>
                <tr className="border-b border-line/20 text-xs text-ink-secondary">
                  {["When", "Agent", "What", "Outcome"].map((h) => (
                    <th key={h} scope="col" className="py-2 pr-4 font-semibold">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {(all ? log : log.slice(0, FIRST)).map((e, i) => {
                  const { did, ended } = logWords(e);
                  return (
                    <tr key={`${e.at}${i}`} className="border-b border-line/[0.08] align-top">
                      <td className="whitespace-nowrap py-2 pr-4 tabular-nums text-ink-secondary">
                        {formatDay(e.at)}, {new Date(e.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                      </td>
                      <td className="py-2 pr-4 text-ink-secondary">
                        {nameOf(e.agent_id)} for {unitOf(e.unit_id)}
                      </td>
                      <td className="break-words py-2 pr-4 text-ink-primary">{did}</td>
                      <td className="py-2 text-ink-secondary">{ended}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {!all && log.length > FIRST && (
              <button type="button" onClick={() => setAll(true)} className="btn btn-quiet btn-sm mt-2">
                Show {log.length - FIRST} more
              </button>
            )}
          </section>
        )}
      </div>
    </div>
  );
}
