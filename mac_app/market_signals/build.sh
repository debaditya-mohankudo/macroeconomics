#!/bin/sh
# Builds "Market Signals.app" next to this script. The app reads this checkout.
set -eu
cd "$(dirname "$0")"
REPO="$(cd ../.. && pwd)"
APP="Market Signals.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp AppIcon.icns "$APP/Contents/Resources/"
swiftc -O -parse-as-library main.swift -o "$APP/Contents/MacOS/MarketSignals"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Market Signals</string>
  <key>CFBundleIdentifier</key><string>local.marketsignals</string>
  <key>CFBundleExecutable</key><string>MarketSignals</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>RepoPath</key><string>$REPO</string>
</dict></plist>
PLIST
codesign --force --sign - "$APP"
echo "Built $PWD/$APP"
