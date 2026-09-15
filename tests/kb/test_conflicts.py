"""Detecting institutional policy that conflicts with the regulation, at ingest.

SME round two, item 2 (2026-09-14): "if policies/KB conflict with the regs,
VIA will call out the inconsistencies." The knowledge base was fenced as not
regulation; nothing checked whether it CONTRADICTED the regulation. This is
the check, and these tests pin its rules:

- a proposed conflict is stored only if its citation resolves through the
  corpus loader, and only if the section was one the model was shown;
- the spend cap refuses visibly, never silently;
- a missing embedding pack is `unavailable`, not "0 conflicts";
- re-checking the same text costs nothing (the determinism cache).

The model is stubbed throughout. Nothing here makes a real call.
"""

from __future__ import annotations

import json
import logging

import pytest
from sqlalchemy import select

from db.models import (
    AuditEvent,
    CacheStatus,
    ConflictCheckStatus,
    KBChunk,
    KBDocument,
    KBPolicyConflict,
    LLMCall,
)
from db.session import SessionLocal
from kb import conflicts as conflicts_module
from kb.conflicts import check_document_conflicts
from kb.embed import to_bytes
from llm_stub import _SeqProvider, make_factory
from settings.models import KBSettings
from settings.store import SettingsGroup, set_group

EXPEDITED = "45_CFR_46.110"
CONSENT = "45_CFR_46.116"

POLICY = (
    "Expedited review is available for research presenting greater than "
    "minimal risk to subjects when the PI requests it."
)

_NO_CONFLICT = json.dumps({"conflicts": []})


def _conflict(section_id: str = EXPEDITED, **overrides) -> str:
    body = {
        "section_id": section_id,
        "kind": "permits_forbidden",
        "policy_quote": "greater than minimal risk",
        "regulation_quote": "no more than minimal risk",
        "rationale": "The policy permits expedited review above the risk ceiling § 46.110 sets.",
    }
    body.update(overrides)
    return json.dumps({"conflicts": [body]})


class _Ready:
    available = True
    reason = "Ready."


class _Gone:
    available = False
    reason = "Embedding model is not installed."


class _FakeSectionIndex:
    """Always names the same candidate sections, in order."""

    def __init__(self, ids: list[str]) -> None:
        self.ids = ids

    def search(self, _vector, *, top_k: int) -> list[str]:
        return self.ids[:top_k]


@pytest.fixture(autouse=True)
def _pack_is_ready(monkeypatch):
    monkeypatch.setattr(conflicts_module, "embedding_capability", lambda: _Ready())
    monkeypatch.setattr(
        conflicts_module,
        "get_section_index",
        lambda: _FakeSectionIndex([EXPEDITED, CONSENT]),
    )


def _seed(texts: list[str] | None = None, *, embedded: bool = True) -> str:
    with SessionLocal() as s:
        doc = KBDocument(
            title="IRB SOP 7 — Expedited review",
            kind="sop",
            filename="sop7.pdf",
            original_path="/tmp/sop7.pdf",
        )
        s.add(doc)
        s.flush()
        for seq, text in enumerate(texts or [POLICY]):
            s.add(
                KBChunk(
                    kb_document_id=doc.id,
                    seq=seq,
                    heading=f"§ {seq}",
                    text=text,
                    content_sha256=f"{seq:064d}",
                    char_count=len(text),
                    embedding=to_bytes([1.0, 0.0]) if embedded else None,
                    embedding_dim=2 if embedded else None,
                )
            )
        s.commit()
        return doc.id


def _doc(doc_id: str) -> KBDocument:
    with SessionLocal() as s:
        doc = s.get(KBDocument, doc_id)
        s.expunge(doc)
        return doc


def _rows(doc_id: str) -> list[KBPolicyConflict]:
    with SessionLocal() as s:
        rows = list(
            s.scalars(
                select(KBPolicyConflict).where(
                    KBPolicyConflict.kb_document_id == doc_id
                )
            )
        )
        for r in rows:
            s.expunge(r)
        return rows


