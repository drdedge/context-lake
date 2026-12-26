export type WallSide = "public_side" | "private_side" | "above_the_wall";
export type ActorMode = "obo" | "service";
export type ChannelMode = "direct" | "shared";

export type GraphLens =
  | "topic"
  | "app"
  | "skill"
  | "project"
  | "issuer"
  | "fund_hierarchy";

export type GraphDirection = "both" | "in" | "out";

export type DomainNature = "financial" | "non_financial";
export type Modality = "quantitative" | "qualitative";
export type EpistemicTemporal =
  | "actual"
  | "estimate"
  | "forecast"
  | "guidance"
  | "pro_forma";
export type IngestionChannel =
  | "automated_feed"
  | "manual_upload"
  | "human_authored"
  | "agent_extracted";

export interface AuthContextState {
  userId: string;
  actorMode: ActorMode;
  channelMode: ChannelMode;
  groupsOverage: boolean;
}

export interface TemporalSnapshot {
  id: string;
  label: string;
  shortLabel: string;
  asOf?: string;
  recordedAsOf?: string;
}

export type UnitKind = "firm" | "bu" | "team";

export interface MeUnitDTO {
  unit_id: string;
  kind: UnitKind;
  name: string;
  label?: "fund" | "strategy" | "desk" | null;
}

export interface PrincipalMeDTO {
  user_id: string;
  display_name: string;
  email: string;
  roles: string[];
  groups: string[];
  wall_side?: WallSide;
  units?: Array<MeUnitDTO | string>;
  steward_units?: string[];
  /** "viewer": outside the organisation file, read-only on what was assigned. */
  access?: "member" | "viewer";
  /** Units this person can read only as a viewer. */
  viewing?: string[];
  viewing_topics?: string[];
  can_assign_viewers?: boolean;
  actor_mode: ActorMode;
  channel_mode: ChannelMode;
  auth_mode: string;
  groups_overage_resolved: boolean;
  memory_enabled: boolean;
}

export interface PersonaDTO {
  user_id: string;
  display_name: string;
  role_summary: string;
  wall_side: WallSide;
  revoked: boolean;
  groups_overage: boolean;
}

export interface HealthDTO {
  status: string;
  data_epoch: number;
  policy_epoch: number;
}

export interface ClaimFacetsDTO {
  domain_nature: DomainNature;
  modality: Modality;
  numeric_value?: number | null;
  unit?: string | null;
  currency?: string | null;
  accounting_basis?: string | null;
  epistemic_temporal: EpistemicTemporal;
  actual_stage?: "prelim" | "unaudited" | "audited" | "restated" | null;
  periodicity?: string | null;
  fiscal_period?: string | null;
  ingestion_channel: IngestionChannel;
}

export interface ProvenanceDTO {
  source_system: string;
  evidence_uri?: string | null;
  content_sha256?: string | null;
  span_locator?: string | null;
  learned_from_run_id?: string | null;
  excerpt?: string | null;
}

export interface ClaimACLDTO {
  wall_side: WallSide;
  read_acl_groups: string[];
  write_acl_groups: string[];
  evidence_acl_groups: string[];
}

export interface ClaimDTO {
  claim_id: string;
  subject_id: string;
  subject_canonical_key?: string;
  subject_display_name?: string;
  predicate: string;
  object_value: string;
  object_entity_id?: string | null;
  context_purpose: string;
  scope_type: string;
  scope_id: string;
  channel: "fact" | "directive";
  epistemic_status: string;
  is_mandatory: boolean;
  facets?: ClaimFacetsDTO;
  provenance: ProvenanceDTO;
  acl?: ClaimACLDTO;
  valid_from: string;
  valid_to?: string | null;
  recorded_at: string;
  superseded_at?: string | null;
  superseded_by?: string | null;
  created_by?: string;
  evidence_redacted: boolean;
  evidence_redaction_label?: string | null;
  evidence_request_group?: string | null;
}

