"""Fail-closed PolicyEngine, MNPI wall barriers, viewer assignments, demo personas and URI hygiene (ADR-003)."""

from __future__ import annotations

import ipaddress
import json
import os
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from cachetools import TTLCache

from context_core.compression import to_posix_path
from context_core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    DirectoryUnavailableError,
    SurfacePolicyError,
    ValidationError,
)
from context_core.models import (
    clone_model,
    REDACTED_EVIDENCE_LABEL,
    ActorMode,
    ChannelMode,
    Claim,
    Entity,
    EntityLineageEvent,
    Principal,
    TopicAttachment,
    WallSide,
)
from context_core.org import FIRM_ALL_GROUP

# Sensitive query parameter names stripped before storage/logging/serialization (ADR-003 §5, ADR-004 §1)
_SENSITIVE_QUERY_KEYS = frozenset(
    {
        "token",
        "access_token",
        "id_token",
        "refresh_token",
        "key",
        "apikey",
        "api_key",
        "sig",
        "signature",
        "secret",
        "password",
        "passwd",
        "auth",
        "authorization",
        "sv",
        "se",
        "sp",
        "sr",
        "st",
        "spr",
        "ss",
        "srt",
    }
)

_FORBIDDEN_SSRF_SCHEMES = frozenset({"file", "gopher", "ftp", "dict", "ldap", "ldaps", "tftp", "jar"})
_ALLOWED_URI_SCHEMES = frozenset({"", "https", "http", "s3", "dataroom", "okf", "context", "gs", "azblob"})


def sanitize_uri_secrets(uri: str | None) -> str | None:
    """Strip credential/SAS/presigned query parameters from any URI while preserving POSIX path."""
    if uri is None:
        return None
    raw = to_posix_path(uri.strip())
    if not raw or "?" not in raw:
        return raw
    parsed = urlparse(raw)
    if not parsed.query:
        return raw
    kept_pairs: list[tuple[str, str]] = []
    for k, v in parse_qsl(parsed.query, keep_blank_values=True):
        kl = k.lower()
        if kl in _SENSITIVE_QUERY_KEYS or kl.startswith("x-amz-") or kl.startswith("x-goog-"):
            continue
        kept_pairs.append((k, v))
    clean_query = urlencode(kept_pairs, doseq=True)
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, clean_query, parsed.fragment))


def validate_no_ssrf(uri: str | None) -> str | None:
    """Validate that a URI does not target loopback, link-local/cloud metadata, private IPs, or dangerous schemes."""
    if uri is None:
        return None
    cleaned = sanitize_uri_secrets(uri)
    assert cleaned is not None
    if not cleaned:
        return cleaned

    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if len(scheme) == 1 and scheme.isalpha() and cleaned[1:2] == ":":
        raise ValidationError(f"Blocked forbidden local filesystem path: {cleaned}")
    if cleaned.startswith("/") or cleaned.startswith(".."):
        raise ValidationError(f"Blocked forbidden absolute/traversal path: {cleaned}")
    if scheme in _FORBIDDEN_SSRF_SCHEMES:
        raise ValidationError(f"Blocked forbidden URI scheme: {scheme}")
    if scheme and scheme not in _ALLOWED_URI_SCHEMES:
        raise ValidationError(f"Unsupported URI scheme: {scheme}")

    if scheme in ("http", "https"):
        host = (parsed.hostname or "").strip().lower()
        if not host:
            raise ValidationError("HTTP(S) URI missing host")
        if host in ("localhost", "localhost.localdomain", "metadata.google.internal", "metadata"):
            raise ValidationError(f"Blocked SSRF host: {host}")
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip is not None:
            if (
                ip.is_loopback
                or ip.is_link_local
                or ip.is_private
                or ip.is_reserved
                or ip.is_multicast
                or ip.is_unspecified
            ):
                raise ValidationError(f"Blocked SSRF IP address: {host}")
    return cleaned


def wall_allows(principal_wall: WallSide | str, record_wall: WallSide | str) -> bool:
    """Enforce the ADR-003 §2 wall_side information-barrier matrix."""
    pw = principal_wall.value if isinstance(principal_wall, WallSide) else str(principal_wall)
    rw = record_wall.value if isinstance(record_wall, WallSide) else str(record_wall)
    if pw == WallSide.above_the_wall.value:
        return True
    if pw == WallSide.private_side.value:
        return rw in (WallSide.public_side.value, WallSide.private_side.value)
    return rw == WallSide.public_side.value


_WALL_RANK = {"public_side": 0, "private_side": 1, "above_the_wall": 2}


