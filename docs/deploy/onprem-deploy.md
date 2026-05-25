# IRB Explorer — on-prem deploy runbook (v0.3)

Single Linux host. Docker + docker-compose. Outbound HTTPS to
`api.anthropic.com` (or the institution's enterprise LLM gateway — see
[llm-provider-setup.md](llm-provider-setup.md)). Inbound :80 + :443 from
the institutional network.

## Host requirements

- Linux, kernel ≥5.10. Tested on Ubuntu 24.04.
- Docker ≥24, docker compose plugin ≥2.21.
- ≥4 vCPU, ≥8 GB RAM, ≥80 GB disk for an MVP-scale pilot.
- Public DNS A/AAAA record for `APP_HOSTNAME` pointing at the host —
  required for Let's Encrypt. (See "Internal CA" below if a public name
  isn't available.)

## One-time setup

1. Clone the repo or download a release tarball onto the host.
2. Copy `.env.example` to `.env` and fill in:
   - `APP_HOSTNAME` — public DNS name (e.g. `irb.partner.edu`).
   - `POSTGRES_PASSWORD` — generate with `openssl rand -base64 32`.
   - `SETTINGS_ENCRYPTION_KEY` — generate with
     `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
   - `AUTHENTIK_SECRET_KEY` — generate with `openssl rand -base64 60`.
   - `BOOTSTRAP_ADMIN_EMAIL` — the email the first administrator will
     log in with. Only this address gets auto-promoted on first sign-in.
   - LLM provider creds for whichever provider the institution will
     use ([llm-provider-setup.md](llm-provider-setup.md)).
3. Pin the image tag: edit `APP_IMAGE` in `.env` to
   `ghcr.io/<org>/irb-explorer:vX.Y.Z`.
4. **Verify the image signature** (released images are cosign-signed):

   ```bash
   cosign verify ghcr.io/<org>/irb-explorer:vX.Y.Z \
     --certificate-identity-regexp 'https://github.com/<org>/irb-explorer/.+' \
     --certificate-oidc-issuer https://token.actions.githubusercontent.com
   ```

5. `docker compose pull && docker compose up -d`.
6. Tail logs until you see `Application startup complete`:
   `docker compose logs -f app caddy`.

## First-administrator sign-in

1. Open `https://<APP_HOSTNAME>/-/` in a browser. Caddy will request a
   Let's Encrypt cert (one-time, ~30s).
2. Authentik admin UI: `https://<APP_HOSTNAME>/if/admin/`. Initial
   credentials are printed in `docker compose logs authentik` on first
   start. Set a real admin password.
3. In Authentik, create a local user whose email matches
   `BOOTSTRAP_ADMIN_EMAIL`. This user becomes the bootstrap admin on
   first sign-in to the IRB app.
4. Open `https://<APP_HOSTNAME>/admin` and sign in. You'll land in the
   admin panel.

## Configure runtime via the admin panel

1. **Authentication** — wire the partner IdP:
   - Direct OIDC: see [sso-direct-oidc.md](sso-direct-oidc.md).
   - SAML-only IdP: see [sso-authentik-broker.md](sso-authentik-broker.md).
2. **Storage** — default is filesystem under `STORAGE_DIR`. To use an
   institutional S3-compatible store (MinIO, Ceph, StorageGRID), choose
   "S3-compatible" and fill in endpoint, bucket, and credentials.
3. **LLM provider** — pick one of the five providers and supply the
   model string per [llm-provider-setup.md](llm-provider-setup.md).
4. **Retention** — review the 3-year defaults; extend if the
   institution's RACI demands longer.

## Backups (operator-owned)

Recommended pattern:
- Nightly `pg_dump -Fc` of the `irb` database, GPG-encrypted, mirrored
  off-host (NFS, S3, tape).
- `STORAGE_BACKEND=local` deployments: nightly `rsync` of the
  `app_storage` volume.
- `STORAGE_BACKEND=s3`: rely on the object store's own snapshots /
  versioning.

## Updates

```bash
# Pull the new pinned tag, verify, restart.
docker compose pull app
cosign verify "$APP_IMAGE"
docker compose up -d app
```

Alembic migrations run automatically on container start.

## Internal CA (no public DNS)

If the host is purely internal and Let's Encrypt cannot reach it:

1. Generate (or obtain from the institution's PKI) a cert + key for
   `APP_HOSTNAME`.
2. Place them at `/srv/irb/tls/fullchain.pem` and
   `/srv/irb/tls/privkey.pem` on the host.
3. Edit `Caddyfile`: replace the `{$APP_HOSTNAME}` block with

   ```
   {$APP_HOSTNAME} {
       tls /srv/irb/tls/fullchain.pem /srv/irb/tls/privkey.pem
       …(rest unchanged)
   }
   ```

4. Mount the cert dir in `docker-compose.yml`:

   ```yaml
   caddy:
     volumes:
       - /srv/irb/tls:/srv/irb/tls:ro
   ```

5. Restart caddy: `docker compose up -d caddy`.

## Troubleshooting

- **Caddy can't get a cert** → confirm DNS resolves to the host and
  ports 80 + 443 are reachable from the public internet, OR switch to
  the internal-CA path above.
- **App container restarts on startup** → check
  `docker compose logs app`; usually `SETTINGS_ENCRYPTION_KEY` missing
  or invalid.
- **401 on /api/auth/me right after sign-in** → confirm OIDC redirect
  URI in Authentik exactly matches `https://<APP_HOSTNAME>/api/auth/callback`.
- **"OIDC not configured"** → admin panel → Authentication tab → save
  the OIDC issuer URL.
