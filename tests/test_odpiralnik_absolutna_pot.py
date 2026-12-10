"""Odpiralnik (gio open / xdg-open / playerctl) z absolutno potjo iz PATH.

Naloga 5 (neodvisni pregled Safeer Linux), dopolnilo lastnika (10. 12. 2026):
pot se NE trdo kodira kot /usr/bin, temvec razresi z shutil.which po
uporabnikovem PATH (vzorec link_datoteke.py:2060) - PATH se lahko razlikuje.
V Flatpaku gre odpiralnik prek gostitelja: ovoj v /app/host-bin
(packaging/flatpak_host_wrappers.sh), ki ga which() sam ne najde, ker
/app/host-bin ni v PATH peskovnika. Skupni razresevalnik je
core/gostitelj.orodje(): v Flatpaku najprej ovoj, sicer which().

`gio open` dobi locilo konca moznosti `--` pred argumentom (podpira ga),
`xdg-open` ga ne podpira in ga ne sme dobiti. Varuh (core/varuh_procesov.py)
golega imena ne preda Popenu neposredno: razresi ga z which() v svojem
okolju, nerazresljivega pa zavrne (brez tega bi klicatelj z drugim PATH
odlocil, kaj se zazene).

Testi brez popravka padejo, s popravkom uspejo - razen testa citiranja sway
in preizkusa od konca do konca, ki sta varnostna preizkusa obstojecega
vedenja (citiranje se ne sme spremeniti, odpiranje mora zares zagnati).
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import gostitelj, link_daljinec, link_sway, os_datoteke, os_media, root_ukaz, varuh_procesov  # noqa: E402
from core.link_datoteke import Datoteke  # noqa: E402

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class NadzorovanPath(unittest.TestCase):
    """PATH z nadzornima programoma na zacetku: which() ju najde prva."""

    def setUp(self):
        self.mapa = tempfile.mkdtemp(prefix="safeer-odpiralnik-")
        self.nadzor = os.path.join(self.mapa, "nadzor")
        os.mkdir(self.nadzor)
        self.klicano = os.path.join(self.mapa, "klicano")
        for ime in ("gio", "xdg-open", "playerctl"):
            pot = os.path.join(self.nadzor, ime)
            with open(pot, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\necho \"%s $@\" >> %s\n" % (ime, self.klicano))
            os.chmod(pot, 0o755)
        self._path = mock.patch.dict(os.environ, {"PATH": self.nadzor + os.pathsep + os.environ.get("PATH", "")})
        self._path.start()
        self.addCleanup(self._path.stop)
        self.addCleanup(shutil.rmtree, self.mapa, True)
        self.gio = os.path.join(self.nadzor, "gio")
        self.xdg = os.path.join(self.nadzor, "xdg-open")
        self.playerctl = os.path.join(self.nadzor, "playerctl")

    def test_which_nadzor_vidi_prvi(self):
        self.assertEqual(shutil.which("gio"), self.gio)
        self.assertEqual(shutil.which("xdg-open"), self.xdg)


class TestOrodje(NadzorovanPath):
    def test_zunaj_flatpaka_which_po_path(self):
        self.assertEqual(gostitelj.orodje("gio"), self.gio)
        self.assertEqual(gostitelj.orodje("xdg-open"), self.xdg)
        self.assertEqual(gostitelj.orodje("playerctl"), self.playerctl)
        self.assertIsNone(gostitelj.orodje("neobstojec-program-xyz"))
        self.assertIsNone(gostitelj.orodje("pod/mapa"))
        self.assertIsNone(gostitelj.orodje(""))

    def test_relativen_path_da_absolutno_pot(self):
        stara = os.getcwd()
        os.chdir(self.nadzor)
        self.addCleanup(os.chdir, stara)
        with mock.patch.dict(os.environ, {"PATH": "."}):
            self.assertEqual(gostitelj.orodje("gio"), os.path.join(os.getcwd(), "gio"))

    def test_v_flatpaku_ovoj_na_gostitelju(self):
        gost = os.path.join(self.mapa, "host-bin")
        os.mkdir(gost)
        for ime in ("gio", "xdg-open"):
            pot = os.path.join(gost, ime)
            Path(pot).write_text("#!/bin/sh\n", encoding="utf-8")
            os.chmod(pot, 0o755)
        with mock.patch.object(gostitelj, "v_flatpaku", return_value=True), \
                mock.patch.object(root_ukaz, "OVOJI_FLATPAK", gost):
            self.assertEqual(gostitelj.orodje("gio"), os.path.join(gost, "gio"))
            self.assertEqual(gostitelj.orodje("xdg-open"), os.path.join(gost, "xdg-open"))
            # Brez ovoja: nazaj na which() po PATH peskovnika.
            self.assertEqual(gostitelj.orodje("playerctl"), self.playerctl)

    def test_v_flatpaku_brez_ovoja_which(self):
        prazen = os.path.join(self.mapa, "prazen-host-bin")
        os.mkdir(prazen)
        with mock.patch.object(gostitelj, "v_flatpaku", return_value=True), \
                mock.patch.object(root_ukaz, "OVOJI_FLATPAK", prazen):
            self.assertEqual(gostitelj.orodje("gio"), self.gio)


class TestVaruh(NadzorovanPath):
    """Varuh golega imena ne zazene neposredno: razresi ga po svojem PATH."""

    def _varuh(self):
        v = varuh_procesov.Varuh.__new__(varuh_procesov.Varuh)
        v._zunanji_pidi = set()
        v.dnevnik = lambda *a, **k: None
        return v

    def test_golo_ime_se_razresi_po_path(self):
        v = self._varuh()
        with mock.patch("subprocess.Popen") as popen:
            popen.return_value.pid = 4242
            izid = v._zazeni_uporabnikov(["xdg-open", "/tmp/nekaj.txt"], {})
        self.assertTrue(izid["ok"])
        self.assertEqual(popen.call_args[0][0][0], self.xdg)

    def test_neznanega_imena_ne_zazene(self):
        v = self._varuh()
        with mock.patch("subprocess.Popen") as popen:
            izid = v._zazeni_uporabnikov(["neobstojec-program-xyz-123", "x"], {})
        self.assertFalse(izid["ok"])
        popen.assert_not_called()

    def test_absolutna_pot_ostane_kakrsna_je(self):
        v = self._varuh()
        with mock.patch("subprocess.Popen") as popen:
            popen.return_value.pid = 4242
            izid = v._zazeni_uporabnikov(["/tmp/moj-program", "x"], {})
        self.assertTrue(izid["ok"])
        self.assertEqual(popen.call_args[0][0][0], "/tmp/moj-program")


class TestOsMediaOdpri(NadzorovanPath):
    def setUp(self):
        super().setUp()
        self.datoteka = os.path.join(self.mapa, "film.mp4")
        Path(self.datoteka).write_bytes(b"ni resnicen mp4")
        self.varuh_klici = []
        self._varuh = mock.patch.object(
            varuh_procesov, "zazeni_program",
            side_effect=lambda ukaz, okolje, mapa=None: self.varuh_klici.append(list(ukaz)) or None)
        self._varuh.start()
        self.addCleanup(self._varuh.stop)
        self._privzeto = mock.patch("core.zasebni_webkit.odpri_privzeto", return_value=False)
        self._privzeto.start()
        self.addCleanup(self._privzeto.stop)

    def test_varuh_dobi_absolutno_pot_z_locilom(self):
        with mock.patch("subprocess.Popen") as popen:
            self.assertTrue(os_media.odpri(self.datoteka))
        self.assertEqual(self.varuh_klici[0], [self.gio, "open", "--", self.datoteka])
        self.assertEqual(self.varuh_klici[1], [self.xdg, self.datoteka])
        # xdg-open locila `--` ne podpira, zato ga ne sme dobiti.
        self.assertNotIn("--", self.varuh_klici[1])
        self.assertEqual(popen.call_args[0][0], [self.xdg, self.datoteka])

    def test_relativna_pot_se_razresi_v_absolutno(self):
        staro = os.getcwd()
        os.chdir(self.mapa)
        try:
            with mock.patch("subprocess.Popen") as popen:
                self.assertTrue(os_media.odpri("film.mp4"))
        finally:
            os.chdir(staro)
        self.assertEqual(popen.call_args[0][0][1], self.datoteka)

    def test_od_konca_do_konca_rezerva_zares_zazene(self):
        # Varnostni preizkus (uspe tudi na stari kodi): razresena pot se zares izvede.
        self._varuh.stop()
        with mock.patch.object(varuh_procesov, "zazeni_program", return_value=None):
            self.assertTrue(os_media.odpri(self.datoteka))
        rok = time.monotonic() + 5
        while time.monotonic() < rok and not os.path.exists(self.klicano):
            time.sleep(0.1)
        self.assertIn("xdg-open %s" % self.datoteka, Path(self.klicano).read_text(encoding="utf-8"))


class TestOsDatotekeOdpri(NadzorovanPath):
    def setUp(self):
        super().setUp()
        self.datoteka = os.path.join(self.mapa, "zapis.txt")
        Path(self.datoteka).write_text("x", encoding="utf-8")
        self.varuh_klici = []
        self._varuh = mock.patch.object(
            varuh_procesov, "zazeni_program",
            side_effect=lambda ukaz, okolje, mapa=None: self.varuh_klici.append(list(ukaz)) or None)
        self._varuh.start()
        self.addCleanup(self._varuh.stop)
        self._privzeto = mock.patch("core.zasebni_webkit.odpri_privzeto", return_value=False)
        self._privzeto.start()
        self.addCleanup(self._privzeto.stop)

    def test_varuh_in_rezerva_uporabita_absolutni_poti(self):
        with mock.patch("subprocess.Popen") as popen:
            self.assertTrue(os_datoteke.odpri(self.datoteka))
        self.assertEqual(self.varuh_klici[0], [self.gio, "open", "--", self.datoteka])
        self.assertEqual(self.varuh_klici[1], [self.xdg, self.datoteka])
        self.assertEqual(popen.call_args[0][0], [self.xdg, self.datoteka])


class TestLinkDatotekeOdpri(NadzorovanPath):
    def setUp(self):
        super().setUp()
        self.datoteka = os.path.join(self.mapa, "film.mkv")
        Path(self.datoteka).write_bytes(b"ni resnicen mkv")

        class Mape:
            def razresi(self, oznaka):
                return ("film", self.datoteka) if oznaka == "film" else None

        Mape.datoteka = self.datoteka
        self.d = Datoteke.__new__(Datoteke)
        self.d.mape = Mape()
        self.varuh_klici = []
        self._varuh = mock.patch.object(
            varuh_procesov, "zazeni_program",
            side_effect=lambda ukaz, okolje, mapa=None: self.varuh_klici.append(list(ukaz)) or 123)
        self._varuh.start()
        self.addCleanup(self._varuh.stop)

    def test_varuh_dobi_absolutni_gio_z_locilom(self):
        self.assertTrue(self.d.odpri("film"))
        self.assertEqual(self.varuh_klici[0], [self.gio, "open", "--", self.datoteka])

    def test_rezerva_uporabi_absolutni_gio_z_locilom(self):
        self._varuh.stop()
        with mock.patch.object(varuh_procesov, "zazeni_program", return_value=None), \
                mock.patch("core.zasebni_webkit.odpri_privzeto", return_value=False), \
                mock.patch("subprocess.Popen") as popen:
            self.assertTrue(self.d.odpri("film"))
        self.assertEqual(popen.call_args[0][0], [self.gio, "open", "--", self.datoteka])


class TestPlayerctl(NadzorovanPath):
    def test_ukaz_uporabi_absolutno_pot(self):
        with mock.patch("subprocess.run") as zagon:
            zagon.return_value = subprocess.CompletedProcess(args=[], returncode=0, stdout="Playing\n")
            self.assertEqual(os_media._playerctl("status"), "Playing")
        self.assertEqual(zagon.call_args[0][0],
                         [self.playerctl, "--ignore-player=safeer", "status"])

    def test_manjkajoc_playerctl_ne_zazene(self):
        with mock.patch.object(gostitelj, "orodje", return_value=None), \
                mock.patch("subprocess.run") as zagon:
            self.assertEqual(os_media._playerctl("status"), "")
        zagon.assert_not_called()


class TestPregled(NadzorovanPath):
    def test_ukazi_predvajalniku_z_absolutno_potjo(self):
        with mock.patch("subprocess.run") as zagon:
            zagon.return_value = subprocess.CompletedProcess(args=[], returncode=0)
            self.assertTrue(os_media.ukaz("naprej"))
        self.assertEqual(zagon.call_args[0][0], [self.playerctl, "--ignore-player=safeer", "next"])

    def test_simbolna_povezava_ohrani_ime_s_koncnico(self):
        cilj = os.path.join(self.mapa, "vsebina-brez-koncnice")
        Path(cilj).write_bytes(b"x")
        povezava = os.path.join(self.mapa, "povezava.mp4")
        os.symlink(cilj, povezava)
        with mock.patch.object(varuh_procesov, "zazeni_program", return_value=123) as varuh:
            self.assertTrue(os_media.odpri(povezava))
        self.assertEqual(varuh.call_args[0][0][-1], povezava)


class TestSwayCitiranje(unittest.TestCase):
    """Citiranje v swaymsg exec se ne sme spremeniti: imena z vejico, podpičjem
    in enojnim narekovajem morajo priti skozi lupino nespremenjena."""

    def setUp(self):
        self.mapa = tempfile.mkdtemp(prefix="safeer-sway-")
        self.addCleanup(shutil.rmtree, self.mapa, True)
        self.d = link_sway.DrugiZaslon(mapa=self.mapa)
        self.d.zazeni = lambda *a, **k: True
        self.d.okolje_programa = lambda: {}
        self.d._opazuj_zagon = lambda z: None
        self.zajeto = []
        self.d._msg = lambda ukazi, vrsta=None: self.zajeto.append(ukazi) or '"success": true'
        self._okna = mock.patch.object(link_sway, "_okna_namizja", return_value=None)
        self._okna.start()
        self.addCleanup(self._okna.stop)

    def test_ime_z_vejico_podpicjem_in_narekovajem(self):
        odpiralnik = shutil.which("xdg-open") or "xdg-open"
        argv = [odpiralnik, "/tmp/film, z vejico.mkv", "a;b", "it's"]
        self.assertTrue(self.d.zazeni_program(argv))
        self.assertEqual(len(self.zajeto), 1)
        self.assertEqual(self.zajeto[0][0], "exec")
        niz = self.zajeto[0][1]
        self.assertIn("'%s'" % odpiralnik, niz)
        # Odstranimo `SAFEER_ZAGON=<zeton> ` in preverimo, da lupina vrne isti argv.
        citirano = niz.split(" ", 1)[1]
        izvedba = subprocess.run(["sh", "-c", "printf '%s\\n' " + citirano],
                                 capture_output=True, text=True)
        self.assertEqual(izvedba.returncode, 0, izvedba.stderr)
        self.assertEqual(izvedba.stdout.splitlines(), argv)


class TestLinkDaljinecLocen(NadzorovanPath):
    def setUp(self):
        super().setUp()
        # nevarna_za_odpiranje zavrne pot, ki je ni na disku: prava datoteka je nujna.
        self.datoteka = os.path.join(self.mapa, "film.mkv")
        Path(self.datoteka).write_bytes(b"ni resnicen mkv")

    def test_locen_zacetek_uporabi_absolutno_pot(self):
        class Datoteke:
            def __init__(self, pot):
                self._pot = pot

            def sme_oznako(self, oznaka, posiljatelj):
                return True

            def pot(self, oznaka):
                return self._pot

        class Drugi:
            def __init__(self):
                self.argv = None

            def zazeni_program(self, argv, opis=None):
                self.argv = list(argv)
                return True

        drugi = Drugi()
        programi = SimpleNamespace(drugi=drugi)
        izidi = []
        link_daljinec.izvedi_control("files.open_locen", {"id": "film", "locen": True},
                                     lambda u: None, izidi.append,
                                     datoteke=Datoteke(self.datoteka), programi=programi)
        self.assertEqual(len(izidi), 1)
        self.assertTrue(izidi[0]["ok"], izidi[0])
        self.assertEqual(drugi.argv, [self.xdg, self.datoteka])


class TestIzvornaKodaBrezGolegaImena(unittest.TestCase):
    """Varovalka za mesta, ki jih lokalno ni mogoče zagnati (gi/WebKit):
    golo ime odpiralnika ne sme priti neposredno v Popen ali k varuhu,
    pot pa se ne sme trdo kodirati (lastnik: razresitev po PATH)."""

    DATOTEKE = ("core/os_splet.py", "core/os_media.py", "core/os_datoteke.py",
                "core/link_datoteke.py", "core/link_daljinec.py", "safeer_os.py", "safeer_control.py")

    def _besedilo(self, pot):
        with open(os.path.join(KOREN, pot), encoding="utf-8") as f:
            return f.read()

    def test_noben_goli_odpiralnik_neposredno_v_popen_ali_varuha(self):
        for pot in self.DATOTEKE:
            besedilo = self._besedilo(pot)
            for vzorec in (r'Popen\(\s*\[\s*"(gio|xdg-open)"',
                           r'zazeni_program\(\s*\[\s*"(gio|xdg-open)"',
                           r'for (cmd|ukaz) in \(\s*\[\s*"(gio|xdg-open)", "open"'):
                self.assertIsNone(re.search(vzorec, besedilo), "%s: %s" % (pot, vzorec))

    def test_xdg_open_nikoli_ne_dobi_locila(self):
        for pot in self.DATOTEKE:
            besedilo = self._besedilo(pot)
            self.assertIsNone(re.search(r'"xdg-open", "--"', besedilo), pot)
            self.assertIsNone(re.search(r'\[\s*odpiralnik,\s*"--"', besedilo), pot)

    def test_gio_open_vedno_z_locilom(self):
        # `gio open` se sestavi kot [odpiralnik, "open", "--", ...] - locilo je v seznamu, ne v nizu.
        for pot in ("core/os_splet.py", "core/os_media.py", "core/os_datoteke.py",
                    "core/link_datoteke.py", "safeer_os.py"):
            besedilo = self._besedilo(pot)
            self.assertIsNotNone(re.search(r'\[\s*odpiralnik,\s*"open",\s*"--",', besedilo), pot)

    def test_odpiralnik_se_razresi_s_skupnim_pomocnikom(self):
        pricakovano = {
            "core/os_splet.py": ('orodje("gio")', 'orodje("xdg-open")'),
            "core/os_media.py": ('orodje("gio")', 'orodje("xdg-open")', 'orodje("playerctl")'),
            "core/os_datoteke.py": ('orodje("gio")', 'orodje("xdg-open")'),
            "core/link_datoteke.py": ('orodje("gio")', 'orodje("xdg-open")'),
            "core/link_daljinec.py": ('orodje("xdg-open")',),
            "safeer_os.py": ('orodje("gio")', 'orodje("xdg-open")'),
            "safeer_control.py": ('orodje("xdg-open")',),
        }
        for pot, klici in pricakovano.items():
            besedilo = self._besedilo(pot)
            for klic in klici:
                self.assertIn(klic, besedilo, "%s: manjka %s" % (pot, klic))

    def test_nobenih_trdo_kodiranih_poti_odpiralnika(self):
        for pot in self.DATOTEKE + ("core/gostitelj.py", "core/varuh_procesov.py"):
            besedilo = self._besedilo(pot)
            for vzorec in (r'/usr/bin/(gio|xdg-open|playerctl)',
                           r'/bin/(gio|xdg-open|playerctl)',
                           r'sistemski_program\("(gio|xdg-open|playerctl)"\)'):
                self.assertIsNone(re.search(vzorec, besedilo), "%s: %s" % (pot, vzorec))

    def test_pomocnik_orodje_uporabi_which(self):
        besedilo = self._besedilo("core/gostitelj.py")
        self.assertIn("shutil.which(ime)", besedilo)
        besedilo = self._besedilo("core/varuh_procesov.py")
        self.assertIn('shutil.which(ukaz[0], path=', besedilo)


if __name__ == "__main__":
    unittest.main()