export interface EntityDTO {
  entity_id: string;
  entity_type: string;
  canonical_key: string;
  display_name: string;
  aliases: string[];
  description: string;
  owner_group: string;
  wall_side: WallSide;
  read_acl_groups?: string[];
  write_acl_groups?: string[];
  attributes?: Record<string, unknown>;
  status: string;
  created_at?: string;
  updated_at?: string;
}

export interface EntitySummaryDTO extends EntityDTO {
  edge_count?: number;
  degree_in?: number;
  degree_out?: number;
  skill_count?: number;
  open_conflict_count?: number;
  has_conflict?: boolean;
  epistemic_badge?: string;
  topics?: string[];
  coverage_status?: string | null;
  domain_nature?: DomainNature | null;
  modality?: Modality | null;
  epistemic_temporal?: EpistemicTemporal | null;
  ingestion_channel?: IngestionChannel | null;
}

export interface EntitiesResponseDTO {
  items: EntitySummaryDTO[];
  total: number;
  facet_counts: Record<string, Record<string, number>>;
  data_epoch: number;
  policy_epoch: number;
}

export interface EntityIdentifierDTO {
  identifier_id?: string;
  entity_id?: string;
  scheme: string;
  identifier_value: string;
  authority?: string;
  is_primary?: boolean;
  valid_from?: string;
  valid_to?: string | null;
  recorded_at?: string;
  superseded_at?: string | null;
}

export interface EntityLineageEventDTO {
  event_id: string;
  source_entity_id: string;
  target_entity_id: string;
  event_type: string;
  effective_date: string;
  recorded_at?: string;
  summary: string;
  evidence_uri?: string | null;
}

export interface PositionDTO {
  position_id: string;
  vehicle_entity_id: string;
  instrument_entity_id: string;
  issuer_entity_id: string;
  position_type: string;
  quantity?: number | null;
  market_value?: number | null;
  currency?: string;
  weight_bps?: number | null;
  as_of_date?: string;
  source_system?: string;
}

export interface CoverageDTO {
  coverage_id: string;
  analyst_entity_id: string;
  issuer_entity_id: string;
  coverage_role: string;
  coverage_status: string;
  valid_from?: string;
  valid_to?: string | null;
}

export interface SkillBindingDTO {
  binding_id: string;
  skill_entity_id: string;
  skill_name?: string;
  skill_canonical_key?: string;
  target_entity_id: string;
  mapping_purpose: string;
  read_mode: string;
  required_predicates: string[];
  active: boolean;
}

export interface BacklinkDTO {
  entity_id: string;
  canonical_key: string;
  display_name: string;
  entity_type: string;
  predicate?: string;
  direction?: "in" | "out";
}

export interface ConflictSetDTO {
  conflict_set_id: string;
  subject_id: string;
  subject_canonical_key?: string;
  subject_display_name?: string;
  predicate: string;
  context_purpose: string;
  scope_type?: string;
  scope_id?: string;
  status: "open" | "resolved";
  claim_ids: string[];
  claims?: ClaimDTO[];
  winning_claim_id?: string | null;
  resolution_rationale?: string | null;
  affected_skills?: SkillBindingDTO[];
  created_at?: string;
  resolved_at?: string | null;
}

export interface TopicDTO {
  topic_id: string;
  slug: string;
  pref_label: string;
  alt_labels: string[];
  broader_topic_id?: string | null;
  narrower_topic_ids?: string[];
  related_topic_ids?: string[];
  topic_kind: string;
  merged_into_topic_id?: string | null;
  owner_group?: string;
  description?: string;
  hierarchy?: string;
  managed?: boolean;
  status: "active" | "proposed" | "merged" | "archived";
  item_count?: number;
  entity_count?: number;
  claim_count?: number;
  children?: TopicDTO[];
}

/** One topic in a hierarchy. Counts cover everything inside it that the reader may open. */
export interface HierarchyTopicDTO {
  id: string;
  topic_id: string;
  label: string;
  description: string;
  synonyms: string[];
  status: string;
  /** Set in the organisation file, so it cannot be changed here. */
  from_file: boolean;
  pages: number;
  guides: number;
  children: HierarchyTopicDTO[];
}

