"""Umik clana mora veljati ne glede na `dodano`, ki ga je clan izbral sam (ogromen, neskoncen ali NaN cas)."""
import base64
import os
import shutil
import subprocess
import tempfile
import time
import unittest

from core import link_krog

OPENSSL = shutil.which("openssl") or ""   # polna pot (Suricode 16. 12. 2026)


def _tuj_kljuc() -> str:
    mapa = tempfile.mkdtemp(prefix="safeer-umik-")
    try:
        k = os.path.join(mapa, "k.pem")
        if not OPENSSL:
            raise unittest.SkipTest("openssl ni na PATH")
        subprocess.run([OPENSSL, "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", k],
                       check=True, capture_output=True)
        der = subprocess.run([OPENSSL, "pkey", "-in", k, "-pubout", "-outform", "DER"],
                             check=True, capture_output=True).stdout
        return base64.b64encode(der).decode("ascii")
    finally:
        shutil.rmtree(mapa, ignore_errors=True)


class UmikNeGlede(unittest.TestCase):
    def setUp(self):
        self.k = link_krog.Krog()
        self.kljuc = _tuj_kljuc()
        self.b = link_krog.id_iz_kljuca(self.kljuc)
        self.k.zdruzi({"clani": {self.b: {"kljuc": self.kljuc, "ime": "B", "platforma": "tv",
                                          "dodano": time.time() - 100, "dodal": "lastnik"}}})
        self.assertTrue(self.k.je_clan(self.b))

    def _clan_prepise(self, dodano):
        # Isti kljuc brez podpisa (krog od huba, trust.update): clan si sam nastavi `dodano`.
        self.k.zdruzi({"clani": {self.b: {"kljuc": self.kljuc, "ime": "B", "platforma": "tv",
                                          "dodano": dodano, "dodal": "lastnik"}}})

    def test_ogromen_dodano_se_da_umakniti(self):
        self._clan_prepise(1e18)
        self.k.umakni(self.b, "lastnik")
        self.assertFalse(self.k.je_clan(self.b))

    def test_neskoncen_in_nan_dodano_ne_obvelja(self):
        for vrednost in ("Infinity", float("inf"), float("nan"), "NaN", 1e300):
            self._clan_prepise(vrednost)
            self.k.umakni(self.b, "lastnik")
            self.assertFalse(self.k.je_clan(self.b), vrednost)

    def test_umakni_vrne_false_ce_clan_ostane(self):
        """Umik, ki clana ne odstrani, ne sme porocati uspeha."""
        self._clan_prepise(1e18)
        ok = self.k.umakni(self.b, "lastnik")
        self.assertEqual(ok, not self.k.je_clan(self.b))

    def test_neskoncen_umik_ne_obvelja(self):
        self.k.zdruzi({"umiki": {self.b: {"umaknjeno": "NaN", "umaknil": "x"}}}, lokalno=True)
        self.k.zdruzi({"umiki": {self.b: {"umaknjeno": float("inf"), "umaknil": "x"}}}, lokalno=True)
        self.assertNotIn(self.b, self.k.umiki)


if __name__ == "__main__":
    unittest.main()