def _events(event_type: str) -> list[AuditEvent]:
    with SessionLocal() as s:
        rows = list(
            s.scalars(select(AuditEvent).where(AuditEvent.event_type == event_type))
        )
        for r in rows:
            s.expunge(r)
        return rows


# --- the prompt the model is given --------------------------------------


def test_the_call_carries_the_passage_and_the_candidate_sections() -> None:
    doc_id = _seed()
    stub = _SeqProvider(default=_NO_CONFLICT)
    check_document_conflicts(doc_id, provider_factory=make_factory(stub))

    assert len(stub.calls) == 1
    user = stub.calls[0]["messages"][0]["content"]
    assert POLICY in user
    assert f"({EXPEDITED})" in user, "the section body is injected, labelled by id"
    assert f"({CONSENT})" in user
    assert "45 CFR 46.110" in user
    with SessionLocal() as s:
        row = s.scalars(select(LLMCall)).one()
        assert row.prompt_id == "kb_conflict_check"
        assert row.sections_referenced == [EXPEDITED, CONSENT]
        assert row.kb_chunks_referenced and row.kb_chunks_referenced[0]["kb_document_id"] == doc_id


# --- what gets stored ---------------------------------------------------


def test_a_stubbed_conflict_is_stored_and_resolves_its_citation() -> None:
    from corpus.loader import citation_label

    doc_id = _seed()
    stub = _SeqProvider([_conflict()], default=_NO_CONFLICT)
    result = check_document_conflicts(doc_id, provider_factory=make_factory(stub))

    rows = _rows(doc_id)
    assert len(rows) == 1
    row = rows[0]
    assert row.section_id == EXPEDITED
    assert citation_label(row.section_id) == "45 CFR 46.110"
    assert row.kind == "permits_forbidden"
    assert row.policy_quote == "greater than minimal risk"
    assert row.regulation_quote == "no more than minimal risk"
    assert row.disposition == "open"
    assert row.llm_call_id is not None
    assert row.corpus_version
    assert row.detected_at is not None

    assert result.status is ConflictCheckStatus.DONE
    assert result.conflicts_found == 1
    doc = _doc(doc_id)
    assert doc.conflict_check_status == "done"

    detected = _events("kb.conflict_detected")
    assert len(detected) == 1
    assert detected[0].payload["conflict_id"] == row.id
    assert detected[0].payload["section_id"] == EXPEDITED
    assert detected[0].payload["kind"] == "permits_forbidden"
    # Prose stays in its domain table, never in an audit payload.
    assert "policy_quote" not in detected[0].payload
    assert "regulation_quote" not in detected[0].payload


def test_an_unresolvable_section_id_is_dropped() -> None:
    """Hard constraint 1, the same rule findings live under."""
    doc_id = _seed()
    stub = _SeqProvider([_conflict("45_CFR_46.999")], default=_NO_CONFLICT)
    result = check_document_conflicts(doc_id, provider_factory=make_factory(stub))

    assert _rows(doc_id) == []
    assert result.conflicts_found == 0
    assert result.status is ConflictCheckStatus.DONE
    assert _events("kb.conflict_detected") == []


def test_a_section_the_model_was_not_shown_is_dropped() -> None:
    """A real section outside the candidate list is a citation from memory:
    the model never saw that text, so its regulation_quote cannot be one."""
    doc_id = _seed()
    stub = _SeqProvider([_conflict("45_CFR_46.111")], default=_NO_CONFLICT)
    check_document_conflicts(doc_id, provider_factory=make_factory(stub))
    assert _rows(doc_id) == []


def test_an_empty_list_is_the_ordinary_answer() -> None:
    doc_id = _seed()
    stub = _SeqProvider(default=_NO_CONFLICT)
    result = check_document_conflicts(doc_id, provider_factory=make_factory(stub))
    assert result.status is ConflictCheckStatus.DONE
    assert result.chunks_checked == 1
    assert _rows(doc_id) == []
    assert _doc(doc_id).conflict_check_status == "done"


# --- failure modes say what they are ------------------------------------


