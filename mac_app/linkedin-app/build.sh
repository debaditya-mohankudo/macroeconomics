#!/bin/sh
# Builds "LinkedIn.app" next to this script.
set -eu
cd "$(dirname "$0")"
APP="LinkedIn.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp AppIcon.icns "$APP/Contents/Resources/"
swiftc -O main.swift -o "$APP/Contents/MacOS/LinkedIn"
cat > "$APP/Contents/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>LinkedIn</string>
  <key>CFBundleIdentifier</key><string>local.linkedin</string>
  <key>CFBundleExecutable</key><string>LinkedIn</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <!-- URL scheme only opens the app; no handler, so anything after :// is ignored. -->
  <key>CFBundleURLTypes</key><array><dict><key>CFBundleURLName</key><string>linkedin-app</string><key>CFBundleURLSchemes</key><array><string>linkedin-app</string></array></dict></array>
</dict></plist>
EOF
codesign --force --sign - --entitlements app.entitlements "$APP"
echo "Built $PWD/$APP"
