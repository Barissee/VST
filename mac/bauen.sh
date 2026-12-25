#!/bin/bash
# Baut VST.app aus VST.swift. Ohne Angabe wird nach ~/Applications installiert.
set -euo pipefail
cd "$(dirname "$0")"
ZIEL="${1:-$HOME/Applications/VST.app}"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
C="$TMP/VST.app/Contents"; mkdir -p "$C/MacOS" "$C/Resources"
swiftc -O -swift-version 5 -target "$(uname -m)-apple-macos14.0" VST.swift -o "$C/MacOS/VST"
cp App.icns "$C/Resources/"
cat > "$C/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>VST</string>
<key>CFBundleDisplayName</key><string>VST</string>
<key>CFBundleExecutable</key><string>VST</string>
<key>CFBundleIdentifier</key><string>local.vst.app</string>
<key>CFBundleIconFile</key><string>App</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.1</string>
<key>CFBundleVersion</key><string>2</string>
<key>CFBundleDevelopmentRegion</key><string>de</string>
<key>CFBundleLocalizations</key><array><string>de</string><string>tr</string><string>en</string></array>
<key>LSApplicationCategoryType</key><string>public.app-category.video</string>
<key>LSMinimumSystemVersion</key><string>14.0</string>
<key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
P
/usr/libexec/PlistBuddy -c "Add :VSTOrdner string $(cd .. && pwd)" "$C/Info.plist"
codesign --force --sign - "$TMP/VST.app"
mkdir -p "$(dirname "$ZIEL")"; rm -rf "$ZIEL"; ditto "$TMP/VST.app" "$ZIEL"
echo "Fertig: $ZIEL"
