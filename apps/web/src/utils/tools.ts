import type { JsonSchema, ToolDTO } from "../types/api";

export interface ToolInput {
  name: string;
  required: boolean;
  type: string;
  about: string;
  /** The fields of each entry, when this is a list of things. */
  inside: ToolInput[];
}

const PLAIN: Record<string, string> = { string: "text", integer: "whole number", number: "number", boolean: "yes or no", object: "fields" };

/** A JSON Schema type in a few words: "text", "one of: a, b", "list of text". */
export function typeWords(schema: JsonSchema): string {
  if (schema.enum) return `one of: ${schema.enum.join(", ")}`;
  if (schema.const !== undefined) return `always ${String(schema.const)}`;
  const options = schema.anyOf?.filter((s) => s.type !== "null");
  if (options?.length) return options.map(typeWords).join(", or ");
  if (schema.type === "array") return schema.items ? `list of ${typeWords(schema.items)}` : "list";
  return PLAIN[schema.type ?? ""] ?? "any value";
}

function entryOf(schema: JsonSchema): JsonSchema | undefined {
  const list = schema.type === "array" ? schema : schema.anyOf?.find((s) => s.type === "array");
  return list?.items?.properties ? list.items : undefined;
}

export function inputsOf(schema: JsonSchema): ToolInput[] {
  return Object.entries(schema.properties ?? {}).map(([name, s]) => {
    const entry = entryOf(s);
    const usual = s.default !== undefined && s.default !== null && s.default !== "" ? `Usually ${JSON.stringify(s.default)}.` : "";
    return {
      name,
      required: schema.required?.includes(name) ?? false,
      type: typeWords(s),
      about: [s.description ? `${s.description.replace(/\.$/, "")}.` : "", usual].filter(Boolean).join(" "),
      inside: entry ? inputsOf(entry) : [],
    };
  });
}

/** What a careful firm asks first: does it write, and can it take something away. */
export function effectTags(t: Pick<ToolDTO, "group" | "annotations">): Array<{ text: string; tone: string }> {
  if (t.annotations.readOnlyHint) return [{ text: "Only reads", tone: "tag-ok" }];
  return [
    { text: t.group === "notes" ? "Writes personal notes" : "Writes", tone: "tag-warn" },
    ...(t.annotations.destructiveHint ? [{ text: "Can overwrite or remove", tone: "tag-bad" }] : []),
  ];
}
