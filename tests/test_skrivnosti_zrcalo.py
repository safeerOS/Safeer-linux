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

    def test_simlink_in_poskodovan_json_zavrnjena(self):
        # PREGLED-137 #4 + PREGLED-138 N4: O_NOFOLLOW zavrne simlink; poskodovan JSON se ne prepise.
        os.makedirs(os.path.dirname(self.pot), mode=0o700, exist_ok=True)
        tarca = os.path.join(self.mapa.name, "tarca.json")
        with open(tarca, "w", encoding="utf-8") as f:
            f.write('{"gmail":"tuj"}')
        os.symlink(tarca, self.pot)
        self.assertIsNone(S._zrcalo_beri(strogo=True))
        self.assertFalse(S._zrcalo_shrani("gmail", "nov"))
        os.unlink(self.pot)
        with open(self.pot, "w", encoding="utf-8") as f:
            f.write("{pokvarjeno")
        self.assertFalse(S._zrcalo_shrani("gmail", "nov"))
        with open(self.pot, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{pokvarjeno")

    def test_pozabi_ne_ustvari_manjkajoce_mape_in_skrije_ob_zasedenem_zaklepu(self):
        # PREGLED-138 N2 + N3: brez ustvarjanja mape/locka; ob drzi=False pozabljenega kljuca ne vrne vec.
        import contextlib
        from core import shramba_json

        @contextlib.contextmanager
        def ni_zaklepa(_pot):
            yield False

        S._zrcalo_pozabi("manjka")
        self.assertFalse(os.path.exists(os.path.dirname(self.pot)))
        self.addCleanup(S._ZRCALO_POZABLJENO.discard, "manjka")
        self.addCleanup(S._ZRCALO_POZABLJENO.discard, "gmail")

        p, _ = self._zbirka(vrednost=None, shrani=False)
        with p:
            self.assertTrue(S.shrani("gmail", "tajno123"))
            with mock.patch.object(shramba_json, "zaklep_zapisa", ni_zaklepa):
                self.assertFalse(S._zrcalo_shrani("tg", "x"))
                S._zrcalo_pozabi("gmail")
                # Neuspesen poskus ponovnega shranjevanja ne sme odstraniti oznake pozabljenega kljuca.
                self.assertFalse(S._zrcalo_shrani("gmail", "novo"))
            self.assertIsNone(S.preberi("gmail"))


if __name__ == "__main__":
    unittest.main()
