"""Repair the artefacts a PDF text extractor leaves behind.

Runs on every parsed document, both backends, from :func:`parsing.router.
parse_document` -- so there is one place where the text a reader gets is
decided, rather than one per backend.

Measured on thirteen real ClinicalTrials.gov postings (2026-09-10), the
shipped docling backend produced three kinds of damage, in this order of
frequency:

* **1,760 markdown escapes.** ``\\_\\_\\_\\_`` where the consent form has
  ``____``. A consent form is *made of* fill-in blanks and signature lines,
  so this one lands hardest exactly where it matters most.
* **86 HTML entities.** ``&gt;1mm`` where the protocol says ``>1mm``.
* **24 words split by a space.** ``participa tion``, ``st udy``,
  ``m easured`` -- justified text widens the inter-word gaps until the
  extractor's spacing threshold fires *inside* a word.

The first two are fixed at the source, by asking docling not to escape
(:mod:`parsing.docling_parser`); this module undoes them anyway, because the
Intel build pins an older docling and a repair that only works on one
architecture is not a repair.

**Why this is not cosmetic.** Both an LLM and a person read ``participa
tion`` as "participation" and quote it back spelled correctly -- so a finding
whose evidence excerpt is a perfectly honest quotation stops being a
substring of the document it came from. Measured on the 2026-09-10 run, a
naive substring check called 40 of 55 evidence excerpts missing when the
models had quoted correctly and the extractor was the thing that was wrong.
Downstream that means an analyst clicks a finding and the highlight does not
land.
"""

from __future__ import annotations

import html
import logging
import re
from collections import Counter

from parsing.docling_parser import ParsedDocument

log = logging.getLogger(__name__)

#: Markdown escapes docling emits. Undoing these cannot lose information: the
#: backslash is the escape, never content, and a literal backslash before one
#: of these characters is not something a PDF's text layer produces.
_MD_ESCAPE = re.compile(r"\\([_*#\[\]`~])")

#: Named and numeric HTML entities, counted before `html.unescape` runs so the
#: repair can be reported rather than done silently.
_ENTITY = re.compile(r"&(?:[A-Za-z][A-Za-z0-9]{1,31}|#\d{1,7}|#[xX][0-9A-Fa-f]{1,6});")

_WORD = re.compile(r"[A-Za-z]+")

#: A separator run between two word characters, e.g. the "  " in "risks  are".
_SEPARATOR = re.compile(r"(?<=\w)( +)(?=\w)")

#: Two alphabetic fragments with exactly one space between them, bounded by
#: non-letters. Both fragments are at least two characters: "a part" must not
#: be a candidate for "apart", and one-letter fragments carry no evidence.
_CANDIDATE = re.compile(r"(?<![A-Za-z])([A-Za-z]{2,}) ([A-Za-z]{2,})(?![A-Za-z])")

#: Interior runs of spaces. Leading whitespace is excluded deliberately -- it
#: is structure (a nested list item), not a gap between words.
_INTERIOR_RUN = re.compile(r"(?<=\S) {2,}(?=\S)")

#: How far either side of a candidate to look when judging spacing. A line is
#: the wrong unit: the extractor joins a justified paragraph into one long
#: line whose opening is single-spaced and whose tail is wide, so a whole-line
#: verdict dilutes the signal to nothing. Measured on a real ICF (2026-09-10),
#: three `st udy` splits sat on lines that were 49% and 33% wide overall while
#: their own neighbourhoods were plainly justified text.
_LOCAL_WINDOW = 80

#: A neighbourhood needs this many separators before its spacing says
#: anything. Below it, "most separators are wide" is a statement about three
#: or four spaces.
_MIN_SEPARATORS = 4

#: ...and this fraction of them must be two spaces or more for a single space
#: on that line to be anomalous enough to act on.
_WIDE_FRACTION = 0.5

