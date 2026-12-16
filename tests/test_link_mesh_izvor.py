"""Podpis izvora v mesh (raziskave/2026-12-16-spec-mesh-izvor-podpis.md, naloga link-relay-e2e).

Grokov scenarij (link-1612, visoka): sosed B poslje A sporocilo v imenu naprave, ki je v resnici pri C. Brez podpisa
izvornega sredisca ga A ne sme dostaviti; s pravim podpisom C (posredovanje ob izpadu A-C) pa ga mora.
"""
import hashlib
import json
import time
from unittest import mock

from core import link_hub_streznik as lhs
from tests.test_link_mesh import Sredisca, ids, povezi, prijava


def _podatki(hub, posiljatelj, cilj, ts, nonce, msg):
    """Neodvisen zapis podatkov po specifikaciji (ne iz kode, ki jo preverjamo)."""
    return "\n".join(["safeer-mesh-izvor-v1", hub, posiljatelj, cilj, "%.3f" % ts, nonce,
                      hashlib.sha256(msg.encode("utf-8")).hexdigest()]).encode("utf-8")


# Skupni preizkusni primer z Androidom (raziskave/2026-12-16-mesh-izvor-vektor.json); enkraten kljuc, zasebnega ni.
VEKTOR = {
    "kljuc_hub_c_spki_b64": "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEdNAt3mBwImQJ87P4hPzbyMEp671AQj4SFf3OMHx5cX/wUlY6ZwLIo5QgewUqdr8n2KnBJvIkvYa9wIfqGurc/w==",
    "hub_c_id": "n-8916fd55e8eba9ab",
    "msg": "{\"id\": \"m1\", \"type\": \"share.text\", \"sender\": \"n-62d3fcd60a2590a2\", \"target\": \"n-aaaaaaaaaaaaaaaa\", \"payload\": {\"text\": \"zivjo č\"}}",
    "to": "n-aaaaaaaaaaaaaaaa",
    "ts": 1797430000.123,
    "nonce": "3f9a1c0b7d2e4f60",
    "podpis_b64": "MEUCIQCIvNaTPVsNXYnNuTIChBwGiTHdu2zpiXKOfB6HaihZrAIgbMjLIpXGXzA+ZBhjhKnru8m1IwSY0OcbJcfL81kkOi4="
}


def _route(cilj, msg, izvor=None, relay=False):
    tovor = {"to": cilj, "msg": msg}
    if izvor is not None:
        tovor["izvor"] = izvor
    if relay:
        tovor["relay"] = True
    return json.dumps({"type": "mesh.route", "payload": tovor})


