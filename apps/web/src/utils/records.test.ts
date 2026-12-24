import { describe, expect, it } from "vitest";
import { entryText, fieldsOf, relink, tidy, wordsOf } from "./records";

const show = (l: unknown) => `[${wordsOf(l)}]`;

describe("records", () => {
  it("writes entries the way the page does", () => {
    expect(entryText("steps", { do: "Draft the letter", system: { name: "Reporting" }, check: "It adds up" }, show)).toBe(
      "Draft the letter in [Reporting]. Check: It adds up",
    );
    expect(entryText("inputs", { what: "Fund AUM", source: { ref: "src:a", name: "Admin feed" } }, show)).toBe("Fund AUM from [Admin feed]");
    expect(entryText("outputs", { what: "Pack" }, show)).toBe("Pack");
    expect(entryText("followed_by", { name: "Credit" }, show)).toBe("[Credit]");
  });

  it("keeps a link until its words change", () => {
    const link = { ref: "src:a", name: "Admin feed" };
    expect(relink(link, "Admin feed")).toBe(link);
    expect(relink(link, "Other")).toEqual({ name: "Other" });
  });

  it("leaves out blank rows, lines and links", () => {
    expect(tidy({ name: "A ", steps: [{ do: "One", system: { name: "" } }, { do: " " }], exceptions: ["", "Late"], owner: "" })).toEqual({
      name: "A",
      steps: [{ do: "One" }],
      exceptions: ["Late"],
    });
  });

  it("knows every kind", () => {
    for (const kind of ["system", "data_source", "sop", "profile"]) expect(fieldsOf(kind).length).toBeGreaterThan(4);
    expect(fieldsOf("other")).toEqual([]);
  });
});
