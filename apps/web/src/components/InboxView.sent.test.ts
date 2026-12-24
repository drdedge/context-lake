import { describe, expect, it } from "vitest";
import { isNews } from "./InboxView";

const NOW = Date.parse("2026-12-23T00:00:00Z");
const sent = (status: string, approver?: string, decision: "approve" | "reject" = "approve", created_at = "2026-12-22T00:00:00Z") =>
  isNews({ status, author_id: "me", created_at, approvals: approver ? [{ approver_id: approver, decision }] : [] } as unknown as Parameters<typeof isNews>[0], NOW);

describe("what is listed under Sent by you", () => {
  it("everything waiting, and what someone else decided in the last two weeks", () => {
    expect(sent("proposed", undefined, "approve", "2026-01-01T00:00:00Z")).toBe(true);
    expect(sent("rejected", "steward", "reject")).toBe(true);
    expect(sent("merged", "steward")).toBe(true);
    expect(sent("merged", "steward", "approve", "2026-11-01T00:00:00Z")).toBe(false);
  });
  it("not what you withdrew, approved yourself or saved without asking anyone", () => {
    expect(sent("rejected", "me", "reject")).toBe(false);
    expect(sent("merged", "me")).toBe(false);
    expect(sent("merged")).toBe(false);
  });
});
