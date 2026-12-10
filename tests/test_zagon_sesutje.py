"""Program, ki se sesuje takoj po zagonu, mora uporabnik izvedeti (B4); zdrav zagon (koda 0, tece naprej) ne.

Prava pot: vnos .desktop -> gio launch -> nadzornik varuha; obvestilo ujame lazni gdbus na PATH."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from core import varuh_procesov as vp

KOREN = Path(__file__).resolve().parent.parent
GIO = shutil.which("gio")


class _Okolje(unittest.TestCase):
    def setUp(self):
        self.mapa = tempfile.mkdtemp(prefix="safeer-sesutje-")
        self.obvestila = os.path.join(self.mapa, "obvestila.txt")
        with open(os.path.join(self.mapa, "gdbus"), "w") as f:
            f.write("#!/bin/sh\necho \"$@\" >> %s\n" % self.obvestila)
        os.chmod(os.path.join(self.mapa, "gdbus"), 0o755)
        self.okolje = dict(os.environ, PATH=self.mapa + os.pathsep + os.environ["PATH"], LANGUAGE="sl",
                           XDG_CACHE_HOME=self.mapa, XDG_CONFIG_HOME=self.mapa)

    def tearDown(self):
        shutil.rmtree(self.mapa, ignore_errors=True)

    def vnos(self, ukaz: str) -> str:
        skripta = os.path.join(self.mapa, "program.sh")
        with open(skripta, "w") as f:
            f.write(ukaz + "\n")
        pot = os.path.join(self.mapa, "program.desktop")
        with open(pot, "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=Preizkusni\nExec=/bin/sh %s\n" % skripta)
        return pot

    def sporoceno(self) -> str:
        try:
            with open(self.obvestila) as f:
                return f.read()
        except OSError:
            return ""


@unittest.skipUnless(GIO, "brez gio")
class PrekVaruha(_Okolje):
    def zazeni(self, ukaz: str) -> float:
        """Kot varuh: _zazeni_uporabnikov z gio launch; pocaka, da nadzornik konca."""
        varuh = vp.Varuh.__new__(vp.Varuh)
        varuh._zunanji_pidi, varuh.dnevnik = set(), lambda _b: None
        zacetek = time.monotonic()
        izid = varuh._zazeni_uporabnikov(["gio", "launch", self.vnos(ukaz)], self.okolje)
        self.assertTrue(izid["ok"], izid)
        os.waitpid(izid["pid"], 0)
        return time.monotonic() - zacetek

    def test_koda_napake(self):
        self.zazeni("sleep 0.5; exit 3")
        self.assertIn("Preizkusni", self.sporoceno())

    def test_takojsnje_sesutje_s_signalom(self):
        self.zazeni("kill -SEGV $$")
        self.assertIn("Preizkusni", self.sporoceno())

    def test_manjkajoc_program(self):
        pot = self.vnos("exit 0")
        with open(pot) as f:
            vsebina = f.read()
        with open(pot, "w") as f:
            f.write(vsebina.replace("/bin/sh", "/ni/takega/programa"))
        varuh = vp.Varuh.__new__(vp.Varuh)
        varuh._zunanji_pidi, varuh.dnevnik = set(), lambda _b: None
        os.waitpid(varuh._zazeni_uporabnikov(["gio", "launch", pot], self.okolje)["pid"], 0)
        self.assertIn("Preizkusni", self.sporoceno())

    def test_hiter_konec_z_nic(self):
        """Program z enim primerkom in zaganjalniki: koncajo takoj z 0."""
        self.assertLess(self.zazeni("exit 0"), 5)
        self.assertEqual(self.sporoceno(), "")

    def test_uporabnik_zapre(self):
        self.zazeni("kill -TERM $$")
        self.assertEqual(self.sporoceno(), "")

    def test_zaganjalnik_z_otrokom_ki_pade(self):
        """Sesutje pomoznega procesa, ko je program ze koncal z 0, ni sesutje programa."""
        self.zazeni("(sleep 0.5; exit 3) & exit 0")
        time.sleep(1)
        self.assertEqual(self.sporoceno(), "")

    def test_tece_naprej(self):
        konec = os.path.join(self.mapa, "konec")
        trajanje = self.zazeni("echo $$ > %s; exec sleep 13" % konec)
        self.assertEqual(self.sporoceno(), "")
        self.assertLess(trajanje, 12.5)
        with open(konec) as f:
            self.assertTrue(os.path.exists("/proc/%d" % int(f.read())))   # program tece naprej; konca sam


@unittest.skipUnless(GIO, "brez gio")
class BrezVaruha(_Okolje):
    def zazeni(self, ukaz: str) -> None:
        from gi.repository import Gio, GLib
        pot = self.vnos(ukaz)
        with mock.patch.dict(os.environ, self.okolje):
            kontekst = Gio.AppLaunchContext()
            self.assertTrue(vp.zazeni_z_nadzorom(Gio.DesktopAppInfo.new_from_filename(pot), pot, [], kontekst, GLib))
            zanka, rok = GLib.MainContext.default(), time.monotonic() + 3
            while time.monotonic() < rok:
                zanka.iteration(False)
                time.sleep(0.02)

    def test_sesutje(self):
        self.zazeni("exit 3")
        self.assertIn("Preizkusni", self.sporoceno())

    def test_zdrav(self):
        self.zazeni("exit 0")
        self.assertEqual(self.sporoceno(), "")


if __name__ == "__main__":
    unittest.main()
