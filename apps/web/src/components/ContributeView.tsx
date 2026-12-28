import { useMemo, useState } from "react";
import { Check, Copy } from "lucide-react";
import { API_ROOT } from "../api/client";
import type { HierarchiesDTO, PrincipalMeDTO } from "../types/api";
import { startLine } from "../utils/contribute";
import { flatten } from "../utils/hierarchies";
import { normalizeUnits } from "../utils/layers";
import { Screen } from "./Screen";

interface ContributeViewProps {
  me: PrincipalMeDTO | null;
  hierarchies: HierarchiesDTO | null;
  onConnect: () => void;
}

const BELONGS: Array<[string, string]> = [
  ["Which app you use for what, and which team looks after it", "Names of people, clients, borrowers, deals or projects"],
  ["Where a figure or file is kept, who owns it, how to get it", "The figures themselves: assets, returns, prices, pay"],
  ["Recurring work, step by step, and what you check", "HR, health, legal advice, personal mail, inside information"],
  ["Which team asks for what, and where to go with a question", "Passwords, keys, links that sign someone in"],
];

const STEPS: Array<[string, string]> = [
  ["You choose where it looks", "Mail folders, Teams channels, shared folders, past Claude Code and Codex tasks. Or nowhere: it can simply ask you questions."],
  ["It finds what is new", "It goes by titles, senders and dates, and opens only a few items. It notes systems, teams and recurring work."],
  ["It takes out what does not belong", "A check on your computer stops figures, private topics and any name you have not confirmed."],
  ["You approve", "You read every line on a page here, and change it or leave it out. Until then, nobody else sees it."],
  ["The team's steward decides", "This is only for what you share with your team. The rest stays private to you."],
];

/** How to share what you know: one line to paste into your own assistant, and what happens after that. */
export function ContributeView({ me, hierarchies, onConnect }: ContributeViewProps) {
  const [area, setArea] = useState("");
  const units = normalizeUnits(me?.units);
  const topics = useMemo(() => flatten(hierarchies), [hierarchies]);
  const origin = window.location.origin;

  return (
    <Screen testId="contribute-view" title="Contribute">
        <p className="max-w-3xl text-ink-secondary">
          You know which app to open, whom to ask and what happens at month end. Most of it is not written down. Your assistant can find it in your work and propose it for the wiki, and you decide what goes in.
        </p>

        <div className="mt-5 grid items-start gap-x-10 gap-y-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,360px)]">
        <div className="min-w-0 space-y-6">
        <section aria-labelledby="share-heading">
          <h3 id="share-heading" className="flex min-h-6 items-center font-semibold text-ink-strong">Share what you know</h3>
          <p className="max-w-3xl text-ink-secondary">
            First{" "}
            <button type="button" data-testid="contribute-connect" onClick={onConnect} className="link">
              connect your assistant
            </button>
            . Then paste this into Claude Code, Codex or another assistant on your computer.
          </p>
          <PasteLine label="Line to share what you know" id="contribute" line={startLine("contribute", origin, API_ROOT)} />
          <p className="mt-2 max-w-3xl text-ink-secondary">
            The first time takes 30 to 60 minutes. At the end, your assistant offers to look for anything new every week and leave it in your Inbox. Nothing is scheduled unless you say yes.
          </p>
        </section>

        <section aria-labelledby="librarian-heading">
          <h3 id="librarian-heading" className="flex min-h-6 items-center font-semibold text-ink-strong">Look after a topic or team</h3>
          <p className="max-w-3xl text-ink-secondary">
            If you know an area well, your assistant can be its librarian. It finds gaps, contradictions and dead links, asks you up to five questions at a time, and proposes your answers. A round takes about ten minutes.
          </p>
          <label className="mt-3 block text-xs font-medium text-ink-secondary" htmlFor="contribute-area">
            Your area
          </label>
          <select id="contribute-area" data-testid="contribute-area" value={area} onChange={(e) => setArea(e.target.value)} className="field mt-1 w-full max-w-sm">
            <option value="">Let the assistant ask me</option>
            {units.length > 0 && (
              <optgroup label="Your teams">
                {units.map((u) => (
                  <option key={u.unit_id} value={u.unit_id}>
                    {u.name}
                  </option>
                ))}
              </optgroup>
            )}
            {topics.length > 0 && (
              <optgroup label="Topics">
                {topics.map((t) => (
                  <option key={t.topic.id} value={`topic:${t.topic.id}`}>
                    {[...t.path.map((p) => p.label), t.topic.label].join(" › ")}
                  </option>
                ))}
              </optgroup>
            )}
          </select>
          <PasteLine label="Line to look after an area" id="librarian" line={startLine("librarian", origin, API_ROOT, area)} />
          {me?.can_assign_viewers && (
            <p className="mt-2 max-w-3xl text-ink-secondary">
              As a steward, you can also set up agents that do this all the time, without anyone's assistant. See{" "}
              <a href="#/agents" className="link">
                Agents
              </a>
              .
            </p>
          )}
        </section>

        <section aria-labelledby="belongs-heading">
          <h3 id="belongs-heading" className="flex min-h-6 items-center font-semibold text-ink-strong">What belongs here</h3>
          <table className="tbl w-full table-fixed">
            <thead>
              <tr>
                <th scope="col">Yes</th>
                <th scope="col">Never</th>
              </tr>
            </thead>
            <tbody>
              {BELONGS.map(([yes, never]) => (
                <tr key={yes} className="text-ink-primary">
                  <td>{yes}</td>
                  <td>{never}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        </div>

        <section aria-labelledby="happens-heading">
          <h3 id="happens-heading" className="flex min-h-6 items-center font-semibold text-ink-strong">What happens</h3>
          <ol className="space-y-2">
            {STEPS.map(([what, how], i) => (
              <li key={what} className="flex gap-2">
                <span aria-hidden="true" className="w-4 shrink-0 text-right tabular-nums text-ink-muted">{i + 1}.</span>
                <span className="text-ink-secondary">
                  <span className="font-medium text-ink-strong">{what}.</span> {how}
                </span>
              </li>
            ))}
          </ol>
          <p className="mt-3 border-t pt-3 text-xs text-ink-secondary">
            Your assistant sees what it reads before the check runs, under your firm's settings for that assistant. The check cannot recognise everything, so read each line before you approve it. None of this is used to judge anyone's work.
          </p>
        </section>
        </div>
    </Screen>
  );
}

function PasteLine({ id, label, line }: { id: string; label: string; line: string }) {
  const [copied, setCopied] = useState<string | null>(null);
  const done = copied === line;
  return (
    <div className="mt-2 flex items-start gap-2 rounded-md border border-line/[0.14] bg-obsidian-surface p-2 pl-3">
      <code data-testid={`${id}-line`} aria-label={label} className="min-w-0 flex-1 break-words py-1 text-xs leading-5 text-ink-strong">
        {line}
      </code>
      <button
        type="button"
        data-testid={`${id}-copy`}
        aria-label={`Copy: ${label.toLowerCase()}`}
        onClick={() =>
          void navigator.clipboard.writeText(line).then(
            () => setCopied(line),
            () => setCopied(null),
          )
        }
        className={`btn ${id === "contribute" ? "btn-primary" : "btn-secondary"} w-[88px] shrink-0 justify-center`}
      >
        {done ? <Check className="h-3.5 w-3.5" aria-hidden="true" /> : <Copy className="h-3.5 w-3.5" aria-hidden="true" />}
        <span aria-live="polite">{done ? "Copied" : "Copy"}</span>
      </button>
    </div>
  );
}
