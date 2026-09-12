"""Why retrieval returned nothing has to be recoverable afterwards.

Retrieval returns no chunks for four different reasons, and until now all
four looked the same from outside: no KB block in the prompt, no log line, no
audit record, `kb_chunks_referenced` NULL. So "the knowledge base found
nothing relevant" and "the knowledge base could not run at all" were
indistinguishable, and the second one is a misconfiguration somebody needs to
fix.

That silence has already cost two measurements. Both causes produced an empty
KB and neither announced itself:

* the ML pack resolved under the pre-rename data directory, so
  `embedding_capability()` reported it not installed (fixed in 49061ec); and
* the pack present on disk but absent from `sys.path`, where the capability
  check -- which tests the filesystem, not importability -- says "Ready." and
  `embed_texts` then raises `EmbeddingUnavailable`. `src/app.py` documents
  that one biting the Docker image; it bites any process that does not call
  `activate_installed_packs()`, which will include the Arq workers at R8.

Returning no chunks is still right. Partial institutional context is worse
than none, because the model cannot tell which it received. What changes here
is that the reason travels with the result.
"""

from __future__ import annotations

from db.session import SessionLocal
from kb import retrieve as retrieve_module
from kb.retrieve import RetrievalOutcome, retrieve
from settings.models import KBSettings
from settings.store import SettingsGroup, set_group


def _kb(**kw) -> None:
    set_group(SettingsGroup.KB, KBSettings(**kw))


def test_retrieval_disabled_for_the_stage_says_so(monkeypatch) -> None:
    _kb(enabled=False)
    with SessionLocal() as session:
        result = retrieve(session, query="anything", stage="review")
    assert result.chunks == []
    assert result.outcome is RetrievalOutcome.DISABLED


def test_a_missing_embedding_pack_is_distinguishable_from_no_matches(
    monkeypatch,
) -> None:
    """The case that cost two runs. An operator has to be able to tell that
    the knowledge base did not run, rather than concluding their SOPs are
    irrelevant to every check."""
    _kb(enabled=True, retrieval_enabled=True, stages_enabled=["review"])

    class _Gone:
        available = False
        reason = "Embedding model is not installed."

    monkeypatch.setattr(retrieve_module, "embedding_capability", lambda: _Gone())
    # Own handler rather than `caplog`: what matters is that the module's
    # logger emits at WARNING, not that pytest's capture plugin is configured
    # a particular way.
    import logging

    emitted: list[str] = []

    class _Catch(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            emitted.append(record.getMessage())

    handler = _Catch(level=logging.WARNING)
    logging.getLogger("kb.retrieve").addHandler(handler)
    try:
        with SessionLocal() as session:
            result = retrieve(session, query="informed consent", stage="review")
    finally:
        logging.getLogger("kb.retrieve").removeHandler(handler)

    assert result.chunks == []
    assert result.outcome is RetrievalOutcome.UNAVAILABLE
    assert "not installed" in result.detail
    assert any("knowledge base" in m.lower() for m in emitted), (
        "an unavailable knowledge base is a misconfiguration and must be noisy; "
        f"got {emitted!r}"
    )


def test_a_pack_on_disk_but_not_importable_is_also_unavailable(monkeypatch) -> None:
    """`embedding_capability()` tests the filesystem, so it answers "Ready."
    for a pack that cannot be imported; `embed_texts` then raises. Both are
    the same fact to an operator: the knowledge base could not run."""
    _kb(enabled=True, retrieval_enabled=True, stages_enabled=["review"])

    class _Ready:
        available = True
        reason = "Ready."

    def _boom(_texts):
        raise retrieve_module.EmbeddingUnavailable(
            "The embedding pack is installed but not importable. Restart the "
            "application so it is activated on sys.path."
        )

    monkeypatch.setattr(retrieve_module, "embedding_capability", lambda: _Ready())
    monkeypatch.setattr(retrieve_module, "embed_texts", _boom)
    with SessionLocal() as session:
        result = retrieve(session, query="informed consent", stage="review")

    assert result.outcome is RetrievalOutcome.UNAVAILABLE
    assert "sys.path" in result.detail


def test_a_working_knowledge_base_with_nothing_relevant_is_not_an_error(
    monkeypatch,
) -> None:
    """The legitimate null. Everything ran and the SOPs had nothing to say --
    which must not look like a broken install."""
    _kb(enabled=True, retrieval_enabled=True, stages_enabled=["review"])

    class _Ready:
        available = True
        reason = "Ready."

    class _EmptyIndex:
        def search(self, *_a, **_k):
            return []

    monkeypatch.setattr(retrieve_module, "embedding_capability", lambda: _Ready())
    monkeypatch.setattr(retrieve_module, "embed_texts", lambda _t: [[0.0, 1.0]])
    monkeypatch.setattr(retrieve_module, "get_index", lambda _s: _EmptyIndex())
    with SessionLocal() as session:
        result = retrieve(session, query="informed consent", stage="review")

    assert result.chunks == []
    assert result.outcome is RetrievalOutcome.NO_MATCHES


def test_the_outcome_rides_the_llm_call_row(monkeypatch) -> None:
    """The point of all of this: an auditor reading the trail afterwards can
    tell which of the four happened, without the chunks themselves."""
    from llm.client import CallContext

    ctx = CallContext(kb_retrieval_outcome=RetrievalOutcome.UNAVAILABLE)
    assert ctx.kb_retrieval_outcome == "unavailable"
