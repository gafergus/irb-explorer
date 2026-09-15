"""Pydantic models for the four settings groups exposed in the admin panel.

Field names are stable identifiers — they show up in `audit_events.payload`
on every change and become OpenAPI schema names. Renames force a migration
+ a UI update.

Secret fields are listed in `_SECRET_FIELDS` (in store.py) so the API layer
can mask them on read. Storage encryption is uniform regardless.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from config import ProviderName

AuthMode = Literal["authentik_bundled", "direct_oidc"]
StorageBackend = Literal["local", "s3"]


class AuthSettings(BaseModel):
    """OIDC config. `authentik_bundled` uses the in-stack Authentik service
    as broker; `direct_oidc` points the app at the partner IdP directly."""

    mode: AuthMode = "authentik_bundled"
    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: str | None = None
    allowed_email_pattern: str | None = None
    # `admin_emails` was here and is gone (2026-09-04). Nothing in `src/` ever
    # read it — the actual first-admin bootstrap is `BOOTSTRAP_ADMIN_EMAIL`
    # (process env, `auth/bootstrap.py`), and every subsequent grant is a
    # `user_module_roles` row — but the admin panel rendered it as an editable
    # list called "Admin emails", which an administrator would reasonably read
    # as "these people are admins". A control that appears to grant
    # administration and grants nothing is worse than an absent one: it is
    # believed. Removed rather than wired up, because the thing it looked like
    # it did already exists and is per module (`PUT
    # /api/admin/users/{id}/modules/{module}`), and a second, email-keyed,
    # install-wide way to make someone an admin is exactly the shape this
    # branch has spent three fixes removing. Stored rows that still carry the
    # key parse fine — Pydantic ignores unknown fields — so no migration.
    #: Which `auth.providers.AuthProvider` implementation `active_provider()`
    #: resolves to. Independent of `mode` above (which governs the OIDC
    #: broker choice specifically) -- this is the outer switch across the
    #: whole provider seam, including the mock IdP and local desktop auth.
    provider: Literal["mock", "oidc", "local"] = "mock"
    #: IdP group name -> "module:role" (e.g. "irb_review:admin"). Read by
    #: `auth.mapping.map_groups`, which lives outside every provider so it is
    #: written once and reused by all of them. SME/admin-owned per
    #: institution, not engineering-owned.
    group_map: dict[str, str] = Field(default_factory=dict)


class StorageSettings(BaseModel):
    """Blob storage backend selection. S3 covers DigitalOcean Spaces,
    Cloudflare R2, MinIO, NetApp StorageGRID, Ceph — anything with an
    S3-compatible API."""

    backend: StorageBackend = "local"
    s3_endpoint_url: str | None = None
    s3_bucket: str | None = None
    s3_region: str | None = None
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None


class LLMSettings(BaseModel):
    """Default LLM provider + model used by the gateway.

    Per-call overrides remain possible — this group just sets the default.
    Provider-specific credentials live on src/config.py (process env) for now;
    they will move into this model when the admin panel ships credential
    editing UI.

    Per-call-type entries (``jurisdictional_*``, ``triage_*``, ``review_*``)
    let operators route a specific call type to a different provider/model
    than the default.
    """

    provider: ProviderName = "anthropic_direct"
    model: str = "claude-opus-4-6"
    jurisdictional_provider: ProviderName = "anthropic_direct"
    jurisdictional_model: str = "claude-sonnet-4-6"
    # Triage is the highest-stakes single classification in the pipeline —
    # it picks the review pathway everything downstream follows (design.md)
    # — so it defaults to an Opus-class model.
    triage_provider: ProviderName = "anthropic_direct"
    triage_model: str = "claude-opus-4-8"
    # Stage 4 review checks. design.md §6 (line 519) names the §46.111
    # checklist among the highest-stakes reasoning ("Opus for triage
    # classification and 46.111 checklist") — so review defaults to an
    # Opus-class model, same as triage.
    review_provider: ProviderName = "anthropic_direct"
    review_model: str = "claude-opus-4-8"


class RetentionSettings(BaseModel):
    """Blob purge windows in days, measured **post-closure** — i.e. from
    `Study.closed_at`, not from row age (SME answer G4, 2026-06-08:
    retention for 3 years after the study closes, per OHRP / 45 CFR
    46.115(b)). Defaults to the 3-year regulatory floor (1095 days);
    operators can extend but not shorten below 1095 without an explicit
    confirmation in the UI.

    `llm_blobs_days` governs both closure-anchored LLM blobs (calls with
    a `submission_id`, anchored on the study's `closed_at`) and
    age-anchored orphan LLM blobs (calls with no submission — branding
    extraction etc. — anchored on the call's own timestamp because there
    is no study to anchor to)."""

    originals_days: int = Field(default=1095, ge=1095)
    llm_blobs_days: int = Field(default=1095, ge=1095)
    sweep_cron: str = "0 3 * * *"


class EnvironmentSettings(BaseModel):
    """Admin-editable feature flags that were previously env-only.

    Deliberately narrow — an allowlist, not a raw env editor (see CLAUDE.md
    "Files Claude Code should not touch" for the analogous posture on other
    SME-owned config). The Anthropic key and offline toggle are NOT stored
    here: they keep using desktop/config_store.py's existing 0600 file, so
    there's one source of truth for that secret, not two.
    """

    brand_admin_enabled: bool = True


class ParsingSettings(BaseModel):
    """Parser backend selection and OCR policy.

    ``backend="auto"`` prefers docling wherever it is importable (the optional
    ML pack) and falls back to the bundled pure-Python parser otherwise — which
    is the only option on Intel Macs, where the docling pack cannot exist
    because docling-parse publishes no x86_64 macOS wheel.
    """

    backend: Literal["auto", "docling", "native"] = "auto"
    ocr_enabled: bool = True
    # OCR costs roughly 1-3s/page; without a cap a long scanned protocol would
    # occupy a background task for many minutes.
    ocr_max_pages: int = Field(default=50, gt=0)


class TelemetrySettings(BaseModel):
    """Controls for the telemetry (signal) subsystem.

    ``export_enabled`` + ``data_rights_consent`` must both be True before the
    export endpoint returns data. Consent fields are set by the consent POST
    endpoint and are read-only from the admin UI perspective. ``instance_id``
    is an opaque UUID4 generated once and persisted here by
    ``telemetry.instance.get_instance_id``; it carries no identifying
    information.
    """

    export_enabled: bool = False
    data_rights_consent: bool = False
    consent_recorded_by: str | None = None
    consent_recorded_at: datetime | None = None
    consent_clause_version: str | None = None
    instance_id: str | None = None


class AuditSettings(BaseModel):
    """Audit-export settings. The salt makes redacted hashes stable per
    instance and meaningless across instances."""

    hmac_salt: str = ""


class FeedbackSettings(BaseModel):
    """Element-level feedback and steer-and-rerun.

    ``max_steer_rounds`` is the number of times an analyst may send a check
    back with a correction. **0 means unlimited.**

    The cap exists because unbounded re-runs let an analyst argue a finding
    into existence and then have the audit trail attribute it to the model —
    the inverse of hard constraint #3. SME ask 4.1 Q3 (2026-08-15) was asked
    whether two was too few, about right, or too many, and answered "I don't
    see a need to cap it at any number." So the default moved 2 → 5 and an
    institution may set 0 for no cap at all, from the admin panel.

    What holds the safety property up without the cap: every version is
    retained, the round count rides ``element_revisions.revision`` and
    ``llm_calls.steer_round``, and the finding is labelled "Revised after
    analyst review" wherever it appears. An uncapped loop is visible, not
    silent.

    ``dictation_enabled`` gates the mic button and defaults **off** — SME ask
    5.2 Q3, answered "Off". It has no effect when the Whisper ML pack is not
    installed; the capability endpoint is the source of truth for whether
    dictation can actually run.
    """

    #: 0 = unlimited. Ceiling 5 when a cap is in force
    #: (``feedback.service.MAX_STEER_ROUNDS_CEILING``).
    max_steer_rounds: int = Field(default=5, ge=0, le=5)
    dictation_enabled: bool = False


class KBSettings(BaseModel):
    """Institution knowledge base and retrieval.

    ``stages_enabled`` defaults **empty** — content may exist without being
    injected anywhere. Turning retrieval on for a stage is a deliberate act,
    not something that happens because an admin uploaded a file.

    This class used to say Stage 2 must never be enabled, on the grounds that
    "is this research under §46.102(l)?" is a federal-definition question where
    local precedent becomes a regulatory conclusion. **The SME overruled that on
    2026-08-15 (ask 6.1): the knowledge base is open at every stage.**
    ``kb.retrieve.RETRIEVABLE_STAGES`` is the live list and
    ``FORBIDDEN_STAGES`` is now empty — kept as an enforcement point rather
    than deleted, so restoring a refusal is a one-line change there.

    What did not change is what a retrieved chunk is allowed to BE: never a
    citation, never evidence. Widening where local context is visible does not
    widen its authority. See ``kb/__init__.py``.

    ``embedding_backend`` keeps the remote seam visible without shipping it;
    ``kb.embed`` implements ``local_pack`` only. See that module for why.
    """

    enabled: bool = False
    retrieval_enabled: bool = False
    stages_enabled: list[str] = Field(default_factory=list)
    top_k: int = Field(default=4, ge=0, le=10)
    min_score: float = Field(default=0.35, ge=0.0, le=1.0)
    max_context_chars: int = Field(default=6000, ge=0, le=40000)
    embedding_backend: Literal["local_pack", "remote"] = "local_pack"
    embedding_model: str = "bge-small-en-v1.5"
    max_chunk_chars: int = Field(default=2000, ge=500, le=8000)
    min_chunk_chars: int = Field(default=200, ge=0, le=2000)
    #: The most passages the regulation-conflict check will send to the model
    #: for ONE document. One gateway call per passage, once — the determinism
    #: cache makes a re-ingest of the same text free — so this bounds spend
    #: per upload, not per review. Past it the check stops and says so on the
    #: document (``conflict_check_status = capped``); it never skips silently.
    conflict_check_max_chunks: int = Field(default=2000, ge=0, le=20000)

    @field_validator("stages_enabled")
    @classmethod
    def _stages_must_be_retrievable(cls, value: list[str]) -> list[str]:
        """Reject a stage name nothing will ever match.

        ``retrieval_enabled_for`` intersects this list with
        ``RETRIEVABLE_STAGES``, so a typo ("reviewww") stores cleanly and then
        silently disables retrieval — the failure mode is a knowledge base an
        admin believes is on. Validating here rather than in the route means
        ``set_group`` cannot be used to get around it either.

        Imported inside the validator: ``kb.retrieve`` imports this module, and
        the set belongs next to the reasoning about which stages may see local
        precedent, not here.
        """
        from kb.retrieve import RETRIEVABLE_STAGES

        unknown = [s for s in value if s not in RETRIEVABLE_STAGES]
        if unknown:
            raise ValueError(
                f"unknown stage(s): {', '.join(sorted(unknown))}. "
                f"Valid stages: {', '.join(sorted(RETRIEVABLE_STAGES))}"
            )
        return value


class StyleSettings(BaseModel):
    """House voice: the register generated prose is written in, plus the
    vocabulary lint that backstops it.

    ``institution_addendum`` is appended to the base house-style block in
    ``llm.prompts.house_style`` — an institution can ADD conventions ("we write
    'the IRB determined', not 'we determined'") but cannot remove base rules,
    because the base includes the controlled vocabulary, which is CLAUDE.md
    hard constraint #5 rather than a preference. It is layer (a) content per
    ``docs/strategy/signal-and-moat.md``: it never leaves the instance, and only
    its hash reaches an audit row (``llm_calls.house_style_version``).

    ``lint_blocking`` is **permanently False**. SME ask 3.5 (HV5), answered
    2026-08-15, closed every part of this: should a banned term block a letter
    — "No"; is there a subset severe enough to block while the rest stay
    advisory — "No"; should an analyst's override be recorded in the audit
    trail — "No" (it is noise, and nothing writes such an event). The field is
    kept so stored settings rows and the admin UI do not need a migration to
    drop it, and a validator refuses any attempt to set it True: an option the
    SME ruled out is not an option.

    ``institution_addendum`` is appended to the base house-style block in
    ``llm.prompts.house_style`` — an institution can ADD conventions but cannot
    remove base rules, because the base includes the controlled vocabulary,
    which is CLAUDE.md hard constraint #5 rather than a preference. It is layer
    (a) content per ``docs/strategy/signal-and-moat.md``: it never leaves the
    instance, and only its hash reaches an audit row
    (``llm_calls.house_style_version``).

    # OPEN: SME asks HV1 / HV2 (3.2 / 3.1) were never answered — the house
    # style block was never read ("I have no idea what these items are
    # referring to") and the prose exemplars never arrived ("WILL ADD LATER").
    # The ask cycle has closed. The base register block remains engineering's,
    # amended by the ask-3.4 vocabulary decisions, which ARE answered and are
    # encoded in style/vocabulary.py.
    """

    institution_addendum: str = ""
    lint_enabled: bool = True
    #: Always False — see the class docstring. SME ask 3.5, answered "No".
    lint_blocking: bool = False

    @field_validator("lint_blocking")
    @classmethod
    def _lint_never_blocks(cls, value: bool) -> bool:
        if value:
            raise ValueError(
                "lint_blocking cannot be enabled: the SME ruled the lint "
                "advisory-only (ask 3.5, 2026-08-15). The rules are regex "
                "over natural language and will false-positive; an analyst "
                "blocked from sending a letter they need to send today loses "
                "confidence in the whole system."
            )
        return value


class LearningSettings(BaseModel):
    """Whether analyst corrections may become calibration examples at all.

    ``enabled`` defaults **off**. It is the runtime form of what used to be a
    source constant in ``learning/policy.py`` — SME ask 4.2 (2026-08-15)
    declined the learning loop outright, and the gate was put below the
    settings layer so that no operator could flip it alone. The SME reversed
    that on 2026-09-14 through the product owner ("this should affect the
    BEHAVIOR of the system. They need an easy way to see what was done and
    how it will be integrated"), which is the loop with a human in the gate:
    a system administrator switches it on here, and every correction still
    waits for an IRB Review admin's approval on the Calibration screen. Both
    decisions are recorded verbatim in ``learning/policy.py``.

    Switching this on changes what is *collected*: a ``modify`` disposition
    or an analyst steer becomes a pending candidate. It changes nothing the
    model is given until an admin approves and publishes — and switching it
    off again refuses every write while leaving a published set in place,
    the same way it always has.
    """

    enabled: bool = False
