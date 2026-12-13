"""Uskladitev s TV/Mobile (najdba F6, 13. 12. 2026): opusceno seznanitev iste naprave ne zavrne naslednjega klica."""
import unittest

from core import link_hub_streznik


class OpuscenaSeznanitev(unittest.TestCase):
    def setUp(self):
        self.hub = link_hub_streznik.Hub(odtis="ab" * 32, nas_id="n-0123456789abcdef")

    def test_nov_zacetek_iste_naprave_uspe_in_zamenja_staro_prijavo(self):
        prvi = self.hub.zacni_seznanitev("n-ffffffffffffffff-os", "Telefon")
        drugi = self.hub.zacni_seznanitev("n-ffffffffffffffff-os", "Telefon")
        self.assertIn("pair_id", drugi)
        self.assertNotEqual(prvi["pair_id"], drugi["pair_id"])
        self.assertEqual(list(self.hub._prijave), [drugi["pair_id"]])

    def test_druga_naprava_ostane_nedotaknjena(self):
        a = self.hub.zacni_seznanitev("n-aaaaaaaaaaaaaaaa-os", "A")
        self.hub.zacni_seznanitev("n-bbbbbbbbbbbbbbbb-os", "B")
        self.hub.zacni_seznanitev("n-bbbbbbbbbbbbbbbb-os", "B")
        self.assertIn(a["pair_id"], self.hub._prijave)
        self.assertEqual(len(self.hub._prijave), 2)


if __name__ == "__main__":
    unittest.main()
