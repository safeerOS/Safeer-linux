"""Pregled 3.1-3.3 (11. 12. 2026): vrata 0 prek Huba, zaprtje TLS ob slabi glavi, tekme okna gledalca."""
import json
import threading
import types
import unittest
from unittest import mock

import safeer_control
from core import link_gledalec

SEJA = {"ok": True, "data": {"port": 40123, "fp": "ab" * 32, "token": "zeton-zeton"}}


class VrataInVticnica(unittest.TestCase):
    def test_vrata_huba_nic_ne_gredo_na_vrata_seje(self):
        g = link_gledalec.Gledalec("", SEJA, vrata_huba=lambda: 0)
        with mock.patch.object(link_gledalec.socket, "create_connection", side_effect=OSError) as povezi:
            with self.assertRaises(link_gledalec.NapakaGledalca):
                g._odpri_prek_huba(g.vrata_huba)
        povezi.assert_not_called()

    def test_slaba_glava_zapre_tls(self):
        g = link_gledalec.Gledalec("192.0.2.10", SEJA)
        surova, varna = mock.Mock(), mock.Mock()
        with mock.patch.object(g, "_odpri", return_value=(surova, varna)), \
                mock.patch.object(g, "_vrstica", return_value=b"ni json"):
            with self.assertRaises(ValueError):
                g.povezi()
        varna.close.assert_called_once()


def _okno():
    okno = mock.MagicMock()
    okno.zaprto = False
    okno._ponovi_rod = 0
    okno._ponovi_zaklep = threading.Lock()
    return okno


class TekmeOkna(unittest.TestCase):
    def test_zaprto_med_povezovanjem_ne_pusti_zvoka(self):
        okno = _okno()
        zaprt = []

        class _Gledalec:
            def __init__(self, *_a, **_k):
                pass

            def povezi(self):
                okno.zaprto = True                  # uporabnik zapre okno med povezovanjem
                return types.SimpleNamespace(sirina=1, visina=1, podatki={})

            def okvirji(self):
                return iter(())

            def zapri(self):
                zaprt.append(1)

        with mock.patch.object(safeer_control, "Gledalec", _Gledalec), \
                mock.patch.object(safeer_control.threading, "Thread") as nit, \
                mock.patch.object(safeer_control.GLib, "idle_add") as idle:
            safeer_control.OddaljeniGledalec._zacni(okno, {"naslov": "192.0.2.10", "seja": {}})
            nit.call_args.kwargs["target"]()
        okno._pripravi_zvok.assert_not_called()
        idle.assert_not_called()
        self.assertEqual(zaprt, [1])

    def test_povezano_po_zaprtju_ne_naredi_nic(self):
        okno = _okno()
        okno.zaprto = True
        self.assertFalse(safeer_control.OddaljeniGledalec._povezano(okno))
        okno.dogodki.grab_focus.assert_not_called()

    def test_starejse_ponovi_ne_prepise_novejsega(self):
        okno = _okno()
        okno.control._nova_oddaljena_seja.return_value = {"ok": True}
        delavci, klici = [], []
        with mock.patch.object(safeer_control.threading, "Thread") as nit, \
                mock.patch.object(safeer_control.GLib, "idle_add", side_effect=lambda f, *a: klici.append((f, a))):
            for _ in range(2):
                safeer_control.OddaljeniGledalec._ponovi(okno)
                delavci.append(nit.call_args.kwargs["target"])
            delavci[1]()
            delavci[0]()                            # starejsa nit konca zadnja
        for f, a in klici:
            f(*a)
        self.assertEqual(okno.control._nova_oddaljena_seja.call_count, 1)
        self.assertEqual(okno._zacni.call_count, 1)


if __name__ == "__main__":
    unittest.main()
