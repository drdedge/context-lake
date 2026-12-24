import { useEffect, useMemo, useRef, useState } from "react";
import { Arranger, type ArrangeInput, type ArrangeSettings, type Scene } from "./arrange";

export interface ArrangeRequest {
  id: number;
  graph: number;
  /** Sent once per graph; the worker keeps it. */
  input?: ArrangeInput;
  settings: ArrangeSettings;
}

export interface ArrangeReply {
  id: number;
  scene?: Scene;
  error?: string;
}

/** Up to this many pages are arranged at once, without a worker: it takes a few milliseconds. */
export const WITHOUT_WORKER = 150;
const EMPTY: Scene = { groups: [], items: [], links: [], pages: 0 };

function startWorker(): Worker | null {
  try {
    return typeof Worker === "undefined" ? null : new Worker(new URL("./arrange.worker.ts", import.meta.url), { type: "module" });
  } catch {
    return null;
  }
}

/**
 * The arranged graph for these settings. A large graph is arranged in a worker; the previous picture stays until
 * the new one is ready, and `pending` is true meanwhile. Only the latest settings are worked on next.
 */
export function useScene(input: ArrangeInput, settings: ArrangeSettings): { scene: Scene; input: ArrangeInput; pending: boolean } {
  const arranger = useMemo(() => new Arranger(input), [input]);
  const small = input.nodes.length <= WITHOUT_WORKER;
  const now = useMemo(() => (small ? arranger.scene(settings) : null), [small, arranger, settings]);

  const [done, setDone] = useState<{ scene: Scene; input: ArrangeInput; settings: ArrangeSettings } | null>(null);
  const worker = useRef<Worker | null | undefined>(undefined);
  const graphs = useRef({ last: null as ArrangeInput | null, id: 0 });
  const busy = useRef(false);
  const next = useRef<{ input: ArrangeInput; settings: ArrangeSettings; arranger: Arranger } | null>(null);
  const run = useRef(() => {});

  run.current = () => {
    const job = next.current;
    if (!job || busy.current) return;
    next.current = null;
    if (worker.current === undefined) worker.current = startWorker();
    const w = worker.current;
    const here = () => setDone({ scene: job.arranger.scene(job.settings), input: job.input, settings: job.settings });
    if (!w) return here();
    busy.current = true;
    const fresh = graphs.current.last !== job.input;
    if (fresh) graphs.current = { last: job.input, id: graphs.current.id + 1 };
    const finish = (scene: Scene | undefined) => {
      busy.current = false;
      if (scene) setDone({ scene, input: job.input, settings: job.settings });
      else here();
      run.current();
    };
    w.onmessage = ({ data }: MessageEvent<ArrangeReply>) => finish(data.scene);
    // A worker that cannot load (a strict proxy, an old browser) is given up; the page does the work itself
    w.onerror = w.onmessageerror = () => {
      w.terminate();
      worker.current = null;
      finish(undefined);
    };
    w.postMessage({ id: graphs.current.id, graph: graphs.current.id, input: fresh ? job.input : undefined, settings: job.settings } satisfies ArrangeRequest);
  };

  useEffect(() => {
    if (small) return;
    next.current = { input, settings, arranger };
    run.current();
  }, [small, input, settings, arranger]);

  useEffect(
    () => () => {
      worker.current?.terminate();
      worker.current = undefined;
      graphs.current.last = null;
      busy.current = false;
    },
    [],
  );

  if (now) return { scene: now, input, pending: false };
  // The previous picture is only worth keeping while it shows the same pages
  if (!done) return { scene: EMPTY, input, pending: true };
  return { scene: done.scene, input: done.input, pending: done.input !== input || done.settings !== settings };
}
