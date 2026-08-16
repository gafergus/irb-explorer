#!/usr/bin/env bash
# One command → two signed, notarized, stapled .dmgs on your Desktop:
#   • IRB Explorer (Apple Silicon).dmg   — arm64, modern native toolchain
#   • IRB Explorer (Intel).dmg           — x86_64, Rosetta + x86-compatible stack
#
# The two builds deliberately use DIFFERENT tooling (that's the fix for the
# Intel dependency problem — see docs/BUILD_RELEASE.md Part C):
#   arm64  → the native .venv + `pyinstaller` directly. Newest wheels
#            (numpy 2.x, torch 2.11 in its ML pack, current everything).
#   x86_64 → scripts/build_intel_app.sh: a Rosetta .venv-x86 with an
#            x86-compatible locked stack (torch has no Intel-Mac wheel past
#            2.2.2, so that stack is pinned separately). arm64 is never held
#            back to Intel's ceiling.
#
# The two pipelines run CONCURRENTLY. arm64 is the priority build: if the
# Intel build fails, arm64 still completes and ships, and the script exits
# non-zero ONLY if arm64 failed.
#
# Prereqs (one-time — see docs/BUILD_RELEASE.md Part A):
#   • Apple Developer ID cert in the login keychain, set to "Always Allow"
#     (else codesign prompts per nested binary and parallel runs stall)
#   • notarytool keychain profile `irb-notary` (xcrun notarytool store-credentials)
#   • Rosetta 2 + a universal2 python3.12 (for the Intel build)
#   • frontend/dist built (this script builds it once up front if npm is on PATH)
#
# Env knobs:
#   DEST_DIR=~/Desktop      where the finished .dmgs are copied
#   ARCHES="arm64 x86_64"   which builds to run (e.g. ARCHES=arm64 for just ARM)
#   SIGN_IDENTITY=…         Developer ID Application string (else the default below)
#   NOTARY_PROFILE=irb-notary
#   SKIP_SIGN=1             build unsigned .dmgs (local testing; implies SKIP_NOTARIZE)
#   SKIP_NOTARIZE=1         sign but don't notarize/staple (fast local signed build)
#   REUSE_BUILD=1           reuse an already-built dist/.app instead of rebuilding
set -uo pipefail

cd "$(dirname "$0")/.."
ROOT="$(pwd)"

DEST_DIR="${DEST_DIR:-$HOME/Desktop}"
ARCHES="${ARCHES:-arm64 x86_64}"
ID="${SIGN_IDENTITY:-Developer ID Application: GLEN ALLEN FERGUSON (HP43XW323F)}"
NOTARY_PROFILE="${NOTARY_PROFILE:-irb-notary}"
LOGDIR="${TMPDIR:-/tmp}/irb-release-logs"
mkdir -p "$LOGDIR" "$DEST_DIR"
[ -n "${SKIP_SIGN:-}" ] && SKIP_NOTARIZE=1   # can't notarize what isn't signed

# ---- shared frontend build (arch-independent; embedded in both bundles) ------
if [ ! -f "frontend/dist/index.html" ] || [ -n "${FRONTEND_BUILD:-}" ]; then
  if command -v npm >/dev/null 2>&1; then
    echo "[frontend] building once (shared by both bundles)…"
    ( cd frontend && npm install --silent && npm run build ) \
      || { echo "ERROR: frontend build failed" >&2; exit 1; }
  else
    echo "ERROR: frontend/dist missing and npm not on PATH. Build it first" >&2
    echo "       (see docs/BUILD_RELEASE.md B1), or add Node ≥20 to PATH." >&2
    exit 1
  fi
fi

