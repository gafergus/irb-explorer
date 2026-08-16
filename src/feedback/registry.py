"""``ElementType`` → ORM resolution.

``element_feedback`` is polymorphic on ``(element_type, element_id)``, so the
database cannot enforce that the target exists. This module is the mitigation:
one map, one resolver, and a test asserting every ``ElementType`` member has an
entry — the same auto-discovery discipline ``tests/telemetry/test_models.py``
uses for the content-free registry.

It also owns the two facts the rest of the feedback package branches on:

- **Is this element re-runnable?** Only where a
  ``(prompt_id, prompt_version, llm_call_id)`` triple exists. You cannot re-run
  a Jinja template or a pure function with a steer, and a button that pretends
  otherwise lies to the analyst.
- **Does this element have a catalog suggestion ID?** Only elements the SME
  ratified in ``corpus/suggestion_catalog.yaml`` may emit a content-free signal
  event. Stage 5 and letters have no entry, so feedback on them is captured
  locally and emits nothing.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from db.models import (
    Determination,
    ElementType,
    Finding,
    JurisdictionalCheck,
    ReviewCheck,
    Stipulation,
    TriageClassification,
)
from review.constants import REVIEW_CHECK_SUGGESTION_PREFIX


class ElementNotFound(LookupError):
    """The (element_type, element_id) pair resolves to no row."""


class ElementTypeUnsupported(ValueError):
    """The element type does not support the requested operation."""


@dataclass(frozen=True, slots=True)
class ElementSpec:
    """What the feedback package needs to know about one element type."""

    model: type
    #: Attribute on the row that identifies which check/gate it is, used to
    #: build the catalog suggestion id. None when the type is a singleton per
    #: submission (triage) or has no catalog entry at all.
    key_attr: str | None
    #: Prefix for the catalog suggestion id, or None when this element type has
    #: no SME-ratified catalog entry and therefore emits no signal.
    suggestion_prefix: str | None
    #: Fixed catalog suggestion id, for types that are not keyed per check.
    suggestion_id: str | None
    #: A steer-and-rerun is meaningful only when the element came from an LLM
    #: call we can repeat.
    rerunnable: bool


REGISTRY: dict[ElementType, ElementSpec] = {
    ElementType.JURISDICTIONAL_CHECK: ElementSpec(
        model=JurisdictionalCheck,
        key_attr="gate",
        suggestion_prefix="juris.gate.",
        suggestion_id=None,
        rerunnable=True,
    ),
    # `rerunnable` claimed True with no adapter behind it: the UI offered the
    # steer checkbox and the server then raised SteerNotSupportedError, so
    # ticking it produced an error instead of a re-run. False is what is
    # actually true today — feedback on a triage classification is captured,
    # not acted on. `test_rerunnable_flags_match_the_adapters` pins this to
    # `service._STEER_ADAPTERS` so the two cannot disagree again.
    ElementType.TRIAGE_CLASSIFICATION: ElementSpec(
        model=TriageClassification,
        key_attr=None,
        suggestion_prefix=None,
        suggestion_id="triage.classification",
        rerunnable=False,
    ),
    ElementType.REVIEW_CHECK: ElementSpec(
        model=ReviewCheck,
        key_attr="check_id",
        suggestion_prefix=REVIEW_CHECK_SUGGESTION_PREFIX,
        suggestion_id=None,
        rerunnable=True,
    ),
    # Same lie, worse failure: a Finding has no `outcome`, so the review-check
    # snapshot would have raised AttributeError mid-steer. A finding is derived
    # from its check — the check is the thing to steer, and doing so already
    # rewrites the pending finding with it (`service._apply_payload`).
    ElementType.FINDING: ElementSpec(
        model=Finding,
        key_attr="check_id",
        suggestion_prefix=REVIEW_CHECK_SUGGESTION_PREFIX,
        suggestion_id=None,
        rerunnable=False,
    ),
    # --- capture-only below this line ---------------------------------------
    # OPEN: SME asks B3 + a new catalog ask — Stage 5 and letters have NO entry
    # in corpus/suggestion_catalog.yaml, so feedback on them is stored locally
    # and emits no signal event. Adding `determination.outcome_suggested` /
    # `letters.section.*` requires a catalog version bump (0.1.0 -> 0.2.0), and
    # that file is SME-owned: engineering does not add IDs unilaterally.
    ElementType.DETERMINATION: ElementSpec(
        model=Determination,
        key_attr=None,
        suggestion_prefix=None,
        # `determination.outcome` EXISTS in the catalog but describes the
        # analyst's chosen outcome, not the deterministic suggestion this
        # element represents. Reusing it would misreport what was surfaced.
        suggestion_id=None,
        rerunnable=False,
    ),
    ElementType.STIPULATION: ElementSpec(
        model=Stipulation,
        key_attr=None,
        suggestion_prefix=None,
        suggestion_id=None,
        rerunnable=False,
    ),
    # Letter sections have no row of their own — the locator identifies a
    # heading inside determination_letters.rendered_markdown.
    ElementType.LETTER_SECTION: ElementSpec(
        model=None,  # type: ignore[arg-type]
        key_attr=None,
        suggestion_prefix=None,
        suggestion_id=None,
        rerunnable=False,
    ),
}


def spec_for(element_type: ElementType) -> ElementSpec:
    try:
        return REGISTRY[element_type]
    except KeyError as exc:  # pragma: no cover - guarded by the coverage test
        raise ElementTypeUnsupported(f"no registry entry for {element_type!r}") from exc


def is_rerunnable(element_type: ElementType) -> bool:
    return spec_for(element_type).rerunnable


def resolve(session: Session, element_type: ElementType, element_id: str) -> object:
    """Return the row an element refers to, or raise :class:`ElementNotFound`.

    This is the check the database cannot do. Every write path calls it before
    storing feedback, so a typo'd or stale element id fails loudly rather than
    accumulating orphan rows nobody notices.
    """
    spec = spec_for(element_type)
    if spec.model is None:
        raise ElementTypeUnsupported(
            f"{element_type!r} has no backing row; it is addressed by locator"
        )
    row = session.get(spec.model, element_id)
    if row is None:
        raise ElementNotFound(f"no {element_type} with id {element_id!r}")
    return row


def suggestion_id_for(element_type: ElementType, row: object) -> str | None:
    """The catalog suggestion id for this element, or None if it has no entry.

    None is not an error — it means this element type is capture-only for
    signal purposes, and the caller must skip emission rather than invent an id.
    """
    spec = spec_for(element_type)
    if spec.suggestion_id is not None:
        return spec.suggestion_id
    if spec.suggestion_prefix is None or spec.key_attr is None:
        return None
    key = getattr(row, spec.key_attr, None)
    if not key:
        return None
    return f"{spec.suggestion_prefix}{key}"


def submission_id_of(row: object) -> str | None:
    """Best-effort submission id for a resolved element row."""
    return getattr(row, "submission_id", None)
