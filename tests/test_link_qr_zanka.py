"""Prijavno okno ob starejsem srediscu brez qr_dokaz neha obnavljati kodo (lastna datoteka: safeer_link nalozi WebKit)."""
import unittest
from unittest import mock

from core import link_hub, safeer_link


class StarHubUstaviZanko(unittest.TestCase):
    def test_prijavno_okno_pove_in_neha(self):
        s = object.__new__(safeer_link.SafeerLink)
        odzivi = []
        s._qr_rod, s._qr = 0, None
        preklici = []
        s._preklici_qr = lambda: preklici.append(s._qr)
        s._hub = lambda: "wss://h:8990/cast/ws"
        s._id = s._ime = lambda: "n"
        s._odziv = lambda *a: odzivi.append(a)
        s._prijave_kode_drugje = lambda *a: []
        s._v_ozadju = lambda *a: None
        prijava = {"povezava": "x", "velja": 300, "koda": "123456"}
        with mock.patch.object(link_hub, "zacni_qr", return_value=prijava), \
                mock.patch.object(link_hub, "qr_svg", return_value=""), \
                mock.patch.object(link_hub, "stanje_qr", side_effect=[(None, "hub_star")]), \
                mock.patch.object(safeer_link.time, "sleep", lambda _s: None):
            s._zacni_qr_notranje()
        self.assertEqual(odzivi[-1], ("qr", {"napaka": "hub_star"}))
        self.assertEqual(len(preklici), 2, "ob koncu preklice vse prijave iste kode")

    def test_zastarel_odgovor_ne_prepise_nove_prijave(self):
        s = object.__new__(safeer_link.SafeerLink)
        odzivi = []
        s._qr_rod, s._qr = 0, None
        preklici = []
        s._preklici_qr = lambda: preklici.append(1)
        s._hub = lambda: "wss://h:8990/cast/ws"
        s._id = s._ime = lambda: "n"
        s._odziv = lambda *a: odzivi.append(a)
        s._prijave_kode_drugje = lambda *a: []
        s._v_ozadju = lambda *a: None

        def stanje(*_a):
            s._qr_rod += 1              # uporabnik medtem zacne novo prijavo
            return None, "hub_star"
        with mock.patch.object(link_hub, "zacni_qr", return_value={"povezava": "x", "velja": 300, "koda": "1"}), \
                mock.patch.object(link_hub, "qr_svg", return_value=""), \
                mock.patch.object(link_hub, "stanje_qr", side_effect=stanje), \
                mock.patch.object(safeer_link.time, "sleep", lambda _s: None):
            s._zacni_qr_notranje()
        self.assertEqual([a for a in odzivi if "napaka" in a[1]], [])
        self.assertEqual(len(preklici), 1, "samo preklic ob zacetku, ne nove prijave")


if __name__ == "__main__":
    unittest.main()
