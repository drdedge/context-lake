/** The lines people paste into their assistant. The instructions they point to are in plugin/start, served by the lake. */

export type Start = "contribute" | "librarian";

/** The lake's own address, as an assistant on someone's machine reaches it. */
export function startUrl(which: Start, origin: string, root: string): string {
  return `${origin}${root}/agent/v1/${which}.txt`;
}

/**
 * Asks for the lake's `contribute_guide` tool, and gives the address for an assistant without the MCP connection. The lake
 * refuses anyone without access, so the line names the variable that holds the token, never the token.
 * `area` is a team id, or a topic as `topic:<id>`.
 */
export function startLine(which: Start, origin: string, root: string, area = ""): string {
  const ask =
    which === "contribute"
      ? "Help me share what I know with the Context Lake. Call its contribute_guide tool and follow it."
      : `Help me look after ${area || "my topic or team"} in the Context Lake. Call its contribute_guide tool with role librarian${area ? ` and area ${area}` : ""}, and follow it.`;
  return `${ask} Without that tool, read ${startUrl(which, origin, root)} instead: send the token in ECL_TOKEN as a bearer token, and never print it.`;
}
