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
import { Segments } from "./Screen";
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
  const [deleting, setDeleting] = useState(false);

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

  useEffect(() => setDeleting(false), [activeNoteId]);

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

  const open = notes.find((n) => n.memory_id === activeNoteId);
  /** Nothing to save until something differs from the note as it was last saved. */
  const edited =
    !open ||
    noteKey !== open.key ||
    noteContent !== open.content ||
    noteScope !== open.scope_type ||
    noteSkillId !== (open.skill_id || "") ||
    noteTags !== (open.tags || []).join(", ");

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
        <div className="flex items-center gap-2.5 text-ink-secondary">
          <Lock className="h-4 w-4 text-ink-muted" aria-hidden="true" />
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
      className="flex min-h-0 min-w-0 flex-1 flex-col overflow-y-auto bg-obsidian-canvas md:flex-row md:overflow-hidden"
    >
      {/* Left Pane: Watchlist Alerts + Personal Notes List */}
      <div className="flex shrink-0 flex-col border-b md:w-80 md:border-b-0 md:border-r">
        {/* Pages you watch */}
        <section
          aria-label="Pages you watch"
          data-testid="watchlist-section"
          className="order-3 max-h-[45%] shrink-0 overflow-y-auto border-t px-3 py-2 sm:px-5"
        >
          <div className="flex h-7 items-center justify-between px-1">
            <span className="flex items-center gap-2 font-semibold text-ink-strong">
              <Bell className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
              Pages you watch
            </span>
            <span className="text-xs tabular-nums text-ink-muted">
              {watchlist ? watchlist.entity_ids.length + watchlist.topic_ids.length : ""}
            </span>
          </div>

          {/* Live Enterprise Conflict / Change Alerts */}
          <div data-testid="watchlist-alerts">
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
                  className="flex w-full items-start gap-2 rounded-md px-1 py-1 text-left hover:bg-line/[0.05]"
                >
                  <span
                    className={`ml-1 mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full ${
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
                      <div className="line-clamp-1 text-xs text-ink-secondary">
                        {alert.summary}
                      </div>
                    )}
                  </div>
                </button>
              ))
            ) : (
              <div className="px-1 py-1 text-ink-secondary">
                No alerts on the pages you watch.
              </div>
            )}
          </div>

          {/* Watched Entities & Topics chips */}
          {watchlist && (
            <div className="mt-2 space-y-2 px-1">
              <div className="-mx-1">
                {watchlist.entity_ids.map((eid) => {
                  const ent = entityMap.get(eid);
                  return (
                    <span
                      key={eid}
                      className="group flex h-7 items-center rounded-md pl-1 text-ink-primary hover:bg-line/[0.04]"
                    >
                      <button
                        type="button"
                        onClick={() => onSelectEntity(ent?.canonical_key || eid)}
                        className="flex min-w-0 flex-1 items-center text-left hover:underline"
                      >
                        <span className="truncate">
                          {ent?.display_name || eid}
                        </span>
                      </button>
                      <button
                        type="button"
                        aria-label={`Remove ${ent?.display_name || eid}`}
                        onClick={() => void handleRemoveWatchEntity(eid)}
                        className="flex h-6 w-6 shrink-0 items-center justify-center rounded text-ink-muted focus-visible:opacity-100 group-hover:opacity-100 [@media(hover:hover)]:opacity-0 hover:bg-line/[0.08] hover:text-ink-strong"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </span>
                  );
                })}
                {watchlist.topic_ids.map((tid) => {
                  const t = topicMap.get(tid);
                  return (
                    <span key={tid} className="flex h-7 items-center gap-2 pl-1 text-ink-primary">
                      <span className="truncate">{t?.pref_label || tid.replace(/^topic:/, "")}</span>
                      <span className="ml-auto pr-2 text-xs text-ink-secondary">Topic</span>
                    </span>
                  );
                })}
              </div>

              <div className="flex gap-1">
                <select
                  aria-label="Watch another page"
                  value={watchEntityToAdd}
                  onChange={(e) => setWatchEntityToAdd(e.target.value)}
                  className="field min-w-0 flex-1"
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
                  className="btn btn-secondary"
                >
                  Add
                </button>
              </div>
            </div>
          )}
        </section>

        {/* Notes list header */}
        <div className="flex h-12 shrink-0 items-center gap-2 border-b pl-4 pr-3 sm:pl-6">
          <h2 className="text-sm font-semibold text-ink-strong">My notes</h2>
          <span className="tabular-nums text-ink-secondary">{notes.length || ""}</span>
          <button type="button" data-testid="new-note-btn" onClick={startNewNote} className="btn btn-secondary ml-auto">
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            New
          </button>
        </div>
        <div className="flex h-10 shrink-0 items-center border-b border-line/[0.06] px-2 sm:px-4">
          <Segments
            label="Which notes"
            value={scopeFilter}
            onChange={setScopeFilter}
            options={(["all", "user", "user_x_skill"] as const).map((s) => ({
              id: s,
              label: s === "all" ? "All notes" : s === "user" ? "General" : "For a skill",
              count: s === "all" ? undefined : notes.filter((n) => n.scope_type === s).length,
            }))}
          />
        </div>

        {/* Notes list */}
        <div
          data-testid="memory-notes-list"
          className="flex-1 divide-y divide-line/[0.06] overflow-y-auto"
        >
          {loading ? (
            <div className="px-4 py-2 text-ink-muted sm:px-6">Loading…</div>
          ) : filteredNotes.length === 0 ? (
            <div className="px-4 py-2 text-ink-secondary sm:px-6">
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
                  className={`block w-full px-4 py-2 text-left sm:pl-6 ${
                    selected ? "bg-line/[0.06]" : "hover:bg-line/[0.03]"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate font-medium text-ink-strong">
                      {note.key}
                    </span>
                    <span className="flex shrink-0 items-center gap-1">
                      {note.memory_type && (
                        <span
                          data-testid={`memory-type-badge-${note.key}`}
                          className="text-xs text-ink-secondary"
                        >
                          {humanize(note.memory_type)}
                        </span>
                      )}
                    </span>
                  </div>
                  <div className="line-clamp-2 text-xs text-ink-secondary">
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
        <div className="flex min-h-12 shrink-0 flex-wrap items-center justify-between gap-2 border-b px-4 py-2 sm:px-6">
          <div className="flex items-center gap-2">
            <select
              aria-label="When to use this note"
              data-testid="note-scope-select"
              value={noteScope}
              onChange={(e) =>
                setNoteScope(e.target.value as "user" | "user_x_skill")
              }
              className="field"
            >
              <option value="user">Used by all my assistants</option>
              <option value="user_x_skill">Used by one skill only</option>
            </select>

            {noteScope === "user_x_skill" && (
              <select
                aria-label="Target skill"
                value={noteSkillId}
                onChange={(e) => setNoteSkillId(e.target.value)}
                className="field"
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
                  className="btn btn-quiet"
                >
                  <GitCompare className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{comparing ? "Comparing…" : "Compare with the wiki"}</span>
                </button>
                <button
                  type="button"
                  data-testid="promote-unit-btn"
                  onClick={() => setShowPromoteDialog(true)}
                  className="btn btn-quiet"
                >
                  <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Share with team</span>
                </button>
                {deleting ? (
                  <span className="flex items-center gap-1">
                    <button type="button" data-testid="note-delete-confirm" autoFocus onClick={() => void handleDelete()} className="btn btn-secondary text-diag-conflict-soft">
                      Delete it
                    </button>
                    <button type="button" onClick={() => setDeleting(false)} className="btn btn-quiet">
                      Keep it
                    </button>
                  </span>
                ) : (
                  <button type="button" aria-label="Delete note" title="Delete note" onClick={() => setDeleting(true)} className="btn-icon mr-2 hover:text-diag-conflict-soft">
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                )}
              </>
            )}

            <button
              type="button"
              data-testid="save-note-btn"
              disabled={saving || !edited || !noteKey.trim() || !noteContent.trim()}
              onClick={() => void handleSave()}
              className="btn btn-primary"
            >
              <Save className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{saving ? "Saving…" : "Save"}</span>
            </button>
          </div>
        </div>

        {/* Editor body */}
        <div className="flex-1 space-y-4 overflow-y-auto px-4 py-4 sm:px-6">
          {statusBanner && (
            <div
              role="status"
              data-testid="memory-status-banner"
              className={`notice ${
                statusBanner.type === "ok"
                  ? "notice-ok"
                  : "notice-bad"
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
              className="-mx-1 w-full rounded bg-transparent px-1 text-xl font-semibold text-ink-strong placeholder-ink-muted"
            />

            <input
              type="text"
              value={noteTags}
              onChange={(e) => setNoteTags(e.target.value)}
              placeholder="Add tags, separated by commas"
              aria-label="Note tags"
              className="-mx-1 w-full rounded bg-transparent px-1 text-xs text-ink-secondary placeholder-ink-muted"
            />

            <textarea
              rows={10}
              value={noteContent}
              onChange={(e) => setNoteContent(e.target.value)}
              placeholder="Write anything your assistant should remember. Only you and your assistant can see it."
              aria-label="Note content"
              data-testid="note-content-input"
              className="w-full resize-y rounded-md border border-line/[0.14] bg-transparent p-3 leading-6 text-ink-strong placeholder-ink-muted"
            />

            {/* Parsed [[wikilinks]] chips */}
            {wikilinks.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5">
                {wikilinks.map((wl) => (
                  <button
                    key={wl}
                    type="button"
                    onClick={() => onSelectEntity(wl)}
                    className="chip"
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
                className="border-t pt-3"
              >
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-ink-strong">
                    Compared with the wiki
                  </span>
                </div>
                <p className="mt-1 text-ink-primary">
                  {compareResult.divergence_summary}
                </p>

                {compareResult.matching_firm_claims.length > 0 && (
                  <div className="mt-2 divide-y divide-line/[0.06] border-y">
                    {compareResult.matching_firm_claims.map((c) => (
                      <div
                        key={c.claim_id}
                        className="flex items-center min-h-8 justify-between gap-4"
                      >
                        <span className="text-ink-secondary">{humanize(c.predicate)}</span>
                        <span className="text-ink-strong">{c.object_value}</span>
                        <span className="tag tag-ok">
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
