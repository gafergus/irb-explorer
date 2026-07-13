# Handoff: build + notarize the .dmg with today's changes

Commit to build from: **`6de8fec`** — `feat(auth): local admin login for
the desktop app + Federal Register drift check` (on `main`, already pushed
to the local working tree, not yet to any remote).

## What changed, in one paragraph

The packaged `.dmg`'s admin panel was unreachable because the desktop app's
implicit dev user was never promoted to admin. Desktop mode now uses
`AUTH_MODE=local`: the first-run `/setup` screen has a new step-1 (create an
admin username/password — no defaults, nothing pre-filled) before step-2
(Anthropic key/offline, unchanged). That first account is always created as
admin. Also added: an admin **Environment** tab (Anthropic key, offline
toggle, and the branding-wizard flag — editable after first run, not just at
setup), `/api/admin/brand/*` now actually requires the admin role, and a
comparison-only Federal Register drift check (`federal-register-mcp`,
mirrors the existing `ecfr-mcp` pattern, never ships in the bundle). Full
detail: `docs/superpowers/specs/2026-07-13-desktop-admin-and-fedreg-design.md`.

**Already verified in this session** (do not need to re-verify, just build):
full Python test suite green (694 tests, 0 failures), frontend `tsc -b` +
`vite build` clean, `corpus.check_mapping validate` OK, and a live smoke
test of the whole desktop boot → migrate → `/setup` → create-admin →
session-cookie → `/api/auth/me` (role: admin) → `/api/admin/environment`
(200, real admin route) → self-closing 409 on a second setup-admin call →
offline configure — all passed against the actual running server.

## Before you build

```bash
git status                 # make sure this matches what you expect
git log --oneline -3       # should show 6de8fec at the top
```

If your other window has independent local changes (e.g. from a prior
notarization attempt), reconcile those first — don't blindly discard them.

## 1. Install / refresh deps

```bash
make install                     # picks up federal-register-mcp in dev deps (harmless if skipped — it's uvx-invoked, not imported)
cd frontend && npm install && npm run build && cd ..
```

`frontend/dist/` must exist and be current before the PyInstaller build —
it's bundled as `datas` in `IRB Explorer.spec`.

## 2. Run the dev-DB migration check (sanity only — the frozen app migrates its own per-user DB on first launch)

```bash
make db-upgrade
```

## 3. Build the `.app` with PyInstaller

```bash
.venv/bin/pyinstaller "IRB Explorer.spec" --clean --noconfirm
```

Output: `dist/IRB Explorer.app`. This picks up the new `src/auth/local.py`,
`src/api/admin/environment.py`, `src/federal_register_mcp/` (excluded from
the bundle on purpose — confirmed by `tests/test_pyinstaller_spec.py`), and
`alembic/versions/0017_local_auth.py`.

## 4. Smoke-test the frozen app before signing (cheap, catches bundling mistakes early)

```bash
IRB_DATA_DIR=/tmp/irb-frozen-smoketest IRB_SELFTEST=1 "dist/IRB Explorer.app/Contents/MacOS/IRB Explorer"
```

Expect `SELFTEST OK: server healthy on :<port>` and exit 0. If it fails,
don't proceed to signing — check the PyInstaller warnings from step 3 for
missing hidden imports first.

## 5. Codesign

A Developer ID Application identity is present in this Mac's keychain
(`"Developer ID Application: GLEN ALLEN FERGUSON (HP43XW323F)"`, seen when I
ran `security find-identity -v -p codesigning` here — confirm it's the same
identity in your window with the same command).

```bash
codesign --deep --force --options runtime \
  --entitlements entitlements.plist \
  --sign "Developer ID Application: GLEN ALLEN FERGUSON (HP43XW323F)" \
  "dist/IRB Explorer.app"

codesign --verify --deep --strict --verbose=2 "dist/IRB Explorer.app"
```

## 6. Notarize

This is the step that needs whatever credentials your other window already
has set up (I don't have a `notarytool` keychain profile in this
environment — that's why I'm not building here). If you have a stored
profile:

```bash
ditto -c -k --keepParent "dist/IRB Explorer.app" "dist/IRB Explorer-app.zip"
xcrun notarytool submit "dist/IRB Explorer-app.zip" \
  --keychain-profile "<your-profile-name>" --wait
xcrun stapler staple "dist/IRB Explorer.app"
```

If you don't have a profile yet, `xcrun notarytool store-credentials` needs
an app-specific Apple ID password or an App Store Connect API key — set
that up once in whichever window will own notarization going forward, not
per-build.

## 7. Build the `.dmg`

```bash
mkdir -p dist/dmg_stage
cp -R "dist/IRB Explorer.app" dist/dmg_stage/
ln -s /Applications dist/dmg_stage/Applications
hdiutil create -volname "IRB Explorer" -srcfolder dist/dmg_stage \
  -ov -format UDZO "dist/IRB Explorer.dmg"

xcrun stapler staple "dist/IRB Explorer.dmg"   # staple the disk image too
```

## 8. Verify Gatekeeper is happy

```bash
spctl -a -vv "dist/IRB Explorer.app"
```

Should say `accepted`, `source=Notarized Developer ID`.

## 9. Give it to the SMEs

First launch will show the **new two-step setup screen**: step 1 asks them
to create their own admin username/password (nothing pre-filled — this was
an explicit design choice, not an oversight), step 2 is the existing
Anthropic-key/offline screen. After that they land in the app already
signed in as admin and can reach the **Components** tab to install ML
packs, and the new **Environment** tab to change the Anthropic key or the
branding flag later without re-running setup.

If someone forgets the password: quit the app, run it once with
`--reset-admin` (via Terminal:
`"dist/IRB Explorer.app/Contents/MacOS/IRB Explorer" --reset-admin`), then
relaunch normally — `/setup` reappears.
