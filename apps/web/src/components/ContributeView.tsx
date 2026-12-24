import { useMemo, useState } from "react";
import { Check, Copy } from "lucide-react";
import { API_ROOT } from "../api/client";
import type { HierarchiesDTO, PrincipalMeDTO } from "../types/api";
import { startLine } from "../utils/contribute";
import { flatten } from "../utils/hierarchies";
import { normalizeUnits } from "../utils/layers";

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
    <div data-testid="contribute-view" className="min-w-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-4xl px-8 py-8">
        <h2 className="text-[26px] font-semibold tracking-tight text-ink-strong">Contribute</h2>
        <p className="mt-1 max-w-3xl text-sm text-ink-secondary">
          You know which app to open, whom to ask and what happens at month end. Most of it is not written down. Your assistant can find it in your work and propose it for the wiki, and you decide what goes in.
        </p>

        <section aria-labelledby="share-heading" className="mt-7">
          <h3 id="share-heading" className="text-lg font-semibold text-ink-strong">Share what you know</h3>
          <p className="mt-1 text-[13px] text-ink-secondary">
            First{" "}
            <button type="button" data-testid="contribute-connect" onClick={onConnect} className="link">
              connect your assistant
            </button>
            . Then paste this into Claude Code, Codex or another assistant on your computer.
          </p>
          <PasteLine label="Line to share what you know" id="contribute" line={startLine("contribute", origin, API_ROOT)} />
          <p className="mt-2.5 text-[13px] text-ink-secondary">
            The first time takes 30 to 60 minutes. At the end, your assistant offers to look for anything new every week and leave it in your Inbox. Nothing is scheduled unless you say yes.
          </p>
        </section>

        <section aria-labelledby="librarian-heading" className="mt-9">
          <h3 id="librarian-heading" className="text-lg font-semibold text-ink-strong">Look after a topic or team</h3>
          <p className="mt-1 text-[13px] text-ink-secondary">
            If you know an area well, your assistant can be its librarian. It finds gaps, contradictions and dead links, asks you up to five questions at a time, and proposes your answers. A round takes about ten minutes.
          </p>
          <label className="mt-3 block text-[13px] font-medium text-ink-strong" htmlFor="contribute-area">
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
            <p className="mt-2.5 text-[13px] text-ink-secondary">
              As a steward, you can also set up agents that do this all the time, without anyone's assistant. See{" "}
              <a href="#/agents" className="link">
                Agents
              </a>
              .
            </p>
          )}
        </section>

        <section aria-labelledby="belongs-heading" className="mt-9">
          <h3 id="belongs-heading" className="text-lg font-semibold text-ink-strong">What belongs here</h3>
          <table className="mt-2 w-full table-fixed text-left text-[13px]">
            <thead>
              <tr className="border-b border-line/20 text-xs text-ink-secondary">
                <th scope="col" className="py-2 pr-6 font-semibold">Yes</th>
                <th scope="col" className="py-2 font-semibold">Never</th>
              </tr>
            </thead>
            <tbody>
              {BELONGS.map(([yes, never]) => (
                <tr key={yes} className="border-b border-line/[0.08] align-top text-ink-primary">
                  <td className="py-2 pr-6">{yes}</td>
                  <td className="py-2">{never}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <section aria-labelledby="happens-heading" className="mt-9">
          <h3 id="happens-heading" className="text-lg font-semibold text-ink-strong">What happens</h3>
          <ol className="mt-2 space-y-2.5 text-[13px]">
            {STEPS.map(([what, how], i) => (
              <li key={what} className="flex gap-3">
                <span aria-hidden="true" className="w-4 shrink-0 text-right tabular-nums text-ink-muted">{i + 1}.</span>
                <span className="text-ink-secondary">
                  <span className="font-medium text-ink-strong">{what}.</span> {how}
                </span>
              </li>
            ))}
          </ol>
          <p className="mt-4 max-w-3xl text-[13px] text-ink-secondary">
            Your assistant sees what it reads before the check runs, under your firm's settings for that assistant. The check cannot recognise everything, so read each line before you approve it. None of this is used to judge anyone's work.
          </p>
        </section>
      </div>
    </div>
  );
}

function PasteLine({ id, label, line }: { id: string; label: string; line: string }) {
  const [copied, setCopied] = useState<string | null>(null);
  const done = copied === line;
  return (
    <div className="mt-3 flex items-stretch overflow-hidden rounded-md border border-accent/60">
      <code data-testid={`${id}-line`} aria-label={label} className="min-w-0 flex-1 break-words bg-obsidian-surface px-3.5 py-3 text-[13px] text-ink-strong">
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
        className="flex w-24 shrink-0 items-center justify-center gap-1.5 bg-accent text-[13px] font-medium text-accent-ink hover:bg-accent-hover"
      >
        {done ? <Check className="h-3.5 w-3.5" aria-hidden="true" /> : <Copy className="h-3.5 w-3.5" aria-hidden="true" />}
        <span aria-live="polite">{done ? "Copied" : "Copy"}</span>
      </button>
    </div>
  );
}
