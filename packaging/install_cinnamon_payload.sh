#!/usr/bin/env bash
# Safeer Cinnamon payload: the desktop look and the Safeer workspace for Linux Mint Cinnamon (derived from CBlue),
# Safeer wallpapers, the Plank dock theme, the layout chooser, the safeer-cinnamon command and the boot/login look.
# Since 12. 10. 2026 it ships inside the single safeer-os package (build_os_deb.sh): one download, one install,
# one update. Installing changes nothing until the user opens "Safeer Cinnamon" in the menu and picks a layout.
#
#   install_cinnamon_payload.sh DESTINATION_ROOT        (files go to DESTINATION_ROOT/usr/...)
set -euo pipefail
KOREN="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT="${1:?Usage: install_cinnamon_payload.sh DESTINATION_ROOT}"
T="$KOREN/packaging/tema-cinnamon"

mkdir -p "$ROOT/usr/share/themes" "$ROOT/usr/bin" "$ROOT/usr/share/applications" \
         "$ROOT/usr/share/safeer-cinnamon/plank" "$ROOT/usr/share/backgrounds/safeer" \
         "$ROOT/usr/share/cinnamon-background-properties" "$ROOT/usr/share/doc/safeer-cinnamon" \
         "$ROOT/usr/share/plymouth/themes/safeer" "$ROOT/usr/lib/safeer-cinnamon" "$ROOT/usr/share/polkit-1/actions"
cp -a "$T/Safeer-Cinnamon" "$T/Safeer-Cinnamon-Kontrast" "$ROOT/usr/share/themes/"
# Tema ikon Safeer-Papirus-Dark: Papirus-Dark z ikonami stanja posodobitev, ki niso scit (tools/ikone_posodobitev.py;
# lastnik, 17. 10. 2026: uporabnik je Papirusov scit posodobitev imel za Safeer Scit). Brez predpomnilnika ikon: paket ga
# ob odstranitvi ne bi pobrisal, zastarel predpomnilnik pa bi skril ikone.
mkdir -p "$ROOT/usr/share/icons"
for IKT in Safeer-Papirus-Dark Safeer-Mint-Y-Blue; do
    cp -a "$T/ikone/$IKT" "$ROOT/usr/share/icons/"
    find "$ROOT/usr/share/icons/$IKT" -type d -exec chmod 755 {} +
    find "$ROOT/usr/share/icons/$IKT" -type f -exec chmod 644 {} +
done
# Applet Safeer Miska (miska v pultu: nastavitve in baterija brezzicne miske), dodan ob vklopu postavitve.
mkdir -p "$ROOT/usr/share/cinnamon/applets"
cp -a "$T/appleti/miska@safeer.si" "$ROOT/usr/share/cinnamon/applets/"
chmod 644 "$ROOT/usr/share/cinnamon/applets/miska@safeer.si/"*
# Obvestila: kopija appleta obvestil Cinnamona s popravkom (prazen seznam ob stevilu obvestil), glej safeer-cinnamon obvestila.
cp -a "$T/appleti/obvestila@safeer.si" "$ROOT/usr/share/cinnamon/applets/"
find "$ROOT/usr/share/cinnamon/applets/obvestila@safeer.si" -type d -exec chmod 755 {} +
find "$ROOT/usr/share/cinnamon/applets/obvestila@safeer.si" -type f -exec chmod 644 {} +
# Popravljen Mintov applet porabe: zunaj map Cinnamona, vklopi ga safeer-cinnamon (poraba) samo ob znanem izvirniku.
cp -a "$T/popravki" "$ROOT/usr/share/safeer-cinnamon/"
find "$ROOT/usr/share/safeer-cinnamon/popravki" -type d -exec chmod 755 {} +
install -D -m 644 "$T/safeer-cinnamon-poraba.desktop" "$ROOT/etc/xdg/autostart/safeer-cinnamon-poraba.desktop"
# Razsiritev Muffin/Cinnamon Safeer Prostori (Mission Control: zivi kloni oken, trak prostorov, varen zgornji rob).
mkdir -p "$ROOT/usr/share/cinnamon/extensions"
cp -a "$T/razsiritve/prostori@safeer.si" "$ROOT/usr/share/cinnamon/extensions/"
find "$ROOT/usr/share/cinnamon/extensions/prostori@safeer.si" -type d -exec chmod 755 {} +
find "$ROOT/usr/share/cinnamon/extensions/prostori@safeer.si" -type f -exec chmod 644 {} +
# Obrobe oken rise Mint-Y (kot pri vseh Mintovih temah): barve vzame iz nase teme GTK (wm_bg, wm_title,
# selected_bg_color ...), zato so v paleti Safeer. GTK 2 prevzamemo od Mint-Y-Dark-Blue.
for tema in Safeer-Cinnamon Safeer-Cinnamon-Kontrast; do
    ln -s /usr/share/themes/Mint-Y/metacity-1 "$ROOT/usr/share/themes/$tema/metacity-1"
    ln -s /usr/share/themes/Mint-Y-Dark-Blue/gtk-2.0 "$ROOT/usr/share/themes/$tema/gtk-2.0"
