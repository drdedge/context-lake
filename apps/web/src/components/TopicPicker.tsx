import { useMemo, useState } from "react";
import { X } from "lucide-react";
import type { HierarchiesDTO } from "../types/api";
import { flatten, matchedSynonym, matches } from "../utils/hierarchies";

interface TopicPickerProps {
  hierarchies: HierarchiesDTO | null;
  /** Ids of the chosen topics. */
  value: string[];
  onChange: (ids: string[]) => void;
}

/** Choose topics from the firm's hierarchies: what is chosen on top, then a list to search and tick. */
export function TopicPicker({ hierarchies, value, onChange }: TopicPickerProps) {
  const [query, setQuery] = useState("");
  const all = useMemo(() => flatten(hierarchies), [hierarchies]);
  const byId = useMemo(() => new Map(all.map((f) => [f.topic.id, f])), [all]);
  const shown = query.trim() ? all.filter((f) => matches(f.topic, query)) : all;
  const several = (hierarchies?.hierarchies.length ?? 0) > 1;
  const toggle = (id: string) => onChange(value.includes(id) ? value.filter((v) => v !== id) : [...value, id]);

  return (
    <div data-testid="topic-picker" className="space-y-2">
      {value.length > 0 && (
        <ul aria-label="Chosen topics" className="flex flex-wrap gap-1">
          {value.map((id) => {
            const label = byId.get(id)?.topic.label ?? id;
            return (
              <li key={id} className="inline-flex items-center gap-1 min-h-6 rounded border border-line/[0.14] pl-1.5 pr-0.5 text-xs text-ink-primary">
                {label}
                <button type="button" aria-label={`Remove ${label}`} onClick={() => toggle(id)} className="rounded p-1 text-ink-muted hover:bg-line/[0.08] hover:text-ink-strong">
                  <X className="h-3 w-3" aria-hidden="true" />
                </button>
              </li>
            );
          })}
        </ul>
      )}
      <input
        type="search"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && e.preventDefault()}
        placeholder="Find a topic"
        aria-label="Find a topic"
        data-testid="topic-picker-search"
        className="field w-full"
      />
      <div role="group" aria-label="Topics" className="max-h-56 overflow-y-auto rounded-md border border-line/[0.12] py-1" tabIndex={0}>
        {shown.length === 0 && <p className="px-3 py-2 text-ink-muted">No topic matches.</p>}
        {shown.map((f, i) => {
          const why = matchedSynonym(f.topic, query);
          return (
            <div key={f.topic.id}>
              {several && f.hierarchyId !== shown[i - 1]?.hierarchyId && (
                <p className="px-3 pb-0.5 pt-2 text-xs font-medium text-ink-muted">{f.hierarchyLabel}</p>
              )}
              <label
                className="flex cursor-pointer items-center gap-2 px-3 py-1 text-[13px] text-ink-primary hover:bg-line/[0.06]"
                style={{ paddingLeft: 12 + (query ? 0 : f.path.length * 16) }}
              >
                <input type="checkbox" checked={value.includes(f.topic.id)} onChange={() => toggle(f.topic.id)} data-testid={`pick-${f.topic.id}`} />
                <span>
                  {query && f.path.length > 0 && <span className="text-ink-secondary">{f.path.map((p) => p.label).join(" › ")} › </span>}
                  {f.topic.label}
                  {why && <span className="text-ink-secondary"> ({why})</span>}
                </span>
              </label>
            </div>
          );
        })}
      </div>
    </div>
  );
}
