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

**Off by default.** SME ask 5.2 Q3 (2026-08-15), asked whether dictation should
default on or off at a new installation: "Off." ``FeedbackSettings``
carries that; an institution turns it on deliberately.

**Analyst feedback is expected to be free of patient information.** Ask 5.2 Q1
asked whether written feedback about a submission is expected to be free of
identifiers or understood to contain them as a matter of course, and the answer
was "Its free from patient data." That is the policy this module rests on, and
it is why a transcript is stored as written rather than run through the
de-identification pipeline — that pipeline is built for uploaded documents and
would mangle an analyst's shorthand. It also means the analyst is accountable
for what they say, which the edit-before-save flow supports: they always see
the transcript before anything is stored (ask 5.2 Q4 was "Unsure", so the
current behaviour stands).

Ask 5.2 Q2 declined a pre-recording reminder ("No need for that"), and Q5 kept
the dictated-note provenance visible to other analysts ("The note should be
available").

**Model choice was never measured.** Ask 5.1 asked for 2–3 minutes of an
analyst reading feedback aloud so the error rate on IRB vocabulary could be
measured and the model size chosen on evidence. The answer was "Will send";
nothing arrived and the ask cycle has closed. The pack size is therefore an
engineering guess, and :data:`IRB_VOCABULARY` is the mitigation — it biases
decoding toward the terms the SME did name as most damaging to get wrong.
"""

from __future__ import annotations

import logging
import os
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from audit.log import record_event
from mlpacks.catalog import get_spec, platform_matches
from mlpacks.models import PackSpec
from mlpacks.paths import complete_marker, pack_dir
from submission_text import assemble_submission_text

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

#: Vocabulary the decoder is biased toward, in priority order.
#:
#: SME ask 5.1 Q2, asked which terms would be most damaging to get wrong:
#: "I think anything regarding the risk determination(s) in the study, those
#: would be damaging to get wrong." So the risk-determination vocabulary leads,
#: and everything else follows it.
#:
#: Why this matters more than it looks: a mis-transcribed risk determination is
#: worse than no transcription, because it reads as correct. "Minimal risk" and
#: "greater than minimal risk" differ by three words that a general speech
#: model has no reason to weight, and an analyst skim-reading their own
#: transcript will not catch the inversion.
#:
#: faster-whisper takes this as ``initial_prompt`` — a decoding hint, not a
#: constraint. It cannot force a word, and it cannot invent one; it shifts the
#: prior. Keep the list short: an over-long prompt eats the context the model
#: has for the actual speech.
IRB_VOCABULARY: tuple[str, ...] = (
    # Risk determinations first — the SME's own priority.
    "minimal risk",
    "greater than minimal risk",
    # Review pathways and the vocabulary around them.
    "exempt",
    "expedited",
    "convened",
    "limited IRB review",
    "stipulation",
    "contingent approval",
    # Citations. "Forty-five CFR forty-six point one eleven (a)(4)" is the
    # shape an analyst actually says.
    "45 CFR 46.111",
    "45 CFR 46.116",
    "21 CFR 50",
    "21 CFR 56",
    "subpart B",
    "subpart C",
    "subpart D",
    # Terms of art a general model will not have seen in this sense.
    "reportable new information",
    "RNI",
    "DSMB",
    "HIPAA authorization",
    "IRB",
    "PI",
    "IFU",
    "IND",
    "IDE",
    "non-significant risk device",
)


#: Words that start a sentence or head a section and would otherwise look like
#: proper nouns to a capitalisation-based extractor.
_NOT_PROPER_NOUNS = frozenset(
    """the this that these those a an and or but if then when while for with
    without from into onto upon about above below under over between during
    subjects subject participants participant study studies protocol
    consent risk risks board irb pi si data safety monitoring plan review
    it is are was were will shall should must may can based query please
    however therefore additionally furthermore first second third finally
    limited english proficiency significant nonsignificant clinical
    investigator sponsor investigational device drug""".split()
)

#: Capitalised tokens that are regulatory furniture rather than study names.
#: They transcribe correctly already — the measurement showed the regulatory
#: half needs no help — so they would only spend the budget.
_GENERIC_CAPITALISED = frozenset(
    {"fda", "cfr", "cfr part", "irb", "hhs", "ohrp", "nih", "hipaa", "usa",
     "united states", "appendix", "section", "table", "figure"}
)

#: Whisper conditions on at most ~224 tokens of prior text. Past that the model
#: starts losing the context it has for the actual speech, so the study-specific
#: half of the hint is capped hard.
MAX_STUDY_TERMS = 12


def study_terms(text: str, *, limit: int = MAX_STUDY_TERMS) -> tuple[str, ...]:
    """Proper nouns from a submission — device and drug names, mostly.

    This is the error class that measurement actually found. On a 2m17s SME
    dictation (2026-08-18) the general :data:`IRB_VOCABULARY` hint changed 4
    tokens out of 328: two were punctuation, and two were a device brand name
    it got wrong with the hint and without it. Every risk determination and
    every regulatory citation was already correct. What the model missed was
    "Aerin Medical Vivaer Stylus", which no general IRB word list could ever
    contain — it is specific to one study.

    But we are never transcribing in the abstract: the analyst is dictating
    about a submission whose documents this system has already parsed. The
    names it is about to mishear are sitting in that text.

    Reads the DE-IDENTIFIED text, which matters twice over. It is the copy this
    system is allowed to reason from, and person names have already been
    removed from it — so biasing the decoder toward "whatever looks like a name
    in this study" cannot bias it toward a patient.
    """
    #: A capitalised run of 1-4 words: "Vivaer", "Aerin Medical Vivaer Stylus".
    pattern = r"\b[A-Z][a-zA-Z0-9-]{2,}(?:\s+[A-Z][a-zA-Z0-9-]{2,}){0,3}"
    out: list[str] = []
    seen: set[str] = set()
    for match in re.finditer(pattern, text):
        phrase = match.group(0).strip()
        # Sentence-initial capitalisation is not a name. "The study" and
        # "Subjects" would otherwise flood the list and crowd out the one
        # term that matters.
        words = phrase.split()
        # Trim leading/trailing stop-words: a sentence starting "The Vivaer
        # Stylus is..." should contribute "Vivaer Stylus", not "The Vivaer
        # Stylus" — the article is not part of the name and spends budget.
        while words and words[0].lower() in _NOT_PROPER_NOUNS:
            words.pop(0)
        while words and words[-1].lower() in _NOT_PROPER_NOUNS:
            words.pop()
        if not words:
            continue
        phrase = " ".join(words)
        key = phrase.lower()
        # Anything the general list already carries is a wasted slot — and
        # regulatory boilerplate ("CFR Part", "FDA") is exactly what the
        # measurement showed was already transcribing correctly.
        if any(key in known.lower() or known.lower() in key for known in IRB_VOCABULARY):
            continue
        if key in _GENERIC_CAPITALISED:
            continue
        if key in seen:
            continue
        seen.add(key)
        out.append(phrase)
        if len(out) >= limit:
            break
    return tuple(out)


def vocabulary_prompt(extra: tuple[str, ...] = ()) -> str:
    """The decoding hint passed to the ASR model as ``initial_prompt``.

    Rendered as a sentence rather than a bare word list: whisper-family models
    condition on prior *text*, so a list reads as an unusual context and biases
    less well than prose containing the same terms.

    ``extra`` carries the study-specific proper nouns from :func:`study_terms`.
    They go LAST: the general IRB terms are the ones the SME named as most
    damaging to get wrong, and whisper weights the end of the prompt most, but
    the regulatory half was already transcribing correctly without any hint —
    so the study names are what the tail of the prompt is best spent on.
    """
    prompt = (
        "The following is IRB regulatory dictation. It uses terms such as "
        + ", ".join(IRB_VOCABULARY)
        + "."
    )
    if extra:
        prompt += " This review concerns " + ", ".join(extra) + "."
    return prompt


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


def _study_terms_for(session: Session, submission_id: str) -> tuple[str, ...]:
    """Proper nouns from the submission being dictated about, or ``()``.

    Never raises. A missing or unparsed submission is a perfectly ordinary
    state — the analyst may be dictating before intake finishes — and it costs
    only the study-specific half of the hint. Failing the transcription over it
    would trade a working feature for a better one.
    """
    try:
        return study_terms(assemble_submission_text(session, submission_id))
    except Exception:  # noqa: BLE001 - a hint is never worth failing over
        log.debug("no submission text for %s; general vocabulary only", submission_id)
        return ()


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
        segments, _info = model.transcribe(
            tmp_path,
            language="en",
            vad_filter=True,
            # Bias decoding toward IRB vocabulary — above all the risk
            # determinations, which the SME named as the most damaging to get
            # wrong (ask 5.1 Q2). A mis-transcribed determination looks right.
            #
            # Plus the proper nouns from THIS submission. Measured on a 2m17s
            # SME dictation (2026-08-18): the general list alone left the
            # device name as "vivir", and adding the study's own terms turned
            # it into "Vivaer". See `study_terms`.
            initial_prompt=vocabulary_prompt(_study_terms_for(session, submission_id)),
        )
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
