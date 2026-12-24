import { useEffect, useRef } from "react";
import { Plus, X } from "lucide-react";
import { entryText, fieldsOf, relink, tidy, wordsOf, type Column, type FieldSpec, type RecordFields, type ShowLink } from "../utils/records";
import { resolveLink } from "../utils/wikiLinks";
import { LinkedText, useLinkIndex } from "./LinkedText";

function useShowLink(): ShowLink {
  const index = useLinkIndex();
  return (link) => {
    const name = wordsOf(link).replace(/[[\]|]/g, " ");
    const ref = (link as { ref?: string } | null)?.ref;
    return ref && resolveLink(index, ref) ? `[[${ref}|${name}]]` : name;
  };
}

/** A record to read, under the same headings as its page. */
export function RecordView({ fields }: { fields: RecordFields }) {
  const show = useShowLink();
  const shown = tidy(fields) as RecordFields;
  return (
    <dl className="space-y-2">
      {fieldsOf(fields.kind)
        .filter((f) => shown[f.key] !== undefined)
        .map((f) => {
          const value = shown[f.key];
          const List = f.key === "steps" ? "ol" : "ul";
          return (
            <div key={f.key} className="grid gap-x-4 gap-y-0.5 sm:grid-cols-[9rem_1fr]">
              <dt className="text-ink-secondary">{f.label}</dt>
              <dd className="min-w-0 break-words text-ink-primary">
                {Array.isArray(value) ? (
                  <List className={`space-y-0.5 ${f.key === "steps" ? "list-decimal pl-5" : ""}`}>
                    {value.map((v, i) => (
                      <li key={i}>
                        <LinkedText text={entryText(f.key, v, show)} autoLink={false} />
                      </li>
                    ))}
                  </List>
                ) : (
                  <LinkedText text={f.shape === "links" ? show(value) : wordsOf(value)} autoLink={false} />
                )}
              </dd>
            </div>
          );
        })}
      {fieldsOf(fields.kind).some((f) => f.key === "owner") && !shown.owner && (
        <div className="grid gap-x-4 gap-y-0.5 sm:grid-cols-[9rem_1fr]">
          <dt className="text-ink-secondary">Owner</dt>
          <dd className="text-ink-secondary">None named yet</dd>
        </div>
      )}
    </dl>
  );
}

interface EditorProps {
  /** Tells apart two editors on one screen. */
  id: string;
  fields: RecordFields;
  specs: FieldSpec[];
  onChange: (next: RecordFields) => void;
}

/** The same record as boxes to write in. Rows can be added and removed. */
export function RecordEditor({ id, fields, specs, onChange }: EditorProps) {
  const set = (key: string, value: unknown) => onChange({ ...fields, [key]: value });
  return (
    <div className="space-y-3">
      {specs.map((f) => {
        const fid = `${id}-${f.key}`;
        const value = fields[f.key];
        if (f.shape === "rows")
          return <Rows key={f.key} id={fid} spec={f} value={(value as RecordFields[] | undefined) ?? []} onChange={(v) => set(f.key, v)} />;
        const many = f.shape === "lines" || Array.isArray(value) || f.key === "followed_by" || f.key === "systems" || f.key === "data_sources";
        const list = Array.isArray(value) ? value : [];
        const words = many ? list.map(wordsOf).join("\n") : wordsOf(value);
        const change = (next: string) => {
          if (f.shape === "text") set(f.key, next);
          else if (f.shape === "lines") set(f.key, next === "" ? [] : next.split("\n"));
          else if (!many) set(f.key, next === "" ? null : relink(value, next));
          else set(f.key, next === "" ? [] : next.split("\n").map((w) => list.find((l) => wordsOf(l) === w) ?? { name: w }));
        };
        return (
          <div key={f.key} className="grid gap-x-4 gap-y-1 sm:grid-cols-[9rem_1fr]">
            <label htmlFor={fid} className="pt-1.5 text-ink-secondary">
              {f.label}
              {many && <span className="block text-xs text-ink-muted">one per line</span>}
            </label>
            <textarea id={fid} className="field w-full" rows={many ? Math.max(2, list.length + 1) : words.length > 70 ? 3 : 1} value={words} onChange={(e) => change(e.target.value)} />
          </div>
        );
      })}
    </div>
  );
}

/** Which pages a box that names another page can offer. */
const OFFERS: Record<string, string[]> = {
  system: ["app:"],
  source: ["src:", "app:"],
  sop: ["sop:"],
  team: ["unit:"],
  from_team: ["unit:"],
  to_team: ["unit:"],
};

function Rows({ id, spec, value, onChange }: { id: string; spec: FieldSpec; value: RecordFields[]; onChange: (next: RecordFields[]) => void }) {
  const [main, ...rest] = spec.columns ?? [];
  const index = useLinkIndex();
  const list = useRef<HTMLDivElement>(null);
  const added = useRef(false);
  useEffect(() => {
    // The next thing someone does after adding a row is write in it
    if (added.current) list.current?.lastElementChild?.querySelector("input")?.focus();
    added.current = false;
  }, [value.length]);
  const put = (i: number, col: Column, words: string) =>
    onChange(value.map((r, n) => (n === i ? { ...r, [col.key]: col.link ? (words === "" ? null : relink(r[col.key], words)) : words } : r)));
  const box = (r: RecordFields, i: number, col: Column) => (
    <input
      aria-label={`${spec.label} ${i + 1}: ${col.label}`}
      placeholder={col.label}
      className="field w-full"
      list={col.link ? `${id}-${col.key}-pages` : undefined}
      value={wordsOf(r[col.key])}
      onChange={(e) => put(i, col, e.target.value)}
    />
  );
  return (
    <fieldset className="grid gap-x-4 gap-y-1 sm:grid-cols-[9rem_1fr]" data-testid={id}>
      <legend className="contents">
        <span className="pt-1.5 text-ink-secondary">{spec.label}</span>
      </legend>
      {rest.filter((c) => c.link).map((c) => (
        <datalist key={c.key} id={`${id}-${c.key}-pages`}>
          {[...index.byKey.entries()]
            .filter(([key]) => (OFFERS[c.key] ?? []).some((p) => key.startsWith(p)))
            .map(([key, t]) => (
              <option key={key} value={t.title} />
            ))}
        </datalist>
      ))}
      <div className="space-y-2 sm:col-start-2">
        <div ref={list} className="space-y-2">
        {value.map((r, i) => (
          <div key={i} className="flex items-start gap-2">
            <span className="w-4 shrink-0 pt-1.5 text-right text-xs tabular-nums text-ink-muted">{i + 1}</span>
            <div className="grid min-w-0 flex-1 gap-1.5 sm:grid-cols-2">
              {main && <div className="sm:col-span-2">{box(r, i, main)}</div>}
              {rest.map((col) => (
                <div key={col.key}>{box(r, i, col)}</div>
              ))}
            </div>
            <button
              type="button"
              aria-label={`Remove ${spec.label} ${i + 1}`}
              onClick={() => onChange(value.filter((_, n) => n !== i))}
              className="rounded p-1.5 text-ink-muted hover:bg-line/[0.08] hover:text-ink-strong"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        ))}
        </div>
        <button
          type="button"
          onClick={() => {
            added.current = true;
            onChange([...value, {}]);
          }}
          className="btn btn-quiet btn-sm"
        >
          <Plus className="h-3.5 w-3.5" aria-hidden="true" /> Add {spec.row === "item" ? "an item" : `a ${spec.row}`}
        </button>
      </div>
    </fieldset>
  );
}
