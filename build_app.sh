#!/bin/sh
set -eu
ROOT="$HOME/Автоматизация/agent-hud"
APP="$ROOT/ZEROUONE Brain HUD.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>ZEROUONE Brain HUD</string>
  <key>CFBundleDisplayName</key>
  <string>ZEROUONE Brain HUD</string>
  <key>CFBundleIdentifier</key>
  <string>local.zerouone.brain-hud</string>
  <key>CFBundleVersion</key>
  <string>1.0.0</string>
  <key>CFBundleShortVersionString</key>
  <string>1.0.0</string>
  <key>CFBundleExecutable</key>
  <string>ZEROUONE Brain HUD</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>LSMinimumSystemVersion</key>
  <string>14.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
</dict>
</plist>
PLIST

swiftc -O \
  -framework AppKit -framework WebKit -framework Foundation \
  "$ROOT/Sources/main.swift" \
  -o "$APP/Contents/MacOS/ZEROUONE Brain HUD"
codesign --force --deep --sign - "$APP"
echo "Built: $APP"
