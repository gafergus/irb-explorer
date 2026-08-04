"""Content-free event models for the telemetry (signal) subsystem.

Design invariant: these models carry ONLY catalog IDs, enum codes, integers,
and opaque identifiers. No free-text field may ever exist (no ``note``,
``text``, ``excerpt``, ``rationale``, …).

``ALLOWED_STR_FIELDS`` maps each model class to the frozenset of field names
that are permitted to be str-typed. The invariant test in
``tests/telemetry/test_models.py`` introspects against this mapping at CI time
— any future str field fails CI until consciously added here WITH a justification
comment confirming it carries only a catalog ID or opaque identifier.

``PROSE_FIELD_NAMES`` plus ``PROSE_FIELD_SUFFIXES`` are the field names that are
unconditionally forbidden regardless of type — check them via
:func:`is_prose_field_name`, which covers both.
"""

from __future__ import annotations

import types
import typing
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

# StrEnums only. Importing them here is safe for the auto-discovery test in
# tests/telemetry/test_models.py, which collects BaseModel subclasses whose
# __module__ is this one — an imported enum is not a model — and the structural
# walker admits any StrEnum subclass as a permitted leaf.
from db.models import ElementType, InputMode


class DispositionAction(StrEnum):
    """The analyst's disposition action on a suggestion.

    Values mirror ``disposition_actions`` in ``corpus/suggestion_catalog.yaml``.
    """

    ACCEPT = "accept"
    MODIFY = "modify"
    REJECT = "reject"
    OVERRIDE = "override"
    NEEDS_CLARIFICATION = "needs_clarification"


# ---------------------------------------------------------------------------
# Identifier-field patterns (enforced at construction time by Pydantic)
# ---------------------------------------------------------------------------

#: Dotted lowercase catalog ID, e.g. "juris.gate.is_research"
_CATALOG_ID_PATTERN = r"^[a-z][a-z0-9_.]*$"

#: Semver catalog version pin, e.g. "0.1.0"
_SEMVER_PATTERN = r"^[0-9]+\.[0-9]+\.[0-9]+$"

#: UUID4 opaque FK as returned by str(uuid4()), e.g.
#: "3fa85f64-5717-4562-b3fc-2c963f66afa6"
_UUID_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"

#: Provider model identifier. Admits all real-world shapes:
#:   - Direct:  claude-sonnet-4-6, gpt-4o-mini
#:   - Bedrock: anthropic.claude-sonnet-4-20250514-v1:0
#:   - Vertex:  claude-opus-4-6@20251022
#:   - Cross-region inference: us.anthropic.claude-3-5-sonnet...
_MODEL_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:\-@/]*$"

_MAX_ID_LENGTH = 128


class SuggestionSurfaced(BaseModel):
    """Emitted when the system surfaces a suggestion to an analyst.

    Carries only catalog IDs and opaque identifiers — no free text.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    # catalog ID (e.g. "juris.gate.is_research") — content-free identifier
    suggestion_id: str = Field(pattern=_CATALOG_ID_PATTERN, max_length=_MAX_ID_LENGTH)
    # catalog version string (e.g. "0.1.0") — content-free identifier
    suggestion_version: str = Field(pattern=_SEMVER_PATTERN, max_length=_MAX_ID_LENGTH)
    # outcome code from the entry's ``outcome_codes`` list — content-free enum code
    outcome_code: str
    # opaque FK to llm_calls.id — content-free identifier, nullable
    llm_call_id: str | None = Field(
        default=None, pattern=_UUID_PATTERN, max_length=_MAX_ID_LENGTH
    )
    # model name string used for the call — content-free identifier, nullable
    model: str | None = Field(
        default=None, pattern=_MODEL_PATTERN, max_length=_MAX_ID_LENGTH
    )


class SuggestionDispositioned(BaseModel):
    """Emitted when an analyst dispositions (accepts/modifies/rejects/…) a suggestion.

    Carries only catalog IDs, enum codes, and a latency integer — no free text.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    # catalog ID — content-free identifier
    suggestion_id: str = Field(pattern=_CATALOG_ID_PATTERN, max_length=_MAX_ID_LENGTH)
    # catalog version string — content-free identifier
    suggestion_version: str = Field(pattern=_SEMVER_PATTERN, max_length=_MAX_ID_LENGTH)
    # disposition action enum — content-free enum code
    action: DispositionAction
    # reason code from catalog ``reason_codes`` list — content-free enum code
    reason_code: str
    # milliseconds from surface to action — integer, nullable
    latency_to_action_ms: int | None = Field(default=None, ge=0)