def most_restrictive_wall(*walls: WallSide | str) -> WallSide:
    return WallSide(max((getattr(w, "value", w) for w in walls), key=lambda v: _WALL_RANK.get(v, 0)))


def _groups_match(principal: Principal, wall_side: WallSide | str, read_acl_groups: Iterable[str]) -> bool:
    """Any-of group match. Groups held through a viewer assignment open public-side records only."""
    public = str(getattr(wall_side, "value", wall_side)) == WallSide.public_side.value
    groups = principal.groups if public else principal.own_groups
    return bool(groups.intersection(read_acl_groups))


def _topic_viewer_match(
    principal: Principal, record_ids: Iterable[str], wall_side: WallSide | str, read_acl_groups: Iterable[str]
) -> bool:
    """A topic assignment opens firm-wide, public-side records filed under the topic, and nothing narrower."""
    return (
        str(getattr(wall_side, "value", wall_side)) == WallSide.public_side.value
        and FIRM_ALL_GROUP in read_acl_groups
        and bool(principal.viewer_record_ids.intersection(record_ids))
    )


class PolicyEngine:
    """Authoritative fail-closed PolicyPort implementation (ADR-003)."""

    def is_memory_allowed(self, principal: Principal) -> bool:
        """Personal memory & user/user_x_skill claims are enabled ONLY for active OBO direct sessions."""
        if principal.revoked or principal.viewer_only:
            return False
        return principal.actor_mode == "obo" and principal.channel_mode == "direct"

    def can_read_record(
        self,
        principal: Principal,
        *,
        wall_side: WallSide | str,
        read_acl_groups: list[str] | frozenset[str] | set[str],
        record_id: str | None = None,
    ) -> bool:
        """Generic fail-closed record-level check (wall_side barrier + group intersection + not revoked)."""
        if principal.revoked:
            return False
        if not wall_allows(principal.wall_side, wall_side):
            return False
        if not read_acl_groups:
            return False
        return _groups_match(principal, wall_side, read_acl_groups) or (
            record_id is not None and _topic_viewer_match(principal, (record_id,), wall_side, read_acl_groups)
        )

    def can_read_attachment(self, principal: Principal, att: TopicAttachment) -> bool:
        """A topic link: readable on its own ACL, or by a viewer of that topic who may read what it points to."""
        if self.can_read_record(principal, wall_side=att.wall_side, read_acl_groups=att.read_acl_groups):
            return True
        return att.topic_id in principal.viewer_topic_ids and self.can_read_record(
            principal, wall_side=att.wall_side, read_acl_groups=att.read_acl_groups, record_id=att.target_id
        )

    def can_read_entity(self, principal: Principal, entity: Entity) -> bool:
        return self.can_read_record(
            principal,
            wall_side=entity.wall_side,
            read_acl_groups=entity.read_acl_groups,
            record_id=entity.entity_id,
        )

    def hides_entity(self, principal: Principal, entity: Entity) -> bool:
        """True when even the page's existence must stay unknown to the caller.

        Pages of teams and business units come from the organisation file, whose names are not secret.
        """
        return not self.can_read_entity(principal, entity) and not entity.canonical_key.startswith("unit:")

    def can_read_claim(self, principal: Principal, claim: Claim) -> bool:
        if principal.revoked:
            return False
        if claim.scope_type in ("user", "user_x_skill"):
            if not self.is_memory_allowed(principal):
                return False
            if claim.scope_type == "user" and claim.scope_id != principal.user_id:
                return False
            if claim.scope_type == "user_x_skill" and not claim.scope_id.startswith(f"{principal.user_id}:"):
                return False
        if not wall_allows(principal.wall_side, claim.acl.wall_side):
            return False
        if not claim.acl.read_acl_groups:
            return False
        return _groups_match(principal, claim.acl.wall_side, claim.acl.read_acl_groups) or _topic_viewer_match(
            principal, (claim.claim_id, claim.subject_id), claim.acl.wall_side, claim.acl.read_acl_groups
        )

    def can_read_evidence(self, principal: Principal, claim: Claim) -> bool:
        if not self.can_read_claim(principal, claim):
            return False
        ev_groups = claim.acl.evidence_acl_groups
        if not ev_groups:
            return True
        return _groups_match(principal, claim.acl.wall_side, ev_groups)

    def sanitize_claim_for_principal(self, principal: Principal, claim: Claim) -> Claim | None:
        """Return caller-safe deep copy of claim with server-side evidence redaction, or None if unauthorized."""
        if not self.can_read_claim(principal, claim):
            return None
        sanitized = clone_model(claim)
        if self.can_read_evidence(principal, claim):
            sanitized.evidence_redacted = False
            sanitized.evidence_redaction_label = None
            sanitized.evidence_request_group = None
            if sanitized.provenance.evidence_uri:
                sanitized.provenance.evidence_uri = sanitize_uri_secrets(sanitized.provenance.evidence_uri)
        else:
            sanitized.provenance.evidence_uri = None
            sanitized.provenance.excerpt = None
            sanitized.provenance.span_locator = None
            sanitized.evidence_redacted = True
            sanitized.evidence_redaction_label = REDACTED_EVIDENCE_LABEL
            sanitized.evidence_request_group = (
                claim.acl.evidence_acl_groups[0] if claim.acl.evidence_acl_groups else "compliance-oversight"
            )
        return sanitized

    def sanitize_lineage_for_principal(
        self, principal: Principal, event: EntityLineageEvent
    ) -> EntityLineageEvent | None:
        """Filter and redact lineage event evidence URI when evidence_acl_groups fails."""
        if not self.can_read_record(
            principal, wall_side=event.wall_side, read_acl_groups=event.read_acl_groups
        ):
            return None
        sanitized = clone_model(event)
        ev_groups = event.evidence_acl_groups
        if ev_groups and not _groups_match(principal, event.wall_side, ev_groups):
            sanitized.evidence_uri = None
            sanitized.evidence_redacted = True
            sanitized.evidence_redaction_label = REDACTED_EVIDENCE_LABEL
        else:
            sanitized.evidence_redacted = False
            sanitized.evidence_redaction_label = None
            if sanitized.evidence_uri:
                sanitized.evidence_uri = sanitize_uri_secrets(sanitized.evidence_uri)
        return sanitized

    def authorize_write(
        self,
        principal: Principal,
        *,
        target_entity: Entity,
        scope_type: str,
        epistemic_status: str,
        force_supersede: bool,
        is_mandatory: bool = False,
        resolving_conflict: bool = False,
    ) -> None:
        """Enforce steward write RBAC, wall barriers, surface gating, and anti-poisoning quarantine."""
        if principal.revoked:
            raise AuthenticationError("Revoked principal cannot perform write operations")
        if principal.viewer_only:
            raise AuthorizationError("Viewers have read-only access")

        if scope_type in ("user", "user_x_skill"):
            if not self.is_memory_allowed(principal):
                raise SurfacePolicyError(
                    "Personal memory writes are disabled on shared channels and service identities"
                )
            if not self.can_read_entity(principal, target_entity):
                raise AuthorizationError("Caller lacks read access to target entity")
            return

        if not wall_allows(principal.wall_side, target_entity.wall_side):
            raise AuthorizationError("Information barrier prohibits writing across wall_side")

        if not self.can_read_entity(principal, target_entity):
            raise AuthorizationError("Caller lacks access to target entity")
        self.refuse_view_only(principal, target_entity.read_acl_groups)

        is_privileged = (
            epistemic_status == "approved_fact"
            or is_mandatory
            or force_supersede
            or resolving_conflict
        )
        if is_privileged:
            if not target_entity.write_acl_groups or not principal.own_groups.intersection(
                target_entity.write_acl_groups
            ):
                raise AuthorizationError(
                    "Steward write authorization required for approved_fact, mandatory directives, "
                    "force_supersede, or conflict resolution"
                )

    def refuse_view_only(self, principal: Principal, read_acl_groups: Iterable[str]) -> None:
        """Refuse a change to a record the caller can read only because they were assigned to view it."""
        groups = set(read_acl_groups)
        if principal.viewer_groups & groups and not principal.own_groups & groups:
            raise AuthorizationError("You can view this but not change it: your access here is read-only")

    def authorize_memory_access(self, principal: Principal, *, owner_user_id: str | None = None) -> None:
        """Enforce OBO + direct-channel surface gate and strict caller ownership for personal memory."""
        if principal.revoked:
            raise AuthenticationError("Revoked principal cannot access personal memory")
        if not self.is_memory_allowed(principal):
            raise SurfacePolicyError(
                "Personal memory and watchlists are automatically disabled in shared channels or service mode"
            )
        if owner_user_id is not None and owner_user_id != principal.user_id:
            raise AuthorizationError("Personal memory is strictly isolated to its owner")


