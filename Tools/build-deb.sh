#!/bin/sh
# Hace el .deb y lo deja en ~/Documentos/Software (sólo el último).
set -e
cd "$(dirname "$0")/.."
python3 pruebas/probar.py
V=$(python3 -c "import mapasign; print(mapasign.VERSION)")
D=$(mktemp -d); trap 'rm -rf "$D"' EXIT; chmod 755 "$D"
install -Dm644 -t "$D/usr/share/mapas-ign/mapasign" mapasign/*.py
install -Dm755 mapas-ign "$D/usr/bin/mapas-ign"
install -Dm644 -t "$D/usr/share/applications" datos/*.desktop
install -Dm644 -t "$D/usr/share/icons/hicolor/scalable/apps" datos/*.svg
mkdir -p "$D/DEBIAN"
cat > "$D/DEBIAN/control" <<C
Package: mapas-ign
Version: $V
Architecture: all
Maintainer: Bruno Altamirano <baltamir1978@users.noreply.github.com>
Depends: python3 (>= 3.11), python3-gi, python3-gi-cairo, python3-cairo, python3-pil, python3-requests, gir1.2-gtk-4.0, gir1.2-adw-1 (>= 1.7)
Section: science
Priority: optional
Description: Ver, guardar e imprimir los mapas del IGN
 Mapas topográficos, ortofoto y callejero del Instituto Geográfico Nacional,
 con zonas guardadas para usar sin conexión e impresión a escala en A4 y A3.
C
S="$HOME/Documentos/Software"; mkdir -p "$S"
dpkg-deb --root-owner-group -b "$D" "$D.deb" >/dev/null
rm -f "$S"/mapas-ign_*_all.deb
install -m644 "$D.deb" "$S/mapas-ign_${V}_all.deb"; rm -f "$D.deb"
echo "$S/mapas-ign_${V}_all.deb"
