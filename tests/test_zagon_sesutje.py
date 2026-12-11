"""Program, ki se sesuje takoj po zagonu, mora uporabnik izvedeti (B4); zdrav zagon (koda 0, tece naprej) ne.

Prava pot: vnos .desktop -> gio launch -> nadzornik varuha; obvestilo ujame lazni gdbus na PATH."""
import os
import shutil
import signal
import sys
import tempfile
import time
import unittest
from pathlib import Path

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


class OkvarjenZagon(unittest.TestCase):
    """Pregled 4.3: prekratek ukaz in neuspel zagon ne smeta koncati z neujeto izjemo."""

    def test_prekratek_ukaz_ni_ovit(self):
        from unittest import mock
        varuh = vp.Varuh.__new__(vp.Varuh)
        varuh._zunanji_pidi, varuh.dnevnik = set(), lambda _b: None
        for ukaz in (["/usr/bin/gtk-launch"], ["/usr/bin/gio", "launch"]):
            with mock.patch("subprocess.Popen") as popen:
                popen.return_value.pid = 4242
                varuh._zazeni_uporabnikov(ukaz, {})
            self.assertEqual(popen.call_args[0][0], ukaz)

    def test_neobstojec_zaganjalnik_brez_sledi(self):
        import subprocess
        mapa = tempfile.mkdtemp(prefix="safeer-zagon-")
        self.addCleanup(shutil.rmtree, mapa, True)
        p = subprocess.run([sys.executable, "-I", "-S", str(KOREN / "core" / "varuh_procesov.py"), "--zagon",
                            "/neobstojec/gio", "launch", "x.desktop"], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, XDG_CACHE_HOME=mapa, XDG_CONFIG_HOME=mapa))
        self.assertEqual(p.returncode, 1)
        self.assertNotIn("Traceback", p.stderr)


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


@unittest.skipUnless(shutil.which("gtk-launch"), "brez gtk-launch")
class PrekGtkLaunch(_Okolje):
    def test_sesutje(self):
        programi = os.path.join(self.mapa, "applications")
        os.makedirs(programi)
        shutil.copy(self.vnos("exit 3"), programi)
        varuh = vp.Varuh.__new__(vp.Varuh)
        varuh._zunanji_pidi, varuh.dnevnik = set(), lambda _b: None
        okolje = dict(self.okolje, XDG_DATA_HOME=self.mapa)
        os.waitpid(varuh._zazeni_uporabnikov(["gtk-launch", "program.desktop"], okolje)["pid"], 0)
        self.assertIn("program", self.sporoceno())


class Kode(unittest.TestCase):
    def test_kaj_je_sesutje(self):
        """Tudi kode ovojev (flatpak run, snap: 128+signal) in preklic pkexec."""
        for koda in (1, 3, 127, 134, 139, -signal.SIGSEGV, -signal.SIGABRT):
            self.assertTrue(vp.je_sesutje(koda), koda)
        for koda in (0, 126, 129, 130, 137, 143, -signal.SIGTERM, -signal.SIGKILL, -signal.SIGINT):
            self.assertFalse(vp.je_sesutje(koda), koda)


if __name__ == "__main__":
    unittest.main()
