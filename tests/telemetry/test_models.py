"""Tests for telemetry.models — content-free invariant and field validation."""
from __future__ import annotations

import inspect
import re

import pytest
from pydantic import BaseModel, ValidationError

from telemetry.catalog import load_catalog
from telemetry.models import (
    ALLOWED_STR_FIELDS,
    PROSE_FIELD_NAMES,
    PROSE_FIELD_SUFFIXES,
    DispositionAction,
    SuggestionDispositioned,
    SuggestionSurfaced,
    annotation_contains_forbidden_str,
    is_prose_field_name,
)

# ---------------------------------------------------------------------------
# Auto-discover event models defined in telemetry.models (item #2)
# ---------------------------------------------------------------------------
import telemetry.models as _models_module

_EVENT_MODELS: frozenset[type] = frozenset(
    obj
    for _, obj in inspect.getmembers(_models_module, inspect.isclass)
    if (
        isinstance(obj, type)
        and issubclass(obj, BaseModel)
        and obj is not BaseModel
        # Exclude imported bases that are not themselves defined here
        and obj.__module__ == _models_module.__name__
    )
)


class TestAutoDiscovery:
    """The discovered model set must exactly match the allowlist registry."""

    def test_discovered_models_match_allowlist_keys(self) -> None:
        """Every discovered event model must be in ALLOWED_STR_FIELDS.

        A new model added to telemetry.models without a corresponding
        ALLOWED_STR_FIELDS entry will fail CI here.
        """
        assert _EVENT_MODELS == set(ALLOWED_STR_FIELDS.keys()), (
            f"Mismatch between discovered event models and ALLOWED_STR_FIELDS.\n"
            f"  Discovered: {_EVENT_MODELS}\n"
            f"  Allowlist keys: {set(ALLOWED_STR_FIELDS.keys())}\n"
            "Add the new model(s) to ALLOWED_STR_FIELDS with justification comments."
        )


