"""Lastnik 29. 11. 2026: »Predvajaj na« in »Poslji na napravo« sta ena funkcija. Film iz kataloga tece prek lokalnega
posrednika (ponudba datoteke ga ne more predati), zato na napravo gre identiteta (IMDb)."""
import unittest

from core import predvajaj_na_tv


class IdentitetaTest(unittest.TestCase):
    def test_film_iz_url_dodatka(self):
        r = predvajaj_na_tv.identiteta({"vrsta": "film", "naslov": "Test", "url": "stremio:https://a.si|movie|tt1234567"})
        self.assertEqual(r, {"vrsta": "film", "id": "tt1234567", "naslov": "Test"})
        self.assertIsNotNone(predvajaj_na_tv.polja_sporocila(r))

    def test_film_iz_imdb_polja_in_razlicic(self):
        self.assertEqual(predvajaj_na_tv.identiteta({"vrsta": "film", "imdb_id": "tt7654321", "naslov": "A"})["id"], "tt7654321")
        r = predvajaj_na_tv.identiteta({"vrsta": "film", "naslov": "A", "razlicice": [{"url": "stremio:h|movie|tt1111111"}]})
        self.assertEqual(r["id"], "tt1111111")

    def test_epizoda_rabi_sezono_in_epizodo(self):
        item = {"vrsta": "serija", "naslov": "S", "url": "stremio:h|series|tt2222222"}
        self.assertIsNone(predvajaj_na_tv.identiteta(item))
        r = predvajaj_na_tv.identiteta(dict(item, sezona=2, epizoda=5))
        self.assertEqual((r["vrsta"], r["sezona"], r["epizoda"]), ("epizoda", "2", "5"))

    def test_brez_imdb_ni_identitete(self):
        self.assertIsNone(predvajaj_na_tv.identiteta({"vrsta": "film", "url": "https://x.si/a.mp4"}))
        self.assertIsNone(predvajaj_na_tv.identiteta(None))


if __name__ == "__main__":
    unittest.main()
