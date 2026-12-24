import { useEffect, useState } from "react";
import { ChevronRight } from "lucide-react";
import { API_ROOT, ApiError, toolsApi } from "../api/client";
import type { AuthContextState, PrincipalMeDTO, ToolDTO, ToolsDTO } from "../types/api";
import { effectTags, inputsOf, type ToolInput } from "../utils/tools";

type Connection = keyof ToolsDTO;
const CONNECTIONS: Array<{ id: Connection; label: string; about: string }> = [
  { id: "assistants", label: "Your assistant", about: "For the assistants people use, with a personal access token. An assistant sees only what its person may see." },
  { id: "agents", label: "Hosted agents", about: "For agents a firm runs by itself, each with its own key. The organisation file says what each may do." },
];

/** The reference page for both MCP connections, drawn from the tools the server really has. */
export function ToolsView({ auth, me }: { auth: AuthContextState; me: PrincipalMeDTO | null }) {
  const [tools, setTools] = useState<ToolsDTO | null>(null);
  const [shown, setShown] = useState<Connection>("assistants");
  const [error, setError] = useState<string | null>(null);
  const reader = me?.user_id;

  useEffect(() => {
    if (!reader) return;
    let cancelled = false;
    toolsApi
      .get(auth)
      .then((t) => !cancelled && setTools(t))
      .catch((err: unknown) => !cancelled && setError(err instanceof ApiError ? err.message : "Could not load the tools. Reload the page to try again."));
    return () => {
      cancelled = true;
    };
  }, [auth, reader]);

  const connection = CONNECTIONS.find((c) => c.id === shown) ?? CONNECTIONS[0];
  const listed = tools?.[shown].tools ?? [];
  const off = tools?.assistants.tools.filter((t) => !t.on) ?? [];

  return (
    <div data-testid="tools-view" className="min-w-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-5xl px-8 py-8">
        <h2 className="text-[26px] font-semibold tracking-tight text-ink-strong">Tools</h2>
        <p className="mt-1 max-w-3xl text-sm text-ink-secondary">
          Everything an assistant or agent can do here. Changes to shared pages always go through your firm's approval rules.
        </p>

        <div role="group" aria-label="Connection" className="mt-5 inline-flex gap-1 rounded-md border border-line/[0.14] p-1">
          {CONNECTIONS.map((c) => (
            <button
              key={c.id}
              type="button"
              aria-pressed={shown === c.id}
              data-testid={`tools-${c.id}`}
              onClick={() => setShown(c.id)}
              className={`rounded px-3 py-1 text-[13px] font-medium ${shown === c.id ? "bg-tint-accent text-accent" : "text-ink-secondary hover:text-ink-strong"}`}
            >
              {c.label}
            </button>
          ))}
        </div>

        {error && (
          <p role="alert" className="mt-6 text-sm text-ink-primary">
            {error}
          </p>
        )}
        {!tools && !error && <p className="mt-6 text-sm text-ink-muted">Loading…</p>}
        {tools && (
          <>
            <p className="mt-4 max-w-3xl text-[13px] text-ink-secondary">{connection.about}</p>
            <p className="mt-1 break-all text-[13px] text-ink-secondary">
              Address:{" "}
              <code className="text-ink-strong">
                {window.location.origin}
                {API_ROOT}
                {tools[shown].path}
              </code>
            </p>
            {shown === "assistants" && off.length > 0 && (
              <p role="status" data-testid="tools-off" className="mt-3 rounded-md border border-line/[0.14] bg-obsidian-surface px-3 py-2 text-[13px] text-ink-primary">
                Your firm has switched off {off.length} of {tools.assistants.tools.length}. Assistants are not offered them, and the server refuses them. You can still do the same things yourself in this app.
              </p>
            )}
            <ul className="mt-5 divide-y divide-line/[0.1] rounded-lg border border-line/[0.14]">
              {listed.map((t) => (
                <Tool key={`${shown}-${t.name}`} tool={t} />
              ))}
            </ul>
            {me?.can_assign_viewers && (
              <section data-testid="tools-control" className="mt-8 max-w-3xl text-[13px] text-ink-secondary">
                <h3 className="text-lg font-semibold text-ink-strong">Switching tools off</h3>
                <p className="mt-1">
                  Whoever runs the wiki does this in the organisation file, then restarts it. For everyone's assistants, name <code>notes</code>, <code>changes</code> (which also cover tools added later) or a
                  single tool:
                </p>
                <pre className="mt-2 overflow-x-auto rounded border border-line/[0.1] bg-obsidian-canvas p-3 text-xs text-ink-strong">{"assistants:\n  switched_off: [changes]"}</pre>
                <p className="mt-2">For a hosted agent, shorten its <code>may</code> list. Many assistant products also let an administrator allow, ask about or block each tool. They read the same labels as this page.</p>
              </section>
            )}
          </>
        )}
      </div>
    </div>
  );
}

