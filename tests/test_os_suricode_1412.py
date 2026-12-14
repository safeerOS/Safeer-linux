"""Najdbi Suricode 14. 12. 2026 (main 8558e5dc): --posnetek brez poti je pisal v stalno /tmp/safeer-os.png;
»Nazaj v Mint« je gsettings in nemo-desktop zagnal z golim imenom (pomozna pot mimo varuha)."""
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock


class PosnetekBrezPoti(unittest.TestCase):
    def test_posnetek_brez_poti_ne_pise_v_skupni_tmp(self):
        import safeer_os
        with mock.patch.object(safeer_os.sys, "argv", ["safeer_os.py", "--posnetek"]), \
                mock.patch.object(safeer_os, "SafeerOS") as razred, \
                mock.patch.object(safeer_os, "os_stabilnost") as stabilnost, \
                mock.patch.object(safeer_os, "popravi_po_sesutju", return_value=False), \
                mock.patch.object(safeer_os.os_programi, "Shramba"), \
                mock.patch.object(safeer_os.GLib, "timeout_add_seconds"), \
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tempfile.gettempdir() + "/ni-safeer-cinnamon"}):
            stabilnost.naj_bo_varni_nacin.return_value = False
            razred.return_value.run.return_value = 0
            koda = safeer_os.main()
        self.assertNotEqual(koda, 0, "--posnetek brez poti je napaka uporabe")
        razred.assert_not_called()


class NazajVMintAbsolutnePoti(unittest.TestCase):
    def _nazaj(self, najdi):
        import safeer_os
        gost = SimpleNamespace(_straza_zaslona=None, shramba=None, _koncaj=lambda: None)
        with mock.patch.object(safeer_os, "videz_cinnamon", return_value={"naVoljo": True}), \
                mock.patch.object(safeer_os.shutil, "which", side_effect=najdi), \
                mock.patch.object(safeer_os.subprocess, "run") as run, \
                mock.patch.object(safeer_os.subprocess, "Popen") as popen, \
                mock.patch.object(safeer_os.varuh_procesov, "zazeni_program", return_value=0), \
                mock.patch.object(safeer_os.GLib, "timeout_add"):
            safeer_os.SafeerOS._nazaj_v_mint(gost, False)
        return run, popen

    def test_pomozna_programa_z_absolutno_potjo(self):
        run, popen = self._nazaj(lambda ime, path=None: "/usr/bin/" + ime)
        self.assertEqual(run.call_args.args[0][0], "/usr/bin/gsettings")
        self.assertEqual(popen.call_args.args[0][0], "/usr/bin/nemo-desktop")

    def test_nenajden_program_se_ne_zazene(self):
        run, popen = self._nazaj(lambda ime, path=None: None)
        run.assert_not_called()
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
