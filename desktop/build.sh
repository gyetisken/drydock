#!/bin/sh
# Build Drydock.app.
#
#     ./desktop/build.sh              -> desktop/build/Drydock.app, self-contained
#     ./desktop/build.sh --thin       -> the window only, using an installed drydock
#     ./desktop/build.sh ~/Applications
#
# The default bundles a Python runtime and drydock inside the app, so
# somebody can drag it across and launch it without installing Python,
# uv or drydock first. About 110MB, and it takes a minute.
#
# `--thin` is the old behaviour: a window that finds whatever drydock is
# installed on the machine. Smaller, builds in seconds, and useful while
# working on drydock itself, because it picks up your checkout rather
# than a copy frozen at build time.
#
# What is NOT bundled: Claude Code. It has its own installer, its own
# updater and its own browser login, and a copy of it inside here would
# be a second one to sign in to. First-run setup detects it and says
# what to type.
#
# Needs the Xcode Command Line Tools (for swiftc) and, for the default,
# uv. Both of these are build-time only; neither is needed to run the
# result.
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
root=$(cd "$here/.." && pwd)

thin=no
out="$here/build"
for arg in "$@"; do
    case "$arg" in
        --thin) thin=yes ;;
        *) out=$arg ;;
    esac
done
app="$out/Drydock.app"

command -v swiftc >/dev/null 2>&1 || {
    echo "swiftc is not available. Install the Command Line Tools:" >&2
    echo "    xcode-select --install" >&2
    exit 1
}

echo "building Drydock.app${thin:+}"
rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"

swiftc -O \
    -target arm64-apple-macosx13.0 \
    -framework AppKit -framework WebKit \
    -o "$app/Contents/MacOS/Drydock" \
    "$here/Drydock.swift"

if [ "$thin" = "no" ]; then
    command -v uv >/dev/null 2>&1 || {
        echo "uv is needed to bundle the runtime. Either install it," >&2
        echo "    curl -LsSf https://astral.sh/uv/install.sh | sh" >&2
        echo "or build the window only with --thin." >&2
        exit 1
    }

    echo "  fetching a standalone Python"
    # python-build-standalone, which is built to be moved. A Homebrew or
    # system Python is not: it has its prefix compiled into it and stops
    # working the moment the bundle is dragged somewhere else.
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    uv python install 3.13 --install-dir "$tmp" >/dev/null 2>&1
    runtime=$(find "$tmp" -maxdepth 1 -type d -name "cpython-3.13*" | head -1)
    [ -n "$runtime" ] || { echo "could not fetch a Python" >&2; exit 1; }
    cp -R "$runtime" "$app/Contents/Resources/python"

    echo "  installing drydock into the bundle"
    # `--target` rather than a virtual environment. A venv's `bin/python`
    # is a symlink to wherever it was made and its console scripts carry
    # absolute shebangs, so a venv inside a bundle works until the bundle
    # moves - measured, and it broke on the first copy. A plain directory
    # on PYTHONPATH has no path in it anywhere.
    uv pip install \
        --python "$app/Contents/Resources/python/bin/python3.13" \
        --target "$app/Contents/Resources/lib" \
        --quiet "$root" >/dev/null

    cp "$here/launch.py" "$app/Contents/Resources/launch.py"

    # Caches are a third of the weight and are rebuilt on demand.
    find "$app/Contents/Resources/lib" -name "__pycache__" -type d \
        -exec rm -rf {} + 2>/dev/null || true
fi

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

# Ad-hoc, and deep so the bundled interpreter and its extension modules
# are covered too. Good enough to run here; see the note at the top.
codesign --force --deep --sign - --timestamp=none "$app" >/dev/null 2>&1 || {
    echo "warning: could not sign the bundle; it may not launch" >&2
}

size=$(du -sh "$app" | cut -f1)
echo "built $app  ($size)"
echo
echo "  open $app"
echo
if [ "$thin" = "yes" ]; then
    echo "This is the thin build: it needs drydock installed on the machine."
else
    echo "This carries its own Python and drydock. It still needs Claude Code,"
    echo "which has its own installer and login; the app says so on first run."
fi
echo "Signed ad-hoc: it runs on this machine only. Handing it to somebody"
echo "else needs a Developer ID and notarisation."
