"""The parser damages text; this is the repair pass that undoes it.

Every artefact tested here was observed in real ClinicalTrials.gov postings
on 2026-09-10, parsed by the shipped docling backend. The counts in each
docstring are what that run measured across thirteen documents.
"""

from __future__ import annotations

from parsing import normalize
from parsing.docling_parser import ParsedDocument, Section, Table


def test_markdown_escapes_are_undone() -> None:
    """docling escapes the fill-in blanks that every consent form is made of.

    453 of these in one ICF alone. `____` is how a consent form writes a
    signature line, and `\\_\\_\\_\\_` is not that.
    """
    assert normalize.normalize_text(r"Signed, \_\_\_\_\_\_ on \_\_\_\_") == (
        "Signed, ______ on ____"
    )


def test_html_entities_are_unescaped() -> None:
    """`&gt;1mm` where the protocol says `>1mm`. 86 across five documents."""
    out = normalize.normalize_text("lesions &gt;1mm and &lt;5mm, safety &amp; efficacy")
    assert out == "lesions >1mm and <5mm, safety & efficacy"


def test_a_word_split_by_the_extractor_is_rejoined() -> None:
    """The headline artefact: `participa tion`, `st udy`, `m easured`.

    Justified text gives wide inter-word gaps, so the extractor's spacing
    threshold fires *inside* a word. The give-away is that the surrounding
    separators are two spaces and this one is a single space.
    """
    text = (
        "There  are  no  known  medical  risks  related  to  participa tion  in  "
        "this  study.  Your  st udy  records  are  confidential.\n"
        "The study is a study of participation."
    )
    out = normalize.normalize_text(text)
    assert "participation" in out
    assert "participa tion" not in out
    assert "study records" in out


def test_a_line_wrap_join_is_not_mistaken_for_a_split() -> None:
    """`possible release` sits in the same wide-gap region and is two words.

    This is the pair that makes spacing alone insufficient: a line-wrap join
    and an intra-word split both arrive as a single space. Only the document's
    own vocabulary separates them.
    """
    text = (
        "The  greatest  risk  is  the  possible release  of  your  personal  "
        "health  information  today.\nRelease of information is possible."
    )
    out = normalize.normalize_text(text)
    assert "possible release" in out
    assert "possiblerelease" not in out


def test_an_ambiguous_english_pair_is_never_joined() -> None:
    """`may be` must not become `maybe` — that changes what the sentence says.

    The rejoin fails safe: leaving a real artefact unrepaired costs us the
    text we have today, while a wrong join corrupts meaning in a document a
    determination will rest on.
    """
    text = (
        "The  risks  may be  greater  for  some  people  in  this  study  group.\n"
        "Maybe so. It may be. Be careful. This may happen.\n"
    )
    assert "maybe greater" not in normalize.normalize_text(text)


def test_a_join_requires_the_document_to_attest_the_word() -> None:
    """No evidence for the joined form in the document means no join."""
    text = "The  quick  brown  fo xy  jumps  over  the  lazy  dog  again  today."
    assert "fo xy" in normalize.normalize_text(text)


def test_normal_single_spaced_prose_is_left_alone() -> None:
    """The rule must not fire on a document the extractor handled correctly.

    A document whose word separator is one space carries no signal that any
    particular space is anomalous, so nothing is joined there.
    """
    text = "The study is a study of participation in a research protocol.\n" * 3
    assert normalize.normalize_text(text) == text


def test_runs_of_spaces_collapse_but_indentation_survives() -> None:
    """Wide gaps become ordinary spaces so an evidence quote can match.

    Leading whitespace is structure (nested list items) and is preserved.
    """
    out = normalize.normalize_text("  - item  one  here\nplain  text  line")
    assert out == "  - item one here\nplain text line"


def test_normalizing_a_document_covers_every_field_a_reader_uses() -> None:
    """Sections and tables are read directly; normalizing only the markdown
    would leave the KB chunker and the section views on damaged text."""
    parsed = ParsedDocument(
        sections=[Section(level=1, heading=r"RISKS \_\_", text="lesions &gt;1mm")],
        tables=[Table(index=0, markdown=r"| a \_ | b &amp; c |")],
        full_text_markdown=r"RISKS \_\_ lesions &gt;1mm",
    )
    out = normalize.normalize_document(parsed)
    assert out.sections[0].heading == "RISKS __"
    assert out.sections[0].text == "lesions >1mm"
    assert "&amp;" not in out.tables[0].markdown
    assert "&gt;" not in out.full_text_markdown


def test_what_was_repaired_is_recorded_on_the_document() -> None:
    """An analyst looking at a quote that will not highlight deserves to be
    able to find out that the parser rewrote the text underneath it."""
    parsed = ParsedDocument(full_text_markdown=r"a &gt; b and \_\_ blank")
    out = normalize.normalize_document(parsed)
    repairs = out.metadata["normalized"]
    assert repairs["html_entities"] == 1
    assert repairs["markdown_escapes"] == 2


def test_a_word_split_the_same_way_every_time_is_still_repaired() -> None:
    """An extractor that breaks a word once breaks it everywhere.

    Regression, found on a real ICF (2026-09-10): three occurrences of
    `st udy` survived the repair because `st` now looked like a frequent
    standalone word of this document -- its own broken occurrences were being
    counted as evidence that it was a word. The repair blocked itself exactly
    on the document that needed it most.
    """
    line = "Your  st udy  records  are  confidential  and  held  securely  here.\n"
    text = line * 4 + "This study is a study of a study protocol.\n"
    out = normalize.normalize_text(text)
    assert "st udy" not in out
    assert out.count("study records") == 4


def test_discounting_broken_occurrences_does_not_unblock_an_ambiguous_pair() -> None:
    """`can not` must stay two words even though the discount applies to it.

    The discount lowers a fragment's standalone count; it must not lower it
    far enough to make a genuine English word look like debris.
    """
    text = (
        "You  can not  be  required  to  take  part  in  this  research  study.\n"
        "You can decide. You can withdraw. You can ask. It is not required.\n"
        "Cannot is a word that appears here.\n"
    )
    assert "can not" in normalize.normalize_text(text)


def test_a_split_survives_on_a_line_that_is_only_partly_justified() -> None:
    """The extractor joins a whole paragraph into one line, and justification
    varies down it. Judging the line as a whole diluted the signal below the
    threshold and lost three real repairs on a single real ICF (2026-09-10) --
    so the verdict is taken from the candidate's own neighbourhood.
    """
    narrow = "To process your payment you will be asked to complete a form. "
    wide = (
        "Your  records  are  confidential  and  are  held  securely  in  a  "
        "locked  cabinet  at  the  st udy  site  for  the  duration  of  the  "
        "research  and  afterwards."
    )
    text = narrow * 2 + wide + "\nThis study is a study of a study protocol."
    out = normalize.normalize_text(text)
    assert "st udy" not in out
    assert "study site" in out
