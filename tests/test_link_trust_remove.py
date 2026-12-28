"""trust.remove (lastnik 28. 12.): naprava s polnim dostopom odstrani drugo tudi, ko sama ne vodi Linka.
Oblika ukaza je skupna z Androidom."""
import json
import time
import unittest
from unittest import mock

import test_link_podpis_sredisca as P
from core import link_dostop, safeer_link

L = safeer_link.SafeerLink


class TrustRemove(unittest.TestCase):
    seja, kljuc, dokaz = P.PodpisSredisca.seja, P.PodpisSredisca.kljuc, P.PodpisSredisca.dokaz
    post, povabi, pridruzi, prijavi = (P.PodpisSredisca.post, P.PodpisSredisca.povabi, P.PodpisSredisca.pridruzi,
                                       P.PodpisSredisca.prijavi)

    def setUp(self):
        P.PodpisSredisca.setUp(self)
        for i, k in ((self.a, self.k_a), (self.b, self.k_b)):
            self.krog.dodaj(i, k, "Naprava", "android", self.nas)

    def poslji(self, p, cilj):
        o = json.loads(self.hub.obdelaj(p, json.dumps({"id": "r1", "type": "trust.remove", "payload": {"device_id": cilj}})))
        self.assertEqual(o["type"], "trust.ack")
        self.assertEqual(o["ref_id"], "r1")
        return o["status"], o.get("error_code", "")

    def porok(self, da):
        return mock.patch.object(link_dostop, "je_porok", lambda i: da)

    def test_s_polnim_dostopom_odstrani(self):
        p = self.prijavi(self.a)
        with self.porok(True):
            self.assertEqual(self.poslji(p, self.b), ("accepted", ""))
        self.assertIsNone(self.krog.clan_za_id(self.b))

    def test_brez_polnega_dostopa_ne(self):
        p = self.prijavi(self.a)
        with self.porok(False):
            self.assertEqual(self.poslji(p, self.b), ("rejected", "ni_dostopa"))
        self.assertIsNotNone(self.krog.clan_za_id(self.b))

    def test_sredisca_sebe_in_neznane_ne(self):
        p = self.prijavi(self.a)
        with self.porok(True):
            self.assertEqual(self.poslji(p, self.nas), ("rejected", "sredisce"))
            self.assertEqual(self.poslji(p, self.a), ("rejected", "ta_naprava"))
            self.assertEqual(self.poslji(p, "n-0000000000000000"), ("rejected", "ni_znana"))
        self.assertIsNotNone(self.krog.clan_za_id(self.a))

    def test_sredisce_pod_idjem_s_pripono_ne_odstrani_sebe(self):
        # Mesh sredisce ima lahko nas_id s pripono (id_za_oglas); zascita mora gledati jedro kljuca.
        self.krog.dodaj(self.nas + "-control", self.k_nas, "Sredisce", "linux", self.nas)
        self.hub.nas_id = self.nas + "-control"
        p = self.prijavi(self.a)
        with self.porok(True):
            for cilj in (self.nas, self.nas + "-os", self.nas + "-control"):
                self.assertEqual(self.poslji(p, cilj), ("rejected", "sredisce"), cilj)
        self.assertIsNotNone(self.krog.clan_za_id(self.nas))

    def test_potrdilo_pove_kaj_je_odstranjeno(self):
        p = self.prijavi(self.a)
        with self.porok(True):
            o = json.loads(self.hub.obdelaj(p, json.dumps(
                {"id": "r2", "type": "trust.remove", "payload": {"device_id": self.b}})))
        self.assertEqual(o.get("removed"), self.b)

    def test_seje_odidejo_povabljena_ostane(self):
        zeton = self.seja(self.b)
        otrok = "povabljena-naprava"
        self.krog.dodaj(otrok, self.kljuc("otrok"), "Povabljena", "android", self.b)
        self.assertIsNotNone(self.krog.clan(otrok))
        p = self.prijavi(self.a)
        with self.porok(True):
            self.assertEqual(self.poslji(p, self.b), ("accepted", ""))
        self.assertIsNone(self.hub.naprava_zetona(zeton))
        self.assertIsNotNone(self.krog.clan(otrok), "brez kaskade")

    def test_brez_dokaza_s_podpisom_ne(self):
        p = self.prijavi(self.a, podpis=False)
        with self.porok(True):
            self.assertEqual(self.poslji(p, self.b), ("rejected", "ni_prijavljena"))
        self.assertIsNotNone(self.krog.clan_za_id(self.b))

class Odjemalec(unittest.TestCase):
    """Racunalnik, ki Linka ne vodi, prosi sredisce in strani pove, kaj je sredisce naredilo."""

    def most(self):
        m = mock.MagicMock()
        m._odstranitve = {"r7": "n-x"}
        return m

    def odziv(self, sporocilo):
        m = self.most()
        L._na_sporocilo_huba(m, sporocilo)
        return [c.args for c in m._odziv.call_args_list]

    def test_sredisce_sprejme(self):
        self.assertEqual(self.odziv({"type": "trust.ack", "ref_id": "r7", "status": "accepted", "removed": "n-x"}),
                         [("odstranjeno", {"id": "n-x", "ok": True})])

    def test_sredisce_zavrne(self):
        self.assertEqual(self.odziv({"type": "trust.ack", "ref_id": "r7", "status": "rejected", "error_code": "ni_dostopa"}),
                         [("odstranjeno", {"id": "n-x", "ok": True, "tukaj": True})])

    def test_staro_sredisce(self):
        self.assertEqual(self.odziv({"type": "error", "ref_id": "r7", "error_code": "neznan_tip"}),
                         [("odstranjeno", {"id": "n-x", "ok": True, "tukaj": True, "posodobi": True})])

    def test_staro_sredisce_sprejme_brez_dokaza(self):
        # Sredisce do 1.0.149 sporocilo brez cilja razposlje in vrne trust.ack accepted, ne da bi kaj odstranilo.
        self.assertEqual(self.odziv({"type": "trust.ack", "ref_id": "r7", "status": "accepted"}),
                         [("odstranjeno", {"id": "n-x", "ok": True, "tukaj": True, "posodobi": True})])

    def test_staro_sredisce_z_drugo_potrditvijo(self):
        self.assertEqual(self.odziv({"type": "cast.ack", "ref_id": "r7", "status": "accepted"}),
                         [("odstranjeno", {"id": "n-x", "ok": True, "tukaj": True, "posodobi": True})])

    def test_sporocilo_druge_naprave_ni_odgovor_sredisca(self):
        self.assertEqual(self.odziv({"type": "trust.ack", "ref_id": "r7", "status": "accepted", "sender": "n-y"}), [])


if __name__ == "__main__":
    unittest.main()
