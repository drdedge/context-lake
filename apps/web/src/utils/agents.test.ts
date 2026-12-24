import { describe, expect, it } from "vitest";
import { keyFileLines, logWords, whatItMayDo } from "./agents";
import { changeSourceLabel } from "./labels";

describe("agent words", () => {
  it("says what an agent may do", () => {
    expect(whatItMayDo(["report"])).toBe("Reports what it finds.");
    expect(whatItMayDo(["report", "fix", "review"])).toBe("Reports what it finds, proposes better words and leaves notes on waiting changes.");
  });

  it("writes the lines the runner reads", () => {
    expect(keyFileLines([{ agent_id: "page-keeper", unit_id: "team-a", key: "ecla_x_y" }])).toBe("page-keeper  team-a  ecla_x_y");
  });

  it("puts the log in words", () => {
    expect(logWords({ action: "read", target: "page:close", outcome: "ok" })).toEqual({ did: "Read: page:close", ended: "" });
    expect(logWords({ action: "report", target: "", outcome: "refused: not_found" }).ended).toBe("Refused by the lake");
    expect(logWords({ action: "list_work", target: "pages", outcome: "3 to look at" }).ended).toBe("3 to look at");
  });

  it("does not call a hosted agent someone's assistant", () => {
    expect(changeSourceLabel("agent", "agent:keeper/loans")).toBe("(hosted agent)");
    expect(changeSourceLabel("agent", "elena@x.example")).toBe("through an assistant");
  });
});
