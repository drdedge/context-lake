/** What this person may do, from /api/v1/me. The server decides; these only keep dead buttons off the screen. */
import type { PrincipalMeDTO } from "../types/api";

/** Someone outside the organisation file who was assigned some pages to read, and nothing else. */
export function isViewer(me: PrincipalMeDTO | null): boolean {
  return me?.access === "viewer";
}

const groupOf = (unitId: string) => (unitId === "firm" ? "firm-all" : `unit:${unitId}`);

/** False for viewers, and for a colleague on a page they can read only because they view that team. */
export function canSuggest(me: PrincipalMeDTO | null, readGroups: string[] | undefined): boolean {
  if (!me || isViewer(me)) return false;
  const viewing = new Set((me.viewing ?? []).map(groupOf));
  const groups = readGroups ?? [];
  const own = me.groups.filter((g) => !viewing.has(g));
  return !groups.some((g) => viewing.has(g)) || groups.some((g) => own.includes(g));
}

/** Steward of the team that reads this page. Only decides wording: the server decides what may be saved. */
export function isStewardOf(me: PrincipalMeDTO | null, readGroups: string[] | undefined): boolean {
  const units = new Set((me?.steward_units ?? []).map(groupOf));
  return (readGroups ?? []).some((g) => units.has(g));
}
