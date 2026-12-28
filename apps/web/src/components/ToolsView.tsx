import { useEffect, useState } from "react";
import { Check, ChevronRight, Copy } from "lucide-react";
import { API_ROOT, ApiError, toolsApi } from "../api/client";
import type { AuthContextState, PrincipalMeDTO, ToolDTO, ToolsDTO } from "../types/api";
import { Screen, SectionHead, Segments } from "./Screen";
import { effectTags, inputsOf, type ToolInput } from "../utils/tools";

type Connection = keyof ToolsDTO;
const CONNECTIONS: Array<{ id: Connection; label: string; about: string }> = [
  { id: "assistants", label: "Your assistant", about: "People connect their own assistant with a personal access token, and it sees only what they may see." },
  { id: "agents", label: "Hosted agents", about: "Agents that the firm runs by itself have a key each, and the organisation file says what each may do." },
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
    <Screen
      testId="tools-view"
      title="Tools"
      count={tools ? listed.length : undefined}
      tabs={<Segments label="Connection" value={shown} onChange={setShown} options={CONNECTIONS.map((c) => ({ id: c.id, label: c.label, testId: `tools-${c.id}` }))} />}
    >
        {error && (
          <p role="alert" className="notice notice-bad mb-4">
            {error}
          </p>
        )}
        {!tools && !error && <p className="text-ink-muted">Loading…</p>}
        {tools && (
          <>
            <p className="max-w-3xl text-ink-secondary">Changes to shared pages always go through your firm's approval rules. {connection.about}</p>
            <Address url={`${window.location.origin}${API_ROOT}${tools[shown].path}`} />
            {shown === "assistants" && off.length > 0 && (
              <p role="status" data-testid="tools-off" className="notice mt-3">
                Your firm has switched off {off.length} of {tools.assistants.tools.length}. Assistants are not offered them, and the server refuses them. You can still do the same things yourself in this app.
              </p>
            )}
            {[
              { title: "Reads the wiki", tools: listed.filter((t) => t.annotations.readOnlyHint) },
              { title: "Writes or proposes", tools: listed.filter((t) => !t.annotations.readOnlyHint) },
            ]
              .filter((g) => g.tools.length > 0)
              .map((g) => (
                <section key={g.title} className="mt-5">
                  <SectionHead title={g.title} count={g.tools.length} />
                  <ul className="divide-y divide-line/[0.06] border-y">
                    {g.tools.map((t) => (
                      <Tool key={`${shown}-${t.name}`} tool={t} />
                    ))}
                  </ul>
                </section>
              ))}
            {me?.can_assign_viewers && (
              <section data-testid="tools-control" className="mt-6 max-w-3xl text-ink-secondary">
                <h3 className="text-[13px] font-semibold text-ink-strong">Switching tools off</h3>
                <p className="mt-1">
                  Whoever runs the wiki does this in the organisation file, then restarts it. For everyone's assistants, name <code>notes</code>, <code>changes</code> (which also cover tools added later) or a
                  single tool:
                </p>
                <pre className="mt-2 overflow-x-auto rounded-md bg-obsidian-surface p-3 text-xs text-ink-strong">{"assistants:\n  switched_off: [changes]"}</pre>
                <p className="mt-2">For a hosted agent, shorten its <code>may</code> list. Many assistant products also let an administrator allow, ask about or block each tool. They read the same labels as this page.</p>
              </section>
            )}
          </>
        )}
    </Screen>
  );
}

function Address({ url }: { url: string }) {
  const [copied, setCopied] = useState<string | null>(null);
  const done = copied === url;
  return (
    <p className="mt-1 flex flex-wrap items-center gap-1 text-ink-secondary">
      Address: <code className="break-all text-ink-strong">{url}</code>
      <button
        type="button"
        aria-label={done ? "Copied" : "Copy the address"}
        title="Copy the address"
        onClick={() =>
          void navigator.clipboard.writeText(url).then(
            () => setCopied(url),
            () => setCopied(null),
          )
        }
        className="btn-icon"
      >
        {done ? <Check className="h-3.5 w-3.5" aria-hidden="true" /> : <Copy className="h-3.5 w-3.5" aria-hidden="true" />}
      </button>
    </p>
  );
}

function Tool({ tool }: { tool: ToolDTO }) {
  const inputs = inputsOf(tool.input_schema);
  return (
    <li data-testid={`tool-${tool.name}`}>
      <details className="group">
        <summary className="flex cursor-pointer list-none flex-wrap items-center min-h-8 gap-x-2 gap-y-1 rounded-md py-1 hover:bg-line/[0.04] [&::-webkit-details-marker]:hidden">
          <ChevronRight className="h-3.5 w-3.5 shrink-0 text-ink-muted transition-transform group-open:rotate-90" aria-hidden="true" />
          <span className="font-medium text-ink-strong">{tool.title}</span>
          <code className="text-xs text-ink-secondary">{tool.name}</code>
          <span className="ml-auto flex flex-wrap gap-x-4 pr-1">
            {!tool.on && <span className="tag tag-plain">Switched off</span>}
            {effectTags(tool).map((e) => (
              <span key={e.text} className={`tag ${e.tone === "tag-ok" ? "tag-plain" : e.tone}`}>
                {e.text}
              </span>
            ))}
          </span>
        </summary>
        <div className="max-w-5xl space-y-4 pb-5 pl-[22px] pt-1 text-ink-primary">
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
              <pre className="mt-1.5 overflow-x-auto rounded-md bg-obsidian-surface p-3 text-xs text-ink-strong">{JSON.stringify(tool.examples[0], null, 2)}</pre>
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
      <table aria-label={`Inputs of ${name}`} className="tbl w-full">
        <thead>
          <tr>
            {["Input", "Type", ...(explained ? ["About"] : [])].map((h) => (
              <th key={h} scope="col" className={h === "Input" ? "w-52" : h === "Type" && explained ? "w-44" : ""}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {of.map((i) => (
            <tr key={i.name} >
              <td className="whitespace-nowrap">
                <code className="text-ink-strong">{i.name}</code>
                {i.required && <span className="ml-1.5 text-xs text-ink-secondary">required</span>}
              </td>
              <td className="text-ink-secondary">{i.type}</td>
              {explained && <td className="text-ink-secondary">{i.about}</td>}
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
