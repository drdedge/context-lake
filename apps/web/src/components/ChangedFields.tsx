import type { FieldChangeDTO } from "../types/api";
import { humanize } from "../utils/labels";
import { entryText, fieldsOf, wordsOf } from "../utils/records";

const KINDS = ["sop", "data_source", "system", "profile"];

/** "attributes.record.steps" -> "Steps", in the words the page uses. */
export function fieldLabel(field: string): string {
  const key = field.replace(/^attributes\.(record\.)?/, "");
  const known = field.startsWith("attributes.record.") && KINDS.flatMap(fieldsOf).find((f) => f.key === key);
  return known ? known.label : humanize(key.replace(/_acl_groups$/, " access"));
}

function entries(field: string, value: unknown): string[] {
  if (value === null || value === undefined || value === "") return [];
  const key = field.split(".").pop() ?? "";
  const list = Array.isArray(value) ? value : [value];
  return list.map((v) => (field === "attributes.topics" ? humanize(String(v)) : entryText(key, v, wordsOf))).filter(Boolean);
}

/** What changed, field by field: taken out struck through, put in marked green. Lists show only the lines that differ. */
export function ChangedFields({ changes }: { changes: FieldChangeDTO[] }) {
  return (
    <dl className="space-y-1.5 break-words">
      {changes.map((c) => {
        const before = entries(c.field, c.old);
        const after = entries(c.field, c.new);
        const out = before.filter((v) => !after.includes(v));
        const added = after.filter((v) => !before.includes(v));
        return (
          <div key={c.field}>
            <dt className="text-ink-secondary">{fieldLabel(c.field)}</dt>
            <dd className="pl-3">
              {out.map((v) => (
                <del key={`-${v}`} className="block text-diag-conflict-soft">{v}</del>
              ))}
              {added.map((v) => (
                <ins key={`+${v}`} className="block text-diag-approved no-underline">{v}</ins>
              ))}
              {out.length + added.length === 0 && <span className="text-ink-secondary">The order changed</span>}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}
