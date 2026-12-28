/** Guided tour: step definitions and pure logic (state machine, persistence, card placement). */
import type { Route } from "../utils/wikiLinks";

export const TOUR_SEEN_KEY = "ecl.tour.seen";

export interface TourStep {
  id: string;
  title: string;
  /** Plain-English copy, 1-3 sentences. "{search}" is replaced with the search shortcut. */
  body: string;
  /** CSS selector of the element to spotlight; null means a centred card. */
  target: string | null;
  /** Page to show for this step. "sample-page" resolves to a real wiki page when one exists. */
  page: "home" | "sample-page" | "topics" | "graph" | "inbox" | "layers" | "context" | "stay";
}

export const TOUR_STEPS: TourStep[] = [
  {
    id: "welcome",
    title: "Welcome to Context Lake",
    body:
      "This is your firm's shared notebook: notes and facts about funds, companies and teams, each showing where it came from. This short tour shows you around, and you can leave at any time.",
    target: null,
    page: "home",
  },
  {
    id: "wiki",
    title: "Home lists every page",
    body:
      "Every page you are allowed to read is listed here, and grouped in the sidebar on the left. Click any name to open it, or type in the filter box to narrow the list.",
    target: '[data-testid="home-filter"]',
    page: "home",
  },
  {
    id: "page",
    title: "Pages link to each other",
    body:
      "Each page gathers what is known about one fund, company or team. Blue links jump to related pages. Use Edit to suggest a change, or History to see who changed what.",
    target: '[data-testid^="wiki-section-"]',
    page: "sample-page",
  },
  {
    id: "topics",
    title: "Topics: browse by subject",
    body:
      "Topics group pages by theme, such as credit or risk. Pick a topic to see everything filed under it. This is handy when you know the subject but not the name.",
    target: '[data-testid^="topic-entry-"]',
    page: "topics",
  },
  {
    id: "graph",
    title: "Graph: see how things connect",
    body:
      "A map of how pages relate, in groups. Choose how much it shows on the left, from one bubble per group to every page and link. Click a dot to open its page. Red rings show facts that disagree and need a look.",
    target: '[data-testid="graph-control-bar"]',
    page: "graph",
  },
  {
    id: "inbox",
    title: "Inbox: items waiting for you",
    body:
      "Suggested changes, items awaiting approval and facts that disagree appear here. See what would change, then approve it, turn it down or dismiss it. Nothing changes until someone decides.",
    target: '[data-testid="inbox-suggestions"]',
    page: "inbox",
  },
  {
    id: "layers",
    title: "Rules: what your assistant follows",
    body:
      "Rules are shared in layers: the firm, your business unit, your team, then you. This page shows the ones that apply to you, and exactly what your assistant reads.",
    target: '[data-testid^="layer-section-"]',
    page: "layers",
  },
  {
    id: "context",
    title: "My notes: private to you",
    body:
      "Your own notes, watchlist and alerts live here, and only you can see them. Add a note to tell your assistant how you like things done.",
    target: '[data-testid="watchlist-section"]',
    page: "context",
  },
  {
    id: "search",
    title: "Search from anywhere",
    body:
      "Press {search} on any page to search every page and topic, then press Enter to open the first result.",
    target: '[data-testid="cmdk-trigger"]',
    page: "stay",
  },
  {
    id: "done",
    title: "You are ready",
    body:
      "Open the ? menu in the top bar to replay this tour or to get a short explanation of the page you are on.",
    target: null,
    page: "stay",
  },
];

export function stepBody(step: TourStep, searchShortcut: string): string {
  return step.body.replace("{search}", searchShortcut);
}

/** Step index that explains the page the visitor is currently on. */
export function stepIndexForRoute(route: Route): number {
  switch (route.name) {
    case "home":
      return 1;
    case "page":
      return 2;
    case "topics":
    case "topic":
      return 3;
    case "graph":
      return 4;
    case "inbox":
      return 5;
    case "layers":
      return 6;
    case "context":
      return 7;
    default:
      return 0;
  }
}