export interface HierarchiesDTO {
  from_file: boolean;
  hierarchies: Array<{ id: string; label: string; description: string; topics: HierarchyTopicDTO[] }>;
  /** Topics no longer in use that still have pages. Only stewards get this list. */
  retired: Array<{ id: string; label: string; pages: number }>;
}

export interface TopicsResponseDTO {
  topics: TopicDTO[];
  tree: TopicDTO[];
}

export interface EntityDetailDTO {
  entity: EntityDTO;
  identifiers: EntityIdentifierDTO[];
  lineage: EntityLineageEventDTO[];
  facts: ClaimDTO[];
  directives: ClaimDTO[];
  conflicts: ConflictSetDTO[];
  positions: PositionDTO[];
  coverages: CoverageDTO[];
  skill_bindings: SkillBindingDTO[];
  topics: TopicDTO[];
  backlinks: BacklinkDTO[];
  receipt_id: string;
}

export interface SearchHitDTO {
  kind: string;
  id: string;
  canonical_key?: string;
  title: string;
  subtitle?: string;
  entity_type?: string;
  wall_side?: WallSide;
  has_conflict?: boolean;
  epistemic_status?: string;
  score?: number;
  /** For a partial match, the words of the search it has. */
  matched?: string[];
}

export interface SearchResponseDTO {
  hits: SearchHitDTO[];
  total: number;
  receipt_id: string;
}

export interface GraphClusterDTO {
  id: string;
  label: string;
  kind: string;
  member_count: number;
}

export interface GraphNodeDTO {
  id: string;
  canonical_key: string;
  label: string;
  entity_type: string;
  cluster_id?: string | null;
  wall_side: WallSide;
  degree_in: number;
  degree_out: number;
  is_orphan: boolean;
  has_conflict: boolean;
  open_conflict_count: number;
  epistemic_badge?: string;
  topics: string[];
  domain_nature?: DomainNature | null;
  modality?: Modality | null;
  epistemic_temporal?: EpistemicTemporal | null;
  ingestion_channel?: IngestionChannel | null;
  coverage_status?: string | null;
}

export interface GraphEdgeDTO {
  id: string;
  source: string;
  target: string;
  predicate: string;
  label: string;
  context_purpose?: string;
  channel?: "fact" | "directive";
  epistemic_status?: string;
  direction_role?: "upstream" | "downstream" | "neutral";
  has_conflict: boolean;
}

export interface GraphResponseDTO {
  lens: string;
  nodes: GraphNodeDTO[];
  edges: GraphEdgeDTO[];
  clusters: GraphClusterDTO[];
  stats: {
    node_count: number;
    edge_count: number;
    conflict_count: number;
    orphan_count: number;
  };
  data_epoch: number;
  policy_epoch: number;
  receipt_id: string;
}

export interface ImpactLayerItem {
  id?: string;
  entity_id?: string;
  canonical_key?: string;
  display_name?: string;
  label?: string;
  entity_type?: string;
  summary?: string;
  mapping_purpose?: string;
}

export interface ImpactResponseDTO {
  root_node_id: string;
  layers: {
    positions: ImpactLayerItem[];
    funds: ImpactLayerItem[];
    clients_opportunities: ImpactLayerItem[];
    skills_apps: ImpactLayerItem[];
    watchlist_hits: ImpactLayerItem[];
  };
  nodes: GraphNodeDTO[];
  edges: GraphEdgeDTO[];
  total_affected: number;
  receipt_id: string;
}

export interface MemoryDTO {
  memory_id: string;
  user_id?: string;
  scope_type: "user" | "user_x_skill";
  skill_id?: string | null;
  key: string;
  content: string;
  tags: string[];
  linked_entity_ids: string[];
  linked_topic_ids: string[];
  created_at?: string;
  updated_at?: string;
  memory_type?: MemoryType | null;
  description?: string | null;
  origin?: string | null;
  external_key?: string | null;
}

