import type { ReactNode } from "react";
import {
  Building2,
  ChevronRight,
  Cpu,
  Database,
  FileText,
  FolderKanban,
  Handshake,
  Landmark,
  Layers,
  ListChecks,
  Network,
  User,
  type LucideIcon,
} from "lucide-react";

/** The parts every screen is made of, so that titles, counts and gutters line up from one to the next. */

interface ScreenProps {
  testId: string;
  title: string;
  /** How many things the screen lists, beside its title. */
  count?: ReactNode;
  /** The screen this one was opened from. */
  parent?: { label: string; href: string };
  /** Tabs or filters that belong to the title. */
  tabs?: ReactNode;
  actions?: ReactNode;
  /** Prose reads better in a narrower column; tables use the room. */
  narrow?: boolean;
  children: ReactNode;
}

/** A 48px bar with the title and controls, and the content scrolling under it from the same left edge. */
export function Screen({ testId, title, count, parent, tabs, actions, narrow, children }: ScreenProps) {
  return (
    <div data-testid={testId} className="flex min-h-0 min-w-0 flex-1 flex-col">
      <ScreenBar actions={actions}>
        {parent && (
          <nav aria-label="Breadcrumb" className="flex shrink-0 items-center gap-2 text-ink-secondary">
            <a href={parent.href} className="hover:text-ink-strong hover:underline">
              {parent.label}
            </a>
            <ChevronRight className="h-3 w-3 text-ink-muted" aria-hidden="true" />
          </nav>
        )}
        <h2 className="truncate text-sm font-semibold text-ink-strong">{title}</h2>
        {count !== undefined && <span className="shrink-0 whitespace-nowrap tabular-nums text-ink-muted">{count}</span>}
        {tabs}
      </ScreenBar>
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className={`w-full px-4 pb-12 pt-4 sm:px-6 ${narrow ? "max-w-4xl" : "max-w-screen-2xl"}`}>{children}</div>
      </div>
    </div>
  );
}

export function ScreenBar({ children, actions }: { children: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex min-h-12 shrink-0 flex-wrap items-center gap-x-4 gap-y-1 border-b px-4 py-2 sm:px-6">
      <div className="flex min-w-0 flex-1 items-center gap-2">{children}</div>
      {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

/** A choice between two to six views, drawn as one control. */
export function Segments<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: Array<{ id: T; label: string; count?: number; testId?: string }>; onChange: (id: T) => void }) {
  return (
    <div role="group" aria-label={label} className="flex items-center gap-0.5">
      {options.map((o) => (
        <button
          key={o.id}
          type="button"
          aria-pressed={value === o.id}
          data-testid={o.testId}
          onClick={() => onChange(o.id)}
          className={`inline-flex h-7 shrink-0 items-center gap-1.5 rounded-md px-2 font-medium transition-colors ${
            value === o.id ? "bg-line/[0.07] text-ink-strong" : "text-ink-secondary hover:bg-line/[0.05] hover:text-ink-strong"
          }`}
        >
          {o.label}
          {o.count !== undefined && <span className="text-xs font-normal tabular-nums text-ink-secondary">{o.count}</span>}
        </button>
      ))}
    </div>
  );
}

/** A heading inside a screen, with its count and at most one line about it. */
export function SectionHead({ id, title, count, about, actions }: { id?: string; title: ReactNode; count?: ReactNode; about?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-2">
      <div className="flex min-h-6 items-center gap-2">
        <h3 id={id} className="text-[13px] font-semibold text-ink-strong">
          {title}
          {count !== undefined && <span className="ml-2 font-normal tabular-nums text-ink-muted">{count}</span>}
        </h3>
        {actions && <div className="ml-auto flex items-center gap-2">{actions}</div>}
      </div>
      {about && <p className="max-w-3xl text-xs leading-[18px] text-ink-secondary">{about}</p>}
    </div>
  );
}

const SECTION_ICONS: Record<string, LucideIcon> = {
  org_unit: Network,
  sop: ListChecks,
  data_source: Database,
  product: Layers,
  organisation: Building2,
  instrument: Landmark,
  agreement: Handshake,
  initiative: FolderKanban,
  system: Cpu,
  person: User,
};

/** The sign for a section of the page tree, the same in the sidebar and on Home. */
export function SectionIcon({ id, className = "h-3.5 w-3.5" }: { id: string; className?: string }) {
  const Icon = SECTION_ICONS[id] ?? FileText;
  return <Icon className={`shrink-0 ${className}`} aria-hidden="true" />;
}
