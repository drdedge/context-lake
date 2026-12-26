"""What a fact's evidence becomes when the fact is reworded (ADR-024)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from context_core.models import Claim, ClaimUpdateInput, Provenance
from context_core.small_fixes import misspellings


#: Put before a source line, so that whoever reads it knows whether anybody checked it.
UNCHECKED = "In the assistant's words, not checked: "
QUOTED = "Quoted from the lake: "


def without_label(excerpt: str | None) -> str:
    """A source line without the lake's own words in front, for searching."""
    return (excerpt or "").replace(UNCHECKED, "").replace(QUOTED, "")


def _tidied(text: str) -> list[str]:
    """The words, without case, spelling slips or the punctuation that ends them. Signs and decimal points stay."""
    words = [w.casefold().rstrip(".,;:!?") for w in text.split()]
    return [misspellings().get(w, w) for w in words if w]


def provenance_after(existing: Claim, patch: ClaimUpdateInput, versions: Iterable[Any] = ()) -> Provenance:
    """What a fact's provenance is once ``patch`` is saved. ``versions`` are its earlier ones, oldest first.

    New words need new evidence, so the old quotation, link and fingerprint go. Putting a spelling slip right keeps
    them, and going back to earlier words, as an undo does, brings back the evidence those words had. Evidence that
    is given replaces what was there, also when the words stay.
    """
    old = existing.provenance
    text = existing.object_value if patch.object_value is None else patch.object_value
    same = _tidied(str(text)) == _tidied(str(existing.object_value))
    if patch.evidence is None:
        if same:
            return old
        for v in reversed(list(versions)):
            if v.payload and v.payload.get("provenance") and _tidied(str(v.payload.get("object_value"))) == _tidied(str(text)):
                return Provenance.model_validate(v.payload["provenance"])
    return Provenance(
        source_system=old.source_system if same else "correction", excerpt=patch.evidence, origin_ref=old.origin_ref,
        origin_scope=old.origin_scope, promoted_by=old.promoted_by, suggestion_id=old.suggestion_id,
    )


__all__ = ["QUOTED", "UNCHECKED", "provenance_after", "without_label"]
