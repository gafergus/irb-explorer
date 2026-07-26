#!/usr/bin/env bash
# Submit the signed .app to Apple's notary service, wait, then staple the
# ticket so it opens offline without a Gatekeeper prompt.
set -euo pipefail

cd "$(dirname "$0")/.."

APP="${APP_PATH:-dist/IRB Explorer.app}"
PROFILE="${NOTARY_PROFILE:-irb-notary}"
# Derive the submission zip from the app path so parallel arm64 + x86_64 runs
# don't clobber a shared file (dist/…zip vs dist-x86/…zip). Overridable.
ZIP="${NOTARY_ZIP:-${APP%.app}-notarize.zip}"

echo "zipping app for submission…"
rm -f "$ZIP"
ditto -c -k --keepParent "$APP" "$ZIP"

echo "submitting to Apple notary (waits; can take 5–20 min)…"
xcrun notarytool submit "$ZIP" --keychain-profile "$PROFILE" --wait --timeout 45m 2>&1 \
  | grep -aiE "^  id:|status:|message:" | tail -6

echo "stapling ticket…"
xcrun stapler staple "$APP" 2>&1 | tail -2
xcrun stapler validate "$APP" 2>&1 | tail -1

echo "gatekeeper assessment…"
spctl -a -vvv -t exec "$APP" 2>&1 | tail -2
echo "NOTARIZE_APP_DONE"
