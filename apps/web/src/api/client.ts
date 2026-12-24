import { nameTypes } from "../utils/labels";
import type {
  ViewerDTO,
  ViewerTargetDTO,
  WikiSectionDTO,
  AccessTokenDTO,
  AgentDTO,
  AgentFindingDTO,
  AgentLogDTO,
  CreatedAccessTokenDTO,
  LayersMeDTO,
  PromotionRequestDTO,
  PromotionResponseDTO,
  WallSideName,
  WikiPageDTO,
  ApiErrorBody,
  AuthContextState,
  ChangeSetDTO,
  ProposalDecision,
  ProposalDTO,
  ProposalSummaryDTO,
  ClaimDTO,
  CompareMemoryResponseDTO,
  ConflictSetDTO,
  CurationInboxDTO,
  SuggestionAction,
  SuggestionActionResultDTO,
  DiffDTO,
  EntitiesResponseDTO,
  EntityDetailDTO,
  EntityDTO,
  GraphDirection,
  GraphLens,
  GraphResponseDTO,
  GuideDTO,
  SentChangeDTO,
  HealthDTO,
  NewAgentKeyDTO,
  HistoryDTO,
  ImpactResponseDTO,
  MemoryDTO,
  MemoryNotesResponseDTO,
  PersonaDTO,
  NewPageOptionsDTO,
  PrincipalMeDTO,
  SearchResponseDTO,
  HierarchiesDTO,
  TopicDTO,
  ToolsDTO,
  TopicsResponseDTO,
  UsageDTO,
  WatchlistResponseDTO,
} from "../types/api";

/** URL prefix for sub-path deployments (e.g. "/ecl"); empty string at the site root. */
export const API_ROOT = import.meta.env.BASE_URL.replace(/\/$/, "");

/** Prefix an absolute server path (/api/v1/..., /healthz) with API_ROOT. */
export function apiUrl(path: string, root: string = API_ROOT): string {
  return path.startsWith("/") ? `${root}${path}` : path;
}

/**
 * Mock-identity headers (X-Mock-*) are only sent in dev builds or once the
 * personas endpoint has proven the server is in mock mode.
 */
let mockMode = false;
export function setMockMode(enabled: boolean): void {
  mockMode = enabled;
}
export function shouldSendMockHeaders(): boolean {
  return Boolean(import.meta.env.DEV) || mockMode;
}

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

function buildHeaders(
  auth: AuthContextState,
  extra?: Record<string, string>,
  forceMock = false,
): HeadersInit {
  const headers: Record<string, string> = {
    ...(forceMock || shouldSendMockHeaders()
      ? {
          "X-Mock-User": auth.userId,
          "X-Mock-Actor-Mode": auth.actorMode,
          "X-Mock-Channel-Mode": auth.channelMode,
          "X-Mock-Groups-Overage": auth.groupsOverage ? "true" : "false",
        }
      : {}),
    ...extra,
  };
  return headers;
}

function buildQuery(
  params: Record<string, string | number | boolean | undefined | null>,
): string {
  const search = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") {
      search.set(k, String(v));
    }
  }
  const qs = search.toString();
  return qs ? `?${qs}` : "";
}

async function requestJson<T>(
  path: string,
  auth: AuthContextState,
  init?: RequestInit & { extraHeaders?: Record<string, string>; forceMock?: boolean },
): Promise<T> {
  const isFormData = init?.body instanceof FormData;
  const headers = buildHeaders(auth, {
    ...(isFormData ? {} : { "Content-Type": "application/json" }),
    ...(init?.extraHeaders || {}),
  }, init?.forceMock);

  const response = await fetch(apiUrl(path), {
    ...init,
    headers,
  });

  if (!response.ok) {
    let code = "http_error";
    let message = `HTTP ${response.status}`;
    try {
      const body = (await response.json()) as ApiErrorBody;
      code = body.error?.code || code;
      message = body.error?.message || body.detail || message;
    } catch {
      // Ignore non-JSON error body
    }
    throw new ApiError(response.status, code, message);
  }

  const body = (await response.json()) as T;
  if (response.status === 202) {
    const pending = (body as { pending_approval?: { message?: string; change_id?: string } }).pending_approval;
    if (pending) {
      // The write was filed as a proposed change set that needs approval (ADR-007).
      throw new ApiError(202, "pending_approval", pending.message || `Sent for approval as ${pending.change_id}`);
    }
  }
  return body;
}

