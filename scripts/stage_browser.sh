#!/usr/bin/env bash
# Stage the headless browser the branding wizard needs INSIDE the .app.
#
# Until 2026-09-22 the bundle carried Playwright's node driver but no browser,
# and the wizard downloaded ~90 MB on first use. That is a defensible trade for
# a feature used once during setup and a bad one on a machine somebody is being
# shown the product on: a fresh install answered "needs a headless browser"
# instead of extracting anything, and the newer bundle wanted a newer Chromium
# than the machine happened to have, so even a previously-working demo machine
# failed. The download path stays — see `resolve_browsers_path` — but it is now
# the fallback rather than the only route.
#
# Only `chrome-headless-shell` is staged, never full Chromium. Since Playwright
# 1.49 a headless launch opens the shell, `render_page` never launches headed,
# and the shell is ~195 MB against full Chromium's ~356 MB. `_LAUNCHED_BROWSER`
# in `src/branding/browser_install.py` is the same decision stated in code, and
# the two have to move together.
#
# The REVISION IS NOT PINNED HERE. It is read from the building venv's own
# `browsers.json`, because the two builds resolve different Playwright versions
# (arm64 1.63 wants build 1243; Intel is held at 1.62 and wants 1234) and a
# constant in this file would be wrong for one of them on the next upgrade.
#
#   APP_PATH=dist/VIA.app VENV=.venv ARCH=arm64 bash scripts/stage_browser.sh
set -euo pipefail

cd "$(dirname "$0")/.."

APP="${APP_PATH:?APP_PATH is required}"
VENV="${VENV:-.venv}"
ARCH="${ARCH:-$(uname -m)}"

# Rosetta is not enough, and finding that out is what the arch check below is
# for. Playwright decides which build to download inside its NODE driver, and
# `arch -x86_64` on the python process does not reach that child — so the
# Intel build downloaded an arm64 shell, which launches on this machine and on
# no customer's. `PLAYWRIGHT_HOST_PLATFORM_OVERRIDE` is the driver's own way to
# say "fetch for that platform, not this one". Rosetta stays, because the venv
# is x86_64 and its python will not start otherwise.
run() { if [ "$ARCH" = x86_64 ]; then arch -x86_64 "$@"; else "$@"; fi; }

#
# The override is set for the Intel build ONLY. Playwright's host-platform
# tokens are OS-versioned — `mac26-arm64`, `mac26` — and the bare `mac-arm64`
# it also knows is a legacy value its download table no longer carries
# ("Playwright does not support chromium-headless-shell on mac-arm64"). On
# arm64 the driver computes the right token by itself and is left to; on
# x86_64 the same token minus the arch suffix is what an Intel Mac reports.
case "$ARCH" in
  arm64)
    want="chrome-headless-shell-mac-arm64"
    ;;
  x86_64)
    want="chrome-headless-shell-mac-x64"
    export PLAYWRIGHT_HOST_PLATFORM_OVERRIDE="mac$(sw_vers -productVersion | cut -d. -f1)"
    echo "[browser] host platform override: $PLAYWRIGHT_HOST_PLATFORM_OVERRIDE"
    ;;
  *) echo "[browser] ERROR: unsupported arch $ARCH" >&2; exit 1 ;;
esac

revision="$(run "$VENV/bin/python" - <<'PY'
import json, pathlib, playwright, sys
manifest = pathlib.Path(playwright.__file__).parent / "driver/package/browsers.json"
data = json.loads(manifest.read_text())
rev = [e["revision"] for e in data["browsers"] if e["name"] == "chromium-headless-shell"]
if len(rev) != 1:
    sys.exit(f"expected exactly one chromium-headless-shell entry, got {rev}")
print(rev[0])
PY
)"
dir_name="chromium_headless_shell-${revision}"

# Per-arch cache. The two builds can want the SAME revision number while
# needing different binaries, so one shared directory would silently stage an
# arm64 shell into the Intel app.
cache="build/playwright-browsers-${ARCH}"
mkdir -p "$cache"

if [ ! -d "$cache/$dir_name" ]; then
  echo "[browser] downloading $dir_name for $ARCH"
  PLAYWRIGHT_BROWSERS_PATH="$PWD/$cache" \
    run "$VENV/bin/python" -m playwright install chromium-headless-shell
