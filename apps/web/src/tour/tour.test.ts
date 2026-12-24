import { describe, expect, it } from "vitest";
import {
  TOUR_SEEN_KEY,
  TOUR_STEPS,
  actionForKey,
  hasSeenTour,
  initialTourState,
  markTourSeen,
  placeCard,
  routeForStep,
  stepBody,
  stepIndexForRoute,
  tourReducer,
} from "./tour";

const N = TOUR_STEPS.length;

describe("tour steps", () => {
  it("has ten steps from welcome to done", () => {
    expect(N).toBe(10);
    expect(TOUR_STEPS[0].id).toBe("welcome");
    expect(TOUR_STEPS[N - 1].id).toBe("done");
  });

  it("uses plain English", () => {
    const text = TOUR_STEPS.map((s) => `${s.title} ${s.body}`).join(" ").toLowerCase();
    for (const jargon of ["claim", "canonical", "mcp", "bitemporal", "epoch"]) {
      expect(text).not.toContain(jargon);
    }
  });

  it("fills in the search shortcut", () => {
    const search = TOUR_STEPS.find((s) => s.id === "search")!;
    expect(stepBody(search, "Ctrl K")).toContain("Ctrl K");
    expect(stepBody(search, "Ctrl K")).not.toContain("{search}");
  });

  it("maps pages to their step and back to routes", () => {
    expect(stepIndexForRoute({ name: "graph" })).toBe(4);
    expect(stepIndexForRoute({ name: "topic", slug: "x" })).toBe(3);
    expect(TOUR_STEPS[stepIndexForRoute({ name: "inbox" })].id).toBe("inbox");
    expect(routeForStep(TOUR_STEPS[2], "unit:a")).toEqual({ name: "page", key: "unit:a" });
    expect(routeForStep(TOUR_STEPS[2], null)).toEqual({ name: "home" });
    expect(routeForStep(TOUR_STEPS[8], null)).toBeNull();
  });
});

describe("tour state machine", () => {
  it("moves next and previous, clamping at the start", () => {
    let s = initialTourState(N);
    s = tourReducer(s, "next");
    s = tourReducer(s, "next");
    expect(s.index).toBe(2);
    s = tourReducer(s, "prev");
    expect(s.index).toBe(1);
    s = tourReducer(tourReducer(s, "prev"), "prev");
    expect(s.index).toBe(0);
    expect(s.status).toBe("open");
  });

  it("finishes after the last step", () => {
    const s = tourReducer(initialTourState(N, N - 1), "next");
    expect(s.status).toBe("finished");
  });

  it("skip closes the tour and later actions are ignored", () => {
    const s = tourReducer(initialTourState(N, 3), "skip");
    expect(s.status).toBe("skipped");
    expect(tourReducer(s, "next")).toBe(s);
  });

  it("can open at a given step (page help)", () => {
    expect(initialTourState(N, 4).index).toBe(4);
    expect(initialTourState(N, 99).index).toBe(N - 1);
  });

  it("maps keys: Esc skips, arrows move", () => {
    expect(actionForKey("Escape")).toBe("skip");
    expect(actionForKey("ArrowRight")).toBe("next");
    expect(actionForKey("ArrowLeft")).toBe("prev");
    expect(actionForKey("a")).toBeNull();
    expect(tourReducer(initialTourState(N, 2), actionForKey("Escape")!).status).toBe("skipped");
  });
});

describe("tour persistence", () => {
  it("remembers that the tour was seen", () => {
    const data: Record<string, string> = {};
    const store = {
      getItem: (k: string) => data[k] ?? null,
      setItem: (k: string, v: string) => {
        data[k] = v;
      },
    };
    expect(hasSeenTour(store)).toBe(false);
    markTourSeen(store);
    expect(data[TOUR_SEEN_KEY]).toBe("1");
    expect(hasSeenTour(store)).toBe(true);
  });

  it("survives missing storage", () => {
    expect(hasSeenTour(null)).toBe(false);
    expect(() => markTourSeen(null)).not.toThrow();
  });
});

describe("card placement", () => {
  const viewport = { width: 1280, height: 800 };
  const card = { width: 380, height: 220 };

  it("centres the card when the target is missing", () => {
    const p = placeCard(null, viewport, card);
    expect(p.centred).toBe(true);
    expect(p.left).toBe((1280 - 380) / 2);
    expect(p.top).toBe((800 - 220) / 2);
  });

  it("puts the card below a small target", () => {
    const p = placeCard({ top: 20, left: 900, width: 200, height: 30 }, viewport, card);
    expect(p.centred).toBe(false);
    expect(p.top).toBeGreaterThan(50);
    expect(p.left + card.width).toBeLessThanOrEqual(1280);
  });

  it("uses the bottom-right corner when the target fills the screen", () => {
    const p = placeCard({ top: 0, left: 0, width: 1280, height: 800 }, viewport, card);
    expect(p.top + card.height).toBeLessThanOrEqual(800);
    expect(p.left + card.width).toBeLessThanOrEqual(1280);
  });
});