class Izvor(Sredisca):
    def _postavi(self):
        tv = prijava(self.a, "tv")
        tel = prijava(self.c, "tel")
        povezi(self.a, self.b)
        povezi(self.b, self.c)
        povezi(self.a, self.c)
        self.assertIn("tel", self.a._zadnji_relay.get("hub-b", {}), "B mora oglasevati tel (relay)")
        return tv, tel

    def _izvor(self, hub, kljuc_hub, posiljatelj, cilj, msg, ts=None, nonce="0123456789abcdef"):
        ts = round(time.time(), 3) if ts is None else ts
        return {"hub": hub, "ts": ts, "nonce": nonce,
                "podpis": self.kljuci[kljuc_hub].podpisi(_podatki(hub, posiljatelj, cilj, ts, nonce, msg))}

    def test_sosed_brez_podpisa_ne_govori_za_napravo_drugega_sredisca(self):
        tv, _tel = self._postavi()
        msg = json.dumps({"id": "x", "type": "share.text", "sender": "tel", "target": "tv", "payload": {"text": "p"}})
        self.a.obdelaj(self.a._sosedje["hub-b"], _route("tv", msg))
        self.assertEqual(len(tv.vrste("share.text")), 0, "ponaredek soseda B brez podpisa C")

    def test_ponarejen_podpis_izvora_zavrnjen(self):
        tv, _tel = self._postavi()
        msg = json.dumps({"id": "x", "type": "share.text", "sender": "tel", "target": "tv"})
        # B podpise s svojim kljucem, trdi pa, da je izvor C
        self.a.obdelaj(self.a._sosedje["hub-b"], _route("tv", msg, self._izvor("hub-c", "hub-b", "tel", "tv", msg)))
        # B podpise kot izvor sam sebe, naprava pa je pri C
        self.a.obdelaj(self.a._sosedje["hub-b"], _route("tv", msg, self._izvor("hub-b", "hub-b", "tel", "tv", msg,
                                                                                   nonce="1123456789abcdef")))
        self.assertEqual(len(tv.vrste("share.text")), 0)

    def test_pravi_podpis_izvora_prek_soseda_pride_enkrat(self):
        tv, _tel = self._postavi()
        msg = json.dumps({"id": "x", "type": "share.text", "sender": "tel", "target": "tv"})
        izvor = self._izvor("hub-c", "hub-c", "tel", "tv", msg)
        self.a.obdelaj(self.a._sosedje["hub-b"], _route("tv", msg, izvor))
        self.assertEqual(len(tv.vrste("share.text")), 1)
        self.a.obdelaj(self.a._sosedje["hub-b"], _route("tv", msg, izvor))
        self.assertEqual(len(tv.vrste("share.text")), 1, "ponovitev istega nonce")

    def test_spremenjen_cilj_vsebina_ali_star_cas_zavrnjen(self):
        tv, _tel = self._postavi()
        msg = json.dumps({"id": "x", "type": "share.text", "sender": "tel", "target": "tv"})
        drug = json.dumps({"id": "y", "type": "share.text", "sender": "tel", "target": "tv"})
        self.a.obdelaj(self.a._sosedje["hub-b"], _route("tv", drug, self._izvor("hub-c", "hub-c", "tel", "tv", msg)))
        self.a.obdelaj(self.a._sosedje["hub-b"], _route("tv", msg, self._izvor("hub-c", "hub-c", "tel", "pc", msg,
                                                                                   nonce="2123456789abcdef")))
        self.a.obdelaj(self.a._sosedje["hub-b"], _route("tv", msg, self._izvor("hub-c", "hub-c", "tel", "tv", msg,
                                                                                   ts=time.time() - 400,
                                                                                   nonce="3123456789abcdef")))
        self.assertEqual(len(tv.vrste("share.text")), 0)

    def test_vmesno_sredisce_brez_podpisa_ne_posreduje_in_msg_ostane_bajt_za_bajtom(self):
        prijava(self.a, "tv")
        prijava(self.b, "pc")
        tel = prijava(self.c, "tel")
        povezi(self.a, self.b)
        povezi(self.b, self.c)
        msg = json.dumps({"type": "share.text", "sender": "tv", "target": "tel", "payload": {"t": "č"}}, ensure_ascii=False)
        self.b.obdelaj(self.b._sosedje["hub-a"], _route("tel", msg, relay=True))
        self.assertEqual(len(tel.vrste("share.text")), 0, "relay brez izvora")
        poslano = []

        izvirni = self.c.obdelaj
        with mock.patch.object(self.c, "obdelaj", side_effect=lambda p, b: (poslano.append(b), izvirni(p, b))[1]):
            self.b.obdelaj(self.b._sosedje["hub-a"], _route("tel", msg, self._izvor("hub-a", "hub-a", "tv", "tel", msg),
                                                           relay=True))
        self.assertEqual(len(tel.vrste("share.text")), 1)
        posredovan = [json.loads(b)["payload"] for b in poslano if json.loads(b).get("type") == "mesh.route"]
        self.assertTrue(posredovan and posredovan[-1]["msg"] == msg and posredovan[-1]["izvor"]["hub"] == "hub-a")

    def test_izpad_neposredne_poti_s_podpisom(self):
        tv = prijava(self.a, "tv")
        prijava(self.b, "pc")
        tel = prijava(self.c, "tel")
        povezi(self.a, self.b)
        povezi(self.b, self.c)
        ac, _ = povezi(self.a, self.c)
        self.a.odklopi(ac)
        self.assertEqual(ids(tv), ["pc", "tel", "tv"])
        self.a.obdelaj(tv, json.dumps({"id": "e", "type": "share.text", "target": "tel", "payload": {"text": "x"}}))
        self.assertEqual(len(tel.vrste("share.text")), 1, "A podpise, B preveri in posreduje, C preveri")


def test_skupni_vektor_z_androidom():
    from core import link_krog
    v = VEKTOR
    posiljatelj = json.loads(v["msg"])["sender"]
    podatki = _podatki(v["hub_c_id"], posiljatelj, v["to"], v["ts"], v["nonce"], v["msg"])
    assert lhs.podatki_izvora(v["hub_c_id"], posiljatelj, v["to"], v["ts"], v["nonce"], v["msg"]) == podatki
    assert link_krog.preveri_podpis(v["kljuc_hub_c_spki_b64"], podatki, v["podpis_b64"])
    assert not link_krog.preveri_podpis(v["kljuc_hub_c_spki_b64"], podatki.replace(b"aaaa", b"bbbb", 1), v["podpis_b64"])


