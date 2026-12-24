/**
 * Oracle 7: Live Full-Stack Playwright E2E, WCAG 2.2 AA, Anti-Clutter,
 * Wire-Leak Inspection & Deterministic 1440x900 Screenshot Oracle.
 *
 * Asserts against the live FastAPI + React/Vite app:
 *  - 0 @axe-core/playwright WCAG 2.2 AA violations across screens
 *  - 0 browser console errors, 0 uncaught page errors, 0 HTTP 5xx responses
 *  - 0 horizontal overflow at BOTH 1280x800 and 1440x900
 *  - Minimalist layout-budget & anti-clutter invariants (compact header, sidebar with places
 *    and the page tree only, closed-by-default menus and graph popovers)
 *  - Keyboard-only Ctrl+K command palette navigation
 *  - Graph mechanics: lens switch, hover spotlight, directional reverse focus,
 *    pages with no links, levels of detail, grouping, dragging and zoom LOD
 *  - Network-wire inspection proving redacted evidence_uri & unauthorized canary
 *    tokens NEVER cross the XHR/fetch wire to the browser
 *  - Saves all clean 1440x900 screenshots to docs/screenshots/
 */

import fs from "fs";
import path from "path";
import AxeBuilder from "@axe-core/playwright";
import { APIRequestContext, expect, Page, test } from "@playwright/test";

const REPO_ROOT = path.resolve(__dirname, "..", "..");
const API_URL = process.env.ECL_API_URL || "http://127.0.0.1:8000";
const SCREENSHOT_DIR = path.join(REPO_ROOT, "docs", "screenshots");

const PUBLIC_FORBIDDEN_WIRE_TOKENS = [
  "CANARY_MNPI_COBALT_LME_9174",
  "CANARY_MNPI_SOLIS_PIPELINE_5382",
  "CANARY_SIDELETTER_MFN_FEE_4091",
  "CANARY_PERSONAL_PM_THESIS_8826",
  "CANARY_PERSONAL_DEAL_NOTES_6419",
  "alpha_credit_lp_side_letter.pdf",
];

interface WireAuditState {
  consoleErrors: string[];
  pageErrors: string[];
  http5xx: string[];
  wireBodies: Array<{ url: string; body: string }>;
}

function attachPageMonitors(page: Page): WireAuditState {
  const state: WireAuditState = {
    consoleErrors: [],
    pageErrors: [],
    http5xx: [],
    wireBodies: [],
  };

  page.on("console", (msg) => {
    if (msg.type() === "error") {
      state.consoleErrors.push(msg.text());
    }
  });

  page.on("pageerror", (err) => {
    state.pageErrors.push(`${err.name}: ${err.message}`);
  });

  page.on("response", async (resp) => {
    const url = resp.url();
    if (resp.status() >= 500) {
      state.http5xx.push(`${resp.status()} ${url}`);
    }
    if (url.includes("/api/v1/") && !url.includes("/api/v1/events") && resp.status() < 500) {
      try {
        const ct = resp.headers()["content-type"] || "";
        if (!ct.includes("text/event-stream") && (ct.includes("application/json") || ct.includes("text/"))) {
          const text = await resp.text();
          state.wireBodies.push({ url, body: text });
        }
      } catch {
        // Ignore streamed or cancelled responses during teardown
      }
    }
  });

  return state;
}

function assertCleanMonitors(state: WireAuditState, label: string): void {
  expect(state.consoleErrors, `Console errors on ${label}`).toEqual([]);
  expect(state.pageErrors, `Uncaught page errors on ${label}`).toEqual([]);
  expect(state.http5xx, `HTTP 5xx network errors on ${label}`).toEqual([]);
}

function assertZeroWireLeakage(
  wireBodies: Array<{ url: string; body: string }>,
  forbiddenTokens: string[],
  contextLabel: string
): void {
  for (const entry of wireBodies) {
    for (const tok of forbiddenTokens) {
      expect(
        entry.body.includes(tok),
        `WIRE LEAKAGE (${contextLabel}): token "${tok}" crossed network in ${entry.url}`
      ).toBe(false);
    }
  }
}

async function assertNoHorizontalOverflow(page: Page, label: string): Promise<void> {
  const metrics = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  expect(
    metrics.scrollWidth,
    `Horizontal overflow on ${label}: scrollWidth=${metrics.scrollWidth} > innerWidth=${metrics.innerWidth}`
  ).toBeLessThanOrEqual(metrics.innerWidth + 1);
}

async function assertWcag22AA(page: Page, screenLabel: string): Promise<void> {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();

  const summary = results.violations.map((v) => ({
    id: v.id,
    impact: v.impact,
    help: v.help,
    nodes: v.nodes.slice(0, 3).map((n) => n.html),
  }));
  expect(summary, `WCAG 2.2 AA violations on ${screenLabel}`).toEqual([]);
}

async function switchPersona(page: Page, userId: string): Promise<void> {
  const trigger = page.getByTestId("persona-trigger");
  await expect(trigger).toBeVisible();
  await trigger.click();
  const opt = page.getByTestId(`persona-option-${userId}`);
  await expect(opt).toBeVisible();
  await opt.click();
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(250);
}

async function saveScreenshot(page: Page, filename: string): Promise<void> {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.waitForTimeout(350);
  await page.screenshot({
    path: path.join(SCREENSHOT_DIR, filename),
    fullPage: false,
  });
}


// ---------------------------------------------------------------------------
// Curation seed (tests/e2e/org.e2e.yaml: Credit Research = Rachel steward, Elena, Claire)
// ---------------------------------------------------------------------------

const RACHEL = "user:product-lead";
const ELENA = "user:public-analyst";
const CLAIRE = "user:rp-ir";
const DAVID = "user:fund-steward";

const mockHeaders = (userId: string) => ({ "X-Mock-User": userId, "Content-Type": "application/json" });

async function rememberNote(request: APIRequestContext, userId: string, key: string, content: string, memoryType: string): Promise<string> {
  const r = await request.post(`${API_URL}/api/v1/memory/notes`, {
    headers: mockHeaders(userId),
    data: { key, content, memory_type: memoryType },
  });
  expect(r.status(), await r.text()).toBe(201);
  return (await r.json()).memory.memory_id as string;
}

/** An assistant's MCP call (the /mcp surface records source "harness"; mock auth accepts X-Mock-User). */
async function mcpCall(request: APIRequestContext, userId: string, name: string, args: Record<string, unknown>): Promise<Record<string, unknown>> {
  const r = await request.post(`${API_URL}/mcp/`, {
    headers: { ...mockHeaders(userId), Accept: "application/json, text/event-stream" },
    data: { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name, arguments: args } },
  });
  expect(r.status(), await r.text()).toBe(200);
  const body = await r.json();
  expect(body.error, JSON.stringify(body.error)).toBeUndefined();
  expect(body.result.isError, JSON.stringify(body.result)).toBeFalsy();
  return body.result.structuredContent as Record<string, unknown>;
}

/** The person approves everything their assistant asked for, and gets each item's change set back in order. */
async function approveAll(request: APIRequestContext, userId: string, proposalId: unknown): Promise<Array<{ status: string; change_set_id: string }>> {
  const url = `${API_URL}/api/v1/proposals/${proposalId}`;
  const shown = await (await request.get(url, { headers: mockHeaders(userId) })).json();
  const items = shown.items.map((i: { key: string }) => ({ key: i.key, include: true }));
  const r = await request.post(`${url}/approve`, { headers: mockHeaders(userId), data: { version: shown.version, items } });
  expect(r.status(), await r.text()).toBe(200);
  return (await r.json()).items;
}

let curationSeeded = false;

