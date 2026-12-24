import { describe, expect, it } from "vitest";
import { API_ROOT, apiUrl } from "./client";

describe("apiUrl", () => {
  it("is a no-op at the site root", () => {
    expect(API_ROOT).toBe("");
    expect(apiUrl("/api/v1/me", "")).toBe("/api/v1/me");
  });

  it("prefixes server paths under a sub-path", () => {
    expect(apiUrl("/api/v1/events", "/ecl")).toBe("/ecl/api/v1/events");
    expect(apiUrl("/healthz", "/ecl")).toBe("/ecl/healthz");
  });
});
