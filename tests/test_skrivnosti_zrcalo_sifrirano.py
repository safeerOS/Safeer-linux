"""Sporocila: zrcalo skrivnosti je SIFRIRANO (tedenski pregled 9. 12. 2026 S5, lastnik: "zasifriram").

Kopija skrivnosti v datoteki ne sme biti berljiva kot navaden JSON (kopija domace mape, sinhronizacija, varnostna kopija).
Kljuc se izpelje iz oznake stroja in uporabnika (brez zbirke gesel: zaklenjena zbirka po samodejni prijavi je razlog zrcala).
"""
import json
import os
import stat
import tempfile
import unittest
from unittest import mock

from core.sporocila import skrivnosti as S

TAJNO = "TAJNO-geslo-123456"


class ZrcaloSifriranoTest(unittest.TestCase):
    def setUp(self):
        self.mapa = tempfile.TemporaryDirectory()
        self.addCleanup(self.mapa.cleanup)
        self.pot = os.path.join(self.mapa.name, "a", "zrcalo.json")
        for p in (mock.patch.object(S, "ZRCALO_POT", self.pot), mock.patch.object(S.sys, "platform", "linux"),
                  mock.patch.object(S, "_v_flatpaku", return_value=False),
                  mock.patch.object(S, "_oznaka_stroja", create=True, return_value=b"stroj-A-0123456789abcdef")):
            p.start()
            self.addCleanup(p.stop)
        sec = mock.MagicMock()
        sec.password_lookup_sync.return_value = None
        sec.password_store_sync.return_value = False
        p = mock.patch.object(S, "_secret", return_value=sec)
        p.start()
        self.addCleanup(p.stop)

    def _surovo(self) -> bytes:
        with open(self.pot, "rb") as f:
            return f.read()

    def test_datoteka_ne_vsebuje_skrivnosti_ne_imena_kljuca(self):
        self.assertTrue(S.shrani("gmail", TAJNO))
        surovo = self._surovo()
        self.assertNotIn(TAJNO.encode(), surovo)
        self.assertNotIn(b"gmail", surovo)
        self.assertEqual(stat.S_IMODE(os.stat(self.pot).st_mode), 0o600)

    def test_krozni_zapis_in_branje(self):
        S.shrani("gmail", TAJNO)
        S.shrani("tg", "drugo")
        self.assertEqual(S.preberi("gmail"), TAJNO)
        self.assertEqual(S._zrcalo_beri(), {"gmail": TAJNO, "tg": "drugo"})

    def test_staro_zrcalo_v_cistem_se_ob_prvem_branju_preseli_v_sifrirano(self):
        os.makedirs(os.path.dirname(self.pot), mode=0o700)
        fd = os.open(self.pot, os.O_WRONLY | os.O_CREAT, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"gmail": TAJNO}, f)
        self.assertEqual(S.preberi("gmail"), TAJNO)
        self.assertNotIn(TAJNO.encode(), self._surovo())
        self.assertEqual(S.preberi("gmail"), TAJNO)

    def test_spremenjen_sifrat_je_poskodovan_in_ne_prepise_ostalih(self):
        S.shrani("gmail", TAJNO)
        d = json.loads(self._surovo())
        d["c"] = d["c"][:-4] + ("AAAA" if not d["c"].endswith("AAAA") else "BBBB")
        with open(self.pot, "w", encoding="utf-8") as f:
            json.dump(d, f)
        self.assertIsNone(S._zrcalo_beri(strogo=True))
        self.assertEqual(S._zrcalo_beri(), {})
        self.assertFalse(S._zrcalo_shrani("tg", "x"))      # poskodovano zrcalo: ne prepisi ostalih skrivnosti

    def test_drug_stroj_ne_more_prebrati(self):
        S.shrani("gmail", TAJNO)
        with mock.patch.object(S, "_oznaka_stroja", return_value=b"stroj-B-fedcba9876543210"):
            self.assertEqual(S._zrcalo_beri(), {})
            self.assertIsNone(S._zrcalo_beri(strogo=True))

    def test_brez_oznake_stroja_zrcala_ni(self):
        with mock.patch.object(S, "_oznaka_stroja", return_value=b""):
            self.assertFalse(S._zrcalo_shrani("gmail", TAJNO))
        self.assertFalse(os.path.exists(self.pot))

    def test_nepopolna_ovojnica_ni_staro_zrcalo(self):
        os.makedirs(os.path.dirname(self.pot), mode=0o700)
        with open(self.pot, "w", encoding="utf-8") as f:
            json.dump({"v": 2, "gmail": "x"}, f)
        self.assertIsNone(S._zrcalo_beri(strogo=True))
        self.assertEqual(S._zrcalo_beri(), {})

    def test_brez_knjiznice_cryptography_ne_pade_in_ne_zapise_golega(self):
        import builtins
        pravi = builtins.__import__

        def lazni(ime, *a, **k):
            if ime.startswith("cryptography"):
                raise ImportError(ime)
            return pravi(ime, *a, **k)
        with mock.patch.object(builtins, "__import__", lazni):
            self.assertFalse(S._zrcalo_shrani("gmail", TAJNO))
            self.assertEqual(S._zrcalo_beri(), {})
        self.assertFalse(os.path.exists(self.pot))

    def test_pozabi_izbrise_samo_ta_kljuc(self):
        S.shrani("gmail", TAJNO)
        S.shrani("tg", "drugo")
        S.pozabi("gmail")
        self.assertEqual(S._zrcalo_beri(), {"tg": "drugo"})
        self.assertNotIn(b"drugo", self._surovo())

    def test_pozabi_na_drugem_stroju_ne_izbrise_zrcala(self):
        S.shrani("gmail", TAJNO)
        S.shrani("tg", "drugo")
        pred = self._surovo()
        with mock.patch.object(S, "_oznaka_stroja", return_value=b"stroj-B-fedcba9876543210"):
            S.pozabi("gmail")
            self.assertFalse(S._zrcalo_shrani("x", "y"))
        self.assertEqual(self._surovo(), pred)
        self.assertEqual(S._zrcalo_beri(), {"gmail": TAJNO, "tg": "drugo"})

    def test_poskodovano_zrcalo_se_pri_pozabi_odstrani_sifrirano_ostane(self):
        os.makedirs(os.path.dirname(self.pot), mode=0o700)
        with open(self.pot, "w", encoding="utf-8") as f:
            f.write("{ni json")
        S.pozabi("gmail")
        self.assertFalse(os.path.exists(self.pot))

    def test_obrnjen_bit_v_sifratu_je_poskodba_oznake(self):
        import base64
        S.shrani("gmail", TAJNO)
        d = json.loads(self._surovo())
        c = bytearray(base64.b64decode(d["c"]))
        c[0] ^= 1
        d["c"] = base64.b64encode(bytes(c)).decode()
        with open(self.pot, "w", encoding="utf-8") as f:
            json.dump(d, f)
        self.assertIsNone(S._zrcalo_beri(strogo=True))

    def test_dva_zapisa_imata_razlicen_nonce(self):
        S.shrani("gmail", TAJNO)
        n1 = json.loads(self._surovo())["n"]
        S.shrani("tg", "x")
        self.assertNotEqual(n1, json.loads(self._surovo())["n"])


if __name__ == "__main__":
    unittest.main()
