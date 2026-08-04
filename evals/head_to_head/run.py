"""Head-to-head runner: IRB Explorer vs raw Claude vs raw ChatGPT.

    # replay recorded calls — free, offline, what CI runs
    PYTHONPATH=src .venv/bin/python -m evals.head_to_head.run

    # the real comparison, before a demo or a release
    PYTHONPATH=src .venv/bin/python -m evals.head_to_head.run \
        --mode=record --max-cost-usd=5

    # only our own system, e.g. after a prompt change
    PYTHONPATH=src .venv/bin/python -m evals.head_to_head.run --systems=irb_explorer

Runs against a throwaway database in a temp directory, so it never touches the
dev DB.

The cost guard aborts BEFORE exceeding the budget, not after. An eval harness
that reports "sorry, that cost $40" has failed at the only moment it mattered.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

import yaml

CASES_FILE = Path(__file__).parent / "cases.yaml"

#: Rough per-million-token USD, only for the budget guard. Deliberately
#: pessimistic — the guard exists to stop a surprise, so over-estimating is the
#: safe direction. Update alongside RECORDED.md when model pricing changes.
_COST_PER_MTOK = {"input": 5.0, "output": 25.0}


def _bootstrap_temp_db(tmp: Path) -> None:
    os.environ["DATABASE_URL"] = f"sqlite:///{tmp / 'eval.db'}"
    os.environ["STORAGE_DIR"] = str(tmp / "storage")
    os.environ.setdefault("ANTHROPIC_API_KEY", "eval-stub-key")

    from alembic import command
    from alembic.config import Config

    from db.session import reset_engine
    from ingest.storage import reset_storage_backend

    reset_engine()
    reset_storage_backend()

    repo_root = Path(__file__).resolve().parents[2]
    cfg = Config(str(repo_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(repo_root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
    command.upgrade(cfg, "head")


def load_cases():
    from evals.head_to_head.metrics import (
        CaseTruth,
        ExpectedFinding,
        ForbiddenFinding,
    )

    raw = yaml.safe_load(CASES_FILE.read_text())
    out = []
    for case in raw["cases"]:
        out.append(
            (
                case,
                CaseTruth(
                    case_id=case["id"],
                    review_type=case["review_type"],
                    expected_findings=[
                        ExpectedFinding(
                            check_id=f["check_id"],
                            severity=f.get("severity", "major"),
                            citation=f.get("citation"),
                            must_mention=list(f.get("must_mention") or []),
                        )
                        for f in (case.get("expected_findings") or [])
                    ],
                    expected_passes=list(case.get("expected_passes") or []),
                    expected_not_applicable=list(
                        case.get("expected_not_applicable") or []
                    ),
                    forbidden_findings=[
                        ForbiddenFinding(check_id=f["check_id"], why=f.get("why", ""))
                        for f in (case.get("forbidden_findings") or [])
                    ],
                ),
            )
        )
    return out


def _estimated_cost(input_tokens: int, output_tokens: int) -> float:
    return (
        input_tokens * _COST_PER_MTOK["input"]
        + output_tokens * _COST_PER_MTOK["output"]
    ) / 1_000_000


def _has_audit_trail(llm_call_ids: list[str]) -> bool:
    """Did each call land an `llm.call` audit event? Measured, not assumed."""
    if not llm_call_ids:
        return False
    from sqlalchemy import select

    from db.models import AuditEvent
    from db.session import SessionLocal

    with SessionLocal() as session:
        events = session.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "llm.call")
        ).all()
    logged = {
        (e.payload or {}).get("llm_call_id") for e in events if isinstance(e.payload, dict)
    }
    return all(call_id in logged for call_id in llm_call_ids)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="evals.head_to_head.run")
    parser.add_argument(
        "--mode",
        choices=["replay", "record"],
        default="replay",
        help="replay recorded calls (default, free) or make real ones",
    )
    parser.add_argument(
        "--systems",
        default="irb_explorer,raw_claude,raw_chatgpt",
        help="comma-separated subset to run",
    )
    parser.add_argument(
        "--max-cost-usd",
        type=float,
        default=10.0,
        help="abort BEFORE exceeding this estimated spend (record mode only)",
    )
    parser.add_argument("--report", type=Path, help="write a markdown report here")
    args = parser.parse_args(argv)

    systems = [s.strip() for s in args.systems.split(",") if s.strip()]

    with tempfile.TemporaryDirectory() as tmpdir:
        _bootstrap_temp_db(Path(tmpdir))

        from evals.head_to_head import replay as replay_mod
        from evals.head_to_head.metrics import score_case, summarize
        from evals.head_to_head.report import render_report
        from evals.head_to_head.systems import (
            run_baseline,
            run_irb_explorer,
            seed_submission_from_fixture,
        )

        cases = load_cases()
        scores = []
        spent = 0.0

        print(
            f"Head-to-head — {len(cases)} case(s) x {len(systems)} system(s), "
            f"mode={args.mode}\n"
        )

        for raw_case, truth in cases:
            fixture = Path(__file__).parent / raw_case["submission_fixture"]
            print(f"  {truth.case_id}")

            for system in systems:
                if args.mode == "record" and spent >= args.max_cost_usd:
                    print(
                        f"\nSTOPPED: estimated spend ${spent:.2f} reached the "
                        f"${args.max_cost_usd:.2f} budget. Raise --max-cost-usd "
                        "to continue."
                    )
                    return 1

                submission_id, text = seed_submission_from_fixture(
                    fixture, review_type=truth.review_type
                )

                if system == "irb_explorer":
                    factory = replay_mod.make_factory(
                        args.mode, provider="anthropic_direct", model="claude-opus-4-8"
                    )
                    run = run_irb_explorer(
                        case_id=truth.case_id,
                        submission_id=submission_id,
                        submission_text=text,
                        provider_factory=factory,
                    )
                else:
                    provider = (
                        "openai_direct" if system == "raw_chatgpt" else "anthropic_direct"
                    )
                    model = "gpt-4o" if system == "raw_chatgpt" else "claude-opus-4-8"
                    factory = replay_mod.make_factory(
                        args.mode, provider=provider, model=model
                    )
                    run = run_baseline(
                        system=system,
                        case_id=truth.case_id,
                        submission_text=text,
                        provider_factory=factory,
                    )

                score = score_case(
                    run, truth, has_audit_trail=_has_audit_trail(run.llm_call_ids)
                )
                scores.append(score)
                spent += _estimated_cost(score.input_tokens, score.output_tokens)

                status = "ERROR" if score.error else "ok"
                print(
                    f"    {system:<14} {status:<6} "
                    f"findings={len(run.findings)} "
                    f"tp={score.true_positives} fp={score.false_positives} "
                    f"fn={score.false_negatives} "
                    f"halluc={score.hallucinated_citation_rate:.0%} "
                    f"audit={score.auditability.score if score.auditability else 0}/5"
                )

        summaries = summarize(scores)
        report = render_report(summaries, scores, mode=args.mode)
        print("\n" + report)

        if args.report:
            args.report.write_text(report)
            print(f"\nwrote {args.report}")
        if args.mode == "record":
            print(f"estimated spend: ${spent:.2f}")
            print(f"recordings on disk: {replay_mod.fixture_count()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