export type MemoryType = "user" | "feedback" | "project" | "reference" | "note";

export interface MemoryNotesResponseDTO {
  memory_enabled: boolean;
  disabled_reason?: string | null;
  items: MemoryDTO[];
}

export interface CompareMemoryResponseDTO {
  note: MemoryDTO;
  matching_firm_claims: ClaimDTO[];
  divergence_summary: string;
  can_promote: boolean;
  receipt_id: string;
}

export interface WatchlistAlertDTO {
  alert_id: string;
  severity?: "conflict" | "revision" | "info" | string;
  kind?: string;
  title: string;
  summary?: string;
  target_id?: string;
  target_type?: string;
  entity_canonical_key?: string;
  canonical_key?: string;
  conflict_set_id?: string;
  recorded_at?: string;
  timestamp?: string;
}

export interface WatchlistResponseDTO {
  memory_enabled: boolean;
  disabled_reason?: string | null;
  entity_ids: string[];
  topic_ids: string[];
  source_ids: string[];
  alerts: WatchlistAlertDTO[];
}

export interface ContextAssemblyReceiptDTO {
  receipt_id: string;
  timestamp?: string;
  principal_id?: string;
  wall_side?: WallSide;
  snapshot_version?: number | null;
  data_epoch?: number;
  policy_epoch?: number;
  as_of?: string;
  recorded_as_of?: string;
  claim_ids?: string[];
  redacted_evidence_claim_ids?: string[];
  conflict_set_ids?: string[];
  memory_ids?: string[];
  receipt_sha256?: string;
}

export interface ApiErrorBody {
  error?: {
    code?: string;
    message?: string;
  };
  detail?: string;
}

// ---------------------------------------------------------------------------
// Version control (ADR-007)
// ---------------------------------------------------------------------------

export interface RedlineSegment {
  op: "equal" | "delete" | "insert";
  text: string;
}

export interface FieldChangeDTO {
  field: string;
  kind: "added" | "removed" | "changed";
  old: unknown;
  new: unknown;
  redline?: RedlineSegment[];
}

export interface ApprovalDTO {
  approver_id: string;
  approver_name: string;
  decision: "approve" | "reject";
  comment: string;
  at: string;
}

export interface HistoryVersionDTO {
  version_no: number;
  op: string;
  recorded_at: string;
  label: string;
  change_id: string;
  title: string;
  reason: string;
  author_id: string;
  author_name: string;
  source: string;
  agent_id: string | null;
  run_id: string | null;
  kind: string;
  approvals: ApprovalDTO[];
  reverted_by_change_id: string | null;
  reverts_change_id: string | null;
  is_head: boolean;
}

export interface HistoryProposalDTO {
  change_id: string;
  title: string;
  status: string;
  base_version: number | null;
  author_name: string;
  source: string;
  created_at: string;
  approvers: string[];
  approvals: ApprovalDTO[];
}

export interface HistoryDTO {
  record_type: string;
  record_id: string;
  label: string;
  head_version: number | null;
  versions: HistoryVersionDTO[];
  proposals: HistoryProposalDTO[];
}

export interface DiffDTO {
  record_type: string;
  record_id: string;
  from_version: number | null;
  to_version: number;
  restricted: boolean;
  message: string | null;
  changes: FieldChangeDTO[];
  redline: RedlineSegment[];
  text_field: string | null;
}

/** What the "New page" form offers: the caller's own units and the kinds of page. */
export interface NewPageOptionsDTO {
  homes: Array<{ unit_id: string; kind: string; name: string }>;
  kinds: string[];
  wall_side: string;
}

export interface ChangeItemDTO {
  seq: number;
  record_type: string;
  op: string;
  record_id: string | null;
  label: string;
  before_version: number | null;
  applied_version: number | null;
  rule_id: string | null;
  changes?: FieldChangeDTO[];
  redline?: RedlineSegment[];
  after?: Record<string, unknown> | null;
  wall_side_after?: string | null;
}

