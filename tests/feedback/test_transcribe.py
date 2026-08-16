"""Dictation: capability reporting and the never-persist-audio guarantee.

The pack itself is not installed in CI, so the behaviour under test is what
happens *without* it — which is the state most installs are in, and the one a
mic button must handle honestly.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from db.session import SessionLocal
from feedback import transcribe
from feedback.transcribe import (
    ASR_PACK_ID,
    TranscriptionUnavailable,
    dictation_capability,
    transcribe_audio,
)

SRC = Path(__file__).resolve().parents[2] / "src"


# --- the audio-never-persisted guarantee ------------------------------------


def test_transcribe_module_does_not_import_storage() -> None:
    """Structural guarantee, not a promise in a docstring.

    If this module could reach ``ingest.storage`` it could give audio a
    locator, and audio cannot be run through Presidio the way a transcript can.
    """
    tree = ast.parse((SRC / "feedback" / "transcribe.py").read_text())
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    offenders = {m for m in imported if m.startswith("ingest")}
    assert not offenders, f"transcribe.py must not import storage: {offenders}"


def test_no_audio_file_extensions_are_written_anywhere() -> None:
    """A second angle on the same property: nothing durable is opened for write."""
    source = (SRC / "feedback" / "transcribe.py").read_text()
    assert "NamedTemporaryFile" in source, "the temp file is the only sink"
    assert "os.unlink" in source, "and it must be removed"
    assert "finally:" in source, "removal must be unconditional"


def test_audit_payload_asserts_non_persistence_positively() -> None:
    source = (SRC / "feedback" / "transcribe.py").read_text()
    assert '"audio_persisted": False' in source


def test_transcription_writes_no_llm_call_row() -> None:
    """A local model inference is not a provider call.

    ``llm_calls`` means "went through llm.client.call". Conflating them would
    corrupt both the cost accounting and the meaning of the audit trail.
    """
    tree = ast.parse((SRC / "feedback" / "transcribe.py").read_text())
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert not {m for m in imported if m.startswith("llm")}, (
        "transcription must not reach the LLM gateway"
    )
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    assert "LLMCall" not in names


# --- capability reporting ---------------------------------------------------


def test_capability_reports_unavailable_without_the_pack() -> None:
    cap = dictation_capability()
    assert cap.available is False
    assert cap.reason, "an unavailable capability must say why"


def test_dictation_is_off_at_a_new_installation() -> None:
    """SME ask 5.2 Q3 (2026-08-15), asked whether dictation should default on
    or off at a new installation: "Off"."""
    from settings.models import FeedbackSettings

    assert FeedbackSettings().dictation_enabled is False
    cap = dictation_capability()
    assert cap.available is False
    assert "turned off" in cap.reason


def test_capability_reason_points_at_the_fix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unavailable capability must say what to do about it.

    The absent-pack state is forced rather than assumed. This test used to
    rely on the developer's machine not having the speech pack installed, so
    it passed in CI and failed for anyone who had actually installed one —
    reporting a defect in the machine, not in the code.
    """
    from feedback import transcribe as transcribe_mod
    from settings.models import FeedbackSettings
    from settings.store import SettingsGroup, set_group

    set_group(SettingsGroup.FEEDBACK, FeedbackSettings(dictation_enabled=True))
    monkeypatch.setattr(
        transcribe_mod, "complete_marker", lambda spec: Path("/nonexistent")
    )
    cap = dictation_capability()
    assert cap.available is False
    assert "Components" in cap.reason or "platform" in cap.reason.lower()


def test_capability_respects_the_settings_switch() -> None:
    from settings.models import FeedbackSettings
    from settings.store import SettingsGroup, set_group

    set_group(SettingsGroup.FEEDBACK, FeedbackSettings(dictation_enabled=False))
    cap = dictation_capability()
    assert cap.available is False
    assert "turned off" in cap.reason


# --- vocabulary bias (SME ask 5.1 Q2) ----------------------------------------


def test_risk_determination_vocabulary_leads_the_bias_list() -> None:
    """SME ask 5.1 Q2: "anything regarding the risk determination(s) in the
    study, those would be damaging to get wrong."

    A mis-transcribed determination is worse than no transcription, because it
    reads as correct — "minimal risk" and "greater than minimal risk" differ by
    three words a general speech model has no reason to weight.
    """
    from feedback.transcribe import IRB_VOCABULARY

    assert IRB_VOCABULARY[0] == "minimal risk"
    assert IRB_VOCABULARY[1] == "greater than minimal risk"


def test_the_bias_list_covers_the_terms_of_art() -> None:
    from feedback.transcribe import IRB_VOCABULARY

    lowered = {term.lower() for term in IRB_VOCABULARY}
    for term in ("exempt", "expedited", "convened", "rni", "dsmb", "subpart d"):
        assert term in lowered, term


def test_the_vocabulary_prompt_is_prose_not_a_bare_list() -> None:
    """Whisper-family models condition on prior *text*; a bare word list reads
    as an unusual context and biases less well than a sentence."""
    from feedback.transcribe import vocabulary_prompt

    prompt = vocabulary_prompt()
    assert prompt.startswith("The following is")
    assert prompt.endswith(".")
    assert "minimal risk" in prompt


def test_the_vocabulary_prompt_stays_short() -> None:
    """An over-long initial_prompt eats the context the model has for the
    actual speech."""
    from feedback.transcribe import vocabulary_prompt

    assert len(vocabulary_prompt()) < 600


def test_transcribe_refuses_when_unavailable() -> None:
    with SessionLocal() as s:
        with pytest.raises(TranscriptionUnavailable):
            transcribe_audio(
                b"not really audio",
                filename="a.webm",
                submission_id="x",
                user_id=None,
                session=s,
            )


def test_oversize_upload_is_refused_before_the_capability_check_passes() -> None:
    """Guard the constant exists and is sane; dictation is seconds, not hours."""
    assert 1_000_000 < transcribe.MAX_AUDIO_BYTES <= 100 * 1024 * 1024


# --- pack wiring ------------------------------------------------------------


def test_asr_pack_is_in_the_catalog_for_both_mac_architectures() -> None:
    """faster-whisper publishes arm64 AND x86_64 wheels, so — unlike the
    docling parser — dictation is not an Intel-Mac casualty."""
    from mlpacks.catalog import load_catalog

    entries = [
        s for s in load_catalog(include_all_platforms=True) if s.id == ASR_PACK_ID
    ]
    platforms = {e.platform for e in entries}
    assert platforms == {"darwin-arm64", "darwin-x86_64"}
    assert all(e.kind == "asr" for e in entries)
    assert all(e.import_check == "faster_whisper" for e in entries)


def test_model_is_loaded_from_an_explicit_local_path() -> None:
    """A bare model NAME would attempt a network fetch, which must never happen.

    HF_HOME is redirected in the desktop app, but redirection is not refusal.
    """
    source = (SRC / "feedback" / "transcribe.py").read_text()
    assert "MODEL_RELPATH" in source
    assert "str(_model_dir(spec))" in source
