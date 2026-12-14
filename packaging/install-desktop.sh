#!/usr/bin/env sh
# Register Borel with the desktop: menu entry, icon and the .borel file type.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
icons="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor"
mime="${XDG_DATA_HOME:-$HOME/.local/share}/mime/packages"

mkdir -p "$apps" "$mime" "$icons/scalable/apps"
sed "s|^Exec=borel|Exec=$here/../borel|" "$here/org.borel.Borel.desktop" > "$apps/org.borel.Borel.desktop"
cp "$here/org.borel.Borel.xml" "$mime/"
cp "$here/../assets/org.borel.Borel.svg" "$icons/scalable/apps/" 2>/dev/null || true

command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$apps" || true
command -v update-mime-database >/dev/null 2>&1 && update-mime-database "${XDG_DATA_HOME:-$HOME/.local/share}/mime" || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t "$icons" || true
echo "Borel registered. It should now appear in your application menu."