class IzvorMeje(Izvor):
    def test_poplava_soseda_ne_izrine_tujega_nonce(self):
        """Pregled ecc (sred.): B s 4096 lastnimi podpisi ne sme izriniti nonce C in ga nato ponoviti."""
        tv, _tel = self._postavi()
        msg = json.dumps({"id": "x", "type": "share.text", "sender": "tel", "target": "tv"})
        izvor = self._izvor("hub-c", "hub-c", "tel", "tv", msg)
        self.a.obdelaj(self.a._sosedje["hub-b"], _route("tv", msg, izvor))
        zdaj = time.time()
        with self.a._zaklep:
            for i in range(lhs.IZVOR_NONCE_NAJVEC):
                self.a._izvor_nonce[("hub-b", "%016x" % i)] = zdaj
        b_msg = json.dumps({"type": "share.text", "sender": "pc", "target": "tel"})
        self.a._izvor_velja(self._izvor("hub-b", "hub-b", "pc", "tel", b_msg, nonce="ffffffffffffffff"), "pc", "tel", b_msg)
        self.a.obdelaj(self.a._sosedje["hub-b"], _route("tv", msg, izvor))
        self.assertEqual(len(tv.vrste("share.text")), 1)

    def test_nova_vrstica_v_polju_zavrnjena(self):
        msg = json.dumps({"type": "share.text", "sender": "tel\nx", "target": "tv"})
        izvor = self._izvor("hub-c", "hub-c", "tel\nx", "tv", msg)
        self.assertFalse(self.a._izvor_velja(izvor, "tel\nx", "tv", msg))

    def test_zavrnjeno_posredovanje_ne_porabi_nonce(self):
        """Ce sporocilo zavrne preverba poti, nonce ostane neporabljen (pregled ecc, nizka)."""
        tv, _tel = self._postavi()
        msg = json.dumps({"id": "x", "type": "share.text", "sender": "tel", "target": "tv"})
        izvor = self._izvor("hub-c", "hub-c", "tel", "tv", msg)
        with self.a._zaklep:
            vnos = self.a._zadnji_relay["hub-b"].pop("tel")
        self.a.obdelaj(self.a._sosedje["hub-b"], _route("tv", msg, izvor))
        self.assertEqual(len(tv.vrste("share.text")), 0)
        with self.a._zaklep:
            self.a._zadnji_relay["hub-b"]["tel"] = vnos
        self.a.obdelaj(self.a._sosedje["hub-b"], _route("tv", msg, izvor))
        self.assertEqual(len(tv.vrste("share.text")), 1)

    def test_vmesno_sredisce_ne_steje_nonce_soseda(self):
        """Uskladitev z Androidom (16. 12. 2026): nonce se porabi samo za izvor drugega sredisca (izvor.hub != sosed).
        Gost promet soseda prek vmesnega skoka ne sme napolniti kvote in ustaviti posredovanja."""
        prijava(self.a, "tv")
        prijava(self.b, "pc")
        tel = prijava(self.c, "tel")
        povezi(self.a, self.b)
        povezi(self.b, self.c)
        zdaj = time.time()
        with self.b._zaklep:
            for i in range(lhs.IZVOR_NONCE_NAJVEC):
                self.b._izvor_nonce[("hub-a", "%016x" % i)] = zdaj
        msg = json.dumps({"type": "share.text", "sender": "tv", "target": "tel"})
        tovor = _route("tel", msg, self._izvor("hub-a", "hub-a", "tv", "tel", msg, nonce="aaaaaaaaaaaaaaab"), relay=True)
        self.b.obdelaj(self.b._sosedje["hub-a"], tovor)
        self.assertEqual(len(tel.vrste("share.text")), 1)
        # Ponovitev istega tovora prek vmesnega sredisca ustavi koncno sredisce (nonce porabi tam).
        self.b.obdelaj(self.b._sosedje["hub-a"], tovor)
        self.assertEqual(len(tel.vrste("share.text")), 1)


class IzvorOdboj(Sredisca):
    def test_lasten_podpis_sredisca_se_ne_vrne_prek_soseda(self):
        """Pregled Gemini 1.0.144: sosed oglasi napravo pod nasim srediscem in vrne nas lastni podpis - ne velja."""
        tv = prijava(self.a, "tv")
        prijava(self.c, "tel")
        povezi(self.a, self.b)
        povezi(self.b, self.c)
        with self.a._zaklep:
            self.a._zadnji_relay.setdefault("hub-b", {})["tel"] = {"hub": "hub-a"}
        msg = json.dumps({"id": "o", "type": "share.text", "sender": "tel", "target": "tv"})
        ts = round(time.time(), 3)
        izvor = {"hub": "hub-a", "ts": ts, "nonce": "4123456789abcdef",
                 "podpis": self.kljuci["hub-a"].podpisi(_podatki("hub-a", "tel", "tv", ts, "4123456789abcdef", msg))}
        self.a.obdelaj(self.a._sosedje["hub-b"], _route("tv", msg, izvor))
        self.assertEqual(len(tv.vrste("share.text")), 0)
