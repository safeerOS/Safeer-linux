"""Ponovitev ukaza samo za branje (ukaz_pocakaj): ni_poti se ne sme izgubiti v "cas".

Ce po premoru PONOVI_PO_NI_POTI_S ne ostane casa za ponovitev ali ponovitve ni mogoce poslati,
mora klicatelj takoj dobiti prvotni izid ni_poti, ne pa cakati do roka in dobiti "Naprava ni odgovorila".
"""
import threading
import time
import unittest
from unittest import mock


class PonoviNiPoti(unittest.TestCase):
    def setUp(self):
        from core import safeer_link      # GTK4 + WebKitGTK 6.0
        self.safeer_link = safeer_link
        self.link = safeer_link.SafeerLink.__new__(safeer_link.SafeerLink)
        self.link._cakajoci = {}
        self.poslano = []
        self.uspesno = {1: True}
        povezava = mock.Mock()
        povezava.tece = True
        povezava.poslji = self._poslji
        self.link.povezava = povezava

    def _poslji(self, s):
        self.poslano.append(s)
        if len(self.poslano) == 1:
            o = {"type": "control.ack", "status": "rejected", "error_code": "ni_poti", "error": "x", "ref_id": s["id"]}
            threading.Timer(0.01, self.link._ukaz_odziv, args=(o,)).start()
        return self.uspesno.get(len(self.poslano), False)

    def test_premalo_casa_vrne_ni_poti_takoj(self):
        with mock.patch.object(self.safeer_link, "PONOVI_PO_NI_POTI_S", 5.0):
            zacetek = time.monotonic()
            r = self.link.ukaz_pocakaj("tablica", "play.state", {}, cas=1.0)
        self.assertEqual(r["koda"], "ni_poti")
        self.assertLess(time.monotonic() - zacetek, 0.5)
        self.assertEqual(len(self.poslano), 1)
        self.assertEqual(self.link._cakajoci, {})

    def test_neuspela_ponovitev_ohrani_ni_poti(self):
        with mock.patch.object(self.safeer_link, "PONOVI_PO_NI_POTI_S", 0.01):
            r = self.link.ukaz_pocakaj("tablica", "apps.list", {}, cas=1.0)
        self.assertEqual(r["koda"], "ni_poti")
        self.assertEqual(len(self.poslano), 2)
        self.assertEqual(self.link._cakajoci, {})


if __name__ == "__main__":
    unittest.main()