# ---------------------------------------------------------------------------
# Demo personas (mock mode) and their group directory
# ---------------------------------------------------------------------------


class MockDirectoryGroupResolver:
    """Deterministic Entra >200-group overage resolver backed by fixtures/principals.json."""

    def __init__(
        self,
        principals_path: Path | str | None = None,
        *,
        cache_ttl_seconds: float = 60.0,
    ) -> None:
        self._cache: TTLCache[tuple[str, int], frozenset[str]] = TTLCache(
            maxsize=512, ttl=cache_ttl_seconds
        )
        self._directory: dict[str, frozenset[str]] = {}
        if principals_path is not None:
            self.load_from_file(Path(principals_path))


    def load_from_file(self, path: Path) -> None:
        doc = json.loads(path.read_text(encoding="utf-8"))
        for entry in doc.get("principals", []):
            uid = entry["user_id"]
            if entry.get("groups_overage"):
                core = list(entry.get("directory_core_groups", []))
                prefix = entry.get("directory_extra_group_prefix", "entra-sec-committee-")
                count = int(entry.get("directory_extra_group_count", 0))
                extra = [f"{prefix}{i:03d}" for i in range(1, count + 1)]
                self._directory[uid] = frozenset(core + extra)
            else:
                self._directory[uid] = frozenset(entry.get("groups", []))


    def resolve_groups(self, user_id: str, *, policy_epoch: int = 1) -> frozenset[str]:
        cache_key = (user_id, policy_epoch)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached
        if user_id not in self._directory:
            raise DirectoryUnavailableError(
                f"Entra group overage directory has no record for {user_id} (fail-closed)"
            )
        resolved = self._directory[user_id]
        self._cache[cache_key] = resolved
        return resolved


