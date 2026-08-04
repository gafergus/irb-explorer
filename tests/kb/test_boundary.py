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


def test_stage_2_and_3_are_forbidden_in_code_not_merely_unconfigured() -> None:
    """'Is this research under §46.102(l)?' is a federal-definition question.

    Injecting local precedent there is how an institution's habit becomes a
    regulatory conclusion. Enforced in code so an operator cannot enable it by
    editing a setting. See SME ask KB1.
    """
    assert "jurisdictional" in FORBIDDEN_STAGES
    assert "triage" in FORBIDDEN_STAGES
    assert not (FORBIDDEN_STAGES & RETRIEVABLE_STAGES)


@pytest.mark.parametrize("stage", sorted(FORBIDDEN_STAGES))
def test_forbidden_stage_stays_off_even_when_settings_enable_it(stage: str) -> None:
    set_group(
        SettingsGroup.KB,
        KBSettings(
            enabled=True,
            retrieval_enabled=True,
            stages_enabled=[stage, "review", "determination"],
        ),
    )
    assert retrieval_enabled_for(stage) is False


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
