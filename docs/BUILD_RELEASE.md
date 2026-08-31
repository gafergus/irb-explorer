# Building & releasing the macOS app (.app → notarized .dmg)

Two paths below:

- **[Part A — First time only](#part-a--first-time-only)** — one-time machine
  and Apple-account setup. Do this once per Mac / per signing identity.
- **[Part B — Established build](#part-b--established-build-every-release)** —
  the repeatable release you run for every build.

Everything is driven by three committed artifacts:

| File | Purpose |
|------|---------|
| `IRB Explorer.spec` | PyInstaller recipe (what gets bundled, what's excluded) |
| `entitlements.plist` | Hardened-runtime entitlements required by the bundled CPython |
| `scripts/sign_app.sh`, `scripts/notarize_app.sh` | Signing + notarization (inside-out, not `--deep`) |

---

## Part A — First time only

### A1. Apple Developer Program ($99/yr)

Notarization requires a **paid** membership — the free tier cannot create a
Developer ID certificate.

1. Enroll at <https://developer.apple.com/programs/enroll> (Apple ID with 2FA).
   - **Individual** — approved in minutes/hours; apps are signed under your name.
   - **Organization** — signs under the institution's name, but needs a
     **D-U-N-S number** (get it early; it's the slow part).
2. Individual is fine to start. Switching to an Organization identity later is
   just a new certificate — for Developer ID (non-App-Store) distribution there
   is no painful "app transfer".

### A2. Xcode / command-line tools

Install **Xcode** from the Mac App Store (gives `codesign`, `xcrun notarytool`,
`stapler`). Minimal alternative: `xcode-select --install`.

### A3. Developer ID Application certificate

Create it in **Xcode → Settings → Accounts → (your Apple ID) → Manage
Certificates → + → Developer ID Application**, or in the developer portal under
*Certificates, IDs & Profiles*. It lands in your **login keychain**.

Verify:

```bash
security find-identity -v -p codesigning | grep "Developer ID Application"
# 1) ABC…  "Developer ID Application: YOUR NAME (TEAMID)"
```

That full string is your **signing identity**. If it differs from the default in
`scripts/sign_app.sh`, export it:

```bash
export SIGN_IDENTITY="Developer ID Application: YOUR NAME (TEAMID)"
```

### A4. Notarization credentials (App Store Connect API key)

1. In <https://appstoreconnect.apple.com> → **Users and Access → Integrations →
   App Store Connect API**, create a key. Download the `.p8` **once** and note:
   - **Key ID** (also in the filename: `AuthKey_<KEYID>.p8`)
   - **Issuer ID** (a UUID shown at the top of the Keys page)
2. Store the profile in your keychain **once** (name it `irb-notary` — that's
   what the scripts expect):

```bash
xcrun notarytool store-credentials "irb-notary" \
  --key   ~/Downloads/AuthKey_<KEYID>.p8 \
  --key-id <KEYID> \
  --issuer <ISSUER-UUID>
# → "Success. Credentials validated." / "Credentials saved to Keychain."
```

Check it exists later with:

```bash
xcrun notarytool history --keychain-profile "irb-notary" | head -3
```

> **If that reports `No Keychain password item found for profile: irb-notary`,
> check the developer agreement BEFORE you go looking for the keychain item.**
>
> `notarytool` reports an unaccepted Apple Developer Program License Agreement
> with that exact message, which is a lie: the credential is present and fine.
> Apple pushes updated terms periodically, and until the Account Holder accepts
> them at <https://developer.apple.com/account> every team lookup and every API
> call fails. Xcode shows the same condition as *"Failed to retrieve development
> teams for &lt;apple id&gt;"* — note that message means the Apple ID
> **authenticated**, so it is not the wrong account.
>
> Cost the 2026-08-31 release about half an hour of hunting for a `.p8` that
> was never needed. Tells:
>
> * notarization worked earlier the same day with the same profile;
> * `curl https://developer.apple.com/` returns 200, so Apple is up;
> * the App Store Connect key page still lists the key as active.
>
> All three were true, and the fix was one click on the agreement.

### A5. Keychain "Always Allow"

The first `codesign` run prompts for the **login keychain password** (this is
your macOS *login* password — if it was ever reset via Apple ID, the keychain may
still want the *old* one). Click **Always Allow**, not just Allow — otherwise
every one of the hundreds of nested binaries re-prompts.

> ⚠️ Never use Keychain Access → *Reset Default Keychains* — it deletes the
> Developer ID private key.

### A6. Toolchain versions

- **Python 3.12** venv: `make install`
- **Node ≥ 20** for the frontend. If `npm` errors with
  `Cannot find module 'node:path'`, an old Node is shadowing a new npm. Put the
  right one first on PATH, e.g.:

```bash
export PATH="$HOME/.nvm/versions/node/v22.14.0/bin:$PATH"
node -v   # v22.x
```

---

## Part B — Established build (every release)

Run from the repo root. Total wall time ≈ **25–45 min**, most of it waiting on
Apple.

### B0. Start from a known-good tree

```bash
git status              # clean
git log --oneline -3    # the commit you intend to ship
```

### B1. Refresh deps + build the frontend  ← *don't skip*

`frontend/dist/` is bundled into the app as `datas`. A stale `dist/` silently
ships an old UI.

```bash
make install                                   # python deps (only if they changed)
export PATH="$HOME/.nvm/versions/node/v22.14.0/bin:$PATH"
cd frontend && npm install && npm run typecheck && npm run build && cd ..
```

### B2. Sanity checks

```bash
make test                                      # full backend suite
PYTHONPATH=src .venv/bin/python -m corpus.check_mapping validate
.venv/bin/alembic upgrade head                 # dev DB only; the app migrates its own
```

### B3. Build the `.app`

```bash
rm -rf build dist
.venv/bin/pyinstaller "IRB Explorer.spec" --clean --noconfirm
```

Output: `dist/IRB Explorer.app` (~385 MB).

### B4. Smoke-test the **frozen** app before signing

Cheap, and catches bundling mistakes (missing hidden imports, unbundled data)
before you spend 20 minutes on notarization.

```bash
rm -rf /tmp/irb-frozen-smoketest
IRB_DATA_DIR=/tmp/irb-frozen-smoketest IRB_SELFTEST=1 \
  "dist/IRB Explorer.app/Contents/MacOS/IRB Explorer"
# → SELFTEST OK: server healthy on :<port>     (exit 0)
```

If this fails, **stop** and fix the bundle — check PyInstaller's warnings from B3.

### B5. Codesign (inside-out)

```bash
bash scripts/sign_app.sh
```

Signs every nested `.dylib`/`.so` and Mach-O executable first, then the main
executable and bundle with `entitlements.plist` + hardened runtime. Confirm:

```
Authority=Developer ID Application: … (TEAMID)
flags=0x10000(runtime)
TeamIdentifier=TEAMID
SIGN_DONE
```

> If you see `flags=0x2(adhoc)` / `TeamIdentifier=not set`, **the signing did not
> happen** — that's PyInstaller's default ad-hoc signature. Re-run the script.

`codesign --deep` is *not* used: Apple discourages it and it applies entitlements
incorrectly to nested code.

### B6. Notarize + staple the `.app`

```bash
bash scripts/notarize_app.sh
```

Zips, submits, **waits** on Apple, staples the ticket, and runs `spctl`. Expect:

```
status: Accepted
The staple and validate action worked!
source=Notarized Developer ID
```

Apple's queue is the slow part (often 5–20 min; occasionally longer). If the wait
times out, **do not resubmit** — poll the same submission:

```bash
xcrun notarytool info <submission-id> --keychain-profile "irb-notary"
xcrun notarytool wait <submission-id> --keychain-profile "irb-notary"
xcrun stapler staple "dist/IRB Explorer.app"
```

If it comes back **Invalid**, get the reasons:

```bash
xcrun notarytool log <submission-id> --keychain-profile "irb-notary" /tmp/notary.json
```

### B7. Build, sign, notarize + staple the `.dmg`

Staple **both** the app and the dmg so the app opens offline after being copied
out of the image.

```bash
ID="Developer ID Application: GLEN ALLEN FERGUSON (HP43XW323F)"

rm -rf dist/dmg_stage "dist/IRB Explorer.dmg"
mkdir -p dist/dmg_stage
cp -R "dist/IRB Explorer.app" dist/dmg_stage/      # the STAPLED app
ln -s /Applications dist/dmg_stage/Applications
hdiutil create -volname "IRB Explorer" -srcfolder dist/dmg_stage \
  -ov -format UDZO "dist/IRB Explorer.dmg"

codesign --force --timestamp -s "$ID" "dist/IRB Explorer.dmg"
xcrun notarytool submit "dist/IRB Explorer.dmg" \
  --keychain-profile "irb-notary" --wait --timeout 45m
xcrun stapler staple "dist/IRB Explorer.dmg"
```

### B8. Final verification (do this every time)

```bash
xcrun stapler validate "dist/IRB Explorer.dmg"
spctl -a -vvv -t open --context context:primary-signature "dist/IRB Explorer.dmg"
# → source=Notarized Developer ID
```

Ship `dist/IRB Explorer.dmg` (~180 MB).

---

## Part C — Intel (x86_64) build

The Part B build produces an **arm64-only** app (PyInstaller freezes for the
build machine's native arch). It **cannot run on an Intel Mac** — there is no
reverse-Rosetta. Intel users need a separate x86_64 dmg.

You can build it locally on Apple Silicon via Rosetta — no second machine or CI
needed. The two builds are fully independent: arm64 lives in `dist/`, Intel in
`dist-x86/`, and the final dmgs get distinct filenames.

### C1. One-time prereqs

```bash
softwareupdate --install-rosetta --agree-to-license    # if not already installed
/usr/local/bin/python3.12 --version                    # a universal2 python (Homebrew or python.org)
```

### C2. Build the x86_64 `.app`

Reuses the already-built `frontend/dist/` (arch-independent — run B1 first if
stale). Creates a dedicated `.venv-x86` with Intel wheels and freezes into
`dist-x86/`:

```bash
bash scripts/build_intel_app.sh
# → built: dist-x86/IRB Explorer.app
#   x86_64
#   BUILD_INTEL_DONE
```

First run is slow (downloads the full x86_64 wheel stack + PyInstaller under
emulation). Overrides if your python lives elsewhere:
`X86_PYTHON=/path/to/universal/python3.12 bash scripts/build_intel_app.sh`.

### C3. Smoke-test the frozen Intel app (under Rosetta)

```bash
rm -rf /tmp/irb-frozen-x86
IRB_DATA_DIR=/tmp/irb-frozen-x86 IRB_SELFTEST=1 \
  arch -x86_64 "dist-x86/IRB Explorer.app/Contents/MacOS/IRB Explorer"
# → SELFTEST OK: server healthy on :<port>
```

### C4. Sign + notarize (same scripts, `APP_PATH`)

```bash
APP_PATH="dist-x86/IRB Explorer.app" bash scripts/sign_app.sh
APP_PATH="dist-x86/IRB Explorer.app" bash scripts/notarize_app.sh
```

### C5. Build, sign, notarize + staple the Intel `.dmg`

Same as B7 but pointed at `dist-x86/` with a distinct dmg name so it never
collides with the arm64 dmg:

```bash
ID="Developer ID Application: GLEN ALLEN FERGUSON (HP43XW323F)"

rm -rf dist-x86/dmg_stage "dist-x86/IRB Explorer (Intel).dmg"
mkdir -p dist-x86/dmg_stage
cp -R "dist-x86/IRB Explorer.app" dist-x86/dmg_stage/      # the STAPLED app
ln -s /Applications dist-x86/dmg_stage/Applications
hdiutil create -volname "IRB Explorer (Intel)" -srcfolder dist-x86/dmg_stage \
  -ov -format UDZO "dist-x86/IRB Explorer (Intel).dmg"

codesign --force --timestamp -s "$ID" "dist-x86/IRB Explorer (Intel).dmg"
xcrun notarytool submit "dist-x86/IRB Explorer (Intel).dmg" \
  --keychain-profile "irb-notary" --wait --timeout 45m
xcrun stapler staple "dist-x86/IRB Explorer (Intel).dmg"

xcrun stapler validate "dist-x86/IRB Explorer (Intel).dmg"
spctl -a -vvv -t open --context context:primary-signature "dist-x86/IRB Explorer (Intel).dmg"
```

Ship `dist-x86/IRB Explorer (Intel).dmg` to Intel users; ship
`dist/IRB Explorer.dmg` (Part B) to Apple Silicon users. Both are notarized
under the same identity.

> **Which do I send?** Intel Macs: the `(Intel)` dmg. Apple Silicon (M-series):
> the Part B dmg. An Apple Silicon Mac *can* also run the Intel dmg under Rosetta,
> so if you ever need a single fallback, the Intel dmg runs everywhere — just
> slower on M-series. It is **not** a substitute the other direction.

---

## What the SME sees on first launch

1. Open the `.dmg` → drag **IRB Explorer** to Applications → launch (no Gatekeeper
   warning).
2. **Setup step 1** — create their **own admin username + password**. Nothing is
   pre-filled and no default account ships. This account is always admin.
   *(Forgot it? Quit, then run once with `--reset-admin`:*
   `"/Applications/IRB Explorer.app/Contents/MacOS/IRB Explorer" --reset-admin`*, then relaunch.)*
3. **Setup step 2** — paste their **own Anthropic API key**, or choose
   **offline** (Presidio-only de-identification). Changeable later in
   **Admin → Environment**.
4. To enable document **parsing/de-identification**, install the Docling ML pack:
   **Admin → Components → “Install from file…”** → pick
   `docling-parser-pack.tar.gz` → relaunch (the app activates installed packs at
   startup).

Per-user data (SQLite DB, keys, ML packs, caches) lives in
`~/Library/Application Support/IRB Explorer/` — never inside the signed bundle.

---

## Gotchas that have actually bitten us

| Symptom | Cause | Fix |
|---|---|---|
| `flags=0x2(adhoc)`, `TeamIdentifier=not set` | Signing script never ran (or wasn't found) | Re-run `bash scripts/sign_app.sh`; verify B5 output |
| `npm ERR! Cannot find module 'node:path'` | Old Node (v14) shadowing a modern npm | Put Node ≥20 first on `PATH` (A6) |
| Stale UI in the shipped app | `frontend/dist/` not rebuilt before PyInstaller | Always run B1 |
| `notarytool` "Timeout ... before processing completed" | Apple's queue was slow — **not** a rejection | Poll with `notarytool info/wait` on the *same* id; don't resubmit |
| Keychain prompts once per nested binary | Clicked "Allow" instead of "Always Allow" | Re-run signing; choose **Always Allow** |
| App opens but parsing fails | Docling ML pack not installed | Admin → Components → Install from file |
| Notarization **Invalid** on nested libs | Missing hardened runtime / entitlements on nested Mach-O | Use `scripts/sign_app.sh` (inside-out), not `codesign --deep` |