function Tool({ tool }: { tool: ToolDTO }) {
  const inputs = inputsOf(tool.input_schema);
  return (
    <li data-testid={`tool-${tool.name}`}>
      <details className="group">
        <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3 hover:bg-line/[0.04] [&::-webkit-details-marker]:hidden">
          <ChevronRight className="h-4 w-4 shrink-0 text-ink-muted transition-transform group-open:rotate-90" aria-hidden="true" />
          <span className="text-sm font-medium text-ink-strong">{tool.title}</span>
          <code className="text-xs text-ink-secondary">{tool.name}</code>
          <span className="ml-auto flex flex-wrap gap-1.5">
            {!tool.on && <span className="tag tag-plain">Switched off</span>}
            {effectTags(tool).map((e) => (
              <span key={e.text} className={`tag ${e.tone}`}>
                {e.text}
              </span>
            ))}
          </span>
        </summary>
        <div className="space-y-4 px-4 pb-5 pl-11 text-[13px] text-ink-primary">
          <p className="max-w-3xl">{tool.description}</p>
          {tool.needs && (
            <p className="text-ink-secondary">
              Only for agents whose <code>may</code> list has <code>{tool.needs}</code>.
            </p>
          )}
          {inputs.length > 0 ? <Inputs of={inputs} name={tool.title} /> : <p className="text-ink-secondary">It takes no input.</p>}
          {tool.examples.length > 0 && (
            <div>
              <h4 className="text-xs font-semibold text-ink-secondary">Example</h4>
              <pre className="mt-1.5 overflow-x-auto rounded border border-line/[0.1] bg-obsidian-canvas p-3 text-xs text-ink-strong">{JSON.stringify(tool.examples[0], null, 2)}</pre>
            </div>
          )}
          {tool.http && tool.http.length > 0 && (
            <div>
              <h4 className="text-xs font-semibold text-ink-secondary">Without MCP</h4>
              {tool.http.map((h) => (
                <code key={h} className="mt-1 block break-all text-xs">
                  {h}
                </code>
              ))}
            </div>
          )}
        </div>
      </details>
    </li>
  );
}

function Inputs({ of, name }: { of: ToolInput[]; name: string }) {
  const explained = of.some((i) => i.about);
  return (
    <>
      <table aria-label={`Inputs of ${name}`} className="w-full text-left">
        <thead>
          <tr className="border-b border-line/20 text-xs text-ink-secondary">
            {["Input", "Type", ...(explained ? ["About"] : [])].map((h) => (
              <th key={h} scope="col" className="py-1.5 pr-4 font-semibold">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {of.map((i) => (
            <tr key={i.name} className="border-b border-line/[0.08] align-top">
              <td className="whitespace-nowrap py-1.5 pr-4">
                <code className="text-ink-strong">{i.name}</code>
                {i.required && <span className="ml-1.5 text-xs text-ink-secondary">required</span>}
              </td>
              <td className="py-1.5 pr-4 text-ink-secondary">{i.type}</td>
              {explained && <td className="py-1.5 text-ink-secondary">{i.about}</td>}
            </tr>
          ))}
        </tbody>
      </table>
      {of
        .filter((i) => i.inside.length > 0)
        .map((i) => (
          <div key={i.name}>
            <h4 className="mb-1 text-xs font-semibold text-ink-secondary">
              Each entry of <code>{i.name}</code>
            </h4>
            <Inputs of={i.inside} name={`${name}: ${i.name}`} />
          </div>
        ))}
    </>
  );
}
