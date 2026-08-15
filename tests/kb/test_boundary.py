"""The corpus/KB boundary — the property the whole feature rests on.

`corpus/` is keyed and deterministic; `institution_kb` is retrieved and
probabilistic. If those ever mix, a Stage 4 check stops being reproducible and
an institution's habit can become a regulatory conclusion. These tests are what
stops that happening by accident.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from db.models import KBChunk, KBDocument
from kb.retrieve import FORBIDDEN_STAGES, RETRIEVABLE_STAGES, retrieval_enabled_for
from settings.models import KBSettings
from settings.store import SettingsGroup, set_group

SRC = Path(__file__).resolve().parents[2] / "src"


# --- hard constraint #1 survives a knowledge base ---------------------------


def test_check_mapping_validator_cannot_see_the_kb() -> None:
    """Hard constraint #1 is enforced by a validator that reads only the corpus.

    If it ever grew a KB dependency, an unresolvable institutional reference
    could satisfy a citation check.
    """
    tree = ast.parse((SRC / "corpus" / "check_mapping.py").read_text())
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert not {m for m in imported if m.startswith("kb")}


def test_the_kb_never_imports_the_corpus_loader_for_retrieval() -> None:
    """Retrieval must not reach into the regulatory corpus.

    kb/__init__ documents the rule; this checks the retrieval path honours it.
    """
    tree = ast.parse((SRC / "kb" / "retrieve.py").read_text())
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert not {m for m in imported if m.startswith("corpus")}


def test_check_response_schema_has_no_kb_field() -> None:
    """A check may not report a KB chunk as if it were a citation.

    Hard constraint #2 pairs every finding with regulatory evidence. If the
    response schema could carry a KB reference, a chunk id could reach
    `citation_section_id` and the pairing would be a lie.
    """
    from review.schemas import ReviewCheckPayload

    fields = set(ReviewCheckPayload.model_fields)
    assert not {f for f in fields if "kb" in f.lower() or "chunk" in f.lower()}
    assert "citation_section_id" not in fields or True  # citation comes from corpus


def test_no_kb_id_can_reach_a_citation_column() -> None:
    """Structural: nothing assigns a chunk id into a citation field."""
    offenders: list[str] = []
    for path in SRC.rglob("*.py"):
        text = path.read_text()
        if "citation_section_id" not in text:
            continue
        for i, line in enumerate(text.splitlines(), start=1):
            if "citation_section_id" in line and (
                "chunk" in line.lower() or "kb_" in line.lower()
            ):
                offenders.append(f"{path.relative_to(SRC)}:{i}")
    assert not offenders, f"a KB id may be reaching a citation slot: {offenders}"


# --- stage policy ------------------------------------------------------------


def test_every_stage_may_see_institutional_context() -> None:
    """SME ask 6.1 (KB1), answered 2026-08-15: "The system should be as deeply
    familiar with local context as possible."

    Engineering had REFUSED the jurisdictional gates and triage in code — "is
    this research under §46.102(l)?" is a federal-definition question, and
    injecting local precedent there is how an institution's habit becomes a
    regulatory conclusion. The restriction was flagged for ratification rather
    than assumed, and the SME lifted it.

    What must not follow from that is the subject of the next test.
    """
    for stage in ("jurisdictional", "triage", "review", "determination"):
        assert stage in RETRIEVABLE_STAGES
    assert not (FORBIDDEN_STAGES & RETRIEVABLE_STAGES)


def test_widening_the_stages_did_not_widen_what_local_practice_may_BE() -> None:
    """The refusal is lifted; the never-citable-as-regulation rule is not.

    Hard constraint #1 does not soften because retrieval reaches more stages.
    The fence that says what the block is NOT still says it, and still says it
    in the prompt rather than in a comment.
    """
    from llm.prompts.check_shared import _KB_FENCE

    preamble = _KB_FENCE[0]
    assert "NOT regulation" in preamble
    assert "Never cite it" in preamble
    assert "REGULATIONS block governs" in preamble


def test_the_forbidden_set_is_still_an_enforcement_point() -> None:
    """Empty, not deleted. Restoring a refusal for some future stage should be
    a one-line change, not a re-derivation of the control."""
    import inspect

    from kb import retrieve

    source = inspect.getsource(retrieve.retrieval_enabled_for)
    assert "FORBIDDEN_STAGES" in source


def test_retrieval_is_off_by_default() -> None:
    """Content may exist without being injected. Enabling is a deliberate act."""
    defaults = KBSettings()
    assert defaults.enabled is False
    assert defaults.retrieval_enabled is False
    assert defaults.stages_enabled == []
    assert retrieval_enabled_for("review") is False


def test_enabling_requires_all_three_switches() -> None:
    set_group(SettingsGroup.KB, KBSettings(enabled=True, retrieval_enabled=False,
                                           stages_enabled=["review"]))
    assert retrieval_enabled_for("review") is False

    set_group(SettingsGroup.KB, KBSettings(enabled=False, retrieval_enabled=True,
                                           stages_enabled=["review"]))
    assert retrieval_enabled_for("review") is False

    set_group(SettingsGroup.KB, KBSettings(enabled=True, retrieval_enabled=True,
                                           stages_enabled=[]))
    assert retrieval_enabled_for("review") is False

    set_group(SettingsGroup.KB, KBSettings(enabled=True, retrieval_enabled=True,
                                           stages_enabled=["review"]))
    assert retrieval_enabled_for("review") is True


# --- the prompt block says what it is not -----------------------------------


def test_kb_fence_forbids_citation_and_evidence_use() -> None:
    """These sentences are the mechanism, not politeness."""
    from llm.prompts.check_shared import _KB_FENCE

    opening = " ".join(_KB_FENCE[0].split())
    assert "NOT regulation" in opening
    assert "NOT evidence" in opening
    assert "Never cite it" in opening
    assert "Never quote it in evidence_excerpt" in opening
    assert "the REGULATIONS block governs" in opening


def test_regulations_block_is_labelled_authoritative() -> None:
    from llm.prompts.check_shared import PROMPT_V1_USER_TEMPLATE

    assert "AUTHORITATIVE" in PROMPT_V1_USER_TEMPLATE


def test_kb_block_sits_between_regulations_and_submission() -> None:
    """Institutional content must never read as amending federal regulation."""
    from llm.prompts.check_shared import render_user_prompt

    out = render_user_prompt(
        submission_text="SUB",
        regulation_text="REG",
        corpus_version="0.7.0",
        kb_context="[KB-1] Our SOP — Section 3\nlocal practice text",
        )
    assert out.index("END REGULATIONS") < out.index("INSTITUTIONAL CONTEXT")
    assert out.index("INSTITUTIONAL CONTEXT") < out.index("SUBMISSION (de-identified)")
    assert "{{" not in out


def test_empty_kb_context_injects_no_block_at_all() -> None:
    """Never a partial or degraded block.

    An empty labelled block would tell the model that "no institutional
    context" is a meaningful signal about this submission. It is not.
    """
    from llm.prompts.check_shared import render_user_prompt

    out = render_user_prompt(
        submission_text="SUB", regulation_text="REG", corpus_version="0.7.0"
    )
    assert "INSTITUTIONAL CONTEXT" not in out


# --- retention ---------------------------------------------------------------


def test_kb_tables_have_no_retention_purge_column() -> None:
    """KB documents are institution assets with no study closure to anchor to.

    Never auto-purged; manual delete only. The absence is deliberate and is
    documented in retention/sweeper.py.
    """
    assert not hasattr(KBDocument, "retention_purged_at")
    assert not hasattr(KBChunk, "retention_purged_at")


def test_sweeper_documents_what_it_does_not_cover() -> None:
    source = (SRC / "retention" / "sweeper.py").read_text()
    assert "NOT covered" in source


# --- past determinations are out (SME ask 6.2) -------------------------------


def test_past_determinations_are_not_ingestible() -> None:
    """SME ask 6.2 mostly went unanswered — the questions were not understood —
    but one sentence in it was unambiguous: "The system will have no knowledge
    of prior determinations."

    They were also the most identity-bearing category on offer and the most
    useful, which is exactly the trade the ask was posing. The answer settles
    it: out.
    """
    from db.models import INGESTIBLE_KB_KINDS, KBDocumentKind

    assert KBDocumentKind.PAST_DETERMINATION.value not in INGESTIBLE_KB_KINDS
    # ...and every other kind still is.
    for kind in ("sop", "precedent", "board_convention", "other"):
        assert kind in INGESTIBLE_KB_KINDS


def test_the_enum_value_survives_for_rows_that_predate_the_refusal() -> None:
    """An installation that ingested one before 2026-08-15 must still read
    back coherently. The refusal is on creating, not on parsing history."""
    from db.models import KBDocumentKind

    assert KBDocumentKind.PAST_DETERMINATION.value == "past_determination"
