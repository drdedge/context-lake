"""Tables of the store. Bump SCHEMA_VERSION when a table, column or stored value changes."""

from __future__ import annotations

from sqlalchemy import Boolean, Column, Float, Index, Integer, MetaData, Table

from context_storage.columns import String, Text

# ---------------------------------------------------------------------------
# Portable SQLAlchemy Core Schema (SQLite / SQL Server / Postgres compatible)
# ---------------------------------------------------------------------------

metadata = MetaData()

#: Columns added to ``topics`` in version 7: (name, type, default for existing rows).
TOPIC_COLUMNS_7 = (("description", Text, ""), ("hierarchy", String(128), "topics"), ("position", Integer, "0"), ("managed", Integer, "0"))

t_system_epochs = Table(
    "system_epochs",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("data_epoch", Integer, nullable=False, default=1),
    Column("policy_epoch", Integer, nullable=False, default=1),
    Column("updated_at", String(64), nullable=False),
    Column("last_reason", Text, nullable=True),
    Column("last_actor", String(128), nullable=True),
)

t_revoked_principals = Table(
    "revoked_principals",
    metadata,
    Column("user_id", String(128), primary_key=True),
    Column("reason", Text, nullable=False),
    Column("actor", String(128), nullable=False),
    Column("revoked_at", String(64), nullable=False),
)

t_entities = Table(
    "entities",
    metadata,
    Column("entity_id", String(128), primary_key=True),
    Column("entity_type", String(64), nullable=False, index=True),
    Column("canonical_key", String(256), nullable=False, unique=True, index=True),
    Column("display_name", String(512), nullable=False),
    Column("aliases_json", Text, nullable=False),
    Column("description", Text, nullable=False),
    Column("owner_group", String(128), nullable=False),
    Column("wall_side", String(32), nullable=False, index=True),
    Column("read_acl_groups_json", Text, nullable=False),
    Column("write_acl_groups_json", Text, nullable=False),
    Column("attributes_json", Text, nullable=False),
    Column("status", String(32), nullable=False),
    Column("created_at", String(64), nullable=False),
    Column("updated_at", String(64), nullable=False),
    # Deduplicated (wall_side, read groups) set, so reads filter by access inside the query (ADR-008)
    Column("acl_set_id", Integer, nullable=True, index=True),
)

t_entity_identifiers = Table(
    "entity_identifiers",
    metadata,
    Column("id", String(128), primary_key=True),
    Column("entity_id", String(128), nullable=False, index=True),
    Column("scheme", String(64), nullable=False, index=True),
    Column("identifier_value", String(256), nullable=False, index=True),
    Column("authority", String(128), nullable=False),
    Column("is_primary", Boolean, nullable=False),
    Column("valid_from", String(64), nullable=False),
    Column("valid_to", String(64), nullable=True),
    Column("recorded_at", String(64), nullable=False),
    Column("superseded_at", String(64), nullable=True),
)

t_entity_lineage_events = Table(
    "entity_lineage_events",
    metadata,
    Column("event_id", String(128), primary_key=True),
    Column("source_entity_id", String(128), nullable=False, index=True),
    Column("target_entity_id", String(128), nullable=False, index=True),
    Column("event_type", String(64), nullable=False),
    Column("effective_date", String(64), nullable=False),
    Column("recorded_at", String(64), nullable=False),
    Column("summary", Text, nullable=False),
    Column("evidence_uri", Text, nullable=True),
    Column("evidence_acl_groups_json", Text, nullable=False),
    Column("wall_side", String(32), nullable=False),
    Column("read_acl_groups_json", Text, nullable=False),
)

