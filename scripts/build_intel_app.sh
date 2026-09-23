#!/usr/bin/env bash
# Build the Intel (x86_64) VIA .app on an Apple Silicon Mac via Rosetta.
#
# Why a second venv: the normal .venv holds arm64-only native extensions (blis,
# cffi, pydantic-core, …). An x86_64 bundle needs x86_64 wheels, so we build a
# dedicated .venv-x86 with pip running under `arch -x86_64` (which reports the
# x86_64 platform tag and therefore pulls Intel wheels). The frozen output lands
# in dist-x86/ / build-x86/ so it never clobbers the native arm64 dist/.
#
# Prereqs (see docs/BUILD_RELEASE.md):
#   - Rosetta 2 installed        (softwareupdate --install-rosetta --agree-to-license)
#   - a universal2 python3.12    (Homebrew /usr/local/bin or python.org framework)
#   - frontend/dist already built (arch-independent; reused as-is)
#
# After this succeeds, sign + notarize + dmg the result — the sign/notarize
# scripts take APP_PATH:
#   APP_PATH="dist-x86/VIA.app" bash scripts/sign_app.sh
#   APP_PATH="dist-x86/VIA.app" bash scripts/notarize_app.sh
set -euo pipefail

cd "$(dirname "$0")/.."

VENV="${X86_VENV:-.venv-x86}"
# A universal2 (or x86_64) python. Homebrew's /usr/local python3.12 is universal2;
# run it under Rosetta and it builds an x86_64 environment.
PY_UNIVERSAL="${X86_PYTHON:-/usr/local/bin/python3.12}"
# The native arm64 venv whose exact resolved versions we mirror. Installing that
# locked set with --no-deps (below) keeps both shipped apps on identical versions
# and avoids the resolver: the heavy ML/parse stack (docling→torch→…) declares
# conflicting ranges and torch has no x86_64 macOS wheel at all, but that stack is
# EXCLUDED from the desktop bundle (spec `excludes`) and delivered as on-demand ML
# packs — so the frozen app never needs it. The arm64 app already runs with it
# excluded, proving those imports are lazy.
ARM_VENV="${ARM_VENV:-.venv}"
LOCK=".venv-x86-lock.txt"
# Packages with no installable x86_64 macOS artifact (no wheel, or a C++/Rust
# sdist that won't build here). All are in the bundle's `excludes` list, so
# dropping them costs the frozen app nothing.
DENY_RE='^(torch|torchvision|docling-parse)=='

# Packages the Intel build needs but CANNOT take at the arm64 version, held at
# the newest release that still publishes an x86_64 macOS wheel.
#
# The lock below is not a lock. It is regenerated from the arm64 venv's
# `pip freeze` on every build, so it mirrors whatever arm64 resolved — and the
# moment a dependency stops shipping Intel wheels, the mirror becomes
# uninstallable. Dropping it is not an option here the way it is for the ML
# stack: these are used by the app.
#
# This is what had been breaking the Intel build since 15 September.
# cryptography stopped publishing x86_64 macOS wheels at 49.0.0; the mirror
# asked for 50.0.1, pip fell back to a Rust source build under Rosetta, and
# maturin died on a Cargo lock-file version this machine's cargo cannot read.
# The release script did not check, so it signed and notarized the previous
# .app for a week.
#
# Before adding one, confirm the version actually resolves:
#   arch -x86_64 .venv-x86/bin/pip download --no-deps --only-binary=:all: \
#     -d /tmp/probe <name>==<version>
X86_PINS=(
  "cryptography==48.0.1"
)

echo "== 1/4  sanity =="
if ! arch -x86_64 /usr/bin/true 2>/dev/null; then
  echo "ERROR: Rosetta not usable. Run: softwareupdate --install-rosetta --agree-to-license" >&2
  exit 1
fi
if [ ! -x "$PY_UNIVERSAL" ]; then
  echo "ERROR: no python at $PY_UNIVERSAL. Set X86_PYTHON=/path/to/universal/python3.12" >&2
  exit 1
fi
if [ ! -f "frontend/dist/index.html" ]; then
  echo "ERROR: frontend/dist missing. Build it first (see BUILD_RELEASE.md B1)." >&2
  exit 1
fi

echo "== 2/4  x86_64 venv ($VENV) =="
if [ ! -d "$VENV" ]; then
  arch -x86_64 "$PY_UNIVERSAL" -m venv "$VENV"
fi
# Confirm the venv actually runs as x86_64 before installing a stack into it.
VENV_ARCH="$(arch -x86_64 "$VENV/bin/python" -c 'import platform;print(platform.machine())')"
if [ "$VENV_ARCH" != "x86_64" ]; then
  echo "ERROR: $VENV reports arch '$VENV_ARCH', expected x86_64." >&2
  exit 1
fi

echo "== 3/4  install locked x86_64 deps (mirrored from $ARM_VENV) =="
if [ ! -x "$ARM_VENV/bin/pip" ]; then
  echo "ERROR: $ARM_VENV not found. Build the native arm64 venv first (make install)." >&2
  exit 1
