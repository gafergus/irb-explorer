"""Local speech-to-text for dictated analyst feedback.

**Audio is never persisted.** The upload goes to a ``NamedTemporaryFile``, is
transcribed, and is unlinked in a ``finally``. It never reaches
``ingest.storage``, never gets a locator, never gets a row. Three reasons, and
the first is the one that matters:

1. An analyst dictating will speak subject-identifying detail far more readily
   than they would type it — and audio cannot be run through Presidio. The
   transcript can be; the recording cannot.
2. Voice is biometric-adjacent, which changes the privacy story the product
   sells.
3. Retention has no policy for it, and a blob with no clock outlives everything
   it describes.

A structural test asserts this module does not import ``ingest.storage``, and
the audit event carries ``"audio_persisted": false`` as a positive assertion
rather than an absence.

**Transcription is not an LLM call** and writes no ``llm_calls`` row.
``llm_calls`` means "went through ``llm.client.call`` to a provider"; a local
model inference is a different thing and conflating them would corrupt both the
cost accounting and the meaning of the audit trail.

**No Web Speech fallback.** WKWebView's implementation is server-backed — it
ships the audio to Apple. An analyst dictating protocol content to a cloud ASR
is precisely what "your data never leaves the instance" forbids, and it would be
invisible to the audit log. When the pack is absent the button is disabled and
says why.
"""

from __future__ import annotations

import logging
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from audit.log import record_event
from mlpacks.catalog import get_spec, platform_matches
from mlpacks.models import PackSpec
from mlpacks.paths import complete_marker, pack_dir

log = logging.getLogger(__name__)

#: Pack id in ``corpus/ml_packs.yaml``. faster-whisper over CTranslate2:
#: publishes macOS wheels for BOTH arm64 and x86_64 and pulls no torch, so —
#: unlike the docling parser — dictation is not an Intel-Mac casualty.
ASR_PACK_ID = "whisper-small-en"

#: Relative path INSIDE the pack to the converted model directory. The
#: transcriber passes this explicit path, never a model name: HF_HOME is
#: redirected, but a bare name would still attempt a network fetch, and this
#: must never touch the network.
MODEL_RELPATH = "models/small.en"

#: Refuse absurd uploads before writing anything to disk. Feedback dictation is
#: seconds of speech, not a meeting recording.
MAX_AUDIO_BYTES = 25 * 1024 * 1024


class TranscriptionError(RuntimeError):
    """Transcription was attempted and failed."""


class TranscriptionUnavailable(TranscriptionError):
    """Dictation is not available — no pack, wrong platform, or disabled."""


@dataclass(frozen=True, slots=True)
class Capability:
    available: bool
    reason: str
    model: str | None = None


@dataclass(frozen=True, slots=True)
class Transcript:
    text: str
    duration_ms: int
    model: str
    pack_version: str


def _spec() -> PackSpec | None:
    try:
        return get_spec(ASR_PACK_ID)
    except (KeyError, LookupError):
        return None


def _model_dir(spec: PackSpec) -> Path:
    return pack_dir(spec) / MODEL_RELPATH


def dictation_capability() -> Capability:
    """Whether dictation can run right now, and why not when it cannot.

    The mic button reads this instead of guessing, so a disabled control and a
    422 from the transcribe endpoint cannot disagree.
    """
    from settings.models import FeedbackSettings
    from settings.store import SettingsGroup, get_group

    settings = get_group(SettingsGroup.FEEDBACK)
    assert isinstance(settings, FeedbackSettings)
    if not settings.dictation_enabled:
        return Capability(False, "Dictation is turned off in settings.")

    spec = _spec()
    if spec is None:
        return Capability(
            False,
            "No speech-to-text pack is published for this platform.",
        )
    if not platform_matches(spec):
        return Capability(
            False, "The speech-to-text pack does not support this platform."
        )
    if not complete_marker(spec).exists():
        return Capability(
            False,
            "Speech-to-text model is not installed. "
            "Install it from Admin → Components.",
        )
    if not _model_dir(spec).exists():
        return Capability(
            False,
            "The installed speech-to-text pack is missing its model files. "
            "Reinstall it from Admin → Components.",
        )
    return Capability(True, "Ready.", model=spec.version)


def _load_model(spec: PackSpec):
    """Import faster-whisper from the activated pack and open the local model."""
    try:
        from faster_whisper import WhisperModel  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - requires the pack
        raise TranscriptionUnavailable(
            "The speech-to-text pack is installed but not importable. "
            "Restart the application so it is activated on sys.path."
        ) from exc
    # An explicit local path — never a model name, which would try the network.
    return WhisperModel(str(_model_dir(spec)), device="cpu", compute_type="int8")


def transcribe_audio(
    data: bytes,
    *,
    filename: str,
    submission_id: str,
    user_id: str | None,
    session: Session,
) -> Transcript:
    """Transcribe an uploaded recording. The audio is discarded immediately.

    The caller owns the commit.
    """
    cap = dictation_capability()
    if not cap.available:
        raise TranscriptionUnavailable(cap.reason)
    if not data:
        raise TranscriptionError("empty audio upload")
    if len(data) > MAX_AUDIO_BYTES:
        raise TranscriptionError(
            f"audio too large ({len(data)} bytes); dictation is for short "
            f"feedback, not recordings"
        )

    spec = _spec()
    assert spec is not None  # capability check above already proved this
    suffix = Path(filename).suffix or ".webm"

    started = time.perf_counter()
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(data)
            tmp_path = tmp.name
        model = _load_model(spec)
        segments, _info = model.transcribe(tmp_path, language="en", vad_filter=True)
        text = "".join(segment.text for segment in segments).strip()
    except TranscriptionError:
        raise
    except Exception as exc:
        raise TranscriptionError(f"transcription failed: {exc}") from exc
    finally:
        # Unconditional. The audio does not survive this function on any path.
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:  # pragma: no cover - best effort
                log.warning("could not remove temporary audio file %s", tmp_path)

    duration_ms = int((time.perf_counter() - started) * 1000)

    # Content-free: how long it took and how much text came out, never the text.
    # `audio_persisted` is a positive assertion, not an absence.
    record_event(
        event_type="feedback.transcribed",
        submission_id=submission_id,
        user_id=user_id,
        payload={
            "duration_ms": duration_ms,
            "char_count": len(text),
            "audio_persisted": False,
            "pack_version": spec.version,
        },
        session=session,
    )
    return Transcript(
        text=text,
        duration_ms=duration_ms,
        model=ASR_PACK_ID,
        pack_version=spec.version,
    )


__all__ = [
    "ASR_PACK_ID",
    "Capability",
    "Transcript",
    "TranscriptionError",
    "TranscriptionUnavailable",
    "dictation_capability",
    "transcribe_audio",
]
