#!/bin/sh
# Builds "YouTube Player.app" next to this script.
set -eu
cd "$(dirname "$0")"
APP="YouTube Player.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp AppIcon.icns "$APP/Contents/Resources/"
swiftc -O main.swift -o "$APP/Contents/MacOS/YouTubePlayer"
cat > "$APP/Contents/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>YouTube Player</string>
  <key>CFBundleIdentifier</key><string>local.youtubeplayer</string>
  <key>CFBundleExecutable</key><string>YouTubePlayer</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <!-- URL scheme only opens the app; no handler, so anything after :// is ignored. -->
  <key>CFBundleURLTypes</key><array><dict><key>CFBundleURLName</key><string>youtube-player</string><key>CFBundleURLSchemes</key><array><string>youtube-player</string></array></dict></array>
</dict></plist>
EOF
codesign --force --sign - --entitlements app.entitlements "$APP"
echo "Built $PWD/$APP"