t_positions = Table(
    "positions",
    metadata,
    Column("position_id", String(128), primary_key=True),
    Column("vehicle_entity_id", String(128), nullable=False, index=True),
    Column("instrument_entity_id", String(128), nullable=False, index=True),
    Column("issuer_entity_id", String(128), nullable=False, index=True),
    Column("position_type", String(64), nullable=False),
    Column("quantity", Float, nullable=True),
    Column("market_value", Float, nullable=True),
    Column("currency", String(16), nullable=False),
    Column("weight_bps", Float, nullable=True),
    Column("as_of_date", String(32), nullable=False),
    Column("recorded_at", String(64), nullable=False),
    Column("source_system", String(128), nullable=False),
    Column("wall_side", String(32), nullable=False),
    Column("read_acl_groups_json", Text, nullable=False),
)

t_coverages = Table(
    "coverages",
    metadata,
    Column("coverage_id", String(128), primary_key=True),
    Column("analyst_entity_id", String(128), nullable=False, index=True),
    Column("issuer_entity_id", String(128), nullable=False, index=True),
    Column("coverage_role", String(64), nullable=False),
    Column("coverage_status", String(32), nullable=False, index=True),
    Column("valid_from", String(64), nullable=False),
    Column("valid_to", String(64), nullable=True),
    Column("wall_side", String(32), nullable=False),
    Column("read_acl_groups_json", Text, nullable=False),
)

t_skill_bindings = Table(
    "skill_bindings",
    metadata,
    Column("binding_id", String(128), primary_key=True),
    Column("skill_entity_id", String(128), nullable=False, index=True),
    Column("target_entity_id", String(128), nullable=False, index=True),
    Column("mapping_purpose", String(128), nullable=False),
    Column("read_mode", String(64), nullable=False),
    Column("required_predicates_json", Text, nullable=False),
    Column("active", Boolean, nullable=False),
)


t_claims = Table(
    "claims",
    metadata,
    Column("claim_id", String(128), primary_key=True),
    Column("subject_id", String(128), nullable=False, index=True),
    Column("predicate", String(128), nullable=False, index=True),
    Column("object_value", Text, nullable=False),
    Column("object_entity_id", String(128), nullable=True, index=True),
    Column("context_purpose", String(128), nullable=False, index=True),
    Column("scope_type", String(32), nullable=False, index=True),
    Column("scope_id", String(256), nullable=False),
    Column("channel", String(32), nullable=False),
    Column("epistemic_status", String(64), nullable=False, index=True),
    Column("kind", String(64), nullable=True),
    Column("is_mandatory", Boolean, nullable=False),
    Column("facets_json", Text, nullable=False),
    Column("provenance_json", Text, nullable=False),
    Column("wall_side", String(32), nullable=False, index=True),
    Column("acl_json", Text, nullable=False),
    Column("valid_from", String(64), nullable=False, index=True),
    Column("valid_to", String(64), nullable=True),
    Column("recorded_at", String(64), nullable=False, index=True),
    Column("superseded_at", String(64), nullable=True),
    Column("superseded_by", String(128), nullable=True),
    Column("created_by", String(128), nullable=False),
    Column("acl_set_id", Integer, nullable=True, index=True),
)
# Every session starts by asking for the rules, which are a few among very many facts
ix_claims_channel_scope = Index("ix_claims_channel_scope", t_claims.c.channel, t_claims.c.scope_type)

t_conflict_sets = Table(
    "conflict_sets",
    metadata,
    Column("conflict_set_id", String(128), primary_key=True),
    Column("subject_id", String(128), nullable=False, index=True),
    Column("predicate", String(128), nullable=False),
    Column("context_purpose", String(128), nullable=False),
    Column("scope_type", String(32), nullable=False),
    Column("scope_id", String(256), nullable=False),
    Column("status", String(32), nullable=False, index=True),
    Column("winning_claim_id", String(128), nullable=True),
    Column("resolution_rationale", Text, nullable=True),
    Column("resolved_by", String(128), nullable=True),
    Column("resolved_at", String(64), nullable=True),
    Column("created_at", String(64), nullable=False),
    Column("summary", Text, nullable=False),
)

