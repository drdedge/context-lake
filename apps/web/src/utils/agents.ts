import type { AgentDTO, AgentLogDTO, NewAgentKeyDTO } from "../types/api";

const MAY: Record<AgentDTO["may"][number], string> = {
  report: "reports what it finds",
  fix: "proposes better words",
  review: "leaves notes on waiting changes",
};

/** "Reports what it finds and proposes better words." */
export function whatItMayDo(may: AgentDTO["may"]): string {
  const parts = may.map((m) => MAY[m]);
  const text = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}` : (parts[0] ?? "");
  return text ? `${text[0].toUpperCase()}${text.slice(1)}.` : "";
}

/** The lines for the runner's key file. An agent the runner does not know by name needs its jobs added by hand. */
export function keyFileLines(keys: Pick<NewAgentKeyDTO, "agent_id" | "unit_id" | "key">[]): string {
  return keys.map((k) => `${k.agent_id}  ${k.unit_id}  ${k.key}`).join("\n");
}

const DID: Record<string, string> = {
  list_work: "Started a run",
  search: "Searched",
  read: "Read",
  report: "Reported",
  propose_fix: "Proposed a change",
  review_change: "Left a note on a change",
};
const ENDED: Record<string, string> = {
  ok: "",
  filed: "Sent to the Inbox",
  noted: "Added to the change",
  waiting_for_a_steward: "Waiting for a steward",
  already_open: "Already waiting",
  already_decided: "Already decided",
  already_reviewed: "Already has its note",
  full: "Stopped: too much is waiting already",
  resting: "Paused: its last five were declined",
};

/** One line of the log in words. */
export function logWords(e: Pick<AgentLogDTO, "action" | "target" | "outcome">): { did: string; ended: string } {
  const did = `${DID[e.action] ?? e.action}${e.target ? `: ${e.target}` : ""}`;
  return { did, ended: e.outcome.startsWith("refused") ? "Refused by the lake" : (ENDED[e.outcome] ?? e.outcome) };
}