class TestContentFreeInvariant:
    """Every str field must be allowlisted; no prose-named fields may exist."""

    def test_every_str_field_is_allowlisted(self) -> None:
        """str-typed fields not in ALLOWED_STR_FIELDS are forbidden.

        Uses the structural deny-unknown walker from models.py — recursively
        walks each field annotation using typing.get_origin/get_args; recurses
        into BaseModel subclasses. The only permitted leaf types are int, bool,
        NoneType, StrEnum subclasses, and str where the (model, field) pair is
        in ALLOWED_STR_FIELDS. Everything else (Any, float, bytes, datetime,
        nested models containing prose fields, unknown generics) fails.
        """
        for model in _EVENT_MODELS:
            for field_name, field_info in model.model_fields.items():
                annotation = field_info.annotation
                assert not annotation_contains_forbidden_str(
                    annotation, model, field_name, ALLOWED_STR_FIELDS
                ), (
                    f"{model.__name__}.{field_name}: annotation {annotation!r} "
                    f"contains a str (or disallowed type) leaf that is not in "
                    f"ALLOWED_STR_FIELDS[{model.__name__}]. "
                    "Add it to the allowlist with a justification comment, "
                    "or remove the field."
                )

    def test_structural_walker_catches_nested_prose_str(self) -> None:
        """Prove the walker detects str in a nested BaseModel sub-field."""

        class _Inner(BaseModel):
            summary: str  # prose-named, no allowlist entry

        class _Outer(BaseModel):
            inner: _Inner

        # The walker should flag _Outer.inner because _Inner.summary is str and
        # _Inner is not in ALLOWED_STR_FIELDS.
        assert annotation_contains_forbidden_str(
            _Inner, _Outer, "inner", ALLOWED_STR_FIELDS
        ), "Walker must detect str leaf inside nested BaseModel"

    def test_structural_walker_catches_any_field(self) -> None:
        """Prove the walker rejects typing.Any."""
        from typing import Any

        class _M(BaseModel):
            extra: Any

        assert annotation_contains_forbidden_str(
            Any, _M, "extra", ALLOWED_STR_FIELDS
        ), "Walker must reject Any"

    def test_no_prose_field_names(self) -> None:
        """No field whose name suggests free text may exist on any event model."""
        for model in _EVENT_MODELS:
            for field_name in model.model_fields:
                assert not is_prose_field_name(field_name), (
                    f"{model.__name__}.{field_name} reads as a prose field. "
                    "Content-free invariant violated."
                )

    @pytest.mark.parametrize(
        "field_name",
        [
            # exact names
            "note",
            "rationale",
            "summary",
            "transcript",
            "feedback",
            "situation",
            "correct_behavior",
            "steer",
            # suffixes — the gap exact-name matching left open
            "feedback_text",
            "chunk_text",
            "example_text",
            "modified_text",
            "analyst_note",
            "review_comment",
            "evidence_excerpt",
            "audio_transcript",
        ],
    )
    def test_prose_names_and_suffixes_are_rejected(self, field_name: str) -> None:
        assert is_prose_field_name(field_name)

    @pytest.mark.parametrize(
        "field_name",
        [
            "suggestion_id",
            "suggestion_version",
            "outcome_code",
            "reason_code",
            "reason_codes",
            "llm_call_id",
            "model",
            "latency_to_action_ms",
            "element_type",
            "input_mode",
            "steer_given",
            "steer_round",
            "context",  # not a prose name; "_text"-free and not in the set
        ],
    )
    def test_identifier_names_are_permitted(self, field_name: str) -> None:
        assert not is_prose_field_name(field_name)

    def test_prose_check_is_case_insensitive(self) -> None:
        assert is_prose_field_name("Feedback_Text")
        assert is_prose_field_name("NOTE")

    def test_prose_vocabularies_are_populated_and_lowercase(self) -> None:
        """Guard the lists themselves — an empty set would vacuously pass."""
        assert len(PROSE_FIELD_NAMES) >= 14
        assert all(name == name.lower() for name in PROSE_FIELD_NAMES)
        assert "_text" in PROSE_FIELD_SUFFIXES
        assert all(s.startswith("_") and s == s.lower() for s in PROSE_FIELD_SUFFIXES)

    def test_tuple_of_str_is_rejected_by_the_walker(self) -> None:
        """``tuple[str, ...]`` must not be used on an event model.

        ``get_args()`` yields ``(str, Ellipsis)``; ``Ellipsis`` matches no
        permitted branch and falls through to forbidden. Any new list-shaped
        field must be ``list[str]`` (allowlisted) or ``list[SomeStrEnum]``.
        This test pins the behaviour so the reason is discoverable.
        """

        class _M(BaseModel):
            codes: tuple[str, ...]

        allowed = {_M: frozenset({"codes"})}
        assert annotation_contains_forbidden_str(
            tuple[str, ...], _M, "codes", allowed
        ), "tuple[str, ...] is not usable here — use list[str]"

    def test_list_of_str_is_permitted_when_allowlisted(self) -> None:
        class _M(BaseModel):
            codes: list[str]

        allowed = {_M: frozenset({"codes"})}
        assert not annotation_contains_forbidden_str(
            list[str], _M, "codes", allowed
        )
        assert annotation_contains_forbidden_str(list[str], _M, "other", allowed)

    def test_extra_forbid(self) -> None:
        """Passing an unknown kwarg must raise ValidationError."""
        with pytest.raises(ValidationError):
            SuggestionSurfaced(
                suggestion_id="juris.gate.is_research",
                suggestion_version="0.1.0",
                outcome_code="yes",
                unknown_field="oops",
            )
        with pytest.raises(ValidationError):
            SuggestionDispositioned(
                suggestion_id="juris.gate.is_research",
                suggestion_version="0.1.0",
                action=DispositionAction.ACCEPT,
                reason_code="analyst_judgment",
                bogus="extra",
            )

    def test_frozen(self) -> None:
        """Models must be immutable (frozen=True)."""
        ev = SuggestionSurfaced(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            outcome_code="yes",
        )
        with pytest.raises((TypeError, ValidationError)):
            ev.suggestion_id = "changed"  # type: ignore[misc]

        disp = SuggestionDispositioned(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            action=DispositionAction.ACCEPT,
            reason_code="analyst_judgment",
        )
        with pytest.raises((TypeError, ValidationError)):
            disp.action = DispositionAction.REJECT  # type: ignore[misc]


