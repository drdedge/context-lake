import { describe, expect, it } from "vitest";
import { effectTags, inputsOf, typeWords } from "./tools";

describe("tool words", () => {
  it("puts a type in words", () => {
    expect(typeWords({ anyOf: [{ type: "string", enum: ["team", "firm"] }, { type: "null" }] })).toBe("one of: team, firm");
    expect(typeWords({ type: "array", items: { type: "string" } })).toBe("list of text");
    expect(typeWords({})).toBe("any value");
  });

  it("lists inputs, and the fields inside a list", () => {
    const [title, items] = inputsOf({
      type: "object",
      required: ["items"],
      properties: {
        title: { type: "string", default: "x" },
        items: { type: "array", items: { type: "object", required: ["key"], properties: { key: { type: "string", description: "A name" } } } },
      },
    });
    expect(title).toMatchObject({ required: false, about: 'Usually "x".', inside: [] });
    expect(items).toMatchObject({ required: true, type: "list of fields", inside: [{ name: "key", required: true, about: "A name." }] });
  });

  it("says what a tool can do", () => {
    const hints = { title: "", idempotentHint: true, openWorldHint: false };
    expect(effectTags({ group: "read", annotations: { ...hints, readOnlyHint: true, destructiveHint: false } }).map((t) => t.text)).toEqual(["Only reads"]);
    expect(effectTags({ group: "notes", annotations: { ...hints, readOnlyHint: false, destructiveHint: true } })).toHaveLength(2);
  });
});
