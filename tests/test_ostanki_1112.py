"""Ostanki pregledov (11. 12. 2026): 169.254 pri medijskih streznikih, zakasnjeno okno zaslona, napaka starega cevovoda."""
import types
import unittest
from unittest import mock

import safeer_control
from core import media_servers

Okno = safeer_control.OddaljeniGledalec


class Nepovezavni(unittest.TestCase):
    def test_http_na_169_254_zavrnjen_domace_ostane(self):
        self.assertFalse(media_servers.dovoljen_naslov("http://169.254.169.254/latest"))
        self.assertFalse(media_servers.dovoljen_naslov("http://[::ffff:169.254.1.1]/"))
        self.assertTrue(media_servers.dovoljen_naslov("http://192.168.1.5:8096/"))


class ZaslonskeTekme(unittest.TestCase):
    def test_prehitena_zahteva_ne_odpre_okna_in_ustavi_sejo(self):
        c = types.SimpleNamespace(_zaslon_zahteva=2, _oddaljeni_gledalec=None, _ustavi_ce_velja=mock.Mock(),
                                  _dodaj_okno=mock.Mock())
        with mock.patch.object(safeer_control, "OddaljeniGledalec") as razred, \
                mock.patch.object(safeer_control.threading, "Thread") as nit:
            safeer_control.SafeerControl._odpri_oddaljeni_gledalec(c, "A", {}, False, None, 1, 7)
        razred.assert_not_called()
        self.assertEqual(nit.call_args.kwargs["args"], ("A", 7))
        self.assertIs(nit.call_args.kwargs["target"], c._ustavi_ce_velja)

    def test_napaka_starega_cevovoda_ne_prekrije_nove_seje(self):
        okno = mock.MagicMock()
        sporocilo = mock.Mock()
        sporocilo.parse_error.return_value = ("x", "")
        with mock.patch.object(safeer_control.GLib, "idle_add") as idle:
            Okno._gst_napaka(okno, object(), sporocilo)
            idle.assert_not_called()
            Okno._gst_napaka(okno, okno.pipeline.get_bus(), sporocilo)
            idle.assert_called_once()


if __name__ == "__main__":
    unittest.main()
