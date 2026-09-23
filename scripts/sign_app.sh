#!/usr/bin/env bash
# Codesign the packaged macOS .app inside-out (nested Mach-O first, then the
# main executable + bundle with entitlements). Inside-out is more reliable for
# notarization than `codesign --deep`.
set -euo pipefail

cd "$(dirname "$0")/.."

ID="${SIGN_IDENTITY:-Developer ID Application: GLEN ALLEN FERGUSON (HP43XW323F)}"
APP="${APP_PATH:-dist/VIA.app}"
ENT="${ENTITLEMENTS:-entitlements.plist}"

echo "identity: $ID"
echo "app:      $APP"

echo "counting nested Mach-O…"
find "$APP/Contents" -type f \( -name "*.dylib" -o -name "*.so" \) | wc -l

echo "signing nested dylib/so (parallel)…"
find "$APP/Contents" -type f \( -name "*.dylib" -o -name "*.so" \) -print0 \
  | xargs -0 -P8 -I{} codesign --force --timestamp --options runtime -s "$ID" {}

# Nested EXECUTABLES get the entitlements too — dylibs above do not need them.
#
# A nested executable runs as its own process with its own code signature, so
# it does not inherit the host app's entitlements. Signed with `--options
# runtime` and nothing else, it gets the hardened runtime's restrictions and
# none of the permissions, which is strictly worse than not signing it at all.
#
# That broke branding extraction. Playwright drives a bundled `node`, and V8
# cannot allocate executable memory without `com.apple.security.cs.allow-jit`,
# so node died on startup with:
#
#     Fatal process out of memory: Failed to reserve virtual memory for CodeRange
#
# which surfaced to the analyst as "install a working browser". Nothing was
# wrong with the browser; node could not start to look for one.
#
# `-path` EXCLUDES the bundle's own main executable, and that is not tidiness.
# Handing `codesign` a path of the form `Foo.app/Contents/MacOS/Foo` does not
# sign one file — it signs THE BUNDLE, which requires every nested code object
# to be signed already. Doing that here, before the loop has finished, seals
# the app against a half-signed tree; the main executable is step 3's job,
# after everything below it.
#
# It was always wrong and it always passed, because `find` happened to reach
# the only other nested executable (`node`) first. Staging the headless
# browser added five more Mach-O files and the ordering luck ran out:
#
#     dist/VIA.app/Contents/MacOS/VIA: code object is not signed at all
#     In subcomponent: .../chrome-headless-shell-mac-arm64/v8_context_snapshot.arm64.bin
#
# `set -e` then killed the script mid-pass, the release script did not check,
# and an ad-hoc-signed .app went to Apple and came back Invalid.
echo "signing nested Mach-O executables (with entitlements)…"
find "$APP/Contents" -type f -perm +111 ! -name "*.dylib" ! -name "*.so" \
     ! -path "$APP/Contents/MacOS/*" -print0 \
  | while IFS= read -r -d '' f; do
      if file "$f" | grep -q "Mach-O"; then
        codesign --force --timestamp --options runtime \
          --entitlements "$ENT" -s "$ID" "$f" \
          || { echo "FAILED to sign nested executable: $f" >&2; exit 1; }
      fi
    done || exit 1

echo "signing main executable + bundle (with entitlements)…"
codesign --force --timestamp --options runtime --entitlements "$ENT" -s "$ID" \
  "$APP/Contents/MacOS/VIA"
codesign --force --timestamp --options runtime --entitlements "$ENT" -s "$ID" "$APP"

echo "verifying…"
codesign --verify --strict --verbose=2 "$APP" 2>&1 | tail -2
codesign -dvvv "$APP" 2>&1 | grep -iE "Authority=Developer ID Application|flags=|TeamIdentifier"
echo "SIGN_DONE"