#: A fragment appearing this often on its own is a word of this document, not
#: debris. Both fragments being words means the pair is probably two words.
#: Deliberately low: a genuine accident appears once or twice, and the cost of
#: guessing wrong is asymmetric (see `_NEVER_JOIN`).
_STANDALONE_MIN = 3

#: Pairs where both readings are ordinary English and the meaning differs, so
#: no amount of evidence from spacing settles it. "The risks may be greater"
#: must never become "The risks maybe greater" in a document a determination
#: will rest on. Listed rather than inferred, because the list is short and
#: the failure is silent.
_NEVER_JOIN: frozenset[tuple[str, str]] = frozenset(
    {
        ("may", "be"),
        ("can", "not"),
        ("in", "to"),
        ("a", "part"),
        ("some", "time"),
        ("some", "times"),
        ("any", "way"),
        ("any", "more"),
        ("every", "day"),
        ("all", "ready"),
        ("all", "together"),
    }
)


def _undo_markdown_escapes(text: str, counters: Counter[str]) -> str:
    counters["markdown_escapes"] += len(_MD_ESCAPE.findall(text))
    return _MD_ESCAPE.sub(r"\1", text)


def _undo_html_entities(text: str, counters: Counter[str]) -> str:
    counters["html_entities"] += len(_ENTITY.findall(text))
    return html.unescape(text)


def _vocabulary(text: str) -> tuple[frozenset[str], Counter[str]]:
    """The document's own word list, and how often each token stands alone.

    Using the document as its own dictionary is what makes the rejoin safe
    without shipping a lexicon: a split word's repaired form is nearly always
    written correctly somewhere else in the same document, and a pair of
    genuinely separate words concatenates into something the document has
    never said.

    **A fragment's own broken occurrences do not count as standing alone.**
    An extractor that splits a word once splits it every time it appears, so
    ``st udy`` four times makes ``st`` look like a word of this document with
    a frequency of four -- and the repair blocks itself, precisely on the
    documents that need it most. Measured on a real ICF (2026-09-10): three
    occurrences of ``st udy`` survived until candidate occurrences were
    discounted here.
    """
    tokens = [w.lower() for w in _WORD.findall(text)]
    vocab = frozenset(tokens)
    freq = Counter(tokens)
    for line in text.split("\n"):
        for match in _candidates(line):
            first, second = match.group(1).lower(), match.group(2).lower()
            if (first + second) in vocab:
                freq[first] -= 1
                freq[second] -= 1
    return vocab, freq


def _is_widely_spaced(text: str) -> bool:
    separators = _SEPARATOR.findall(text)
    if len(separators) < _MIN_SEPARATORS:
        return False
    wide = sum(1 for s in separators if len(s) >= 2)
    return wide >= _WIDE_FRACTION * len(separators)


def _candidates(line: str) -> list[re.Match[str]]:
    """Split-word candidates on `line`, judged against their own surroundings.

    Only matches whose neighbourhood is mostly wide-separated survive: that is
    what makes a single space anomalous rather than ordinary.
    """
    out: list[re.Match[str]] = []
    for match in _CANDIDATE.finditer(line):
        low = max(0, match.start() - _LOCAL_WINDOW)
        high = min(len(line), match.end() + _LOCAL_WINDOW)
        if _is_widely_spaced(line[low:high]):
            out.append(match)
    return out