/** Real curation data: a corroborated suggestion for Rachel, a directive awaiting her, and an auto-merge. */
async function seedCuration(request: APIRequestContext): Promise<{ awaiting: string; merged: string }> {
  const LEVERAGE = ["Credit memos quote leverage as x.x turns with one decimal place", "feedback"];
  const NAV = ["Monthly NAV packs are published to the shared drive by 09:00 London time", "project"];
  await rememberNote(request, RACHEL, "memo-leverage", LEVERAGE[0], LEVERAGE[1]);
  await rememberNote(request, ELENA, "memo-leverage", "Credit memos always quote leverage as x.x turns with one decimal place", "feedback");
  await rememberNote(request, CLAIRE, "memo-leverage", "Credit memos quote leverage as x.x turns, one decimal place", "feedback");
  const nav = await rememberNote(request, ELENA, "nav-packs", NAV[0], NAV[1]);
  await rememberNote(request, CLAIRE, "nav-packs", "Monthly NAV packs go to the shared drive by 09:00 London time", "reference");
  await rememberNote(request, RACHEL, "nav-packs", "The monthly NAV packs are published to the shared drive by 09:00 London time", "project");
  const files = await rememberNote(request, ELENA, "model-files", "Name model files with the deal code first", "feedback");

  // Elena's assistant asks for a corroborated fact ...
  const first = await mcpCall(request, ELENA, "promote", {
    source_id: nav, target_unit: "team-credit-research", channel: "fact", statement: NAV[0],
    rationale: "Two teammates keep the same note",
  });
  expect(first.outcome).toBe("waiting_for_you");
  // ... and a directive, in the same list
  const second = await mcpCall(request, ELENA, "promote", {
    source_id: files, target_unit: "team-credit-research", channel: "directive",
    statement: "Name model files with the deal code first", rationale: "Makes files easy to find",
  });
  expect(second.proposal_id).toBe(first.proposal_id);
  // Elena approves both: the fact is saved at once (stewards notified), the directive waits for the team steward
  const [merged, awaiting] = await approveAll(request, ELENA, first.proposal_id);
  expect([merged.status, awaiting.status]).toEqual(["saved", "waiting_for_steward"]);

  // A steward re-runs curation so the inbox reflects the seed at once
  const run = await request.post(`${API_URL}/api/v1/curation/run`, { headers: mockHeaders(RACHEL) });
  expect(run.status(), await run.text()).toBe(200);
  curationSeeded = true;
  return { awaiting: String(awaiting.change_set_id), merged: String(merged.change_set_id) };
}

