import { describe, expect, it } from "vitest";
import { readInline, readMarkdown } from "./markdown";

describe("readMarkdown", () => {
  it("reads headings, lists, wrapped text and code", () => {
    expect(readMarkdown("# Title\n\nOne\ntwo\n\n1. First\n   more\n2. Second\n\n- a\n\n```\nx # y\n```\n")).toEqual([
      { type: "heading", level: 1, text: "Title" },
      { type: "text", text: "One two" },
      { type: "list", ordered: true, items: ["First more", "Second"] },
      { type: "list", ordered: false, items: ["a"] },
      { type: "code", text: "x # y" },
    ]);
  });

  it("reads bold and code, and leaves the rest alone", () => {
    expect(readInline("Use **both** `src:a` <b>")).toEqual([
      { type: "text", text: "Use " },
      { type: "strong", text: "both" },
      { type: "text", text: " " },
      { type: "code", text: "src:a" },
      { type: "text", text: " <b>" },
    ]);
  });
});
