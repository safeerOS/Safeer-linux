"""Suricode 18. 12. 2026: loginctl in pactl se zazeneta po poti, ki jo je vrnil shutil.which, ne po imenu (PATH).
Suricode main 5f24b1a5 (18. 12. 2026): xdotool, safeer-cinnamon in dpkg-query samo iz sistemskih map (root_ukaz)."""
import pathlib
import re
import subprocess
import unittest
from unittest import mock

from core import link_daljinec, link_zaslon

POT = {"pactl": "/opt/preverjeno/pactl", "loginctl": "/opt/preverjeno/loginctl"}


class AbsolutnaPot(unittest.TestCase):
    def _klici(self, klic, seja="3"):
        tek = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "yes\n", ""))
        with mock.patch("shutil.which", side_effect=lambda ime: POT.get(ime)), \
                mock.patch.object(subprocess, "run", tek), \
                mock.patch.dict("os.environ", {"XDG_SESSION_ID": seja}):
            klic()
        return [c.args[0][0] for c in tek.call_args_list]

    def test_seja_aktivna(self):
        self.assertEqual(self._klici(link_zaslon.seja_aktivna), [POT["loginctl"]])

    def test_seja_iz_okolja_samo_v_pricakovani_obliki(self):
        """Suricode 18. 12. 2026: XDG_SESSION_ID gre loginctl samo kot ime seje (logind: crke in stevke), ne kot moznost."""
        for slaba in ("--help", "-p", "3 4", "3\n4", "x" * 80, "../1"):
            tek = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "yes\n", ""))
            with mock.patch("shutil.which", side_effect=lambda ime: POT.get(ime)), \
                    mock.patch.object(subprocess, "run", tek), mock.patch.dict("os.environ", {"XDG_SESSION_ID": slaba}):
                self.assertIsNone(link_zaslon.seja_aktivna(), slaba)
            tek.assert_not_called()
        for dobra in ("3", "c12"):
            self.assertEqual(self._klici(link_zaslon.seja_aktivna, dobra), [POT["loginctl"]], dobra)

    def test_privzeti_monitor(self):
        self.assertEqual(self._klici(link_zaslon.privzeti_monitor), [POT["pactl"]])

    def test_glasnost_daljinca(self):
        self.assertEqual(self._klici(lambda: link_daljinec._pactl("get-sink-volume", "@DEFAULT_SINK@")), [POT["pactl"]])


class SistemskiProgrami(unittest.TestCase):
    """xdotool, safeer-cinnamon in dpkg-query: pot iz root_ukaz.sistemski_program (sistemske mape), nikoli po PATH."""

    def test_xdotool_po_sistemski_poti(self):
        tek = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "1440 900\n", ""))
        with mock.patch("core.root_ukaz.sistemski_program", side_effect=lambda ime, mape=None: "/opt/preverjeno/" + ime), \
                mock.patch.object(subprocess, "run", tek), mock.patch.dict("os.environ", {"DISPLAY": ""}):
            self.assertEqual(link_zaslon._zaslon_geometrija(":9"), (1440, 900))
            link_zaslon._geometrija_v_okolju(":9", {"XAUTHORITY": "/x"})
        self.assertIn("/opt/preverjeno/xdotool", [c.args[0][0] for c in tek.call_args_list])
        self.assertNotIn("xdotool", [c.args[0][0] for c in tek.call_args_list])

    def test_brez_xdotool_v_sistemu_ga_ne_zazene(self):
        tek = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
        with mock.patch("core.root_ukaz.sistemski_program", return_value=None), \
                mock.patch.object(subprocess, "run", tek), mock.patch.dict("os.environ", {"DISPLAY": ""}):
            self.assertIsNone(link_zaslon._zaslon_geometrija(":9"))
        tek.assert_not_called()

    def test_brez_golih_imen_v_klicih(self):
        """Seznam ukaza se ne zacne z golim imenom teh programov (izjemi: sistemski_ukaz, ki ime razresi v sistemskih mapah, in _gostitelj, ki v Flatpaku tece na gostitelju)."""
        koren = pathlib.Path(__file__).resolve().parent.parent
        for datoteka in ("core/link_zaslon.py", "safeer_os.py", "safeer_control.py", "core/os_lupina.py"):
            for st, vrstica in enumerate((koren / datoteka).read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r'\[\s*"(xdotool|safeer-cinnamon|dpkg-query)"\s*,', vrstica) and not re.search(r"_gostitelj\(|sistemski_ukaz\(", vrstica):
                    self.fail(f"{datoteka}:{st}: {vrstica.strip()}")


if __name__ == "__main__":
    unittest.main()
