#!/bin/sh
# Puts the app where a package for Linux wants it. bin must have ffmpeg and ffprobe.
#
#   ./install.sh /usr               the package installs it there
#   ./install.sh /usr /tmp/package  the same, while the package is made in another folder
set -eu
prefix=$1 to=${2:-}$1
here=$(cd "$(dirname "$0")" && pwd)
app=$to/lib/audiothecary
mkdir -p "$app/bin" "$to/bin"
cd "$here/../.."
cp -r app.py converter LICENSE licenses "$app/"
# Only the lookup sources that the app may come with. The others in that folder stay out.
mkdir -p "$app/sources"
cp sources/index.json "$app/sources/"
for file in $(grep -o '[a-z0-9_]*\.py' sources/index.json); do
    cp "sources/$file" "$app/sources/"
done
find "$app" -name __pycache__ -prune -exec rm -r {} +
install -m755 bin/ffmpeg bin/ffprobe "$app/bin/"
echo "This app was installed, so it keeps its data in the folder of the user and not here." > "$app/installed"
printf '#!/bin/sh\nexec python3 %s/lib/audiothecary/app.py "$@"\n' "$prefix" > "$to/bin/audiothecary"
chmod 755 "$to/bin/audiothecary"
cd "$here"
install -Dm644 audiothecary.desktop -t "$to/share/applications/"
install -Dm644 io.github.rinkerbel.Audiothecary.metainfo.xml -t "$to/share/metainfo/"
install -Dm644 audiothecary.png -t "$to/share/icons/hicolor/256x256/apps/"
