import { useState } from "react";
import { ChevronDown, ChevronUp, Layers } from "lucide-react";
import type { Detail, GroupBy, LinkDetail, Scene, SceneGroup } from "../graph/arrange";
import { groupHue } from "../graph/paint";

interface GraphPanelProps {
  scene: Scene;
  dark: boolean;
  detail: Detail;
  links: LinkDetail;
  groupBy: GroupBy;
  /** The firm's topic hierarchies that can group the pages. */
  hierarchies: Array<{ id: string; label: string }>;
  marks: { conflict: boolean; privateSide: boolean; unlinked: boolean };
  open: boolean;
  onOpen: (open: boolean) => void;
  onDetail: (detail: Detail) => void;
  onLinks: (links: LinkDetail) => void;
  onGroupBy: (by: GroupBy) => void;
  onToggleGroup: (group: SceneGroup) => void;
  onGoToGroup: (id: string) => void;
}

const DETAILS: Array<[Detail, string, string]> = [
  ["groups", "Groups", "One bubble per group"],
  ["key", "Key pages", "The most linked pages of each group"],
  ["all", "Every page", "All pages, with nothing folded away"],
];
const LINKS: Array<[LinkDetail, string, string]> = [
  ["none", "None", "No links until you point at a page"],
  ["main", "Main", "The few that show how things hang together"],
  ["all", "All", "Every link between the pages shown"],
];

function Choice<T extends string>({ name, id, value, options, onChange }: { name: string; id: string; value: T; options: Array<[T, string, string]>; onChange: (v: T) => void }) {
  return (
    <div role="group" aria-label={name}>
      <div className="mb-1 text-xs font-medium text-ink-secondary">{name}</div>
      <div className="flex rounded-md border border-line/[0.12] bg-obsidian-canvas p-0.5">
        {options.map(([key, label, title]) => (
          <button
            key={key}
            type="button"
            title={title}
            aria-pressed={value === key}
            data-testid={`graph-${id}-${key}`}
            onClick={() => onChange(key)}
            className={`min-h-6 flex-auto whitespace-nowrap rounded px-1.5 text-xs font-medium transition-colors ${
              value === key ? "bg-line/[0.1] text-ink-strong" : "text-ink-secondary hover:bg-line/[0.06] hover:text-ink-strong"
            }`}
          >
            {label}
          </button>
        ))}
      </div>
    </div>
  );
}

/** How much the graph shows and how it is grouped, with the groups by name. */
export function GraphPanel(props: GraphPanelProps) {
  const { scene, dark, open } = props;
  const [all, setAll] = useState(false);
  const groups = all ? scene.groups : scene.groups.slice(0, 10);
  if (!open) {
    return (
      <button type="button" data-testid="graph-panel-open" onClick={() => props.onOpen(true)} className="btn btn-sm absolute left-3 top-3 z-20 border-line/[0.14] bg-obsidian-canvas text-ink-primary shadow-md hover:bg-obsidian-hover">
        <Layers className="h-3.5 w-3.5" aria-hidden="true" /> Detail and groups
      </button>
    );
  }
  return (
    <section
      aria-label="Detail and groups"
      data-testid="graph-panel"
      className="absolute left-3 top-3 z-20 flex max-h-[calc(100%-72px)] w-[238px] flex-col rounded-lg border border-line/[0.14] bg-obsidian-canvas"
    >
      <div className="space-y-3 p-3">
        <Choice name="Pages" id="detail" value={props.detail} options={DETAILS} onChange={props.onDetail} />
        <Choice name="Links" id="links" value={props.links} options={LINKS} onChange={props.onLinks} />
        <label className="block">
          <span className="mb-1 block text-xs font-medium text-ink-secondary">Group by</span>
          <select data-testid="graph-group-by" value={props.groupBy} onChange={(e) => props.onGroupBy(e.target.value)} className="field w-full py-1 text-xs">
            {props.hierarchies.map((h) => (
              <option key={h.id} value={h.id}>
                {h.label}
              </option>
            ))}
            <option value="links">Pages that link to each other</option>
            <option value="kind">Kind of page</option>
          </select>
        </label>
      </div>
      <ul className="min-h-0 flex-1 overflow-y-auto border-t border-line/[0.08] py-1.5" aria-label="Groups" tabIndex={0}>
        {groups.map((g) => (
          <li key={g.id} className="group flex items-center pr-1.5 hover:bg-line/[0.05]">
            <button type="button" data-testid={`graph-group-${g.id}`} onClick={() => props.onGoToGroup(g.id)} title={`Go to ${g.label}`} className="flex min-h-7 min-w-0 flex-1 items-center gap-2 pl-3 text-left">
              <span aria-hidden="true" className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: `rgb(${groupHue(g.colour, g.id, dark)})` }} />
              <span className="min-w-0 flex-1 truncate text-xs text-ink-primary">{g.label}</span>
              <span className="shrink-0 pr-1 text-xs tabular-nums text-ink-secondary">{g.count.toLocaleString("en-GB")}</span>
            </button>
            <button
              type="button"
              aria-label={g.shown === g.count ? `Fold ${g.label} into a bubble` : `Show every page of ${g.label}`}
              title={g.shown === g.count ? "Fold into a bubble" : "Show every page"}
              onClick={() => props.onToggleGroup(g)}
              className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded text-ink-secondary hover:bg-line/[0.1] hover:text-ink-strong focus-visible:opacity-100 group-hover:opacity-100 [@media(hover:hover)]:opacity-0"
            >
              {g.shown === g.count ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
            </button>
          </li>
        ))}
        {scene.groups.length > 10 && (
          <li>
            <button type="button" onClick={() => setAll(!all)} className="min-h-7 w-full px-3 text-left text-xs text-diag-upstream-soft hover:underline">
              {all ? "Fewer groups" : `${scene.groups.length - 10} more groups`}
            </button>
          </li>
        )}
      </ul>
      <div className="flex items-end justify-between gap-2 border-t border-line/[0.08] px-3 py-1.5">
        <ul className="space-y-0.5 text-xs text-ink-secondary" aria-label="Marks">
          {props.marks.conflict && <Mark className="border-2 border-diag-conflict">Facts that disagree</Mark>}
          {props.marks.privateSide && <Mark className="border-2 border-diag-downstream">Private side</Mark>}
          {props.marks.unlinked && <Mark className="border border-ink-secondary">No links</Mark>}
        </ul>
        <button type="button" data-testid="graph-panel-close" onClick={() => props.onOpen(false)} className="min-h-6 shrink-0 text-xs text-ink-secondary hover:text-ink-strong hover:underline">
          Hide
        </button>
      </div>
    </section>
  );
}

function Mark({ className, children }: { className: string; children: string }) {
  return (
    <li className="flex items-center gap-1.5">
      <span aria-hidden="true" className={`h-2.5 w-2.5 rounded-full ${className}`} />
      {children}
    </li>
  );
}
