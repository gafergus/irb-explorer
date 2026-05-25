# Cloud deployment — DEFERRED

The v0.3 release ships on-prem only ([onprem-deploy.md](onprem-deploy.md)).
Cloud deployment (DigitalOcean Droplet + Managed Postgres + Spaces) is
tracked as a documented future-state.

## What's already in place

The architecture decisions that make cloud a configuration job — not a
re-architecture — are wired into v0.3:

- **S3-compatible storage backend** — works against DO Spaces /
  Cloudflare R2 today. Switch via admin panel.
- **OIDC auth** — any IdP, any host.
- **Single signed Docker image** — `ghcr.io/<org>/irb-explorer:vX.Y.Z`.
- **`docker-compose.cloud.yml`** — stub file in repo root; will become
  the cloud overlay (drops the `db` and `app_storage` services in
  favor of managed equivalents).

## When cloud is in scope

The deliverables for that phase:
- Fill out `docker-compose.cloud.yml` (drop `db`, drop `app_storage`,
  keep `app` + `caddy` + `authentik*`).
- Add `.github/workflows/deploy-cloud.yml` to SSH-deploy to the
  Droplet on tag.
- Write this doc out for real — Droplet provisioning, DNS, DO Spaces
  bucket creation, managed Postgres setup, image-pull authentication,
  smoke test.
- Cost ceiling target (per the v0.3 plan): ~$49/mo total at MVP scale.

Cross-reference: the original v0.3 plan's "Cloud deployment hooks
(stubs only)" section.
