"""Curation suggestion kinds, shared by the detectors (context_core.curation) and the store."""

from __future__ import annotations

#: Kinds produced by the detectors. Open rows of these kinds are pruned when no longer detected.
DERIVED_KINDS = frozenset(
    {
        "promote_corroborated",
        "promote_feedback",
        "already_covered",
        "roll_up",
        "share_procedure",
        "roll_up_procedure",
        "demote",
        "conflict",
        "origin_retracted",
        "shadowed",
    }
)
#: Inbox notification for a unit's stewards when something auto-merged into their layer (not derived).
NOTIFICATION_KIND = "auto_merged"