def _rejoin_split_words(
    text: str, vocab: frozenset[str], freq: Counter[str], counters: Counter[str]
) -> str:
    """Join ``participa tion`` back into ``participation``.

    Two independent signals have to agree, and neither is sufficient alone:

    1. **Spacing.** Only inside a line whose word separators are mostly two
       spaces or more, where a single space is the anomaly. On a normally
       spaced line every space looks the same and the rule stays silent.
    2. **The document's own vocabulary.** The joined form must appear
       elsewhere in the document, and at least one fragment must not.

    Signal 1 alone would wreck ``the  possible release  of`` -- a line-wrap
    join arrives as a single space in exactly the same way a split word does.
    Signal 2 alone would fire on ordinary prose. Together they made 24 joins
    and refused 574 candidates across the 2026-09-10 corpus, with no wrong
    join found by inspection.
    """
    def accept(first: str, second: str) -> bool:
        lower = (first.lower(), second.lower())
        if lower in _NEVER_JOIN:
            return False
        if (first + second).lower() not in vocab:
            return False
        return not (
            freq[lower[0]] >= _STANDALONE_MIN and freq[lower[1]] >= _STANDALONE_MIN
        )

    out: list[str] = []
    for line in text.split("\n"):
        matches = _candidates(line)
        if not matches:
            out.append(line)
            continue
        pieces: list[str] = []
        cursor = 0
        for match in matches:
            first, second = match.group(1), match.group(2)
            if not accept(first, second):
                continue
            pieces.append(line[cursor : match.start()])
            pieces.append(first + second)
            cursor = match.end()
            counters["rejoined_words"] += 1
        pieces.append(line[cursor:])
        out.append("".join(pieces))
    return "\n".join(out)


def _collapse_interior_spaces(text: str, counters: Counter[str]) -> str:
    """Wide inter-word gaps become ordinary spaces.

    Justified text arrives with two or three spaces between every word, which
    is not how anyone quotes it. Collapsing is what lets an evidence excerpt
    match by plain substring instead of by a ladder of tolerances.
    """
    counters["collapsed_gaps"] += len(_INTERIOR_RUN.findall(text))
    return "\n".join(_INTERIOR_RUN.sub(" ", line) for line in text.split("\n"))


def normalize_text(
    text: str,
    *,
    vocab: frozenset[str] | None = None,
    freq: Counter[str] | None = None,
    counters: Counter[str] | None = None,
) -> str:
    """Repair one string. Order matters and is not arbitrary.

    Escapes and entities come out first so the vocabulary is built from real
    words; the rejoin runs before spaces are collapsed, because collapsing
    destroys the very signal it depends on.
    """
    if not text:
        return text
    counters = counters if counters is not None else Counter()
    text = _undo_markdown_escapes(text, counters)
    text = _undo_html_entities(text, counters)
    if vocab is None or freq is None:
        vocab, freq = _vocabulary(text)
    text = _rejoin_split_words(text, vocab, freq, counters)
    return _collapse_interior_spaces(text, counters)


def normalize_document(parsed: ParsedDocument) -> ParsedDocument:
    """Repair every field a downstream reader actually reads.

    Not just ``full_text_markdown``: ``kb.chunking`` walks sections, the
    section views render headings, and the required-docs check reads table
    markdown. Normalising one field would leave the others on damaged text
    and make the two disagree about what the document says.

    The vocabulary is built once from all of them together, so a word split in
    a section and written whole in the markdown is still repaired.
    """
    counters: Counter[str] = Counter()
    combined = "\n".join(
        [parsed.full_text_markdown]
        + [f"{s.heading}\n{s.text}" for s in parsed.sections]
        + [t.markdown for t in parsed.tables]
    )
    # Built from the escaped-and-unentitied text for the same reason
    # `normalize_text` unescapes first: `\_` is not a word.
    scratch: Counter[str] = Counter()
    vocab, freq = _vocabulary(
        _undo_html_entities(_undo_markdown_escapes(combined, scratch), scratch)
    )

    def fix(value: str) -> str:
        return normalize_text(value, vocab=vocab, freq=freq, counters=counters)

    parsed.full_text_markdown = fix(parsed.full_text_markdown)
    for section in parsed.sections:
        section.heading = fix(section.heading)
        section.text = fix(section.text)
    for table in parsed.tables:
        table.markdown = fix(table.markdown)
        if table.caption:
            table.caption = fix(table.caption)

    parsed.metadata["normalized"] = dict(counters)
    if counters:
        log.info("parser repairs applied: %s", dict(counters))
    return parsed
