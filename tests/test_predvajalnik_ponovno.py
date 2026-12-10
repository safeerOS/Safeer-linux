"""A8: video z omrezja, ki se sredi predvajanja prekine, se tiho znova poveze na istem mestu (brez sporocila, lastnik
18. 10. 2026). A12: zamik podnapisov in zvoka ostane pri posnetku do konca seje."""
import unittest
from types import SimpleNamespace

from core import os_predvajalnik as op
from tests.test_os_predvajalnik import PredvajalnikTests


class Ponovno(unittest.TestCase):
    setUp = PredvajalnikTests.setUp

    def _napaka(self):
        napaka = SimpleNamespace(domain="gst-resource-error-quark", code=9)
        self.player._sporocilo(None, SimpleNamespace(type="error", parse_error=lambda: (napaka, "")))

    def test_prekinjen_video_nadaljuje_najvec_trikrat(self):
        self.player.dodaj("https://example.test/film.mp4", vrsta="video")
        self.player._nalozeno = True
        for _ in range(op.NAJVEC_OBNOVITEV):
            self.element.stanja.clear()
            self._napaka()
            self.assertEqual(self.player.stanje, "predvaja")
            self.assertEqual(self.element.stanja, ["null", "playing"])
            self.assertEqual(self.player._cakaj_zacetek, 25)
        self._napaka()
        self.assertEqual(self.player.stanje, "ustavljeno")

    def test_zaporedne_napake_istega_vira_so_en_poskus(self):
        cakajoci = []
        self.player.zakasni = lambda _ms, f: cakajoci.append(f)
        self.player.dodaj("https://example.test/film.mp4", vrsta="video")
        self.player._nalozeno = True
        self._napaka()
        self._napaka()
        self.assertEqual((len(cakajoci), self.player._obnovitve, self.player.stanje), (1, 1, "predvaja"))
        cakajoci[0]()
        self._napaka()
        self.assertEqual((len(cakajoci), self.player._obnovitve), (2, 2))

    def test_zamik_ostane_pri_posnetku(self):
        self.player.dodaj("https://example.test/a.mp4", vrsta="video")
        self.player.dodaj("https://example.test/b.mp4", vrsta="video")
        self.player.nastavi_zamik("podnapisi", 500)
        self.player.predvajaj(1)
        self.assertEqual(self.player.zamik_podnapisov, 0)
        self.player.predvajaj(0)
        self.assertEqual(self.player.zamik_podnapisov, 500)


del PredvajalnikTests
