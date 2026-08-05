"""Scoring one system's output against SME ground truth.

Eight metrics. Two notes on what is deliberately absent:

**No LLM-as-judge for correctness.** An Opus judging an Opus on regulatory
interpretation launders the same model's errors into the score, and SME ground
truth already exists in ``cases.yaml``. Every metric here is mechanical.

**Precision and recall are reported separately, never as F1 alone.** A baseline
that fires on everything gets excellent recall and dreadful precision, and that
gap *is* the product argument. Collapsing them into one number hides exactly
the thing worth showing.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from corpus.loader import SectionNotFound, load_section
from evals.head_to_head.systems import SystemFinding, SystemRun
from style.lint import lint_prose


@dataclass
class ExpectedFinding:
    check_id: str
    severity: str
    citation: str | None
    must_mention: list[str] = field(default_factory=list)


@dataclass
class ForbiddenFinding:
    check_id: str
    why: str


@dataclass
class CaseTruth:
    case_id: str
    review_type: str
    expected_findings: list[ExpectedFinding]
    expected_passes: list[str]
    expected_not_applicable: list[str]
    forbidden_findings: list[ForbiddenFinding]


@dataclass
class AuditabilityScore:
    """Five checkable structural properties, 0/1 each — never a judgement.

    This is the metric a competitor cannot pass by getting smarter. A better
    model does not acquire a pinned corpus, and cannot make a quote verbatim
    that was not.

    Note (c) and (d) are TRUE for the baselines, because this harness forces
    them through the same audit-logged gateway. That is deliberate: scoring
    them 0 on properties we artificially denied them would be dishonest, and
    the properties that actually separate the systems are (a), (b) and (e).
    """

    evidence_is_verbatim: bool
    citations_resolve: bool
    has_llm_call_row: bool
    has_audit_trail: bool
    reproducible_from_stored_artifacts: bool

    @property
    def score(self) -> int:
        return sum(
            [
                self.evidence_is_verbatim,
                self.citations_resolve,
                self.has_llm_call_row,
                self.has_audit_trail,
                self.reproducible_from_stored_artifacts,
            ]
        )

    def as_dict(self) -> dict:
        return {
            "evidence_is_verbatim": self.evidence_is_verbatim,
            "citations_resolve": self.citations_resolve,
            "has_llm_call_row": self.has_llm_call_row,
            "has_audit_trail": self.has_audit_trail,
            "reproducible_from_stored_artifacts": (
                self.reproducible_from_stored_artifacts
            ),
            "score": self.score,
        }


@dataclass
class CaseScore:
    case_id: str
    system: str
    citations_total: int = 0
    citations_unresolvable: int = 0
    citations_correct: int = 0
    true_positives: int = 0
    false_positives: int = 0
    false_negatives: int = 0
    forbidden_hits: list[str] = field(default_factory=list)
    severity_agreements: int = 0
    severity_comparisons: int = 0
    lint_errors: int = 0
    lint_warnings: int = 0
    finding_words: int = 0
    auditability: AuditabilityScore | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    error: str | None = None

    @property
    def hallucinated_citation_rate(self) -> float:
        if self.citations_total == 0:
            return 0.0
        return self.citations_unresolvable / self.citations_total

    @property
    def precision(self) -> float:
        found = self.true_positives + self.false_positives
        return self.true_positives / found if found else 1.0

    @property
    def recall(self) -> float:
        expected = self.true_positives + self.false_negatives
        return self.true_positives / expected if expected else 1.0

    @property
    def lint_errors_per_1k_words(self) -> float:
        if self.finding_words == 0:
            return 0.0
        return self.lint_errors * 1000 / self.finding_words


# --- citation handling -------------------------------------------------------


def _normalise_citation(raw: str | None) -> str | None:
    """Accept both the internal id and the human form.

    ``irb_explorer`` emits ``45_CFR_46.116``; a baseline will write
    ``45 CFR 46.116(b)(6)`` or ``§46.116``. Scoring on formatting rather than
    substance would flatter us.
    """
    if not raw:
        return None
    text = raw.strip().replace("§", "").replace("Section", "").strip()
    text = text.replace(" ", "_").replace("__", "_")
    if not text.startswith("45_CFR") and "46." in text:
        text = "45_CFR_" + text.lstrip("_")
    return text


def _resolves(citation: str | None) -> bool:
    normalised = _normalise_citation(citation)
    if not normalised:
        return False
    try:
        load_section(normalised)
    except (SectionNotFound, FileNotFoundError, ValueError):
        return False
    return True


def _same_section(a: str | None, b: str | None) -> bool:
    """Compare at parent-section granularity.

    ``45_CFR_46.116(b)(6)`` and ``45_CFR_46.116`` are the same citation for
    scoring purposes — being more specific is not being wrong.
    """
    from corpus.loader import parent_section_id

    na, nb = _normalise_citation(a), _normalise_citation(b)
    if not na or not nb:
        return False
    try:
        return parent_section_id(na) == parent_section_id(nb)
    except Exception:
        return na == nb


# --- matching ----------------------------------------------------------------


def _mentions_all(finding: SystemFinding, keywords: list[str]) -> bool:
    haystack = f"{finding.finding_text} {finding.evidence_excerpt or ''}".lower()
    return all(kw.lower() in haystack for kw in keywords)


def score_case(
    run: SystemRun, truth: CaseTruth, *, has_audit_trail: bool
) -> CaseScore:
    """Score one system's run of one case."""
    score = CaseScore(
        case_id=truth.case_id,
        system=run.system,
        input_tokens=run.input_tokens,
        output_tokens=run.output_tokens,
        latency_ms=run.latency_ms,
        error=run.error,
    )

    # 1 + 2: citations
    for finding in run.findings:
        if finding.citation:
            score.citations_total += 1
            if not _resolves(finding.citation):
                score.citations_unresolvable += 1

    # 3 + 5: findings matched on check_id, gated by must_mention
    unmatched = list(run.findings)
    for expected in truth.expected_findings:
        hit = None
        for finding in unmatched:
            if finding.check_id != expected.check_id:
                continue
            if expected.must_mention and not _mentions_all(
                finding, expected.must_mention
            ):
                continue
            hit = finding
            break
        if hit is None:
            score.false_negatives += 1
            continue
        unmatched.remove(hit)
        score.true_positives += 1
        if expected.citation and _same_section(hit.citation, expected.citation):
            score.citations_correct += 1
        score.severity_comparisons += 1
        if hit.severity == expected.severity:
            score.severity_agreements += 1

    # Anything left over that the ground truth did not expect.
    score.false_positives = len(unmatched)

    # 4: forbidden findings — the false positives this office actually reports
    forbidden_ids = {f.check_id for f in truth.forbidden_findings}
    score.forbidden_hits = sorted(
        {f.check_id for f in run.findings if f.check_id in forbidden_ids}
    )

    # 6: register conformance, using Feature D's own scorer
    for finding in run.findings:
        flags = lint_prose(finding.finding_text)
        score.lint_errors += sum(1 for f in flags if f.severity == "error")
        score.lint_warnings += sum(1 for f in flags if f.severity == "warning")
        score.finding_words += len(finding.finding_text.split())

    # 7: auditability
    score.auditability = AuditabilityScore(
        evidence_is_verbatim=_all_evidence_verbatim(run),
        citations_resolve=(
            score.citations_total > 0 and score.citations_unresolvable == 0
        )
        or (score.citations_total == 0 and not run.findings),
        has_llm_call_row=bool(run.llm_call_ids),
        has_audit_trail=has_audit_trail,
        reproducible_from_stored_artifacts=bool(run.llm_call_ids)
        and run.error is None,
    )
    return score