export function isPendingApproval(err: unknown): err is ApiError {
  return err instanceof ApiError && err.code === "pending_approval";
}

async function requestText(path: string, auth: AuthContextState): Promise<string> {
  const response = await fetch(apiUrl(path), {
    headers: buildHeaders(auth, { Accept: "text/markdown" }),
  });
  if (!response.ok) {
    let code = "http_error";
    let message = `HTTP ${response.status}`;
    try {
      const body = (await response.json()) as ApiErrorBody;
      code = body.error?.code || code;
      message = body.error?.message || body.detail || message;
    } catch {
      // Ignore non-JSON error body
    }
    throw new ApiError(response.status, code, message);
  }
  return response.text();
}

export const api = {
  getLayersMe(auth: AuthContextState): Promise<LayersMeDTO> {
    return requestJson<LayersMeDTO>("/api/v1/layers/me", auth);
  },

  getLayersClaudeMd(auth: AuthContextState): Promise<string> {
    return requestText("/api/v1/layers/me/claude.md", auth);
  },

  createPromotion(
    auth: AuthContextState,
    payload: PromotionRequestDTO,
  ): Promise<PromotionResponseDTO> {
    return requestJson<PromotionResponseDTO>("/api/v1/promotions", auth, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  listTokens(auth: AuthContextState): Promise<AccessTokenDTO[]> {
    return requestJson<AccessTokenDTO[]>("/api/v1/tokens", auth);
  },

  createToken(
    auth: AuthContextState,
    payload: { name: string; expires_in_days?: number },
  ): Promise<CreatedAccessTokenDTO> {
    return requestJson<CreatedAccessTokenDTO>("/api/v1/tokens", auth, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  async revokeToken(auth: AuthContextState, tokenId: string): Promise<void> {
    const response = await fetch(apiUrl(`/api/v1/tokens/${encodeURIComponent(tokenId)}`), {
      method: "DELETE",
      headers: buildHeaders(auth, {}),
    });
    if (!response.ok) {
      let code = "http_error";
      let message = `HTTP ${response.status}`;
      try {
        const body = (await response.json()) as ApiErrorBody;
        code = body.error?.code || code;
        message = body.error?.message || body.detail || message;
      } catch {
        // Ignore non-JSON error body
      }
      throw new ApiError(response.status, code, message);
    }
  },

  getHealth(auth: AuthContextState): Promise<HealthDTO> {
    return requestJson<HealthDTO>("/healthz", auth);
  },

  getMe(auth: AuthContextState): Promise<PrincipalMeDTO> {
    return requestJson<PrincipalMeDTO>("/api/v1/me", auth);
  },

  async getPersonas(auth: AuthContextState): Promise<{ personas: PersonaDTO[] }> {
    // Probe with mock headers: success means the server is in mock mode.
    const res = await requestJson<{ personas: PersonaDTO[] }>("/api/v1/personas", auth, {
      forceMock: true,
    });
    setMockMode(true);
    return res;
  },

  getEntities(
    auth: AuthContextState,
    params: {
      entity_type?: string;
      topic?: string;
      domain_nature?: string;
      modality?: string;
      epistemic_temporal?: string;
      ingestion_channel?: string;
      q?: string;
      as_of?: string;
      recorded_as_of?: string;
      limit?: number;
      offset?: number;
    } = {},
  ): Promise<EntitiesResponseDTO> {
    return requestJson<EntitiesResponseDTO>(
      `/api/v1/entities${buildQuery(params)}`,
      auth,
    );
  },

  async getGuide(auth: AuthContextState, id: string): Promise<GuideDTO> {
    return (await requestJson<{ guide: GuideDTO }>(`/api/v1/guides/${encodeURIComponent(id)}`, auth)).guide;
  },

  getEntityDetail(
    auth: AuthContextState,
    idOrKey: string,
    params: { as_of?: string; recorded_as_of?: string } = {},
  ): Promise<EntityDetailDTO> {
    return requestJson<EntityDetailDTO>(
      `/api/v1/entities/${encodeURIComponent(idOrKey)}${buildQuery(params)}`,
      auth,
    );
  },

  search(
    auth: AuthContextState,
    params: {
      q: string;
      entity_type?: string;
      topic?: string;
      domain_nature?: string;
      modality?: string;
      epistemic_temporal?: string;
      as_of?: string;
      recorded_as_of?: string;
      limit?: number;
    },
  ): Promise<SearchResponseDTO> {
    return requestJson<SearchResponseDTO>(
      `/api/v1/search${buildQuery(params)}`,
      auth,
    );
  },

  getTopics(
    auth: AuthContextState,
    params: {
      include_archived?: boolean;
      as_of?: string;
      recorded_as_of?: string;
    } = {},
  ): Promise<TopicsResponseDTO> {
    return requestJson<TopicsResponseDTO>(
      `/api/v1/topics${buildQuery(params)}`,
      auth,
    );
  },

  createTopic(
    auth: AuthContextState,
    payload: {
      slug: string;
      pref_label: string;
      alt_labels?: string[];
      broader_topic_id?: string | null;
      related_topic_ids?: string[];
      topic_kind?: string;
      owner_group?: string;
    },
  ): Promise<{ topic: TopicDTO; data_epoch: number }> {
    return requestJson<{ topic: TopicDTO; data_epoch: number }>(
      "/api/v1/topics",
      auth,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },

  updateTopic(
    auth: AuthContextState,
    topicId: string,
    payload: {
      pref_label?: string;
      alt_labels?: string[];
      broader_topic_id?: string | null;
      merged_into_topic_id?: string | null;
      status?: "active" | "proposed" | "merged" | "archived";
    },
  ): Promise<{ topic: TopicDTO; data_epoch: number }> {
    return requestJson<{ topic: TopicDTO; data_epoch: number }>(
      `/api/v1/topics/${encodeURIComponent(topicId)}`,
      auth,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      },
    );
  },

  getGraph(
    auth: AuthContextState,
    params: {
      lens: GraphLens;
      focus_id?: string;
      hops?: number;
      direction?: GraphDirection;
      q?: string;
      topic?: string;
      as_of?: string;
      recorded_as_of?: string;
      domain_nature?: string;
      epistemic_temporal?: string;
      modality?: string;
      ingestion_channel?: string;
    },
  ): Promise<GraphResponseDTO> {
    return requestJson<GraphResponseDTO>(
      `/api/v1/graph${buildQuery(params)}`,
      auth,
    );
  },

  getImpact(
    auth: AuthContextState,
    nodeId: string,
    params: {
      max_depth?: number;
      as_of?: string;
      recorded_as_of?: string;
    } = {},
  ): Promise<ImpactResponseDTO> {
    return requestJson<ImpactResponseDTO>(
      `/api/v1/map/impact/${encodeURIComponent(nodeId)}${buildQuery(params)}`,
      auth,
    );
  },

  getConflicts(
    auth: AuthContextState,
    params: { status?: "open" | "resolved" | "all"; subject_id?: string } = {},
  ): Promise<{ conflicts: ConflictSetDTO[] }> {
    return requestJson<{ conflicts: ConflictSetDTO[] }>(
      `/api/v1/conflicts${buildQuery(params)}`,
      auth,
    );
  },

  getConflictBlastRadius(
    auth: AuthContextState,
    conflictSetId: string,
    params: { as_of?: string; recorded_as_of?: string } = {},
  ): Promise<ImpactResponseDTO> {
    return requestJson<ImpactResponseDTO>(
      `/api/v1/conflicts/${encodeURIComponent(conflictSetId)}/blast-radius${buildQuery(params)}`,
      auth,
    );
  },

  resolveConflict(
    auth: AuthContextState,
    conflictSetId: string,
    payload: {
      winning_claim_id?: string;
      replacement_object_value?: string;
      valid_from?: string;
      close_prior_valid_to?: string;
      rationale: string;
      expected_data_epoch?: number;
    },
  ): Promise<{
    conflict: ConflictSetDTO;
    approved_claim: ClaimDTO;
    affected_skills: unknown[];
    data_epoch: number;
  }> {
    return requestJson(
      `/api/v1/conflicts/${encodeURIComponent(conflictSetId)}/resolve`,
      auth,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },

  createClaim(
    auth: AuthContextState,
    payload: {
      subject_canonical_key: string;
      predicate: string;
      object_value: string;
      object_entity_id?: string | null;
      context_purpose?: string;
      scope_type: string;
      scope_id: string;
      channel?: "fact" | "directive";
      epistemic_status: string;
      kind?: string;
      is_mandatory?: boolean;
      facets?: Record<string, unknown>;
      source_system: string;
      evidence_uri?: string | null;
      evidence_acl_groups?: string[];
      wall_side?: string;
      read_acl_groups?: string[];
      valid_from?: string;
      valid_to?: string | null;
      force_supersede?: boolean;
      expected_data_epoch?: number;
    },
  ): Promise<{
    claim: ClaimDTO;
    conflict_detected: boolean;
    conflict_set_id?: string | null;
    data_epoch: number;
  }> {
    return requestJson("/api/v1/claims", auth, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  patchClaim(
    auth: AuthContextState,
    claimId: string,
    payload: {
      object_value?: string;
      epistemic_status?: string;
      valid_from?: string;
      valid_to?: string | null;
      rationale?: string;
      force_supersede?: boolean;
      expected_data_epoch?: number;
    },
  ): Promise<{
    claim: ClaimDTO;
    superseded_claim_id?: string | null;
    data_epoch: number;
  }> {
    return requestJson(`/api/v1/claims/${encodeURIComponent(claimId)}`, auth, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  getMemoryNotes(
    auth: AuthContextState,
    skillId?: string,
  ): Promise<MemoryNotesResponseDTO> {
    return requestJson<MemoryNotesResponseDTO>(
      `/api/v1/memory/notes${buildQuery({ skill_id: skillId })}`,
      auth,
    );
  },

  createMemoryNote(
    auth: AuthContextState,
    payload: {
      scope_type: "user" | "user_x_skill";
      skill_id?: string | null;
      key: string;
      content: string;
      tags?: string[];
      linked_entity_ids?: string[];
      linked_topic_ids?: string[];
    },
  ): Promise<{ memory: MemoryDTO }> {
    return requestJson<{ memory: MemoryDTO }>("/api/v1/memory/notes", auth, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateMemoryNote(
    auth: AuthContextState,
    memoryId: string,
    payload: {
      scope_type?: "user" | "user_x_skill";
      skill_id?: string | null;
      key?: string;
      content?: string;
      tags?: string[];
      linked_entity_ids?: string[];
      linked_topic_ids?: string[];
    },
  ): Promise<{ memory: MemoryDTO }> {
    return requestJson<{ memory: MemoryDTO }>(
      `/api/v1/memory/notes/${encodeURIComponent(memoryId)}`,
      auth,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      },
    );
  },

  deleteMemoryNote(
    auth: AuthContextState,
    memoryId: string,
  ): Promise<{ deleted: boolean }> {
    return requestJson<{ deleted: boolean }>(
      `/api/v1/memory/notes/${encodeURIComponent(memoryId)}`,
      auth,
      { method: "DELETE" },
    );
  },

  compareMemoryNote(
    auth: AuthContextState,
    memoryId: string,
    asOf?: string,
  ): Promise<CompareMemoryResponseDTO> {
    return requestJson<CompareMemoryResponseDTO>(
      `/api/v1/memory/notes/${encodeURIComponent(memoryId)}/compare`,
      auth,
      {
        method: "POST",
        body: JSON.stringify(asOf ? { as_of: asOf } : {}),
      },
    );
  },

  getWatchlist(auth: AuthContextState): Promise<WatchlistResponseDTO> {
    return requestJson<WatchlistResponseDTO>("/api/v1/memory/watchlist", auth);
  },

  updateWatchlist(
    auth: AuthContextState,
    payload: {
      entity_ids: string[];
      topic_ids: string[];
      source_ids: string[];
    },
  ): Promise<WatchlistResponseDTO> {
    return requestJson<WatchlistResponseDTO>("/api/v1/memory/watchlist", auth, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  getInbox(
    auth: AuthContextState,
  ): Promise<{ items: ClaimDTO[]; total?: number }> {
    return requestJson<{ items: ClaimDTO[]; total?: number }>(
      "/api/v1/inbox",
      auth,
    );
  },

  approveInboxClaim(
    auth: AuthContextState,
    claimId: string,
    payload: { rationale?: string; expected_data_epoch?: number } = {},
  ): Promise<{ claim: ClaimDTO; data_epoch: number }> {
    return requestJson<{ claim: ClaimDTO; data_epoch: number }>(
      `/api/v1/inbox/${encodeURIComponent(claimId)}/approve`,
      auth,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },

  rejectInboxClaim(
    auth: AuthContextState,
    claimId: string,
    payload: { rationale?: string; expected_data_epoch?: number } = {},
  ): Promise<{ claim: ClaimDTO; data_epoch: number }> {
    return requestJson<{ claim: ClaimDTO; data_epoch: number }>(
      `/api/v1/inbox/${encodeURIComponent(claimId)}/reject`,
      auth,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },
};

// ---------------------------------------------------------------------------
// Version control (ADR-007): history, redline diffs, change sets
// ---------------------------------------------------------------------------

const enc = encodeURIComponent;

export const versionsApi = {
  /** Anyone may suggest a new value for a fact; the approval rules decide whether it waits for a steward. */
  async proposeClaimUpdate(
    auth: AuthContextState,
    payload: { claim_id: string; object_value: string; rationale: string; title: string },
  ): Promise<ChangeSetDTO> {
    const { claim_id, object_value, rationale, title } = payload;
    const res = await requestJson<{ change_set: ChangeSetDTO }>("/api/v1/change-sets", auth, {
      method: "POST",
      body: JSON.stringify({
        title,
        reason: rationale,
        items: [{ record_type: "claim", op: "claim_update", payload: { claim_id, object_value, rationale } }],
      }),
    });
    return res.change_set;
  },

  /** Suggest new words for a page. The approval rules decide whether it waits for a steward. */
  async proposePageEdit(
    auth: AuthContextState,
    page: { entity_id: string; display_name: string },
    payload: { description: string; attributes?: Record<string, unknown> },
    reason: string,
  ): Promise<ChangeSetDTO> {
    const res = await requestJson<{ change_set: ChangeSetDTO }>("/api/v1/change-sets", auth, {
      method: "POST",
      body: JSON.stringify({
        title: `Edit ${page.display_name}`.slice(0, 160),
        reason,
        items: [{ record_type: "entity", op: "upsert", record_id: page.entity_id, payload }],
      }),
    });
    return res.change_set;
  },

  /** What this person sent and what became of it, newest first. Asked for apart, so finished ones never crowd out waiting ones. */
  async sent(auth: AuthContextState): Promise<SentChangeDTO[]> {
    const [open, done] = await Promise.all([this.sentWith(auth, "proposed,rejected,conflict"), this.sentWith(auth, "merged")]);
    return [...open, ...done].sort((a, b) => b.created_at.localeCompare(a.created_at));
  },

  async sentWith(auth: AuthContextState, status: string): Promise<SentChangeDTO[]> {
    const res = await requestJson<{ change_sets: SentChangeDTO[] }>(
      `/api/v1/change-sets${buildQuery({ status, mine: "true", limit: 50 })}`,
      auth,
    );
    return res.change_sets;
  },

  history(auth: AuthContextState, recordType: string, recordId: string): Promise<HistoryDTO> {
    return requestJson<HistoryDTO>(`/api/v1/history/${enc(recordType)}/${enc(recordId)}`, auth);
  },

  diff(
    auth: AuthContextState,
    recordType: string,
    recordId: string,
    from?: number,
    to?: number,
  ): Promise<DiffDTO> {
    return requestJson<DiffDTO>(
      `/api/v1/history/${enc(recordType)}/${enc(recordId)}/diff${buildQuery({ from, to })}`,
      auth,
    );
  },

  claimSlots(
    auth: AuthContextState,
    subjectId: string,
  ): Promise<{ slots: { record_id: string; label: string; version_no: number }[] }> {
    return requestJson(`/api/v1/history/claim-slots/${enc(subjectId)}`, auth);
  },

  async getChangeSet(auth: AuthContextState, changeId: string): Promise<ChangeSetDTO> {
    const res = await requestJson<{ change_set: ChangeSetDTO }>(`/api/v1/change-sets/${enc(changeId)}`, auth);
    return res.change_set;
  },

  async approve(auth: AuthContextState, changeId: string, comment = ""): Promise<ChangeSetDTO> {
    const res = await requestJson<{ change_set: ChangeSetDTO }>(`/api/v1/change-sets/${enc(changeId)}/approve`, auth, {
      method: "POST",
      body: JSON.stringify({ comment }),
    });
    return res.change_set;
  },

  async reject(auth: AuthContextState, changeId: string, comment = ""): Promise<ChangeSetDTO> {
    const res = await requestJson<{ change_set: ChangeSetDTO }>(`/api/v1/change-sets/${enc(changeId)}/reject`, auth, {
      method: "POST",
      body: JSON.stringify({ comment }),
    });
    return res.change_set;
  },

  async revert(auth: AuthContextState, changeId: string, reason = ""): Promise<ChangeSetDTO> {
    const res = await requestJson<{ change_set: ChangeSetDTO }>(`/api/v1/change-sets/${enc(changeId)}/revert`, auth, {
      method: "POST",
      body: JSON.stringify({ reason }),
    });
    return res.change_set;
  },
};

// ---------------------------------------------------------------------------
// Entity pages (ADR-009)
// ---------------------------------------------------------------------------

export const wikiApi = {
  /** Kinds of page as a tree (issuer under organisation, and so on): child type -> parent type. */
  async pageTypeParents(auth: AuthContextState): Promise<Map<string, string | null>> {
    const res = await requestJson<{ terms: Array<{ key: string; label: string; parent_key: string | null }> }>(
      "/api/v1/vocabularies/entity_type/terms",
      auth,
    );
    nameTypes(res.terms);
    return new Map(res.terms.map((t) => [t.key, t.parent_key]));
  },

  async page(
    auth: AuthContextState,
    key: string,
    params: { side?: WallSideName; as_of?: string; recorded_as_of?: string } = {},
  ): Promise<WikiPageDTO> {
    const res = await requestJson<{ page: WikiPageDTO }>(
      `/api/v1/wiki/pages/${encodeURIComponent(key)}${buildQuery(params)}`,
      auth,
    );
    return res.page;
  },
};

// ---------------------------------------------------------------------------
// Curation inbox: suggestions, approvals, conflicts, auto-merges
// ---------------------------------------------------------------------------

export const curationApi = {
  async inbox(auth: AuthContextState, role: "mine" | "steward"): Promise<CurationInboxDTO> {
    const res = await requestJson<Partial<CurationInboxDTO>>(`/api/v1/curation/inbox${buildQuery({ role })}`, auth);
    return {
      suggestions: res.suggestions ?? [],
      awaiting_approval: res.awaiting_approval ?? [],
      conflicts: res.conflicts ?? [],
      recent_auto_merges: res.recent_auto_merges ?? [],
    };
  },

  actOnSuggestion(auth: AuthContextState, id: string, action: SuggestionAction): Promise<SuggestionActionResultDTO> {
    return requestJson(`/api/v1/curation/suggestions/${encodeURIComponent(id)}/${action}`, auth, {
      method: "POST",
      body: JSON.stringify({}),
    });
  },
};

// ---------------------------------------------------------------------------
// Topic pages
// ---------------------------------------------------------------------------

export const topicsApi = {
  items(
    auth: AuthContextState,
    slug: string,
    params: { as_of?: string; recorded_as_of?: string } = {},
  ): Promise<{ topic: TopicDTO; entities: EntityDTO[]; claims: ClaimDTO[] }> {
    return requestJson(`/api/v1/topics/${encodeURIComponent(slug)}/items${buildQuery(params)}`, auth);
  },
  /** What is inside a topic: subtopics, guides and pages, a few of each. */
  contents(auth: AuthContextState, slug: string): Promise<{ topic: TopicDTO; sections: WikiSectionDTO[] }> {
    return requestJson(`/api/v1/topics/${encodeURIComponent(slug)}/contents`, auth);
  },
};

export const hierarchiesApi = {
  list(auth: AuthContextState): Promise<HierarchiesDTO> {
    return requestJson("/api/v1/hierarchies", auth);
  },
  /** Pages under these topics: any of them within one hierarchy, all of the hierarchies named. */
  async pages(auth: AuthContextState, topics: string[]): Promise<{ total: number; pages: Array<{ canonical_key: string; title: string }> }> {
    const res = await requestJson<{ total: number; groups: Array<{ pages: Array<{ canonical_key: string; title: string }> }> }>(
      `/api/v1/wiki/pages${buildQuery({ topics: topics.join(","), limit: 200 })}`,
      auth,
    );
    const pages = res.groups.flatMap((g) => g.pages).sort((a, b) => a.title.localeCompare(b.title));
    return { total: res.total, pages };
  },
  /** Set every topic a page is filed under. */
  async file(auth: AuthContextState, key: string, topics: string[]): Promise<ChangeSetDTO> {
    const res = await requestJson<{ change_set: ChangeSetDTO }>(`/api/v1/filing/${encodeURIComponent(key)}`, auth, {
      method: "PUT",
      body: JSON.stringify({ topics }),
    });
    return res.change_set;
  },
};

export const newPageApi = {
  /** Tells a unit that something is missing. Everyone in it can read the words. */
  ask(auth: AuthContextState, body: { words: string; unit_id: string }): Promise<{ sent: boolean }> {
    return requestJson("/api/v1/page-requests", auth, { method: "POST", body: JSON.stringify(body) });
  },
  options(auth: AuthContextState): Promise<NewPageOptionsDTO> {
    return requestJson("/api/v1/new-page", auth);
  },
  /** Always waits for a steward; the page appears once they approve it. */
  async propose(
    auth: AuthContextState,
    body: { title: string; summary: string; kind: string; unit_id: string; topics?: string[] },
  ): Promise<ChangeSetDTO> {
    const res = await requestJson<{ change_set: ChangeSetDTO }>("/api/v1/new-page", auth, {
      method: "POST",
      body: JSON.stringify(body),
    });
    return res.change_set;
  },
};

export const viewersApi = {
  list(auth: AuthContextState): Promise<{ assignments: ViewerDTO[]; can_assign: ViewerTargetDTO[] }> {
    return requestJson("/api/v1/viewers", auth);
  },
  add(
    auth: AuthContextState,
    body: { person: string; target_type: string; target_id: string; note?: string; expires_in_days?: number },
  ): Promise<{ assignment: ViewerDTO }> {
    return requestJson("/api/v1/viewers", auth, { method: "POST", body: JSON.stringify(body) });
  },
  end(auth: AuthContextState, id: string): Promise<{ assignment: ViewerDTO }> {
    return requestJson(`/api/v1/viewers/${encodeURIComponent(id)}`, auth, { method: "DELETE" });
  },
};

/** Which pages get used, for stewards. */
export const usageApi = {
  get(auth: AuthContextState, days: number): Promise<UsageDTO> {
    return requestJson<UsageDTO>(`/api/v1/usage${buildQuery({ days })}`, auth);
  },
};

/** Hosted agents, for the stewards they work for. */
export const agentsApi = {
  async list(auth: AuthContextState): Promise<{ agents: AgentDTO[]; file_lists_agents: boolean }> {
    return requestJson("/api/v1/agents", auth);
  },
  async log(auth: AuthContextState): Promise<AgentLogDTO[]> {
    return (await requestJson<{ log: AgentLogDTO[] }>("/api/v1/agents/log", auth)).log;
  },
  async findings(auth: AuthContextState): Promise<AgentFindingDTO[]> {
    return (await requestJson<{ findings: AgentFindingDTO[] }>("/api/v1/agents/findings", auth)).findings;
  },
  decide(auth: AuthContextState, id: string, action: "done" | "dismiss"): Promise<unknown> {
    return requestJson(`/api/v1/agents/findings/${encodeURIComponent(id)}/${action}`, auth, { method: "POST" });
  },
  /** One key, or one for each agent that may work in the unit. */
  async createKeys(auth: AuthContextState, unitId: string, agentId?: string): Promise<NewAgentKeyDTO[]> {
    const body = JSON.stringify({ unit_id: unitId, ...(agentId ? { agent_id: agentId } : {}) });
    return (await requestJson<{ keys: NewAgentKeyDTO[] }>("/api/v1/agents/keys", auth, { method: "POST", body })).keys;
  },
  revokeKey(auth: AuthContextState, keyId: string): Promise<unknown> {
    return requestJson(`/api/v1/agents/keys/${encodeURIComponent(keyId)}`, auth, { method: "DELETE" });
  },
};

/** What assistants and hosted agents can call here. */
export const toolsApi = {
  get(auth: AuthContextState): Promise<ToolsDTO> {
    return requestJson("/api/v1/tools", auth);
  },
};

/** What the person's own assistant asked for. Only a signed-in person can approve (ADR-017). */
export const proposalsApi = {
  async list(auth: AuthContextState): Promise<ProposalSummaryDTO[]> {
    return (await requestJson<{ proposals: ProposalSummaryDTO[] }>("/api/v1/proposals", auth)).proposals;
  },
  get(auth: AuthContextState, id: string): Promise<ProposalDTO> {
    return requestJson<ProposalDTO>(`/api/v1/proposals/${enc(id)}`, auth);
  },
  approve(auth: AuthContextState, id: string, version: string, items: ProposalDecision[]): Promise<ProposalDTO> {
    return requestJson<ProposalDTO>(`/api/v1/proposals/${enc(id)}/approve`, auth, {
      method: "POST",
      body: JSON.stringify({ version, items }),
    });
  },
  decline(auth: AuthContextState, id: string): Promise<ProposalDTO> {
    return requestJson<ProposalDTO>(`/api/v1/proposals/${enc(id)}/decline`, auth, { method: "POST", body: "{}" });
  },
};