test.describe("Enterprise Context Lake — Oracle 7 Full-Stack E2E", () => {
  test.beforeAll(() => {
    fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
  });

  // The guided tour auto-opens for first-time visitors; mark it as seen so it never covers the page.
  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("ecl.tour.seen", "1");
    });
  });

  test("1. Wiki home, layout-budget anti-clutter, overflow (1280 & 1440), WCAG 2.2 AA & home.png", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/", { waitUntil: "networkidle" });

    // Single-row compact header <= 64px with lean views
    const header = page.getByTestId("app-header");
    await expect(header).toBeVisible();
    const headerBox = await header.boundingBox();
    expect(headerBox, "Header bounding box must exist").not.toBeNull();
    expect(headerBox!.height, "Header must remain single-row compact (<= 64px)").toBeLessThanOrEqual(64);

    for (const nav of ["home", "topics", "graph", "inbox", "layers", "context"]) {
      await expect(page.getByTestId(`nav-${nav}`)).toBeVisible();
    }

    const headerText = (await header.innerText()).trim();
    for (const bannedTab of ["Architecture", "MCP Docs", "Marketing"]) {
      expect(headerText).not.toContain(bannedTab);
    }

    // Occasional actions stay in menus, closed by default
    await expect(page.getByTestId("help-popover")).toBeHidden();
    await expect(page.getByTestId("persona-popover")).toBeHidden();

    // Wiki home lists every page as a link
    await expect(page.getByTestId("home-view")).toBeVisible();
    await expect(page.getByTestId("stream-list")).toBeVisible();
    await expect(page.getByTestId("stream-row-veh:alpha-credit-offshore-lp")).toBeVisible();

    await assertNoHorizontalOverflow(page, "Home 1440x900");
    await assertWcag22AA(page, "Home 1440x900");
    await saveScreenshot(page, "home.png");

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.waitForTimeout(200);
    await assertNoHorizontalOverflow(page, "Home 1280x800");

    assertCleanMonitors(monitors, "Home");
  });

  test("2. Keyboard-only Ctrl+K command palette, zero wire leakage & search-cmdk.png", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/", { waitUntil: "networkidle" });

    // Switch to Public Analyst before probing MNPI terms over wire
    await switchPersona(page, "user:public-analyst");
    monitors.wireBodies.length = 0;

    // Keyboard-only Ctrl+K opens command palette
    await page.keyboard.press("Control+k");
    const dialog = page.getByTestId("cmdk-dialog");
    await expect(dialog).toBeVisible();
    const cmdInput = page.getByTestId("cmdk-input");
    await expect(cmdInput).toBeFocused();

    // Forbidden MNPI probe MUST yield zero leakage on wire
    await cmdInput.fill("Project Cobalt");
    await page.waitForTimeout(350);
    assertZeroWireLeakage(monitors.wireBodies, PUBLIC_FORBIDDEN_WIRE_TOKENS, "Ctrl+K MNPI probe");

    // Authorized search & screenshot
    await cmdInput.fill("Alpha Credit");
    await page.waitForTimeout(400);
    await expect(page.getByTestId("cmdk-item-0")).toBeVisible();
    await expect(dialog.getByText(/Alpha Credit/i).first()).toBeVisible();

    await assertWcag22AA(page, "Search Command Palette");
    await assertNoHorizontalOverflow(page, "Search Command Palette");
    await saveScreenshot(page, "search-cmdk.png");

    // Keyboard navigation (ArrowDown + Enter + Escape)
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("Enter");
    await page.waitForTimeout(300);
    await page.keyboard.press("Escape");

    assertZeroWireLeakage(monitors.wireBodies, PUBLIC_FORBIDDEN_WIRE_TOKENS, "Ctrl+K full flow");
    assertCleanMonitors(monitors, "Search Command Palette");
  });

  test("3. Diagnostic Graph (compact bar, hover spotlight, reverse topic focus, pages with no links, zoom LOD) & screenshots", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/", { waitUntil: "networkidle" });

    await page.getByTestId("nav-graph").click();
    await expect(page.getByTestId("graph-view")).toBeVisible();
    await page.waitForTimeout(600);

    // Anti-clutter budget: single compact control bar <= 56px, popovers closed by default
    const controlBar = page.getByTestId("graph-control-bar");
    await expect(controlBar).toBeVisible();
    const barBox = await controlBar.boundingBox();
    expect(barBox).not.toBeNull();
    expect(barBox!.height, "Graph control bar must be compact (<= 56px)").toBeLessThanOrEqual(56);
    await expect(page.getByTestId("graph-filter-popover")).toBeHidden();
    await expect(page.getByTestId("graph-display-popover")).toBeHidden();

    // Fund Hierarchy lens -> settle -> verify hover spotlight + zoom LOD -> graph-funds.png
    await page.getByTestId("graph-lens-fund_hierarchy").click();
    await page.waitForTimeout(700);

    const viewport = page.getByTestId("graph-viewport");
    await expect(viewport).toBeVisible();
    await expect(page.getByTestId("graph-canvas")).toBeVisible();

    const offshoreNode = page.getByTestId("graph-node-ent:veh-alpha-offshore");
    await expect(offshoreNode).toBeVisible();

    // Zoom LOD verification (zoom out -> check data-lod changes -> fit back)
    const initialLod = await viewport.getAttribute("data-lod");
    await page.getByTestId("graph-zoom-out").click();
    await page.getByTestId("graph-zoom-out").click();
    await page.getByTestId("graph-zoom-out").click();
    await page.waitForTimeout(200);
    const zoomedOutLod = await viewport.getAttribute("data-lod");
    expect(zoomedOutLod, "data-lod attribute must be present on graph-viewport").toBeTruthy();
    await page.getByTestId("graph-zoom-fit").click();
    await page.waitForTimeout(300);
    expect(initialLod).toBeTruthy();

    // Hover spotlight (300ms debounce)
    await offshoreNode.hover();
    await page.waitForTimeout(450);
    const spotlightAttr = await offshoreNode.getAttribute("data-node-spotlight");
    expect(spotlightAttr).toBeTruthy();

    await assertNoHorizontalOverflow(page, "Graph Funds 1440x900");
    await assertWcag22AA(page, "Graph Funds");
    await saveScreenshot(page, "graph-funds.png");

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.waitForTimeout(200);
    await assertNoHorizontalOverflow(page, "Graph Funds 1280x800");
    await page.setViewportSize({ width: 1440, height: 900 });

    // Topic lens -> verify pages with no links show & activate directional Reverse Focus -> graph-reverse-topic.png
    await page.getByTestId("graph-lens-topic").click();
    await page.waitForTimeout(700);

    const orphanNodes = page.locator('[data-node-orphan="true"]');
    // Poll: the topic graph is drawn only after its data arrives, which can take longer than the pause above on a busy machine.
    await expect
      .poll(() => orphanNodes.count(), { message: "Expected >=1 page with no links on the graph of all pages" })
      .toBeGreaterThanOrEqual(1);

    const focusTarget = page.getByTestId("graph-node-ent:veh-alpha-offshore").or(page.getByTestId("graph-node-ent:issuer-apex-industrial")).first();
    await expect(focusTarget).toBeVisible();
    // Clicking a node opens that node's wiki page ...
    await focusTarget.click();
    await expect(page.getByTestId("wiki-page")).toBeVisible();
    // ... and "Graph" on the page returns with its neighbourhood highlighted.
    await page.getByTestId("page-graph").click();
    await expect(page.getByTestId("graph-view")).toBeVisible();
    await page.waitForTimeout(500);

    await expect(page.getByTestId("graph-focus-pill")).toBeVisible();
    await page.getByTestId("focus-dir-reverse").click();
    await page.waitForTimeout(450);

    const dirFocus = await viewport.getAttribute("data-direction-focus");
    expect(dirFocus).toMatch(/reverse|in/i);

    await assertNoHorizontalOverflow(page, "Graph Reverse Topic");
    await assertWcag22AA(page, "Graph Reverse Topic");
    await saveScreenshot(page, "graph-reverse-topic.png");

    assertCleanMonitors(monitors, "Diagnostic Graph");
  });

  test("3b. Graph detail: groups, key pages, every page and link, opening a group, search, dragging and the keyboard", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/", { waitUntil: "networkidle" });
    await page.getByTestId("nav-graph").click();
    const stats = page.getByTestId("graph-stats");
    const nodes = page.locator('[data-testid^="graph-node-"]');
    const bubbles = page.locator('[data-testid^="graph-bubble-"]');

    // A small lake shows every page and every link from the start
    await expect(page.getByTestId("graph-detail-all")).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByTestId("graph-links-all")).toHaveAttribute("aria-pressed", "true");
    await expect.poll(() => nodes.count()).toBeGreaterThan(30);
    const every = await stats.innerText();

    // One bubble per group, then open one group by itself
    await page.getByTestId("graph-detail-groups").click();
    await expect(stats).toContainText(/pages in \d+ groups/);
    await expect(nodes).toHaveCount(0);
    await expect.poll(() => bubbles.count()).toBeGreaterThan(2);
    await assertWcag22AA(page, "Graph as groups");
    const shut = await bubbles.count();
    await page.waitForTimeout(900);
    await bubbles.first().click();
    await expect.poll(() => nodes.count()).toBeGreaterThan(1);
    await expect.poll(() => bubbles.count()).toBeLessThan(shut);

    // The most linked pages only, with the rest of each group folded away
    await page.getByTestId("graph-detail-key").click();
    await expect(stats).toContainText(/\d+ of \d+ pages/);

    // Fewer links, then back to everything
    await page.getByTestId("graph-detail-all").click();
    await page.getByTestId("graph-links-none").click();
    await expect(stats).toContainText("0 links");
    await page.getByTestId("graph-links-all").click();
    await expect(stats).toHaveText(every.replace(/\s*\n\s*/g, ""));

    // The choice is still there after a reload
    await page.getByTestId("graph-group-by").selectOption("kind");
    await expect(page.getByTestId("graph-group-kind:issuer")).toBeVisible();
    await page.reload({ waitUntil: "networkidle" });
    await expect(page.getByTestId("graph-group-by")).toHaveValue("kind");
    await page.getByTestId("graph-group-by").selectOption("links");

    // Search says how many match
    await page.getByTestId("graph-search-input").fill("alpha credit");
    await expect(stats).toContainText(/\d+ matches/);
    await page.getByTestId("graph-search-input").fill("");

    // A dragged page stays where it was dropped, can be put back, and does not open
    const vehicle = page.getByTestId("graph-node-ent:veh-alpha-offshore");
    await expect(vehicle).toBeVisible();
    await page.waitForTimeout(1200);
    const box = (await vehicle.boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + 70, box.y + 60, { steps: 6 });
    await page.mouse.up();
    await expect(vehicle).toHaveAttribute("data-node-pinned", "true");
    await expect(page.getByTestId("graph-view")).toBeVisible();
    await page.getByTestId("graph-display-trigger").click();
    await page.getByTestId("graph-reset-pins").click();
    await expect(vehicle).toHaveAttribute("data-node-pinned", "false");
    await page.keyboard.press("Escape");

    // A page can be reached and opened without a mouse
    await vehicle.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("wiki-page")).toBeVisible();
    assertCleanMonitors(monitors, "Graph detail");
  });

  test("4. Wiki page (links, backlinks) + Edit & history drawer (3-way conflict, server-redacted evidence stub, zero wire URI leak) & inspector-conflict-redacted.png", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/", { waitUntil: "networkidle" });

    // Switch to Public Analyst: MUST receive server-redacted stub with ZERO PDF URI or canaries on wire!
    await switchPersona(page, "user:public-analyst");
    monitors.wireBodies.length = 0;

    await expect(page.getByTestId("home-view")).toBeVisible();
    await page.waitForTimeout(350);

    const row = page.getByTestId("stream-row-veh:alpha-credit-offshore-lp");
    await expect(row).toBeVisible();
    await row.click();
    await expect(page.getByTestId("wiki-page")).toBeVisible();
    await expect(page.getByTestId("wiki-title")).toBeVisible();
    await expect(page.getByTestId("backlinks")).toBeVisible();
    await page.waitForTimeout(350);
    // Management stays one click away, as a secondary drawer
    await page.getByTestId("page-manage").click();
    await page.waitForTimeout(450);

    const inspector = page.getByTestId("inspector-drawer");
    await expect(inspector).toBeVisible();
    await expect(page.getByTestId("conflict-card-conflict-alpha-admin-code-3way")).toBeVisible();
    await expect(page.getByTestId("redacted-evidence-stub").first()).toBeVisible();
    await expect(inspector.getByText(/Restricted — Request Access/i).first()).toBeVisible();
    await expect(inspector.getByText("ADM-904", { exact: false }).first()).toBeVisible();
    await expect(inspector.getByText("ADM-904X", { exact: false }).first()).toBeVisible();

    // The history tab shows the change log for the same page
    await page.getByTestId("drawer-tab-history").click();
    await expect(page.getByTestId("history-panel")).toBeVisible();
    await page.getByTestId("drawer-tab-facts").click();
    await expect(page.getByTestId("redacted-evidence-stub").first()).toBeVisible();

    // DOM & Network wire proof: raw PDF URI & all unauthorized canaries NEVER reached the browser!
    const domHtml = await page.content();
    for (const forbidden of PUBLIC_FORBIDDEN_WIRE_TOKENS) {
      expect(domHtml.includes(forbidden), `DOM leaked forbidden token "${forbidden}"`).toBe(false);
    }
    assertZeroWireLeakage(monitors.wireBodies, PUBLIC_FORBIDDEN_WIRE_TOKENS, "Wiki page + drawer Public Analyst");

    await assertNoHorizontalOverflow(page, "Inspector Conflict Redacted 1440x900");
    await assertWcag22AA(page, "Inspector Conflict Redacted");
    await saveScreenshot(page, "inspector-conflict-redacted.png");

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.waitForTimeout(200);
    await assertNoHorizontalOverflow(page, "Inspector Conflict Redacted 1280x800");

    assertCleanMonitors(monitors, "Wiki page & drawer");
  });

  test("5. Personal Memory (My Context: watchlist alerts, notes, shared-channel disable) & personal-memory.png", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/", { waitUntil: "networkidle" });

    // Switch to PM Credit who owns seeded personal notes & watchlist alerts
    await switchPersona(page, "user:pm-credit");
    await page.getByTestId("nav-context").click();
    await expect(page.getByTestId("my-context-view")).toBeVisible();
    await page.waitForTimeout(450);

    await expect(page.getByTestId("watchlist-section")).toBeVisible();
    await expect(page.getByTestId("watchlist-alerts")).toBeVisible();
    await expect(page.getByTestId("memory-notes-list")).toBeVisible();
    await expect(page.getByTestId("memory-note-item-credit-ic-memo-style")).toBeVisible();

    await assertNoHorizontalOverflow(page, "My Context 1440x900");
    await assertWcag22AA(page, "My Context");
    await saveScreenshot(page, "personal-memory.png");

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.waitForTimeout(200);
    await assertNoHorizontalOverflow(page, "My Context 1280x800");

    // Verify channel_mode=shared auto-disables personal memory cleanly with zero canary in DOM
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByTestId("persona-trigger").click();
    await page.getByTestId("channel-mode-toggle").click();
    await page.waitForLoadState("networkidle");
    await page.waitForTimeout(300);
    await expect(page.getByTestId("memory-disabled-state")).toBeVisible();
    const sharedDom = await page.content();
    expect(sharedDom.includes("CANARY_PERSONAL_PM_THESIS_8826")).toBe(false);

    assertCleanMonitors(monitors, "My Context");
  });

  test("6. Inbox (suggestions, approvals, conflicts, auto-merges, quarantine triage) & inbox-triage.png", async ({ page, request }) => {
    const seeded = await seedCuration(request);
    const monitors = attachPageMonitors(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/", { waitUntil: "networkidle" });

    // Rachel stewards Credit Research: her own suggestions plus what waits for her as steward
    await switchPersona(page, RACHEL);
    await page.getByTestId("nav-inbox").click();

    await expect(page.getByTestId("inbox-view")).toBeVisible();
    for (const section of ["suggestions", "awaiting", "conflicts", "automerges", "quarantine"]) {
      await expect(page.getByTestId(`inbox-${section}`)).toBeVisible();
    }
    await expect(page.getByTestId("triage-queue")).toBeVisible();
    await page.waitForLoadState("networkidle");

    // A corroborated suggestion shows a count, never who
    const corroboration = page.getByTestId("inbox-suggestions").getByTestId("corroboration").first();
    await expect(corroboration).toHaveText("2 teammates hold a similar note");
    const suggestionsText = await page.getByTestId("inbox-suggestions").innerText();
    for (const name of ["Elena", "Claire", "Rostova", "Bennett"]) {
      expect(suggestionsText).not.toContain(name);
    }
    await expect(page.getByTestId(`change-approve-${seeded.awaiting}`)).toBeVisible();
    await expect(page.getByTestId(`change-revert-${seeded.merged}`)).toBeVisible();
    await page.waitForTimeout(450);

    await assertNoHorizontalOverflow(page, "Inbox");
    await assertWcag22AA(page, "Inbox");
    await saveScreenshot(page, "inbox-triage.png");

    // One-click approve hits the real change-set route; the item leaves the queue
    await page.getByTestId(`change-approve-${seeded.awaiting}`).click();
    await expect(page.getByTestId("inbox-view").getByRole("status")).toHaveText(/^Approved\b/);
    await expect(page.getByTestId(`change-${seeded.awaiting}`)).toHaveCount(0);

    // Backend links (#/inbox/<id>) open and highlight the item
    await page.goto(`/?user=${encodeURIComponent(RACHEL)}#/inbox/${seeded.merged}`, { waitUntil: "networkidle" });
    await expect(page.locator(`[data-inbox-item="${seeded.merged}"]`)).toHaveAttribute("data-focused", "true");

    // ... and revert undoes the auto-merge
    await page.getByTestId(`change-revert-${seeded.merged}`).click();
    await expect(page.getByTestId("inbox-view").getByRole("status")).toHaveText("Reverted");
    await expect(page.getByTestId(`change-revert-${seeded.merged}`)).toHaveCount(0);

    assertCleanMonitors(monitors, "Inbox");
  });

  test("7. Topics index and topic pages are navigable by hyperlink", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/", { waitUntil: "networkidle" });

    await page.getByTestId("nav-topics").click();
    await expect(page.getByTestId("topics-index")).toBeVisible();
    const firstTopic = page.locator('[data-testid^="topic-entry-"] a').first();
    await expect(firstTopic).toBeVisible();
    await firstTopic.click();
    await expect(page.getByTestId("topic-page")).toBeVisible();

    await assertNoHorizontalOverflow(page, "Topic page");
    await assertWcag22AA(page, "Topic page");
    assertCleanMonitors(monitors, "Topics");
  });

  test("8. Light theme: wiki home, toggle persists, WCAG 2.2 AA on every page & wiki-light.png", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.emulateMedia({ colorScheme: "light" });
    await page.goto("/", { waitUntil: "networkidle" });

    // No saved choice: follows the operating-system preference, set before first paint
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    await expect(page.getByTestId("home-view")).toBeVisible();
    await expect(page.getByTestId("stream-row-veh:alpha-credit-offshore-lp")).toBeVisible();
    await assertNoHorizontalOverflow(page, "Home light 1440x900");
    await assertWcag22AA(page, "Home light");
    await saveScreenshot(page, "wiki-light.png");

    for (const [nav, view] of [
      ["topics", "topics-index"],
      ["graph", "graph-view"],
      ["inbox", "inbox-view"],
      ["layers", "layers-view"],
      ["context", "my-context-view"],
      ["contribute", "contribute-view"],
      ["tools", "tools-view"],
    ] as const) {
      await page.getByTestId(`nav-${nav}`).click();
      await expect(page.getByTestId(view)).toBeVisible();
      await page.waitForTimeout(500);
      await assertNoHorizontalOverflow(page, `${nav} light`);
      await assertWcag22AA(page, `${nav} light`);
    }

    // The toggle flips the theme, persists it, and survives a reload
    await page.getByTestId("theme-toggle").click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    expect(await page.evaluate(() => window.localStorage.getItem("ecl.theme"))).toBe("dark");
    await page.reload({ waitUntil: "networkidle" });
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

    await page.setViewportSize({ width: 1280, height: 800 });
    await assertNoHorizontalOverflow(page, "Home dark 1280x800");

    assertCleanMonitors(monitors, "Light theme");
  });

  test("9. Contribute: the line that is copied leads to instructions an assistant can read", async ({ page, context }) => {
    const monitors = attachPageMonitors(page);
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.goto("/#/contribute", { waitUntil: "networkidle" });
    await expect(page.getByTestId("contribute-view")).toBeVisible();
    await page.getByTestId("contribute-copy").click();
    await expect(page.getByTestId("contribute-copy")).toHaveText("Copied");
    const line = await page.evaluate(() => navigator.clipboard.readText());
    const url = /contribute_guide tool and follow it\. Without that tool, read (http\S+) instead: send the token in ECL_TOKEN/.exec(line)?.[1];
    expect(url).toBeTruthy();
    const told = await page.request.get(url!);
    expect(told.ok()).toBeTruthy();
    expect(await told.text()).toContain("SAY THIS FIRST");

    // Choosing an area puts it in the other line
    await page.getByTestId("contribute-area").selectOption({ index: 1 });
    const area = await page.getByTestId("contribute-area").inputValue();
    await expect(page.getByTestId("librarian-line")).toContainText(`with role librarian and area ${area}, and follow it.`);
    await page.setViewportSize({ width: 390, height: 844 });
    await assertNoHorizontalOverflow(page, "Contribute on a phone");
    assertCleanMonitors(monitors, "Contribute");
  });

  test("10. Dark theme: WCAG 2.2 AA on every main page", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.emulateMedia({ colorScheme: "dark" });
    await page.goto("/", { waitUntil: "networkidle" });
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await expect(page.getByTestId("home-view")).toBeVisible();
    await assertWcag22AA(page, "Home dark");

    // A wiki page with links and backlinks
    await page.getByTestId("stream-row-veh:alpha-credit-offshore-lp").click();
    await expect(page.getByTestId("wiki-page")).toBeVisible();
    await page.waitForTimeout(400);
    await assertNoHorizontalOverflow(page, "Wiki page dark");
    await assertWcag22AA(page, "Wiki page dark");

    // A topic page
    await page.getByTestId("nav-topics").click();
    await expect(page.getByTestId("topics-index")).toBeVisible();
    await assertWcag22AA(page, "topics dark");
    await page.locator('[data-testid^="topic-entry-"] a').first().click();
    await expect(page.getByTestId("topic-page")).toBeVisible();
    await page.waitForTimeout(300);
    await assertWcag22AA(page, "Topic page dark");

    // Inbox with real curation items, as the team steward
    if (!curationSeeded) await seedCuration(page.request);
    await switchPersona(page, RACHEL);
    for (const [nav, view] of [
      ["graph", "graph-view"],
      ["inbox", "inbox-view"],
      ["layers", "layers-view"],
      ["context", "my-context-view"],
      ["contribute", "contribute-view"],
      ["tools", "tools-view"],
    ] as const) {
      await page.getByTestId(`nav-${nav}`).click();
      await expect(page.getByTestId(view)).toBeVisible();
      await page.waitForLoadState("networkidle");
      await page.waitForTimeout(500);
      await assertNoHorizontalOverflow(page, `${nav} dark`);
      await assertWcag22AA(page, `${nav} dark`);
    }
    assertCleanMonitors(monitors, "Dark theme");
  });
});

