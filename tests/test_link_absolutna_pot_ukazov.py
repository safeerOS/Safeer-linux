"""Suricode 18. 12. 2026: loginctl in pactl se zazeneta po poti, ki jo je vrnil shutil.which, ne po imenu (PATH)."""
import subprocess
import unittest
from unittest import mock

from core import link_daljinec, link_zaslon

POT = {"pactl": "/opt/preverjeno/pactl", "loginctl": "/opt/preverjeno/loginctl"}


class AbsolutnaPot(unittest.TestCase):
    def _klici(self, klic):
        tek = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "yes\n", ""))
        with mock.patch("shutil.which", side_effect=lambda ime: POT.get(ime)), \
                mock.patch.object(subprocess, "run", tek), \
                mock.patch.dict("os.environ", {"XDG_SESSION_ID": "3"}):
            klic()
        return [c.args[0][0] for c in tek.call_args_list]

    def test_seja_aktivna(self):
        self.assertEqual(self._klici(link_zaslon.seja_aktivna), [POT["loginctl"]])

    def test_privzeti_monitor(self):
        self.assertEqual(self._klici(link_zaslon.privzeti_monitor), [POT["pactl"]])

    def test_glasnost_daljinca(self):
        self.assertEqual(self._klici(lambda: link_daljinec._pactl("get-sink-volume", "@DEFAULT_SINK@")), [POT["pactl"]])


if __name__ == "__main__":
    unittest.main()
