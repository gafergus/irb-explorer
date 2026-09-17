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


#: spaCy refuses any text past ``nlp.max_length`` -- 1,000,000 characters by
#: default -- because its parser and NER models want roughly 1GB of working
#: memory per 100,000 characters. A real 1,118,934-character protocol hit this
#: on 2026-09-10 and the document was excluded from the review entirely.
SPACY_MAX_CHARS = 1_000_000

#: What we actually feed the analyzer at a time. Well under the hard limit, and
#: chosen for memory rather than for the limit: 100,000 characters is about a
#: gigabyte of peak working set, which a laptop and the frozen .app can both
#: afford. Raising `nlp.max_length` instead would clear the exception and buy a
#: memory error on a bigger document -- the size has to stop being unbounded
#: somewhere, and here is where it can be done without losing a word.
DEID_CHUNK_CHARS = 100_000

#: How far back from an ideal cut a real boundary is worth looking for. Beyond
#: this, chunks get lopsided for no benefit.
_BOUNDARY_SEARCH_FRACTION = 4

#: Widest boundary first. A named entity does not span a blank line, and very
#: rarely spans a newline, so cutting at one cannot slice a name or an MRN in
#: half -- which is the only way chunking could cause PHI to be missed.
_CHUNK_BOUNDARIES: tuple[str, ...] = ("\n\n", "\n", " ")


def _split_for_analysis(text: str, limit: int) -> list[tuple[int, str]]:
    """Split `text` into ``(offset, chunk)`` pairs no longer than `limit`.

    The chunks concatenate back into exactly the original string, and each
    offset is that chunk's position in it -- so a span found in a chunk can be
    reported in the coordinates of the document the analyst will read.

    A run longer than `limit` with no boundary in it (a base64 blob, a table
    with no spaces) is cut where it falls. That is the one case where an
    entity could be split, and it is logged.
    """
    if len(text) <= limit:
        return [(0, text)]

    chunks: list[tuple[int, str]] = []
    start = 0
    while start < len(text):
        if len(text) - start <= limit:
            chunks.append((start, text[start:]))
            break
        ideal = start + limit
        window = max(start + 1, ideal - limit // _BOUNDARY_SEARCH_FRACTION)
        end = ideal
        for separator in _CHUNK_BOUNDARIES:
            found = text.rfind(separator, window, ideal)
            if found != -1:
                end = found + len(separator)
                break
        else:
            logger.warning(
                "de-identification chunk boundary at %s falls inside an unbroken "
                "run; an entity spanning it could be missed",
                ideal,
            )
        chunks.append((start, text[start:end]))
        start = end
    return chunks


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


def _configure_tldextract_offline() -> None:
    """Make email validation deterministic and network-free.

    Presidio's email recognizer calls tldextract, whose process-global default
    otherwise downloads the public suffix list and writes a user cache on the
    first document. The library already ships a PSL snapshot; use it directly
    so de-identification never makes an undeclared outbound request or fails on
    a read-only desktop/container home directory.
    """
    import tldextract.tldextract as tldextract_module

    tldextract_module.TLD_EXTRACTOR = tldextract_module.TLDExtract(
        cache_dir=None,
        suffix_list_urls=(),
        fallback_to_snapshot=True,
    )


@lru_cache(maxsize=1)
def get_analyzer() -> AnalyzerEngine:
    """Build a Presidio AnalyzerEngine with custom recognizers attached.

    Cached — building the analyzer (and the spaCy NLP engine behind it) is
    expensive enough that we want exactly one per process.
    """
    _configure_tldextract_offline()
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
    wanted = list(entities or DEFAULT_ENTITIES)

    # Chunked so document length cannot decide whether a document is read at
    # all. A document under the limit is one chunk at offset zero, i.e. exactly
    # the single call this used to make.
    chunks = _split_for_analysis(text, DEID_CHUNK_CHARS)
    if len(chunks) > 1:
        logger.info(
            "de-identifying %s characters in %s chunks", len(text), len(chunks)
        )

    spans: list[Span] = []
    for offset, chunk in chunks:
        results: list[RecognizerResult] = engine.analyze(
            text=chunk,
            language=language,
            entities=wanted,
        )
        # Offsets are reported against the whole document, not the chunk: the
        # spans are what later maps an evidence excerpt back to its position in
        # the source, and a chunk is an implementation detail no reader sees.
        spans.extend(
            Span(
                start=offset + r.start,
                end=offset + r.end,
                entity_type=r.entity_type,
                score=float(r.score),
                text=chunk[r.start : r.end],
            )
            for r in results
        )
    spans.sort(key=lambda s: s.start)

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