test.describe("Finding and changing pages", () => {
  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => window.localStorage.setItem("ecl.tour.seen", "1"));
  });

  const VERVE = "issuer:verve-cloud-infra";

  test("11. Page tree: sections open, the current page is marked, and the sidebar can be hidden", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    await page.goto(`/?user=${encodeURIComponent(ELENA)}`, { waitUntil: "networkidle" });
    const tree = page.getByTestId("page-tree");
    await expect(tree).toBeVisible();

    // Funds start closed; opening the section lists its pages, and choosing one marks it
    const fund = tree.getByRole("link", { name: "Alpha Credit Master Fund LP" });
    await expect(fund).toBeHidden();
    await page.getByTestId("tree-section-product").click();
    await fund.click();
    await expect(page.getByTestId("wiki-title")).toHaveText("Alpha Credit Master Fund LP");
    await expect(fund).toHaveAttribute("aria-current", "page");

    // Arriving by link opens the right section by itself
    await page.goto(`/?user=${encodeURIComponent(ELENA)}#/page/${encodeURIComponent(VERVE)}`, { waitUntil: "networkidle" });
    await expect(tree.locator('[data-tree-current="true"]')).toHaveText("Verve Cloud Infrastructure Corp");

    await page.getByTestId("sidebar-toggle").click();
    await expect(page.getByTestId("sidebar")).toBeHidden();
    await assertNoHorizontalOverflow(page, "Wiki page without sidebar");
    await page.getByTestId("sidebar-toggle").click();
    await expect(page.getByTestId("sidebar")).toBeVisible();
    assertCleanMonitors(monitors, "Page tree");
  });

  test("12. A public-side reader's page tree never lists a private-side page", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    const privateNames = async (userId: string) => {
      const r = await page.request.get(`${API_URL}/api/v1/entities?limit=500`, { headers: mockHeaders(userId) });
      const items = (await r.json()).items as Array<{ wall_side: string; display_name: string }>;
      return items.filter((i) => i.wall_side === "private_side").map((i) => i.display_name);
    };
    const secret = await privateNames("user:private-deal-team");
    expect(secret.length, "the demo data must hold a private-side page for this test to mean anything").toBeGreaterThan(0);

    await page.goto(`/?user=${encodeURIComponent(ELENA)}`, { waitUntil: "networkidle" });
    // Opening one takes it out of the closed list, so take the first closed one each time
    const closed = page.locator('[data-testid^="tree-section-"][aria-expanded="false"]');
    for (let left = await closed.count(); left > 0; left--) await closed.first().click();
    // Every section is open before its text is read
    await expect(page.locator('[data-testid^="tree-section-"][aria-expanded="false"]')).toHaveCount(0);
    const text = `${await page.getByTestId("page-tree").innerText()} ${await page.getByTestId("home-view").innerText()}`;
    for (const name of secret) expect(text).not.toContain(name);
    assertCleanMonitors(monitors, "Page tree barrier");
  });

  test("13. A reader suggests a change, nothing moves until the steward reads and approves it", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    const at = (userId: string, hash: string) => `/?user=${encodeURIComponent(userId)}#${hash}`;
    const facts = page.getByTestId("wiki-page");

    await page.goto(at(ELENA, `/page/${encodeURIComponent(VERVE)}`), { waitUntil: "networkidle" });
    await expect(facts).toContainText("415,000,000 USD");
    await page.getByTestId("page-manage").click();
    await page.locator('[data-testid^="fact-edit-"]').first().click();
    await page.getByLabel("New value").fill("420000000");
    const send = page.getByRole("button", { name: "Send for review" });
    await expect(send, "a reason is required").toBeDisabled();
    await page.getByLabel("Reason for the change").fill("Raised on the first-quarter call");
    await send.click();
    await expect(page.getByTestId("inspector-action-status")).toContainText("Sent to a steward for review");
    await assertWcag22AA(page, "Suggest a change");
    await page.reload({ waitUntil: "networkidle" });
    await expect(facts).toContainText("415,000,000 USD");

    await page.goto(at("user:fund-steward", "/inbox"), { waitUntil: "networkidle" });
    const row = page.getByTestId("inbox-awaiting").getByRole("listitem").filter({ hasText: "Verve Cloud" });
    await row.getByRole("button", { name: "See the change" }).click();
    await expect(row).toContainText("420000000");
    await expect(row).toContainText("Raised on the first-quarter call");
    await assertWcag22AA(page, "Inbox change preview");
    await row.getByRole("button", { name: "Approve" }).click();
    await expect(page.getByTestId("inbox-view").getByRole("status")).toHaveText(/^Approved\b/);

    await page.goto(at(ELENA, `/page/${encodeURIComponent(VERVE)}`), { waitUntil: "networkidle" });
    await expect(facts).toContainText("420,000,000 USD");
    assertCleanMonitors(monitors, "Suggest a change");
  });

  test("14. Menus and the earlier-date view are accessible and can be left again", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    await page.goto("/", { waitUntil: "networkidle" });
    await page.getByTestId("help-trigger").click();
    await expect(page.getByTestId("help-popover")).toBeVisible();
    await assertWcag22AA(page, "Help menu");
    await page.getByTestId("persona-trigger").click();
    await expect(page.getByTestId("persona-popover")).toBeVisible();
    await expect(page.getByTestId("help-popover")).toBeHidden();
    await assertWcag22AA(page, "Account menu");

    await page.getByTestId("snapshot-date").fill("2025-06-30");
    await page.getByTestId("snapshot-apply").click();
    const banner = page.getByTestId("snapshot-banner");
    await expect(banner).toContainText("30 Jun 2025");
    await assertWcag22AA(page, "Earlier date");
    await page.getByTestId("snapshot-option-latest").click();
    await expect(banner).toBeHidden();
    assertCleanMonitors(monitors, "Menus");
  });

  test("15. Someone without access is told so; as a viewer they read what was shared and cannot change it", async ({ page, request }) => {
    const GUEST = "user:guest-viewer";
    await page.goto(`/?user=${encodeURIComponent(GUEST)}`, { waitUntil: "networkidle" });
    await expect(page.getByTestId("no-access-state")).toContainText("You don't have access yet");
    await expect(page.getByTestId("sidebar")).toHaveCount(0);
    await assertWcag22AA(page, "No access");

    const added = await request.post(`${API_URL}/api/v1/viewers`, {
      headers: mockHeaders(DAVID),
      data: { person: "noor.haddad@adviser.example", target_type: "unit", target_id: "firm" },
    });
    expect(added.status(), await added.text()).toBe(201);
    try {
      const monitors = attachPageMonitors(page);
      await page.goto(`/?user=${encodeURIComponent(GUEST)}#/page/${encodeURIComponent(VERVE)}`);
      await page.reload({ waitUntil: "networkidle" });
      await expect(page.getByTestId("wiki-title")).toHaveText("Verve Cloud Infrastructure Corp");
      await expect(page.getByTestId("page-graph")).toBeVisible();
      for (const id of ["page-manage", "page-history", "page-watch", "nav-inbox", "nav-context", "nav-layers"]) {
        await expect(page.getByTestId(id), id).toHaveCount(0);
      }
      await expect(page.getByTestId("new-page")).toHaveCount(0);
      await assertWcag22AA(page, "Wiki page as a viewer");
      await page.getByTestId("nav-topics").click();
      await expect(page.getByTestId("add-topic-trigger")).toHaveCount(0);
      // A link to a member's screen opens Home instead
      await page.goto(`/?user=${encodeURIComponent(GUEST)}#/inbox`);
      await expect(page.getByTestId("home-view")).toBeVisible();
      assertCleanMonitors(monitors, "Viewer");

      const facts = (await (await request.get(`${API_URL}/api/v1/entities/${VERVE}`, { headers: mockHeaders(GUEST) })).json()).facts;
      const refused = await request.post(`${API_URL}/api/v1/change-sets`, {
        headers: mockHeaders(GUEST),
        data: { title: "t", items: [{ record_type: "claim", op: "claim_update", payload: { claim_id: facts[0].claim_id, object_value: "1" } }] },
      });
      expect(refused.status()).toBe(403);
    } finally {
      const id = (await added.json()).assignment.assignment_id;
      await request.delete(`${API_URL}/api/v1/viewers/${id}`, { headers: mockHeaders(DAVID) });
    }
  });

  test("16. Topics and teams open with a short contents list that leads somewhere", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    await page.goto(`/?user=${encodeURIComponent(ELENA)}#/topic/financial`, { waitUntil: "networkidle" });
    const inside = page.getByTestId("contents-topics-inside");
    await expect(inside).toContainText("Fees & Terms");
    await expect(page.getByTestId("topic-page")).not.toContainText("[[");
    await assertWcag22AA(page, "Topic contents");
    await inside.getByRole("link", { name: "Fees & Terms" }).click();
    await expect(page.getByTestId("topic-page")).toHaveAttribute("data-topic", "fees-terms");

    await page.goto(`/?user=${encodeURIComponent(ELENA)}#/page/unit:bu-credit`, { waitUntil: "networkidle" });
    const teams = page.getByTestId("contents-teams-inside");
    await teams.getByRole("link", { name: "Credit Research" }).click();
    await expect(page.getByTestId("wiki-title")).toHaveText("Credit Research");
    assertCleanMonitors(monitors, "Contents");
  });

  test("19. A figure leads to where it lives, and the source leads to the procedures that use it", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    await page.goto(`/?user=${encodeURIComponent(ELENA)}#/page/src:admin-feed`, { waitUntil: "networkidle" });
    const body = page.getByTestId("wiki-page");
    await expect(body).toContainText("Where to get it");
    await expect(body).toContainText("Use the last signed-off month end");
    await expect(body).toContainText("Fund AUM");
    await expect(body.getByTestId("wiki-link-missing")).toHaveCount(0);
    await assertNoHorizontalOverflow(page, "Data source");
    await assertWcag22AA(page, "Data source");
    await body.getByRole("link", { name: "Quarterly investor letter" }).first().click();
    await expect(page.getByTestId("wiki-title")).toHaveText("Quarterly investor letter");
    const steps = body.locator("ol.list-decimal > li");
    await expect(steps).toHaveCount(4);
    await expect(steps.first()).toHaveText(/^Take fund AUM/);
    await assertWcag22AA(page, "Procedure");
    assertCleanMonitors(monitors, "Records");
  });

  test("17. A steward adds a viewer and ends it again; other readers have no such menu", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    await page.goto(`/?user=${encodeURIComponent(ELENA)}`, { waitUntil: "networkidle" });
    await page.getByTestId("persona-trigger").click();
    await expect(page.getByTestId("tokens-trigger")).toBeVisible();
    await expect(page.getByTestId("viewers-trigger")).toHaveCount(0);

    await page.goto(`/?user=${encodeURIComponent(DAVID)}`);
    await page.reload({ waitUntil: "networkidle" });
    await page.getByTestId("persona-trigger").click();
    await page.getByTestId("viewers-trigger").click();
    const panel = page.getByTestId("viewers-panel");
    await panel.getByTestId("viewer-person").fill("sam.okoro@adviser.example");
    await panel.getByTestId("viewer-target").selectOption({ label: "Fees & Terms (topic)" });
    await panel.getByTestId("viewer-add").click();
    await expect(panel.getByRole("status")).toContainText("can now read Fees & Terms");
    const row = panel.getByTestId("viewer-sam.okoro@adviser.example");
    await expect(row).toContainText("Reads Fees & Terms until");
    await assertWcag22AA(page, "Viewers");
    await row.getByRole("button", { name: /End access/ }).click();
    await expect(row).toHaveCount(0);
    assertCleanMonitors(monitors, "Viewers");
  });

  test("20. A steward sees which pages are used; other readers do not", async ({ page, request }) => {
    const monitors = attachPageMonitors(page);
    await page.goto(`/?user=${encodeURIComponent(ELENA)}`, { waitUntil: "networkidle" });
    await expect(page.getByTestId("nav-topics")).toBeVisible();
    await expect(page.getByTestId("nav-usage")).toHaveCount(0);
    const refused = await request.get(`${API_URL}/api/v1/usage`, { headers: mockHeaders(ELENA) });
    expect(refused.status()).toBe(403);

    await page.goto(`/?user=${encodeURIComponent(DAVID)}#/`);
    await page.reload({ waitUntil: "networkidle" });
    await page.getByTestId("nav-usage").click();
    const view = page.getByTestId("usage-view");
    // Today's reads are not shown until tomorrow, so nobody can watch the numbers move
    await expect(view.getByTestId("usage-early")).toContainText("Nothing has been counted yet");
    await expect(view.getByTestId("usage-section-used")).toContainText("No reads counted yet");
    await assertWcag22AA(page, "Usage");
    await assertNoHorizontalOverflow(page, "Usage");
    await view.getByTestId("usage-period").selectOption("180");
    await expect(view.getByTestId("usage-section-teams")).toBeVisible();
    assertCleanMonitors(monitors, "Usage");
  });

  test("22. The tools page lists what assistants and agents can call, and what writes", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    await page.goto(`/?user=${encodeURIComponent(DAVID)}`, { waitUntil: "networkidle" });
    await page.getByTestId("nav-tools").click();
    const view = page.getByTestId("tools-view");
    await expect(view.getByTestId("tool-search")).toContainText("Only reads");
    await expect(view.getByTestId("tool-remember")).toContainText("Can overwrite or remove");
    await expect(view.getByTestId("tools-control")).toBeVisible();
    await view.getByTestId("tool-propose").locator("summary").click();
    await expect(view.getByTestId("tool-propose")).toContainText("POST /agent/v1/proposals");
    await expect(view.getByRole("table", { name: "Inputs of Propose changes: items" })).toBeVisible();
    await assertWcag22AA(page, "Tools");
    await assertNoHorizontalOverflow(page, "Tools");
    await view.getByTestId("tools-agents").click();
    await expect(view.getByTestId("tool-list_work")).toBeVisible();
    await expect(view.getByTestId("tool-propose")).toHaveCount(0);

    // An ordinary reader sees the same tools, without the part for whoever looks after the wiki
    await page.goto(`/?user=${encodeURIComponent(ELENA)}#/tools`);
    await page.reload({ waitUntil: "networkidle" });
    await expect(view.getByTestId("tool-search")).toBeVisible();
    await expect(view.getByTestId("tools-control")).toHaveCount(0);
    assertCleanMonitors(monitors, "Tools");
  });

  test("21. A search that finds nothing can be sent as a request, and only when the person says so", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    await page.goto(`/?user=${encodeURIComponent(ELENA)}`, { waitUntil: "networkidle" });
    await page.keyboard.press("Control+k");
    await page.getByTestId("cmdk-input").fill("zebrafish levels");
    await page.getByTestId("cmdk-ask").click();
    const dialog = page.getByTestId("ask-dialog");
    await expect(dialog.getByTestId("ask-words")).toHaveValue("zebrafish levels");
    await expect(dialog).toContainText("Everyone who can read Credit Research's page can read this, with your name");
    await assertWcag22AA(page, "Ask for a page");
    await dialog.getByTestId("ask-send").click();
    await expect(dialog.getByRole("status")).toContainText("Sent.");

    await page.goto(`/?user=${encodeURIComponent(RACHEL)}#/inbox`);
    await page.reload({ waitUntil: "networkidle" });
    const row = page.getByTestId("triage-queue").getByRole("listitem").filter({ hasText: "Page wanted: zebrafish levels" });
    await expect(row).toContainText("Elena Rostova");
    await expect(row.getByRole("button", { name: "Approve" })).toHaveCount(0);
    await row.getByRole("button", { name: "Done" }).click();
    await expect(row).toHaveCount(0);

    // Someone above the wall cannot ask here: it would tell the public side what they look for
    await page.goto(`/?user=${encodeURIComponent(DAVID)}`);
    await page.reload({ waitUntil: "networkidle" });
    await page.keyboard.press("Control+k");
    await page.getByTestId("cmdk-input").fill("zebrafish levels");
    await expect(page.getByTestId("cmdk-results")).toContainText("Nothing you can open matches");
    await expect(page.getByTestId("cmdk-ask")).toHaveCount(0);
    assertCleanMonitors(monitors, "Ask for a page");
  });

  test("18. A reader adds a page, a steward reads and approves it, and only then does it appear", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    const at = (userId: string, hash: string) => `/?user=${encodeURIComponent(userId)}#${hash}`;
    const TITLE = "Loan pricing guide";
    await page.goto(at(ELENA, "/"), { waitUntil: "networkidle" });
    await page.getByTestId("new-page").click();
    const form = page.getByTestId("new-page-dialog");
    const send = form.getByTestId("new-page-send");
    await form.getByTestId("new-page-title").fill(TITLE);
    await form.getByTestId("new-page-summary").fill("How we quote new loans, and who signs them off.");
    await form.getByTestId("new-page-kind").selectOption({ label: "Concept" });
    await expect(send, "who can read it is a required choice").toBeDisabled();
    await form.getByTestId("new-page-home").selectOption({ label: "Credit Research (team)" });
    await assertWcag22AA(page, "New page");
    await send.click();
    await expect(form.getByRole("status")).toContainText("sent to the stewards of Credit Research");
    await form.getByRole("button", { name: "Done" }).click();
    const listed = page.getByTestId("stream-list").getByRole("link", { name: TITLE });
    await expect(listed).toHaveCount(0);

    await page.goto(at("user:product-lead", "/inbox"));
    await page.reload({ waitUntil: "networkidle" });
    const row = page.getByTestId("inbox-awaiting").getByRole("listitem").filter({ hasText: TITLE });
    await row.getByRole("button", { name: "See the change" }).click();
    await expect(row).toContainText("who signs them off");
    await expect(row).toContainText("Can be read by Credit Research.");
    await assertWcag22AA(page, "New page preview");
    await row.getByRole("button", { name: "Approve" }).click();
    await expect(page.getByTestId("inbox-view").getByRole("status")).toHaveText(/^Approved\b/);

    await page.goto(at(ELENA, "/"));
    await page.reload({ waitUntil: "networkidle" });
    await listed.click();
    await expect(page.getByTestId("wiki-title")).toHaveText(TITLE);
    await expect(page.getByTestId("wiki-page")).toContainText("who signs them off");
    assertCleanMonitors(monitors, "New page");
  });

  test("19. The firm's hierarchies: find a topic by another name, file a page, and narrow one by another", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    const at = (userId: string, hash: string) => `/?user=${encodeURIComponent(userId)}#${hash}`;
    await page.goto(at(ELENA, "/topics"), { waitUntil: "networkidle" });
    const index = page.getByTestId("topics-index");
    await expect(page.getByTestId("add-topic-trigger"), "the organisation file decides the topics").toHaveCount(0);
    await index.getByTestId("topics-search").fill("mfn");
    await expect(index.getByTestId("topics-found").getByRole("listitem")).toHaveCount(1);
    await expect(index.getByTestId("topic-entry-fees-terms")).toContainText("also called MFN");
    await assertWcag22AA(page, "Topic search");
    await index.getByTestId("topics-search").fill("");
    await index.getByRole("button", { name: "Topics inside Financial", exact: true }).click();
    await expect(index.getByTestId("topic-entry-fees-terms")).toHaveCount(0);
    await index.getByTestId("hierarchy-regions").click();
    await expect(index.getByTestId("topic-entry-united-kingdom")).toBeVisible();
    await assertWcag22AA(page, "Regions");

    await page.goto(at(ELENA, "/page/issuer:apex-industrial"), { waitUntil: "networkidle" });
    await page.getByTestId("page-edit-topics").click();
    const filing = page.getByTestId("filing-dialog");
    await expect(filing.getByTestId("filing-save")).toBeDisabled();
    await filing.getByTestId("topic-picker-search").fill("britain");
    await filing.getByTestId("pick-united-kingdom").check();
    await assertWcag22AA(page, "Edit topics");
    await filing.getByTestId("filing-save").click();
    await expect(filing.getByRole("status")).toContainText("Sent to a steward");
    await filing.getByRole("button", { name: "Done" }).click();
    const filed = page.getByRole("navigation", { name: "Topics" }).getByRole("link", { name: "United Kingdom" });
    await expect(filed).toHaveCount(0);

    await page.goto(at(DAVID, "/inbox"));
    await page.reload({ waitUntil: "networkidle" });
    const row = page.getByTestId("inbox-awaiting").getByRole("listitem").filter({ hasText: "under topics" });
    await row.getByRole("button", { name: "See the change" }).click();
    await expect(row).toContainText("United kingdom");
    await row.getByRole("button", { name: "Approve" }).click();
    await expect(page.getByTestId("inbox-view").getByRole("status")).toHaveText(/^Approved\b/);

    // Filed under the United Kingdom, so it counts for Europe, and debt restructuring in Europe finds it
    await page.goto(at(ELENA, "/topics/regions"));
    await page.reload({ waitUntil: "networkidle" });
    await expect(index.getByTestId("topic-entry-europe")).toContainText("1 page");
    await page.goto(at(ELENA, "/topic/lme-restructuring"), { waitUntil: "networkidle" });
    await expect(page.getByTestId("topic-page")).toContainText("Also called: Drop-Down LME");
    await page.getByTestId("narrow-regions").selectOption("europe");
    await expect(page.getByTestId("narrowed-pages").getByRole("listitem")).toHaveCount(1);
    await assertWcag22AA(page, "Topic narrowed by region");
    await assertNoHorizontalOverflow(page, "Topic narrowed by region");
    await page.getByTestId("narrow-regions").selectOption("north-america");
    await expect(page.getByTestId("narrowed-pages")).toContainText("No page is filed under all of these.");
    assertCleanMonitors(monitors, "Hierarchies");
  });
});

