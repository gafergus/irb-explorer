"""The same documents produce the same submission text, whatever they are called.

Two faults, one line. `assemble_submission_text` put the uploaded FILENAME in
the header of every document it handed the model:

    === protocol: Smith_Jane_consent.pdf ===

**Determinism.** The gateway keys a recorded answer on a hash of the whole
rendered prompt, so a filename in that prompt means renaming a file is enough
to miss the cache. Re-uploading the same study under a different name re-asked
the model and returned the same decisions in different prose -- reported from a
real install 2026-09-13. The content was identical; only the label had moved.

**Privacy, and this is the worse half.** A filename is never de-identified. It
is typed by whoever uploaded it and goes to the provider exactly as given, so
`Smith_Jane_consent.pdf` or `MRN4471822_protocol.pdf` walks past the entire
redaction pipeline. `audit.redact` already classifies `filename` as PII; the
prompt path did not, and the two must not disagree about that.

The document KIND is what the model needs -- which is regulated vocabulary,
chosen from a fixed enum, and carries no identity.
"""

from __future__ import annotations

from llm_stub import seed_submission

from db.models import DocumentKind
from db.session import SessionLocal
from submission_text import assemble_submission_text


def _text(submission_id: str) -> str:
    with SessionLocal() as session:
        return assemble_submission_text(session, submission_id)


def test_renaming_a_file_does_not_change_what_the_model_is_asked() -> None:
    """The reported bug: same study, different filename, same review."""
    a = seed_submission([(DocumentKind.PROTOCOL, "study.pdf", "The protocol text.")])
    b = seed_submission(
        [(DocumentKind.PROTOCOL, "study (1) FINAL v2.pdf", "The protocol text.")]
    )
    assert _text(a) == _text(b), (
        "identical content under a different name must hash identically, or the "
        "recorded answer cannot be replayed and the model is asked again"
    )


def test_a_filename_never_reaches_the_model() -> None:
    """Filenames are not de-identified and routinely carry names and numbers."""
    sid = seed_submission(
        [(DocumentKind.CONSENT, "Smith_Jane_MRN4471822.pdf", "The consent text.")]
    )
    text = _text(sid)
    for leak in ("Smith", "Jane", "4471822", ".pdf"):
        assert leak not in text, f"{leak!r} reached the prompt from the filename"


def test_the_document_kind_is_still_stated() -> None:
    """The model has to know what it is reading; kind is the part that says so,
    and unlike a filename it is a fixed vocabulary with no identity in it."""
    sid = seed_submission([(DocumentKind.PROTOCOL, "x.pdf", "Body text here.")])
    text = _text(sid)
    assert "protocol" in text.lower()
    assert "Body text here." in text


def test_two_documents_of_one_kind_stay_distinguishable() -> None:
    """NCT02015065 ships an adult consent and a paediatric assent. Collapsing
    them into two identically-headed blocks would lose the fact that there are
    two, which is exactly the case where a reviewer reading only one goes
    wrong."""
    sid = seed_submission(
        [
            (DocumentKind.CONSENT, "adult.pdf", "Adult consent body."),
            (DocumentKind.CONSENT, "assent.pdf", "Assent body."),
        ]
    )
    text = _text(sid)
    assert "Adult consent body." in text and "Assent body." in text
    headers = [ln for ln in text.splitlines() if ln.startswith("===")]
    assert len(headers) == 2
    assert headers[0] != headers[1], "two documents must not present as one"


def test_two_studies_with_the_same_documents_hash_identically() -> None:
    """The property stated as the product owner put it: the TITLE never changes
    the answer, the CONTENT always can.

    This is the end-to-end version -- not "the text matches" but "the gateway
    computes the same key", which is what actually decides whether the recorded
    answer is replayed or the model is asked again.
    """
    from llm.client import _serialize_messages
    from ingest.storage import write_llm_blob

    same_a = seed_submission([(DocumentKind.PROTOCOL, "a.pdf", "Identical body.")])
    same_b = seed_submission([(DocumentKind.PROTOCOL, "b (final) v3.pdf", "Identical body.")])
    different = seed_submission([(DocumentKind.PROTOCOL, "a.pdf", "Different body.")])

    def key(sid: str) -> str:
        return write_llm_blob(_serialize_messages(
            [{"role": "user", "content": _text(sid)}], "system"
        ))

    assert key(same_a) == key(same_b), "a rename must not re-ask the model"
    assert key(same_a) != key(different), "changed content must re-ask the model"


def test_the_order_documents_were_uploaded_in_does_not_change_the_prompt() -> None:
    """The same documents, attached in a different order, are the same study.

    Found on the built 2026-09-21 bundle: `assemble_submission_text` ordered by
    `created_at`, so uploading the protocol before the consent form and
    uploading it after produced two different prompts for the same set of
    documents -- different hash, cache miss, the model asked a second time. The
    verdicts agreed, which is the point: the answers were the same and the
    product could not tell they would be, so it paid to find out.

    Upload order is an accident of how an analyst dragged files into a browser.
    It is not a fact about the submission, and it must not be in the prompt --
    the same reason the filename is not (see the module docstring).
    """
    forwards = seed_submission(
        [
            (DocumentKind.PROTOCOL, "p.pdf", "The protocol body."),
            (DocumentKind.CONSENT, "c.pdf", "The consent body."),
        ]
    )
    backwards = seed_submission(
        [
            (DocumentKind.CONSENT, "c.pdf", "The consent body."),
            (DocumentKind.PROTOCOL, "p.pdf", "The protocol body."),
        ]
    )
    assert _text(forwards) == _text(backwards), (
        "the order files were attached in must not decide what the model is asked"
    )


def test_two_documents_of_one_kind_are_ordered_by_their_own_text() -> None:
    """Within a kind there is no meaningful order, so the tie is broken on the
    only thing that is a fact about the documents: the text the model reads.

    Not the id (a per-install uuid), not the filename (not de-identified, and
    already kept out of the prompt), not `created_at` (upload order). Two
    installs holding the same adult consent and paediatric assent produce the
    same prompt, whichever was attached first.
    """
    a = seed_submission(
        [
            (DocumentKind.CONSENT, "adult.pdf", "Adult consent body."),
            (DocumentKind.CONSENT, "assent.pdf", "Assent body."),
        ]
    )
    b = seed_submission(
        [
            (DocumentKind.CONSENT, "assent.pdf", "Assent body."),
            (DocumentKind.CONSENT, "adult.pdf", "Adult consent body."),
        ]
    )
    assert _text(a) == _text(b)
    # And the "1 of 2" labels have to follow the same order, or the two studies
    # agree on the bodies and disagree on which one is first.
    assert _text(a).index("Adult consent body.") < _text(a).index("Assent body.")
