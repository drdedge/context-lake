import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiUrl, curationApi } from "./client";
import type { AuthContextState } from "../types/api";

const auth: AuthContextState = { userId: "user:test", actorMode: "obo", channelMode: "direct", groupsOverage: false };

function mockFetch(status: number, body: unknown) {
  const fn = vi.fn(async (_url: string, _init?: RequestInit) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => vi.unstubAllGlobals());

describe("curationApi.inbox", () => {
  it("surfaces a missing endpoint as an error (the backend always serves the inbox)", async () => {
    mockFetch(404, { detail: "Not Found" });
    await expect(curationApi.inbox(auth, "mine")).rejects.toBeInstanceOf(ApiError);
  });

  it("requests the role and fills missing sections with empty lists", async () => {
    const fn = mockFetch(200, { suggestions: [{ id: "s1", kind: "promote_corroborated", summary: "Promote [[unit:team-a]] note" }] });
    const inbox = await curationApi.inbox(auth, "steward");
    expect(String(fn.mock.calls[0]?.[0])).toBe(apiUrl("/api/v1/curation/inbox?role=steward"));
    expect(inbox.suggestions).toHaveLength(1);
    expect(inbox.awaiting_approval).toEqual([]);
  });

  it("still surfaces real server errors", async () => {
    mockFetch(500, { error: { code: "boom", message: "server broke" } });
    await expect(curationApi.inbox(auth, "mine")).rejects.toBeInstanceOf(ApiError);
  });

  it("honours the sub-path base when building URLs", () => {
    expect(apiUrl("/api/v1/curation/inbox", "/ecl")).toBe("/ecl/api/v1/curation/inbox");
  });
});

describe("suggestion actions", () => {
  it.each(["accept", "dismiss", "snooze"] as const)("POSTs to the %s route", async (action) => {
    const fn = mockFetch(200, { status: "ok" });
    await curationApi.actOnSuggestion(auth, "sug 1", action);
    const [url, init] = fn.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(apiUrl(`/api/v1/curation/suggestions/sug%201/${action}`));
    expect(init.method).toBe("POST");
  });
});
