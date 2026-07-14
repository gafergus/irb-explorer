"""Stage 1 of de-identification: Presidio + custom recognizers.

Operates on parsed-document text. Returns a redacted string plus the spans
detected, with original offsets so evidence excerpts can later be mapped back
to source position.

Per design.md §5.3, this is the deterministic, locally-run pass. The LLM
verification pass in :mod:`deidentify.llm_verification` runs after and catches
residue Presidio missed.
"""

from __future__ import annotations

import importlib.util
import logging
from functools import lru_cache

from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpEngineProvider
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

# Best model first. `lg` ships as the optional `spacy-en-lg` ML pack (and is in
# the dev venv); `sm` is bundled in the .app so de-id always works out of the box.
SPACY_MODEL_PREFERENCE: tuple[str, ...] = ("en_core_web_lg", "en_core_web_sm")


class Span(BaseModel):
    start: int
    end: int
    entity_type: str
    score: float
    text: str = ""


class DeidResult(BaseModel):
    redacted_text: str
    spans: list[Span] = Field(default_factory=list)

    @property
    def span_count(self) -> int:
        return len(self.spans)


# Default set covers the 18 HIPAA identifiers. Order doesn't matter for
# detection, but listing explicitly documents intent.
DEFAULT_ENTITIES: tuple[str, ...] = (
    "PERSON",
    "DATE_TIME",
    "LOCATION",
    "US_SSN",
    "MEDICAL_LICENSE",
    "US_DRIVER_LICENSE",
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "URL",
    "IP_ADDRESS",
    "CREDIT_CARD",
    # Custom recognizers below contribute these.
    "MRN",
    "STUDY_SITE_ID",
)


def _custom_recognizers() -> list[PatternRecognizer]:
    """Build the custom recognizers tuned for clinical-trial documents."""
    mrn = PatternRecognizer(
        supported_entity="MRN",
        name="MRNRecognizer",
        patterns=[
            Pattern(
                name="mrn_explicit",
                regex=r"\b(?:MRN|Medical\s+Record\s+(?:Number|No\.?|#))[:\s#]*([A-Z]{0,3}\d{5,10})\b",
                score=0.85,
            ),
        ],
        context=["mrn", "medical record"],
    )

    # 3-letter site codes followed by 3-5 digits, e.g. "Site 042" or "STAN-0123".
    site = PatternRecognizer(
        supported_entity="STUDY_SITE_ID",
        name="StudySiteRecognizer",
        patterns=[
            Pattern(
                name="site_code",
                regex=r"\b(?:Site|Center)\s+(?:[A-Z]{1,4}-?)?\d{2,5}\b",
                score=0.65,
            ),
        ],
        context=["site", "center", "investigator"],
    )

    return [mrn, site]


def resolve_spacy_model() -> str:
    """Return the best spaCy model actually present in this process.

    Presidio's default engine names ``en_core_web_lg`` and, when it is absent,
    tries to *download* it. That shells out to pip — it cannot work inside the
    frozen .app, where it hangs de-id forever instead of failing. So we only ever
    hand Presidio a model we have already confirmed is importable.

    ``lg`` arrives via the optional ``spacy-en-lg`` ML pack (activated onto
    sys.path at startup); ``sm`` is bundled, so de-id works with no packs.
    """
    for model in SPACY_MODEL_PREFERENCE:
        if importlib.util.find_spec(model) is not None:
            return model
    raise RuntimeError(
        "No spaCy model available for de-identification. Expected one of: "
        f"{', '.join(SPACY_MODEL_PREFERENCE)}."
    )


@lru_cache(maxsize=1)
def get_analyzer() -> AnalyzerEngine:
    """Build a Presidio AnalyzerEngine with custom recognizers attached.

    Cached — building the analyzer (and the spaCy NLP engine behind it) is
    expensive enough that we want exactly one per process.
    """
    model = resolve_spacy_model()
    if model != SPACY_MODEL_PREFERENCE[0]:
        logger.warning(
            "De-identifying with spaCy '%s'. Install the 'spacy-en-lg' ML pack "
            "(Admin → Components) for higher PHI recall.",
            model,
        )
    nlp_engine = NlpEngineProvider(
        nlp_configuration={
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": "en", "model_name": model}],
        }
    ).create_engine()

    engine = AnalyzerEngine(nlp_engine=nlp_engine, supported_languages=["en"])
    for recognizer in _custom_recognizers():
        engine.registry.add_recognizer(recognizer)
    return engine


def deidentify_text(
    text: str,
    *,
    language: str = "en",
    entities: tuple[str, ...] | None = None,
) -> DeidResult:
    """Run Presidio over `text` and return a redacted copy plus span list.

    Redaction format mirrors what the LLM verification pass expects:
    ``<REDACTED:ENTITY_TYPE>`` so the LLM understands what was masked.
    """
    if not text:
        return DeidResult(redacted_text="", spans=[])

    engine = get_analyzer()
    results: list[RecognizerResult] = engine.analyze(
        text=text,
        language=language,
        entities=list(entities or DEFAULT_ENTITIES),
    )

    spans = sorted(
        (
            Span(
                start=r.start,
                end=r.end,
                entity_type=r.entity_type,
                score=float(r.score),
                text=text[r.start : r.end],
            )
            for r in results
        ),
        key=lambda s: s.start,
    )

    redacted = _apply_redactions(text, spans)
    return DeidResult(redacted_text=redacted, spans=spans)


def _apply_redactions(text: str, spans: list[Span]) -> str:
    """Rewrite text replacing each span with `<REDACTED:ENTITY>`."""
    if not spans:
        return text
    out: list[str] = []
    cursor = 0
    # Walk spans in order; merge overlaps so we never emit overlapping markers.
    for span in spans:
        if span.start < cursor:
            continue  # contained within a previous span — skip
        out.append(text[cursor : span.start])
        out.append(f"<REDACTED:{span.entity_type}>")
        cursor = span.end
    out.append(text[cursor:])
    return "".join(out)
