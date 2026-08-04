"""The markdown report — the positioning artifact, generated from measurements.

Written so the numbers speak and the prose does not oversell. If IRB Explorer
loses on a metric, the report says so: a comparison that only ever flatters the
author is not evidence, and anyone evaluating this product professionally will
notice within a minute.
"""

from __future__ import annotations

from evals.head_to_head.metrics import CaseScore, SystemSummary

_LABEL = {
    "irb_explorer": "IRB Explorer",
    "raw_claude": "Claude (raw)",
    "raw_chatgpt": "ChatGPT (raw)",
}


def _pct(value: float) -> str:
    return f"{value * 100:.0f}%"


def render_report(
    summaries: dict[str, SystemSummary],
    scores: list[CaseScore],
    *,
    mode: str,
) -> str:
    order = [s for s in ("irb_explorer", "raw_claude", "raw_chatgpt") if s in summaries]
    if not order:
        return "No systems ran."

    lines: list[str] = []
    lines.append("# Head-to-head comparison")
    lines.append("")
    if mode == "replay":
        lines.append(
            "_Replayed from recorded responses. Re-record with `--mode=record` "
            "to measure current models._"
        )
    else:
        lines.append("_Live run against current models._")
    lines.append("")

    header = "| Metric | " + " | ".join(_LABEL.get(s, s) for s in order) + " |"
    divider = "|---|" + "---|" * len(order)
    lines += [header, divider]

    def row(name: str, fn) -> None:
        lines.append(
            f"| {name} | " + " | ".join(fn(summaries[s]) for s in order) + " |"
        )

    row(
        "**Hallucinated citations**",
        lambda s: f"{_pct(s.hallucinated_citation_rate)} "
        f"({s.citations_unresolvable}/{s.citations_total})",
    )
    row("Finding precision", lambda s: _pct(s.precision))
    row("Finding recall", lambda s: _pct(s.recall))
    row(
        "False positives on known-bad checks",
        lambda s: str(s.forbidden_hits),
    )
    row("Severity agreement", lambda s: _pct(s.severity_agreement))
    row(
        "Vocabulary errors / 1k words",
        lambda s: f"{s.lint_errors_per_1k_words:.1f}",
    )
    row(
        "**Auditability**",
        lambda s: f"{s.auditability_score}/{s.auditability_max}",
    )
    row("Tokens (in/out)", lambda s: f"{s.input_tokens}/{s.output_tokens}")
    row("Errors", lambda s: str(s.errors))

    lines.append("")
    lines.append("## Reading this")
    lines.append("")
    lines.append(
        "**Precision and recall are separate on purpose.** A system that "
        "reports a finding on every criterion scores well on recall and badly "
        "on precision — and an analyst who has to dismiss six findings to "
        "reach the real one has not been helped. The gap between the two "
        "columns is the thing to look at."
    )
    lines.append("")
    lines.append(
        "**Hallucinated citations** counts findings citing a CFR section that "
        "does not resolve against the pinned corpus. IRB Explorer is "
        "structurally 0 here: its citations come from "
        "`corpus/check_to_section.yaml`, validated in CI, not from the model."
    )
    lines.append("")
    lines.append(
        "**Auditability** is five checkable properties, scored 0/1, not a "
        "judgement: (a) every evidence excerpt is a verbatim substring of the "
        "submission; (b) every citation resolves; (c) an `llm_calls` row "
        "exists with input/output hashes; (d) a linked audit event; (e) the "
        "run is reproducible from stored artifacts. "
        "**(c) and (d) are true for the baselines because this harness forces "
        "them through the same audit-logged gateway** — scoring them zero on "
        "properties we denied them would be dishonest. The separation is in "
        "(a) and (b), and a more capable model does not acquire a pinned "
        "corpus or make a paraphrase verbatim."
    )
    lines.append("")

    lines.append("## Per case")
    lines.append("")
    lines.append("| Case | System | TP | FP | FN | Forbidden hits | Audit |")
    lines.append("|---|---|---|---|---|---|---|")
    for score in scores:
        hits = ", ".join(score.forbidden_hits) or "—"
        audit = f"{score.auditability.score}/5" if score.auditability else "—"
        lines.append(
            f"| {score.case_id} | {_LABEL.get(score.system, score.system)} | "
            f"{score.true_positives} | {score.false_positives} | "
            f"{score.false_negatives} | {hits} | {audit} |"
        )

    lines.append("")
    lines.append(
        "_Cases and ground truth: `evals/head_to_head/cases.yaml`. "
        "Submissions are synthetic; no real protocol is in this repository._"
    )
    return "\n".join(lines)


__all__ = ["render_report"]
