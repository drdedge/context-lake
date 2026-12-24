// OpenCode wrapper: registers the lake's MCP server and skills, and gives each session the layered briefing.
//
// The briefing goes in through `instructions`, a file only the main agents read. Do not move it to the
// system.transform hook: that also runs for the small model that writes session titles, which may be another provider.

import { mkdir, rename, writeFile } from "node:fs/promises";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { fetchBriefing, lakeFromEnv, warn } from "./lake.js";

const SKILLS_DIR = fileURLToPath(new URL("../skills", import.meta.url));
const BRIEFING_FILE = join(process.env.XDG_CACHE_HOME || join(homedir(), ".cache"), "ecl", "opencode-layers.md");

/** Replace the briefing file. If the lake cannot be reached, the last copy stays, as it does in ecl_sync.py. */
async function refreshBriefing(lake) {
  const briefing = await fetchBriefing(lake);
  if (!briefing) return;
  try {
    await mkdir(dirname(BRIEFING_FILE), { recursive: true, mode: 0o700 });
    const partial = `${BRIEFING_FILE}.tmp${process.pid}`;
    await writeFile(partial, briefing, { mode: 0o600 });
    await rename(partial, BRIEFING_FILE);
  } catch (error) {
    warn(`cannot save the briefing: ${error.message}`);
  }
}

export const EnterpriseContextLake = async () => {
  const lake = lakeFromEnv();
  if (lake) await refreshBriefing(lake);

  return {
    config: async (config) => {
      config.skills ??= {};
      config.skills.paths = [...(config.skills.paths ?? []), SKILLS_DIR];
      if (!lake) return;
      config.instructions = [...(config.instructions ?? []), BRIEFING_FILE];
      config.mcp ??= {};
      config.mcp.ecl ??= { type: "remote", url: lake.mcpUrl, headers: lake.headers, oauth: false };
    },
    event: async ({ event }) => {
      if (lake && event.type === "session.created") await refreshBriefing(lake);
    },
  };
};