done
install -m 755 "$T/safeer-cinnamon" "$ROOT/usr/bin/safeer-cinnamon"
install -m 755 "$T/izbira" "$ROOT/usr/lib/safeer-cinnamon/izbira"
# Varen ponovni zagon (Ctrl+Alt+Esc najvec enkrat na 20 s); safeer-cinnamon ga ob vklopu postavi namesto Mintovega.
install -m 755 "$T/varen-ponovni-zagon" "$ROOT/usr/lib/safeer-cinnamon/varen-ponovni-zagon"
install -m 644 "$T/plank/dock.theme" "$ROOT/usr/share/safeer-cinnamon/plank/dock.theme"
install -m 644 "$T"/ozadje/*.jpg "$T/ozadje/safeer-gore-3840x2160.png" "$T/ozadje/safeer-gore-16-9.svg" "$ROOT/usr/share/backgrounds/safeer/"
install -m 644 "$T/safeer-cinnamon-ozadje.xml" "$ROOT/usr/share/cinnamon-background-properties/safeer-cinnamon.xml"
install -m 644 "$T/safeer-cinnamon-vklopi.desktop" "$ROOT/usr/share/applications/safeer-cinnamon.desktop"
install -m 644 "$T/safeer-cinnamon-izklopi.desktop" "$ROOT/usr/share/applications/safeer-cinnamon-izklopi.desktop"
install -m 644 "$T/COPYING" "$ROOT/usr/share/doc/safeer-cinnamon/copyright"
# Safeer od vklopa: zagonski zaslon (Plymouth) in pomocnik, ki ga in prijavni zaslon vklopi sele na uporabnikovo
# zahtevo (safeer-cinnamon --od-vklopa, skrbnisko geslo prek pkexec). Namestitev paketa sama ne spremeni nicesar.
install -m 644 "$T"/plymouth/safeer/* "$ROOT/usr/share/plymouth/themes/safeer/"
install -m 755 "$T/od-vklopa" "$ROOT/usr/lib/safeer-cinnamon/od-vklopa"
install -m 644 "$T/si.safeer.cinnamon.od-vklopa.policy" "$ROOT/usr/share/polkit-1/actions/si.safeer.cinnamon.od-vklopa.policy"
install -m 644 "$T/safeer-cinnamon-od-vklopa.desktop" "$ROOT/usr/share/applications/safeer-cinnamon-od-vklopa.desktop"
install -m 644 "$T/safeer-cinnamon-od-vklopa-izklopi.desktop" "$ROOT/usr/share/applications/safeer-cinnamon-od-vklopa-izklopi.desktop"
find "$ROOT/usr/share/themes/Safeer-Cinnamon" "$ROOT/usr/share/themes/Safeer-Cinnamon-Kontrast" \
     "$ROOT/usr/share/safeer-cinnamon" "$ROOT/usr/share/backgrounds/safeer" "$ROOT/usr/share/plymouth/themes/safeer" \
     -type f -exec chmod 644 {} +
