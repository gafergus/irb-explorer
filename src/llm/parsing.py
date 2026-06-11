"""Shared best-effort JSON payload parsing for LLM responses.

Stage runners prompt for strict JSON but models occasionally wrap their
output in markdown fences or append trailing prose. This module is the
single home for the tolerant-parse logic (originally in
``jurisdictional.runner``) so every runner's retry behaviour stays
consistent: parse leniently first, retry with the prompt's strict suffix
on failure.
"""

from __future__ import annotations

import json
import logging
import re

from pydantic import BaseModel, ValidationError

log = logging.getLogger(__name__)

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def try_parse_payload[PayloadT: BaseModel](
    text: str, payload_cls: type[PayloadT]
) -> PayloadT | None:
    """Best-effort extraction of a Pydantic payload from a model response.

    Accepts bare JSON or JSON inside a markdown code fence. Tolerates
    trailing prose after valid JSON via raw_decode. Returns None on any
    parse/validation failure (caller retries with the strict suffix).
    """
    if not text:
        return None
    candidates: list[str] = []
    stripped = text.strip()
    if stripped.startswith("{"):
        candidates.append(stripped)
    fence = _JSON_FENCE_RE.search(stripped)
    if fence:
        candidates.append(fence.group(1))
    decoder = json.JSONDecoder()
    for candidate in candidates:
        try:
            obj, _ = decoder.raw_decode(candidate)
            return payload_cls.model_validate(obj)
        except (json.JSONDecodeError, ValidationError) as exc:
            log.debug("try_parse_payload: parse attempt failed: %s", exc)
            continue
    return None
