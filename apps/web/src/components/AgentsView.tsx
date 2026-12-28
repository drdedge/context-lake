import { useCallback, useEffect, useMemo, useState } from "react";
import { Copy, KeyRound } from "lucide-react";
import { agentsApi, ApiError } from "../api/client";
import type { AgentDTO, AgentKeyDTO, AgentLogDTO, AuthContextState, NewAgentKeyDTO, PrincipalMeDTO } from "../types/api";
import { keyFileLines, logWords, whatItMayDo } from "../utils/agents";
import { formatDay } from "../utils/labels";
import { Screen, SectionHead } from "./Screen";

const KEY_STATUS: Record<AgentKeyDTO["status"], [string, string]> = {
  active: ["Key works", "tag-ok"],
  stopped: ["Key stopped", "tag-bad"],
  expired: ["Key expired", "tag-warn"],
  revoked: ["Key revoked", "tag-plain"],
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
    <Screen testId="agents-view" title="Agents" count={agents?.length || undefined}>
        <p className="mb-4 max-w-3xl text-ink-secondary">
          Hosted agents look through your part of the wiki for what is out of date, contradictory or missing. They report and propose. You decide, in your{" "}
          <a href="#/inbox" className="link">
            Inbox
          </a>
          .
        </p>

        {error && (
          <p role="alert" className="notice notice-bad mb-4">
            {error}
          </p>
        )}

        {made && (
          <div data-testid="agent-keys-made" className="notice notice-warn mb-4 space-y-2">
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
          !error && <p className="text-ink-muted">Loading…</p>
        ) : agents.length === 0 ? (
          <p data-testid="agents-none" className="text-ink-secondary">
            No agents are set up for the teams you look after. Whoever runs the wiki can add them to the organisation file.
          </p>
        ) : (
          units.map((rows) => (
            <section key={rows[0].unit_id} data-testid={`agents-unit-${rows[0].unit_id}`} className="mb-6">
              <SectionHead
                title={rows[0].unit_name}
                count={rows.length}
                actions={rows.length > 1 && rows.every((a) => !a.keys.some((k) => k.status === "active")) && (
                  <button type="button" disabled={busy} data-testid={`agent-keys-all-${rows[0].unit_id}`} onClick={() => void makeKeys(rows[0].unit_id)} className="btn btn-primary btn-sm">
                    <KeyRound className="h-3.5 w-3.5" aria-hidden="true" /> Make a key for each
                  </button>
                )}
              />
              <table className="tbl max-md:block">
                <thead className="max-md:hidden">
                  <tr>
                    <th scope="col">Agent</th>
                    <th scope="col">Last run</th>
                    <th scope="col">Waiting for you</th>
                    <th scope="col">Key</th>
                    <th scope="col">
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                {rows.map((a) => {
                  const keys = a.keys.filter((k) => k.status !== "revoked");
                  const lines = Math.max(keys.length, 1);
                  const newKey = (
                    <button type="button" disabled={busy} data-testid={`agent-key-new-${a.agent_id}-${a.unit_id}`} onClick={() => void makeKeys(a.unit_id, a.agent_id)} className="btn btn-secondary">
                      New key
                    </button>
                  );
                  return (
                    <tbody key={a.agent_id} data-testid={`agent-${a.agent_id}-${a.unit_id}`} className="border-b border-line/[0.07] align-top max-md:block max-md:py-1">
                      {(keys.length > 0 ? keys : [null]).map((k, i) => (
                        <tr key={k?.key_id ?? "none"} data-testid={k ? `agent-key-${k.key_id}` : undefined} className="max-md:flex max-md:flex-wrap max-md:items-center max-md:[&>td]:border-0 max-md:[&>td]:py-0.5 max-md:[&>td]:pl-0">
                          {i === 0 && (
                            <>
                              <td rowSpan={lines} className="max-md:w-full">
                                <span className="font-medium text-ink-strong">{a.name}</span>
                                {a.wall_side === "private_side" && <span className="tag tag-warn ml-2">Private side</span>}
                                <span className="block text-xs text-ink-secondary">{whatItMayDo(a.may)}</span>
                              </td>
                              <td rowSpan={lines} className="text-ink-secondary">
                                <span className="md:hidden">Last run: </span>
                                {a.last_run ? formatDay(a.last_run) : "Not yet"}
                                {a.resting_until && <span className="block text-xs">Paused until {formatDay(a.resting_until)}, because its last five were declined.</span>}
                              </td>
                              <td rowSpan={lines} className="tabular-nums text-ink-secondary">
                                <span className="md:hidden">Waiting for you: </span>
                                <span className={a.open_items > 0 ? "font-medium text-ink-strong" : ""}>{a.open_items}</span> of {a.open_limit}
                              </td>
                            </>
                          )}
                          <td className="max-md:min-w-0 max-md:flex-1 max-md:basis-48">
                            {k ? (
                              <>
                                <span className={`tag ${KEY_STATUS[k.status][1]}`}>{KEY_STATUS[k.status][0]}</span>
                                <span className="block text-xs text-ink-secondary">
                                  Made {formatDay(k.created_at)}, {k.status === "expired" ? "expired" : "expires"} {formatDay(k.expires_at)}, {k.last_used_at ? `last used ${formatDay(k.last_used_at)}` : "not used yet"}
                                  {k.why && `. ${k.why}. Make a new key`}
                                </span>
                              </>
                            ) : (
                              <span className="text-ink-secondary">No key</span>
                            )}
                          </td>
                          <td className="max-md:ml-auto">
                            <div className="flex justify-end gap-1">
                              {k &&
                                (confirm === k.key_id ? (
                                  <>
                                    <button type="button" onClick={() => setConfirm(null)} className="btn btn-quiet">
                                      Cancel
                                    </button>
                                    <button type="button" disabled={busy} data-testid={`agent-key-revoke-confirm-${k.key_id}`} onClick={() => void act(() => agentsApi.revokeKey(auth, k.key_id))} className="btn btn-primary">
                                      Revoke it
                                    </button>
                                  </>
                                ) : (
                                  <button type="button" onClick={() => setConfirm(k.key_id)} className="btn btn-quiet" aria-label={`Revoke this key of ${a.name}`}>
                                    Revoke
                                  </button>
                                ))}
                              {i === 0 && newKey}
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  );
                })}
              </table>
            </section>
          ))
        )}

        {log.length > 0 && (
          <section data-testid="agents-log" >
            <SectionHead title="What they did" count={log.length} about="Every call an agent makes is listed here for 180 days, without the words it read or searched for." />
            <table className="tbl w-full">
              <thead>
                <tr>
                  {["When", "Agent", "What", "Outcome"].map((h) => (
                    <th key={h} scope="col">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {(all ? log : log.slice(0, FIRST)).map((e, i) => {
                  const { did, ended } = logWords(e);
                  return (
                    <tr key={`${e.at}${i}`} >
                      <td className="whitespace-nowrap tabular-nums text-ink-secondary">
                        {formatDay(e.at)}, {new Date(e.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                      </td>
                      <td className="text-ink-secondary">
                        {nameOf(e.agent_id)} for {unitOf(e.unit_id)}
                      </td>
                      <td className="break-words text-ink-primary">{did}</td>
                      <td className="text-ink-secondary">{ended}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {!all && log.length > FIRST && (
              <button type="button" onClick={() => setAll(true)} className="btn btn-quiet btn-sm mt-1">
                Show {log.length - FIRST} more
              </button>
            )}
          </section>
        )}
    </Screen>
  );
}