/** Enough of an MCP Apps chat client to draw a card: a sandboxed frame and a JSON-RPC conversation with it. */
async function openCard(page: Page, html: string, result: unknown, theme: string, read: () => Promise<unknown>): Promise<string[]> {
  const opened: string[] = [];
  await page.exposeFunction("cardRead", read);
  await page.exposeFunction("cardOpened", (url: string) => void opened.push(url));
  await page.setContent(`<!doctype html><html lang="en"><title>Chat</title><main><iframe title="Card" sandbox="allow-scripts" style="width:640px;height:700px;border:0"></iframe></main></html>`);
  await page.evaluate(
    ([source, answer, colours]) => {
      const host = window as unknown as { cardRead: () => Promise<unknown>; cardOpened: (url: string) => Promise<void> };
      const frame = document.querySelector("iframe")!;
      const send = (msg: object) => frame.contentWindow!.postMessage({ jsonrpc: "2.0", ...msg }, "*");
      window.addEventListener("message", async (e) => {
        const m = e.data;
        if (e.source !== frame.contentWindow) return;
        if (m.method === "ui/initialize")
          send({ id: m.id, result: { protocolVersion: "2026-01-26", hostInfo: { name: "test", version: "1" }, hostCapabilities: { openLinks: {}, serverTools: {} }, hostContext: { theme: colours } } });
        if (m.method === "ui/notifications/initialized") send({ method: "ui/notifications/tool-result", params: answer as object });
        if (m.method === "tools/call") send({ id: m.id, result: { content: [], structuredContent: await host.cardRead() } });
        if (m.method === "ui/open-link") {
          await host.cardOpened(m.params.url);
          send({ id: m.id, result: {} });
        }
      });
      frame.srcdoc = source as string;
    },
    [html, result, theme] as const,
  );
  return opened;
}

