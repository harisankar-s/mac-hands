#!/bin/bash
# Builds "Mac Hands.app" in the project folder, only when its source changed:
# every rebuild makes macOS forget the permissions you gave the app.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
app="$root/Mac Hands.app"

want="$(cat "$here/main.swift" "$here/Label.swift" "$here/HUD.swift" "$here/Info.plist" | shasum -a 256 | cut -d' ' -f1)"
have="$(cat "$app/Contents/Resources/source.sha256" 2>/dev/null || true)"
if [ "$want" = "$have" ] && codesign --verify "$app" 2>/dev/null; then
  echo "Mac Hands.app is up to date"
  exit 0
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
new="$tmp/Mac Hands.app"
mkdir -p "$new/Contents/MacOS" "$new/Contents/Resources"
swiftc -O -swift-version 5 -target arm64-apple-macos14.0 \
  -o "$new/Contents/MacOS/MacHands" "$here/main.swift" "$here/Label.swift" "$here/HUD.swift"
cp "$here/Info.plist" "$new/Contents/Info.plist"
echo "$want" > "$new/Contents/Resources/source.sha256"
codesign --force --sign - "$new"

rm -rf "$app"
ditto "$new" "$app"
echo "Built Mac Hands.app"
if [ -n "$have" ]; then
  echo "The app changed, so macOS will ask for its permissions again."
fi