t_conflict_set_members = Table(
    "conflict_set_members",
    metadata,
    Column("conflict_set_id", String(128), primary_key=True),
    Column("claim_id", String(128), primary_key=True),
)

t_topics = Table(
    "topics",
    metadata,
    Column("topic_id", String(128), primary_key=True),
    Column("slug", String(128), nullable=False, unique=True, index=True),
    Column("pref_label", String(256), nullable=False),
    Column("alt_labels_json", Text, nullable=False),
    Column("broader_topic_id", String(128), nullable=True),
    Column("narrower_topic_ids_json", Text, nullable=False),
    Column("related_topic_ids_json", Text, nullable=False),
    Column("topic_kind", String(64), nullable=False),
    Column("merged_into_topic_id", String(128), nullable=True),
    Column("owner_group", String(128), nullable=False),
    Column("status", String(32), nullable=False),
    *(Column(name, kind, nullable=False, server_default=default) for name, kind, default in TOPIC_COLUMNS_7),
)

t_topic_attachments = Table(
    "topic_attachments",
    metadata,
    Column("attachment_id", String(128), primary_key=True),
    Column("topic_id", String(128), nullable=False, index=True),
    Column("target_type", String(64), nullable=False),
    Column("target_id", String(128), nullable=False, index=True),
    Column("attachment_source", String(32), nullable=False),
    Column("confidence", Float, nullable=False),
    Column("wall_side", String(32), nullable=False),
    Column("read_acl_groups_json", Text, nullable=False),
)

t_knowledge_items = Table(
    "knowledge_items",
    metadata,
    Column("item_id", String(128), primary_key=True),
    Column("knowledge_kind", String(64), nullable=False, index=True),
    Column("display_name", String(512), nullable=False),
    Column("slug", String(256), nullable=False),
    Column("source_path", Text, nullable=False),
    Column("body_markdown", Text, nullable=False),
    Column("wall_side", String(32), nullable=False),
    Column("read_acl_groups_json", Text, nullable=False),
    Column("write_acl_groups_json", Text, nullable=False),
    Column("topics_json", Text, nullable=False),
    Column("related_entities_json", Text, nullable=False),
    Column("metadata_json", Text, nullable=False),
    Column("content_sha256", String(128), nullable=True),
    Column("valid_from", String(64), nullable=False),
    Column("recorded_at", String(64), nullable=False),
    Column("okf_version", String(16), nullable=False),
)

t_personal_memories = Table(
    "personal_memories",
    metadata,
    Column("memory_id", String(128), primary_key=True),
    Column("user_id", String(128), nullable=False, index=True),
    Column("scope_type", String(32), nullable=False),
    Column("skill_id", String(128), nullable=True),
    Column("key", String(256), nullable=False),
    Column("content", Text, nullable=False),
    Column("tags_json", Text, nullable=False),
    Column("linked_entity_ids_json", Text, nullable=False),
    Column("linked_topic_ids_json", Text, nullable=False),
    Column("created_at", String(64), nullable=False),
    Column("updated_at", String(64), nullable=False),
    # {memory_type, description, origin, external_key} (WP4.1)
    Column("meta_json", Text, nullable=False, server_default="{}"),
)

t_api_tokens = Table(
    "api_tokens",
    metadata,
    Column("token_id", String(64), primary_key=True),
    Column("user_id", String(128), nullable=False, index=True),
    Column("name", String(256), nullable=False),
    Column("secret_sha256", String(64), nullable=False),
    Column("created_at", String(64), nullable=False),
    Column("expires_at", String(64), nullable=True),
    Column("last_used_at", String(64), nullable=True),
    Column("revoked_at", String(64), nullable=True),
)

