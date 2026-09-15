"""The conflict-check prompt: what it asks, and what it refuses to call a conflict.

The model's judgement is not testable here. What is testable is the wording
it is given, and one sentence of that wording carries the whole design: an
institution that is STRICTER than the regulation is not in conflict with it.
Without that sentence every SOP that adds a requirement would be flagged, the
panel would fill with noise, and an administrator would learn to dismiss
without reading — which is how the one real conflict gets dismissed too.
"""

from __future__ import annotations

from llm.prompts import kb_conflict_check as prompt


def _render(**overrides):
    kwargs = dict(
        policy_text="Expedited review is available for greater than minimal risk studies.",
        regulation_text="===== 45 CFR 46.110 (45_CFR_46.110) =====\nbody",
        section_ids=["45_CFR_46.110"],
        corpus_version="2026-06",
    )
    kwargs.update(overrides)
    return prompt.render_user_prompt(**kwargs)


def test_prompt_is_versioned_like_the_others() -> None:
    assert prompt.PROMPT_ID == "kb_conflict_check"
    assert prompt.PROMPT_VERSION.startswith("v")
    assert prompt.SYSTEM.strip()


def test_user_prompt_carries_the_passage_and_the_injected_sections() -> None:
    out = _render()
    assert "greater than minimal risk studies" in out
    assert "===== 45 CFR 46.110 (45_CFR_46.110) =====" in out
    assert "2026-06" in out
    # The candidate ids are listed so the model can only pick from them.
    assert "45_CFR_46.110" in out


def test_system_prompt_fences_the_passage_as_policy_under_review() -> None:
    """The passage is the thing being examined, never a source of law."""
    system = prompt.SYSTEM.lower()
    assert "institutional policy" in system
    assert "not regulation" in system or "not federal regulation" in system


def test_stricter_than_the_regulation_is_not_a_conflict() -> None:
    """The rule the whole check rests on, pinned to its wording."""
    system = prompt.SYSTEM
    assert "STRICTER than the regulation is not a conflict" in system
    assert "The regulation is a floor, not a ceiling." in system
    # The narrow question is asked the same way in both halves of the prompt.
    user = _render()
    assert "Being\nstricter than the regulation is not a conflict." in user
    for text in (system.lower(), user.lower()):
        assert "permit" in text and "forbids" in text
        assert "forbid" in text and "requires" in text
        assert "misstate" in text


def test_empty_list_is_named_as_the_ordinary_answer() -> None:
    system = prompt.SYSTEM
    assert '"conflicts": []' in system or "empty list" in system.lower()


def test_quotes_are_demanded_verbatim() -> None:
    out = _render()
    assert "verbatim" in out.lower()
    assert "policy_quote" in out
    assert "regulation_quote" in out


def test_strict_suffix_is_appended_on_retry() -> None:
    plain = _render()
    strict = _render(strict=True)
    assert strict.startswith(plain)
    assert "CRITICAL" in strict[len(plain):]
