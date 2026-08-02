"""URL normalization shared by the operator-facing input paths.

Operators type URLs the way they'd type them into a browser bar — `nyspi.org`,
`example.org/pack.tar` — and both the brand wizard and the ML-pack catalog then
failed in ways that gave them nothing to act on: a Pydantic 422 raised before
the route body ran, and an opaque urllib "unknown url type" respectively.

The rule is deliberately narrow: supply a scheme only when one is ABSENT.
An explicit ``http://`` is never upgraded to ``https://`` (an operator pointing
at an internal mirror means it), and ``file://`` is never rewritten (the
air-gapped install path depends on it).
"""

from __future__ import annotations


def ensure_scheme(value: str, *, default: str = "https") -> str:
    """Return ``value`` with a scheme, adding ``default`` only if none is present.

    Blank (or whitespace-only) input returns ``""`` — callers decide whether
    that means "absent" or is an error, since the two sites differ.

    >>> ensure_scheme("nyspi.org")
    'https://nyspi.org'
    >>> ensure_scheme("http://mirror.internal/pack.tar")
    'http://mirror.internal/pack.tar'
    >>> ensure_scheme("  ")
    ''
    """
    text = value.strip()
    if not text:
        return ""
    if "://" in text:
        return text
    return f"{default}://{text}"
