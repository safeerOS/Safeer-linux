"""Obvestilo na Windows zazene PowerShell s polno potjo iz shutil.which, ne po imenu (Suricode 16. 12. 2026)."""
import unittest
from unittest import mock

from core import link_hub_streznik as lhs


class PotPowershell(unittest.TestCase):
    def test_brez_powershella_ni_zagona(self):
        with mock.patch("shutil.which", return_value=None), mock.patch("subprocess.Popen") as popen:
            self.assertFalse(lhs._obvestilo_windows("a", "b"))
        popen.assert_not_called()

    def test_zagon_s_polno_potjo(self):
        pot = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        with mock.patch("shutil.which", side_effect=lambda ime: pot if ime == "powershell" else None), \
                mock.patch("subprocess.Popen") as popen:
            self.assertTrue(lhs._obvestilo_windows("a", "b"))
        self.assertEqual(popen.call_args[0][0][0], pot)


if __name__ == "__main__":
    unittest.main()