export interface ChangeSetDTO {
  change_id: string;
  title: string;
  reason: string;
  notes?: string[];
  kind: string;
  source: string;
  author_id: string;
  author_name: string;
  agent_id: string | null;
  run_id: string | null;
  status: "proposed" | "merged" | "rejected" | "conflict" | "failed";
  approval: "auto" | "review";
  rule_ids: string[];
  approvers: string[];
  min_approvals: number;
  items: ChangeItemDTO[];
  approvals: ApprovalDTO[];
  created_at: string;
  merged_at: string | null;
  reverts_change_id: string | null;
  reverted_by_change_id: string | null;
  error: string | null;
  can_approve: boolean;
  /** Notes from hosted agents, for whoever decides. Never an approval. */
  agent_reviews?: AgentReviewDTO[];
  /** Pages a hosted agent relied on for what it proposes. */
  agent_evidence?: PageRefDTO[];
}

export interface PageRefDTO {
  page: string;
  title: string;
}

export interface AgentReviewDTO {
  agent_name: string;
  verdict: "concerns" | "no_concerns_found";
  note: string;
  evidence: PageRefDTO[];
  at: string;
}

// ---------------------------------------------------------------------------
// Entity pages (ADR-009)
// ---------------------------------------------------------------------------

export type WallSideName = "public_side" | "private_side" | "above_the_wall";

export interface WikiCitationDTO {
  n: number;
  claim_id: string;
  predicate: string;
  source_system: string;
  evidence_uri: string | null;
  span_locator: string | null;
  evidence_restricted: boolean;
  epistemic_status: string;
  valid_from: string | null;
  recorded_at: string | null;
}

export interface WikiStatementDTO {
  text: string;
  cites: number[];
  status: string | null;
  /** In a contents list: the page, topic or guide this line opens. */
  link?: string | null;
}

export interface WikiSectionDTO {
  id: string;
  title: string;
  kind: string;
  text: string | null;
  statements: WikiStatementDTO[];
  mermaid: string | null;
}

/** Read-only access a steward gave someone to a team, topic or the firm. */
export interface ViewerDTO {
  assignment_id: string;
  person: string;
  person_name: string;
  target_type: "unit" | "topic";
  target_id: string;
  target_name: string;
  note?: string;
  expires_at?: string | null;
}

export interface ViewerTargetDTO {
  target_type: "unit" | "topic";
  target_id: string;
  kind: string;
  name: string;
}

export interface WikiPageDTO {
  entity_id: string;
  canonical_key: string;
  title: string;
  entity_type: string;
  side: WallSideName;
  template_id: string;
  sections: WikiSectionDTO[];
  citations: WikiCitationDTO[];
  narrator: string;
  fingerprint: string;
  narration_cached: boolean;
  generated_at: string;
}

// ---------------------------------------------------------------------------
// Layers, promotions, access tokens
// ---------------------------------------------------------------------------

export interface LayerDirectiveDTO {
  claim_id: string;
  text: string;
  mandatory: boolean;
  epistemic_status: string;
}

export interface LayerSectionDTO {
  scope_type: "firm" | "bu" | "team" | "user";
  scope_id: string;
  name: string;
  directives: LayerDirectiveDTO[];
}

export interface LayersMeDTO {
  units: Array<MeUnitDTO | { unit_id: string; kind: UnitKind; name: string; label: string | null }>;
  sections: LayerSectionDTO[];
  etag: string;
}

export interface PromotionRequestDTO {
  source: { kind: "memory" | "claim"; id: string };
  target: { scope_type: "team" | "bu" | "firm"; scope_id: string };
  channel: "fact" | "directive";
  predicate?: string;
  statement?: string;
  rationale: string;
  evidence_uri?: string;
}

export interface PromotionResponseDTO {
  change_set_id: string;
  status: string;
  approvers: string[];
}

