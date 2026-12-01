#!/bin/sh
# Build Drydock.app from Drydock.swift.
#
#     ./desktop/build.sh            -> desktop/build/Drydock.app
#     ./desktop/build.sh ~/Applications
#
# Needs the Xcode Command Line Tools, which also supply the git that
# drydock requires, so this is not a new dependency on a machine that can
# already run it.
#
# The bundle carries no App Sandbox entitlement, on purpose. drydock
# proves its filesystem boundary by running `sandbox-exec` itself, and a
# sandboxed process cannot; it also has to read whichever repository
# somebody points it at. So this runs with the permissions of the person
# who launched it, exactly as the command line does.
#
# It is signed ad-hoc, which is enough for the machine that built it and
# is not enough to hand to anybody else - Gatekeeper will stop a copied
# bundle. Distributing this needs an Apple Developer ID certificate and
# notarisation, neither of which this repository has.

set -eu

here=$(cd "$(dirname "$0")" && pwd)
out=${1:-"$here/build"}
app="$out/Drydock.app"

command -v swiftc >/dev/null 2>&1 || {
    echo "swiftc is not available. Install the Command Line Tools:" >&2
    echo "    xcode-select --install" >&2
    exit 1
}

echo "building Drydock.app"
rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"

swiftc -O \
    -target arm64-apple-macosx13.0 \
    -framework AppKit -framework WebKit \
    -o "$app/Contents/MacOS/Drydock" \
    "$here/Drydock.swift"

cat > "$app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Drydock</string>
  <key>CFBundleDisplayName</key><string>Drydock</string>
  <key>CFBundleIdentifier</key><string>dev.gyetisken.drydock</string>
  <key>CFBundleExecutable</key><string>Drydock</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <!-- The office is served from 127.0.0.1 over plain http, which is the
       whole point of it being local. This allows that one host and
       nothing else. -->
  <key>NSAppTransportSecurity</key>
  <dict>
    <key>NSExceptionDomains</key>
    <dict>
      <key>127.0.0.1</key>
      <dict>
        <key>NSExceptionAllowsInsecureHTTPLoads</key><true/>
      </dict>
    </dict>
  </dict>
</dict>
</plist>
PLIST

if [ -f "$here/icon.icns" ]; then
    cp "$here/icon.icns" "$app/Contents/Resources/Drydock.icns"
    /usr/libexec/PlistBuddy -c "Add :CFBundleIconFile string Drydock.icns" \
        "$app/Contents/Info.plist" >/dev/null 2>&1 || true
fi

# Ad-hoc. Good enough to run here; see the note at the top of this file.
codesign --force --sign - --timestamp=none "$app" >/dev/null 2>&1 || {
    echo "warning: could not sign the bundle; it may not launch" >&2
}

echo "built $app"
echo
echo "  open $app"
echo
echo "This bundle is signed ad-hoc and will run on this machine only."
echo "Handing it to somebody else needs a Developer ID and notarisation."
