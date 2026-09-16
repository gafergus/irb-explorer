"""Lightweight guards on the letter template + jurisdictional prompt drafts.

Catches typos in the frontmatter / module structure that would otherwise
go unnoticed until R6 wires the generator. These do NOT validate the
prose — that's the SMEs' job.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES_DIR = REPO_ROOT / "src" / "letters" / "templates"

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)", re.DOTALL)
_TOKEN_RE = re.compile(r"\{\{\s*([a-z_][a-z0-9_]*)\s*\}\}")

EXPECTED_TEMPLATES = {
    "not_research.md",
    "nhsr.md",
    "not_engaged.md",
    "approved.md",
    "contingent.md",
    "deferred_disapproved.md",
}


@pytest.fixture(scope="module")
def template_files() -> list[Path]:
    return sorted(TEMPLATES_DIR.glob("*.md"))


def _parse_template(path: Path) -> tuple[dict, str]:
    text = path.read_text()
    match = _FRONTMATTER_RE.match(text)
    if not match:
        pytest.fail(f"{path.name}: missing YAML frontmatter")
    fm = yaml.safe_load(match.group(1)) or {}
    body = match.group(2)
    return fm, body


def test_expected_templates_present(template_files: list[Path]) -> None:
    names = {p.name for p in template_files}
    missing = EXPECTED_TEMPLATES - names
    assert not missing, f"missing letter templates: {missing}"


def test_all_templates_have_required_frontmatter() -> None:
    for name in EXPECTED_TEMPLATES:
        path = TEMPLATES_DIR / name
        fm, _body = _parse_template(path)
        for key in ("template_id", "version", "applies_to_outcome", "required_tokens"):
            assert key in fm, f"{name}: frontmatter missing {key!r}"
        assert fm["sme_review_status"] == "draft_pending_review", (
            f"{name}: still marked as draft_pending_review until SMEs sign off"
        )


def test_required_tokens_actually_appear_in_body() -> None:
    """Each required_token from frontmatter must appear at least once in
    the body. Catches typos like `{{ pi_namee }}`."""
    for name in EXPECTED_TEMPLATES:
        path = TEMPLATES_DIR / name
        fm, body = _parse_template(path)
        body_tokens = set(_TOKEN_RE.findall(body))
        required = set(fm["required_tokens"])
        missing = required - body_tokens
        assert not missing, (
            f"{name}: required_tokens {missing} declared but not referenced in body"
        )


def test_no_undeclared_tokens_in_body() -> None:
    """Conversely, every token referenced in the body must be declared in
    either required_tokens or optional_tokens. Catches scope creep."""
    for name in EXPECTED_TEMPLATES:
        path = TEMPLATES_DIR / name
        fm, body = _parse_template(path)
        body_tokens = set(_TOKEN_RE.findall(body))
        declared = set(fm["required_tokens"]) | set(fm.get("optional_tokens") or [])
        # Tokens used in conditional / loop syntax (e.g. `outcome` in
        # `{% if outcome == 'deferred' %}`) are also declared via
        # required_tokens; nothing else slips through here.
        rogue = body_tokens - declared
        assert not rogue, (
            f"{name}: body references undeclared token(s) {rogue}; "
            f"add to required_tokens or optional_tokens"
        )


#: Optional tokens that ``letters.generator.build_tokens`` populates
#: unconditionally, so they can appear unguarded in a body without ever
#: rendering blank. Each entry is a promise about build_tokens — if that
#: function stops setting one, this list is wrong and the letter grows a hole.
ALWAYS_POPULATED_OPTIONAL_TOKENS = {
    "irb_number",  # build_tokens: irb_number() -- protocol_number, else f"IRB-{sub.id[:8]}"
    "approved_documents",  # build_tokens: "the submitted study materials"
}

#: Tokens guarded by an outcome branch rather than by their own name, e.g.
#: ``{% if outcome == 'deferred' %}``. They are always set within that branch.
OUTCOME_BRANCH_TOKENS = {"resubmission_due_date", "reconsideration_window_days"}

_IF_NAME_RE = re.compile(r"\{%-?\s*if\s+([a-z_][a-z0-9_]*)")


def test_optional_tokens_are_guarded_or_always_populated() -> None:
    """No template may render an unset token as a blank line.

    A bare ``{{ pi_address }}`` on its own line renders an empty paragraph in
    every letter when no address exists — which is exactly what shipped until
    the golden files made it visible. An optional token must therefore be
    wrapped in an ``{% if %}`` that tests it, or be one of the tokens
    build_tokens always sets.
    """
    for name in sorted(EXPECTED_TEMPLATES):
        path = TEMPLATES_DIR / name
        fm, body = _parse_template(path)
        optional = set(fm.get("optional_tokens") or [])
        used = set(_TOKEN_RE.findall(body))
        guarded = set(_IF_NAME_RE.findall(body))
        exempt = ALWAYS_POPULATED_OPTIONAL_TOKENS | OUTCOME_BRANCH_TOKENS

        unguarded = (used & optional) - guarded - exempt
        assert not unguarded, (
            f"{name}: optional token(s) {sorted(unguarded)} appear unguarded in "
            "the body and will render blank when unset. Wrap them in "
            "`{% if <token> %}…{% endif %}` (slot syntax is engineering's to "
            "edit; the prose is the SME's), or add to "
            "ALWAYS_POPULATED_OPTIONAL_TOKENS if build_tokens always sets them."
        )


def test_always_populated_list_has_no_stale_entries() -> None:
    """Every exempt token must still be referenced by some template."""
    referenced: set[str] = set()
    for name in EXPECTED_TEMPLATES:
        _fm, body = _parse_template(TEMPLATES_DIR / name)
        referenced |= set(_TOKEN_RE.findall(body))
    stale = (ALWAYS_POPULATED_OPTIONAL_TOKENS | OUTCOME_BRANCH_TOKENS) - referenced
    assert not stale, f"exemption list names unused token(s): {sorted(stale)}"


def test_vocabulary_discipline() -> None:
    """CLAUDE.md hard rule: never `no risk` / `high risk` in any letter."""
    banned = (r"\bno risk\b", r"\bhigh risk\b")
    for name in EXPECTED_TEMPLATES:
        path = TEMPLATES_DIR / name
        text = path.read_text().lower()
        for pat in banned:
            assert not re.search(pat, text), (
                f"{name}: banned phrase matching /{pat}/ — see CLAUDE.md vocabulary rules"
            )


# --- Jurisdictional prompt module structure ---

JURISDICTIONAL_PROMPT_MODULES = (
    "llm.prompts.jurisdictional_is_research",
    "llm.prompts.jurisdictional_human_subjects",
    "llm.prompts.jurisdictional_institution_engaged",
)


def test_jurisdictional_prompts_importable_with_required_attrs() -> None:
    import importlib

    # SME answer packet B1 approved gates A/B at v1 (text unchanged from
    # v1-draft); gate C bumped to v2 when the embedded OHRP fallback was
    # replaced with corpus injection (guidance ingested per A2).
    expected_versions = {
        "llm.prompts.jurisdictional_is_research": "v1",
        "llm.prompts.jurisdictional_human_subjects": "v1",
        "llm.prompts.jurisdictional_institution_engaged": "v2",
    }
    for module_name in JURISDICTIONAL_PROMPT_MODULES:
        module = importlib.import_module(module_name)
        for attr in ("PROMPT_ID", "PROMPT_VERSION", "SYSTEM", "render_user_prompt"):
            assert hasattr(module, attr), f"{module_name}: missing {attr}"
        assert callable(module.render_user_prompt)
        assert module.PROMPT_VERSION == expected_versions[module_name]


def test_render_user_prompt_substitutes_known_tokens() -> None:
    from llm.prompts.jurisdictional_human_subjects import render_user_prompt as render_b
    from llm.prompts.jurisdictional_institution_engaged import render_user_prompt as render_c
    from llm.prompts.jurisdictional_is_research import render_user_prompt as render_a

    out_a = render_a(
        submission_text="<<SUBMISSION_A>>",
        regulation_text="<<REG>>",
        corpus_version="0.2.0",
    )
    assert "<<SUBMISSION_A>>" in out_a
    assert "<<REG>>" in out_a
    assert "0.2.0" in out_a
    assert "{{" not in out_a, "unsubstituted Mustache marker remained"

    out_b = render_b(
        submission_text="<<SUBMISSION_B>>",
        regulation_text="<<REG>>",
        corpus_version="0.2.0",
    )
    assert "<<SUBMISSION_B>>" in out_b
    assert "{{" not in out_b

    # Gate C injects the pinned OHRP guidance exactly like gates A/B inject
    # 46.102 (v2 removed the embedded operative-summary fallback).
    out_c = render_c(
        submission_text="<<SUBMISSION_C>>",
        regulation_text="<<OHRP_PINNED_GUIDANCE>>",
        corpus_version="0.2.0",
    )
    assert "<<SUBMISSION_C>>" in out_c
    assert "<<OHRP_PINNED_GUIDANCE>>" in out_c
    assert "0.2.0" in out_c
    assert "{{" not in out_c


def test_strict_suffix_appended_on_retry() -> None:
    from llm.prompts.jurisdictional_is_research import render_user_prompt

    relaxed = render_user_prompt(
        submission_text="x", regulation_text="y", corpus_version="0.2.0"
    )
    strict = render_user_prompt(
        submission_text="x",
        regulation_text="y",
        corpus_version="0.2.0",
        strict=True,
    )
    assert len(strict) > len(relaxed)
    assert "CRITICAL" in strict