def test_the_cap_refuses_visibly() -> None:
    set_group(SettingsGroup.KB, KBSettings(conflict_check_max_chunks=1))
    doc_id = _seed([POLICY, "Continuing review is annual.", "Third passage."])
    stub = _SeqProvider(default=_NO_CONFLICT)
    result = check_document_conflicts(doc_id, provider_factory=make_factory(stub))

    assert len(stub.calls) == 1, "nothing past the cap is sent to the model"
    assert result.status is ConflictCheckStatus.CAPPED
    doc = _doc(doc_id)
    assert doc.conflict_check_status == "capped"
    assert "1 of 3" in (doc.conflict_check_detail or "")
    assert "conflict_check_max_chunks" in (doc.conflict_check_detail or "")


def test_a_cap_of_zero_checks_nothing_and_says_so() -> None:
    set_group(SettingsGroup.KB, KBSettings(conflict_check_max_chunks=0))
    doc_id = _seed()
    stub = _SeqProvider(default=_NO_CONFLICT)
    result = check_document_conflicts(doc_id, provider_factory=make_factory(stub))
    assert stub.calls == []
    assert result.status is ConflictCheckStatus.CAPPED
    assert "0 of 1" in (_doc(doc_id).conflict_check_detail or "")


def test_no_embedding_pack_is_unavailable_not_zero_conflicts(monkeypatch) -> None:
    monkeypatch.setattr(conflicts_module, "embedding_capability", lambda: _Gone())
    doc_id = _seed()
    stub = _SeqProvider(default=_NO_CONFLICT)
    result = check_document_conflicts(doc_id, provider_factory=make_factory(stub))

    assert stub.calls == []
    assert result.status is ConflictCheckStatus.UNAVAILABLE
    doc = _doc(doc_id)
    assert doc.conflict_check_status == "unavailable"
    assert "not installed" in (doc.conflict_check_detail or "")


def test_unembedded_chunks_are_unavailable_too() -> None:
    """The pack answered Ready but the vectors were never written — the
    same fact from the check's side: nothing to rank sections with."""
    doc_id = _seed(embedded=False)
    stub = _SeqProvider(default=_NO_CONFLICT)
    result = check_document_conflicts(doc_id, provider_factory=make_factory(stub))
    assert stub.calls == []
    assert result.status is ConflictCheckStatus.UNAVAILABLE


def test_malformed_output_is_retried_strictly_then_reported() -> None:
    """One strict retry per passage; a passage that still cannot be parsed
    is counted as unchecked, and the document says so rather than claiming
    a clean bill."""
    doc_id = _seed([POLICY, "Continuing review is annual."])
    garbage = "I cannot produce JSON today."
    stub = _SeqProvider([garbage, garbage, _NO_CONFLICT], default=_NO_CONFLICT)
    result = check_document_conflicts(doc_id, provider_factory=make_factory(stub))

    assert len(stub.calls) == 3
    assert "CRITICAL" in stub.calls[1]["messages"][0]["content"]
    assert result.status is ConflictCheckStatus.FAILED
    assert result.chunks_checked == 1
    doc = _doc(doc_id)
    assert doc.conflict_check_status == "failed"
    assert "1 of 2" in (doc.conflict_check_detail or "")


def test_a_provider_failure_marks_the_document_failed() -> None:
    class _Boom:
        def send(self, **_):
            raise RuntimeError("provider down")

    doc_id = _seed()
    result = check_document_conflicts(doc_id, provider_factory=lambda _n: _Boom())
    assert result.status is ConflictCheckStatus.FAILED
    assert "provider down" in (_doc(doc_id).conflict_check_detail or "")


# --- spend --------------------------------------------------------------


def test_the_check_reports_its_spend() -> None:
    doc_id = _seed([POLICY, "Continuing review is annual."])
    stub = _SeqProvider(default=_NO_CONFLICT)
    result = check_document_conflicts(doc_id, provider_factory=make_factory(stub))
    # The stub charges 10 in / 5 out per call.
    assert result.input_tokens == 20
    assert result.output_tokens == 10

    checked = _events("kb.conflict_checked")
    assert len(checked) == 1
    payload = checked[0].payload
    assert payload["kb_document_id"] == doc_id
    assert payload["chunks_checked"] == 2
    assert payload["conflict_count"] == 0
    assert payload["input_tokens"] == 20
    assert payload["output_tokens"] == 10
    assert payload["status"] == "done"


