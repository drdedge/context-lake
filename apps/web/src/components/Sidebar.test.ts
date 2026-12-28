import { describe, expect, it } from "vitest";
import { familyOf } from "./Sidebar";

describe("familyOf", () => {
  const a = "Northwind Offshore Fund LP — Class A";
  const b = "Northwind Offshore Fund LP — Class B";

  it("finds the shared start of names that differ only after the dash", () => {
    expect(familyOf(a, [a, b])).toBe("Northwind Offshore Fund LP — ");
  });

  it("leaves a name alone when nothing else shares its start", () => {
    expect(familyOf(a, [a, "Harbour Fund LP — Class B"])).toBeNull();
    expect(familyOf("Harbour Fund", ["Harbour Fund", b])).toBeNull();
  });
});
