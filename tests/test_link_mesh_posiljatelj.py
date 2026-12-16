"""Sosednje sredisce ne sme govoriti v imenu naprave, ki ni za njim ."""
import json
import unittest

from tests import test_link_mesh as tm
from tests.test_link_mesh import povezi, prijava


class MeshPosiljatelj(unittest.TestCase):
    setUp = tm.Mesh.setUp
    tearDown = tm.Mesh.tearDown

    def _route(self, ab, sporocilo):
        self.a.obdelaj(ab, json.dumps({"type": "mesh.route", "payload": {"to": "tv", "msg": json.dumps(sporocilo)}}))

    def test_relay_za_neposredno_napravo_ne_velja(self):
        tv = prijava(self.a, "tv")
        prijava(self.a, "tel")                    # tel je pri nas neposredno
        prijava(self.b, "pc")
        ab, _ = povezi(self.a, self.b)
        with self.a._zaklep:                      # b trdi, da tel posreduje on
            self.a._zadnji_relay["hub-b"] = {"tel": {"hub": "hub-x"}}
        self._route(ab, {"id": "x", "type": "share.screen", "sender": "tel", "payload": {}})
        self.assertIsNone(tv.zadnje("share.screen"))

    def test_sender_device_izracuna_sredisce(self):
        tv = prijava(self.a, "tv")
        prijava(self.b, "pc")
        ab, _ = povezi(self.a, self.b)
        self._route(ab, {"id": "x", "type": "chat.send", "sender": "pc", "sender_device": "n-0123456789abcdef",
                         "payload": {"text": "zivjo"}})
        prejeto = tv.zadnje("chat.send")
        self.assertIsNotNone(prejeto)
        self.assertNotEqual(prejeto.get("sender_device"), "n-0123456789abcdef")

