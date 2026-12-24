import type { ReactNode } from "react";
import { Filter, RotateCcw, Settings2 } from "lucide-react";
import type { TopicDTO } from "../types/api";
import { typeLabel } from "../utils/labels";

/** The Graph screen's two menus. Both start closed. */

export interface GraphFilters {
  kind: string;
  topic: string;
  coverage: string;
  conflictsOnly: boolean;
  /** These four look at the facts on a page, so the server applies them. */
  domain_nature: string;
  epistemic_temporal: string;
  modality: string;
  ingestion_channel: string;
}

export const NO_FILTERS: GraphFilters = {
  kind: "",
  topic: "",
  coverage: "",
  conflictsOnly: false,
  domain_nature: "",
  epistemic_temporal: "",
  modality: "",
  ingestion_channel: "",
};

export interface GraphDisplay {
  names: boolean;
  areas: boolean;
  unlinked: boolean;
  motion: boolean;
  spacing: number;
}

export const DISPLAY: GraphDisplay = { names: true, areas: true, unlinked: true, motion: true, spacing: 1 };

function Menu({ label, icon, id, count, open, onOpen, children }: { label: string; icon: ReactNode; id: string; count?: number; open: boolean; onOpen: (open: boolean) => void; children: ReactNode }) {
  return (
    <div className="relative">
      <button
        type="button"
        data-testid={`graph-${id}-trigger`}
        aria-expanded={open}
        onClick={() => onOpen(!open)}
        className={`flex h-7 items-center gap-1 rounded-md border px-2 text-xs font-medium transition-colors ${
          count || open ? "border-line/[0.2] bg-obsidian-elevated text-ink-strong" : "border-line/[0.08] bg-obsidian-canvas text-ink-secondary hover:text-ink-strong"
        }`}
      >
        {icon}
        <span>{label}</span>
        {Boolean(count) && <span className="rounded bg-line/15 px-1 text-[10px] tabular-nums text-ink-strong">{count}</span>}
      </button>
      {open && (
        <div role="dialog" aria-label={label} data-testid={`graph-${id}-popover`} className="absolute right-0 top-9 z-40 w-72 space-y-2.5 rounded-lg border border-line/[0.12] bg-obsidian-surface p-3 text-xs shadow-2xl">
          {children}
        </div>
      )}
    </div>
  );
}

function Pick({ label, value, options, onChange }: { label: string; value: string; options: Array<[string, string]>; onChange: (v: string) => void }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-[11px] text-ink-secondary">{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)} className="rounded border border-line/[0.12] bg-obsidian-canvas px-2 py-1 text-xs text-ink-strong">
        <option value="">Any</option>
        {options.map(([key, text]) => (
          <option key={key} value={key}>
            {text}
          </option>
        ))}
      </select>
    </label>
  );
}

function Check({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex min-h-6 items-center justify-between">
      <span className="text-ink-primary">{label}</span>
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="h-4 w-4 accent-ink-strong" />
    </label>
  );
}

interface FilterProps {
  open: boolean;
  onOpen: (open: boolean) => void;
  filters: GraphFilters;
  onChange: (filters: GraphFilters) => void;
  kinds: string[];
  coverages: string[];
  topics: TopicDTO[];
}

export function FilterMenu({ open, onOpen, filters, onChange, kinds, coverages, topics }: FilterProps) {
  const set = (part: Partial<GraphFilters>) => onChange({ ...filters, ...part });
  const count = Object.values(filters).filter(Boolean).length;
  return (
    <Menu label="Filter" id="filter" icon={<Filter className="h-3 w-3" aria-hidden="true" />} count={count} open={open} onOpen={onOpen}>
      <Pick label="Kind of page" value={filters.kind} options={kinds.map((k) => [k, typeLabel(k)])} onChange={(kind) => set({ kind })} />
      <Pick
        label="Topic"
        value={filters.topic}
        options={topics.filter((t) => t.status === "active" || t.status === "proposed").map((t) => [t.slug, t.pref_label])}
        onChange={(topic) => set({ topic })}
      />
      {(coverages.length > 0 || filters.coverage) && <Pick label="Coverage" value={filters.coverage} options={coverages.map((c) => [c, typeLabel(c)])} onChange={(coverage) => set({ coverage })} />}
      <fieldset className="grid grid-cols-2 gap-2 border-t border-line/[0.08] pt-2">
        <legend className="sr-only">Pages holding facts that are</legend>
        <Pick
          label="Facts about"
          value={filters.domain_nature}
          options={[["financial", "Money and figures"], ["non_financial", "Anything else"]]}
          onChange={(domain_nature) => set({ domain_nature, epistemic_temporal: "" })}
        />
        <Pick label="Facts given as" value={filters.modality} options={[["quantitative", "Numbers"], ["qualitative", "Words"]]} onChange={(modality) => set({ modality })} />
        {filters.domain_nature === "financial" && (
          <Pick
            label="Figures that are"
            value={filters.epistemic_temporal}
            options={[["actual", "Actual"], ["estimate", "Estimates"], ["forecast", "Forecasts"], ["guidance", "Guidance"], ["pro_forma", "Pro forma"]]}
            onChange={(epistemic_temporal) => set({ epistemic_temporal })}
          />
        )}
        <Pick
          label="Facts added by"
          value={filters.ingestion_channel}
          options={[["human_authored", "A person"], ["agent_extracted", "An assistant"], ["automated_feed", "A data feed"], ["manual_upload", "An upload"]]}
          onChange={(ingestion_channel) => set({ ingestion_channel })}
        />
      </fieldset>
      <Check label="Only pages with facts that disagree" checked={filters.conflictsOnly} onChange={(conflictsOnly) => set({ conflictsOnly })} />
      {count > 0 && (
        <button type="button" onClick={() => onChange(NO_FILTERS)} className="btn btn-secondary btn-sm w-full">
          Clear filters
        </button>
      )}
    </Menu>
  );
}

interface DisplayProps {
  open: boolean;
  onOpen: (open: boolean) => void;
  display: GraphDisplay;
  onChange: (display: GraphDisplay) => void;
  moved: boolean;
  onPutBack: () => void;
}

export function DisplayMenu({ open, onOpen, display, onChange, moved, onPutBack }: DisplayProps) {
  const set = (part: Partial<GraphDisplay>) => onChange({ ...display, ...part });
  return (
    <Menu label="Display" id="display" icon={<Settings2 className="h-3 w-3" aria-hidden="true" />} open={open} onOpen={onOpen}>
      <Check label="Page names" checked={display.names} onChange={(names) => set({ names })} />
      <Check label="Coloured areas" checked={display.areas} onChange={(areas) => set({ areas })} />
      <Check label="Pages with no links" checked={display.unlinked} onChange={(unlinked) => set({ unlinked })} />
      <Check label="Movement" checked={display.motion} onChange={(motion) => set({ motion })} />
      <label className="block space-y-1 border-t border-line/[0.08] pt-2">
        <span className="text-ink-secondary">Space between pages</span>
        <input type="range" min={0.6} max={1.8} step={0.1} value={display.spacing} onChange={(e) => set({ spacing: Number(e.target.value) })} className="w-full accent-ink-strong" />
      </label>
      <button type="button" data-testid="graph-reset-pins" disabled={!moved} onClick={onPutBack} className="btn btn-secondary btn-sm w-full">
        <RotateCcw className="h-3 w-3" aria-hidden="true" /> Put moved pages back
      </button>
    </Menu>
  );
}
