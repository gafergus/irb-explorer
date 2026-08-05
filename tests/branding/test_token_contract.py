"""The contract between brand injection and the frontend token layer.

Two directions, both enforceable here and nowhere else — the CSS lives in the
frontend and the emitter lives in Python, so nothing else sees both.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CSS_EMITTER = REPO_ROOT / "src" / "branding" / "css.py"
TOKEN_LAYER = REPO_ROOT / "frontend" / "src" / "index.css"

#: Status colours are regulatory MEANING, not branding: a `fail_major` must
#: look like a `fail_major` at every institution. They are deliberately absent
#: from the injected set.
STATUS_TOKENS = frozenset({"success", "warning", "danger", "info"})


def _injected_tokens() -> set[str]:
    return set(re.findall(r'f"--([a-z-]+):', CSS_EMITTER.read_text()))


def _declared_tokens() -> set[str]:
    return set(re.findall(r"--([a-z-]+):", TOKEN_LAYER.read_text()))


def test_every_injected_token_is_declared_in_the_token_layer() -> None:
    """A brand kit must not set a variable nothing reads.

    The failure this prevents is silent: injection succeeds, the kit looks
    applied, and one token does nothing.
    """
    missing = _injected_tokens() - _declared_tokens()
    assert not missing, (
        f"branding/css.py injects {sorted(missing)}, which frontend/src/index.css "
        "does not declare. Either add the token or stop emitting it."
    )


def test_status_colours_are_not_brand_injectable() -> None:
    """Status colour is meaning, not identity — see index.css.

    If this fails, someone has added status tokens to the injected set and a
    branded install can now make `fail_major` look like `pass`.
    """
    overlap = STATUS_TOKENS & _injected_tokens()
    assert not overlap, (
        f"{sorted(overlap)} became brand-injectable. Status colour carries "
        "regulatory meaning and must be identical at every institution."
    )


def test_status_colours_exist_in_the_token_layer() -> None:
    missing = STATUS_TOKENS - _declared_tokens()
    assert not missing, f"token layer lost {sorted(missing)}"


def test_dark_overrides_outrank_runtime_brand_injection() -> None:
    """Brand kits inject `:root {...}` into <head> AT RUNTIME, so they land
    after index.css and win on source order. Dark overrides must therefore use
    a higher-specificity selector, not merely a later one."""
    css = TOKEN_LAYER.read_text()
    assert ":root.dark" in css, (
        "dark overrides must use `:root.dark` (0,2,0), which beats the "
        "`:root` (0,1,0) block a brand kit injects at runtime"
    )


def test_fonts_are_self_hosted_not_cdn_linked() -> None:
    """The desktop app runs offline.

    A Google Fonts <link> renders perfectly under `make dev` and silently falls
    back to system sans in the shipped .app — the same class of bug as the
    missing microphone entitlement. The brand-kit font path in applyKit.ts is
    separate and may still use a CDN.
    """
    css = TOKEN_LAYER.read_text()
    assert "@fontsource/" in css, "default fonts must be bundled, not fetched"
    assert "fonts.googleapis.com" not in css
