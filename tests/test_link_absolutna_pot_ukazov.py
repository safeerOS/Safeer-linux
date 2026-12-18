"""Suricode 18. 12. 2026: loginctl in pactl se zazeneta po poti, ki jo je vrnil shutil.which, ne po imenu (PATH)."""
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


if __name__ == "__main__":
    unittest.main()
