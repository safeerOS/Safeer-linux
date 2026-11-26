"""Ikona programa, namescenega med delovanjem Safeer OS (testni PC 20. 10. 2026: Claude je imel v Programih prazno
ikono). GTK4 tema ikon novih ikon sama ne opazi (izmerjeno: has_icon ostane False tudi po 6 s); core/gostitelj
.osvezi_temo_ikon jo prisili v ponovno branje, NadzorProgramov to naredi pred vsakim obvestilom o spremembi programov.
Pravi GTK4 v podprocesu z lastnim XDG_DATA_HOME (preizkus ne spremeni racunalnika)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SKRIPT = r'''
import os, sys
sys.path.insert(0, sys.argv[1])
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gtk, GdkPixbuf
Gtk.init()
from core import gostitelj
mapa = os.path.join(os.environ["XDG_DATA_HOME"], "icons", "hicolor", "48x48", "apps")
os.makedirs(mapa, exist_ok=True)
tema = gostitelj.tema_ikon(Gtk)
ime = "safeer-preizkus-nova-ikona"
pred = tema.has_icon(ime)
GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 48, 48).savev(os.path.join(mapa, ime + ".png"), "png", [], [])
brez = tema.has_icon(ime)
osvezeno = gostitelj.osvezi_temo_ikon()
print(pred, brez, osvezeno, tema.has_icon(ime), bool(gostitelj.ikona_iz_teme(ime, 48)))
'''


# Namestitev paketa deb (testni PC 26. 11. 2026, Lina 0.2.12): dpkg razpakira .desktop in ikono ob 18:24:03,
# sprozilec hicolor-icon-theme prepise icon-theme.cache sele ob 18:24:10. Osvezitev ob .desktop je prebrala STARO
# predpomnilnico (has_icon False) in kasneje je nic ni ponovilo: v Programih crka »L« do ponovnega zagona.
SKRIPT_PREDPOMNILNICA = r'''
import os, shutil, subprocess, sys, time
sys.path.insert(0, sys.argv[1])
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gtk, GdkPixbuf, GLib
Gtk.init()
from core import gostitelj, os_programi
sistem = os.environ["XDG_DATA_DIRS"]
tema_mapa = os.path.join(sistem, "icons", "hicolor")
ikone = os.path.join(tema_mapa, "48x48", "apps")
zaganjalniki = os.path.join(sistem, "applications")
os.makedirs(ikone); os.makedirs(zaganjalniki)
with open(os.path.join(tema_mapa, "index.theme"), "w") as f:
    f.write("[Icon Theme]\nName=Hicolor\nDirectories=48x48/apps\n\n[48x48/apps]\nSize=48\nType=Fixed\n")
slika = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 48, 48)
slika.savev(os.path.join(ikone, "safeer-preizkus-stara.png"), "png", [], [])
subprocess.run(["gtk-update-icon-cache", "-f", "-q", tema_mapa], check=True)
time.sleep(1.1)                                   # mtime v sekundah; razpakiranje je za predpomnilnico
tema = gostitelj.tema_ikon(Gtk)
ime = "safeer-preizkus-paket"
izidi = []
nadzor = os_programi.NadzorProgramov([zaganjalniki], lambda: izidi.append(tema.has_icon(ime)), zamik_ms=100)
kontekst = GLib.MainContext.default()
def vrti(sekund, do):
    konec = time.monotonic() + sekund
    while time.monotonic() < konec and not do():
        kontekst.iteration(False); time.sleep(0.01)
nadzor.zacni()
slika.savev(os.path.join(ikone, ime + ".png"), "png", [], [])                 # dpkg razpakira ikono ...
with open(os.path.join(zaganjalniki, ime + ".desktop"), "w") as f:            # ... in zaganjalnik
    f.write("[Desktop Entry]\nType=Application\nName=Paket\nExec=paket\nIcon=" + ime + "\n")
vrti(3.0, lambda: len(izidi) >= 1)
subprocess.run(["gtk-update-icon-cache", "-f", "-q", tema_mapa], check=True)  # sprozilec hicolor-icon-theme
vrti(3.0, lambda: len(izidi) >= 2)
nadzor.koncaj()
print(" ".join(str(x) for x in izidi) or "-", bool(gostitelj.ikona_iz_teme(ime, 48)))
'''


class IkoneNovihProgramov(unittest.TestCase):
    def test_nova_predpomnilnica_ikon_po_namestitvi_deb(self):
        """Pravi GTK4: prvo obvestilo (ob .desktop) se s staro predpomnilnico ikone ne najde; ko sprozilec zapise novo
        icon-theme.cache, pride se eno obvestilo in tema ikono najde - brez ponovnega zagona."""
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            self.skipTest("brez zaslona (xvfb-run)")
        if shutil.which("gtk-update-icon-cache") is None:
            self.skipTest("brez gtk-update-icon-cache")
        tmp = tempfile.mkdtemp()
        try:
            okolje = dict(os.environ, XDG_DATA_HOME=os.path.join(tmp, "data"), XDG_DATA_DIRS=os.path.join(tmp, "sys"))
            r = subprocess.run([sys.executable, "-c", SKRIPT_PREDPOMNILNICA, KOREN], env=okolje, capture_output=True,
                               text=True, timeout=60)
            if r.returncode != 0 and "Namespace Gtk not available" in r.stderr:
                self.skipTest("brez GTK4")
            self.assertEqual(r.returncode, 0, r.stderr[-1500:])
            izidi = r.stdout.split()
            self.assertEqual(izidi[0], "False", "ob .desktop je predpomnilnica se stara (zato popravek)")
            self.assertEqual(izidi[1:], ["True", "True"], "nova icon-theme.cache: obvestilo in ikona najdena")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_nadzor_javi_novo_predpomnilnico_in_pixmaps(self):
        """Brez zaslona: nadzor spremlja tudi <podatki>/icons/hicolor (icon-theme.cache, zamenjana s preimenovanjem)
        in <podatki>/pixmaps (slike); druge datoteke ne stejejo, stevilo map z zaganjalniki ostane enako."""
        try:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import GLib
        except Exception:  # noqa: BLE001
            self.skipTest("brez GLib")
        sys.path.insert(0, KOREN)
        from core import gostitelj, os_programi
        import time
        tmp = tempfile.mkdtemp()
        try:
            zaganjalniki = os.path.join(tmp, "share", "applications")
            tema_mapa = os.path.join(tmp, "share", "icons", "hicolor")
            pixmaps = os.path.join(tmp, "share", "pixmaps")
            for m in (zaganjalniki, tema_mapa, pixmaps):
                os.makedirs(m)
            klici = []
            nadzor = os_programi.NadzorProgramov([zaganjalniki], lambda: klici.append(1), zamik_ms=100)
            kontekst = GLib.MainContext.default()

            def vrti(sekund, do=lambda: False):
                konec = time.monotonic() + sekund
                while time.monotonic() < konec and not do():
                    kontekst.iteration(False)
                    time.sleep(0.01)
            with mock.patch.object(gostitelj, "osvezi_temo_ikon", return_value=True):
                self.assertEqual(nadzor.zacni(), 1, "stevilo map z zaganjalniki")
                try:
                    with open(os.path.join(tema_mapa, "readme.txt"), "w") as f:
                        f.write("x")
                    vrti(0.6)
                    self.assertEqual(klici, [], "druga datoteka v mapi teme ne steje")
                    zacasna = os.path.join(tema_mapa, ".icon-theme.cache")
                    with open(zacasna, "wb") as f:
                        f.write(b"x")
                    os.rename(zacasna, os.path.join(tema_mapa, "icon-theme.cache"))   # kot gtk-update-icon-cache
                    vrti(3.0, lambda: bool(klici))
                    vrti(0.4)
                    self.assertEqual(klici, [1], "nova predpomnilnica ikon: eno obvestilo")
                    with open(os.path.join(pixmaps, "program.png"), "wb") as f:
                        f.write(b"x")
                    vrti(3.0, lambda: len(klici) > 1)
                    self.assertEqual(klici, [1, 1], "nova slika v pixmaps")
                finally:
                    nadzor.koncaj()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_tema_po_osvezitvi_najde_novo_ikono(self):
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            self.skipTest("brez zaslona (xvfb-run)")
        tmp = tempfile.mkdtemp()
        try:
            okolje = dict(os.environ, XDG_DATA_HOME=os.path.join(tmp, "data"))
            r = subprocess.run([sys.executable, "-c", SKRIPT, KOREN], env=okolje, capture_output=True, text=True, timeout=60)
            if r.returncode != 0 and "Namespace Gtk not available" in r.stderr:
                self.skipTest("brez GTK4")
            self.assertEqual(r.returncode, 0, r.stderr[-1500:])
            pred, brez, osvezeno, po, pot = r.stdout.split()
            self.assertEqual((pred, brez), ("False", "False"), "GTK4 brez osvezitve nove ikone ne vidi (zato popravek)")
            self.assertEqual((osvezeno, po, pot), ("True", "True", "True"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_nadzor_programov_osvezi_temo_pred_obvestilom(self):
        sys.path.insert(0, KOREN)
        from core import gostitelj, os_programi
        vrstni_red = []
        nadzor = os_programi.NadzorProgramov([], lambda: vrstni_red.append("programi"))
        with mock.patch.object(gostitelj, "osvezi_temo_ikon", side_effect=lambda: vrstni_red.append("ikone")):
            nadzor._poslji()
        self.assertEqual(vrstni_red, ["ikone", "programi"])


if __name__ == "__main__":
    unittest.main()
