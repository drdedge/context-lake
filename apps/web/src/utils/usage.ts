/** Words for the Usage screen. */
import type { UsageDTO, UsagePageDTO } from "../types/api";
import { pluralize } from "./platform";

/** Counting has to run this long before "nobody opened it" says much. */
export const ENOUGH_DAYS = 14;

/** Whole days that have been counted so far. Today is not one of them. */
export function daysCounted(since: string | null, now: Date = new Date()): number {
  if (!since) return 0;
  return Math.max(1, Math.floor((now.getTime() - Date.parse(`${since}T00:00:00Z`)) / 86_400_000));
}

/** Why a page nobody opened is probably hard to find, and what to do. */
export function whyHardToFind(p: UsagePageDTO): string {
  return p.why === "passed_over"
    ? `Came up in ${pluralize(p.seen, "search", "searches")} but no opening was counted. Check that its title and summary say what it holds.`
    : "Not filed under a topic, and no page links to it. File it or link to it.";
}

/** Whose activity the numbers cover. The same words whatever is there, so they give nothing away. */
export function coverage(side: UsageDTO["side"]): string {
  return side === "public_side"
    ? "These numbers cover the public side only, up to yesterday."
    : "These numbers cover the public side, and your own team's private side if it has at least three people there besides its stewards, up to yesterday.";
}
