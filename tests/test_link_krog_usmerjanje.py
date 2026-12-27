"""Krog in usmerjanje: casi, imena, sistemska sporocila in posiljatelj."""
import json
import time
import unittest
from unittest import mock

from core import link_dostop, link_krog
from tests import test_link_mesh as tm
from tests.test_link_krog_umik_meje import _tuj_kljuc
from tests.test_link_mesh import povezi, prijava


class KrogImena(unittest.TestCase):
    def setUp(self):
        self.k = link_krog.Krog()
        self.kljuc = _tuj_kljuc()
        self.b = link_krog.id_iz_kljuca(self.kljuc)
        self.zdaj = time.time()
        self.k.zdruzi({"clani": {self.b: {"kljuc": self.kljuc, "ime": "B", "platforma": "tv",
                                          "dodano": self.zdaj - 100, "dodal": "lastnik"}}})

    def test_imena_nan_ne_pride(self):
        self.k.zdruzi_imena({"clani": {self.b: {"kljuc": self.kljuc, "ime": "X", "imenovano": "NaN"}}})
        self.assertEqual(self.k.clani[self.b]["ime"], "B")


class HubPosiljatelj(tm.Sredisca):

    def _route(self, ab, msg):
        self.a.obdelaj(ab, json.dumps({"type": "mesh.route", "payload": {"to": "tv", "msg": msg}}))

    def test_sistemsko_sporocilo_prek_soseda_ne_pride(self):
        tv = prijava(self.a, "tv")
        prijava(self.b, "pc")
        ab, _ = povezi(self.a, self.b)
        for tip in ("trust.update", "trust.proposal", "cast.devices", "pair.invite.ok"):
            self._route(ab, json.dumps({"type": tip, "sender": "pc", "payload": {}}))
            self.assertFalse([m for m in tv.vrste(tip) if m.get("sender") == "pc"], tip)

    def test_brez_posiljatelja_samo_koda_seznanitve(self):
        tv = prijava(self.a, "tv")
        prijava(self.b, "pc")
        ab, _ = povezi(self.a, self.b)
        for tip in ("pair.invite.ok", "pair.ack"):
            self._route(ab, json.dumps({"type": tip, "payload": {"secret": "x", "fp": "ab" * 32}}))
            self.assertFalse([m for m in tv.vrste(tip) if (m.get("payload") or {}).get("secret") == "x"], tip)
        for porok in (False, True):             # kodo dobi samo naprava, ki sme porociti novo
            with mock.patch.object(link_dostop, "je_porok", return_value=porok):
                self._route(ab, json.dumps({"type": "pair.code", "payload": {"code": "123456"}}))
            self.assertEqual(tv.zadnje("pair.code") is not None, porok)

    def test_relay_ne_govori_za_tujca_ali_za_nas(self):
        tv = prijava(self.a, "tv")
        prijava(self.b, "pc")
        ab, _ = povezi(self.a, self.b)
        with self.a._zaklep:
            self.a._zadnji_relay["hub-b"] = {"tujec": {"hub": "hub-x"}, "hub-a": {"hub": "hub-x"}}
        for kdo in ("tujec", "hub-a"):
            self._route(ab, json.dumps({"type": "share.text", "sender": kdo, "payload": {"text": kdo}}))
            self.assertFalse([m for m in tv.vrste("share.text") if m.get("sender") == kdo], kdo)

    def test_podvojen_kljuc_ne_pride(self):
        tv = prijava(self.a, "tv")
        prijava(self.b, "pc")
        ab, _ = povezi(self.a, self.b)
        self._route(ab, '{"type": "share.text", "sender": "tujec", "sender": "pc", "payload": {}}')
        self.assertIsNone(tv.zadnje("share.text"))

    def test_lokalna_naprava_ne_podtakne_sender_device(self):
        tv = prijava(self.a, "tv")
        tel = prijava(self.a, "tel")
        self.a.obdelaj(tv, json.dumps({"id": "1", "type": "share.text", "target": "tel",
                                       "sender_device": "n-0123456789abcdef", "payload": {"text": "x"}}))
        self.a.obdelaj(tv, json.dumps({"id": "2", "type": "share.text",
                                       "sender_device": "n-0123456789abcdef", "payload": {"text": "y"}}))
        for s in tel.vrste("share.text"):
            self.assertNotIn("sender_device", s)   # naprava brez kljuca v krogu: polja ni
        self.assertEqual(len(tel.vrste("share.text")), 2)

    def test_posredna_pot_samo_za_clana(self):
        prijava(self.b, "pc")
        povezi(self.a, self.b)
        with self.a._zaklep:
            self.a._zadnji_relay["hub-b"] = {"tujec": {"hub": "hub-x"}}
        self.a._uporabi_posredne()
        self.assertNotIn("tujec", self.a._naprave)
    def test_sosed_ne_prevzame_id_drugega_soseda(self):
        prijava(self.b, "pc")
        povezi(self.a, self.b)
        povezi(self.a, self.c)
        self.a._sosedove_naprave("hub-b", self.a._sosedje["hub-b"], {"hub-c": {"name": "C"}, "hub-b": {"name": "B"}},
                                 None)
        self.assertNotIn("hub-c", self.a._sosed_naprave.get("hub-b", set()))
        self.assertIn("hub-b", self.a._sosed_naprave.get("hub-b", set()))   # lastni odjemalec soseda (id_za_oglas)


if __name__ == "__main__":
    unittest.main()