class TestFieldValidation:
    def test_negative_latency_rejected(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            SuggestionDispositioned(
                suggestion_id="juris.gate.is_research",
                suggestion_version="0.1.0",
                action=DispositionAction.ACCEPT,
                reason_code="analyst_judgment",
                latency_to_action_ms=-1,
            )

    def test_zero_latency_accepted(self) -> None:
        ev = SuggestionDispositioned(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            action=DispositionAction.ACCEPT,
            reason_code="analyst_judgment",
            latency_to_action_ms=0,
        )
        assert ev.latency_to_action_ms == 0

    def test_bad_action_rejected(self) -> None:
        with pytest.raises(ValidationError):
            SuggestionDispositioned(
                suggestion_id="juris.gate.is_research",
                suggestion_version="0.1.0",
                action="not_a_real_action",  # type: ignore[arg-type]
                reason_code="analyst_judgment",
            )

    def test_valid_disposition_action_values(self) -> None:
        for action in DispositionAction:
            ev = SuggestionDispositioned(
                suggestion_id="juris.gate.is_research",
                suggestion_version="0.1.0",
                action=action,
                reason_code="analyst_judgment",
            )
            assert ev.action == action

    def test_suggestion_surfaced_optional_fields_default_none(self) -> None:
        ev = SuggestionSurfaced(
            suggestion_id="triage.classification",
            suggestion_version="0.1.0",
            outcome_code="exempt",
        )
        assert ev.llm_call_id is None
        assert ev.model is None

    def test_suggestion_surfaced_with_optional_fields(self) -> None:
        ev = SuggestionSurfaced(
            suggestion_id="triage.classification",
            suggestion_version="0.1.0",
            outcome_code="exempt",
            llm_call_id="3fa85f64-5717-4562-b3fc-2c963f66afa6",
            model="claude-sonnet-4-6",
        )
        assert ev.llm_call_id == "3fa85f64-5717-4562-b3fc-2c963f66afa6"
        assert ev.model == "claude-sonnet-4-6"

    def test_latency_none_accepted(self) -> None:
        ev = SuggestionDispositioned(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            action=DispositionAction.MODIFY,
            reason_code="local_policy",
            latency_to_action_ms=None,
        )
        assert ev.latency_to_action_ms is None


class TestIdentifierPatternConstraints:
    """Runtime rejection of values that violate identifier field patterns (item #3)."""

    # --- suggestion_id ---

    def test_suggestion_id_with_spaces_rejected(self) -> None:
        with pytest.raises(ValidationError, match=re.escape("suggestion_id")):
            SuggestionSurfaced(
                suggestion_id="juris gate is research",
                suggestion_version="0.1.0",
                outcome_code="yes",
            )

    def test_suggestion_id_with_prose_rejected(self) -> None:
        with pytest.raises(ValidationError, match=re.escape("suggestion_id")):
            SuggestionSurfaced(
                suggestion_id="This is free-form prose, not a catalog ID",
                suggestion_version="0.1.0",
                outcome_code="yes",
            )

    def test_suggestion_id_valid_dotted_key(self) -> None:
        ev = SuggestionSurfaced(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            outcome_code="yes",
        )
        assert ev.suggestion_id == "juris.gate.is_research"

    # --- suggestion_version ---

    def test_suggestion_version_with_spaces_rejected(self) -> None:
        with pytest.raises(ValidationError, match=re.escape("suggestion_version")):
            SuggestionSurfaced(
                suggestion_id="juris.gate.is_research",
                suggestion_version="version 0.1.0",
                outcome_code="yes",
            )

    def test_suggestion_version_prose_rejected(self) -> None:
        with pytest.raises(ValidationError, match=re.escape("suggestion_version")):
            SuggestionDispositioned(
                suggestion_id="juris.gate.is_research",
                suggestion_version="latest and greatest",
                action=DispositionAction.ACCEPT,
                reason_code="analyst_judgment",
            )

    def test_suggestion_version_valid_semver(self) -> None:
        ev = SuggestionDispositioned(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            action=DispositionAction.ACCEPT,
            reason_code="analyst_judgment",
        )
        assert ev.suggestion_version == "0.1.0"

    # --- llm_call_id ---

    def test_llm_call_id_with_spaces_rejected(self) -> None:
        with pytest.raises(ValidationError, match=re.escape("llm_call_id")):
            SuggestionSurfaced(
                suggestion_id="juris.gate.is_research",
                suggestion_version="0.1.0",
                outcome_code="yes",
                llm_call_id="not a uuid at all",
            )

    def test_llm_call_id_prose_rejected(self) -> None:
        with pytest.raises(ValidationError, match=re.escape("llm_call_id")):
            SuggestionSurfaced(
                suggestion_id="juris.gate.is_research",
                suggestion_version="0.1.0",
                outcome_code="yes",
                llm_call_id="some free text description",
            )

    def test_llm_call_id_valid_uuid(self) -> None:
        ev = SuggestionSurfaced(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            outcome_code="yes",
            llm_call_id="3fa85f64-5717-4562-b3fc-2c963f66afa6",
        )
        assert ev.llm_call_id == "3fa85f64-5717-4562-b3fc-2c963f66afa6"

    def test_llm_call_id_none_accepted(self) -> None:
        ev = SuggestionSurfaced(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            outcome_code="yes",
            llm_call_id=None,
        )
        assert ev.llm_call_id is None

    # --- model ---

    def test_model_with_spaces_rejected(self) -> None:
        with pytest.raises(ValidationError, match=re.escape("model")):
            SuggestionSurfaced(
                suggestion_id="juris.gate.is_research",
                suggestion_version="0.1.0",
                outcome_code="yes",
                model="claude sonnet 4 6",
            )

    def test_model_prose_rejected(self) -> None:
        with pytest.raises(ValidationError, match=re.escape("model")):
            SuggestionSurfaced(
                suggestion_id="juris.gate.is_research",
                suggestion_version="0.1.0",
                outcome_code="yes",
                model="the best claude model available today",
            )

    def test_model_direct_format_accepted(self) -> None:
        """Direct model ID like claude-sonnet-4-6."""
        ev = SuggestionSurfaced(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            outcome_code="yes",
            model="claude-sonnet-4-6",
        )
        assert ev.model == "claude-sonnet-4-6"

    def test_model_bedrock_format_accepted(self) -> None:
        """Bedrock cross-region inference ID like anthropic.claude-sonnet-4-20250514-v1:0."""
        ev = SuggestionSurfaced(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            outcome_code="yes",
            model="anthropic.claude-sonnet-4-20250514-v1:0",
        )
        assert ev.model == "anthropic.claude-sonnet-4-20250514-v1:0"

    def test_model_vertex_format_accepted(self) -> None:
        """Vertex AI model ID like claude-opus-4-6@20251022."""
        ev = SuggestionSurfaced(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            outcome_code="yes",
            model="claude-opus-4-6@20251022",
        )
        assert ev.model == "claude-opus-4-6@20251022"

    def test_model_none_accepted(self) -> None:
        ev = SuggestionSurfaced(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            outcome_code="yes",
            model=None,
        )
        assert ev.model is None


class TestCatalogSync:
    """Catalog-derived enum and Python enum must stay in sync (item #9)."""

    def test_disposition_action_values_match_catalog(self) -> None:
        """DispositionAction enum values must equal disposition_actions in the catalog."""
        catalog = load_catalog()
        assert {a.value for a in DispositionAction} == set(catalog.disposition_actions), (
            f"DispositionAction enum values do not match catalog disposition_actions.\n"
            f"  Enum: {sorted(a.value for a in DispositionAction)}\n"
            f"  Catalog: {sorted(catalog.disposition_actions)}\n"
            "Update one to match the other."
        )