def test_rechecking_the_same_text_is_served_from_the_cache() -> None:
    """The determinism cache keys on the whole rendered prompt, so the same
    passage against the same sections costs nothing the second time — and
    the open row is replaced, not duplicated."""
    doc_id = _seed()
    stub = _SeqProvider([_conflict()], default=_NO_CONFLICT)
    factory = make_factory(stub)
    check_document_conflicts(doc_id, provider_factory=factory)
    check_document_conflicts(doc_id, provider_factory=factory)

    assert len(stub.calls) == 1, "the second run must not reach the provider"
    with SessionLocal() as s:
        statuses = [r.cache_status for r in s.scalars(select(LLMCall)).all()]
    assert statuses == [CacheStatus.MISS, CacheStatus.HIT]
    assert len(_rows(doc_id)) == 1


def test_a_dispositioned_conflict_survives_a_recheck() -> None:
    """An administrator's decision is not undone by re-running the check."""
    doc_id = _seed()
    stub = _SeqProvider([_conflict()], default=_NO_CONFLICT)
    factory = make_factory(stub)
    check_document_conflicts(doc_id, provider_factory=factory)
    with SessionLocal() as s:
        row = s.scalars(select(KBPolicyConflict)).one()
        row.disposition = "dismissed"
        row.dismissal_reason = "The SOP predates the 2018 rule; superseded."
        s.commit()
    check_document_conflicts(doc_id, provider_factory=factory)
    rows = _rows(doc_id)
    assert [r.disposition for r in rows] == ["dismissed"]


def test_a_missing_document_is_a_no_op() -> None:
    result = check_document_conflicts("nope", provider_factory=lambda _n: None)
    assert result.status is ConflictCheckStatus.FAILED
    assert result.chunks_checked == 0


def test_a_dropped_citation_is_logged(caplog) -> None:
    doc_id = _seed()
    stub = _SeqProvider([_conflict("45_CFR_46.999")], default=_NO_CONFLICT)
    with caplog.at_level(logging.WARNING, logger="kb.conflicts"):
        check_document_conflicts(doc_id, provider_factory=make_factory(stub))
    assert any("45_CFR_46.999" in r.getMessage() for r in caplog.records)


# --- the section index and the ingest hook -------------------------------


def test_the_section_index_ranks_sections_by_cosine(monkeypatch) -> None:
    """The real index over two pinned sections, with the embedder stubbed to
    put each body on its own axis."""
    conflicts_module.invalidate_section_index()
    monkeypatch.setattr(
        conflicts_module,
        "embed_texts",
        lambda texts: [[1.0, 0.0] if i == 0 else [0.0, 1.0] for i, _ in enumerate(texts)],
    )
    index = conflicts_module.build_section_index([EXPEDITED, CONSENT])
    assert len(index) == 2
    assert index.search([0.9, 0.1], top_k=1) == [EXPEDITED]
    assert index.search([0.1, 0.9], top_k=1) == [CONSENT]
    assert index.search([0.1, 0.9], top_k=5) == [CONSENT, EXPEDITED]
    assert index.search([0.0, 0.0], top_k=5) == []


def test_ingest_runs_the_check_after_embedding(monkeypatch) -> None:
    from kb import ingest as ingest_module

    order: list[str] = []
    for step in ("parse_kb_document", "deidentify_kb_document", "chunk_kb_document", "embed_kb_document"):
        monkeypatch.setattr(ingest_module, step, lambda _id, _s=step: order.append(_s))
    monkeypatch.setattr(
        ingest_module,
        "check_document_conflicts",
        lambda _id: order.append("check_document_conflicts"),
    )
    ingest_module.ingest_kb_document("doc-1")
    assert order[-2:] == ["embed_kb_document", "check_document_conflicts"]
