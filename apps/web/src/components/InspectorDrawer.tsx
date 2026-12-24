import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  Edit3,
  GitBranch,
  Hash,
  Lock,
  ShieldAlert,
  X,
} from "lucide-react";
import { api, ApiError, isPendingApproval, versionsApi } from "../api/client";
import { HistoryPanel } from "./HistoryPanel";
import type {
  EntitySummaryDTO,
  AuthContextState,
  ClaimDTO,
  ConflictSetDTO,
  EntityDetailDTO,
  ImpactResponseDTO,
  PrincipalMeDTO,
  TemporalSnapshot,
} from "../types/api";
import {
  formatShortDate,
  pluralize,
} from "../utils/platform";
import { canSuggest } from "../utils/access";
import { TONE_CLASS, formatAmount, formatPeriod, humanize, humanizeInline, statusLabel, statusTone } from "../utils/labels";

export type DrawerTab = "facts" | "history";

interface InspectorDrawerProps {
  initialTab?: DrawerTab;
  entityIdOrKey: string | null;
  auth: AuthContextState;
  me: PrincipalMeDTO | null;
  snapshot: TemporalSnapshot;
  dataEpoch: number;
  /** Pages this person can read, to show names instead of ids. */
  entities: EntitySummaryDTO[];
  onClose: () => void;
  onSelectEntity: (idOrKey: string) => void;
  onSelectTopic: (slug: string) => void;
  onMutated: () => void;
}