class ElementFeedbackRecorded(BaseModel):
    """Emitted when an analyst gives feedback on one AI-produced element.

    The feedback itself — the analyst's prose, typed or dictated — lives in
    ``element_feedback.feedback_text`` and inside the LLM input blob, and
    NOWHERE ELSE. This event carries only the shape of the interaction.

    That shape is the valuable part and it is content-free by construction:
    "on ``review.check.data_monitoring``, 41% of surfaced findings receive an
    analyst steer, versus a 6% cohort median" is exactly the signal
    ``docs/strategy/signal-and-moat.md`` §2 describes, and it says nothing about
    any protocol.

    ``reason_codes`` must be ``list[str]``, never ``tuple[str, ...]``: the
    structural walker resolves ``get_args()`` on a variadic tuple to
    ``(str, Ellipsis)``, and ``Ellipsis`` matches no permitted branch.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    # catalog ID — content-free identifier
    suggestion_id: str = Field(pattern=_CATALOG_ID_PATTERN, max_length=_MAX_ID_LENGTH)
    # catalog version string — content-free identifier
    suggestion_version: str = Field(pattern=_SEMVER_PATTERN, max_length=_MAX_ID_LENGTH)
    # which surface the feedback was attached to — StrEnum, not a plain str
    element_type: ElementType
    # typed / dictated / dictated_edited — StrEnum. Reports dictation uptake
    # without carrying one word of what was dictated.
    input_mode: InputMode
    # reason codes from catalog ``reason_codes`` — content-free enum codes
    reason_codes: list[str] = Field(default_factory=list)
    # whether the analyst asked for a re-run, NOT what they said
    steer_given: bool = False
    # 0 = feedback on the original output; N = after N steer-reruns
    steer_round: int = Field(default=0, ge=0)
    # opaque FK to llm_calls.id — content-free identifier, nullable
    llm_call_id: str | None = Field(
        default=None, pattern=_UUID_PATTERN, max_length=_MAX_ID_LENGTH
    )


# ---------------------------------------------------------------------------
# Content-free invariant registry
# ---------------------------------------------------------------------------

#: Maps each event model to the frozenset of field names permitted to be
#: str-typed.  Every entry is justified as carrying only a catalog ID or an
#: opaque identifier — never free-text prose.
#:
#: Justifications:
#:   SuggestionSurfaced.suggestion_id    — catalog ID (dot-delimited key)
#:   SuggestionSurfaced.suggestion_version — semver catalog version pin
#:   SuggestionSurfaced.outcome_code     — enum code from catalog entry
#:   SuggestionSurfaced.llm_call_id      — opaque FK / UUID
#:   SuggestionSurfaced.model            — model identifier string (e.g. claude-sonnet-4-5)
#:   SuggestionDispositioned.suggestion_id    — catalog ID
#:   SuggestionDispositioned.suggestion_version — semver catalog version pin
#:   SuggestionDispositioned.reason_code — enum code from catalog reason_codes
#:   (action is DispositionAction StrEnum, not a plain str field)
ALLOWED_STR_FIELDS: dict[type, frozenset[str]] = {
    SuggestionSurfaced: frozenset(
        {
            "suggestion_id",
            "suggestion_version",
            "outcome_code",
            "llm_call_id",
            "model",
        }
    ),
    SuggestionDispositioned: frozenset(
        {
            "suggestion_id",
            "suggestion_version",
            "reason_code",
        }
    ),
    #   ElementFeedbackRecorded.suggestion_id      — catalog ID
    #   ElementFeedbackRecorded.suggestion_version — semver catalog version pin
    #   ElementFeedbackRecorded.reason_codes       — list of enum codes from the
    #       catalog reason_codes list, validated at the emit.py chokepoint
    #       before any write. Same justification as
    #       SuggestionDispositioned.reason_code, pluralised.
    #   ElementFeedbackRecorded.llm_call_id        — opaque FK / UUID
    #   (element_type / input_mode are StrEnums, not plain str fields; the
    #    analyst's prose has no field here at all — see the class docstring)
    ElementFeedbackRecorded: frozenset(
        {
            "suggestion_id",
            "suggestion_version",
            "reason_codes",
            "llm_call_id",
        }
    ),
}

#: Field names that are unconditionally forbidden on any event model because
#: they suggest free-text prose content.
#:
#: Exact-name matching alone is not enough: a field called ``feedback_text`` or
#: ``chunk_text`` reads as prose to any human but matched none of these names,
#: and was stopped only by the ``ALLOWED_STR_FIELDS`` walker — a weaker
#: guarantee than this module's docstring claims for itself. Use
#: :func:`is_prose_field_name`, which also rejects the suffixes below.
PROSE_FIELD_NAMES: frozenset[str] = frozenset(
    {
        "note",
        "notes",
        "text",
        "excerpt",
        "comment",
        "comments",
        "rationale",
        "description",
        "message",
        "body",
        "detail",
        "details",
        "summary",
        "narrative",
        # Added with the element-feedback work: prose surfaces that now exist in
        # the product and must never acquire a signal-event counterpart.
        "transcript",
        "dictation",
        "prose",
        "feedback",
        "situation",
        "correct_behavior",
        "steer",
    }
)

#: Field-name suffixes that are forbidden regardless of the stem. ``*_text`` is
#: the one that matters — it is how prose fields are actually named in this
#: codebase (``modified_text``, ``finding_text``, ``feedback_text``).
PROSE_FIELD_SUFFIXES: tuple[str, ...] = (
    "_text",
    "_note",
    "_notes",
    "_prose",
    "_comment",
    "_comments",
    "_excerpt",
    "_rationale",
    "_narrative",
    "_transcript",
)


def is_prose_field_name(field_name: str) -> bool:
    """True when a field name reads as free-text prose and is therefore banned.

    Name-based, deliberately: it fires before the type walker and independently
    of it, so a prose field is rejected even if someone types it as ``int`` or
    hides it inside a nested model.
    """
    lowered = field_name.lower()
    if lowered in PROSE_FIELD_NAMES:
        return True
    return lowered.endswith(PROSE_FIELD_SUFFIXES)

# ---------------------------------------------------------------------------
# Structural type walker for the content-free invariant test
# ---------------------------------------------------------------------------

_PERMITTED_LEAF_TYPES: set[type] = {int, bool, type(None)}


def _is_strenum_subclass(tp: object) -> bool:
    """Return True if *tp* is a class that subclasses StrEnum."""
    return isinstance(tp, type) and issubclass(tp, StrEnum)


def annotation_contains_forbidden_str(
    annotation: object,
    model_cls: type,
    field_name: str,
    allowed_str_fields: dict[type, frozenset[str]],
) -> bool:
    """Walk *annotation* recursively; return True if it contains a ``str`` leaf
    that is not allowlisted for (model_cls, field_name).

    Permitted leaf types (no recursion needed):
    - ``int``, ``bool``, ``NoneType`` — always OK
    - Any ``StrEnum`` subclass — always OK (enum-coded, not free-text)
    - ``str`` — OK only if ``field_name`` is in
      ``allowed_str_fields.get(model_cls, frozenset())``

    Anything else (``Any``, ``float``, ``bytes``, ``datetime``, nested
    ``BaseModel`` with disallowed fields, unknown generics) is NOT permitted
    unless it resolves to one of the leaf types above through recursion.

    Container generics (``Union``, ``Optional``, ``list[…]``, ``tuple[…]``,
    ``dict[…]``) are recursed into: each type argument is checked.

    Nested ``BaseModel`` subclasses are recursed structurally: every field of
    the nested model is checked against ``allowed_str_fields``. If the nested
    model is not itself in ``allowed_str_fields``, any ``str`` leaf inside it
    is forbidden (the allowlist must be explicit for every model in the
    registry, not just top-level ones).
    """
    # Unwrap plain type objects.
    if annotation is str:
        return field_name not in allowed_str_fields.get(model_cls, frozenset())

    if annotation in _PERMITTED_LEAF_TYPES:
        return False

    if _is_strenum_subclass(annotation):
        return False

    # Handle None (as a value, not type) — shouldn't normally appear but guard.
    if annotation is None:
        return False

    # Recurse into generic aliases: Union, Optional, list[x], tuple[x, ...], etc.
    origin = typing.get_origin(annotation)
    if origin is not None:
        # Union / Optional — recurse into all args.
        args = typing.get_args(annotation)
        if args:
            return any(
                annotation_contains_forbidden_str(
                    arg, model_cls, field_name, allowed_str_fields
                )
                for arg in args
            )
        # Generic with no args — treat as unknown / forbidden.
        return True

    # Handle types.UnionType (X | Y syntax in Python 3.10+).
    if isinstance(annotation, types.UnionType):
        return any(
            annotation_contains_forbidden_str(
                arg, model_cls, field_name, allowed_str_fields
            )
            for arg in typing.get_args(annotation)
        )

    # Nested BaseModel — recurse structurally.
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        for nested_field_name, nested_field_info in annotation.model_fields.items():
            if annotation_contains_forbidden_str(
                nested_field_info.annotation,
                annotation,  # use the nested model as the registry key
                nested_field_name,
                allowed_str_fields,
            ):
                return True
        return False

    # Everything else (float, bytes, datetime, Any, object, …) — forbidden.
    return True