class PrincipalDirectory:
    """Loads seeded local mock personas and resolves principals cleanly for local dev and tests."""

    def __init__(
        self,
        principals_path: Path | str | None = None,
        *,
        group_resolver: MockDirectoryGroupResolver | None = None,
    ) -> None:
        self._raw_principals: dict[str, dict[str, Any]] = {}
        self.group_resolver = group_resolver or MockDirectoryGroupResolver()
        if principals_path is not None:
            self.load_from_file(Path(principals_path))


    def load_from_file(self, path: Path) -> None:
        doc = json.loads(path.read_text(encoding="utf-8"))
        self._raw_principals = {p["user_id"]: p for p in doc.get("principals", [])}
        self.group_resolver.load_from_file(path)

    def list_personas(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for p in self._raw_principals.values():
            result.append(
                {
                    "user_id": p["user_id"],
                    "display_name": p["display_name"],
                    "email": p["email"],
                    "role_summary": p.get("role_summary", ""),
                    "roles": list(p.get("roles", [])),
                    "wall_side": p["wall_side"],
                    "revoked": bool(p.get("revoked", False)),
                    "groups_overage": bool(p.get("groups_overage", False)),
                }
            )
        return result

    def is_outside_org(self, user_id: str) -> bool:
        """A demo persona who has signed in but is nobody's colleague: seen only what they are assigned."""
        return bool(self._raw_principals.get(user_id, {}).get("outside_org", False))

    def resolve_mock_principal(
        self,
        user_id: str,
        *,
        actor_mode: ActorMode = "obo",
        channel_mode: ChannelMode = "direct",
        force_overage: bool = False,
        policy_epoch: int = 1,
        revoked_override: bool | None = None,
    ) -> Principal:
        if os.environ.get("ENVIRONMENT", "").lower() == "production":
            raise AuthenticationError("AUTH_MODE=mock is prohibited when ENVIRONMENT=production")

        # Support synthetic service identity
        if actor_mode == "service" and user_id not in self._raw_principals:
            return Principal(
                user_id=user_id,
                display_name=f"Service Principal ({user_id})",
                email=f"{user_id.replace(':', '_')}@service.meridian.local",
                roles=frozenset({"service_runtime"}),
                groups=frozenset({"firm-all"}),
                wall_side=WallSide.public_side,
                auth_mode="local_mock",
                actor_mode="service",
                channel_mode=channel_mode,
                revoked=bool(revoked_override) if revoked_override is not None else False,
            )

        raw = self._raw_principals.get(user_id)
        if raw is None:
            raise AuthenticationError(f"Unknown mock principal: {user_id}")

        is_overage = bool(raw.get("groups_overage", False)) or force_overage
        groups_overage_resolved = False
        if is_overage:
            groups = self.group_resolver.resolve_groups(user_id, policy_epoch=policy_epoch)
            groups_overage_resolved = True
        else:
            groups = frozenset(raw.get("groups", []))

        revoked = bool(raw.get("revoked", False))
        if revoked_override is not None:
            revoked = revoked or revoked_override

        return Principal(
            user_id=raw["user_id"],
            display_name=raw["display_name"],
            email=raw["email"],
            roles=frozenset(raw.get("roles", [])),
            groups=groups,
            wall_side=WallSide(raw["wall_side"]),
            auth_mode="local_mock",
            actor_mode=actor_mode,
            channel_mode=channel_mode,
            revoked=revoked,
            groups_overage_resolved=groups_overage_resolved,
        )
