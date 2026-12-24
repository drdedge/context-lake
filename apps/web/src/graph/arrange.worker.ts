/// <reference lib="webworker" />
// Arranges large graphs off the main thread, so the page never freezes.
import { Arranger } from "./arrange";
import type { ArrangeReply, ArrangeRequest } from "./useScene";

let arranger: Arranger | null = null;
let loaded = -1;

self.onmessage = ({ data }: MessageEvent<ArrangeRequest>) => {
  if (data.input) {
    arranger = new Arranger(data.input);
    loaded = data.graph;
  }
  let reply: ArrangeReply;
  try {
    if (!arranger || loaded !== data.graph) throw new Error("The graph was not loaded");
    reply = { id: data.id, scene: arranger.scene(data.settings) };
  } catch (err) {
    reply = { id: data.id, error: String(err) };
  }
  self.postMessage(reply);
};
