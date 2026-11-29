"""Sporocila: zrcalo skrivnosti v datoteki 0600 (zaklenjena zbirka po samodejni prijavi ne ustavi kanalov)."""
import os
import stat
import tempfile
import unittest
from unittest import mock

from core.sporocila import skrivnosti as S


class ZrcaloTest(unittest.TestCase):
    def setUp(self):
        self.mapa = tempfile.TemporaryDirectory()
        self.addCleanup(self.mapa.cleanup)
        self.pot = os.path.join(self.mapa.name, "a", "zrcalo.json")
        for p in (mock.patch.object(S, "ZRCALO_POT", self.pot), mock.patch.object(S.sys, "platform", "linux"),
                  mock.patch.object(S, "_v_flatpaku", return_value=False)):
            p.start()
            self.addCleanup(p.stop)

    def _zbirka(self, vrednost=None, shrani=True):
        sec = mock.MagicMock()
        sec.password_lookup_sync.return_value = vrednost
        sec.password_store_sync.return_value = shrani
        return mock.patch.object(S, "_secret", return_value=sec), sec

    def test_shrani_ob_zaklenjeni_zbirki_ostane_v_zrcalu(self):
        p, _ = self._zbirka(shrani=False)
        with p:
            self.assertTrue(S.shrani("gmail", "geslo1"))
        self.assertEqual(stat.S_IMODE(os.stat(self.pot).st_mode), 0o600)

    def test_preberi_najprej_zrcalo_brez_iskanja_v_zbirki(self):
        p, sec = self._zbirka(shrani=False)
        with p:
            S.shrani("gmail", "geslo1")
            self.assertEqual(S.preberi("gmail"), "geslo1")
        sec.password_lookup_sync.assert_not_called()

    def test_uspesno_branje_iz_zbirke_zrcali(self):
        p, _ = self._zbirka(vrednost="iz-zbirke")
        with p:
            self.assertEqual(S.preberi("tg"), "iz-zbirke")
        self.assertEqual(S._zrcalo_beri()["tg"], "iz-zbirke")

    def test_posodobitev_prepise_zrcalo(self):
        p, _ = self._zbirka()
        with p:
            S.shrani("gmail", "staro")
            S.shrani("gmail", "novo")
            self.assertEqual(S.preberi("gmail"), "novo")

    def test_pozabi_izbrise_zrcalo(self):
        p, _ = self._zbirka()
        with p:
            S.shrani("gmail", "x")
            S.pozabi("gmail")
        self.assertNotIn("gmail", S._zrcalo_beri())


if __name__ == "__main__":
    unittest.main()
