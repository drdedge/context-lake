// Pi wrapper: registers the lake's MCP server and adds the layered briefing to the system prompt.
// Pi loads the skills itself from the `pi.skills` entry in package.json.

import { fetchBriefing, lakeFromEnv } from "./lake.js";

export default function enterpriseContextLake(pi) {
  const lake = lakeFromEnv();
  if (!lake) return;

  pi.registerMcpServer("ecl", {
    url: lake.mcpUrl,
    headers: lake.headers,
    exposure: "direct",
    description: "The firm's layered context: rules, facts, wiki pages and the user's own notes.",
  });

  let briefing = Promise.resolve("");
  pi.on("session_start", () => {
    briefing = fetchBriefing(lake);
  });
  pi.on("before_agent_start", async (event) => {
    const text = await briefing;
    if (text) event.systemPromptOptions.sections = { ...event.systemPromptOptions.sections, context_lake: text };
  });
}