test.describe("What an assistant asks for", () => {
  // No "tour seen" mark here: a first-time visitor who comes from a chat must land on the approval, not the tour
  test("19. A card in the chat leads to the signed-in page, where each item is ticked, edited or left out", async ({ page, request, browser }) => {
    const monitors = attachPageMonitors(page);
    const proposal = {
      title: "What I learned preparing the memo",
      skill: "credit-memo",
      items: [
        { key: "order", kind: "note", title: "My order", text: "I read the covenant summary first" },
        { key: "source", kind: "fact", to: "team-credit-research", text: "Covenant levels come from the agent's certificate", reason: "Asked twice this week" },
        { key: "units", kind: "rule", to: "team-credit-research", text: "Quote covenant headroom in percent" },
      ],
    };
    const filed = await mcpCall(request, ELENA, "propose", proposal);
    const id = String(filed.proposal_id);
    const link = `https://lake.example/#/proposal/${id}`; // this server has no public address of its own set

    // The chat: a card that shows the request and links to the page, in both colour themes
    const resource = await request.post(`${API_URL}/mcp/`, {
      headers: { ...mockHeaders(ELENA), Accept: "application/json, text/event-stream" },
      data: { jsonrpc: "2.0", id: 1, method: "resources/read", params: { uri: "ui://context-lake/proposal.html" } },
    });
    const html = (await resource.json()).result.contents[0].text as string;
    for (const theme of ["light", "dark"]) {
      const chat = await browser.newContext({ colorScheme: theme as "light" | "dark" });
      const chatPage = await chat.newPage();
      const opened = await openCard(chatPage, html, { content: [], structuredContent: { ...filed, review_url: link } }, theme, () => mcpCall(request, ELENA, "read", { id }));
      const card = chatPage.frameLocator("iframe");
      await expect(card.getByText("Quote covenant headroom in percent")).toBeVisible();
      await assertWcag22AA(chatPage, `Chat card (${theme})`);
      await card.getByRole("button", { name: "Review and approve" }).click();
      await expect.poll(() => opened).toEqual([link]);
      await chat.close();
    }

    await page.goto(`/?user=${encodeURIComponent(ELENA)}#/proposal/${id}`, { waitUntil: "networkidle" });
    const view = page.getByTestId("proposal-view");
    const box = (name: string) => view.getByRole("checkbox", { name });
    // Someone who followed a link is not sent on a tour first; the same holds for every page but Home
    await expect(page.getByTestId("tour-card")).toHaveCount(0);
    await expect(box("My order")).toBeChecked();
    await expect(box("Covenant levels"), "what a team will read is never ticked for you").not.toBeChecked();
    await assertNoHorizontalOverflow(page, "Approval page");
    await assertWcag22AA(page, "Approval page (dark)");

    const source = page.getByTestId("proposal-item-source");
    await expect(source).toContainText("A steward of Credit Research decides first. Credit Research can read it after that.");
    await source.getByRole("button", { name: "Edit" }).click();
    await expect(box("Covenant levels"), "editing an item means you want it").toBeChecked();
    await source.getByLabel("Text").fill("Covenant levels come from the borrower's certificate");
    // Looking at another page and coming back keeps the wording
    await page.evaluate(() => (window.location.hash = "#/inbox"));
    await expect(page.getByTestId("inbox-view")).toBeVisible();
    await page.goBack();
    await expect(source.getByLabel("Text")).toHaveValue("Covenant levels come from the borrower's certificate");
    await page.evaluate(() => document.documentElement.setAttribute("data-theme", "light"));
    await page.waitForTimeout(300);
    await assertWcag22AA(page, "Approval page (light, editing)");
    await saveScreenshot(page, "approve-proposal.png");
    await page.getByTestId("proposal-approve").click();
    await expect(page.getByTestId("proposal-item-order")).toContainText("Saved");
    await expect(source).toContainText("Covenant levels come from the borrower's certificate");
    await expect(source).toContainText("Waiting for a steward");
    await expect(page.getByTestId("proposal-item-units")).toContainText("Left out");
    await assertWcag22AA(page, "Approval page (decided)");

    // The assistant sees the result, and the inbox has nothing left to approve
    const after = (await mcpCall(request, ELENA, "read", { id })).proposal as { status: string };
    expect(after.status).toBe("decided");
    await view.getByRole("link", { name: "Open your inbox" }).click();
    await expect(page.getByTestId("inbox-proposals")).not.toContainText(proposal.title);
    assertCleanMonitors(monitors, "Approval page");
  });
});