export interface AccessTokenDTO {
  token_id: string;
  name: string;
  created_at: string;
  expires_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
}

export interface CreatedAccessTokenDTO {
  token_id: string;
  name: string;
  created_at: string;
  expires_at: string | null;
  token: string;
}

// ---------------------------------------------------------------------------
// Curation inbox (GET /api/v1/curation/inbox)
// ---------------------------------------------------------------------------

export interface CurationSuggestionDTO {
  id: string;
  kind: string;
  summary: string;
  /** e.g. "corroborated", "corroborators:3", "layer:team" */
  reason_codes?: string[];
  score?: number;
  source_refs?: Array<{ id: string; kind: string }>;
  next_call?: { tool: string; args?: Record<string, unknown> } | null;
  status?: string;
  created_at?: string;
  target?: { type: string; id: string };
}

/** A change set waiting for the caller's approval (curation inbox shape, not the full ChangeSetDTO). */
export interface CurationAwaitingDTO {
  change_set_id: string;
  title: string;
  author_id: string;
  author_name: string;
  source: string;
  rule_ids: string[];
  created_at: string;
  can_approve: boolean;
  /** You made the key of the hosted agent that proposed this, so another steward decides. You may still turn it down. */
  needs_another_steward?: boolean;
  /** "web": directives, mandatory, BU/firm and private-side items are approved here, never by an assistant. */
  approve_via: "web" | "mcp_or_web";
  web_url: string;
}

/** An item that merged automatically in one of the caller's units (revert via the change-set route). */
export interface CurationAutoMergeDTO {
  id: string;
  kind: string;
  summary: string;
  change_set_id: string;
  title: string;
  author_id?: string;
  author_name?: string;
  source?: string;
  merged_at?: string | null;
  created_at?: string;
  status?: string;
  reverted_by_change_id?: string | null;
  reason_codes?: string[];
  web_url: string;
}

export interface CurationConflictDTO {
  id: string;
  /** "conflict" (detector) or "conflict_set" (open conflict between competing claims) */
  kind: string;
  summary?: string;
  source_refs?: Array<{ id: string; kind: string }>;
  scope?: string;
}

export interface CurationInboxDTO {
  suggestions: CurationSuggestionDTO[];
  awaiting_approval: CurationAwaitingDTO[];
  conflicts: CurationConflictDTO[];
  recent_auto_merges: CurationAutoMergeDTO[];
}

export interface SuggestionActionResultDTO {
  id: string;
  status: string;
  snooze_until?: string;
  result?: { outcome: "auto_merged" | "awaiting" | "rejected"; change_set_id?: string; approvers?: string[]; reasons?: string[] };
}

export type SuggestionAction = "accept" | "dismiss" | "snooze";

// ---------------------------------------------------------------------------
// Proposals from assistants (ADR-017)
// ---------------------------------------------------------------------------

export interface GuideDTO {
  id: string;
  title: string;
  markdown: string;
  wall_side: string;
  topics: string[];
}

/** A change this person sent, without its items. */
export type SentChangeDTO = Omit<ChangeSetDTO, "items"> & { item_count: number };

export interface ProposalSummaryDTO {
  proposal_id: string;
  status: "waiting_for_you" | "saving";
  title: string;
  skill: string;
  created_at: string;
  expires_at: string;
  item_count: number;
}

export interface ProposalItemDTO {
  key: string;
  kind: string;
  to: string;
  /** "ready" while the person can decide it; afterwards saved, waiting_for_steward, declined, failed and so on. */
  status: string;
  label?: string;
  reasons?: string[];
  change_set_id?: string;
  title?: string;
  text?: string;
  before?: string | null;
  redline?: RedlineSegment[] | null;
  reason?: string;
  evidence?: string;
  /** Words the lake found on the page the assistant named. */
  proof?: { quote: string; id: string; title: string; page: string } | null;
  fields?: Record<string, unknown>;
  is_record?: boolean;
  can_edit?: boolean;
  readers?: string;
  next_step?: string;
  personal?: boolean;
  notes?: string[];
}

