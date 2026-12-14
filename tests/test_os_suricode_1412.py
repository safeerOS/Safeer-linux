"""Najdbi Suricode 14. 12. 2026 (main 8558e5dc): --posnetek brez poti je pisal v stalno /tmp/safeer-os.png;
»Nazaj v Mint« je gsettings in nemo-desktop zagnal z golim imenom (pomozna pot mimo varuha)."""
import io
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock


class PosnetekBrezPoti(unittest.TestCase):
    def _main(self, argv):
        import safeer_os
        napake = io.StringIO()
        with mock.patch.object(safeer_os.sys, "argv", ["safeer_os.py"] + argv), \
                mock.patch.object(safeer_os.sys, "stderr", napake), \
                mock.patch.object(safeer_os, "SafeerOS") as razred, \
                mock.patch.object(safeer_os, "os_stabilnost") as stabilnost, \
                mock.patch.object(safeer_os, "popravi_po_sesutju", return_value=False) as popravi, \
                mock.patch.object(safeer_os.os_programi, "Shramba"), \
                mock.patch.object(safeer_os.GLib, "timeout_add_seconds"), \
                mock.patch.object(safeer_os, "_predaj_tekocemu", return_value=True) as predaj, \
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tempfile.gettempdir() + "/ni-safeer-cinnamon"}):
            stabilnost.naj_bo_varni_nacin.return_value = False
            razred.return_value.run.return_value = 0
            koda = safeer_os.main()
        return koda, razred, stabilnost, popravi, napake.getvalue(), predaj

    def test_posnetek_brez_poti_je_napaka_uporabe(self):
        for argv in (["--posnetek"], ["--posnetek", ""], ["--posnetek", "  "], ["--posnetek", "--okno"],
                     ["--predvajaj", "/tmp/film.mkv", "--posnetek"]):
            koda, razred, stabilnost, popravi, napake, predaj = self._main(argv)
            self.assertEqual(koda, 2, argv)
            self.assertIn("--posnetek zahteva pot", napake, argv)
            razred.assert_not_called()
            predaj.assert_not_called()
            # Napaka uporabe nicesar ne spremeni: brez dnevnika in brez vracanja pulta po sesutju.
            stabilnost.vkljuci.assert_not_called()
            popravi.assert_not_called()

    def test_posnetek_s_potjo_kot_prej(self):
        koda, razred, _, _, _, _ = self._main(["--posnetek", "/tmp/ni.png"])
        self.assertEqual(koda, 0)
        self.assertEqual(razred.call_args.kwargs["posnetek"], "/tmp/ni.png")


class NazajVMintAbsolutnePoti(unittest.TestCase):
    OKOLJE = {"PATH": "/pot/otroka"}

    def _nazaj(self, najdi, pid=0, okolje=None):
        import safeer_os
        iskano = []

        def which(ime, path=None):
            iskano.append((ime, path))
            return najdi(ime)
        gost = SimpleNamespace(_straza_zaslona=None, shramba=None, _koncaj=lambda: None)
        with mock.patch.object(safeer_os, "videz_cinnamon", return_value={"naVoljo": True}), \
                mock.patch.object(safeer_os.zasebni_webkit, "okolje_za_zunanje", return_value=dict(self.OKOLJE if okolje is None else okolje)), \
                mock.patch.object(safeer_os.shutil, "which", side_effect=which), \
                mock.patch.object(safeer_os.subprocess, "run") as run, \
                mock.patch.object(safeer_os.subprocess, "Popen") as popen, \
                mock.patch("core.varuh_procesov.zazeni_program", return_value=pid) as zazeni, \
                mock.patch.object(safeer_os.GLib, "timeout_add"):
            safeer_os.SafeerOS._nazaj_v_mint(gost, False)
        self.zazeni = zazeni
        return run, popen, iskano

    def test_pomozna_programa_z_absolutno_potjo_in_okoljem_otroka(self):
        run, popen, iskano = self._nazaj(lambda ime: "/usr/bin/" + ime)
        self.assertEqual(iskano, [("gsettings", "/pot/otroka"), ("nemo-desktop", "/pot/otroka")])
        self.assertEqual(run.call_args.args[0][0], "/usr/bin/gsettings")
        self.assertEqual(run.call_args.kwargs["env"], self.OKOLJE)
        self.assertEqual(popen.call_args.args[0], ["/usr/bin/nemo-desktop"])
        self.assertEqual(popen.call_args.kwargs["env"], self.OKOLJE)

    def test_nenajden_program_se_ne_zazene(self):
        run, popen, iskano = self._nazaj(lambda ime: None)
        self.assertEqual([i for i, _ in iskano], ["gsettings", "nemo-desktop"], "oba sta iskana, brez izjeme vmes")
        run.assert_not_called()
        popen.assert_not_called()

    def test_brez_path_v_okolju_ne_isce_po_nasih_poteh(self):
        for okolje in ({}, {"PATH": ""}):
            _, _, iskano = self._nazaj(lambda ime: None, okolje=okolje)
            self.assertEqual(iskano, [("gsettings", os.defpath), ("nemo-desktop", os.defpath)],
                             "brez PATH otroka sistemska privzeta, ne PATH Safeer OS")

    def test_varuh_zazene_nemo_brez_pomozne_poti(self):
        run, popen, iskano = self._nazaj(lambda ime: "/usr/bin/" + ime, pid=1234)
        self.zazeni.assert_called_once_with(["nemo-desktop"], self.OKOLJE)
        run.assert_called_once()
        popen.assert_not_called()
        self.assertEqual([i for i, _ in iskano], ["gsettings"])


if __name__ == "__main__":
    unittest.main()