/** Route to show for a step; null keeps the visitor where they are. */
export function routeForStep(step: TourStep, samplePageKey: string | null): Route | null {
  switch (step.page) {
    case "home":
      return { name: "home" };
    case "sample-page":
      return samplePageKey ? { name: "page", key: samplePageKey } : { name: "home" };
    case "stay":
      return null;
    default:
      return { name: step.page } as Route;
  }
}

// ---- state machine -------------------------------------------------------

export interface TourState {
  index: number;
  total: number;
  /** "open" while running; "skipped" / "finished" once closed. */
  status: "open" | "skipped" | "finished";
}

export type TourAction = "next" | "prev" | "skip" | "finish" | "goto";

export function initialTourState(total: number, index = 0): TourState {
  return { index: Math.min(Math.max(index, 0), total - 1), total, status: "open" };
}

export function tourReducer(state: TourState, action: TourAction | { type: "goto"; index: number }): TourState {
  if (state.status !== "open") return state;
  if (typeof action === "object") {
    return { ...state, index: Math.min(Math.max(action.index, 0), state.total - 1) };
  }
  switch (action) {
    case "next":
      return state.index >= state.total - 1
        ? { ...state, status: "finished" }
        : { ...state, index: state.index + 1 };
    case "prev":
      return { ...state, index: Math.max(0, state.index - 1) };
    case "skip":
      return { ...state, status: "skipped" };
    case "finish":
      return { ...state, status: "finished" };
    default:
      return state;
  }
}

/** Keyboard mapping: Esc skips, arrows move. */
export function actionForKey(key: string): TourAction | null {
  if (key === "Escape") return "skip";
  if (key === "ArrowRight") return "next";
  if (key === "ArrowLeft") return "prev";
  return null;
}

// ---- persistence ---------------------------------------------------------

export interface KeyValueStore {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

function defaultStore(): KeyValueStore | null {
  try {
    return typeof window !== "undefined" ? window.localStorage : null;
  } catch {
    return null;
  }
}

export function hasSeenTour(store: KeyValueStore | null = defaultStore()): boolean {
  try {
    return store?.getItem(TOUR_SEEN_KEY) === "1";
  } catch {
    return false;
  }
}

export function markTourSeen(store: KeyValueStore | null = defaultStore()): void {
  try {
    store?.setItem(TOUR_SEEN_KEY, "1");
  } catch {
    // storage unavailable: the tour may show again next visit, which is harmless
  }
}

// ---- card placement ------------------------------------------------------

export interface Rect {
  top: number;
  left: number;
  width: number;
  height: number;
}

export interface Placement {
  /** True when there is no target to spotlight and the card is centred. */
  centred: boolean;
  top: number;
  left: number;
}

const GAP = 14;
const MARGIN = 16;

/**
 * Where to put the card. With no target (missing element or a "welcome" step) the card is centred
 * and nothing is spotlighted. Otherwise it goes below, above, or beside the target when it fits,
 * and in the bottom-right corner when the target fills the screen.
 */
export function placeCard(
  target: Rect | null,
  viewport: { width: number; height: number },
  card: { width: number; height: number },
): Placement {
  const clampLeft = (x: number) => Math.min(Math.max(MARGIN, x), viewport.width - card.width - MARGIN);
  if (!target) {
    return {
      centred: true,
      top: Math.max(MARGIN, (viewport.height - card.height) / 2),
      left: Math.max(MARGIN, (viewport.width - card.width) / 2),
    };
  }
  const centreX = target.left + target.width / 2 - card.width / 2;
  if (target.top + target.height + GAP + card.height + MARGIN <= viewport.height) {
    return { centred: false, top: target.top + target.height + GAP, left: clampLeft(centreX) };
  }
  if (target.top - GAP - card.height >= MARGIN) {
    return { centred: false, top: target.top - GAP - card.height, left: clampLeft(centreX) };
  }
  return {
    centred: false,
    top: viewport.height - card.height - MARGIN,
    left: viewport.width - card.width - MARGIN,
  };
}