export interface ProposalDTO {
  proposal_id: string;
  title: string;
  reason: string;
  skill: string;
  status: string;
  created_at: string;
  expires_at: string;
  version: string;
  items: ProposalItemDTO[];
}

export interface ProposalDecision {
  key: string;
  include: boolean;
  title?: string;
  text?: string;
  fields?: Record<string, unknown>;
}

export interface UsagePageDTO {
  key: string;
  title: string;
  entity_type: string;
  reads: number;
  by_people: number;
  by_assistants: number;
  /** Times it was near the top of someone's search results. */
  seen: number;
  changed: string;
  /** Not changed for a long time. */
  old: boolean;
  why?: "passed_over" | "no_way_in";
}

export interface UsageDTO {
  days: number;
  side: WallSideName;
  counting_since: string | null;
  pages: {
    total: number;
    opened: number;
    too_new: number;
    /** Pages too few counted people can open. */
    not_counted: number;
    reads_by_people: number;
    reads_by_assistants: number;
    used: UsagePageDTO[];
    hard_to_find: UsagePageDTO[];
    hard_to_find_total: number;
    not_needed: UsagePageDTO[];
    not_needed_total: number;
  };
  searches: {
    total: number;
    by_people: number;
    by_assistants: number;
    nothing: number;
    partial: number;
    unopened: number;
    opened: number;
  };
  topics: Array<{ id: string; title: string; people: number; missed: number }>;
  teams: Array<{ name: string; searches: number; missed: number }>;
}

/** Something a hosted agent found, for the stewards of the unit it looks after (ADR-020). */
export interface AgentFindingDTO {
  id: string;
  kind: string;
  title: string;
  unit_id: string;
  unit_name: string;
  agent_name: string;
  wall_side: WallSideName;
  created_at: string;
  about: Array<{ id: string; title: string; page: string | null; changed: boolean }>;
  /** What it is about has changed since, so its words are no longer shown. */
  changed: boolean;
  summary: string;
  evidence: Array<{ id: string; quote: string }>;
}

export interface AgentKeyDTO {
  key_id: string;
  created_by: string;
  created_at: string;
  expires_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
  status: "active" | "stopped" | "expired" | "revoked";
  why: string | null;
}

/** The parts of JSON Schema that tool inputs use. */
export interface JsonSchema {
  type?: string;
  description?: string;
  default?: unknown;
  enum?: unknown[];
  const?: unknown;
  anyOf?: JsonSchema[];
  items?: JsonSchema;
  properties?: Record<string, JsonSchema>;
  required?: string[];
}

export interface ToolDTO {
  name: string;
  title: string;
  description: string;
  annotations: { title: string; readOnlyHint: boolean; destructiveHint: boolean; idempotentHint: boolean; openWorldHint: boolean };
  group: "read" | "notes" | "changes";
  /** False when the firm switched it off for assistants. */
  on: boolean;
  /** What a hosted agent must be allowed to do before it can call this. */
  needs: "report" | "fix" | "review" | null;
  input_schema: JsonSchema;
  examples: unknown[];
  /** The same thing over plain HTTP. */
  http?: string[];
}

export type ToolsDTO = Record<"assistants" | "agents", { path: string; tools: ToolDTO[] }>;

export interface AgentDTO {
  agent_id: string;
  name: string;
  unit_id: string;
  unit_name: string;
  wall_side: WallSideName;
  may: Array<"report" | "fix" | "review">;
  open_limit: number;
  open_items: number;
  last_run: string | null;
  resting_until: string | null;
  keys: AgentKeyDTO[];
}

export interface NewAgentKeyDTO {
  agent_id: string;
  name: string;
  unit_id: string;
  key_id: string;
  expires_at: string;
  /** Shown once. */
  key: string;
}

export interface AgentLogDTO {
  at: string;
  agent_id: string;
  unit_id: string;
  run_id: string | null;
  action: string;
  target: string;
  outcome: string;
}