fi
[ -d "$cache/$dir_name" ] || { echo "[browser] ERROR: $cache/$dir_name missing after install" >&2; exit 1; }

# The shell binary must be for the architecture we are building, or branding
# fails only on the customer's machine. Playwright names the directory after
# the platform it downloaded for, so this is the cheapest thing to check — and
# it is the check that caught the override being necessary in the first place.
[ -d "$cache/$dir_name/$want" ] || {
  echo "[browser] ERROR: $dir_name holds [$(ls "$cache/$dir_name" | tr '\n' ' ')]" \
       "— expected $want for $ARCH" >&2
  exit 1
}
# Belt and braces: the directory name is Playwright's claim, `file` is the fact.
file "$cache/$dir_name/$want/chrome-headless-shell" | grep -q "$ARCH" || {
  echo "[browser] ERROR: staged shell is not $ARCH:" \
       "$(file "$cache/$dir_name/$want/chrome-headless-shell")" >&2
  exit 1
}

# Staged as an ARCHIVE, not as a directory tree, and this is not a size
# optimisation — it is the only layout that signs.
#
# `codesign` treats a directory inside a bundle that contains Mach-O binaries
# as nested code, and nested code has to be a proper bundle: a .framework, a
# .app, a dylib. Chrome's headless shell is none of those, it is a loose
# directory of one executable, four dylibs and a dozen data files. Sealing the
# app over it fails on whichever plain file codesign reaches first:
#
#     dist/VIA.app/Contents/MacOS/VIA: code object is not signed at all
#     In subcomponent: .../chrome-headless-shell-mac-arm64/headless_lib_data.pak
#
# Signing the Mach-O files individually does not help; the enclosing directory
# is still not a code object anything can express. Electron solves this by
# shipping Chromium AS a framework, which is not a shape Playwright's download
# comes in.
#
# A zip is inert data. It seals as an ordinary resource, notarizes without
# comment, and halves what the .dmg carries. `ensure_browser_from_bundle()`
# expands it into the writable per-user directory on first run — once, in a
# few seconds, with nothing fetched.
#
# `ditto -c -k --sequesterRsrc --keepParent` because the executable bit has to
# survive the round trip. Without it `chrome-headless-shell` arrives unrunnable
# and the failure reads as a missing browser.
#
# Into `Contents/Resources`, symlinked from `Contents/Frameworks` — which is
# not a detail, it is the layout Apple enforces and the one PyInstaller
# already follows for every data tree it bundles (`corpus`, `alembic`,
# `frontend/dist` are all real directories under Resources with a symlink in
# Frameworks; only Mach-O code is real in Frameworks). Data placed directly
# in Frameworks is treated as nested code that must carry its own signature,
# and codesign refuses the whole bundle over it:
#
#     dist/VIA.app/Contents/MacOS/VIA: code object is not signed at all
#     In subcomponent: .../ms-playwright/chromium_headless_shell-1243.zip
#
# `resource_root()` returns `_MEIPASS`, which IS `Contents/Frameworks`, so it
# reaches the archive through the symlink and nothing in the app has to know
# any of this.
res="$APP/Contents/Resources/ms-playwright"
dest="$APP/Contents/Frameworks/ms-playwright"
rm -rf "$res" "$dest"
mkdir -p "$res"
ditto -c -k --sequesterRsrc --keepParent "$cache/$dir_name" "$res/$dir_name.zip"
ln -sfn "../Resources/ms-playwright" "$dest"

# Prove the round trip here, where the build can still fail, rather than on a
# customer's machine. An archive that expands without the executable bit is
# indistinguishable from a working one until something tries to launch it.
probe="$(mktemp -d)"
ditto -x -k "$res/$dir_name.zip" "$probe"
[ -x "$probe/$dir_name/$want/chrome-headless-shell" ] || {
  echo "[browser] ERROR: the staged archive expands without an executable shell" >&2
  rm -rf "$probe"; exit 1; }
rm -rf "$probe"

echo "[browser] staged $dir_name.zip ($(du -sh "$res/$dir_name.zip" | cut -f1)) into $res"