# Who may view what without being in the organisation file's unit for it (context_core.access).
# Rows are never deleted: an ended assignment keeps who gave it, who ended it and when.
t_viewer_assignments = Table(
    "viewer_assignments",
    metadata,
    Column("assignment_id", String(64), primary_key=True),
    Column("person", String(256), nullable=False, index=True),  # sign-in name, lower case
    Column("as_member", Boolean, nullable=False),  # in the organisation file when assigned
    Column("target_type", String(16), nullable=False),  # unit | topic
    Column("target_id", String(128), nullable=False, index=True),
    Column("note", Text, nullable=False),
    Column("assigned_by", String(128), nullable=False),
    Column("assigned_at", String(64), nullable=False),
    Column("expires_at", String(64), nullable=True),
    Column("ended_by", String(128), nullable=True),
    Column("ended_at", String(64), nullable=True),
)

# Bump when a table/column is added; _ensure_columns covers additive column changes (no Alembic).
# 3: curation_suggestions (context_storage.curation_store).
# 4: project_convention and skill_convention become convention.
# 5: viewer_assignments.
# 6: proposals.
# 7: description, hierarchy, position and managed on topics (ADR-018).
# 8: usage_pages and usage_searches (ADR-019).
# 9: usage_topics.
# 10: agent_keys, agent_findings and agent_log (ADR-020).
SCHEMA_VERSION = 10

# What assistants asked to change, until the person they work for decides (context_core.proposals).
t_proposals = Table(
    "proposals",
    metadata,
    Column("proposal_id", String(64), primary_key=True),
    Column("user_id", String(128), nullable=False, index=True),
    Column("status", String(16), nullable=False),
    Column("rev", Integer, nullable=False),
    Column("body_json", Text, nullable=False),
    Column("created_at", String(64), nullable=False),
    Column("updated_at", String(64), nullable=False),
    Column("expires_at", String(64), nullable=False),
)

# Daily totals of reads and searches, by team: never a person, and never the words of a search (context_core.usage).
t_usage_pages = Table(
    "usage_pages",
    metadata,
    Column("day", String(10), primary_key=True),
    Column("page", String(256), primary_key=True),
    Column("unit_id", String(128), primary_key=True),
    Column("wall_side", String(32), primary_key=True),
    Column("via", String(16), primary_key=True),  # people | assistants
    Column("reads", Integer, nullable=False),
    Column("seen", Integer, nullable=False),  # times it was near the top of someone's search results
)

t_usage_searches = Table(
    "usage_searches",
    metadata,
    Column("day", String(10), primary_key=True),
    Column("unit_id", String(128), primary_key=True),
    Column("wall_side", String(32), primary_key=True),
    Column("via", String(16), primary_key=True),
    Column("outcome", String(16), primary_key=True),  # nothing | partial | unopened | opened
    Column("searches", Integer, nullable=False),
)

# Hosted agents (context_core.agents). A key lets one agent work for one unit; only its hash is kept.
t_agent_keys = Table(
    "agent_keys",
    metadata,
    Column("key_id", String(64), primary_key=True),
    Column("secret_sha256", String(64), nullable=False),
    Column("agent_id", String(64), nullable=False),
    Column("unit_id", String(128), nullable=False, index=True),
    Column("created_by", String(128), nullable=False),
    Column("created_email", String(256), nullable=False),
    Column("created_at", String(64), nullable=False),
    Column("expires_at", String(64), nullable=False),
    Column("last_used_at", String(64), nullable=True),
    Column("revoked_at", String(64), nullable=True),
    Column("revoked_by", String(128), nullable=True),
)

# What agents think a steward should look at. The side is a column of its own, so that no read can forget it.
t_agent_findings = Table(
    "agent_findings",
    metadata,
    Column("finding_id", String(64), primary_key=True),
    Column("agent_id", String(64), nullable=False),
    Column("unit_id", String(128), nullable=False, index=True),
    Column("wall_side", String(32), nullable=False),
    Column("kind", String(32), nullable=False),
    Column("status", String(16), nullable=False, index=True),  # open | done | dismissed | closed
    Column("body_json", Text, nullable=False),
    Column("created_at", String(64), nullable=False),
    Column("decided_at", String(64), nullable=True),
    Column("decided_by", String(128), nullable=True),
)

