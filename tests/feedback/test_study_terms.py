"""Study-specific proper nouns in the dictation hint.

The general `IRB_VOCABULARY` list was added on the SME's stated priority — get
the risk determinations right, because a mis-transcribed determination looks
correct on the page (ask 5.1 Q2). When a real recording finally arrived on
2026-08-18 it turned out that priority was already satisfied without any hint
at all: across 328 tokens the general list changed four, of which two were
punctuation and two were a device brand name it got wrong either way.

Every regulatory term — "greater than minimal risk", "21 CFR Part 812",
"45 CFR 46 subpart B", "significant risk" — transcribed correctly with the
hint and without it. What the model actually missed was
"Aerin Medical Vivaer Stylus", rendered "vivir". No general IRB word list can
contain that; it belongs to one study.

But dictation never happens in the abstract. The analyst is talking about a
submission whose documents this system has already parsed, and the name it is
about to mishear is sitting in that text. Seeding the hint from there turned
"vivir" into "Vivaer" on the same audio.
"""

from __future__ import annotations

import pytest

from feedback.transcribe import (
    IRB_VOCABULARY,
    MAX_STUDY_TERMS,
    study_terms,
    vocabulary_prompt,
)

PROTOCOL = """
This is an investigator-initiated, prospective, non-randomized clinical trial
evaluating the outcomes of treating nasal airway obstruction using the Aerin
Medical Vivaer Stylus. Subjects will undergo treatment of both nasal valves
during a single treatment session. The Vivaer Stylus is an investigational
device and does not have FDA approval or clearance for the proposed use. The
study is subject to 21 CFR Part 812.
"""


def test_it_finds_the_device_name() -> None:
    """The exact miss the recording exposed."""
    assert any("Vivaer" in term for term in study_terms(PROTOCOL))


def test_it_strips_leading_articles() -> None:
    """"The Vivaer Stylus is..." contributes a name, not a sentence opener."""
    assert "The Vivaer Stylus" not in study_terms(PROTOCOL)


def test_it_skips_terms_the_general_list_already_carries() -> None:
    """Whisper conditions on a short prompt. A slot spent re-stating "IRB" or
    "21 CFR" is a slot not spent on the word that actually gets missed."""
    terms = [t.lower() for t in study_terms(PROTOCOL)]
    assert "irb" not in terms
    assert not any("cfr" in t for t in terms)


def test_it_skips_regulatory_furniture() -> None:
    """FDA transcribes correctly already — the measurement showed the whole
    regulatory half does."""
    assert "FDA" not in study_terms(PROTOCOL)


def test_sentence_openers_are_not_names() -> None:
    text = "Subjects will consent. The study is open. Data will be stored."
    assert study_terms(text) == ()


def test_the_hint_is_capped() -> None:
    """An over-long prompt eats the context the model has for actual speech."""
    text = " ".join(f"Acme{i} Widget{i}" for i in range(50))
    assert len(study_terms(text)) <= MAX_STUDY_TERMS


def test_the_general_vocabulary_still_leads() -> None:
    """Study names are appended, never substituted. The regulatory terms are
    the ones with a wrong-but-plausible failure mode, so they stay in."""
    prompt = vocabulary_prompt(("Vivaer Stylus",))
    assert "greater than minimal risk" in prompt
    assert "Vivaer Stylus" in prompt
    assert prompt.index("greater than minimal risk") < prompt.index("Vivaer Stylus")


def test_no_extra_terms_renders_the_original_prompt() -> None:
    """A submission with no parsed text must not change the hint at all."""
    assert vocabulary_prompt() == vocabulary_prompt(())
    assert "This review concerns" not in vocabulary_prompt()


def test_a_missing_submission_never_fails_the_transcription(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Dictating before intake finishes is ordinary. Losing the study-specific
    half of a hint is a small cost; failing the transcription is not."""
    from feedback import transcribe as mod

    def _boom(session, submission_id):  # noqa: ANN001
        raise RuntimeError("no text yet")

    monkeypatch.setattr(mod, "assemble_submission_text", _boom)
    assert mod._study_terms_for(None, "submission-1") == ()


def test_the_vocabulary_list_still_leads_on_risk_determinations() -> None:
    """The SME's stated priority, kept explicit so a future edit cannot
    quietly drop it while chasing proper nouns."""
    joined = " ".join(IRB_VOCABULARY).lower()
    assert "minimal risk" in joined
    assert "greater than minimal risk" in joined
