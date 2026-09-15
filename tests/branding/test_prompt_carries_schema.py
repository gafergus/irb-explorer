"""The brand-extraction prompt has to say what shape it wants.

Found 2026-09-15, reproducing the SME's "branding fails with no error" against
tulane.edu with a working browser and a working key: the vision call returned
and its output failed schema validation with 17 errors -- `primary_candidates`
came back as `{hex, reason}` objects, the schema wanted plain strings. The
pipeline swallowed that into a scraped-colour fallback, so the SME saw a kit
that looked plausible and was not the extraction.

The prompt said "matching the schema you've been given" and gave none. It
ended "Return a BrandKitCandidates JSON object" -- a class name the model has
never seen -- and, told to be explanatory, it explained. Every Stage 4 check
prompt injects `{response_schema}`; this one was written before that habit and
never caught up. A prompt that names a schema without providing it is asking
the model to guess, and a guess that fails validation is indistinguishable
downstream from a call that never happened.
"""

from __future__ import annotations

import json

from branding.models import BrandKitCandidates
from llm.prompts import brand_extract


def _rendered() -> str:
    return brand_extract.user_message(
        url="https://example.edu",
        scraped_theme_colors=["#123456"],
        scraped_palette=["#123456", "#ffffff"],
        scraped_fonts=[{"family": "Inter", "source": "google"}],
        site_name="Example",
    )


def test_the_prompt_carries_the_json_schema_it_names() -> None:
    text = _rendered()
    schema = BrandKitCandidates.model_json_schema()
    # Every field the model must produce is named in the prompt, with its type.
    for field in schema["properties"]:
        assert field in text, f"schema field {field!r} is not in the prompt"
    assert "primary_candidates" in text


def test_the_prompt_says_colours_are_strings_not_objects() -> None:
    """The exact shape the model got wrong: a list of hex strings, not a list
    of objects with a reason. The reason goes in `rationale`, once."""
    text = _rendered()
    assert '"primary_candidates": ["#' in text or "list of hex strings" in text.lower()


def test_prompt_version_was_bumped_for_the_change() -> None:
    """A text change without a version bump makes the audit trail claim two
    different prompts were the same prompt."""
    assert brand_extract.PROMPT_VERSION != "brand_extract@v2"


def test_an_example_in_the_prompt_actually_validates() -> None:
    """If the prompt shows an example, the example must parse -- otherwise it
    teaches the wrong shape with authority."""
    text = _rendered()
    marker = "A valid example"
    assert marker in text, "the prompt must show a worked example"
    tail = text[text.index(marker):]
    example = json.loads(tail[tail.index("{") : tail.rindex("}") + 1])
    BrandKitCandidates.model_validate(example)
