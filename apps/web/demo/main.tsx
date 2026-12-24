/** The web app as it is, on an invented firm, with no server: every request is answered by server.ts. */
import { useState } from "react";
import ReactDOM from "react-dom/client";
import { App } from "../src/App";
import "../src/index.css";
import { markTourSeen } from "../src/tour/tour";
import { DemoServer, OWEN, PRIYA } from "./server";
import "./demo.css";

const PEOPLE = [
  { id: PRIYA, name: "Priya" },
  { id: OWEN, name: "Owen, steward" },
];

interface Step { title: string; text: string; who: string; hash: string }
const stepsFor = (server: DemoServer): Step[] => [
  { title: "Find out where a figure lives", text: "Fund AUM keeps changing, so the wiki never stores it. This page says where to get it, who owns it and, under “Used by”, which procedures rely on it.", who: PRIYA, hash: "#/page/src%3Amonth-end-pack" },
  { title: "Browse by the firm's own topics", text: "The firm lists its topics in one file. The tabs also sort pages by when they matter and by region.", who: PRIYA, hash: "#/topics" },
  { title: "Approve what an assistant learned", text: "Priya's assistant helped with a letter and wants to keep four things. Tick what the team should know too, then approve. It also asked to save the fund's AUM. The wiki refused and told it which source to point to.", who: PRIYA, hash: `#/proposal/${encodeURIComponent(server.proposalId)}` },
  { title: "Decide as the steward", text: "You are now Owen. Whatever Priya approved for the whole team waits here for a steward, who has the last word.", who: OWEN, hash: "#/inbox" },
  { title: "See it in the wiki", text: "You are Priya again. If Owen approved the new procedure, it is now under “Used by” on the report it relies on.", who: PRIYA, hash: "#/page/src%3Aattribution-report" },
];

function Demo({ server }: { server: DemoServer }) {
  const [who, setWho] = useState(server.user);
  const [step, setStep] = useState(-1); // -1 before the first one
  const [open, setOpen] = useState(true);
  const steps = stepsFor(server);
  const become = (id: string) => {
    server.user = id;
    setWho(id);
  };
  const go = (i: number) => {
    window.location.hash = steps[i].hash;
    become(steps[i].who);
    setStep(i);
  };
  const last = step === steps.length - 1;
  return (
    <div className="flex h-dvh flex-col bg-obsidian-canvas text-ink-primary">
      <div className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-1.5 border-b border-line/[0.1] bg-tint-accent px-4 py-2 text-[13px]">
        <p className="mr-auto">
          <strong className="font-semibold text-ink-strong">Demo.</strong> The firm, people and pages are invented. What you change is gone when you reload.
        </p>
        {!open && (
          <button type="button" onClick={() => setOpen(true)} className="link">
            Show me around
          </button>
        )}
        <div role="group" aria-label="See it as" className="flex items-center gap-1.5">
          <span className="text-ink-secondary">See it as</span>
          {PEOPLE.map((p) => (
            <button key={p.id} type="button" aria-pressed={who === p.id} onClick={() => become(p.id)} className={`btn btn-sm ${who === p.id ? "btn-primary" : "btn-secondary"}`}>
              {p.name}
            </button>
          ))}
        </div>
      </div>
      <div className="demo-app min-h-0 flex-1">
        <App key={who} />
      </div>
      {open && (
        <section aria-label="Things to try" className="flex shrink-0 flex-wrap items-center gap-x-6 gap-y-2 border-t border-line/20 bg-obsidian-surface px-4 py-3 text-[13px]">
          <p className="min-w-[16rem] flex-1" aria-live="polite">
            <strong className="font-semibold text-ink-strong">{step < 0 ? "Five things to try" : `${step + 1} of ${steps.length}. ${steps[step].title}`}</strong>
            <span className="block text-ink-secondary">
              {step < 0 ? "Follow a figure to its source, then see what an assistant learned get approved by a person and by the steward. Or just look around." : steps[step].text}
            </span>
          </p>
          <div className="ml-auto flex items-center gap-2">
            <button type="button" onClick={() => setOpen(false)} className="btn btn-quiet btn-sm">{last ? "Close" : "Hide"}</button>
            {step > 0 && <button type="button" onClick={() => go(step - 1)} className="btn btn-secondary btn-sm">Back</button>}
            {!last && <button type="button" onClick={() => go(step + 1)} className="btn btn-primary btn-sm">{step < 0 ? "Start" : "Next"}</button>}
          </div>
        </section>
      )}
    </div>
  );
}

async function start() {
  const root = document.getElementById("root")!;
  try {
    const answer = await fetch("./data.json");
    if (!answer.ok) throw new Error(`HTTP ${answer.status}`);
    const server = new DemoServer(await answer.text());
    server.install(window);
    // There is no server to send news, and the list of things to try takes the place of the tour's first visit
    Object.defineProperty(window, "EventSource", { value: undefined, configurable: true });
    markTourSeen();
    // A link inside the page moves the page, whatever frame it is shown in
    document.addEventListener("click", (e) => {
      const link = (e.target as Element | null)?.closest?.('a[href^="#/"]');
      if (!link || e.ctrlKey || e.metaKey || e.shiftKey) return;
      e.preventDefault();
      window.location.hash = link.getAttribute("href")!;
    });
    ReactDOM.createRoot(root).render(<Demo server={server} />);
  } catch {
    root.textContent = "The demo could not be loaded. Reload the page to try again.";
  }
}
void start();
