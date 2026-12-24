import { describe, expect, it } from "vitest";
import { startLine } from "./contribute";
import { parseHash, routeHref } from "./wikiLinks";

describe("the text to paste", () => {
  it("asks for the tool, and gives the address of the lake it was copied from", () => {
    const line = startLine("contribute", "https://apps.example.com", "/ecl");
    expect(line).toContain("Call its contribute_guide tool and follow it.");
    expect(line).toContain("read https://apps.example.com/ecl/agent/v1/contribute.txt instead");
    expect(startLine("contribute", "http://localhost:8000", "")).toContain("read http://localhost:8000/agent/v1/contribute.txt instead");
  });

  it("names the area a librarian looks after", () => {
    expect(startLine("librarian", "https://x.example", "/ecl", "topic:liquidity")).toContain("with role librarian and area topic:liquidity, and follow it.");
    expect(startLine("librarian", "https://x.example", "/ecl")).toContain("Help me look after my topic or team in the Context Lake.");
  });

  it("has a page of its own", () => {
    expect(parseHash(routeHref({ name: "contribute" }))).toEqual({ name: "contribute" });
  });
});