# ---- per-arch pipeline: build → smoke → sign → notarize → dmg → deliver ------
release_arch() {
  local arch="$1" label dist app dmg volname
  case "$arch" in
    arm64)
      label="Apple Silicon"; dist="dist"
      dmg="dist/IRB Explorer (Apple Silicon).dmg"; volname="IRB Explorer" ;;
    x86_64)
      label="Intel"; dist="dist-x86"
      dmg="dist-x86/IRB Explorer (Intel).dmg"; volname="IRB Explorer (Intel)" ;;
    *) echo "unknown arch: $arch" >&2; return 2 ;;
  esac
  app="$dist/IRB Explorer.app"

  echo "[$label] 1/6 build"
  if [ -z "${REUSE_BUILD:-}" ] || [ ! -d "$app" ]; then
    if [ "$arch" = arm64 ]; then
      # Clear the .app build products ONLY.
      #
      # This used to be `rm -rf build dist`, which also destroyed
      # dist/ml-packs — where `make build-ml-pack` writes its archives. They
      # are a different artifact class that happens to share a parent
      # directory, they take many minutes and hundreds of MB to produce, and
      # four DMG rebuilds in one afternoon silently deleted a set of them.
      #
      # PyInstaller replaces its own output under --noconfirm, so the only
      # thing the wipe bought was tidiness, at the price of eating unrelated
      # work that lived next door.
      rm -rf build "$dist/IRB Explorer.app" "$dist/IRB Explorer"
      .venv/bin/pyinstaller "IRB Explorer.spec" --clean --noconfirm \
        --distpath dist --workpath build
    else
      bash scripts/build_intel_app.sh
    fi
  else
    echo "[$label] reusing existing $app (REUSE_BUILD)"
  fi
  [ -d "$app" ] || { echo "[$label] ERROR: $app not produced" >&2; return 1; }

  echo "[$label] 2/6 smoke-test (frozen, self-test)"
  rm -rf "/tmp/irb-smoke-$arch"
  # RUN FROM OUTSIDE THE REPO. This is not incidental.
  #
  # `alembic.ini` sets `prepend_sys_path = src` — a RELATIVE path, resolved
  # against the working directory. Launched from the repo root, the frozen app
  # therefore puts the developer's real source tree on sys.path and imports
  # missing modules straight off disk, so a bundle with modules absent passes
  # this smoke test and fails on every machine that has no source tree.
  #
  # That is exactly what happened: an .app shipped that could not start, and
  # this step said OK. Running from / makes the smoke test test the bundle.
  #
  # $app may be relative to the repo root, so resolve it before leaving.
  local abs_app; abs_app="$(cd "$(dirname "$app")" && pwd)/$(basename "$app")"
  # x86_64 runs under Rosetta on an Apple Silicon build host; arm64 runs native.
  if [ "$arch" = x86_64 ]; then
    (cd / && IRB_DATA_DIR="/tmp/irb-smoke-$arch" IRB_SELFTEST=1 \
      arch -x86_64 "$abs_app/Contents/MacOS/IRB Explorer") | tail -1
  else
    (cd / && IRB_DATA_DIR="/tmp/irb-smoke-$arch" IRB_SELFTEST=1 \
      "$abs_app/Contents/MacOS/IRB Explorer") | tail -1
  fi
  local rc=${PIPESTATUS[0]}
  [ "$rc" = 0 ] || { echo "[$label] ERROR: smoke-test failed (rc=$rc)" >&2; return 1; }

  if [ -z "${SKIP_SIGN:-}" ]; then
    echo "[$label] 3/6 codesign (inside-out)"
    APP_PATH="$app" bash scripts/sign_app.sh >/dev/null
  else
    echo "[$label] 3/6 codesign SKIPPED (SKIP_SIGN)"
  fi

  if [ -z "${SKIP_NOTARIZE:-}" ]; then
    echo "[$label] 4/6 notarize + staple app (waits on Apple)"
    APP_PATH="$app" NOTARY_PROFILE="$NOTARY_PROFILE" bash scripts/notarize_app.sh >/dev/null
  else
    echo "[$label] 4/6 notarize app SKIPPED"
  fi

  echo "[$label] 5/6 build .dmg"
  local stage="$dist/dmg_stage"
  rm -rf "$stage" "$dmg"; mkdir -p "$stage"
  cp -R "$app" "$stage/"
  ln -s /Applications "$stage/Applications"
  hdiutil create -volname "$volname" -srcfolder "$stage" -ov -format UDZO "$dmg" >/dev/null
  if [ -z "${SKIP_SIGN:-}" ]; then
    codesign --force --timestamp -s "$ID" "$dmg"
  fi
  if [ -z "${SKIP_NOTARIZE:-}" ]; then
    xcrun notarytool submit "$dmg" --keychain-profile "$NOTARY_PROFILE" --wait --timeout 45m \
      | grep -aiE "status:" | tail -1
    xcrun stapler staple "$dmg"
    xcrun stapler validate "$dmg" >/dev/null \
      && echo "[$label] stapled OK"
  fi

  echo "[$label] 6/6 deliver → $DEST_DIR"
  cp "$dmg" "$DEST_DIR/"
  echo "[$label] DONE: $DEST_DIR/$(basename "$dmg")"
}

# ---- run the arches concurrently, capturing per-arch status -------------------
# (bash 3.2 — macOS default — has no associative arrays; use per-arch rc files.)
for arch in $ARCHES; do
  log="$LOGDIR/$arch.log"
  rm -f "$LOGDIR/$arch.rc"
  echo "→ launching $arch build (log: $log)"
  ( release_arch "$arch"; echo $? > "$LOGDIR/$arch.rc" ) >"$log" 2>&1 &
done
wait

rc_of() { cat "$LOGDIR/$1.rc" 2>/dev/null || echo 1; }

echo
echo "================ release summary ================"
for arch in $ARCHES; do
  log="$LOGDIR/$arch.log"; rc="$(rc_of "$arch")"
  if [ "$rc" = 0 ]; then
    echo "✅ $arch — $(grep -m1 'DONE:' "$log" | sed 's/^\[[^]]*\] DONE: //')"
  else
    echo "❌ $arch — FAILED (rc=$rc). Last lines:"
    tail -6 "$log" | sed 's/^/     /'
  fi
done
echo "full logs: $LOGDIR/ (one .log per arch)"

# arm64 is the priority build: the script fails only if arm64 failed.
if echo "$ARCHES" | grep -qw arm64 && [ "$(rc_of arm64)" != 0 ]; then
  echo "PRIMARY (arm64) build FAILED." >&2
  exit 1
fi
if echo "$ARCHES" | grep -qw x86_64 && [ "$(rc_of x86_64)" != 0 ]; then
  echo "NOTE: Intel build failed but arm64 (priority) shipped. See its log." >&2
fi
exit 0
