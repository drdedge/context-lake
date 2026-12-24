import type { LayerSectionDTO, MeUnitDTO, UnitKind } from "../types/api";

type RawUnit = MeUnitDTO | string | { unit_id: string; kind: UnitKind; name: string; label?: string | null };

const KIND_RANK: Record<UnitKind, number> = { team: 0, bu: 1, firm: 2 };

/** Normalise /me units (objects, or legacy plain strings) into MeUnitDTO[]. */
export function normalizeUnits(units: RawUnit[] | undefined | null): MeUnitDTO[] {
  if (!units) return [];
  return units.map((u) =>
    typeof u === "string"
      ? { unit_id: u, kind: "team" as UnitKind, name: u, label: null }
      : ({ ...u, label: (u.label ?? null) as MeUnitDTO["label"] } as MeUnitDTO),
  );
}

export function unitDisplayName(u: RawUnit): string {
  return typeof u === "string" ? u : u.name || u.unit_id;
}

export interface PromotionTarget {
  scope_type: "team" | "bu" | "firm";
  scope_id: string;
  name: string;
}

/**
 * Allowed promotion targets: the caller's narrowest units. Teams if any, else
 * the BUs, else the firm. The server remains the authority (422 on a mismatch).
 */
export function promotionTargets(units: RawUnit[] | undefined | null): PromotionTarget[] {
  const list = normalizeUnits(units);
  if (list.length === 0) return [];
  const best = Math.min(...list.map((u) => KIND_RANK[u.kind] ?? 9));
  return list
    .filter((u) => (KIND_RANK[u.kind] ?? 9) === best)
    .map((u) => ({ scope_type: u.kind, scope_id: u.unit_id, name: u.name || u.unit_id }));
}

const SECTION_ORDER: Record<LayerSectionDTO["scope_type"], number> = {
  firm: 0,
  bu: 1,
  team: 2,
  user: 3,
};

/** Order sections Firm -> BU -> Team(s) -> Personal (stable within a kind). */
export function orderSections(sections: LayerSectionDTO[]): LayerSectionDTO[] {
  return sections
    .map((s, i) => ({ s, i }))
    .sort((a, b) => SECTION_ORDER[a.s.scope_type] - SECTION_ORDER[b.s.scope_type] || a.i - b.i)
    .map((x) => x.s);
}

export function sectionKindLabel(t: LayerSectionDTO["scope_type"]): string {
  return t === "firm" ? "Firm" : t === "bu" ? "Business unit" : t === "team" ? "Team" : "Personal";
}

/** Days from now as a friendly expiry string. */
export function formatExpiry(expiresAt: string | null): string {
  if (!expiresAt) return "never";
  return expiresAt.slice(0, 10);
}
