"""Lina posodobi Safeer OS z GitHuba samo, ce ima izdaja SHA256SUMS.sig (Ed25519, kljuc izdaj Safeer). Tok podpisa v tem
repozitoriju do 19. 12. 2026 ni obstajal, zato Lina ni namestila nobene izdaje (»Izdaja ni podpisana s kljucem Safeer«)."""
import os
import unittest

import yaml

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POT = os.path.join(KOREN, ".github", "workflows", "podpis-izdaje.yml")
# SHA-256 oblike DER javnega kljuca izdaj (enako JAVNI_KLJUC_IZDAJ v Lini, src/lib/lina/posodobitev.server.ts)
ODTIS = "a3ae3bcb5b6de559199ee5212bf04d9b25c9e45ea499b635f7869821971a0b56"


class PodpisIzdaje(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.isfile(POT), "manjka .github/workflows/podpis-izdaje.yml: izdaje ostanejo nepodpisane")
        with open(POT, encoding="utf-8") as f:
            self.besedilo = f.read()
        self.potek = yaml.safe_load(self.besedilo)

    def test_tece_ob_objavi_in_v_okolju_s_kljucem(self):
        na = self.potek[True]  # YAML 1.1: kljuc »on« se prebere kot True
        self.assertEqual(na["release"]["types"], ["published"])
        posel = self.potek["jobs"]["podpis"]
        self.assertEqual(posel["environment"], "podpis-izdaj")
        self.assertEqual(posel["if"], "startsWith(github.event.release.tag_name || inputs.oznaka, 'v')")
        self.assertEqual(self.potek["env"]["ODTIS_KLJUCA"], ODTIS)

    def test_brez_kode_repozitorija_in_tujih_akcij(self):
        # v poslu s kljucem ne tece koda iz repozitorija
        koraki = self.potek["jobs"]["podpis"]["steps"]
        self.assertFalse([k for k in koraki if "uses" in k])
        self.assertIn("sha256sum --check --strict SHA256SUMS", self.besedilo)
        self.assertIn("openssl pkeyutl -sign -rawin", self.besedilo)
        self.assertIn('gh release upload "$OZNAKA" "$IZDAJA/SHA256SUMS.sig"', self.besedilo)


if __name__ == "__main__":
    unittest.main()
