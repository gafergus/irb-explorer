"""Web router placeholder.

Phase R1 retired the Jinja-based HTML responses. The frontend lives under
`frontend/` and consumes the JSON API in `src/api/` (built in R2 onwards).
This module exists so `src/app.py` can keep mounting `web_router` while
R2 grows the API surface; static-files serving is configured in
`src/app.py` directly.

A single `/healthz` endpoint stays here so external probes can hit a
non-API URL without 404s.
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter()


@router.get("/healthz", include_in_schema=False)
def healthz() -> JSONResponse:
    return JSONResponse({"status": "ok"})