# What each agent did: ids and outcomes, never text.
t_agent_log = Table(
    "agent_log",
    metadata,
    Column("log_id", String(64), primary_key=True),
    Column("at", String(64), nullable=False, index=True),
    Column("agent_id", String(64), nullable=False),
    Column("unit_id", String(128), nullable=False, index=True),
    Column("wall_side", String(32), nullable=False),
    Column("run_id", String(64), nullable=True, index=True),
    Column("action", String(32), nullable=False),
    Column("target", String(512), nullable=False),
    Column("outcome", String(64), nullable=False),
)

# Public-side searches that named one of the firm's own topics, by week and for the whole firm: no team is kept.
t_usage_topics = Table(
    "usage_topics",
    metadata,
    Column("week", String(10), primary_key=True),  # its Monday
    Column("topic_id", String(128), primary_key=True),
    Column("outcome", String(16), primary_key=True),
    Column("people", Integer, nullable=False),
)

t_curation_suggestions = Table(
    "curation_suggestions",
    metadata,
    Column("suggestion_id", String(64), primary_key=True),
    Column("kind", String(32), nullable=False, index=True),
    Column("fingerprint", String(128), nullable=False, unique=True),
    Column("target_type", String(16), nullable=False),  # user | unit
    Column("target_id", String(256), nullable=False, index=True),
    Column("payload_json", Text, nullable=False),
    Column("status", String(16), nullable=False, index=True),
    Column("snooze_until", String(64), nullable=True),
    Column("created_at", String(64), nullable=False),
    Column("updated_at", String(64), nullable=False),
)

t_personal_watchlists = Table(
    "personal_watchlists",
    metadata,
    Column("user_id", String(128), primary_key=True),
    Column("entity_ids_json", Text, nullable=False),
    Column("topic_ids_json", Text, nullable=False),
    Column("source_ids_json", Text, nullable=False),
    Column("updated_at", String(64), nullable=False),
)

t_receipts = Table(
    "receipts",
    metadata,
    Column("receipt_id", String(128), primary_key=True),
    Column("principal_id", String(128), nullable=False, index=True),
    Column("payload_json", Text, nullable=False),
    Column("created_at", String(64), nullable=False),
)

# Steward-editable vocabularies: entity types, identifier schemes, predicates, tag values (ADR-008)
t_vocab_terms = Table(
    "vocab_terms",
    metadata,
    Column("term_id", String(320), primary_key=True),
    Column("vocab", String(64), nullable=False, index=True),
    Column("key", String(256), nullable=False),
    Column("label", String(512), nullable=False),
    Column("parent_key", String(256), nullable=True),
    Column("description", Text, nullable=False),
    Column("aliases_json", Text, nullable=False),
    Column("status", String(32), nullable=False, index=True),
    Column("merged_into_key", String(256), nullable=True),
    Column("attributes_json", Text, nullable=False),
    Column("owner_group", String(128), nullable=False),
    Column("created_by", String(128), nullable=False),
    Column("created_at", String(64), nullable=False),
    Column("updated_at", String(64), nullable=False),
)

# One row per distinct (wall_side, read groups) combination. Records point at it with acl_set_id,
# and a caller's readable sets are found with one indexed join on their groups (ADR-008).
t_acl_sets = Table(
    "acl_sets",
    metadata,
    Column("acl_set_id", Integer, primary_key=True, autoincrement=True),
    Column("signature", String(1024), nullable=False, unique=True),
    Column("wall_side", String(32), nullable=False, index=True),
)

t_acl_set_groups = Table(
    "acl_set_groups",
    metadata,
    Column("acl_set_id", Integer, primary_key=True),
    Column("group_name", String(256), primary_key=True, index=True),
)
