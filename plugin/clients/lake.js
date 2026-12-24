// Shared by the OpenCode and Pi wrappers: where the lake is, and the caller's layered briefing.
// The rules match scripts/ecl_sync.py: https only (plain http on localhost), never follow a redirect with the token,
// and never let a failure stop a session.

const TIMEOUT_MS = 5000;
const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);

export function warn(message) {
  console.error(`ecl: ${message}`);
}

/** The lake's MCP address, briefing address and headers from ECL_URL and ECL_TOKEN, or null (with a warning). */
export function lakeFromEnv(env = process.env) {
  const base = (env.ECL_URL ?? "").trim().replace(/\/+$/, "");
  const token = (env.ECL_TOKEN ?? "").trim();
  if (!base || !token) {
    warn("ECL_URL and ECL_TOKEN must both be set; skipping");
    return null;
  }
  const url = URL.canParse(base) ? new URL(base) : null;
  const allowed = url && (url.protocol === "https:" || (url.protocol === "http:" && LOCAL_HOSTS.has(url.hostname)));
  if (!allowed) {
    warn("ECL_URL must use https (plain http is allowed only for localhost); skipping");
    return null;
  }
  return {
    mcpUrl: `${base}/mcp/`,
    layersUrl: `${base}/agent/v1/layers.md`,
    headers: { Authorization: `Bearer ${token}` },
  };
}

/** The caller's firm, business unit, team and personal layers as Markdown, or "" if the lake cannot be reached. */
export async function fetchBriefing(lake) {
  try {
    const response = await fetch(lake.layersUrl, {
      headers: lake.headers,
      redirect: "error",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return (await response.text()).trim();
  } catch (error) {
    warn(`no briefing this session: ${error.message}`);
    return "";
  }
}