export function InspectorDrawer({
  initialTab = "facts",
  entityIdOrKey,
  auth,
  me,
  snapshot,
  dataEpoch,
  entities,
  onClose,
  onSelectEntity,
  onSelectTopic,
  onMutated,
}: InspectorDrawerProps) {
  const [tab, setTab] = useState<DrawerTab>(initialTab);
  const [detail, setDetail] = useState<EntityDetailDTO | null>(null);
  const [impact, setImpact] = useState<ImpactResponseDTO | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Conflict resolution state
  const [selectedWinClaim, setSelectedWinClaim] = useState<
    Record<string, string>
  >({});
  const [rationaleMap, setRationaleMap] = useState<Record<string, string>>({});
  const [resolvingId, setResolvingId] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState<{
    type: "ok" | "err";
    text: string;
  } | null>(null);

  // Inline claim edit / proposal state
  const [editingClaimId, setEditingClaimId] = useState<string | null>(null);
  const [editValue, setEditValue] = useState("");
  const [editRationale, setEditRationale] = useState("");
  const [proposingConflictId, setProposingConflictId] = useState<string | null>(
    null,
  );
  const [proposalValue, setProposalValue] = useState("");

  useEffect(() => {
    if (!entityIdOrKey) {
      setDetail(null);
      setImpact(null);
      setError(null);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setError(null);
    setEditingClaimId(null);
    setProposingConflictId(null);

    api
      .getEntityDetail(auth, entityIdOrKey, {
        as_of: snapshot.asOf,
        recorded_as_of: snapshot.recordedAsOf,
      })
      .then((res) => {
        if (cancelled) return;
        setDetail(res);
        // Pre-select first claim for each open conflict
        const defaults: Record<string, string> = {};
        for (const c of res.conflicts || []) {
          if (c.claims && c.claims.length > 0) {
            defaults[c.conflict_set_id] = c.claims[0].claim_id;
          } else if (c.claim_ids && c.claim_ids.length > 0) {
            defaults[c.conflict_set_id] = c.claim_ids[0];
          }
        }
        setSelectedWinClaim(defaults);

        // Load reverse impact blast radius for this entity
        api
          .getImpact(auth, res.entity.entity_id, {
            max_depth: 4,
            as_of: snapshot.asOf,
            recorded_as_of: snapshot.recordedAsOf,
          })
          .then((imp) => {
            if (!cancelled) setImpact(imp);
          })
          .catch(() => {
            if (!cancelled) setImpact(null);
          });
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 404) {
          setError("There is no page here, or you do not have access to it.");
        } else {
          setError(err instanceof Error ? err.message : "Could not load this page.");
        }
        setDetail(null);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [entityIdOrKey, auth, snapshot, dataEpoch]);

  if (!entityIdOrKey) return null;

  const maySuggest = canSuggest(me, detail?.entity.read_acl_groups);
  const isSteward = Boolean(
    me?.roles?.includes("fund_steward") ||
      me?.roles?.includes("compliance_reviewer") ||
      me?.groups?.includes("fund-stewards") ||
      me?.groups?.includes("compliance-oversight"),
  );

  const handleResolveConflict = async (conflict: ConflictSetDTO) => {
    const winId = selectedWinClaim[conflict.conflict_set_id];
    const rationale =
      (rationaleMap[conflict.conflict_set_id] || "").trim() ||
      "Steward reconciled competing sources against authoritative evidence.";
    setResolvingId(conflict.conflict_set_id);
    setActionMsg(null);
    try {
      await api.resolveConflict(auth, conflict.conflict_set_id, {
        winning_claim_id: winId,
        rationale,
        expected_data_epoch: dataEpoch,
      });
      setActionMsg({ type: "ok", text: "Decided. The chosen value is now the approved one." });
      onMutated();
    } catch (err: unknown) {
      const msg =
        err instanceof ApiError
          ? `${err.status} ${err.code}: ${err.message}`
          : "Resolution failed.";
      setActionMsg({ type: "err", text: msg });
    } finally {
      setResolvingId(null);
    }
  };

  const handleProposeCorrection = async (conflict: ConflictSetDTO) => {
    if (!detail || !proposalValue.trim()) return;
    setActionMsg(null);
    try {
      await api.createClaim(auth, {
        subject_canonical_key: detail.entity.canonical_key,
        predicate: conflict.predicate,
        object_value: proposalValue.trim(),
        context_purpose: conflict.context_purpose || "general",
        scope_type: "firm",
        scope_id: "firm",
        channel: "fact",
        epistemic_status: "unverified_observation",
        source_system: "web-ui-proposal",
        // Read by the same people as the page it is about
        wall_side: detail.entity.wall_side,
        read_acl_groups: detail.entity.read_acl_groups,
      });
      setProposingConflictId(null);
      setProposalValue("");
      setActionMsg({
        type: "ok",
        text: "Sent to the stewards for review.",
      });
      onMutated();
    } catch (err: unknown) {
      if (isPendingApproval(err)) {
        setEditingClaimId(null);
        setProposingConflictId(null);
        setActionMsg({ type: "ok", text: err.message });
        onMutated();
        return;
      }
      setActionMsg({
        type: "err",
        text: err instanceof Error ? err.message : "Proposal failed.",
      });
    }
  };

  const handleSaveClaimEdit = async (claim: ClaimDTO) => {
    if (!editValue.trim()) return;
    setActionMsg(null);
    try {
      if (!isSteward) {
        const label = humanizeInline(claim.predicate);
        const change = await versionsApi.proposeClaimUpdate(auth, {
          claim_id: claim.claim_id,
          object_value: editValue.trim(),
          rationale: editRationale.trim(),
          title: `Change ${label} on ${detail?.entity.display_name ?? "this page"} to ${editValue.trim()}`.slice(0, 160),
        });
        setEditingClaimId(null);
        setActionMsg({
          type: "ok",
          text: change.status === "merged" ? "Saved. The earlier value is kept in the history." : "Sent to a steward for review. The page changes once they approve it. You can follow it in your Inbox.",
        });
        onMutated();
        return;
      }
      await api.patchClaim(auth, claim.claim_id, {
        object_value: editValue.trim(),
        rationale: editRationale.trim() || "Steward inline bitemporal update",
        force_supersede: true,
        expected_data_epoch: dataEpoch,
      });
      setEditingClaimId(null);
      setEditValue("");
      setEditRationale("");
      setActionMsg({ type: "ok", text: "Saved. The earlier value is kept in the history." });
      onMutated();
    } catch (err: unknown) {
      if (isPendingApproval(err)) {
        setEditingClaimId(null);
        setProposingConflictId(null);
        setActionMsg({ type: "ok", text: err.message });
        onMutated();
        return;
      }
      setActionMsg({
        type: "err",
        text: err instanceof Error ? err.message : "Update failed.",
      });
    }
  };

  const renderProvenance = (claim: ClaimDTO) => {
    if (claim.evidence_redacted) {
      return (
        <div
          data-testid="redacted-evidence-stub"
          className="mt-1.5 flex items-center justify-between gap-2 rounded border border-line/[0.1] bg-obsidian-canvas px-2 py-1 text-xs text-ink-secondary"
        >
          <span className="flex items-center gap-1.5 font-medium text-ink-primary">
            <Lock className="h-3 w-3 shrink-0 text-ink-muted" />
            <span>
              {claim.evidence_redaction_label || "Restricted — Request Access"}
            </span>
          </span>
          {claim.evidence_request_group && (
            <span className="shrink-0 text-xs text-ink-muted">
              {claim.evidence_request_group}
            </span>
          )}
        </div>
      );
    }

    if (!claim.provenance?.evidence_uri && !claim.provenance?.excerpt) {
      return null;
    }

    return (
      <div className="mt-1.5 rounded border border-line/[0.06] bg-obsidian-canvas px-2 py-1 text-xs">
        {claim.provenance.excerpt && (
          <div className="mt-0.5 line-clamp-2 text-ink-secondary">
            {claim.provenance.excerpt}
          </div>
        )}
        {claim.provenance.evidence_uri && (
          <details className="mt-0.5">
            <summary className="cursor-pointer text-ink-muted hover:text-ink-strong">Where this came from</summary>
            <p className="mt-0.5 break-all text-ink-secondary">
              {claim.provenance.evidence_uri}
              {claim.provenance.span_locator ? ` · ${claim.provenance.span_locator}` : ""}
            </p>
          </details>
        )}
      </div>
    );
  };

  // Resolve competing ClaimDTOs for each conflict set
  const resolveConflictClaims = (conflict: ConflictSetDTO): ClaimDTO[] => {
    if (conflict.claims && conflict.claims.length > 0) return conflict.claims;
    if (!detail) return [];
    const byId = new Map(
      [...detail.facts, ...detail.directives].map((c) => [c.claim_id, c]),
    );
    return (conflict.claim_ids || [])
      .map((id) => byId.get(id))
      .filter((c): c is ClaimDTO => Boolean(c));
  };

  return (
    <aside
      aria-label="Edit and history"
      data-testid="inspector-drawer"
      className="flex w-[420px] shrink-0 flex-col border-l border-line/[0.08] bg-obsidian-surface xl:w-[460px]"
    >
      {/* Inspector Header */}
      <div className="flex items-start justify-between gap-2 border-b border-line/[0.08] px-4 py-3">
        <div className="min-w-0">
          {detail ? (
            <>
              <h2 className="truncate text-sm font-semibold text-ink-strong">{detail.entity.display_name}</h2>
              {detail.entity.wall_side === "private_side" && (
                <span className="tag tag-warn mt-1">
                  <Lock className="h-3 w-3" aria-hidden="true" /> Private side: inside information
                </span>
              )}
            </>
          ) : (
            <div className="text-sm font-medium text-ink-secondary">
              {loading ? "Loading…" : "Edit & history"}
            </div>
          )}
        </div>

        <button
          type="button"
          aria-label="Close"
          data-testid="inspector-close"
          onClick={onClose}
          className="rounded p-1 text-ink-muted hover:bg-line/[0.06] hover:text-ink-strong"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div role="tablist" aria-label="Edit and history" className="flex gap-4 border-b border-line/[0.1] px-4">
        {(["facts", "history"] as const).map((t) => (
          <button
            key={t}
            type="button"
            role="tab"
            id={`drawer-tab-${t}`}
            aria-selected={tab === t}
            aria-controls="drawer-panel"
            data-testid={`drawer-tab-${t}`}
            onClick={() => setTab(t)}
            className={`-mb-px border-b-2 py-2 text-[13px] font-medium ${
              tab === t ? "border-accent text-accent" : "border-transparent text-ink-secondary hover:text-ink-strong"
            }`}
          >
            {t === "facts" ? "Facts" : "History"}
          </button>
        ))}
      </div>

      {/* Body */}
      <div
        role="tabpanel"
        id="drawer-panel"
        aria-labelledby={`drawer-tab-${tab}`}
        tabIndex={0}
        className="flex-1 space-y-4 overflow-y-auto p-4 text-[13px]"
      >
        {actionMsg && (
          <div
            role="status"
            ref={(el) => el?.scrollIntoView({ block: "nearest" })}
            data-testid="inspector-action-status"
            className={`rounded-md border px-3 py-2 text-xs ${
              actionMsg.type === "ok"
                ? "border-diag-approved/30 bg-tint-approved text-diag-approved"
                : "border-diag-conflict/40 bg-tint-conflict text-diag-conflict-soft"
            }`}
          >
            {actionMsg.text}
          </div>
        )}

        {error && (
          <div className="rounded-md border border-line/[0.08] bg-obsidian-elevated px-3 py-4 text-center text-ink-secondary">
            {error}
          </div>
        )}

        {loading && !detail && (
          <div className="space-y-3">
            <div className="h-16 animate-pulse rounded-lg bg-obsidian-elevated" />
            <div className="h-28 animate-pulse rounded-lg bg-obsidian-elevated" />
          </div>
        )}

        {detail && tab === "facts" && (
          <>
            {/* Open N-Way Conflicts — surfaced first */}
            {detail.conflicts.filter((c) => c.status === "open").map((conflict) => {
              const claims = resolveConflictClaims(conflict);
              const blastSkills =
                conflict.affected_skills || detail.skill_bindings || [];
              const impactLayers = impact?.layers;

              return (
                <section
                  key={conflict.conflict_set_id}
                  data-testid={`conflict-card-${conflict.conflict_set_id}`}
                  aria-label="Sources disagree"
                  className="rounded-lg border border-diag-conflict/35 bg-obsidian-elevated p-3"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 font-medium text-diag-conflict-soft">
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                      <span>
                        {claims.length} sources disagree: {humanizeInline(conflict.predicate)}
                      </span>
                    </div>
                    <span className="rounded border border-line/[0.08] bg-obsidian-surface px-1.5 py-0.5 text-xs text-ink-secondary">
                      {humanize(conflict.context_purpose)}
                    </span>
                  </div>

                  {/* Competing sources side-by-side */}
                  <div className="mt-2.5 space-y-2">
                    {claims.map((claim) => {
                      const picked =
                        selectedWinClaim[conflict.conflict_set_id] ===
                        claim.claim_id;
                      const isApproved =
                        claim.epistemic_status === "approved_fact";

                      return (
                        <div
                          key={claim.claim_id}
                          data-testid={`conflict-claim-${claim.claim_id}`}
                          className={`rounded-md border p-2.5 transition-colors ${
                            picked && isSteward
                              ? "border-line/[0.3] bg-obsidian-surface"
                              : "border-line/[0.08] bg-obsidian-surface/70"
                          }`}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <label className="flex cursor-pointer items-center gap-2">
                              {isSteward && (
                                <input
                                  type="radio"
                                  name={`win-${conflict.conflict_set_id}`}
                                  checked={picked}
                                  onChange={() =>
                                    setSelectedWinClaim((prev) => ({
                                      ...prev,
                                      [conflict.conflict_set_id]: claim.claim_id,
                                    }))
                                  }
                                  className="accent-ink-strong"
                                />
                              )}
                              <span className="text-sm font-semibold tabular-nums text-ink-strong">
                                {claim.object_value}
                              </span>
                            </label>
                            <span
                              className={`shrink-0 rounded px-1.5 py-0.5 text-xs ${
                                isApproved
                                  ? "bg-tint-approved text-diag-approved"
                                  : "bg-tint-conflict text-diag-conflict-soft"
                              }`}
                            >
                              {statusLabel(claim.epistemic_status)}
                            </span>
                          </div>

                          <div className="mt-1 flex items-center justify-between text-xs text-ink-muted">
                            <span>{humanize(claim.provenance?.source_system ?? "")}</span>
                            <span className="tabular-nums">
                              {formatPeriod(claim.valid_from, claim.valid_to)}
                            </span>
                          </div>

                          {renderProvenance(claim)}
                        </div>
                      );
                    })}
                  </div>

                  {/* Skill Bindings & Blast Radius Preview */}
                  <div
                    data-testid="blast-radius-panel"
                    className="mt-2.5 rounded-md border border-line/[0.08] bg-obsidian-canvas p-2.5"
                  >
                    <div className="flex items-center justify-between text-xs font-medium text-diag-downstream-soft">
                      <span className="flex items-center gap-1">
                        <ShieldAlert className="h-3 w-3" />
                        What relies on this
                      </span>
                      <span className="tabular-nums text-ink-secondary">
                        {pluralize(blastSkills.length, "skill")}
                        {impact ? ` · ${impact.total_affected} affected` : ""}
                      </span>
                    </div>

                    {blastSkills.length > 0 && (
                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                        {blastSkills.map((b) => (
                          <button
                            key={b.binding_id}
                            type="button"
                            onClick={() => onSelectEntity(b.skill_entity_id)}
                            className="rounded border border-line/[0.08] bg-obsidian-elevated px-1.5 py-0.5 text-xs text-ink-primary hover:border-line/[0.2]"
                          >
                            {b.skill_name || b.skill_canonical_key || b.skill_entity_id}
                          </button>
                        ))}
                      </div>
                    )}

                    {impactLayers && (
                      <div className="mt-1.5 flex flex-wrap gap-3 text-xs tabular-nums text-ink-muted">
                        <span>{pluralize(impactLayers.funds.length, "fund")}</span>
                        <span>{pluralize(impactLayers.positions.length, "position")}</span>
                        <span>{pluralize(impactLayers.clients_opportunities.length, "client or deal", "clients and deals")}</span>
                        <span>{pluralize(impactLayers.skills_apps.length, "skill or system", "skills and systems")}</span>
                      </div>
                    )}
                  </div>

                  {/* Resolution / Proposal Controls */}
                  {!maySuggest ? null : isSteward ? (
                    <div className="mt-2.5 space-y-2">
                      <input
                        type="text"
                        value={rationaleMap[conflict.conflict_set_id] || ""}
                        onChange={(e) =>
                          setRationaleMap((prev) => ({
                            ...prev,
                            [conflict.conflict_set_id]: e.target.value,
                          }))
                        }
                        placeholder="Why is this the right one?"
                        aria-label="Reason for your decision"
                        data-testid="resolve-rationale-input"
                        className="w-full rounded border border-line/[0.12] bg-obsidian-canvas px-2.5 py-1.5 text-xs text-ink-strong placeholder-ink-muted"
                      />
                      <button
                        type="button"
                        data-testid="resolve-conflict-btn"
                        disabled={resolvingId === conflict.conflict_set_id}
                        onClick={() => handleResolveConflict(conflict)}
                        className="flex w-full items-center justify-center gap-1.5 rounded-md bg-accent py-1.5 text-xs font-medium text-accent-ink hover:bg-accent-hover disabled:opacity-50"
                      >
                        <Check className="h-3.5 w-3.5" />
                        <span>
                          {resolvingId === conflict.conflict_set_id
                            ? "Saving…"
                            : "Use the selected value"}
                        </span>
                      </button>
                    </div>
                  ) : (
                    <div className="mt-2.5">
                      {proposingConflictId === conflict.conflict_set_id ? (
                        <div className="flex gap-1.5">
                          <input
                            type="text"
                            value={proposalValue}
                            onChange={(e) => setProposalValue(e.target.value)}
                            placeholder="The correct value"
                            aria-label="Correct value"
                            className="flex-1 rounded border border-line/[0.12] bg-obsidian-canvas px-2 py-1 text-xs text-ink-strong placeholder-ink-muted"
                          />
                          <button
                            type="button"
                            onClick={() => handleProposeCorrection(conflict)}
                            className="rounded bg-accent px-2.5 py-1 text-xs font-medium text-accent-ink"
                          >
                            Send
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          data-testid="propose-correction-btn"
                          onClick={() =>
                            setProposingConflictId(conflict.conflict_set_id)
                          }
                          className="w-full rounded-md border border-line/[0.12] bg-obsidian-surface py-1.5 text-xs font-medium text-ink-primary hover:border-line/[0.24]"
                        >
                          Suggest a correction
                        </button>
                      )}
                    </div>
                  )}
                </section>
              );
            })}

            {/* Identity: Description, Aliases, Crosswalk Identifiers, Lineage */}
            <section className="space-y-2.5 border-b border-line/[0.08] pb-3.5">
              {detail.entity.description && (
                <p className="leading-relaxed text-ink-secondary">
                  {detail.entity.description}
                </p>
              )}

              {detail.entity.aliases.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {detail.entity.aliases.map((alias) => (
                    <span
                      key={alias}
                      className="rounded border border-line/[0.08] bg-obsidian-elevated px-1.5 py-0.5 text-xs text-ink-secondary"
                    >
                      {alias}
                    </span>
                  ))}
                </div>
              )}

              {detail.identifiers.length > 0 && (
                <div>
                  <h3 className="mb-1.5 text-xs font-medium text-ink-secondary">
                    Reference codes
                  </h3>
                  <div className="space-y-1">
                    {detail.identifiers.map((id, i) => (
                      <div
                        key={id.identifier_id || `${id.scheme}-${id.identifier_value}-${i}`}
                        className="flex items-center justify-between rounded bg-obsidian-canvas px-2 py-1 text-xs"
                      >
                        <span className="text-ink-muted">
                          {humanize(id.scheme)}
                        </span>
                        <span className="tabular-nums text-ink-strong">
                          {id.identifier_value}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {detail.lineage.length > 0 && (
                <div>
                  <h3 className="mb-1.5 flex items-center gap-1 text-xs font-medium text-ink-secondary">
                    <GitBranch className="h-3 w-3" />
                    Name and structure changes
                  </h3>
                  <div className="space-y-1.5">
                    {detail.lineage.map((ev) => (
                      <div
                        key={ev.event_id}
                        className="rounded border border-line/[0.08] bg-obsidian-canvas p-2"
                      >
                        <div className="flex items-center justify-between text-xs">
                          <span className="text-diag-upstream">
                            {humanize(ev.event_type)}
                          </span>
                          <span className="tabular-nums text-ink-muted">
                            {formatShortDate(ev.effective_date)}
                          </span>
                        </div>
                        <div className="mt-0.5 text-ink-secondary">{ev.summary}</div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </section>

            {/* Channel 1: Facts */}
            <section
              data-testid="inspector-facts"
              className="space-y-2 border-b border-line/[0.08] pb-3.5"
            >
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-ink-secondary">
                  Facts
                </h3>
                <span className="text-xs tabular-nums text-ink-muted">
                  {detail.facts.length}
                </span>
              </div>

              {!isSteward && maySuggest && detail.facts.length > 0 && (
                <p className="text-xs text-ink-secondary">Spotted something wrong? Use the pencil to suggest a change. A steward checks it first.</p>
              )}

              {detail.facts.length === 0 ? (
                <div className="text-ink-muted">No facts recorded yet.</div>
              ) : (
                <div className="space-y-2">
                  {detail.facts.map((claim) => {
                    const isEditing = editingClaimId === claim.claim_id;
                    const tone = statusTone(claim.epistemic_status);

                    return (
                      <div
                        key={claim.claim_id}
                        data-testid={`fact-claim-${claim.claim_id}`}
                        className="rounded-md border border-line/[0.08] bg-obsidian-elevated/60 p-2.5"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <span className="text-xs text-ink-secondary">
                            {humanize(claim.predicate)}
                            {claim.context_purpose !== "general" && !claim.context_purpose.startsWith("proposed:")
                              ? ` · for ${humanizeInline(claim.context_purpose)}`
                              : ""}
                          </span>
                          <div className="flex items-center gap-1.5">
                            <span className={TONE_CLASS[tone]}>
                              {statusLabel(claim.epistemic_status)}
                            </span>
                            {!isEditing && maySuggest && !claim.object_entity_id && (
                              <button
                                type="button"
                                aria-label={`${isSteward ? "Edit" : "Suggest a change to"} ${humanizeInline(claim.predicate)}`}
                                data-testid={`fact-edit-${claim.claim_id}`}
                                onClick={() => {
                                  setEditingClaimId(claim.claim_id);
                                  setEditValue(claim.object_value);
                                  setEditRationale("");
                                }}
                                className="inline-flex min-h-6 min-w-6 items-center justify-center rounded text-ink-muted hover:bg-line/[0.06] hover:text-ink-strong"
                              >
                                <Edit3 className="h-3 w-3" />
                              </button>
                            )}
                          </div>
                        </div>

                        {isEditing ? (
                          <div className="mt-1.5 space-y-1.5">
                            <label htmlFor="fact-new-value" className="block text-xs text-ink-secondary">New value</label>
                            <input
                              id="fact-new-value"
                              type="text"
                              value={editValue}
                              onChange={(e) => setEditValue(e.target.value)}
                              className="w-full rounded border border-line/[0.16] bg-obsidian-canvas px-2 py-1 text-xs text-ink-strong"
                            />
                            <label htmlFor="fact-reason" className="block text-xs text-ink-secondary">Reason for the change</label>
                            <input
                              id="fact-reason"
                              type="text"
                              value={editRationale}
                              onChange={(e) => setEditRationale(e.target.value)}
                              placeholder={isSteward ? "Optional" : "Needed, so the steward can decide"}
                              className="w-full rounded border border-line/[0.12] bg-obsidian-canvas px-2 py-1 text-xs text-ink-strong placeholder-ink-muted"
                            />
                            <div className="flex justify-end gap-1.5">
                              <button
                                type="button"
                                onClick={() => setEditingClaimId(null)}
                                className="px-2 py-0.5 text-xs text-ink-secondary"
                              >
                                Cancel
                              </button>
                              <button
                                type="button"
                                disabled={!editValue.trim() || editValue.trim() === claim.object_value.trim() || (!isSteward && !editRationale.trim())}
                                onClick={() => handleSaveClaimEdit(claim)}
                                className="btn btn-primary btn-sm"
                              >
                                {isSteward ? "Save" : "Send for review"}
                              </button>
                            </div>
                          </div>
                        ) : (
                          <div className="mt-1 flex flex-wrap items-baseline gap-2 text-[13px] font-medium tabular-nums text-ink-strong">
                            <span>
                              {claim.object_entity_id ? entities.find((e) => e.entity_id === claim.object_entity_id)?.display_name ?? claim.object_value : formatAmount(claim.object_value, claim.facets?.unit)}
                            </span>
                            {claim.object_entity_id &&
                              claim.facets?.numeric_value != null && (
                                <span className="rounded bg-obsidian-canvas px-1.5 py-0.5 text-xs font-normal text-ink-secondary">
                                  {formatAmount(String(claim.facets.numeric_value), claim.facets.unit)}
                                </span>
                              )}
                          </div>
                        )}

                        {/* Plane 3 facets + Bitemporal window */}
                        <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs text-ink-muted">
                          {claim.facets?.fiscal_period && <span>{claim.facets.fiscal_period}</span>}
                          {claim.facets?.actual_stage && <span>{humanize(claim.facets.actual_stage)}</span>}
                          <span className="ml-auto tabular-nums">
                            {formatPeriod(claim.valid_from, claim.valid_to)}
                          </span>
                        </div>

                        {renderProvenance(claim)}
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            {/* Channel 2: Directives */}
            {detail.directives.length > 0 && (
              <section
                data-testid="inspector-directives"
                className="space-y-2 border-b border-line/[0.08] pb-3.5"
              >
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-medium text-ink-secondary">
                    Rules for assistants
                  </h3>
                  <span className="text-xs tabular-nums text-ink-muted">
                    {detail.directives.length}
                  </span>
                </div>
                <div className="space-y-1.5">
                  {detail.directives.map((d) => (
                    <div
                      key={d.claim_id}
                      className="rounded-md border border-line/[0.08] bg-obsidian-canvas p-2.5"
                    >
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <span className="text-ink-secondary">
                          {humanize(d.predicate)}
                        </span>
                        {d.is_mandatory && (
                          <span className="rounded bg-obsidian-elevated px-1.5 py-0.5 text-diag-upstream">
                            Mandatory
                          </span>
                        )}
                      </div>
                      <p className="mt-1 text-ink-primary">{d.object_value}</p>
                    </div>
                  ))}
                </div>
              </section>
            )}

            {/* Topics & Reverse Navigation */}
            {detail.topics.length > 0 && (
              <section className="space-y-1.5 border-b border-line/[0.08] pb-3.5">
                <h3 className="text-xs font-medium text-ink-secondary">
                  Topics
                </h3>
                <div className="flex flex-wrap gap-1.5">
                  {detail.topics.map((t) => (
                    <button
                      key={t.topic_id}
                      type="button"
                      onClick={() => onSelectTopic(t.slug)}
                      className="inline-flex items-center gap-1 rounded border border-line/[0.08] bg-obsidian-elevated px-2 py-0.5 text-xs text-ink-primary hover:border-line/[0.2]"
                    >
                      <Hash className="h-3 w-3 text-diag-upstream" />
                      {t.pref_label}
                    </button>
                  ))}
                </div>
              </section>
            )}

            {/* Coverages & Positions */}
            {(detail.coverages.length > 0 || detail.positions.length > 0) && (
              <section className="space-y-2 border-b border-line/[0.08] pb-3.5">
                {detail.coverages.length > 0 && (
                  <div>
                    <h3 className="mb-1 text-xs font-medium text-ink-secondary">
                      Coverage
                    </h3>
                    <div className="space-y-1">
                      {detail.coverages.map((cov) => (
                        <div
                          key={cov.coverage_id}
                          className="flex items-center justify-between rounded bg-obsidian-canvas px-2 py-1 text-xs"
                        >
                          <span className="text-ink-secondary">
                            {humanize(cov.coverage_role)}
                          </span>
                          <span className="text-ink-strong">
                            {humanize(cov.coverage_status)}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {detail.positions.length > 0 && (
                  <div>
                    <h3 className="mb-1 text-xs font-medium text-ink-secondary">
                      Positions
                    </h3>
                    <div className="space-y-1">
                      {detail.positions.map((pos) => (
                        <div
                          key={pos.position_id}
                          className="flex items-center justify-between rounded bg-obsidian-canvas px-2 py-1 text-xs tabular-nums"
                        >
                          <span className="text-ink-secondary">
                            {humanize(pos.position_type)}
                          </span>
                          <span className="text-ink-strong">
                            {pos.market_value != null
                              ? `${pos.currency || "USD"} ${pos.market_value.toLocaleString()}`
                              : pos.weight_bps != null
                                ? `${pos.weight_bps} bps`
                                : "—"}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </section>
            )}

          </>
        )}

        {/* Version history (git-graph style, ADR-007) */}
        {detail && tab === "history" && (
          <HistoryPanel entityId={detail.entity.entity_id} auth={auth} dataEpoch={dataEpoch} onMutated={onMutated} />
        )}
      </div>
    </aside>
  );
}
