/** The small part of Markdown that guides use, as blocks to render. Anything else stays as written. */
export type Block =
  | { type: "heading"; level: number; text: string }
  | { type: "text"; text: string }
  | { type: "list"; ordered: boolean; items: string[] }
  | { type: "code"; text: string };

export function readMarkdown(source: string): Block[] {
  const out: Block[] = [];
  const lines = source.replace(/\r\n/g, "\n").replace(/^---\n[\s\S]*?\n---\n/, "").split("\n");
  let fence: string[] | null = null;
  let open = false; // the last block still takes continuation lines
  for (const line of lines) {
    if (/^\s*```/.test(line)) {
      if (fence) out.push({ type: "code", text: fence.join("\n") });
      fence = fence ? null : [];
      open = false;
      continue;
    }
    if (fence) {
      fence.push(line);
      continue;
    }
    const heading = /^(#{1,6})\s+(.*)$/.exec(line);
    const item = /^\s*(?:[-*+]|(\d+)[.)])\s+(.*)$/.exec(line);
    const last = out[out.length - 1];
    if (!line.trim()) {
      open = false;
    } else if (heading) {
      out.push({ type: "heading", level: heading[1].length, text: heading[2] });
      open = false;
    } else if (item) {
      const ordered = item[1] !== undefined;
      if (last?.type === "list" && last.ordered === ordered) last.items.push(item[2]);
      else out.push({ type: "list", ordered, items: [item[2]] });
      open = true;
    } else if (open && last?.type === "list") {
      last.items[last.items.length - 1] += ` ${line.trim()}`;
    } else if (open && last?.type === "text") {
      last.text += ` ${line.trim()}`;
    } else {
      out.push({ type: "text", text: line.trim() });
      open = true;
    }
  }
  if (fence) out.push({ type: "code", text: fence.join("\n") });
  return out;
}

export type Inline = { type: "text" | "strong" | "code"; text: string };

export function readInline(text: string): Inline[] {
  return text
    .split(/(\*\*[^*]+\*\*|`[^`]+`)/)
    .filter(Boolean)
    .map((part) =>
      part.length > 4 && part.startsWith("**") && part.endsWith("**")
        ? { type: "strong", text: part.slice(2, -2) }
        : part.length > 2 && part.startsWith("`") && part.endsWith("`")
          ? { type: "code", text: part.slice(1, -1) }
          : { type: "text", text: part },
    );
}
