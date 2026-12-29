"""QR prijavo sme brez zetona potrditi clan kroga s podpisom svojega kljuca (lastnik 28. 12. 2026)."""
import base64
import hashlib
import json
import os
import unittest

import test_link_podpis_sredisca as ps
from core import link_hub_streznik, link_krog, link_kripto, link_ws


class Vektor(unittest.TestCase):
    def test_skupni_primeri(self):
        pot = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skupni-primeri", "link-qr-podpis.json")
        with open(pot, encoding="utf-8") as d:
            for p in json.load(d)["primeri"]:
                self.assertEqual(link_krog.podatki_za_qr(p["odtis"], p["nonce"], p["device_id"], p["dejanje"], p["qr_id"]),
                                 p["podatki"].encode("utf-8"))


class QrSPodpisom(unittest.TestCase):
    setUp, kljuc, post, dokaz = (getattr(ps.PodpisSredisca, i) for i in ("setUp", "kljuc", "post", "dokaz"))

    def prijava(self, dokazana=False):
        k = self.kljuc("nova%d" % dokazana)
        i = link_krog.id_iz_kljuca(k)
        zgoscena = hashlib.sha256(b"skrivnost").hexdigest()
        q = self.post("/cast/pair/qr/start", {"device_id": i, "name": "Nova", "platform": "android", "secret_sha256": zgoscena,
                                              "poll_secret": "p" * 20, **(self.dokaz(zgoscena, i, k) if dokazana else {})})
        return q["qr_id"], i

    def telo(self, dejanje, qr_id, kdo, kljuc, nonce=None):
        nonce = nonce or self.post("/cast/auth/challenge", {"device_id": kdo})["nonce"]
        podatki = link_krog.podatki_za_qr(self.hub.odtis, nonce, kdo, dejanje, qr_id)
        return {"qr_id": qr_id, "secret": "skrivnost", "device_id": kdo, "nonce": nonce,
                "signature": base64.b64encode(link_kripto.podpisi(self.poti[kljuc], podatki)).decode()}

    def zeton(self, qr_id, i):
        return self.post("/cast/pair/qr/status", {"qr_id": qr_id, "device_id": i, "poll_secret": "p" * 20}).get("token")

    def test_clan_s_polnim_dostopom_vidi_in_odobri(self):
        self.polni.add(self.a)
        qr_id, i = self.prijava()
        o = self.post("/cast/pair/qr/info", self.telo("info", qr_id, self.a, self.k_a))
        self.assertEqual(o["device_id"], i)
        self.assertTrue(self.post("/cast/pair/qr/approve", self.telo("approve", qr_id, self.a, self.k_a))["approved"])
        self.assertTrue(self.zeton(qr_id, i))

    def test_clan_brez_polnega_dostopa_doda_samo_napravo_z_dokazom(self):
        """Isto pravilo kot z zetonom (in kot na Androidu); brez dokaza kljuca se vedno rabi poroka."""
        for dokazana in (False, True):
            qr_id, i = self.prijava(dokazana)
            self.post("/cast/pair/qr/info", self.telo("info", qr_id, self.a, self.k_a))
            o = self.post("/cast/pair/qr/approve", self.telo("approve", qr_id, self.a, self.k_a),
                          pricakovano=200 if dokazana else 409)
            self.assertEqual(o.get("reason"), None if dokazana else "rabi_poroka")
            zeton = self.zeton(qr_id, i)
            self.assertEqual(bool(zeton), dokazana)
            if dokazana:
                self.assertEqual(self.hub._porok_naprave(zeton), "")

    def test_zavrnitve(self):
        self.polni.add(self.a)
        qr_id, _ = self.prijava()

        def zavrni(telo):
            self.post("/cast/pair/qr/approve", telo, pricakovano=401)
        dober = self.telo("approve", qr_id, self.a, self.k_a)
        self.post("/cast/pair/qr/approve", dober)
        zavrni(dober)                                                   # isti izziv drugic
        zavrni(self.telo("info", qr_id, self.a, self.k_a))              # podpis za drugo dejanje
        zavrni(dict(self.telo("approve", qr_id, self.a, self.k_a), qr_id="0" * len(qr_id)))
        zavrni(self.telo("approve", qr_id, self.a, self.k_b))           # tuj kljuc
        zavrni(dict(self.telo("approve", qr_id, self.a, self.k_a), qr_id="", secret="123456"))
        pozneje = self.telo("approve", qr_id, self.a, self.k_a)
        self.krog.umakni(self.a, self.nas)
        zavrni(pozneje)                                                 # umaknjen clan

    def test_potekel_in_tuj_izziv(self):
        self.polni.add(self.a)
        qr_id, _ = self.prijava()
        tuj = self.post("/cast/auth/challenge", {"device_id": self.zrtev})["nonce"]
        self.post("/cast/pair/qr/approve", self.telo("approve", qr_id, self.a, self.k_a, tuj), pricakovano=401)
        star, ura = self.telo("approve", qr_id, self.a, self.k_a), self.hub.ura
        self.hub.ura = lambda: ura() + link_hub_streznik.IZZIV_VELJA_S + 1
        self.post("/cast/pair/qr/approve", star, pricakovano=401)

    def test_odobritelj_je_id_iz_kroga(self):
        qr_id, _ = self.prijava()
        t = self.telo("info", qr_id, self.a + "-pripona", self.k_a)
        self.assertEqual(self.hub.odobritelj_s_podpisom(t["device_id"], t["nonce"], t["signature"], "info", qr_id)[0], self.a)

    def test_surogat_v_id_ju_ne_dobi_izziva(self):
        for pripona in ("-\ud800", "-a\nb"):
            self.post("/cast/auth/challenge", {"device_id": self.a + pripona}, pricakovano=401)

    def test_neveljaven_znak_ne_ustavi_posiljanja(self):
        poslano = []
        p = link_ws.Povezava.__new__(link_ws.Povezava)
        p._v_vrsto = lambda surovo, nadomesti=None: poslano.append(surovo) or True
        self.assertTrue(p.poslji('{"name": "a\ud800b"}'))
        self.assertTrue(link_hub_streznik._json({"name": "a\ud800b"}))
        self.assertIn(b"a?b", poslano[0])

    def test_qr_id_ni_nujno_sestnajstiski(self):
        """Protokol: qr_id ni prazen in nima kontrolnih znakov; oblike ne predpisuje."""
        for qr_id, pricakovan in (("q-Abc_1", True), ("a\nb", False), ("", False)):
            t = self.telo("info", qr_id, self.a, self.k_a)
            o = self.hub.odobritelj_s_podpisom(self.a, t["nonce"], t["signature"], "info", qr_id)
            self.assertEqual(bool(o), pricakovan, repr(qr_id))

    def test_poplava_enega_vira_ne_izrine_tujega_izziva(self):
        moj = self.hub.izziv(self.a, "10.0.0.2")["nonce"]
        for _ in range(link_hub_streznik.NAJVEC_IZZIVOV + 5):
            self.hub.izziv(self.zrtev, "10.0.0.66")
        self.assertIn(moj, self.hub._izzivi)
        self.assertLessEqual(len(self.hub._izzivi), link_hub_streznik.NAJVEC_IZZIVOV)


if __name__ == "__main__":
    unittest.main()
