#!/bin/bash
# Pack "BioQL Studio.app" into the disk image that other people install.
#
#   app/macos/dmg.sh <output-dir>      (a folder of its own: build.sh deletes the app inside it)
#
# The image is SOURCE-FREE. The Python is compiled (build.sh, BIOQL_SOURCE_FREE=1) and no .py file travels. No
# credential is in it: a person types the BioQL server's address, user and password into Studio's Server Health
# page, and they are kept 0600 under that person's own home and sent only over HTTPS.
#
# Compiled Python is not secrecy: it can be decompiled with effort. What protects BioQL is that the engine never
# leaves the server. The window's JavaScript ships as text, because the window is what a person looks at.
#
# Needs Python 3.14 on this Mac, because bytecode is tied to one minor version and the app runs on that interpreter.
# Nothing is downloaded. The image is NOT notarized: the signature is ad-hoc. See app/dmg.md.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
OUT="${1:?usage: dmg.sh <output-dir>  (a folder of its own)}"
PY="/opt/homebrew/opt/python@3.14/bin/python3.14"
[ -x "$PY" ] || { echo "Python 3.14 is needed to compile the app: $PY"; exit 1; }
VERSION="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$ROOT/app/__init__.py" | head -1)"
[ -n "$VERSION" ] || { echo "could not read VERSION from app/__init__.py"; exit 1; }

export BIOQL_SOURCE_FREE=1
export BIOQL_PYTHON="$PY"
bash "$HERE/build.sh" "$OUT"                      # gated: set -e stops here if the build fails
APP="$OUT/BioQL Studio.app"
[ -d "$APP" ] || { echo "the build produced no app"; exit 1; }

STAGE="$OUT/stage"
DMG="$OUT/BioQL-Studio-$VERSION.dmg"
rm -rf "$STAGE" "$DMG"
mkdir -p "$STAGE"
ditto "$APP" "$STAGE/BioQL Studio.app"            # ditto, not cp: it keeps the signature intact
ln -s /Applications "$STAGE/Applications"

cat > "$STAGE/Read me first.txt" <<TXT
BioQL Studio $VERSION

Drag "BioQL Studio" onto the Applications folder beside it, then open it from Applications.

THIS COPY IS NOT NOTARIZED.
It is signed ad-hoc, which satisfies macOS only on the Mac that built it. On any other Mac the first open is refused:
open System Settings > Privacy & Security, find the message about "BioQL Studio", and choose "Open Anyway".

What it needs:
  - macOS 13 or later, on Apple Silicon.
  - Python 3.14 on the Mac (brew install python@3.14). The app runs on that interpreter; none is bundled.
  - Claude Code installed and signed in (\`claude\`). Studio has one brain and this is it.
  - A BioQL server address, a user name and a password from your administrator. Open Server Health in Studio and
    type them in. Until you do, Studio looks for BioQL on this Mac and finds nothing.

What it does on your Mac:
  - It listens on 127.0.0.1:7810 and nowhere else, with a per-install token kept 0600 in
    ~/Library/Application Support/BioQL Studio.
  - It sends each call to the BioQL server you saved, with your password, over HTTPS. It never sends a password over
    plain HTTP to any machine other than this one, and it does not follow redirects with the password.
  - Every call is written to a hash-chained record in that same folder. Editing an entry breaks the verification.
  - Its log is ~/Library/Logs/BioQL Studio.log.

Molevera · BioQL Studio $VERSION
TXT

hdiutil create -volname "BioQL Studio $VERSION" -srcfolder "$STAGE" -ov -format UDZO -quiet "$DMG"
rm -rf "$STAGE"

# Verify the image, not the folder it was made from: mount it read-only and check the copy inside it. Nothing is
# launched from the image.
MNT="$(mktemp -d)"
EMPTY="$(mktemp -d)"
hdiutil attach "$DMG" -readonly -nobrowse -noautoopen -mountpoint "$MNT" -quiet
trap 'hdiutil detach "$MNT" -quiet >/dev/null 2>&1 || true; rm -rf "$MNT" "$EMPTY"' EXIT
IN="$MNT/BioQL Studio.app"
codesign --verify --deep --strict "$IN"
[ -f "$IN/Contents/Resources/AppIcon.icns" ] || { echo "the image has no icon"; exit 1; }
[ -f "$MNT/Read me first.txt" ] || { echo "the image has no read-me"; exit 1; }
PYS="$(find "$IN" -name '*.py' | wc -l | tr -d ' ')"
[ "$PYS" = 0 ] || { echo "the image still carries $PYS .py files"; exit 1; }
[ ! -e "$IN/Contents/Resources/bioql-studio/SOURCE-SHA256.txt" ] || { echo "a source manifest is in the image"; exit 1; }
# The copy inside the image imports from an empty HOME and a minimal PATH, the way a new Mac would run it.
env -i HOME="$EMPTY" PATH=/usr/bin:/bin:/usr/sbin:/sbin "$PY" -c \
  "import sys; sys.path.insert(0, '$IN/Contents/Resources/bioql-studio'); import studio, app; print('imports ok')"
echo "the copy inside the image is signed, carries its icon and read-me, has no .py, and imports on an empty HOME"

echo "packed: $DMG"
shasum -a 256 "$DMG"