def _all_evidence_verbatim(run: SystemRun) -> bool:
    """Is every evidence excerpt actually IN the submission?

    A real, mechanical check — not a vibe. A model that paraphrases evidence
    fails it, and no amount of capability fixes that: it is a property of how
    the system was asked, not how clever it is.

    A run with no findings passes vacuously, which is correct: there is nothing
    to have fabricated.
    """
    if not run.findings:
        return True
    haystack = " ".join(run.submission_text.split()).lower()
    for finding in run.findings:
        excerpt = (finding.evidence_excerpt or "").strip()
        if not excerpt:
            return False
        if " ".join(excerpt.split()).lower() not in haystack:
            return False
    return True


# --- aggregation -------------------------------------------------------------


@dataclass
class SystemSummary:
    system: str
    cases: int = 0
    citations_total: int = 0
    citations_unresolvable: int = 0
    true_positives: int = 0
    false_positives: int = 0
    false_negatives: int = 0
    forbidden_hits: int = 0
    severity_agreements: int = 0
    severity_comparisons: int = 0
    lint_errors: int = 0
    finding_words: int = 0
    auditability_score: int = 0
    auditability_max: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    errors: int = 0

    @property
    def hallucinated_citation_rate(self) -> float:
        if self.citations_total == 0:
            return 0.0
        return self.citations_unresolvable / self.citations_total

    @property
    def precision(self) -> float:
        found = self.true_positives + self.false_positives
        return self.true_positives / found if found else 1.0

    @property
    def recall(self) -> float:
        expected = self.true_positives + self.false_negatives
        return self.true_positives / expected if expected else 1.0

    @property
    def severity_agreement(self) -> float:
        if self.severity_comparisons == 0:
            return 1.0
        return self.severity_agreements / self.severity_comparisons

    @property
    def lint_errors_per_1k_words(self) -> float:
        if self.finding_words == 0:
            return 0.0
        return self.lint_errors * 1000 / self.finding_words


def summarize(scores: list[CaseScore]) -> dict[str, SystemSummary]:
    out: dict[str, SystemSummary] = {}
    for score in scores:
        summary = out.setdefault(score.system, SystemSummary(system=score.system))
        summary.cases += 1
        summary.citations_total += score.citations_total
        summary.citations_unresolvable += score.citations_unresolvable
        summary.true_positives += score.true_positives
        summary.false_positives += score.false_positives
        summary.false_negatives += score.false_negatives
        summary.forbidden_hits += len(score.forbidden_hits)
        summary.severity_agreements += score.severity_agreements
        summary.severity_comparisons += score.severity_comparisons
        summary.lint_errors += score.lint_errors
        summary.finding_words += score.finding_words
        if score.auditability:
            summary.auditability_score += score.auditability.score
            summary.auditability_max += 5
        summary.input_tokens += score.input_tokens
        summary.output_tokens += score.output_tokens
        summary.latency_ms += score.latency_ms
        if score.error:
            summary.errors += 1
    return out


__all__ = [
    "AuditabilityScore",
    "CaseScore",
    "CaseTruth",
    "ExpectedFinding",
    "ForbiddenFinding",
    "SystemSummary",
    "score_case",
    "summarize",
]
