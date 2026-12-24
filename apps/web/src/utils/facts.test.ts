import { describe, expect, it } from "vitest";
import { factRows } from "./facts";

const st = (text: string, status: string | null = "approved_fact") => ({ text, status, cites: [1] });

describe("fact table", () => {
  it("puts every value for one label in one row, agreed values first", () => {
    const rows = factRows([
      st("Admin code: ADM-904-GIPS (2026-Q1, for legal vehicle, disputed)", "disputed"),
      st("Admin code: ADM-904 (for legal vehicle)"),
      st("Domicile: Cayman"),
    ])!;
    expect(rows.map((r) => r.label)).toEqual(["Admin code", "Domicile"]);
    expect(rows[0].values.map((v) => v.text)).toEqual(["ADM-904", "ADM-904-GIPS"]);
    expect(rows[0].values[1].detail).toBe("2026-Q1");
  });

  it("names the purpose only when it tells two values apart", () => {
    const [row] = factRows([st("Code: A1 (for legal vehicle)"), st("Code: B2 (for reporting)")])!;
    expect(row.values.map((v) => v.detail)).toEqual(["for legal vehicle", "for reporting"]);
  });

  it("keeps brackets that belong to the value", () => {
    const [row] = factRows([st("Legal name: Alpha Offshore LP (Cayman) (for legal vehicle)"), st("Legal name: Beta (UK)")])!;
    expect(row.values.map((v) => v.text)).toEqual(["Alpha Offshore LP (Cayman)", "Beta (UK)"]);
  });

  it("gives up on text without a label, so nothing is dropped", () => {
    expect(factRows([st("A sentence with no label")])).toBeNull();
  });
});
