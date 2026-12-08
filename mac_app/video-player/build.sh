#!/bin/sh
# Builds "Video Player.app" next to this script. Needs Homebrew's mpv (libmpv).
set -eu
cd "$(dirname "$0")"
APP="Video Player.app"
BREW="$(brew --prefix)"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp AppIcon.icns "$APP/Contents/Resources/"
swiftc -O main.swift -import-objc-header bridge.h -Xcc -I"$BREW/include" -Xcc -DGL_SILENCE_DEPRECATION \
  -L"$BREW/lib" -lmpv -o "$APP/Contents/MacOS/VideoPlayer"
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Video Player</string>
  <key>CFBundleIdentifier</key><string>local.videoplayer</string>
  <key>CFBundleExecutable</key><string>VideoPlayer</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <!-- Lets Finder offer "Open With". Rank Alternate: never takes over as default. -->
  <key>CFBundleDocumentTypes</key><array><dict>
    <key>CFBundleTypeName</key><string>Video</string>
    <key>CFBundleTypeRole</key><string>Viewer</string>
    <key>LSHandlerRank</key><string>Alternate</string>
    <key>LSItemContentTypes</key><array><string>public.movie</string><string>public.folder</string></array>
    <key>CFBundleTypeExtensions</key><array>
      <string>mkv</string><string>webm</string><string>avi</string><string>flv</string><string>wmv</string>
      <string>ogv</string><string>ts</string><string>m2ts</string><string>vob</string><string>rmvb</string>
    </array>
  </dict></array>
  <!-- URL scheme only opens the app; anything that is not a file URL is ignored (links are only taken from Open URL). -->
  <key>CFBundleURLTypes</key><array><dict><key>CFBundleURLName</key><string>video-player</string><key>CFBundleURLSchemes</key><array><string>video-player</string></array></dict></array>
</dict></plist>
PLIST
codesign --force --sign - --entitlements app.entitlements "$APP"
echo "Built $PWD/$APP"
