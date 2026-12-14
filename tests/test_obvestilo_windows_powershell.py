"""Obvestilo za Windows (skupni core/link_hub_streznik.py) zazene powershell z absolutno potjo iz %SystemRoot%:
CreateProcess z golim imenom najprej isce v mapi programa in v trenutni mapi (Suricode 14. 12. 2026, Windows)."""
import ntpath
import subprocess
import unittest
from unittest import mock

from core import link_hub_streznik as hub

PS = ("System32", "WindowsPowerShell", "v1.0", "powershell.exe")


class ObvestiloWindowsPowershell(unittest.TestCase):
    def _zagnan(self, okolje):
        zagnani = []
        with mock.patch.dict("os.environ", okolje), \
                mock.patch.object(subprocess, "Popen", side_effect=lambda ukaz, *a, **k: zagnani.append(ukaz[0])):
            self.assertTrue(hub._obvestilo_windows("Safeer", "preizkus"))
        return zagnani

    def test_absolutna_pot_iz_systemroot(self):
        self.assertEqual(self._zagnan({"SystemRoot": r"D:\Win"}), [ntpath.join(r"D:\Win", *PS)])

    def test_neveljaven_koren_da_privzeto_mapo(self):
        for slab in ("C:", "Windows", r"\Windows", r"\\streznik\mapa", "\u010d:\\Windows"):
            with self.subTest(slab=slab):
                self.assertEqual(self._zagnan({"SystemRoot": slab, "windir": slab}), [ntpath.join(r"C:\Windows", *PS)])


if __name__ == "__main__":
    unittest.main()
