import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { X } from "lucide-react";
import type { Route } from "../utils/wikiLinks";
import {
  TOUR_STEPS,
  actionForKey,
  initialTourState,
  placeCard,
  routeForStep,
  stepBody,
  tourReducer,
  type Rect,
} from "../tour/tour";

interface TourProps {
  /** Step to open on (0 = welcome). */
  startIndex?: number;
  samplePageKey: string | null;
  searchShortcut: string;
  onNavigate: (route: Route) => void;
  /** Called once when the tour is skipped or finished. */
  onClose: (reason: "skipped" | "finished") => void;
}

const CARD_WIDTH = 380;
const PAD = 6;

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
    : false;
}

function measure(el: Element): Rect {
  const r = el.getBoundingClientRect();
  const left = Math.max(0, r.left);
  const top = Math.max(0, r.top);
  const right = Math.min(window.innerWidth, r.right);
  const bottom = Math.min(window.innerHeight, r.bottom);
  return { left, top, width: Math.max(0, right - left), height: Math.max(0, bottom - top) };
}

/**
 * Lightweight guided tour. Navigates to each page, spotlights its main area when it can be found
 * (otherwise the card is simply centred), and offers Previous / Next / Skip.
 */
export function Tour({ startIndex = 0, samplePageKey, searchShortcut, onNavigate, onClose }: TourProps) {
  const [state, dispatch] = useReducer(tourReducer, TOUR_STEPS.length, (n: number) => initialTourState(n, startIndex));
  const step = TOUR_STEPS[state.index];
  const [rect, setRect] = useState<Rect | null>(null);
  const [cardHeight, setCardHeight] = useState(220);
  const [viewport, setViewport] = useState({ width: window.innerWidth, height: window.innerHeight });
  const cardRef = useRef<HTMLDivElement>(null);
  const primaryRef = useRef<HTMLButtonElement>(null);
  const reduced = prefersReducedMotion();
  const closedRef = useRef(false);

  // Navigate to the page for this step.
  useEffect(() => {
    const route = routeForStep(step, samplePageKey);
    if (route) onNavigate(route);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step.id]);

  // Find (and keep tracking) the spotlight target; fall back to a centred card if it never appears.
  useEffect(() => {
    setRect(null);
    if (!step.target) return;
    const selector = step.target;
    let tries = 0;
    let scrolled = false;
    const tick = () => {
      const el = document.querySelector(selector);
      if (!el) {
        tries += 1;
        return;
      }
      if (!scrolled) {
        scrolled = true;
        el.scrollIntoView?.({ block: "nearest", behavior: reduced ? "auto" : "smooth" });
      }
      const next = measure(el);
      setRect((prev) =>
        prev && prev.left === next.left && prev.top === next.top && prev.width === next.width && prev.height === next.height
          ? prev
          : next.width > 0 && next.height > 0
            ? next
            : null,
      );
    };
    tick();
    const id = window.setInterval(tick, 150);
    return () => window.clearInterval(id);
  }, [step.id, reduced, step.target]);

  useEffect(() => {
    const onResize = () => setViewport({ width: window.innerWidth, height: window.innerHeight });
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  useEffect(() => {
    if (cardRef.current) setCardHeight(cardRef.current.offsetHeight);
  }, [state.index, rect]);

  // Focus management: remember the opener, focus the primary action on every step, restore on close.
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    return () => opener?.focus?.();
  }, []);
  useEffect(() => {
    primaryRef.current?.focus();
  }, [state.index]);

  useEffect(() => {
    if (state.status !== "open" && !closedRef.current) {
      closedRef.current = true;
      onClose(state.status);
    }
  }, [state.status, onClose]);

  const onKeyDown = useCallback((e: KeyboardEvent) => {
    const action = actionForKey(e.key);
    if (action) {
      e.preventDefault();
      e.stopPropagation();
      dispatch(action);
      return;
    }
    if (e.key === "Tab" && cardRef.current) {
      const nodes = Array.from(
        cardRef.current.querySelectorAll<HTMLElement>("button:not([disabled]), [href], [tabindex]:not([tabindex='-1'])"),
      );
      if (nodes.length === 0) return;
      const first = nodes[0];
      const last = nodes[nodes.length - 1];
      const active = document.activeElement;
      if (!cardRef.current.contains(active)) {
        e.preventDefault();
        first.focus();
      } else if (e.shiftKey && active === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && active === last) {
        e.preventDefault();
        first.focus();
      }
    }
  }, []);
  useEffect(() => {
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [onKeyDown]);

  const placement = placeCard(rect, viewport, { width: CARD_WIDTH, height: cardHeight });
  const isFirst = state.index === 0;
  const isLast = state.index === state.total - 1;
  const transition = reduced ? undefined : "top 200ms ease, left 200ms ease, width 200ms ease, height 200ms ease";

  return (
    <div className="fixed inset-0 z-[80]" data-testid="tour-overlay">
      {/* Click-catcher so the page behind stays untouched while the tour is open. */}
      <div className="absolute inset-0" aria-hidden="true" />
      {rect ? (
        <div
          aria-hidden="true"
          data-testid="tour-spotlight"
          className="pointer-events-none absolute rounded-lg ring-2 ring-focus"
          style={{
            top: rect.top - PAD,
            left: rect.left - PAD,
            width: rect.width + PAD * 2,
            height: rect.height + PAD * 2,
            boxShadow: "0 0 0 9999px rgb(0 0 0 / 0.58)",
            transition,
          }}
        />
      ) : (
        <div aria-hidden="true" className="pointer-events-none absolute inset-0 bg-black/60" />
      )}

      <div
        ref={cardRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="tour-title"
        aria-describedby="tour-body"
        data-testid="tour-card"
        data-centred={placement.centred ? "true" : "false"}
        className="absolute rounded-xl border border-line/20 bg-obsidian-surface p-5 shadow-2xl"
        style={{ top: placement.top, left: placement.left, width: CARD_WIDTH, maxWidth: "calc(100vw - 32px)", transition }}
      >
        <div className="flex items-start justify-between gap-3">
          <p className="text-xs font-medium text-ink-secondary" data-testid="tour-counter">
            {state.index + 1} of {state.total}
          </p>
          <button
            type="button"
            onClick={() => dispatch("skip")}
            aria-label="Close tour"
            className="-mr-1 -mt-1 rounded p-1 text-ink-secondary hover:bg-line/[0.08] hover:text-ink-strong"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
        <h2 id="tour-title" className="mt-1 text-lg font-semibold tracking-tight text-ink-strong">
          {step.title}
        </h2>
        <p id="tour-body" className="mt-2 text-sm leading-relaxed text-ink-soft2">
          {stepBody(step, searchShortcut)}
        </p>

        <div className="mt-5 flex items-center justify-between gap-2">
          <button type="button" data-testid="tour-skip" onClick={() => dispatch("skip")} className="btn btn-quiet">
            Skip tour
          </button>
          <div className="flex items-center gap-2">
            <button
              type="button"
              data-testid="tour-prev"
              onClick={() => dispatch("prev")}
              disabled={isFirst}
              className="btn btn-secondary"
            >
              Previous
            </button>
            <button
              ref={primaryRef}
              type="button"
              data-testid="tour-next"
              onClick={() => dispatch(isLast ? "finish" : "next")}
              className="btn btn-primary"
            >
              {isLast ? "Finish" : "Next"}
            </button>
          </div>
        </div>
      </div>

      <div className="sr-only" role="status" aria-live="polite" data-testid="tour-live">
        Step {state.index + 1} of {state.total}: {step.title}
      </div>
    </div>
  );
}