fi
# Lock = the arm64 closure, minus the editable project self and minus the
# no-x86-artifact packages. --no-deps installs exactly this set (wheels only,
# no re-resolution), so the docling/torch dependency conflict never arises.
"$ARM_VENV/bin/pip" freeze 2>/dev/null \
  | grep -E '^[A-Za-z0-9._-]+==' \
  | grep -viE '^irb[-_]explorer==' \
  | grep -viE "$DENY_RE" \
  > "$LOCK"
# Apply the Intel-only version holds over the mirrored versions.
for pin in "${X86_PINS[@]}"; do
  name="${pin%%==*}"
  if grep -qiE "^${name}==" "$LOCK"; then
    /usr/bin/sed -i '' -E "s/^${name}==.*/${pin}/I" "$LOCK"
    echo "  held $pin (no x86_64 macOS wheel at the arm64 version)"
  fi
done
echo "locked $(wc -l < "$LOCK" | tr -d ' ') packages (dropped: torch/torchvision/docling-parse)"


# Prove pip is actually runnable BEFORE trusting anything it reports.
#
# This script runs under `set -uo pipefail` without `-e`, so a failing pip is
# not fatal on its own — and that bit once. Moving the repo left every console
# script in $VENV/bin with a shebang pointing at the old absolute path, so
# `pip install` died with "posix_spawnp: No such file or directory", the
# install silently no-oped, and the build carried on against a stale venv. It
# surfaced ten minutes later as a frozen app missing a module, which is a long
# way from the cause.
if ! arch -x86_64 "$VENV/bin/pip" --version >/dev/null 2>&1; then
  echo "ERROR: $VENV/bin/pip is not runnable." >&2
  echo "  shebang: $(head -1 "$VENV/bin/pip" 2>/dev/null || echo '<unreadable>')" >&2
  echo "  Usually means the repo moved and the venv's launchers still point at" >&2
  echo "  the old path. Recreate it:  rm -rf $VENV && $0" >&2
  exit 1
fi

arch -x86_64 "$VENV/bin/pip" install --upgrade "pip==26.2" \
  || { echo "ERROR: pip self-upgrade failed" >&2; exit 1; }
# Prove the whole set is installable as WHEELS before installing any of it.
#
# Without this, the first package with no Intel wheel takes the build down
# inside a compiler, thousands of lines deep, naming a Cargo error rather than
# the dependency that moved. This names it, and it is the check that turns the
# next occurrence into a one-line diagnosis instead of a week of silently
# shipping an old build.
echo "== 3a/4  verify every locked package has an x86_64 wheel =="
if ! arch -x86_64 "$VENV/bin/pip" install --no-deps --only-binary=:all: \
     --dry-run -r "$LOCK" > /tmp/x86-lock-check.txt 2>&1; then
  echo "ERROR: the mirrored lock is not installable as wheels on x86_64." >&2
  grep -iE "No matching distribution|Could not find" /tmp/x86-lock-check.txt >&2 \
    || tail -20 /tmp/x86-lock-check.txt >&2
  echo "Add the offending package to X86_PINS at the top of this script," >&2
  echo "held at the newest version that still publishes an x86_64 macOS wheel." >&2
  exit 1
fi

arch -x86_64 "$VENV/bin/pip" install --no-deps -r "$LOCK" \
  || { echo "ERROR: locked dependency install failed" >&2; exit 1; }
# The de-id spaCy model is pinned by direct URL (not name==version), so it's not
# in the lock — install it explicitly. It MUST be bundled or Presidio tries to
# download a model at runtime and hangs de-id in the frozen app (see the spec).
# The wheel is py3-none-any (arch-independent), so the arm64 pin works as-is.
SM_REQ="$("$ARM_VENV/bin/pip" freeze 2>/dev/null | grep -iE '^en[_-]core[_-]web[_-]sm @ ' | head -1)"
if [ -z "$SM_REQ" ]; then
  SM_REQ="en_core_web_sm @ https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl"
fi
arch -x86_64 "$VENV/bin/pip" install --no-deps "$SM_REQ"
# The project itself, no deps (its runtime deps are already in the lock above).
arch -x86_64 "$VENV/bin/pip" install --no-deps -e .
# Fail early if PyInstaller didn't come through the lock.
arch -x86_64 "$VENV/bin/python" -c "import PyInstaller" 2>/dev/null \
  || { echo "ERROR: PyInstaller missing from lock — is it in the arm64 [dev] venv?" >&2; exit 1; }

echo "== 4/4  freeze x86_64 .app =="
rm -rf build-x86 dist-x86
IRB_TARGET_ARCH=x86_64 arch -x86_64 "$VENV/bin/pyinstaller" "VIA.spec" \
  --clean --noconfirm \
  --distpath dist-x86 --workpath build-x86

APP="dist-x86/VIA.app"
echo
echo "built: $APP"
lipo -archs "$APP/Contents/MacOS/VIA" 2>/dev/null \
  || file "$APP/Contents/MacOS/VIA"
echo "BUILD_INTEL_DONE"
