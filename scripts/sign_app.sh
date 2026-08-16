#!/usr/bin/env bash
# Codesign the packaged macOS .app inside-out (nested Mach-O first, then the
# main executable + bundle with entitlements). Inside-out is more reliable for
# notarization than `codesign --deep`.
set -euo pipefail

cd "$(dirname "$0")/.."

ID="${SIGN_IDENTITY:-Developer ID Application: GLEN ALLEN FERGUSON (HP43XW323F)}"
APP="${APP_PATH:-dist/IRB Explorer.app}"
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
echo "signing nested Mach-O executables (with entitlements)…"
find "$APP/Contents" -type f -perm +111 ! -name "*.dylib" ! -name "*.so" -print0 \
  | while IFS= read -r -d '' f; do
      if file "$f" | grep -q "Mach-O"; then
        codesign --force --timestamp --options runtime \
          --entitlements "$ENT" -s "$ID" "$f"
      fi
    done

echo "signing main executable + bundle (with entitlements)…"
codesign --force --timestamp --options runtime --entitlements "$ENT" -s "$ID" \
  "$APP/Contents/MacOS/IRB Explorer"
codesign --force --timestamp --options runtime --entitlements "$ENT" -s "$ID" "$APP"

echo "verifying…"
codesign --verify --strict --verbose=2 "$APP" 2>&1 | tail -2
codesign -dvvv "$APP" 2>&1 | grep -iE "Authority=Developer ID Application|flags=|TeamIdentifier"
echo "SIGN_DONE"
