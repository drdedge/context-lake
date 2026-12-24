import { useEffect, useMemo, useState } from "react";
import {
  ArrowUpRight,
  Bell,
  GitCompare,
  Lock,
  Plus,
  Save,
  Trash2,
  X,
} from "lucide-react";
import { api, ApiError } from "../api/client";
import { PromoteDialog } from "./PromoteDialog";
import { humanize, statusLabel } from "../utils/labels";
import type {
  AuthContextState,
  CompareMemoryResponseDTO,
  EntitySummaryDTO,
  MemoryDTO,
  PrincipalMeDTO,
  TemporalSnapshot,
  TopicDTO,
  WatchlistResponseDTO,
} from "../types/api";

interface MyContextViewProps {
  auth: AuthContextState;
  me?: PrincipalMeDTO | null;
  snapshot: TemporalSnapshot;
  entities: EntitySummaryDTO[];
  topics: TopicDTO[];
  onSelectEntity: (idOrKey: string) => void;
}

function extractWikilinks(content: string): string[] {
  const matches = content.match(/\[\[([^\]]+)\]\]/g) || [];
  return Array.from(
    new Set(matches.map((m) => m.slice(2, -2).trim()).filter(Boolean)),
  );
}

export function MyContextView({
  auth,
  me = null,
  snapshot,
  entities,
  topics,
  onSelectEntity,
}: MyContextViewProps) {
  const [memoryEnabled, setMemoryEnabled] = useState(true);
  const [disabledReason, setDisabledReason] = useState<string | null>(null);
  const [notes, setNotes] = useState<MemoryDTO[]>([]);
  const [watchlist, setWatchlist] = useState<WatchlistResponseDTO | null>(null);
  const [loading, setLoading] = useState(false);

  // Selected note & editor state
  const [scopeFilter, setScopeFilter] = useState<"all" | "user" | "user_x_skill">(
    "all",
  );
  const [activeNoteId, setActiveNoteId] = useState<string | "new" | null>(null);
  const [noteKey, setNoteKey] = useState("");
  const [noteScope, setNoteScope] = useState<"user" | "user_x_skill">("user");
  const [noteSkillId, setNoteSkillId] = useState("");
  const [noteContent, setNoteContent] = useState("");
  const [noteTags, setNoteTags] = useState("");
  const [saving, setSaving] = useState(false);

  // Compare & Promote state
  const [compareResult, setCompareResult] =
    useState<CompareMemoryResponseDTO | null>(null);
  const [comparing, setComparing] = useState(false);
  const [showPromoteDialog, setShowPromoteDialog] = useState(false);
  const [statusBanner, setStatusBanner] = useState<{
    type: "ok" | "err";
    text: string;
  } | null>(null);

  // Watchlist quick-add picker
  const [watchEntityToAdd, setWatchEntityToAdd] = useState("");

  const loadData = async () => {
    setLoading(true);
    try {
      const [notesRes, wlRes] = await Promise.all([
        api.getMemoryNotes(auth),
        api.getWatchlist(auth),
      ]);
      setMemoryEnabled(notesRes.memory_enabled && wlRes.memory_enabled);
      setDisabledReason(
        notesRes.disabled_reason || wlRes.disabled_reason || null,
      );
      setNotes(notesRes.items || []);
      setWatchlist(wlRes);

      if (notesRes.items.length > 0 && activeNoteId === null) {
        selectNote(notesRes.items[0]);
      } else if (notesRes.items.length === 0) {
        setActiveNoteId("new");
      }
    } catch (err: unknown) {
      if (err instanceof ApiError && err.status === 403) {
        setMemoryEnabled(false);
        setDisabledReason("Your notes are hidden in shared channels");
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setActiveNoteId(null);
    setCompareResult(null);
    setStatusBanner(null);
    void loadData();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [auth.userId, auth.channelMode, auth.actorMode]);

  const selectNote = (n: MemoryDTO) => {
    setActiveNoteId(n.memory_id);
    setNoteKey(n.key);
    setNoteScope(n.scope_type);
    setNoteSkillId(n.skill_id || "");
    setNoteContent(n.content);
    setNoteTags((n.tags || []).join(", "));
    setCompareResult(null);
    setStatusBanner(null);
  };

  const startNewNote = () => {
    setActiveNoteId("new");
    setNoteKey("");
    setNoteScope("user");
    setNoteSkillId("");
    setNoteContent("");
    setNoteTags("");
    setCompareResult(null);
    setStatusBanner(null);
  };

  const filteredNotes = useMemo(() => {
    if (scopeFilter === "all") return notes;
    return notes.filter((n) => n.scope_type === scopeFilter);
  }, [notes, scopeFilter]);

  const skills = useMemo(
    () => entities.filter((e) => e.entity_type === "skill"),
    [entities],
  );

  const entityMap = useMemo(
    () => new Map(entities.map((e) => [e.entity_id, e])),
    [entities],
  );

  const topicMap = useMemo(
    () => new Map(topics.map((t) => [t.topic_id, t])),
    [topics],
  );

  const wikilinks = useMemo(() => extractWikilinks(noteContent), [noteContent]);

  const handleSave = async () => {
    if (!noteKey.trim() || !noteContent.trim()) return;
    setSaving(true);
    setStatusBanner(null);
    const parsedTags = noteTags
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const linkedEntityIds = wikilinks
      .map(
        (wl) =>
          entities.find(
            (e) =>
              e.canonical_key === wl ||
              e.entity_id === wl ||
              e.display_name.toLowerCase() === wl.toLowerCase(),
          )?.entity_id,
      )
      .filter((id): id is string => Boolean(id));

    try {
      if (activeNoteId && activeNoteId !== "new") {
        const res = await api.updateMemoryNote(auth, activeNoteId, {
          scope_type: noteScope,
          skill_id: noteScope === "user_x_skill" ? noteSkillId || null : null,
          key: noteKey.trim(),
          content: noteContent,
          tags: parsedTags,
          linked_entity_ids: linkedEntityIds,
        });
        setNotes((prev) =>
          prev.map((n) => (n.memory_id === activeNoteId ? res.memory : n)),
        );
        setStatusBanner({ type: "ok", text: "Note saved." });
      } else {
        const res = await api.createMemoryNote(auth, {
          scope_type: noteScope,
          skill_id: noteScope === "user_x_skill" ? noteSkillId || null : null,
          key: noteKey.trim(),
          content: noteContent,
          tags: parsedTags,
          linked_entity_ids: linkedEntityIds,
        });
        setNotes((prev) => [res.memory, ...prev]);
        selectNote(res.memory);
        setStatusBanner({ type: "ok", text: "Note created." });
      }
    } catch (err: unknown) {
      setStatusBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to save note.",
      });
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    if (!activeNoteId || activeNoteId === "new") return;
    try {
      await api.deleteMemoryNote(auth, activeNoteId);
      const remaining = notes.filter((n) => n.memory_id !== activeNoteId);
      setNotes(remaining);
      if (remaining.length > 0) selectNote(remaining[0]);
      else startNewNote();
      setStatusBanner({ type: "ok", text: "Note deleted." });
    } catch (err: unknown) {
      setStatusBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Delete failed.",
      });
    }
  };

  const handleCompare = async () => {
    if (!activeNoteId || activeNoteId === "new") return;
    setComparing(true);
    setStatusBanner(null);
    try {
      const res = await api.compareMemoryNote(auth, activeNoteId, snapshot.asOf);
      setCompareResult(res);
    } catch (err: unknown) {
      setStatusBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Compare failed.",
      });
    } finally {
      setComparing(false);
    }
  };

  const handleAddWatchEntity = async () => {
    if (!watchlist || !watchEntityToAdd) return;
    if (watchlist.entity_ids.includes(watchEntityToAdd)) return;
    const updated = await api.updateWatchlist(auth, {
      entity_ids: [...watchlist.entity_ids, watchEntityToAdd],
      topic_ids: watchlist.topic_ids,
      source_ids: watchlist.source_ids,
    });
    setWatchlist(updated);
    setWatchEntityToAdd("");
  };

  const handleRemoveWatchEntity = async (entityId: string) => {
    if (!watchlist) return;
    const updated = await api.updateWatchlist(auth, {
      entity_ids: watchlist.entity_ids.filter((id) => id !== entityId),
      topic_ids: watchlist.topic_ids,
      source_ids: watchlist.source_ids,
    });
    setWatchlist(updated);
  };

  if (!memoryEnabled) {
    return (
      <div
        data-testid="memory-disabled-state"
        className="flex flex-1 items-center justify-center bg-obsidian-canvas p-8"
      >
        <div className="flex items-center gap-2.5 rounded-lg border border-line/[0.08] bg-obsidian-surface px-4 py-3 text-sm text-ink-secondary">
          <Lock className="h-4 w-4 text-diag-downstream-soft" />
          <span>
            {disabledReason || "Your notes are hidden in shared channels"}
          </span>
        </div>
      </div>
    );
  }

  return (
    <div
      data-testid="my-context-view"
      className="flex min-h-0 min-w-0 flex-1 overflow-hidden bg-obsidian-canvas"
    >
      {/* Left Pane: Watchlist Alerts + Personal Notes List */}
      <div className="flex w-80 shrink-0 flex-col border-r border-line/[0.08] bg-obsidian-canvas">
        {/* Pages you watch */}
        <section
          aria-label="Pages you watch"
          data-testid="watchlist-section"
          className="border-b border-line/[0.08] p-3"
        >
          <div className="mb-2 flex items-center justify-between">
            <span className="flex items-center gap-1.5 text-xs font-medium text-ink-strong">
              <Bell className="h-3.5 w-3.5 text-diag-downstream-soft" />
              Pages you watch
            </span>
            <span className="text-xs tabular-nums text-ink-muted">
              {watchlist?.alerts?.length ?? 0}
            </span>
          </div>

          {/* Live Enterprise Conflict / Change Alerts */}
          <div data-testid="watchlist-alerts" className="space-y-1.5">
            {watchlist?.alerts && watchlist.alerts.length > 0 ? (
              watchlist.alerts.slice(0, 4).map((alert) => (
                <button
                  key={alert.alert_id}
                  type="button"
                  onClick={() => {
                    const target =
                      alert.entity_canonical_key ||
                      alert.canonical_key ||
                      alert.target_id;
                    if (target) onSelectEntity(target);
                  }}
                  className="flex w-full items-start gap-2 rounded-md border border-line/[0.08] bg-obsidian-surface p-2 text-left text-xs hover:border-line/[0.18]"
                >
                  <span
                    className={`mt-1 h-1.5 w-1.5 shrink-0 rounded-full ${
                      alert.severity === "conflict"
                        ? "bg-diag-conflict"
                        : "bg-diag-downstream"
                    }`}
                  />
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-medium text-ink-strong">
                      {alert.title}
                    </div>
                    {alert.summary && (
                      <div className="mt-0.5 line-clamp-1 text-xs text-ink-muted">
                        {alert.summary}
                      </div>
                    )}
                  </div>
                </button>
              ))
            ) : (
              <div className="rounded border border-line/[0.06] bg-obsidian-surface px-2.5 py-2 text-xs text-ink-muted">
                No alerts on the pages you watch.
              </div>
            )}
          </div>

          {/* Watched Entities & Topics chips */}
          {watchlist && (
            <div className="mt-2.5 space-y-1.5">
              <div className="flex flex-wrap gap-1">
                {watchlist.entity_ids.map((eid) => {
                  const ent = entityMap.get(eid);
                  return (
                    <span
                      key={eid}
                      className="inline-flex items-center gap-1 rounded border border-line/[0.08] bg-obsidian-elevated pl-2 pr-0.5 text-xs text-ink-primary"
                    >
                      <button
                        type="button"
                        onClick={() => onSelectEntity(ent?.canonical_key || eid)}
                        className="inline-flex min-h-6 max-w-[230px] items-center truncate hover:underline"
                      >
                        <span className="truncate">
                          {ent?.display_name || eid}
                        </span>
                      </button>
                      <button
                        type="button"
                        aria-label={`Remove ${ent?.display_name || eid}`}
                        onClick={() => void handleRemoveWatchEntity(eid)}
                        className="inline-flex min-h-6 min-w-6 items-center justify-center rounded text-ink-muted hover:bg-line/[0.08] hover:text-ink-strong"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </span>
                  );
                })}
                {watchlist.topic_ids.map((tid) => {
                  const t = topicMap.get(tid);
                  return (
                    <span
                      key={tid}
                      className="rounded border border-line/[0.08] bg-obsidian-surface px-1.5 py-0.5 text-xs text-diag-upstream"
                    >
                      {t?.pref_label || tid.replace(/^topic:/, "")}
                    </span>
                  );
                })}
              </div>

              <div className="flex gap-1">
                <select
                  aria-label="Watch another page"
                  value={watchEntityToAdd}
                  onChange={(e) => setWatchEntityToAdd(e.target.value)}
                  className="min-w-0 flex-1 rounded border border-line/[0.08] bg-obsidian-surface px-2 py-1 text-xs text-ink-primary"
                >
                  <option value="">Watch another page…</option>
                  {entities
                    .filter((e) => !watchlist.entity_ids.includes(e.entity_id))
                    .map((e) => (
                      <option key={e.entity_id} value={e.entity_id}>
                        {e.display_name}
                      </option>
                    ))}
                </select>
                <button
                  type="button"
                  disabled={!watchEntityToAdd}
                  onClick={() => void handleAddWatchEntity()}
                  className="rounded border border-line/[0.12] bg-obsidian-elevated px-2 py-1 text-xs font-medium text-ink-strong hover:bg-obsidian-hover disabled:opacity-40"
                >
                  Add
                </button>
              </div>
            </div>
          )}
        </section>

        {/* Notes list header */}
        <div className="flex items-center justify-between border-b border-line/[0.08] px-3 py-2">
          <div className="flex items-center gap-1">
            {(["all", "user", "user_x_skill"] as const).map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => setScopeFilter(s)}
                className={`min-h-6 rounded px-2 py-0.5 text-xs font-medium ${
                  scopeFilter === s
                    ? "bg-obsidian-elevated text-ink-strong"
                    : "text-ink-muted hover:text-ink-strong"
                }`}
              >
                {s === "all" ? "All notes" : s === "user" ? "General" : "For a skill"}
              </button>
            ))}
          </div>
          <button
            type="button"
            data-testid="new-note-btn"
            onClick={startNewNote}
            className="flex min-h-6 items-center gap-1 rounded bg-accent px-2.5 py-0.5 text-xs font-medium text-accent-ink hover:bg-accent-hover"
          >
            <Plus className="h-3 w-3" />
            New
          </button>
        </div>

        {/* Notes list */}
        <div
          data-testid="memory-notes-list"
          className="flex-1 divide-y divide-line/[0.06] overflow-y-auto"
        >
          {loading ? (
            <div className="p-3 text-xs text-ink-muted">Loading…</div>
          ) : filteredNotes.length === 0 ? (
            <div className="p-4 text-center text-xs text-ink-muted">
              No notes yet. Your assistant adds them as you work, or use New.
            </div>
          ) : (
            filteredNotes.map((note) => {
              const selected = activeNoteId === note.memory_id;
              return (
                <button
                  key={note.memory_id}
                  type="button"
                  data-testid={`memory-note-item-${note.key}`}
                  onClick={() => selectNote(note)}
                  className={`block w-full px-3 py-2.5 text-left transition-colors ${
                    selected ? "bg-obsidian-elevated" : "hover:bg-obsidian-surface"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-xs font-medium text-ink-strong">
                      {humanize(note.key)}
                    </span>
                    <span className="flex shrink-0 items-center gap-1">
                      {note.memory_type && (
                        <span
                          data-testid={`memory-type-badge-${note.key}`}
                          className="rounded bg-obsidian-hover px-1 py-0.5 text-xs text-ink-secondary"
                        >
                          {humanize(note.memory_type)}
                        </span>
                      )}
                    </span>
                  </div>
                  <div className="mt-1 line-clamp-2 text-xs text-ink-secondary">
                    {note.content}
                  </div>
                </button>
              );
            })
          )}
        </div>
      </div>

      {/* Right Pane: Apple Notes-style Editor + Compare with the wiki + Promote */}
      <div
        data-testid="memory-editor"
        className="flex min-w-0 flex-1 flex-col overflow-hidden bg-obsidian-canvas"
      >
        {/* Editor toolbar */}
        <div className="flex min-h-10 shrink-0 flex-wrap items-center justify-between gap-2 border-b border-line/[0.08] bg-obsidian-surface px-4 py-1.5">
          <div className="flex items-center gap-2">
            <select
              aria-label="When to use this note"
              data-testid="note-scope-select"
              value={noteScope}
              onChange={(e) =>
                setNoteScope(e.target.value as "user" | "user_x_skill")
              }
              className="h-7 rounded border border-line/[0.08] bg-obsidian-canvas px-2 text-xs text-ink-strong"
            >
              <option value="user">Used by all my assistants</option>
              <option value="user_x_skill">Used by one skill only</option>
            </select>

            {noteScope === "user_x_skill" && (
              <select
                aria-label="Target skill"
                value={noteSkillId}
                onChange={(e) => setNoteSkillId(e.target.value)}
                className="h-7 rounded border border-line/[0.08] bg-obsidian-canvas px-2 text-xs text-ink-strong"
              >
                <option value="">Select skill…</option>
                {skills.map((s) => (
                  <option key={s.entity_id} value={s.canonical_key}>
                    {s.display_name}
                  </option>
                ))}
              </select>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-1.5 whitespace-nowrap">
            {activeNoteId && activeNoteId !== "new" && (
              <>
                <button
                  type="button"
                  data-testid="compare-note-btn"
                  disabled={comparing}
                  onClick={() => void handleCompare()}
                  className="flex h-7 items-center gap-1 rounded border border-line/[0.08] bg-obsidian-elevated px-2.5 text-xs font-medium text-ink-primary hover:border-line/[0.2]"
                >
                  <GitCompare className="h-3.5 w-3.5 text-diag-upstream" />
                  <span>{comparing ? "Comparing…" : "Compare with the wiki"}</span>
                </button>
                <button
                  type="button"
                  data-testid="promote-unit-btn"
                  onClick={() => setShowPromoteDialog(true)}
                  className="flex h-7 items-center gap-1 rounded border border-line/[0.08] bg-obsidian-elevated px-2.5 text-xs font-medium text-ink-primary hover:border-line/[0.2]"
                >
                  <ArrowUpRight className="h-3 w-3 text-diag-approved" />
                  <span>Share with team</span>
                </button>
                <button
                  type="button"
                  aria-label="Delete note"
                  onClick={() => void handleDelete()}
                  className="flex h-7 w-7 items-center justify-center rounded border border-line/[0.08] text-ink-muted hover:border-diag-conflict/40 hover:text-diag-conflict-soft"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </>
            )}

            <button
              type="button"
              data-testid="save-note-btn"
              disabled={saving || !noteKey.trim() || !noteContent.trim()}
              onClick={() => void handleSave()}
              className="flex h-7 items-center gap-1 rounded bg-accent px-3 text-xs font-medium text-accent-ink hover:bg-accent-hover disabled:opacity-40"
            >
              <Save className="h-3 w-3" />
              <span>{saving ? "Saving…" : "Save"}</span>
            </button>
          </div>
        </div>

        {/* Editor body */}
        <div className="flex-1 space-y-4 overflow-y-auto p-6">
          {statusBanner && (
            <div
              role="status"
              data-testid="memory-status-banner"
              className={`rounded-md border px-3 py-2 text-xs ${
                statusBanner.type === "ok"
                  ? "border-diag-approved/30 bg-tint-approved text-diag-approved"
                  : "border-diag-conflict/40 bg-tint-conflict text-diag-conflict-soft"
              }`}
            >
              {statusBanner.text}
            </div>
          )}

          <div className="max-w-3xl space-y-3">
            <input
              type="text"
              value={noteKey}
              onChange={(e) => setNoteKey(e.target.value)}
              placeholder="Short name for this note"
              aria-label="Note name"
              data-testid="note-key-input"
              className="w-full border-b border-line/[0.08] bg-transparent pb-2 text-lg font-medium text-ink-strong placeholder-ink-muted focus:border-line/[0.25] focus:outline-none"
            />

            <input
              type="text"
              value={noteTags}
              onChange={(e) => setNoteTags(e.target.value)}
              placeholder="Add tags, separated by commas"
              aria-label="Note tags"
              className="w-full bg-transparent text-xs text-ink-secondary placeholder-ink-muted focus:outline-none"
            />

            <textarea
              rows={10}
              value={noteContent}
              onChange={(e) => setNoteContent(e.target.value)}
              placeholder="Write anything your assistant should remember. Only you and your assistant can see it."
              aria-label="Note content"
              data-testid="note-content-input"
              className="w-full resize-y rounded-lg border border-line/[0.08] bg-obsidian-surface p-4 text-sm leading-relaxed text-ink-strong placeholder-ink-muted focus:border-line/[0.2] focus:outline-none"
            />

            {/* Parsed [[wikilinks]] chips */}
            {wikilinks.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5">
                {wikilinks.map((wl) => (
                  <button
                    key={wl}
                    type="button"
                    onClick={() => onSelectEntity(wl)}
                    className="inline-flex items-center gap-1 rounded border border-line/[0.1] bg-obsidian-elevated px-2 py-0.5 text-xs text-diag-upstream hover:border-diag-upstream/50"
                  >
                    <span>[[{wl}]]</span>
                    <ArrowUpRight className="h-3 w-3" />
                  </button>
                ))}
              </div>
            )}

            {/* Compare with the wiki diff card */}
            {compareResult && (
              <section
                data-testid="compare-result-card"
                aria-label="Compare against firm claims"
                className="rounded-lg border border-line/[0.1] bg-obsidian-surface p-4 text-xs"
              >
                <div className="flex items-center justify-between border-b border-line/[0.08] pb-2">
                  <span className="font-medium text-ink-strong">
                    Compared with the wiki
                  </span>
                </div>
                <p className="mt-2.5 leading-relaxed text-ink-primary">
                  {compareResult.divergence_summary}
                </p>

                {compareResult.matching_firm_claims.length > 0 && (
                  <div className="mt-3 space-y-1.5">
                    {compareResult.matching_firm_claims.map((c) => (
                      <div
                        key={c.claim_id}
                        className="flex items-center justify-between gap-2 rounded border border-line/[0.06] bg-obsidian-canvas px-2.5 py-1.5 text-xs"
                      >
                        <span className="text-ink-secondary">{humanize(c.predicate)}</span>
                        <span className="text-ink-strong">{c.object_value}</span>
                        <span className="text-diag-approved">
                          {statusLabel(c.epistemic_status)}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            )}
          </div>
        </div>
      </div>
      {showPromoteDialog && activeNoteId && activeNoteId !== "new" && (() => {
        const n = notes.find((x) => x.memory_id === activeNoteId);
        return n ? (
          <PromoteDialog
            auth={auth}
            me={me}
            note={{ ...n, content: noteContent || n.content }}
            onClose={() => setShowPromoteDialog(false)}
          />
        ) : null;
      })()}
    </div>
  );
}