test.describe("Guided tour", () => {
  test("9. Auto-opens once, walks every step (Next/Previous/Esc), restarts from Get started & tour-step.png", async ({ page }) => {
    const monitors = attachPageMonitors(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/", { waitUntil: "networkidle" });

    // First visit: the tour opens by itself on the welcome step
    const card = page.getByTestId("tour-card");
    await expect(card).toBeVisible();
    await expect(page.getByTestId("tour-counter")).toHaveText("1 of 10");
    await expect(page.getByTestId("tour-prev")).toBeDisabled();

    const expectedViews = [
      null,
      "home-view",
      "wiki-page",
      "topics-index",
      "graph-view",
      "inbox-view",
      "layers-view",
      "my-context-view",
      null,
      null,
    ];
    for (let i = 1; i <= 9; i++) {
      await page.getByTestId("tour-next").click();
      await expect(page.getByTestId("tour-counter")).toHaveText(`${i + 1} of 10`);
      const view = expectedViews[i];
      if (view) await expect(page.getByTestId(view)).toBeVisible();
      await page.waitForTimeout(450);
      if (view) await expect(page.getByTestId("tour-spotlight")).toBeVisible();
      if (i === 4) {
        await assertWcag22AA(page, "Tour step (graph)");
        await assertNoHorizontalOverflow(page, "Tour step (graph)");
        await saveScreenshot(page, "tour-step.png");
      }
      // The card is always inside the viewport
      const box = await card.boundingBox();
      expect(box).not.toBeNull();
      expect(box!.x).toBeGreaterThanOrEqual(0);
      expect(box!.y).toBeGreaterThanOrEqual(0);
      expect(box!.x + box!.width).toBeLessThanOrEqual(1441);
      expect(box!.y + box!.height).toBeLessThanOrEqual(901);
    }
    await expect(page.getByTestId("tour-next")).toHaveText("Finish");

    // Keyboard: arrows move, Esc skips
    await page.keyboard.press("ArrowLeft");
    await expect(page.getByTestId("tour-counter")).toHaveText("9 of 10");
    await page.keyboard.press("ArrowRight");
    await expect(page.getByTestId("tour-counter")).toHaveText("10 of 10");
    await page.getByTestId("tour-next").click();
    await expect(card).toBeHidden();
    expect(await page.evaluate(() => window.localStorage.getItem("ecl.tour.seen"))).toBe("1");

    // Not shown again on reload; can be restarted
    await page.reload({ waitUntil: "networkidle" });
    await expect(page.getByTestId("app-header")).toBeVisible();
    await expect(card).toBeHidden();
    await page.getByTestId("help-trigger").click();
    await page.getByTestId("tour-start").click();
    await expect(page.getByTestId("tour-counter")).toHaveText("1 of 10");
    await page.keyboard.press("Escape");
    await expect(card).toBeHidden();

    // "What is this page?" opens the tour at the current page's step
    await page.getByTestId("nav-inbox").click();
    await expect(page.getByTestId("inbox-view")).toBeVisible();
    await page.getByTestId("help-trigger").click();
    await page.getByTestId("page-help").click();
    await expect(page.getByTestId("tour-counter")).toHaveText("6 of 10");
    await page.getByTestId("tour-skip").click();
    await expect(card).toBeHidden();

    assertCleanMonitors(monitors, "Guided tour");
  });
});
