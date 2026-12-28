"""Podpis sredisca (krog zaupanja) dobi samo naprava, ki jo je povabil porok.

Porok je ta racunalnik ali naprava z zapisanim polnim dostopom na njem (link_dostop.je_porok). Clan, ki ga
sredisce pozna samo iz kroga (vnos brez nasega podpisa, prijava s sejo), sme napravo povabiti, podpisa pa ne dobi:
naprave, ki temu racunalniku zaupajo, bi ji sicer odprle poln dostop (link_dostop.poroceno). Vsak preizkus brez
popravka pade, razen preizkusov zakonite rabe na koncu."""
import base64
import contextlib
import hashlib
import itertools
import json
import os
import random
import shutil
import socket
import ssl
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

from core import link_dostop, link_hub, link_hub_streznik, link_kripto, link_krog
from test_link_hub_preimenuj import LaznaPovezava, _javni, _prijava
from core.spake2 import Spake2
from test_pregled_link_hub import _post, _streznik_na_zanki


def _pozabi(krog, *idji):
    """Naslednja ponovitev zacne brez znanih umikov in vrnitev; [idji] niso vec clani."""
    for polje in ("umiki", "umiki_prej", "odstranitve", "odstranjeno", "vrnjeno", "umik_kljuca", "odjave"):
        getattr(krog, polje).clear()
    for i in idji:
        krog.clani.pop(i, None)


def _je_odstranjena(krog, i):
    """Umaknil jo je nekdo drug (ne le lastna odjava)."""
    return krog.je_umaknjen(i) and (krog._odprta_odstranitev(i) or krog._odprta_odstranitev(krog._naprava(i))
                                    or any(krog._odprta_odstranitev(j) for j, c in krog.clani.items()
                                           if link_krog.id_iz_kljuca(c["kljuc"]) == krog._naprava(i)
                                           and krog.odstranjeno.get(j, 0.0) > krog.vrnjeno.get(krog._naprava(i), 0.0)))


class PodpisSredisca(unittest.TestCase):
    def setUp(self):
        self.mapa = tempfile.mkdtemp(prefix="safeer-podpis-")
        self.addCleanup(shutil.rmtree, self.mapa, ignore_errors=True)
        for ime, vrednost in (("_pot_kljuca", os.path.join(self.mapa, "nas.pem")),
                              ("_pot_kroga", os.path.join(self.mapa, "krog.json")),
                              ("_mapa_nastavitev", self.mapa)):      # pozabi_krog brise: nikoli v pravih nastavitvah
            p = mock.patch.object(link_krog, ime, return_value=vrednost)
            p.start()
            self.addCleanup(p.stop)
        _javni(self.mapa, "nas")
        # Sredisca prejsnjih preizkusov so lahko se ziva in bi stare id-je razglasila za zasedene.
        for ime, vrednost in (("_javni", None), ("_krog", None), ("_zasedeni_klici", [])):
            p = mock.patch.object(link_krog, ime, vrednost)
            p.start()
            self.addCleanup(p.stop)
        self.k_nas = link_krog.javni_kljuc_b64()
        self.nas = link_krog.id_iz_kljuca(self.k_nas)
        self.poti = {}
        self.k_a, self.k_b, self.k_zrtev = (self.kljuc(i) for i in ("a", "b", "zrtev"))
        self.a, self.b, self.zrtev = (link_krog.id_iz_kljuca(k) for k in (self.k_a, self.k_b, self.k_zrtev))
        self.krog = link_krog.krog()
        self.krog.dodaj(self.nas, self.k_nas, "Racunalnik", "linux", self.nas)
        # A in zrtev pozna to sredisce samo iz kroga: vpisala ju je druga naprava, nasega podpisa nimata.
        for i, k in ((self.a, self.k_a), (self.zrtev, self.k_zrtev)):
            self.krog.dodaj(i, k, i, "android", "n-0123456789abcdef")
        self.polni = set()
        p = mock.patch.object(link_dostop, "_nalozen",
                              side_effect=lambda: {j: set(link_dostop.VSE_ZMOZNOSTI) for j in self.polni})
        p.start()
        self.addCleanup(p.stop)
        self.hub = link_hub_streznik.Hub(odtis="ab" * 32, nas_id=self.nas, pot_zetonov=os.path.join(self.mapa, "zetoni.json"))
        self.vrata = _streznik_na_zanki(self, self.hub, self.mapa)

    def seja(self, device_id):
        """Seja naprave, ki se je s podpisom izkazala s kljucem, ki je ta hip pod njenim id-jem."""
        return self.hub._nova_seja(device_id, self.hub._kljuc_naprave(device_id))

    def kljuc(self, ime):
        k = _javni(self.mapa, ime)
        self.poti[k] = os.path.join(self.mapa, ime + ".pem")
        return k

    def dokaz(self, vezava, device_id, kljuc):
        podatki = "safeer-link-pair\n%s\n%s\n%s" % ("ab" * 32, vezava, device_id)
        return {"pubkey": kljuc, "proof": base64.b64encode(link_kripto.podpisi(self.poti[kljuc], podatki.encode())).decode()}

    def podpisan(self, device_id):
        c = self.krog.clan(device_id)
        return bool(c and c["dodal"] == self.nas and self.krog.vnos_z_podpisom(device_id)[1])

    def post(self, pot, telo, zeton="", pricakovano=200):
        koda, odgovor = _post(self.vrata, pot, telo, zeton)
        if pricakovano:
            self.assertEqual(koda, pricakovano, (pot, odgovor))
        return odgovor if pricakovano else (koda, odgovor)

    def vpisi(self, zeton, kljuc, pricakovano=200, dokaz=True):
        """`dokaz=False`: starejsi odjemalec ali nekdo, ki pozna samo javni kljuc."""
        device_id = (self.hub._zetoni.get(zeton) or self.hub._seje.get(zeton) or ("",))[0]
        return self.post("/cast/trust/enroll", {"name": "X", "platform": "android", "pubkey": kljuc,
                                                **(self.dokaz(zeton, device_id, kljuc) if dokaz else {})}, zeton, pricakovano)

    def zamenjaj(self, device_id, kljuc, podpisnik):
        """Vnos `device_id` ima drug kljuc, kot da je prisel iz starejse razlicice: Krog.zdruzi ga ne sprejme vec
        (SkupnaPravilaKroga), sredisce pa mora zdrzati tudi tak krog."""
        self.cas = max(getattr(self, "cas", 0.0), time.time()) + 0.01
        dodal = link_krog.id_iz_kljuca(podpisnik)
        podpis = link_kripto.podpisi(self.poti[podpisnik], link_krog.podatki_clana(device_id, kljuc, "tv", self.cas, dodal))
        self.krog.clani[device_id] = {"id": device_id, "kljuc": kljuc, "ime": "x", "platforma": "tv", "dodano": self.cas,
                                      "dodal": dodal, "imenovano": 0.0, "podpis": base64.b64encode(podpis).decode()}
        self.assertEqual(self.krog.clan(device_id)["kljuc"], kljuc)

    def povabi(self, zeton, device_id, kljuc="", pricakovano=200):
        return self.pridruzi(self.post("/cast/pair/qr/invite", {}, zeton), device_id, kljuc, pricakovano)

    def pridruzi(self, v, device_id, kljuc="", pricakovano=200):
        return self.post("/cast/pair/qr/join", {"qr_id": v["qr_id"], "secret": v["secret"], "device_id": device_id, "name": "Nova",
                                                **(self.dokaz(v["qr_id"], device_id, kljuc) if kljuc else {})},
                         pricakovano=pricakovano).get("token")

    def s_kodo(self, koda, device_id, kljuc="", pricakovano=200):
        """Prijava s 6-mestno kodo (SPAKE2)."""
        p = self.post("/cast/pair/start", {"device_id": device_id, "name": "Nova"})["pair_id"]
        s = Spake2.odjemalec(koda, device_id, link_hub_streznik.IDENTITETA_HUBA, self.hub.odtis.encode(), p.encode())
        o = self.post("/cast/pair/spake", {"pair_id": p, "device_id": device_id, "pb": s.sporocilo().hex()})
        cb = s.zakljuci(bytes.fromhex(o["pa"]))[1]
        return self.post("/cast/pair/finish", {"pair_id": p, "device_id": device_id, "cb": cb.hex(),
                                               **(self.dokaz(p, device_id, kljuc) if kljuc else {})},
                         pricakovano=pricakovano).get("token")

    def prijavi(self, device_id, podpis=True):
        p = LaznaPovezava()
        p.podatki = {"id": device_id, "podpis": podpis, "izdano": time.time(), "stars": "", "kljuc": self.hub._kljuc_naprave(device_id)}
        self.hub.obdelaj(p, _prijava(device_id, device_id))
        self.assertIs(self.hub.najdi(device_id).povezava, p)
        return p

    # --- napadi clana s samo sejo

    def test_seja_ne_dobi_podpisa_z_vpisom(self):
        odgovor = self.vpisi(self.seja(self.a), self.k_a)
        self.assertIn(self.a, odgovor["ring"]["clani"], "clan krog dobi kot doslej")
        self.assertFalse(self.podpisan(self.a))

    def test_seja_ne_dobi_podpisa_prek_sorodnika(self):
        zeton = self.post("/cast/pair/sibling", {"device_id": self.a + "-control", "name": "C"},
                          self.seja(self.a))["token"]
        self.vpisi(zeton, self.k_a)
        self.assertFalse(self.podpisan(self.a) or self.podpisan(self.a + "-control"))

    def test_povabljena_od_clana_je_v_krogu_brez_podpisa(self):
        zeton = self.povabi(self.seja(self.a), self.b, self.k_b)
        self.vpisi(zeton, self.k_b)
        self.assertEqual(self.krog.clan(self.b)["dodal"], "", "nepodpisan vnos sredisca ne imenuje")
        self.assertTrue(self.krog.je_clan(self.b), "naprava se se vedno lahko pridruzi")
        self.assertFalse(self.podpisan(self.b))
        k_c = self.kljuc("c")                    # drugo koleno
        c = link_krog.id_iz_kljuca(k_c)
        self.vpisi(self.povabi(zeton, c, k_c), k_c)
        self.assertTrue(self.krog.je_clan(c))
        self.assertFalse(self.podpisan(c))

    def test_koda_z_vabila_clana_ne_da_podpisa(self):
        v = self.post("/cast/pair/qr/invite", {}, self.seja(self.a))
        self.vpisi(self.s_kodo(v["pin"], self.b, self.k_b), self.k_b)
        self.assertTrue(self.krog.je_clan(self.b))
        self.assertFalse(self.podpisan(self.b))

    def test_poznejse_vabilo_clana_ne_zamenja_kode_poroka(self):
        v = self.post("/cast/pair/qr/invite", {}, self.seja(self.nas))
        self.post("/cast/pair/qr/invite", {}, self.seja(self.a))
        self.vpisi(self.s_kodo(v["pin"], self.b), self.k_b)
        self.assertTrue(self.podpisan(self.b))

    def test_vabilo_po_stalni_povezavi(self):
        self.polni.add(self.zrtev)
        for vabi, podpis, pricakovano in ((self.a, True, False), (self.zrtev, False, False), (self.zrtev, True, True)):
            with self.subTest(polni=vabi in self.polni, podpis=podpis):
                p = self.prijavi(vabi, podpis)
                self.hub.obdelaj(p, json.dumps({"id": "v", "type": "pair.invite", "payload": {}}))
                v = p.zadnji("pair.invite.ok")["payload"]
                k = self.kljuc("v%d%d" % (podpis, vabi == self.a))
                i = link_krog.id_iz_kljuca(k)
                zeton = self.pridruzi(v, i, k)
                self.vpisi(zeton, k)
                self.assertTrue(self.krog.je_clan(i))
                self.assertEqual(self.podpisan(i), pricakovano)

    def odobri(self, zeton, device_id, kljuc="", pricakovano=200):
        zgoscena = hashlib.sha256(b"skrivnost").hexdigest()
        q = self.post("/cast/pair/qr/start", {"device_id": device_id, "name": "B", "platform": "android",
                                              "secret_sha256": zgoscena, "poll_secret": "p" * 20,
                                              **(self.dokaz(zgoscena, device_id, kljuc) if kljuc else {})})
        self.post("/cast/pair/qr/approve", {"qr_id": q["qr_id"], "secret": "skrivnost"}, zeton, pricakovano)
        if pricakovano != 200:
            return None
        return self.post("/cast/pair/qr/status", {"qr_id": q["qr_id"], "device_id": device_id, "poll_secret": "p" * 20})["token"]

    def test_odobritev_clana_ne_da_podpisa(self):
        self.vpisi(self.odobri(self.seja(self.a), self.b, self.k_b), self.k_b)
        self.assertTrue(self.krog.je_clan(self.b))
        self.assertFalse(self.podpisan(self.b))

    def test_kodo_za_novo_napravo_vidi_samo_porok(self):
        self.polni.add(self.zrtev)
        p_a, p_porok = self.prijavi(self.a), self.prijavi(self.zrtev)
        self.post("/cast/pair/start", {"device_id": "n-ffffffffffffffff", "name": "Nova"})
        self.assertIsNone(p_a.zadnji("pair.code"))
        self.assertTrue(p_porok.zadnji("pair.code")["payload"]["code"])

    def test_sosedova_koda_ne_gre_clanu(self):
        """Sosednje sredisce s starejso razlicico kodo poslje vsem napravam, tudi nasim."""
        self.polni.add(self.zrtev)
        p_a, p_porok = self.prijavi(self.a), self.prijavi(self.zrtev)
        msg = json.dumps({"id": "k", "type": "pair.code", "payload": {"pair_id": "x", "name": "N", "code": "123456"}})
        sosed = mock.Mock(podatki={})
        for cilj in (self.a, self.zrtev):
            self.hub.obdelaj_soseda("n-0123456789abcdef", sosed, {"type": "mesh.route", "payload": {"to": cilj, "msg": msg}})
        self.assertIsNone(p_a.zadnji("pair.code"))
        self.assertIsNotNone(p_porok.zadnji("pair.code"))

    def test_znan_javni_kljuc_ne_da_tuje_identitete(self):
        """Napadalec se povabi pod izmisljenim id-jem, vpise JAVNI kljuc zrtve in kot sorodnika zahteva njen id."""
        drug_zapis = self.k_zrtev[:40] + "\n" + self.k_zrtev[40:]
        self.assertEqual(base64.b64decode(drug_zapis), base64.b64decode(self.k_zrtev))
        self.povabi(self.seja(self.a), "n", pricakovano=409)
        self.hub._zetoni["star"] = ("n", "n", time.time())      # zeton iz starejse razlicice
        zeton = "star"
        self.vpisi(zeton, self.k_zrtev, 403, dokaz=False)
        self.vpisi(zeton, drug_zapis, 400, dokaz=False)
        self.assertFalse(self.krog.je_clan("n"))
        self.krog.dodaj("n", self.k_zrtev, "n", "android", "n-0123456789abcdef")    # vpis iz starejse razlicice
        self.post("/cast/pair/sibling", {"device_id": self.zrtev + "-os", "name": "U"}, zeton, 401)

    def test_kljuc_naprave_ki_se_ni_clan(self):
        """Vpis ali zeton bi pocakal na dan, ko uporabnik napravo B doda in ji da dostop."""
        self.hub._zetoni["star"] = ("n", "n", time.time())
        self.vpisi("star", self.k_b, 403, dokaz=False)
        self.assertFalse(self.krog.je_clan("n"))
        seja = self.seja(self.a)
        for i, kljuc in ((self.b, ""), (self.b, self.k_a), ("tv-9", ""), ("tv-9", self.k_a)):
            with self.subTest(id=i, dokaz=bool(kljuc)):
                self.hub._rabi_poroka.clear()               # sicer drugi poskus tece s kodo z zaslona
                self.povabi(seja, i, kljuc, 409)
                self.odobri(seja, i, kljuc, 409)
                self.hub._rabi_poroka.clear()
                v = self.post("/cast/pair/qr/invite", {}, seja)
                self.s_kodo(v["pin"], i, kljuc, 409)
                self.post("/cast/pair/qr/invite/cancel", {"qr_id": v["qr_id"]}, seja)
        v = self.post("/cast/pair/qr/invite", {}, seja)
        lazen = {**self.dokaz(v["qr_id"], self.b, self.k_a), "pubkey": self.k_b}
        self.post("/cast/pair/qr/join", {"qr_id": v["qr_id"], "secret": v["secret"], "device_id": self.b, **lazen}, pricakovano=409)
        drugje = self.dokaz("drug-qr", self.b, self.k_b)          # pravi podpis, prestrezen pri drugi seznanitvi
        self.post("/cast/pair/qr/join", {"qr_id": v["qr_id"], "secret": v["secret"], "device_id": self.b, **drugje}, pricakovano=409)
        self.assertFalse([z for z, t in self.hub._zetoni.items() if t[0] == self.b])

    def test_odjemalec_dokaze_kljuc(self):
        """Dokaz, ki ga posilja nas odjemalec, je v zapisu, ki ga preveri sredisce (in Android)."""
        d = link_krog.dokaz_kljuca("AB" * 32, "vezava", self.nas)
        self.assertTrue(link_krog.dokazan_kljuc("ab" * 32, "vezava", self.nas, d["pubkey"], d["proof"]))
        self.assertTrue(link_krog.preveri_podpis(self.k_nas, ("safeer-link-pair\n" + "ab" * 32 + "\nvezava\n" + self.nas).encode(),
                                                 d["proof"]))
        klici = []

        def zahteva(url, telo, **_k):
            klici.append((url.rsplit("/", 1)[1], telo))
            return 200, {"qr_id": "x", "token": "t", "ring": None}, "AB" * 32
        with mock.patch.object(link_hub.link_tls, "zahteva", side_effect=zahteva), \
                mock.patch.object(link_hub, "_zahteva", side_effect=lambda *a, **k: zahteva(*a)[:2]):
            link_hub.zacni_qr("wss://192.0.2.1:8990", self.nas, "PC")
            link_hub.vpisi_v_krog("wss://192.0.2.1:8990", "zeton", "ab" * 32, "PC", self.nas)
        telesa = dict(klici)
        for pot, vezava in (("start", telesa["start"]["secret_sha256"]), ("enroll", "zeton")):
            self.assertTrue(link_krog.dokazan_kljuc("ab" * 32, vezava, self.nas, telesa[pot]["pubkey"], telesa[pot]["proof"]), pot)

    def test_odjemalec_dokaze_kljuc_s_kodo(self):
        """Seznanitev s 6-mestno kodo skozi pravo sredisce: /finish nosi dokaz, vezan na pair_id."""
        v = self.post("/cast/pair/qr/invite", {}, self.seja(self.nas))
        p = self.post("/cast/pair/start", {"device_id": "pc-1", "name": "PC"})
        telesa = {}

        def zahteva(url, telo, **_k):
            telesa[url.rsplit("/", 1)[1]] = telo
            return self.post(url.split("8990", 1)[1], telo, pricakovano=0)
        with mock.patch.object(link_hub, "_zahteva", side_effect=zahteva):
            zeton, napaka = link_hub.potrdi_kodo("wss://192.0.2.1:8990", {"odtis": self.hub.odtis, "pair_id": p["pair_id"]},
                                                 "pc-1", v["pin"])
        self.assertTrue(zeton, napaka)
        d = telesa["finish"]
        self.assertTrue(link_krog.preveri_podpis(d["pubkey"], ("safeer-link-pair\n%s\n%s\npc-1" % (self.hub.odtis, p["pair_id"])).encode(),
                                                 d["proof"]))

    def test_okno_link_vabi_s_kljucem(self):
        """Zeton seznanitve iz starejse razlicice ne pove poroka: okno Link za vabilo in odobritev vzame sejo s podpisom."""
        from core import safeer_link
        o = safeer_link.SafeerLink.__new__(safeer_link.SafeerLink)
        o._hub = o._odtis = o._id = o._ime = lambda: "x"
        o._zeton, o._v_krogu = (lambda: "star-zeton"), (lambda: True)
        with mock.patch.object(link_hub, "seja_s_podpisom", side_effect=["seja", None]):
            self.assertEqual([o._zeton_vabitelja(), o._zeton_vabitelja()], ["seja", "star-zeton"])
        o._zeton_vabitelja, o._odziv, o._vabilo, o._vabilo_rod = (lambda: "seja-s-podpisom"), mock.Mock(), None, 0
        with mock.patch.object(link_hub, "odobri_kodo", return_value={"ok": True}) as odobri, \
                mock.patch.object(link_hub, "povabi", return_value={"napaka": "x"}) as povabi:
            o._odobri_kodo("123456")
            o._zacni_vabilo()
        self.assertEqual((odobri.call_args[0][1], povabi.call_args[0][1]), ("seja-s-podpisom",) * 2)

    def test_sosed_ne_dobi_kode_za_izmisljeno_napravo(self):
        """Clan se prijavi kot sosednje sredisce in oglasi »program tega racunalnika« ali poroka: koda ne sme k njemu."""
        self.polni.add(self.zrtev)
        for posredno in (False, True):
            for i in (self.nas + "-x", self.zrtev):
                p = LaznaPovezava()
                n = link_hub_streznik.Naprava(i, "N", "controller", [], "192.0.2.9")
                p.podatki = {"kljuc": self.k_a}
                n.povezava, n.sosed, n.posredno = p, self.a, posredno
                with mock.patch.dict(self.hub._naprave, {i: n}):
                    self.hub._objavi_kodo("pair.code", {"code": "123456"})
                    self.assertIsNone(p.zadnji("pair.code"), i)
                    self.polni.add(self.a)
                    self.hub._objavi_kodo("pair.code", {"code": "123456"})
                    self.polni.discard(self.a)
                self.assertEqual(p.zadnji("pair.code") is None, posredno, "prek soseda, ki je porok, koda pride")

    def test_sorodnik_ne_poroci_drugega_kljuca(self):
        zeton = self.povabi(self.seja(self.nas), "tab")
        for i in range(2):
            sorodnik = self.post("/cast/pair/sibling", {"device_id": "tab-%d" % i, "name": "S"}, zeton)["token"]
            self.vpisi(sorodnik, self.k_b, 403, dokaz=False)     # pred vpisom in po vpisu lastnega kljuca
            self.assertFalse(self.krog.je_clan("tab-%d" % i))
            if not i:
                self.vpisi(zeton, self.kljuc("tab"))
                self.assertTrue(self.podpisan("tab"))

    def test_porok_brez_dostopa_ne_porocuje_vec(self):
        self.polni.add(self.a)
        seja = self.seja(self.a)
        zeton = self.povabi(seja, self.b)
        v = self.post("/cast/pair/qr/invite", {}, seja)
        self.polni.clear()
        self.vpisi(zeton, self.k_b)
        self.assertFalse(self.podpisan(self.b))
        k_c = self.kljuc("c")
        c = link_krog.id_iz_kljuca(k_c)
        self.pridruzi(v, c, pricakovano=409)
        self.vpisi(self.pridruzi(v, c, k_c), k_c)
        self.assertFalse(self.podpisan(c))

    def test_vabila_clana_ne_izrinejo_porokovega(self):
        v = self.post("/cast/pair/qr/invite", {}, self.seja(self.nas))
        for _i in range(link_hub_streznik.NAJVEC_CAKAJOCIH + 2):
            self.hub.ustvari_pridruzitev()
        self.assertTrue(self.pridruzi(v, self.b))

    def test_povabljena_od_poroka_ne_vpise_tujega_kljuca(self):
        self.vpisi(self.povabi(self.seja(self.nas), "n"), self.k_zrtev, 403, dokaz=False)
        self.assertFalse(self.krog.je_clan("n"))

    def test_kdo_je_porok(self):
        self.assertTrue(link_dostop.je_porok(self.nas))
        self.assertFalse(link_dostop.je_porok(self.a))
        with mock.patch.object(link_dostop, "_poroceno", return_value=True):
            self.assertEqual(link_dostop.zmoznosti(self.a), set(link_dostop.VSE_ZMOZNOSTI))
            self.assertFalse(link_dostop.je_porok(self.a), "porocena naprava ne porocuje naprej")
        self.polni.update((self.a, self.b))
        self.assertTrue(link_dostop.je_porok(self.a))
        self.assertFalse(link_dostop.je_porok(self.b), "zapis dostopa brez clanstva ne zadosca")
        # Zeton brez dokazanega izvora v imenu poroka ni porok; njegova seja je.
        self.hub._zetoni["star"] = (self.a, "A", time.time())
        self.assertFalse(self.hub.porok_zetona("star"))
        self.assertEqual(self.hub.porok_zetona(self.seja(self.a)), self.a)

    def test_star_id_clana_ostane_uporaben(self):
        """Naprava s starim id-jem, ki jo povabi porok, in njen drugi program s sejo delujeta kot doslej."""
        self.vpisi(self.povabi(self.seja(self.nas), "tv-1"), self.k_b, dokaz=False)
        self.assertTrue(self.podpisan("tv-1"))
        seja = self.seja("tv-1")
        zeton = self.post("/cast/pair/sibling", {"device_id": "tv-1-control", "name": "C"}, seja)["token"]
        self.vpisi(zeton, self.k_b)
        self.assertTrue(self.krog.je_clan("tv-1-control"))

    def test_clan_ne_vrne_umaknjene_naprave(self):
        self.assertTrue(self.krog.umakni(self.zrtev, self.nas, max(time.time(), self.krog.clan(self.zrtev)["dodano"] + 0.001)))
        time.sleep(0.01)
        for device_id in (self.zrtev, self.zrtev + "-os", "drug-id"):       # tudi ne pod drugim id-jem z istim kljucem
            if device_id != "drug-id":
                self.vpisi(self.povabi(self.seja(self.a), device_id, self.k_zrtev), self.k_zrtev, 403)
            self.hub._zetoni["star"] = (device_id, "Z", time.time())
            self.vpisi("star", self.k_zrtev, 403)
            self.vpisi("star", self.k_zrtev, 403, dokaz=False)
            self.assertFalse(self.krog.je_clan(device_id))
        self.vpisi(self.povabi(self.seja(self.nas), self.zrtev), self.k_zrtev, dokaz=False)
        self.assertTrue(self.krog.je_clan(self.zrtev), "ta racunalnik jo vrne")

    def test_umik_neznane_naprave_velja_za_njeno_jedro(self):
        """Umik je prisel od soseda, vnosa naprave tu nikoli ni bilo: drug program iste naprave je se vedno umaknjen."""
        self.poti[self.k_nas] = os.path.join(self.mapa, "nas.pem")
        self.krog.zdruzi({"umiki": SkupnaPravilaKroga.umik(self, self.b, time.time(), self.k_nas)}, preveri_podpise=True)
        time.sleep(0.01)
        self.vpisi(self.povabi(self.seja(self.a), self.b + "-os", self.k_b), self.k_b, 403)
        self.assertFalse(self.krog.je_clan(self.b + "-os"))

    def test_star_zeton_ne_da_podpisa(self):
        """Zeton starejse razlicice izvora nima; tudi ponovni zagon mu pravice ne doda, novemu pa je ne vzame."""
        with open(self.hub._pot_zetonov, "w", encoding="utf-8") as d:
            json.dump({"star": [self.b, "B", time.time()]}, d)
        hub = link_hub_streznik.Hub(nas_id=self.nas, pot_zetonov=self.hub._pot_zetonov)
        self.assertEqual(hub.vpisi_v_krog("star", self.k_b, "B", "android"), (None, "kljuc_ni_dokazan"))
        hub.odtis = self.hub.odtis
        hub.vpisi_v_krog("star", self.k_b, "B", "android", self.dokaz("star", self.b, self.k_b)["proof"])
        self.assertTrue(self.krog.je_clan(self.b))
        self.assertFalse(self.podpisan(self.b))
        k_c = _javni(self.mapa, "c")
        zeton = self.povabi(self.seja(self.nas), link_krog.id_iz_kljuca(k_c))
        link_hub_streznik.Hub(nas_id=self.nas, pot_zetonov=self.hub._pot_zetonov).vpisi_v_krog(zeton, k_c, "C", "android")
        self.assertTrue(self.podpisan(link_krog.id_iz_kljuca(k_c)))

    # --- dokaz velja, dokler je pod id-jem isti kljuc

    def test_zamenjan_kljuc_konca_sejo_zeton_in_vstopnico(self):
        """Clan A pod svojim id-jem vpise javni kljuc poroka: kar je dobil prej, ne sme postati porokovo."""
        for tuj in (self.k_nas, self.k_zrtev):
            self.polni = {self.zrtev}
            with self.subTest(nas=tuj == self.k_nas):
                i = "tv-%d" % (tuj == self.k_nas)
                zeton = self.povabi(self.seja(self.nas), i)
                self.vpisi(zeton, self.k_a)
                seja = self.seja(i)
                vstopnice = [self.hub._nova_vstopnica(i, self.k_a, podpis=True), self.hub.vstopnica_z_zetonom(zeton)["ticket"]]
                self.assertTrue(self.hub.naprava_zetona(seja) and self.hub.naprava_zetona(zeton))
                self.zamenjaj(i, tuj, self.k_a)
                self.assertTrue(link_dostop.je_porok(i), "sam id zdaj kaze na poroka")
                for z in (seja, zeton):
                    self.assertEqual(self.hub.porok_zetona(z), "")
                    self.post("/cast/pair/qr/invite", {}, z, 401)
                    self.assertIsNone(self.hub.naprava_zetona(z))
                self.vpisi(zeton, tuj, 403, dokaz=False)
                if tuj in self.poti:
                    self.vpisi(zeton, tuj, 403)             # zeton je za kljuc A, tudi ce zahtevo podpise drug lastnik
                for v in vstopnice:
                    zapis = self.hub.porabi_vstopnico_zapis(v)
                    p = LaznaPovezava()
                    p.podatki = dict(zip(("id", "podpis", "izdano", "stars", "kljuc"), zapis))
                    self.assertEqual(self.hub.registriraj(p, {"device_id": i, "name": "x"}, i)[0], "rejected")

    def test_zeton_brez_vpisa_ne_dobi_tujega_kljuca(self):
        """Id se ni v krogu, zeton nanj ze velja: A nato pod ta id vpise tuj javni kljuc."""
        zeton = self.povabi(self.seja(self.nas), "tv-1")
        self.zamenjaj("tv-1", self.k_nas, self.k_a)
        self.assertIsNone(self.hub.naprava_zetona(zeton))
        self.vpisi(zeton, self.k_nas, 403, dokaz=False)
        # Prava naprava, ki jo je medtem vpisal drug clan, vpis dokonca z dokazom.
        zeton = self.povabi(self.seja(self.nas), "tv-2")
        self.zamenjaj("tv-2", self.k_b, self.k_a)
        self.vpisi(zeton, self.k_b)
        self.assertEqual(self.hub.naprava_zetona(zeton)[0], "tv-2")

    def test_zamenjan_kljuc_konca_povezavo(self):
        self.zamenjaj("zz", self.k_a, self.k_a)
        seja = self.seja("zz")
        p = self.prijavi("zz")
        p.podatki["kljuc"] = self.k_a
        sosed = LaznaPovezava()
        sosed.podatki = {"id": "zz", "podpis": True, "izdano": time.time(), "stars": "", "kljuc": self.k_a}
        self.hub._sosedje["zz"] = sosed
        self.zamenjaj("zz", self.k_nas, self.k_a)
        self.hub._objavi_kodo("pair.code", {"code": "123456"})
        self.assertIsNone(p.zadnji("pair.code"))
        self.hub.obdelaj(p, json.dumps({"id": "1", "type": "pair.invite", "payload": {}}))
        self.assertIsNone(p.zadnji("pair.invite.ok"))
        self.hub._po_spremembi_kroga()
        self.assertNotIn("zz", [n.id for n in self.hub.povezane()])
        self.assertNotIn("zz", self.hub._sosedje)
        self.assertNotIn(seja, self.hub._seje)

    def _brez_moci(self, zeton):
        naprava = self.hub.naprava_zetona(zeton)
        self.assertFalse(naprava and link_dostop.je_porok(naprava[0]), naprava)
        self.assertEqual(self.hub.porok_zetona(zeton), "")

    def test_sorodnik_id_ja_s_tujim_kljucem(self):
        """A vpise svoj kljuc pod id-jem z jedrom tega racunalnika; sorodnik tega id-ja vnosa nima in bi veljal za racunalnik."""
        self.polni.add(self.zrtev)
        for osnova in (self.nas, self.zrtev):
            for pripona in ("-y", "-@"):
                with self.subTest(osnova=osnova == self.nas, pripona=pripona):
                    self.zamenjaj(osnova + "-x", self.k_a, self.k_a)
                    seja = self.seja(osnova + "-x")
                    _koda, o = self.post("/cast/pair/sibling", {"device_id": osnova + "-x" + pripona, "name": "S"}, seja, 0)
                    self.assertTrue(o.get("token"), o)
                    self._brez_moci(o["token"])
                    self.vpisi(o["token"], self.k_nas, 0, dokaz=False)
                    self._brez_moci(o["token"])

    def test_sorodnik_ne_podeduje_pozneje_zamenjanega_kljuca(self):
        self.zamenjaj("zz", self.k_a, self.k_a)
        zeton = self.post("/cast/pair/sibling", {"device_id": "zz-x", "name": "S"}, self.seja("zz"))["token"]
        self.zamenjaj("zz", self.k_nas, self.k_a)
        self.vpisi(zeton, self.k_nas, 403, dokaz=False)
        self._brez_moci(zeton)
        self.assertFalse(self.krog.je_clan("zz-x"))

    def test_vpis_tujega_kljuca_med_seznanitvijo(self):
        """A med preverbo id-ja in izdajo zetona pod novi id vpise kljuc poroka: zeton nanj ne sme biti vezan."""
        self.polni.add(self.zrtev)
        prava = self.hub._id_ze_v_krogu
        poti = {"qr": (1, lambda i, k: self.povabi(self.seja(self.a), i, k)),
                "koda": (2, lambda i, k: self.s_kodo(self.post("/cast/pair/qr/invite", {}, self.seja(self.a))["pin"], i, k)),
                "odobritev": (2, lambda i, k: self.odobri(self.seja(self.a), i, k))}
        for ime, (kateri, seznani) in poti.items():
            with self.subTest(pot=ime):
                k = self.kljuc("t-" + ime)
                i = link_krog.id_iz_kljuca(k)
                klici = []

                def preverba(device_id):
                    izid = prava(device_id)
                    klici.append(izid)
                    if len(klici) == kateri:
                        self.zamenjaj(i, self.k_zrtev, self.k_a)
                    return izid
                with mock.patch.object(self.hub, "_id_ze_v_krogu", preverba):
                    zeton = seznani(i, k)
                self.assertEqual(klici, [False] * kateri)
                self.assertTrue(zeton)
                self.assertIsNone(self.hub.naprava_zetona(zeton))
                self.post("/cast/ticket", {}, zeton, 401)

    def test_porok_je_kljuc_ne_id(self):
        """A med obdelavo zahteve pod svojim id-jem vpise javni kljuc poroka: velja kljuc, s katerim se je izkazal."""
        self.zamenjaj("zz", self.k_a, self.k_a)
        seja = self.seja("zz")
        prava = self.hub._zapis_zetona

        def zapis(z, *a, **k):
            izid = prava(z, *a, **k)
            self.zamenjaj("zz", self.k_nas, self.k_a)
            return izid
        with mock.patch.object(self.hub, "_zapis_zetona", zapis):
            self.assertEqual(self.hub.porok_zetona(seja), "")
        self.assertTrue(link_dostop.je_porok("zz"))
        self.assertEqual(self.hub._porok_naprave(seja), "", "tudi vpis in sorodnik dobita poroka po kljucu seje")
        # Isto na povezavi WebSocket: preverba povezave je se uspela, kljuc se zamenja takoj za njo.
        self.zamenjaj("zz", self.k_a, self.k_a)
        p = self.prijavi("zz")
        umaknjena = self.hub._povezava_umaknjena

        def preverba(*a, **k):
            izid = umaknjena(*a, **k)
            self.zamenjaj("zz", self.k_nas, self.k_a)
            return izid
        with mock.patch.object(self.hub, "_povezava_umaknjena", preverba):
            self.hub.obdelaj(p, json.dumps({"id": "1", "type": "pair.invite", "payload": {}}))
        self.assertEqual({v["porok"] for v in self.hub._pridruzitve.values()}, {""})

    def test_sosed_z_zamenjanim_kljucem_ne_dobi_kode(self):
        """Sosed »zz« oglasi napravo poroka in pod svojim id-jem vpise porokov kljuc; povezava se ni zaprta."""
        self.polni.add(self.zrtev)
        self.zamenjaj("zz", self.k_a, self.k_a)
        sosed = LaznaPovezava()
        sosed.podatki = {"id": "zz", "podpis": True, "kljuc": self.k_a}
        n = link_hub_streznik.Naprava(self.zrtev, "N", "controller", [], "192.0.2.9")
        n.povezava, n.sosed = link_hub_streznik._Namestnik("zz", sosed, self.zrtev), "zz"
        with mock.patch.dict(self.hub._naprave, {self.zrtev: n}):
            self.zamenjaj("zz", self.k_zrtev, self.k_a)
            self.hub._objavi_kodo("pair.code", {"code": "123456"})
        self.assertFalse(sosed.poslano)

    def test_sosed_z_zamenjanim_kljucem_se_ne_prijavi(self):
        """Vstopnica je bila izdana za kljuc A; preden se sosed prijavi, je pod njegovim id-jem ze drug kljuc."""
        self.zamenjaj("zz", self.k_a, self.k_a)
        for kljuc, izid in ((self.k_a, None), (self.k_nas, "ni_sosed")):
            sosed = LaznaPovezava()
            sosed.podatki = {"id": "zz", "podpis": True, "izdano": time.time(), "stars": "", "kljuc": self.k_a}
            if kljuc != self.k_a:
                self.zamenjaj("zz", kljuc, self.k_a)
            with mock.patch.object(self.hub, "dodaj_soseda", return_value=True) as dodaj:
                o = json.loads(self.hub._sprejmi_soseda_odlocitev(sosed, {"device_id": "zz"}, "1"))
            self.assertEqual((o.get("error_code"), dodaj.called), (izid, izid is None), o)

    def test_povezava_nosi_kljuc_vstopnice(self):
        """Brez kljuca na povezavi je poznejsa zamenjava kljuca ne bi zaprla (_drug_kljuc)."""
        self.zamenjaj("zz", self.k_a, self.k_a)
        videno, konec = [], threading.Event()

        def zanka(povezava):
            videno.append(dict(povezava.podatki))
            konec.set()
        ctx = ssl._create_unverified_context()
        with mock.patch.object(link_hub_streznik.link_ws.Povezava, "zanka_branja", zanka), \
                socket.create_connection(("127.0.0.1", self.vrata), 5) as s, ctx.wrap_socket(s) as t:
            t.sendall(("GET /cast/ws?ticket=%s HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                       "Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: MDEyMzQ1Njc4OWFiY2RlZg==\r\n\r\n"
                       % self.hub._nova_vstopnica("zz", self.k_a, podpis=True)).encode())
            self.assertTrue(konec.wait(5))
        self.assertEqual((videno[0]["id"], videno[0].get("kljuc")), ("zz", self.k_a))

    def test_kljuc_tega_racunalnika_brez_njegovega_vnosa(self):
        """Racunalnik se ni v svojem krogu: tudi takrat nihce ne vpise njegovega javnega kljuca brez dokaza."""
        zeton = self.povabi(self.seja(self.nas), "tv-1")
        self.krog.clani.pop(self.nas)
        self.assertIsNone(self.krog.clan_za_id(self.nas))
        self.vpisi(zeton, self.k_nas, 403, dokaz=False)
        self.assertFalse(self.krog.je_clan("tv-1"))

    def test_star_zeton_sorodnika_po_nadgradnji(self):
        """Zapis starejse razlicice ne pove, s katerim kljucem je bil sorodnik izdan: program zaprosi znova."""
        with open(self.hub._pot_zetonov, "w", encoding="utf-8") as d:
            json.dump({"s4": [self.nas + "-x-y", "S", time.time(), self.nas + "-x"], "s3": [self.a, "A", time.time()]}, d)
        hub = link_hub_streznik.Hub(nas_id=self.nas, pot_zetonov=self.hub._pot_zetonov)
        self.assertIsNone(hub.naprava_zetona("s4"))
        self.assertTrue(hub.naprava_zetona("s3"))

    def test_sorodnik_starejsega_odjemalca_pred_vpisom_naprave(self):
        """Brskalnik takoj po seznanitvi vzame zeton za Control, kljuc pa vpise potem; Control dokaza ne poslje."""
        zeton = self.povabi(self.seja(self.nas), "tv-1")
        sorodnik = self.post("/cast/pair/sibling", {"device_id": "tv-1-control", "name": "C"}, zeton)["token"]
        self.vpisi(zeton, self.k_b, dokaz=False)
        self.vpisi(sorodnik, self.k_b, dokaz=False)
        self.assertTrue(self.podpisan("tv-1-control"))
        self.assertEqual(self.hub.naprava_zetona(sorodnik)[0], "tv-1-control")

    def test_dokaz_z_drugim_id_jem_iste_naprave(self):
        """Control z zetonom brskalnika podpise dokaz s svojim id-jem in ga navede v zahtevi."""
        zeton = self.povabi(self.seja(self.a), self.b, self.k_b)
        telo = {"name": "X", "platform": "linux", **self.dokaz(zeton, self.b + "-control", self.k_b)}
        self.post("/cast/trust/enroll", telo, zeton, 403)
        self.post("/cast/trust/enroll", {**telo, "device_id": self.b + "-control"}, zeton)
        self.assertTrue(self.krog.je_clan(self.b))

    def test_zamenjan_kljuc_konca_zeton_datotek(self):
        from core import link_datoteke
        self.zamenjaj("zz", self.k_a, self.k_a)
        s = link_datoteke.StreznikDatotek(link_datoteke.DeljeneMape([]), tls_mapa=self.mapa)
        z = s.zeton_za("zz")
        self.assertTrue(s.zeton_velja(z) and s.naprava_zetona(z) == "zz")
        self.zamenjaj("zz", self.k_nas, self.k_a)
        self.assertTrue(link_dostop.sme("zz", "d"), "sam id zdaj kaze na ta racunalnik")
        self.assertFalse(s.zeton_velja(z) or s.zeton_velja(z, zmoznost="d") or s.naprava_zetona(z))
        self.assertNotEqual(s.zeton_za("zz"), z)

    def test_vstopnica_pred_vpisom_ostane_uporabna(self):
        """Odjemalec vzame vstopnico z zetonom, nato vpise kljuc in sele potem odpre povezavo."""
        zeton = self.povabi(self.seja(self.nas), "tv-1")
        v = self.hub.vstopnica_z_zetonom(zeton)["ticket"]
        prej = self.prijavi("tv-1", podpis=False)
        prej.podatki["kljuc"] = ""
        self.vpisi(zeton, self.k_b, dokaz=False)
        self.hub.preklici_umaknjene()
        self.assertIs(self.hub.najdi("tv-1").povezava, prej)
        zapis = self.hub.porabi_vstopnico_zapis(v)
        p = LaznaPovezava()
        p.podatki = dict(zip(("id", "podpis", "izdano", "stars", "kljuc"), zapis))
        self.assertEqual(self.hub.registriraj(p, {"device_id": "tv-1", "name": "x"}, "tv-1")[0], "accepted")

    def test_zeton_po_ponovnem_zagonu(self):
        zeton = self.povabi(self.seja(self.nas), "tv-1")
        self.vpisi(zeton, self.k_a)
        self.zamenjaj("tv-2", self.k_b, self.k_a)
        # Zapisi starejse razlicice: kljuc ni bil dokazan, zato se iz kroga ne dopolni.
        star = {"star": ["n-0123456789abcdef", "T", time.time()], "clan": ["tv-2", "T", time.time(), ""]}
        with open(self.hub._pot_zetonov, encoding="utf-8") as d:
            zapisi = json.load(d)
        with open(self.hub._pot_zetonov, "w", encoding="utf-8") as d:
            json.dump({**zapisi, **star}, d)
        hub = link_hub_streznik.Hub(nas_id=self.nas, pot_zetonov=self.hub._pot_zetonov)
        self.assertTrue(hub.naprava_zetona(zeton) and hub.naprava_zetona("star"))
        self.assertIsNone(hub.naprava_zetona("clan"), "clan se prijavi s podpisom")
        self.zamenjaj("tv-1", self.k_nas, self.k_a)
        self.assertFalse(hub.naprava_zetona(zeton))

    def test_star_zeton_s_podtaknjenim_kljucem(self):
        """Pred nadgradnjo dobi A zeton za »x« in pod ta id vpise javni kljuc poroka."""
        self.polni.add(self.zrtev)
        self.zamenjaj("x", self.k_zrtev, self.k_a)
        with open(self.hub._pot_zetonov, "w", encoding="utf-8") as d:
            json.dump({"star": ["x", "X", time.time()]}, d)
        hub = link_hub_streznik.Hub(nas_id=self.nas, pot_zetonov=self.hub._pot_zetonov)
        self.assertIsNone(hub.vstopnica_z_zetonom("star"))

    def test_zavrnitev_pove_da_manjka_porok(self):
        """Koda napake ostane (starejsi odjemalci), razlog in besedilo pa ne trdita, da je naprava ze v krogu."""
        def odgovor(koda_odgovora):
            self.assertEqual(koda_odgovora["error_code"], "id_zaseden")
            self.assertEqual(koda_odgovora.get("reason"), "rabi_poroka")
            self.assertNotIn("že v krogu", koda_odgovora["error"])
        seja = self.seja(self.a)
        v = self.post("/cast/pair/qr/invite", {}, seja)
        odgovor(self.post("/cast/pair/qr/join", {"qr_id": v["qr_id"], "secret": v["secret"], "device_id": "tv-1"}, pricakovano=409))
        p = self.post("/cast/pair/start", {"device_id": "tv-2", "name": "Nova"})["pair_id"]
        s = Spake2.odjemalec(v["pin"], "tv-2", link_hub_streznik.IDENTITETA_HUBA, self.hub.odtis.encode(), p.encode())
        o = self.post("/cast/pair/spake", {"pair_id": p, "device_id": "tv-2", "pb": s.sporocilo().hex()})
        odgovor(self.post("/cast/pair/finish", {"pair_id": p, "device_id": "tv-2",
                                                "cb": s.zakljuci(bytes.fromhex(o["pa"]))[1].hex()}, pricakovano=409))
        zgoscena = hashlib.sha256(b"skrivnost").hexdigest()
        q = self.post("/cast/pair/qr/start", {"device_id": "tv-3", "name": "B", "platform": "android",
                                              "secret_sha256": zgoscena, "poll_secret": "p" * 20})
        odgovor(self.post("/cast/pair/qr/approve", {"qr_id": q["qr_id"], "secret": "skrivnost"}, seja, 409))
        odgovor_clan = self.post("/cast/pair/start", {"device_id": self.a, "name": "A"}, pricakovano=409)
        self.assertEqual(odgovor_clan.get("reason"), "id_zaseden")
        self.assertIn("že v krogu", odgovor_clan["error"])

    def test_odjemalec_loci_manjkajocega_poroka(self):
        o = {"code": "id_zaseden", "error_code": "id_zaseden", "reason": "rabi_poroka"}
        with mock.patch.object(link_hub, "_zahteva", return_value=(409, o)):
            self.assertEqual(link_hub.odobri_kodo("wss://x", "z", "ab" * 32, "123456"), {"ok": False, "razlog": "rabi_poroka"})
        with mock.patch.object(link_hub, "_zahteva", return_value=(409, {**o, "reason": "id_zaseden"})):
            self.assertEqual(link_hub.odobri_kodo("wss://x", "z", "ab" * 32, "123456")["razlog"], "id_zaseden")

    def test_vpis_dvakrat_hkrati(self):
        """Drugi vpis z istim zetonom prebere zeton, preden ga prvi veze na kljuc."""
        zeton = self.povabi(self.seja(self.nas), "tv-1")
        prava = self.hub._zapis_zetona
        prvi = []

        def zapis(z, *a, **k):
            izid = prava(z, *a, **k)
            if not prvi:
                prvi.append(1)
                self.assertIsNone(self.hub.vpisi_v_krog(zeton, self.k_b, "X", "android")[1])
            return izid
        with mock.patch.object(self.hub, "_zapis_zetona", zapis):
            self.assertIsNone(self.hub.vpisi_v_krog(zeton, self.k_b, "X", "android")[1])

    def test_porok_izgubi_dostop_med_vpisom(self):
        self.polni.add(self.zrtev)
        zeton = self.povabi(self.seja(self.zrtev), self.b, self.k_b)
        prava = self.hub._zapis_zetona
        klici = []

        def zapis(z, *a, **k):
            klici.append(1)
            if len(klici) == 2:
                self.polni.discard(self.zrtev)
            return prava(z, *a, **k)
        d = self.dokaz(zeton, self.b, self.k_b)["proof"]
        with mock.patch.object(self.hub, "_zapis_zetona", zapis):
            self.assertIsNone(self.hub.vpisi_v_krog(zeton, self.k_b, "X", "android", d)[1])
        self.assertFalse(self.podpisan(self.b))

    def test_zavrnjena_pridruzitev_vedno_steje(self):
        v = self.post("/cast/pair/qr/invite", {}, self.seja(self.a))
        for i in ("tv-1", self.a):
            with self.subTest(i), mock.patch.object(link_hub_streznik._Obravnava, "_sovrazno") as steje:
                self.pridruzi(v, i, pricakovano=409)
                steje.assert_any_call("seznanitev")

    def test_zavrnjen_vpis_ne_veze_zetona(self):
        self.vpisi(self.povabi(self.seja(self.nas), self.b), self.k_b)
        self.krog.umakni(self.b, self.nas, time.time())
        time.sleep(0.01)
        zeton = self.povabi(self.seja(self.a), self.b, self.k_b)
        self.assertEqual(self.vpisi(zeton, self.k_b, 403)["error_code"], "umaknjen")
        self.assertEqual(self.hub._zetoni[zeton][5], "")

    def test_ponovljen_vpis_ne_pise_datoteke(self):
        zeton = self.povabi(self.seja(self.nas), "tv-1")
        self.vpisi(zeton, self.k_b)
        with mock.patch.object(self.hub, "_shrani_zetone") as shrani:
            self.vpisi(zeton, self.k_b)
        shrani.assert_not_called()

    def test_koda_z_zaslona_samo_za_zavrnjeno_napravo(self):
        """Druga naprava z istega naslova (rele, NAT) z veljavnim dokazom se seznani s kodo z vabila clana."""
        v = self.post("/cast/pair/qr/invite", {}, self.seja(self.a))
        self.s_kodo(v["pin"], "tv-1", pricakovano=409)
        self.assertTrue(self.s_kodo(v["pin"], self.b, self.k_b))

    def test_dve_zavrnjeni_napravi_z_istega_naslova(self):
        """Za istim NAT ali relejem: zavrnitev druge naprave prvi ne vzame kode z zaslona racunalnika."""
        v = self.post("/cast/pair/qr/invite", {}, self.seja(self.a))
        for i in ("tv-1", "tv-2"):
            self.s_kodo(v["pin"], i, pricakovano=409)
        for i in ("tv-1", "tv-2"):
            with mock.patch.object(self.hub, "_objavi_kodo") as objavi:
                self.post("/cast/pair/start", {"device_id": i, "name": "N"})
            self.assertNotEqual(objavi.call_args[0][1]["code"], v["pin"], i)
        for i in range(20):
            self.hub._zabelezi_rabi_poroka("192.0.2.7", "x-%d" % i)
        self.assertLessEqual(len(self.hub._rabi_poroka["192.0.2.7"]), 4)

    def test_naprave_po_nadgradnji_sredisca(self):
        """Vrstni red Androida 2.1.249: podpis (izziv, vstopnica), sele nato zeton; datoteka zetonov je iz starejse razlicice."""
        self.krog.dodaj("tv-star", self.k_b, "TV", "tv", self.nas)
        primeri = {self.a: (self.k_a, 200, 200), "tv-star": (self.k_b, 200, 401),
                   "tv-ni-clan": (self.k_zrtev, 401, 200), link_krog.id_iz_kljuca(self.kljuc("c")): (self.kljuc("c2"), 401, 200)}
        with open(self.hub._pot_zetonov, "w", encoding="utf-8") as d:
            json.dump({"z-" + i: [i, "N", time.time()] for i in primeri}, d)
        self.hub._nalozi_zetone()
        for i, (kljuc, s_podpisom, z_zetonom) in primeri.items():
            with self.subTest(id=i):
                koda, o = self.post("/cast/auth/challenge", {"device_id": i}, pricakovano=0)
                if koda == 200:
                    podpis = link_kripto.podpisi(self.poti[kljuc], link_krog.podatki_za_podpis("ab" * 32, o["nonce"], i))
                    koda, o = self.post("/cast/auth/ticket", {"device_id": i, "nonce": o["nonce"],
                                                              "signature": base64.b64encode(podpis).decode()}, pricakovano=0)
                self.assertEqual(koda, s_podpisom, o)
                self.post("/cast/ticket", {}, "z-" + i, z_zetonom)

    def test_clan_ne_prevzame_seznanjene_naprave_brez_kljuca(self):
        """Id je ze seznanjen, v krogu ga se ni: kode zanj clan ne vidi in s svojim vabilom pod njim ne vpise kljuca."""
        zeton = self.povabi(self.seja(self.nas), "tv-1")
        p_a = self.prijavi(self.a)
        self.post("/cast/pair/start", {"device_id": "tv-1", "name": "N"})
        self.assertIsNone(p_a.zadnji("pair.code"))
        v = self.post("/cast/pair/qr/invite", {}, self.seja(self.a))
        self.s_kodo(v["pin"], "tv-1", self.k_a, 409)
        self.pridruzi(v, "tv-1", self.k_a, 409)
        self.assertEqual(self.hub.naprava_zetona(zeton)[0], "tv-1")

    def test_zavrnjena_naprava_ne_porabi_vabila(self):
        v = self.post("/cast/pair/qr/invite", {}, self.seja(self.a))
        self.pridruzi(v, "tv-9", pricakovano=409)
        self.assertNotIn(v["qr_id"], self.hub._pridruzeni, "zaslon ne javi »povezano«")
        self.assertTrue(self.pridruzi(v, self.b, self.k_b))
        self.assertIn(v["qr_id"], self.hub._pridruzeni)

    def test_ponavljanje_iste_naprave_ne_izrine_drugih(self):
        with mock.patch.object(link_hub_streznik, "NAJVEC_CAKAJOCIH", 2):
            for naslov in ("192.0.2.1", "192.0.2.2", "192.0.2.2", "192.0.2.2"):
                self.hub._zabelezi_rabi_poroka(naslov, "tv-1")
            self.assertEqual(list(self.hub._rabi_poroka), ["192.0.2.1", "192.0.2.2"])
            self.hub._zabelezi_rabi_poroka("192.0.2.3", "tv-1")
        self.assertEqual(list(self.hub._rabi_poroka), ["192.0.2.2", "192.0.2.3"])

    def test_rok_kode_je_rok_vabila(self):
        self.post("/cast/pair/qr/invite", {}, self.seja(self.nas))
        for p in self.hub._pridruzitve.values():
            p["nastala"] -= 100
        self.polni.add(self.zrtev)
        p = self.prijavi(self.zrtev)
        rok = self.post("/cast/pair/start", {"device_id": "tv-1", "name": "Nova"})["expires_in_seconds"]
        self.assertAlmostEqual(rok, link_hub_streznik.PIN_VELJA_S - 100, delta=3)
        self.assertEqual(p.zadnji("pair.code")["payload"]["expires_in_seconds"], rok)

    def test_napaka_kljuca_ali_dovoljenj_je_v_dnevniku(self):
        with mock.patch.object(link_krog, "podpisi", side_effect=OSError("disk")), mock.patch("builtins.print") as izpis:
            self.assertEqual(link_krog.dokaz_kljuca("ab" * 32, "v", "tv-1"), {})
        self.assertIn("OSError", str(izpis.call_args))
        with mock.patch.object(link_dostop, "_nalozen", side_effect=OSError("disk")), \
                mock.patch.object(link_dostop, "_napaka_poroka", [-60.0]), mock.patch("builtins.print") as izpis:
            for _ in range(5):                      # ena vrstica, ne ena na vsako povezano napravo
                self.assertFalse(link_dostop.je_porok(self.a))
        self.assertIn("OSError", str(izpis.call_args))
        izpis.assert_called_once()

    def test_vpis_brez_poroka_zahteva_dokaz(self):
        zeton = self.povabi(self.seja(self.a), self.b, self.k_b)
        self.vpisi(zeton, self.k_b, 403, dokaz=False)
        self.vpisi(zeton, self.k_b)
        self.assertTrue(self.krog.je_clan(self.b))

    def test_sorodnik_z_drugim_dokazanim_kljucem(self):
        """Druga aplikacija iste naprave s svojim kljucem sme v krog, podpisa pa ne dobi."""
        self.vpisi(self.povabi(self.seja(self.nas), "tv-1"), self.k_b, dokaz=False)
        zeton = self.post("/cast/pair/sibling", {"device_id": "tv-1-control", "name": "C"}, self.seja("tv-1"))["token"]
        k = self.kljuc("control")
        self.vpisi(zeton, k, 403, dokaz=False)
        self.vpisi(zeton, k)
        self.assertTrue(self.krog.je_clan("tv-1-control"))
        self.assertFalse(self.podpisan("tv-1-control"))

    def test_vabilo_clana_ne_zapre_kode_z_zaslona(self):
        """Clan stalno obnavlja vabilo; starejsi odjemalec brez dokaza po prvi zavrnitvi dobi kodo z zaslona racunalnika."""
        kode = []
        self.hub.ob_kodi = lambda _ime, koda: kode.append(koda)
        seja = self.seja(self.a)
        v = self.post("/cast/pair/qr/invite", {}, seja)
        self.s_kodo(v["pin"], "tv-1", pricakovano=409)
        # Clan z drugega naslova z lastnimi spodletelimi prijavami tega zapisa ne izrine.
        for i in range(link_hub_streznik.NAJVEC_CAKAJOCIH + 2):
            self.hub._zabelezi_rabi_poroka("192.0.2.9", "tv-%d" % i)
        v = self.post("/cast/pair/qr/invite", {}, seja)
        with mock.patch("secrets.randbelow", return_value=7):
            self.vpisi(self.s_kodo("100007", "tv-1"), self.k_b, dokaz=False)
        self.assertEqual(kode[-1], "100007")
        self.assertTrue(self.podpisan("tv-1"))
        self.assertNotIn("127.0.0.1", self.hub._rabi_poroka, "po uspehu zapis o zavrnitvi ne ostane")

    def test_po_zavrnjeni_kodi_qr_pride_koda_z_zaslona(self):
        kode = []
        self.hub.ob_kodi = lambda _ime, koda: kode.append(koda)
        v = self.post("/cast/pair/qr/invite", {}, self.seja(self.a))
        self.pridruzi(v, "tv-1", pricakovano=409)
        with mock.patch("secrets.randbelow", return_value=7):
            self.post("/cast/pair/start", {"device_id": "tv-1", "name": "Nova"})
        self.assertEqual(kode, ["100007"])
        self.pridruzi(self.post("/cast/pair/qr/invite", {}, self.seja(self.nas)), "tv-1")
        self.assertEqual(self.hub._rabi_poroka, {}, "po uspehu zapis o zavrnitvi ne ostane")

    def test_koda_vabila_velja_samo_dokler_je_vabilo_odprto(self):
        seja = self.seja(self.nas)

        def zacni(device_id):
            return self.post("/cast/pair/start", {"device_id": device_id, "name": "Nova"})["pair_id"]

        def korak1(p, device_id, pin, pricakovano=200):
            s = Spake2.odjemalec(pin, device_id, link_hub_streznik.IDENTITETA_HUBA, self.hub.odtis.encode(), p.encode())
            return s, self.post("/cast/pair/spake", {"pair_id": p, "device_id": device_id, "pb": s.sporocilo().hex()},
                                pricakovano=pricakovano)

        def korak2(p, device_id, s, o):
            cb = s.zakljuci(bytes.fromhex(o["pa"]))[1]
            return self.post("/cast/pair/finish", {"pair_id": p, "device_id": device_id, "cb": cb.hex()}, pricakovano=0)

        for konec in ("porabljeno", "preklicano"):
            with self.subTest(konec):
                v = self.post("/cast/pair/qr/invite", {}, seja)
                a, b = zacni("tv-1"), zacni("tv-2")
                s, o = korak1(a, "tv-1", v["pin"])
                if konec == "porabljeno":
                    self.assertTrue(self.pridruzi(v, "tv-3"))
                else:
                    self.post("/cast/pair/qr/invite/cancel", {"qr_id": v["qr_id"]}, seja)
                koda, odgovor = korak2(a, "tv-1", s, o)
                self.assertNotEqual(koda, 200)
                self.assertNotIn("token", odgovor)
                self.assertNotIn("pa", korak1(b, "tv-2", v["pin"], 0)[1][1])

    # --- obicajna raba ostane

    def test_porok_da_podpis(self):
        self.polni.add(self.a)
        for i, (porok, pot) in enumerate(((self.nas, self.povabi), (self.a, self.povabi), (self.nas, self.odobri), (self.a, self.odobri))):
            with self.subTest(porok=porok, pot=pot.__name__):
                k = self.kljuc("p%d" % i)
                nov = link_krog.id_iz_kljuca(k)
                zeton = pot(self.seja(porok), nov)
                self.vpisi(zeton, k)
                self.assertTrue(self.podpisan(nov))
                # Porocena naprava ni porok: brez zapisanega polnega dostopa naprej ne da podpisa.
                k2 = self.kljuc("d%d" % i)
                self.vpisi(self.povabi(zeton, link_krog.id_iz_kljuca(k2), k2), k2)
                self.assertFalse(self.podpisan(link_krog.id_iz_kljuca(k2)))

    def test_koda_z_zaslona_racunalnika_da_podpis(self):
        kode = []
        self.hub.ob_kodi = lambda _ime, koda: kode.append(koda)
        with mock.patch("secrets.randbelow", return_value=7):
            self.vpisi(self.s_kodo("100007", self.b), self.k_b, dokaz=False)
        self.assertEqual(kode, ["100007"])
        self.assertTrue(self.podpisan(self.b))


class SkupnaPravilaKroga(unittest.TestCase):
    """Zdruzevanje kroga po istih pravilih kot KrogZaupanja.zdruzi (Android 2.1.250)."""
    kljuc, seja = PodpisSredisca.kljuc, PodpisSredisca.seja

    def setUp(self):
        PodpisSredisca.setUp(self)
        # Naprava s polnim dostopom na tem racunalniku: samo ona (in racunalnik sam) sme odstraniti drugo.
        self.k_porok = self.kljuc("porok")
        self.porok = link_krog.id_iz_kljuca(self.k_porok)
        self.krog.dodaj(self.porok, self.k_porok, "Porok", "android", "n-0123456789abcdef")
        self.polni.add(self.porok)

    def vnos(self, i, kljuc, podpisnik, dodano):
        dodal = link_krog.id_iz_kljuca(podpisnik)
        podpis = link_kripto.podpisi(self.poti[podpisnik], link_krog.podatki_clana(i, kljuc, "tv", dodano, dodal))
        return {"clani": {i: {"kljuc": kljuc, "ime": "x", "platforma": "tv", "dodano": dodano, "dodal": dodal,
                              "podpis": base64.b64encode(podpis).decode()}}}

    def umik(self, i, ob, podpisnik=None):
        podpisnik = podpisnik or self.k_porok
        umaknil = link_krog.id_iz_kljuca(podpisnik)
        podpis = link_kripto.podpisi(self.poti[podpisnik], link_krog.podatki_umika(i, ob, umaknil))
        return {i: {"umaknjeno": ob, "umaknil": umaknil, "podpis": base64.b64encode(podpis).decode()}}

    def test_kljuc_starega_id_ja_zamenja_samo_naprava_s_polnim_dostopom(self):
        self.krog.dodaj("tv-star", self.k_b, "TV", "tv", self.nas, dodano=time.time() - 100)
        nov = self.kljuc("nov")
        for sosed in (True, False):
            for podpisnik in (self.k_a, self.k_b):              # clan brez polnega dostopa in dosedanji kljuc
                self.krog.zdruzi(self.vnos("tv-star", nov, podpisnik, time.time()), preveri_podpise=sosed)
                self.assertEqual(self.krog.clan("tv-star")["kljuc"], self.k_b)
            brez = self.vnos("tv-star", nov, self.k_a, time.time())
            brez["clani"]["tv-star"].update(podpis="", dodal=self.nas)
            self.krog.zdruzi(brez, preveri_podpise=sosed)
            self.assertEqual(self.krog.clan("tv-star")["kljuc"], self.k_b)
        self.polni.add(self.zrtev)
        self.assertTrue(self.krog.zdruzi(self.vnos("tv-star", nov, self.k_zrtev, time.time()), preveri_podpise=True))
        self.assertEqual(self.krog.clan("tv-star")["kljuc"], nov)

    def test_umaknjen_star_id_ne_dobi_drugega_kljuca_od_clana(self):
        self.krog.dodaj("tv-star", self.k_b, "TV", "tv", self.nas, dodano=time.time() - 100)
        self.assertTrue(self.krog.umakni("tv-star", self.nas))
        self.krog.zdruzi(self.vnos("tv-star", self.kljuc("nov"), self.k_a, time.time() + 1), preveri_podpise=True)
        self.assertIsNone(self.krog.clan("tv-star"))

    def test_id_iz_kljuca_samo_s_svojim_kljucem(self):
        for i in (self.nas + "-x", self.b):
            for sosed in (True, False):
                self.krog.zdruzi(self.vnos(i, self.k_a, self.k_a, time.time()), preveri_podpise=sosed)
                self.assertNotIn(i, self.krog.clani)
        self.assertTrue(self.krog.zdruzi(self.vnos(self.b + "-os", self.k_b, self.k_a, time.time()), preveri_podpise=True))

    def test_umik_ki_ga_izvemo_po_vrnitvi(self):
        """Sredisce je bilo ugasnjeno, ko je bila naprava umaknjena in vrnjena: krog kaze le se clana in pretekli umik."""
        zdaj = time.time()
        self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=zdaj - 500)
        self.hub._zetoni["star"] = (self.b, "B", zdaj - 300, "", "", self.k_b)
        self.hub._zetoni["sorodnik"] = ("app", "C", zdaj - 300, self.b, "", self.k_b)
        krog = {**self.vnos(self.b, self.k_b, self.k_porok, zdaj - 100), "umikiPrej": self.umik(self.b, zdaj - 200)}
        ponarejen = json.loads(json.dumps(krog))
        ponarejen["umikiPrej"][self.b]["umaknjeno"] += 1
        with mock.patch.object(link_dostop, "ob_umiku_iz_kroga") as vzemi:
            self.krog.zdruzi(ponarejen, preveri_podpise=True)
            self.assertTrue(self.hub.naprava_zetona("star"), "umik brez veljavnega podpisa od soseda ne velja")
            vzemi.assert_not_called()
            self.assertTrue(self.krog.zdruzi(krog, preveri_podpise=True))
            self.assertEqual(vzemi.call_args[0][1], {self.b: zdaj - 200}, "dovoljenja izpred umika gredo")
            vzemi.reset_mock()
            self.assertFalse(self.krog.zdruzi(krog, preveri_podpise=True), "isti krog drugic nicesar ne spremeni")
            vzemi.assert_not_called()
        self.assertTrue(self.krog.je_clan(self.b))
        for z in ("star", "sorodnik"):
            self.assertIsNone(self.hub.naprava_zetona(z), z)
        self.hub._zetoni["nov"] = (self.b, "B", time.time() + 0.01, "", "", self.k_b)
        self.assertTrue(self.hub.naprava_zetona("nov"))
        self.assertEqual(self.krog.json()["umikiPrej"], krog["umikiPrej"], "umik potuje naprej s podpisom")
        self.assertEqual(self.krog.json()["umiki"], {})
        znova = link_krog.Krog(self.krog.pot)
        self.assertEqual(znova.json(), self.krog.json())

    def test_umik_in_vrnitev_pred_nami_ostaneta_zapisana(self):
        zdaj = time.time()
        self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=zdaj - 500)
        self.krog.umakni(self.b, self.nas, zdaj - 200)
        self.assertNotIn("umikiPrej", self.krog.json(), "umik, ki se velja, je ze v umiki")
        self.krog.zdruzi(self.vnos(self.b, self.k_b, self.k_porok, zdaj - 100), preveri_podpise=True)
        self.assertTrue(self.krog.je_clan(self.b))
        self.assertAlmostEqual(self.krog.json()["umikiPrej"][self.b]["umaknjeno"], zdaj - 200, delta=0.001)

    def test_nasa_ponovna_seznanitev_prezivi_uro_ki_prehiteva(self):
        """Umik je postavila ura, ki prehiteva za uro; napravo smo nato znova seznanili mi: njen zeton ostane tudi po zagonu."""
        zdaj = time.time()
        self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=zdaj - 500)
        self.krog.zdruzi({"umiki": self.umik(self.b, zdaj + 3600)}, preveri_podpise=True)
        self.hub._zetoni["nov"] = (self.b, "B", time.time() + 0.01, "", "", self.k_b)
        self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=zdaj + 3600.001)
        self.assertTrue(self.hub.naprava_zetona("nov"))
        with mock.patch.object(link_krog, "_krog", link_krog.Krog(self.krog.pot)):
            self.assertTrue(self.hub.naprava_zetona("nov"))

    def test_umik_enega_programa_velja_za_vso_napravo(self):
        """Dovoljenja veljajo za napravo: gredo ob umiku in vrnitvi katerega koli njenega id-ja, tudi ce ga izvemo pozneje.
        Sorodni id z izmisljenim zgodnjim casom tega ne prepreci."""
        zdaj = time.time()
        for i in (self.b, self.b + "-os"):
            self.krog.dodaj(i, self.k_b, "B", "tv", self.nas, dodano=zdaj - 500)
        i = self.b + "-os"
        with mock.patch.object(link_dostop, "ob_umiku_iz_kroga") as vzemi:
            self.krog.zdruzi({**self.vnos(i, self.k_b, self.k_porok, zdaj - 100), "umikiPrej": self.umik(i, zdaj - 200)},
                             preveri_podpise=True)
            self.assertEqual(vzemi.call_args[0][1], {self.b: zdaj - 200})
        self.hub._zetoni["z"] = (self.b, "B", zdaj - 300, "", "", self.k_b)
        self.assertFalse(self.krog.je_clan(self.b), "vpis izpred umika ne velja pod nobenim id-jem naprave")
        self.assertIsNone(self.hub.naprava_zetona("z"))

    def test_umaknjen_star_id_od_sredisca_brez_podpisa_ne_dobi_drugega_kljuca(self):
        zdaj = time.time()
        self.krog.dodaj("tv-star", self.k_b, "TV", "tv", self.nas, dodano=zdaj - 500)
        self.assertTrue(self.krog.umakni("tv-star", self.nas, zdaj - 100))
        self.polni.add(self.zrtev)
        krog = self.vnos("tv-star", self.kljuc("nov"), self.k_zrtev, zdaj - 200)
        krog["clani"]["tv-star"]["podpis"] = ""
        self.krog.zdruzi(krog)
        self.assertEqual(self.krog.clani["tv-star"]["kljuc"], self.k_b)

    def test_isti_krog_novemu_kljucu_ne_da_polnega_dostopa(self):
        """Porok s starim id-jem v istem krogu dobi nov kljuc: ta se ne sme zamenjati kljuca nikomur drugemu."""
        zdaj = time.time()
        for i, k in (("porok-star", self.k_zrtev), ("tv-star", self.k_b)):
            self.krog.dodaj(i, k, "X", "tv", self.nas, dodano=zdaj - 500)
        nov, tretji = self.kljuc("nov"), self.kljuc("tretji")
        self.polni.add(self.zrtev)
        krog = self.vnos("porok-star", nov, self.k_zrtev, zdaj - 100)
        podpis = link_kripto.podpisi(self.poti[nov], link_krog.podatki_clana("tv-star", tretji, "tv", zdaj - 50, "porok-star"))
        krog["clani"]["tv-star"] = {"kljuc": tretji, "ime": "x", "platforma": "tv", "dodano": zdaj - 50, "dodal": "porok-star",
                                    "podpis": base64.b64encode(podpis).decode()}
        with mock.patch.object(link_dostop, "je_porok", side_effect=lambda i: True):
            self.krog.zdruzi(krog, preveri_podpise=True)
        self.assertEqual(self.krog.clan("porok-star")["kljuc"], nov)
        self.assertEqual(self.krog.clan("tv-star")["kljuc"], self.k_b)

    def test_star_umik_po_ze_znani_vrnitvi_vzame_stara_dovoljenja(self):
        zdaj = time.time()
        self.krog.zdruzi(self.vnos(self.b, self.k_b, self.k_porok, zdaj - 100), preveri_podpise=True)
        with mock.patch.object(link_dostop, "ob_umiku_iz_kroga") as vzemi:
            self.krog.zdruzi({"umiki": self.umik(self.b, zdaj - 200)}, preveri_podpise=True)
            self.assertEqual(vzemi.call_args[0][1], {self.b: zdaj - 200})
        self.assertTrue(self.krog.je_clan(self.b))

    def test_umik_ure_ki_zaostaja_velja_od_takrat_ko_smo_ga_videli(self):
        zdaj = time.time()
        self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=zdaj - 500)
        self.hub._zetoni["star"] = (self.b, "B", zdaj - 300, "", "", self.k_b)
        self.krog.zdruzi({"umiki": self.umik(self.b, zdaj - 400)}, preveri_podpise=True)
        self.krog.zdruzi(self.vnos(self.b, self.k_b, self.k_porok, zdaj - 100), preveri_podpise=True)
        self.assertTrue(self.krog.je_clan(self.b))
        self.assertIsNone(self.hub.naprava_zetona("star"))

    def test_umaknjen_kljuc_se_pod_novim_id_jem_vrne_samo_s_podpisom(self):
        zdaj = time.time()
        self.krog.dodaj("tv-star", self.k_b, "B", "tv", self.nas, dodano=zdaj - 500)
        self.krog.umakni("tv-star", self.nas, zdaj - 200)
        for brez in ("", self.b):
            krog = self.vnos(self.b, self.k_b, self.k_b, zdaj - 100)
            krog["clani"][self.b].update(dodal=brez, **({} if brez else {"podpis": ""}))
            self.krog.zdruzi(krog)
            self.assertFalse(self.krog.je_clan(self.b), "sredisce umaknjenega kljuca ne vrne brez podpisa drugega clana")
        self.krog.zdruzi(self.vnos(self.b, self.k_b, self.k_porok, zdaj - 100))
        self.assertTrue(self.krog.je_clan(self.b))

    def test_vrnitev_enega_id_ja_ne_prinese_nepodpisanega_sorodnika(self):
        zdaj = time.time()
        self.krog.dodaj("tv-star", self.k_b, "B", "tv", self.nas, dodano=zdaj - 500)
        self.krog.umakni("tv-star", self.nas, zdaj - 200)
        krog = self.vnos(self.b, self.k_b, self.k_porok, zdaj - 100)
        krog["clani"][self.b + "-os"] = dict(krog["clani"][self.b], podpis="")
        self.krog.zdruzi(krog)
        self.assertIsNotNone(self.krog.clan(self.b))
        self.assertNotIn(self.b + "-os", self.krog.clani)

    def test_vrnitev_velja_tudi_ce_je_podpisnik_v_krogu_za_njo(self):
        zdaj = time.time()
        novi = sorted((self.kljuc("p%d" % i) for i in range(2)), key=link_krog.id_iz_kljuca)
        vracajoci, podpisnik = novi
        i, p = map(link_krog.id_iz_kljuca, novi)
        self.krog.dodaj(i, vracajoci, "B", "tv", self.nas, dodano=zdaj - 500)
        self.krog.zdruzi({"umiki": self.umik(i, zdaj - 200, vracajoci)}, preveri_podpise=True)      # odjavila se je sama
        krog = self.vnos(i, vracajoci, podpisnik, zdaj - 100)
        krog["clani"].update(self.vnos(p, podpisnik, self.k_a, zdaj - 150)["clani"])
        self.krog.zdruzi(krog, preveri_podpise=True)
        self.assertTrue(self.krog.je_clan(i))

    def test_podpis_velja_dokler_je_kljuc_clan_pod_drugim_id_jem(self):
        """Umaknjen je samo star id naprave: njen kljuc je se clan, zato podpis velja kot na Androidu."""
        zdaj = time.time()
        a = link_krog.id_iz_kljuca(self.k_a)
        self.krog.dodaj("a-star", self.k_a, "A", "tv", self.nas, dodano=zdaj - 500)
        self.assertTrue(self.krog.umakni("a-star", self.nas, zdaj + 1))
        self.assertTrue(self.krog.zdruzi(self.vnos(self.b, self.k_b, self.k_a, zdaj), preveri_podpise=True))
        self.krog.umakni(a, self.nas, zdaj + 1)
        c = self.kljuc("c")
        self.assertFalse(self.krog.zdruzi(self.vnos(link_krog.id_iz_kljuca(c), c, self.k_a, zdaj), preveri_podpise=True))

    def test_umaknjen_id_brez_vnosa_se_ne_vrne_z_lastnim_podpisom(self):
        zdaj = time.time()
        self.krog.dodaj("tv-star", self.k_b, "B", "tv", self.nas, dodano=zdaj - 500)
        self.krog.zdruzi({"umiki": self.umik(self.b, zdaj - 200)}, preveri_podpise=True)
        for sosed in (True, False):
            self.krog.zdruzi(self.vnos(self.b, self.k_b, self.k_b, zdaj - 100), preveri_podpise=sosed)
            self.assertIsNone(self.krog.clan(self.b))
        self.krog.zdruzi(self.vnos(self.b, self.k_b, self.k_porok, zdaj - 100), preveri_podpise=True)
        self.assertIsNotNone(self.krog.clan(self.b))

    def test_star_id_seznanjene_naprave_zunaj_kroga_ne_dobi_tujega_kljuca(self):
        """Naprava ima nas zeton, v krogu je se ni: clan pod njen id ne vpise svojega kljuca (prijavil bi se namesto nje)."""
        zdaj = time.time()
        zeton = self.hub._nov_zeton("tv-star", "TV")
        for sosed in (True, False):
            self.krog.zdruzi(self.vnos("tv-star", self.k_a, self.k_a, zdaj), preveri_podpise=sosed)
            brez = self.vnos("tv-star", self.k_a, self.k_a, zdaj)
            brez["clani"]["tv-star"].update(podpis="", dodal="")
            self.krog.zdruzi(brez, preveri_podpise=sosed)
            self.assertIsNone(self.krog.clan("tv-star"))
            self.assertTrue(self.hub.naprava_zetona(zeton))
        self.krog.zdruzi(self.vnos("prost-id", self.k_b, self.k_a, zdaj), preveri_podpise=True)
        self.assertIsNotNone(self.krog.clan("prost-id"), "prost star id vpise vsak clan, kot doslej")
        self.polni.add(self.zrtev)
        self.krog.zdruzi(self.vnos("tv-star", self.k_b, self.k_zrtev, zdaj), preveri_podpise=True)
        self.assertEqual(self.krog.clan("tv-star")["kljuc"], self.k_b)
        self.assertIsNotNone(link_krog.Krog(self.krog.pot).clan("tv-star"), "nalaganje z diska clana ne izgubi")

    def test_star_id_seznanjene_naprave_dobi_svoj_kljuc(self):
        self.hub._nov_zeton("tv-star", "TV", kljuc=self.k_b)
        self.krog.zdruzi(self.vnos("tv-star", self.k_b, self.k_a, time.time()), preveri_podpise=True)
        self.assertEqual(self.krog.clan("tv-star")["kljuc"], self.k_b)

    def test_nalaganje_ne_izgubi_clana_ob_umaknjenem_starem_id_ju(self):
        zdaj = time.time()
        self.krog.dodaj("mobile-star", self.k_b, "B", "tv", self.nas, dodano=zdaj - 500)
        self.krog.zdruzi({"clani": {self.b: {"kljuc": self.k_b, "ime": "B", "platforma": "tv", "dodano": zdaj - 400}}})
        self.assertTrue(self.krog.umakni("mobile-star", self.nas))
        self.assertIsNotNone(self.krog.clan(self.b))
        self.assertIsNotNone(link_krog.Krog(self.krog.pot).clan(self.b))

    def test_po_odjavi_dokazi_prejsnjih_naprav_ne_veljajo(self):
        """Sredisce, ki tece naprej: zeton, seja in vstopnica izpred odjave naprave ne smejo znova vpisati."""
        pot = self.hub._pot_zetonov
        for prvi in ("zeton", "seja", "vstopnica", "nov zeton", "nova seja", "zapis", "krog"):
            with self.subTest(prvi=prvi):
                zeton = self.hub._nov_zeton("tv-x", "TV", porok=link_hub_streznik.ZASLON, kljuc=self.k_b)
                self.assertIsNotNone(self.hub._zapis_zetona(zeton))
                self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas)
                seja, vstopnica = self.seja(self.b), self.hub._nova_vstopnica(self.b, kljuc=self.k_b)
                link_krog.pozabi_krog()
                self.krog = link_krog.krog()
                if prvi == "nov zeton":
                    nov = self.hub._nov_zeton(self.a, "A", porok=link_hub_streznik.ZASLON)
                    self.assertIsNotNone(self.hub._zapis_zetona(nov))
                    self.assertEqual(set(self.hub._zetoni), {nov})
                elif prvi == "nova seja":
                    nova = self.hub._nova_seja(self.a, self.k_a)
                    self.assertIsNone(self.hub._zapis_zetona(zeton))
                    self.assertEqual(set(self.hub._seje), {nova})
                elif prvi in ("zapis", "krog"):
                    self.hub._shrani_zetone() if prvi == "zapis" else self.hub.preklici_umaknjene()
                    self.assertEqual(self.hub._zetoni, {})
                elif prvi == "seja":
                    self.assertIsNone(self.hub._zapis_zetona(seja))
                elif prvi == "zeton":
                    self.assertEqual(self.hub.vpisi_v_krog(zeton, self.k_b, "B", "tv")[1], "naprava_ni_seznanjena")
                self.assertIsNone(self.hub.porabi_vstopnico_zapis(vstopnica))
                self.assertIsNone(self.hub._zapis_zetona(zeton))
                self.assertFalse(self.krog.je_clan(self.b))
                self.assertNotIn(seja, self.hub._seje)
                with open(pot, encoding="utf-8") as d:
                    self.assertNotIn("tv-x", d.read())

    def test_kljuc_naprave_ne_caka_na_zaklep_kroga(self):
        """pozabi_krog drzi zaklep modula in caka na krog, preverjanje zetona pa obratno: kljuc ima svoj zaklep."""
        izid = []
        with link_krog._zaklep, mock.patch.object(link_krog, "_javni", None):
            nit = threading.Thread(target=lambda: izid.append(link_krog.javni_kljuc_b64()), daemon=True)
            nit.start()
            nit.join(5)
            self.assertEqual(izid, [self.k_nas])

    def test_umik_velja_po_nasi_uri(self):
        """Ura naprave, ki je umikala, prehiteva (ali cas ponaredi clan) oziroma zaostaja: steje, kdaj smo umik izvedeli."""
        for zamik in (10 * 365 * 86400, 3600, -3600):
            with self.subTest(zamik=zamik):
                i, zdaj = self.b, time.time()
                _pozabi(self.krog, i)
                self.krog.dodaj(i, self.k_b, "B", "tv", self.nas, dodano=zdaj - 5000)
                self.hub._zetoni["prej"] = (i, "B", zdaj - 5, "", "", self.k_b)
                seja = self.seja(i)
                self.krog.zdruzi({**self.vnos(i, self.k_b, self.k_porok, zdaj + zamik), "umikiPrej": self.umik(i, zdaj + zamik)},
                                 preveri_podpise=True)
                self.assertTrue(self.krog.je_clan(i))
                time.sleep(0.02)
                self.hub._zetoni["potem"] = (i, "B", time.time(), "", "", self.k_b)
                for krog in (self.krog, link_krog.Krog(self.krog.pot)):
                    with mock.patch.object(link_krog, "_krog", krog):
                        self.assertEqual(self.hub._umik(i, "", zdaj - 5), True)
                        self.assertTrue(self.hub.naprava_zetona("potem"))
                self.assertIsNone(self.hub.naprava_zetona("prej"))
                self.assertIsNone(self.hub.naprava_zetona(seja), "tudi seja izpred umika")
                self.hub.preklici_umaknjene()
                self.assertNotIn(seja, self.hub._seje)
                # Zapis starejse razlicice brez casa prejema: umik iz prihodnosti velja najpozneje od nalaganja.
                with open(self.krog.pot, encoding="utf-8") as d:
                    star = json.load(d)
                star.pop("videno")
                kopija = self.krog.pot + ".star"
                with open(kopija, "w", encoding="utf-8") as d:
                    json.dump(star, d)
                self.assertLessEqual(link_krog.Krog(kopija).pretekli_umik(i), time.time())

    def test_drug_umik_za_ze_znanim_poznejsim_casom(self):
        """Pretekli umik s casom iz prihodnosti ne sme prekriti resnicnega umika, ki pride za njim."""
        zdaj = time.time()
        self.krog.zdruzi({"umikiPrej": self.umik(self.b, zdaj + 9000)}, preveri_podpise=True)
        self.krog.umiki_prej[self.b]["videno"] = zdaj - 1000
        self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=zdaj + 9001)
        self.krog.umiki.pop(self.b, None)
        self.krog.clani[self.b].update(dodano=zdaj - 500, dodal="", podpis="")
        self.hub._zetoni["star"] = (self.b, "B", time.time() - 1, "", "", self.k_b)
        self.krog.zdruzi({"umiki": self.umik(self.b, zdaj)}, preveri_podpise=True)
        self.krog.zdruzi(self.vnos(self.b, self.k_b, self.k_porok, zdaj + 9002), preveri_podpise=True)
        self.assertTrue(self.krog.je_clan(self.b))
        self.assertIsNone(self.hub.naprava_zetona("star"))

    def test_pretekli_umik_pred_clanom(self):
        zdaj = time.time()
        self.krog.zdruzi({"umikiPrej": self.umik(self.b, zdaj - 200)}, preveri_podpise=True)
        self.krog.zdruzi(self.vnos(self.b, self.k_b, self.k_a, zdaj - 300), preveri_podpise=True)
        self.assertFalse(self.krog.je_clan(self.b))
        self.assertFalse(link_krog.Krog(self.krog.pot).je_clan(self.b))

    def test_pokvarjen_vnos_ne_prekine_zdruzevanja(self):
        zdaj = time.time()
        for slab in (json.loads('{"x": {"umaknjeno": 1%s}}' % ("0" * 400)), {"\ud800": {"umaknjeno": 5.0}}, {"x": 5}, [1], "x", 7,
                     {"x": {"umaknjeno": 5.0, "umaknil": "\ud800"}}):
            for polje in ("umiki", "umikiPrej", "clani"):
                with self.subTest(slab=str(slab)[:30], polje=polje):
                    self.krog.clani.pop(self.b, None)
                    krog = self.vnos(self.b, self.k_b, self.k_a, zdaj)
                    krog[polje] = slab if polje != "clani" else {"\ud800": krog["clani"][self.b], "y": slab, **krog["clani"]}
                    self.assertTrue(self.krog.zdruzi(krog, preveri_podpise=True))
                    self.assertTrue(link_krog.Krog(self.krog.pot).je_clan(self.b))

    def test_zaseden_id_velja_za_vsa_sredisca_in_za_drug_program(self):
        zdaj = time.time()
        self.hub._nov_zeton("tv-star", "TV")
        drugo = link_hub_streznik.Hub(nas_id=self.nas)
        self.krog.zdruzi(self.vnos("tv-star", self.k_a, self.k_a, zdaj), preveri_podpise=True)
        self.assertIsNone(self.krog.clan("tv-star"))
        del drugo
        # Program brez sredisca bere shranjene zetone.
        with open(os.path.join(self.mapa, "hub-zetoni.json"), "w", encoding="utf-8") as d:
            json.dump({"z": ["tv-star", "TV", zdaj, "", "", ""], "s": ["potekel", "X", zdaj - 90000, "", "", ""], "k": 5}, d)
        with mock.patch.object(link_krog, "_zasedeni_klici", []), mock.patch.object(link_krog, "_mapa_nastavitev", return_value=self.mapa):
            self.krog.zdruzi(self.vnos("tv-star", self.k_a, self.k_a, zdaj), preveri_podpise=True)
            self.krog.zdruzi(self.vnos("potekel", self.k_b, self.k_a, zdaj), preveri_podpise=True)
        self.assertIsNone(self.krog.clan("tv-star"))
        self.assertIsNotNone(self.krog.clan("potekel"))

    def test_isti_kljuc_v_drugem_zapisu_ne_velja(self):
        """Zadnji znak pred == ima neuporabljene bite: drug niz istega kljuca bi obsel vse primerjave."""
        zdaj = time.time()
        znaki = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
        drug = self.k_b[:-3] + znaki[znaki.index(self.k_b[-3]) + 1] + "=="
        self.assertEqual(base64.b64decode(drug), base64.b64decode(self.k_b))
        self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=zdaj - 500)
        self.krog.umakni(self.b, self.nas, zdaj - 200)
        self.krog.zdruzi({"clani": {self.b + "-os": {"kljuc": drug, "ime": "B", "platforma": "tv", "dodano": zdaj}}})
        self.assertFalse(self.krog.je_clan(self.b))
        self.assertFalse(self.krog.je_clan(self.b + "-os"))
        self.assertFalse(self.krog.dodaj("tv-star", drug, "B", "tv", self.nas))

    def test_star_zeton_ne_prezivi_nase_nove_seznanitve(self):
        """Umaknjena drugje, pri nas znova seznanjena, umik izvemo sele potem: star zeton pade, naprava se prijavi s podpisom."""
        zdaj = time.time()
        self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=zdaj - 500)
        self.hub._zetoni["star"] = (self.b, "B", zdaj - 300, "", "", self.k_b)
        self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=zdaj - 100)
        self.krog.zdruzi({"umikiPrej": self.umik(self.b, zdaj - 200)}, preveri_podpise=True)
        self.assertTrue(self.krog.je_clan(self.b))
        self.assertIsNone(self.hub.naprava_zetona("star"))

    def test_napacen_kljuc_starejse_razlicice_popravi_vsak_clan(self):
        self.krog.clani[self.b] = {"id": self.b, "kljuc": self.k_zrtev, "ime": "B", "platforma": "tv", "dodano": 5.0, "dodal": "",
                                   "imenovano": 0.0}
        self.krog.zdruzi(self.vnos(self.b, self.k_b, self.k_a, time.time()), preveri_podpise=True)
        self.assertEqual(self.krog.clan(self.b)["kljuc"], self.k_b)

    def test_meja_odvzema_ni_v_prihodnosti(self):
        """Odlozen odvzem (zapis dovoljenj ni uspel) z mejo v prihodnosti bi vzel tudi poznejso privolitev."""
        zdaj = time.time()
        self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=zdaj - 500)
        with mock.patch.object(link_dostop, "ob_umiku_iz_kroga") as vzemi:
            self.krog.zdruzi({**self.vnos(self.b, self.k_b, self.k_porok, zdaj + 9000), "umikiPrej": self.umik(self.b, zdaj + 9000)},
                             preveri_podpise=True)
            self.assertTrue(zdaj <= vzemi.call_args[0][1][self.b] <= time.time())

    def test_zaokrozen_odmev_umika_ni_nov_umik(self):
        zdaj = round(time.time(), 3)
        self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=zdaj - 500)
        for n, polje in enumerate(("umiki", "umikiPrej")):
            with self.subTest(polje):
                ob = zdaj - 200 + n
                self.krog.zdruzi({polje: self.umik(self.b, ob)}, preveri_podpise=True)
                videno = self.krog.umiki_prej[self.b]["videno"]
                time.sleep(0.01)
                self.krog.zdruzi({polje: self.umik(self.b, ob + 0.001)}, preveri_podpise=True)
                self.assertEqual(self.krog.umiki_prej[self.b]["videno"], videno)

    def test_zetoni_na_disku_se_berejo_enkrat_in_pokvarjen_ne_izklopi_varovala(self):
        zdaj = time.time()
        with open(os.path.join(self.mapa, "hub-zetoni.json"), "w", encoding="utf-8") as d:
            d.write('{"a": ["x", "X", 1%s, "", "", ""], "b": ["y", "Y", "slab"], "z": ["tv-star", "TV", %f, "", "", ""]}' % ("0" * 400, zdaj))
        krog = {"clani": {i: self.vnos(i, self.k_a, self.k_a, zdaj)["clani"][i] for i in ("prvi", "drugi", "tv-star")}}
        with mock.patch.object(link_krog, "_zasedeni_klici", []), \
                mock.patch.object(link_krog, "_mapa_nastavitev", return_value=self.mapa) as mapa:
            self.krog.zdruzi(krog, preveri_podpise=True)
            self.assertEqual(mapa.call_count, 1)
        self.assertIsNone(self.krog.clan("tv-star"))
        self.assertIsNotNone(self.krog.clan("prvi"))

    def test_neberljivi_zetoni_ne_izklopijo_varovala(self):
        zdaj = time.time()
        pot = os.path.join(self.mapa, "hub-zetoni.json")
        with mock.patch.object(link_krog, "_zasedeni_klici", []), mock.patch.object(link_krog, "_mapa_nastavitev", return_value=self.mapa):
            for vsebina in ("{", "[]"):
                with self.subTest(vsebina):
                    with open(pot, "w", encoding="utf-8") as d:
                        d.write(vsebina)
                    self.krog.zdruzi(self.vnos("tv-star", self.k_a, self.k_b, zdaj))
                    self.assertIsNone(self.krog.clan("tv-star"))
            with open(pot, "w", encoding="utf-8") as d:
                json.dump({"z": ["tv-moja", "TV", zdaj, "", "", self.k_a]}, d)
            self.krog.zdruzi(self.vnos("tv-moja", self.k_a, self.k_a, zdaj), preveri_podpise=True)
            self.assertIsNotNone(self.krog.clan("tv-moja"), "zeton je vezan na isti kljuc")
            os.remove(pot)                        # sredisca se ni bilo: nic ni zasedeno
            self.krog.zdruzi(self.vnos("tv-star", self.k_a, self.k_a, zdaj), preveri_podpise=True)
            self.assertIsNotNone(self.krog.clan("tv-star"))

    def test_drug_program_ne_povozi_umika_na_disku(self):
        """Program s starim krogom v pomnilniku je ob svojem zapisu izbrisal umik: po zagonu je bila naprava spet clan."""
        zdaj = time.time()
        self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=zdaj - 500)
        self.krog.dodaj("tv-odsla", self.k_zrtev, "Odsla", "tv", self.nas, dodano=zdaj - 500)
        self.krog.umakni("tv-odsla", self.nas)
        drugi = link_krog.Krog(self.krog.pot)
        drugi.umiki["tv-odsla"]["videno"] = zdaj - 50       # kar ze vemo, ostane po nasem
        self.krog.umakni(self.b, self.nas)
        videno = self.krog.umiki[self.b]["videno"]
        time.sleep(0.01)
        self.assertTrue(drugi.dodaj("tv-nov", self.k_zrtev, "Nov", "tv", self.nas))
        self.assertFalse(drugi.je_clan(self.b))
        self.assertEqual(drugi.umiki[self.b]["videno"], videno)
        self.assertEqual(drugi.umiki["tv-odsla"]["videno"], zdaj - 50)
        nov = link_krog.Krog(self.krog.pot)
        self.assertFalse(nov.je_clan(self.b))
        self.assertTrue(nov.je_clan("tv-nov"))
        self.krog.preimenuj(self.a, "Dnevna")
        self.assertTrue(link_krog.Krog(self.krog.pot).je_clan("tv-nov"), "tudi nov clan drugega programa ostane")

    def test_drug_program_je_zamenjal_kljuc(self):
        """Datoteka drugega programa se zdruzi pod zaklepom kroga: link_dostop (njegov zaklep -> krog) takrat ne sme biti klican."""
        zdaj = time.time()
        self.krog.dodaj("tv-star", self.k_b, "TV", "tv", self.nas, dodano=zdaj - 500)
        drugi = link_krog.Krog(self.krog.pot)
        self.assertTrue(drugi.dodaj("tv-star", self.k_zrtev, "TV", "tv", self.nas, dodano=zdaj - 100))
        pod_zaklepom = []
        with mock.patch.object(link_dostop, "je_porok", side_effect=lambda _i: pod_zaklepom.append(self.krog._zaklep._is_owned()) or False):
            self.krog.preimenuj(self.a, "Dnevna")
        self.assertNotIn(True, pod_zaklepom)
        for krog in (self.krog, link_krog.Krog(self.krog.pot)):
            self.assertEqual(krog.clan("tv-star")["kljuc"], self.k_zrtev)
            self.assertEqual(krog.clan(self.a)["ime"], "Dnevna")

    def test_novo_ime_naprave_ohranijo_vsi_programi_racunalnika(self):
        """Program, ki je krog prebral pred novim imenom, ga ob svojem zapisu ne sme vrniti na staro."""
        self.krog.dodaj("tv-star", self.k_b, "Staro", "tv", self.nas, dodano=time.time() - 500)
        drugi = link_krog.Krog(self.krog.pot)
        self.assertTrue(self.krog.posodobi_ime("tv-star", self.k_b, "Novo"))
        drugi.dodaj("tv-nov", self.k_zrtev, "Nov", "tv", self.nas)
        for krog in (drugi, link_krog.Krog(self.krog.pot)):
            self.assertEqual(krog.clan("tv-star")["ime"], "Novo")
        self.assertTrue(self.krog.posodobi_ime("tv-star", self.k_b, "Se novejse"))      # datoteko je vmes zapisal drugi
        self.assertTrue(self.krog.je_clan("tv-nov"))
        for krog in (self.krog, link_krog.Krog(self.krog.pot)):
            self.assertEqual(krog.clan("tv-star")["ime"], "Se novejse")

    def test_zaseden_zaklep_zapisa_ne_izgubi_umika(self):
        from core import shramba_json
        self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=time.time() - 500)
        self.assertTrue(link_krog.Krog(self.krog.pot).je_clan(self.b))
        with shramba_json.zaklep(self.krog.pot):
            self.krog.umakni(self.b, self.nas)
        self.assertFalse(link_krog.Krog(self.krog.pot).je_clan(self.b))

    def test_zaokrozen_odmev_ne_zavrne_zetona_po_umiku(self):
        """Brez vrnitve velja umik iz `umiki`: odmev, zaokrozen navzgor, mu ne sme dati novega casa prejema."""
        zdaj = round(time.time(), 3)
        self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=zdaj - 500)
        self.krog.zdruzi({"umiki": self.umik(self.b, zdaj - 200)}, preveri_podpise=True)
        videno = self.krog.umaknjen_videno(self.b)
        time.sleep(0.01)
        self.krog.zdruzi({"umiki": self.umik(self.b, zdaj - 200 + 0.001)}, preveri_podpise=True)
        self.assertEqual(self.krog.umaknjen_videno(self.b), videno)

    def test_po_odjavi_star_primerek_kroga_ne_zapise(self):
        star = self.krog
        pot = star.pot
        with mock.patch.object(link_krog, "_krog", star), mock.patch.object(link_krog, "_pot_kroga", return_value=pot), \
                mock.patch.object(link_krog, "_mapa_nastavitev", return_value=self.mapa):
            link_krog.pozabi_krog()
        star.dodaj("tv-nov", self.k_zrtev, "Nov", "tv", self.nas)
        self.assertFalse(os.path.exists(pot))

    def test_pretekli_umik_brez_vrnitve_je_umik(self):
        zdaj = time.time()
        self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=zdaj - 500)
        self.krog.zdruzi({"umikiPrej": self.umik(self.b, zdaj - 200)}, preveri_podpise=True)
        self.assertFalse(self.krog.je_clan(self.b))


class UmikSamoSPolnimDostopom(unittest.TestCase):
    """Lastnik, 27. 12. 2026: drugo napravo lahko odstrani samo naprava s polnim dostopom (link_dostop.je_porok); sebe vsaka."""
    setUp, kljuc, seja = SkupnaPravilaKroga.setUp, SkupnaPravilaKroga.kljuc, SkupnaPravilaKroga.seja
    vnos, umik = SkupnaPravilaKroga.vnos, SkupnaPravilaKroga.umik

    def clan_b(self):
        self.zdaj = time.time()
        self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=self.zdaj - 500)
        self.hub._zetoni["b"] = (self.b, "B", self.zdaj - 300, "", "", self.k_b)

    def brez_podpisa(self, i, ob, kdo):
        return {i: {"umaknjeno": ob, "umaknil": kdo}}

    def zavrnjen(self, krog, sosed):
        """Umik ne pusti sledi: clan, zeton, dovoljenja, zapis in datoteka so nedotaknjeni."""
        prej, disk = self.krog.json(), open(self.krog.pot, encoding="utf-8").read()
        with mock.patch.object(link_dostop, "ob_umiku_iz_kroga") as vzemi:
            self.assertFalse(self.krog.zdruzi(krog, preveri_podpise=sosed))
            vzemi.assert_not_called()
        self.assertEqual(self.krog.json(), prej)
        self.assertEqual(open(self.krog.pot, encoding="utf-8").read(), disk)
        self.assertTrue(self.hub.naprava_zetona("b"))

    def test_clan_brez_polnega_dostopa_druge_ne_odjavi(self):
        """Zaporedni, vsakic novejsi umiki so drugi napravi vsakic razveljavili zeton in dovoljenja."""
        self.clan_b()
        for n in range(3):
            for polje in ("umiki", "umikiPrej"):
                for sosed in (True, False):
                    with self.subTest(n=n, polje=polje, sosed=sosed):
                        self.zavrnjen({polje: self.umik(self.b, self.zdaj + n, self.k_a)}, sosed)

    def test_sredisce_brez_podpisa_ne_odstrani(self):
        """Clan, ki je sredisce, bi sicer isto naredil brez podpisa ali se skliceval na druge."""
        self.clan_b()
        for polje in ("umiki", "umikiPrej"):
            for kdo in ("", self.a, self.b, self.porok, self.nas, "neznan"):
                with self.subTest(polje=polje, kdo=kdo):
                    self.zavrnjen({polje: self.brez_podpisa(self.b, self.zdaj, kdo)}, False)
        tuj = self.umik(self.b, self.zdaj, self.k_a)
        tuj[self.b]["umaknil"] = self.porok
        self.zavrnjen({"umiki": tuj}, False)

    def test_porok_ta_racunalnik_in_naprava_sama_smejo(self):
        for ime, podpisnik in (("porok", self.k_porok), ("racunalnik", self.k_nas), ("sama", self.k_b)):
            for sosed in (True, False):
                with self.subTest(ime, sosed=sosed):
                    _pozabi(self.krog, self.b)
                    self.clan_b()
                    self.poti.setdefault(self.k_nas, os.path.join(self.mapa, "nas.pem"))
                    self.assertTrue(self.krog.zdruzi({"umiki": self.umik(self.b, self.zdaj, podpisnik)}, preveri_podpise=sosed))
                    self.assertFalse(self.krog.je_clan(self.b))
                    self.assertIsNone(self.hub.naprava_zetona("b"))
                    self.assertFalse(link_krog.Krog(self.krog.pot).je_clan(self.b))

    def test_stara_oznaka_z_istim_kljucem_je_naprava_sama(self):
        self.clan_b()
        self.krog.dodaj("tv-star", self.k_b, "B", "tv", self.nas, dodano=self.zdaj - 500)
        self.assertTrue(self.krog.zdruzi({"umiki": self.umik("tv-star", self.zdaj, self.k_b)}, preveri_podpise=True))
        self.assertFalse(self.krog.je_clan("tv-star"))
        self.assertTrue(self.krog.je_clan(self.b))

    def test_napadalec_s_sorodnim_id_jem_zrtve(self):
        """Clan sme dodati nov id s kljucem zrtve; z njegovim umikom bi ji vzel dovoljenja."""
        self.clan_b()
        for i in (self.b + "-os", "tv-izmisljen"):
            with self.subTest(i):
                self.krog.zdruzi(self.vnos(i, self.k_b, self.k_a, self.zdaj - 100), preveri_podpise=True)
                self.zavrnjen({"umiki": self.umik(i, self.zdaj, self.k_a)}, True)
                self.zavrnjen({"umikiPrej": self.umik(i, self.zdaj - 150, self.k_a)}, True)

    def test_umaknjen_porok_ne_odstrani_nikogar(self):
        self.clan_b()
        self.krog.umakni(self.porok, self.nas)
        self.zavrnjen({"umiki": self.umik(self.b, time.time() + 1)}, True)

    def test_pravice_veljajo_po_stanju_pred_zdruzevanjem(self):
        """Umik poroka v istem krogu ne razveljavi njegovih umikov, ne glede na vrstni red; vrnjen porok pa pravice ne dobi."""
        for prvi in (True, False):
            with self.subTest(prvi=prvi):
                _pozabi(self.krog, self.b)
                self.krog.dodaj(self.porok, self.k_porok, "Porok", "android", self.nas)
                self.clan_b()
                pari = [self.umik(self.porok, time.time() + 1, self.k_porok), self.umik(self.b, time.time() + 1)]
                umiki = {}
                for u in pari if prvi else reversed(pari):
                    umiki.update(u)
                self.krog.zdruzi({"umiki": umiki}, preveri_podpise=True)
                self.assertFalse(self.krog.je_clan(self.b))
                self.assertFalse(self.krog.je_clan(self.porok))
        for zapis in (self.krog.umiki, self.krog.umiki_prej, self.krog.odstranitve, self.krog.odstranjeno, self.krog.umik_kljuca):
            zapis.pop(self.b, None)
        self.clan_b()
        krog = self.vnos(self.porok, self.k_porok, self.k_a, time.time() + 5)
        krog["umiki"] = self.umik(self.b, time.time() + 5)
        self.krog.zdruzi(krog, preveri_podpise=True)
        self.assertTrue(self.krog.je_clan(self.porok))
        self.assertTrue(self.krog.je_clan(self.b))

    def test_naprava_ki_jo_posiljatelj_steje_za_odstranjeno_ne_postane_nov_clan(self):
        """Krog nosi tudi umaknjene clane. Nova naprava odstranjevalca ne pozna: umika ne sprejme, a tudi clana ne."""
        zdaj = time.time()
        krog = {**self.vnos(self.b, self.k_b, self.k_a, zdaj - 500), "umiki": self.umik(self.b, zdaj - 100, self.k_a)}
        nepodpisan = {**krog, "umiki": self.brez_podpisa(self.b, zdaj - 100, "neznan")}
        for k, sosed in ((krog, True), (krog, False), (nepodpisan, True), (nepodpisan, False)):
            self.krog.zdruzi(k, preveri_podpise=sosed)
            self.assertNotIn(self.b, self.krog.clani)
            self.assertNotIn(self.b, self.krog.umiki)
            self.assertNotIn(self.b, self.krog.umiki_prej)
        # Zavrnjen umik si ga ne zapomni: clan ne more vnaprej zapreti poti novi ali vrnjeni napravi.
        self.krog.zdruzi(self.vnos(self.b, self.k_b, self.k_a, zdaj - 500), preveri_podpise=True)
        self.assertTrue(self.krog.je_clan(self.b))

    def test_clan_ne_prepreci_vrnitve(self):
        self.clan_b()
        self.krog.umakni(self.b, self.nas, self.zdaj - 200)
        self.krog.zdruzi({"umiki": self.umik(self.b, self.zdaj + 50, self.k_a)}, preveri_podpise=True)
        self.assertAlmostEqual(self.krog.umiki[self.b]["umaknjeno"], self.zdaj - 200, delta=0.001)
        self.krog.zdruzi(self.vnos(self.b, self.k_b, self.k_porok, self.zdaj - 100), preveri_podpise=True)
        self.assertTrue(self.krog.je_clan(self.b))

    def test_naprava_z_znanim_preteklim_umikom_ne_podpise_druge(self):
        """Star vnos naprave, za katere umik ze vemo, ne velja niti med zdruzevanjem: z njim bi podpisala novo napravo."""
        zdaj, c = time.time(), self.kljuc("c")
        i = link_krog.id_iz_kljuca(c)
        for skupaj in (False, True):
            with self.subTest(skupaj=skupaj):
                _pozabi(self.krog, self.b)
                krog = {"clani": {**self.vnos(self.b, self.k_b, self.k_a, zdaj - 300)["clani"],
                                  **self.vnos(i, c, self.k_b, zdaj - 50)["clani"]}}
                umik = {"umikiPrej": self.umik(self.b, zdaj - 100)}
                if not skupaj:
                    self.krog.zdruzi(umik, preveri_podpise=True)
                self.krog.zdruzi({**krog, **(umik if skupaj else {})}, preveri_podpise=True)
                self.assertFalse(self.krog.je_clan(self.b))
                self.assertFalse(self.krog.je_clan(i))

    def test_seznanitev_velja_kljub_preteklemu_umiku_ure_ki_prehiteva(self):
        """Umik poznamo samo kot preteklega (vnosa naprave tu ni): seznanitev je javila uspeh, naprava pa je ostala umaknjena."""
        for zamik in (-100, 200, 3600):
            with self.subTest(zamik=zamik):
                _pozabi(self.krog, self.b)
                self.krog.zdruzi({"umikiPrej": self.umik(self.b, time.time() + zamik)}, preveri_podpise=True)
                zeton = self.hub._nov_zeton(self.b, "B", porok=link_hub_streznik.ZASLON)
                self.assertIsNone(self.hub.vpisi_v_krog(zeton, self.k_b, "B", "tv")[1])
                self.assertTrue(self.krog.je_clan(self.b))
                self.assertTrue(link_krog.Krog(self.krog.pot).je_clan(self.b))

    def test_zavrnjen_umik_ne_ustavi_novejsega_vnosa_in_imena(self):
        """Podtaknjen starejsi umik v istem krogu ne sme zadrzati zakonite vrnitve ali novega imena veljavnega clana."""
        self.clan_b()
        ime = {"clani": {self.b: dict(self.krog.json()["clani"][self.b], ime="Kuhinja", imenovano=self.zdaj)}}
        self.krog.zdruzi({**ime, "umiki": self.umik(self.b, self.zdaj + 5, self.k_a)}, preveri_podpise=True)
        self.assertEqual(self.krog.clan(self.b)["ime"], "Kuhinja")
        self.krog.umakni(self.b, self.nas, self.zdaj - 200)
        self.krog.zdruzi({**self.vnos(self.b, self.k_b, self.k_porok, self.zdaj - 100), "umiki": self.umik(self.b, self.zdaj - 150, self.k_a)},
                         preveri_podpise=True)
        self.assertTrue(self.krog.je_clan(self.b))

    def test_nas_umik_velja_tudi_brez_podpisa(self):
        """Sredisce brez svojega id-ja ali berljivega kljuca umika ne podpise; na tem racunalniku mora vseeno veljati."""
        self.clan_b()
        self.assertTrue(self.krog.umakni(self.b, link_hub_streznik.IDENTITETA_HUBA))
        self.assertNotIn("podpis", self.krog.umiki[self.b])

    def test_shranjen_umik_ostane_po_zagonu_in_ob_drugem_programu(self):
        """V datoteki so tudi umiki brez podpisa in umiki naprav, ki polnega dostopa nimajo vec."""
        self.clan_b()
        self.krog.zdruzi({"umiki": self.umik(self.b, self.zdaj)}, preveri_podpise=True)
        self.polni.clear()
        self.krog.umiki[self.b].pop("podpis")
        self.krog.preimenuj(self.a, "Dnevna")
        znova = link_krog.Krog(self.krog.pot)
        self.assertFalse(znova.je_clan(self.b))
        znova.preimenuj(self.a, "Kuhinja")
        self.assertFalse(link_krog.Krog(self.krog.pot).je_clan(self.b))

    def test_odhod_velja_tudi_na_drugih_napravah(self):
        """Naprava odide prek sredisca: podpis umika da sama; brez njega (starejsa razlicica) ga da sredisce."""
        vrata = _streznik_na_zanki(self, self.hub, self.mapa)
        for podpisan in (True, False):
            with self.subTest(podpisan=podpisan):
                _pozabi(self.krog, self.b)
                self.clan_b()
                self.krog.dodaj(self.b + "-os", self.k_b, "B", "tv", self.nas, dodano=self.zdaj - 500)
                sosed = link_krog.Krog(self.krog.pot)
                sosed.pot = None
                telo = {}
                if podpisan:
                    telo["umiki"] = {**self.umik(self.b, self.zdaj, self.k_b), **self.umik(self.b + "-os", self.zdaj, self.k_b),
                                     **self.umik(self.zrtev, self.zdaj, self.k_b), "x": 5,
                                     **self.umik(self.b + "-neznan", self.zdaj, self.k_b)}
                koda, odgovor = _post(vrata, "/cast/devices/leave", telo, "b")
                self.assertEqual((koda, odgovor.get("count")), (200, 2))
                self.assertTrue(self.krog.je_clan(self.zrtev))
                self.assertEqual(set(self.krog.umiki), {self.b, self.b + "-os"})
                if podpisan:
                    self.assertEqual(self.krog.umiki[self.b]["umaknil"], self.b)
                    with mock.patch.object(link_dostop, "je_porok", return_value=False):
                        self.assertTrue(sosed.zdruzi(self.krog.json(), preveri_podpise=True))
                else:
                    self.assertEqual(self.krog.umiki[self.b]["umaknil"], self.nas)
                    self.assertTrue(sosed.zdruzi(self.krog.json(), preveri_podpise=True))
                self.assertFalse(sosed.je_clan(self.b))
                self.assertFalse(sosed.je_clan(self.b + "-os"))

    def test_cas_vpisa_ne_prepreci_odstranitve(self):
        """Clan je z vpisom dalec v prihodnosti naredil napravo, ki je nihce vec ni mogel odstraniti (na meji casa) ali pa
        je njena odstranitev veljala samo na eni napravi (umik je bil starejsi od vpisa)."""
        for cas in (link_krog.NAJVEC_CAS, link_krog.NAJVEC_CAS / 2, time.time() + 600):
            for sosed in (True, False):
                with self.subTest(cas=cas, sosed=sosed):
                    _pozabi(self.krog, self.b)
                    self.clan_b()
                    self.krog.zdruzi(self.vnos(self.b, self.k_b, self.k_a, cas), preveri_podpise=sosed)
                    self.assertTrue(self.krog.je_clan(self.b))
                    self.krog.zdruzi({"umiki": self.umik(self.b, time.time())}, preveri_podpise=sosed)
                    self.assertFalse(self.krog.je_clan(self.b))
        # Ponovno seznanitev po takem umiku naprave s polnim dostopom sosedje se sprejmejo.
        self.krog.zdruzi(self.vnos(self.b, self.k_b, self.k_porok, link_krog.NAJVEC_CAS / 2 + 1), preveri_podpise=True)
        self.assertTrue(self.krog.je_clan(self.b))

    def test_lasten_umik_v_prihodnosti_ne_prepreci_odstranitve(self):
        """Umik samega sebe tik pod mejo casa: po ponovnem povabilu naprave ni bilo mogoce vec odstraniti."""
        for porok in (False, True):
            for polje in ("umiki", "umikiPrej"):
                for sosed in (True, False):
                    with self.subTest(porok=porok, polje=polje, sosed=sosed):
                        self.krog.clani.pop(self.b, None)
                        self.clan_b()
                        (self.polni.add if porok else self.polni.discard)(self.b)
                        for cas in (link_krog.NAJVEC_CAS - 0.001, self.zdaj + 600):
                            self.zavrnjen({polje: self.umik(self.b, cas, self.k_b)}, sosed)

    def druga_naprava(self):
        """Krog druge naprave z istimi clani, izmenjan kot JSON."""
        k = link_krog.Krog()
        k.zdruzi({"clani": self.krog.json()["clani"]}, shrani=False)
        return k

    def test_odstranitev_pride_prek_naprave_ki_pozna_se_drugo(self):
        """Odstranili sta jo dve napravi, prejemnik pa poln dostop priznava samo eni: izvedeti mora za obe odstranitvi."""
        self.clan_b()
        k2 = self.kljuc("porok2")
        porok2 = link_krog.id_iz_kljuca(k2)
        self.krog.dodaj(porok2, k2, "Porok 2", "android", self.nas, dodano=self.zdaj - 900)
        prva, druga = self.umik(self.b, self.zdaj - 200), self.umik(self.b, self.zdaj - 100, k2)
        for prizna in (self.porok, porok2):
            for vrstni_red in ((prva, druga), (druga, prva)):
                for polje in ("umiki", "umikiPrej"):
                    for sosed in (True, False):
                        with self.subTest(prizna=prizna, prej=vrstni_red[0] is prva, polje=polje, sosed=sosed):
                            posrednik, cilj = self.druga_naprava(), self.druga_naprava()
                            self.polni.update((self.porok, porok2))
                            for umik in vrstni_red:
                                posrednik.zdruzi({polje: umik}, preveri_podpise=True)
                            tretji = self.druga_naprava()
                            tretji.zdruzi(json.dumps(posrednik.json()), preveri_podpise=sosed)
                            self.polni -= {self.porok, porok2}
                            self.polni.add(prizna)
                            cilj.zdruzi(json.dumps(tretji.json()), preveri_podpise=sosed)
                            self.assertFalse(cilj.je_clan(self.b))

    def test_zapis_odstranitev_ima_dogovorjeno_obliko_in_prezivi_zagon(self):
        self.clan_b()
        k2 = self.kljuc("porok2")
        porok2 = link_krog.id_iz_kljuca(k2)
        self.krog.dodaj(porok2, k2, "Porok 2", "android", self.nas, dodano=self.zdaj - 900)
        self.polni.add(porok2)
        self.krog.zdruzi({"umiki": self.umik(self.b, self.zdaj - 200)}, preveri_podpise=True)
        self.assertNotIn("odstranitve", self.krog.json(), "ena sama odstranitev: zapis kroga je kot doslej")
        self.krog.zdruzi({"umiki": self.umik(self.b, self.zdaj - 100, k2)}, preveri_podpise=True)
        prva = self.umik(self.b, self.zdaj - 200)[self.b]
        for krog in (self.krog, link_krog.Krog(self.krog.pot)):
            zapis = krog.json()["odstranitve"]
            self.assertEqual({i: {k: v["umaknjeno"] for k, v in po.items()} for i, po in zapis.items()},
                             {self.b: {self.porok: prva["umaknjeno"]}})
            self.assertEqual(set(zapis[self.b][self.porok]), {"umaknjeno", "podpis"})
        # Novejsa odstranitev iste naprave zamenja njeno prejsnjo, starejsa ne.
        for ob, ostane in ((self.zdaj - 150, self.zdaj - 150), (self.zdaj - 300, self.zdaj - 150)):
            self.krog.zdruzi({"umiki": self.umik(self.b, ob)}, preveri_podpise=True)
            self.assertEqual(self.krog.json()["odstranitve"][self.b][self.porok]["umaknjeno"], ostane)

    def test_lastna_odjava_ne_prekrije_odstranitve(self):
        self.clan_b()
        cilj = self.druga_naprava()
        cilj.clani[self.b]["dodano"] = self.zdaj - 500
        self.krog.zdruzi({"umiki": self.umik(self.b, self.zdaj - 100, self.k_b)}, preveri_podpise=True)
        self.assertFalse(_je_odstranjena(self.krog, self.b), "lastna odjava ni odstranitev")
        self.krog.zdruzi({"umikiPrej": self.umik(self.b, self.zdaj - 200)}, preveri_podpise=True)
        self.assertEqual(list(self.krog.json()["odstranitve"][self.b]), [self.porok])
        self.assertEqual(self.krog.json()["umiki"][self.b]["umaknil"], self.b)
        self.krog.zdruzi({"umiki": self.umik(self.b, self.zdaj - 50)}, preveri_podpise=True)
        # Odjava gre naprej: kdor poznejse odstranitve ne priznava, bi sicer napravo se imel za clana.
        self.assertEqual(list(self.krog.json()["odstranitve"][self.b]), [self.b])
        self.assertTrue(_je_odstranjena(self.krog, self.b))

    def test_odjava_starega_id_ja_pride_skupaj_z_vpisom(self):
        """Cigav je id, ki ni iz kljuca, vemo sele po vpisu iz istega kroga: naprava se je odjavila in ne sme ostati clan."""
        for polje in ("umikiPrej", "odstranitve"):
            for sosed in (True, False):
                for umaknil, clan in ((self.k_b, False), (self.k_a, True)):       # tuja odjava ne velja
                    with self.subTest(polje=polje, sosed=sosed, clan=clan):
                        self.krog.clani.pop("tv-star", None)
                        _pozabi(self.krog)
                        self.clan_b()
                        krog = self.vnos("tv-star", self.k_b, self.k_a, self.zdaj - 200)
                        umik = self.umik("tv-star", self.zdaj - 100, umaknil)
                        if polje == "odstranitve":
                            umik = {"tv-star": {umik["tv-star"].pop("umaknil"): umik["tv-star"]}}
                        self.krog.zdruzi({**krog, polje: umik}, preveri_podpise=sosed)
                        self.assertEqual(self.krog.je_clan("tv-star"), clan)

    def test_odjava_prejsnjega_lastnika_starega_id_ja_ne_odjavi_novega(self):
        """Naprava s polnim dostopom da staremu id-ju nov kljuc; odjava prejsnjega kljuca iz istega kroga velja zanj, ne za novega."""
        for polje in ("umikiPrej", "odstranitve"):
            with self.subTest(polje):
                self.krog.clani.pop("tv-star", None)
                self.clan_b()
                self.krog.dodaj("tv-star", self.k_a, "TV", "tv", self.nas, dodano=self.zdaj - 400)
                umik = self.umik("tv-star", self.zdaj - 100, self.k_a)
                if polje == "odstranitve":
                    umik = {"tv-star": {umik["tv-star"].pop("umaknil"): umik["tv-star"]}}
                self.krog.zdruzi({**self.vnos("tv-star", self.k_b, self.k_porok, self.zdaj - 200), polje: umik}, preveri_podpise=True)
                self.assertEqual((self.krog.clan("tv-star") or {}).get("kljuc"), self.k_b)

    def test_odstranitev_starega_id_ja_ki_ga_je_porok_v_istem_krogu_oddal(self):
        """Porokov stari id dobi druga naprava in porok jo odstrani: to ni njegova lastna odjava, zapis gre naprej."""
        self.clan_b()
        self.krog.dodaj("tv-star", self.k_porok, "TV", "tv", self.nas, dodano=self.zdaj - 400)
        self.krog.zdruzi({**self.vnos("tv-star", self.k_b, self.k_porok, self.zdaj - 200),
                          "umikiPrej": self.umik("tv-star", self.zdaj - 100)}, preveri_podpise=True)
        self.assertFalse(self.krog.je_clan("tv-star"))
        self.assertEqual(list(self.krog.odstranitve.get("tv-star", {})), [self.porok])

    def test_lastna_odjava_ni_shranjena_kot_odstranitev(self):
        self.clan_b()
        self.krog.zdruzi({"umiki": self.umik(self.b, self.zdaj - 100, self.k_b)}, preveri_podpise=True)
        self.assertFalse(self.krog.je_clan(self.b))
        self.assertEqual(self.krog.odstranjeno, {})

    def test_nas_umik_se_ne_izgubi_pod_novejsim(self):
        self.clan_b()
        self.assertTrue(self.krog.umakni(self.b, self.nas, self.zdaj - 200))
        self.krog.zdruzi({"umiki": self.umik(self.b, self.zdaj - 100)}, preveri_podpise=True)
        self.assertEqual(list(self.krog.json()["odstranitve"][self.b]), [self.nas])

    def test_odstranitev_brez_pravice_ne_pusti_sledi(self):
        """Polje presojamo kot umikiPrej: podpisnik brez polnega dostopa, ponarejen podpis in pokvarjen zapis ne veljajo."""
        self.clan_b()
        dober = self.umik(self.b, self.zdaj)[self.b]
        dober.pop("umaknil")
        slab = self.umik(self.b, self.zdaj, self.k_a)[self.b]
        slab.pop("umaknil")
        for zapis in ({self.a: slab}, {self.porok: slab}, {self.porok: dict(dober, podpis="")}, {self.porok: dict(dober, umaknjeno="x")},
                      {self.a: dober}, {self.porok: "x"}, {self.porok: None}, "x", None, []):
            for sosed in (True, False):
                with self.subTest(zapis=str(zapis)[:60], sosed=sosed):
                    self.zavrnjen({"odstranitve": {self.b: zapis}}, sosed)
        for polje in ("x", None, []):
            self.zavrnjen({"odstranitve": polje}, True)
        self.krog.zdruzi({"odstranitve": {self.b: {self.porok: dober, self.a: slab}}}, preveri_podpise=True)
        self.assertFalse(self.krog.je_clan(self.b))

    def test_ponoven_vpis_s_starim_zetonom_ne_pomladi_vpisa(self):
        """Naprava, odstranjena drugje (umika tu nismo sprejeli), si s ponovnim vpisom ne sme sama dati novejsega vpisa od umika."""
        for porok in (link_hub_streznik.ZASLON, self.porok):
            with self.subTest(porok=porok):
                _pozabi(self.krog, self.b)
                self.clan_b()
                self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=self.zdaj - 299)
                self.hub._zetoni["z"] = (self.b, "B", self.zdaj - 301, "", porok, self.k_b)
                prej = dict(self.krog.clani[self.b])
                self.assertIsNone(self.hub.vpisi_v_krog("z", self.k_b, "B", "tv")[1])
                self.assertEqual(self.krog.clani[self.b], prej)
                # Svoje novo ime naprava se vedno sporoci, cas in podpis ostaneta.
                self.assertIsNone(self.hub.vpisi_v_krog("z", self.k_b, "Kuhinja", "tv")[1])
                self.assertEqual(self.krog.clani[self.b], dict(prej, ime="Kuhinja"))
                # Drugje odstranjena naprava ostane odstranjena, ko nas krog pride tja.
                drugje = link_krog.Krog()
                drugje.zdruzi(self.krog.json(), shrani=False)
                drugje.zdruzi({"umiki": self.umik(self.b, self.zdaj - 100)}, preveri_podpise=True)
                self.hub.vpisi_v_krog("z", self.k_b, "B", "tv")
                drugje.zdruzi(self.krog.json(), preveri_podpise=True)
                self.assertFalse(drugje.je_clan(self.b))
                # Clana ni mogoce znova seznaniti; ko ga odstranimo tudi tu, ga nova seznanitev vrne povsod.
                self.assertTrue(self.hub._id_ze_v_krogu(self.b))
                self.assertTrue(self.krog.umakni(self.b, self.nas))
                self.assertIsNotNone(self.hub.vpisi_v_krog("z", self.k_b, "B", "tv")[1])
                self.assertFalse(self.hub._id_ze_v_krogu(self.b))
                time.sleep(0.01)
                nov = self.hub._nov_zeton(self.b, "B", porok=porok)
                self.assertIsNone(self.hub.vpisi_v_krog(nov, self.k_b, "B", "tv")[1])
                self.assertGreater(self.krog.clani[self.b]["dodano"], self.zdaj - 100)
                drugje.zdruzi(self.krog.json(), preveri_podpise=True)
                self.assertTrue(drugje.je_clan(self.b))

    def test_seja_ne_pomladi_vpisa(self):
        """Seja nastane ob vsaki prijavi s kljucem: naprava s polnim dostopom bi si z njo sama razveljavila odstranitev."""
        self.clan_b()
        self.polni.add(self.b)
        prej = dict(self.krog.clani[self.b])
        self.assertIsNone(self.hub.vpisi_v_krog(self.seja(self.b), self.k_b, "B", "tv")[1])
        self.assertEqual(self.krog.clani[self.b], prej)

    def test_menjava_platforme_ne_premika_casa(self):
        """Tudi za 2 ms ne: z menjavanjem v zanki bi odstranjena naprava prehitela cas svoje odstranitve."""
        self.clan_b()
        self.hub._zetoni["z"] = (self.b, "B", self.zdaj - 501, "", link_hub_streznik.ZASLON, self.k_b)
        prej = dict(self.krog.clani[self.b])
        for platforma in ("android", "tv", "android"):
            self.assertIsNone(self.hub.vpisi_v_krog("z", self.k_b, "B", platforma)[1])
        self.assertEqual(self.krog.clani[self.b], prej)

    def test_sorodni_zeton_iz_seje_ne_pomladi_vpisa_sorodnika(self):
        """Cas izdaje takega zetona je izpeljan iz seje in je lahko novejsi od vpisa: ne sme steti kot nova seznanitev."""
        self.clan_b()
        self.polni.add(self.b)
        self.krog.dodaj(self.b + "-os", self.k_b, "B", "tv", self.nas, dodano=self.zdaj - 13 * 3600)
        prej = dict(self.krog.clani[self.b + "-os"])
        zeton = self.hub.sorodni_zeton(self.seja(self.b), self.b + "-os", "B")[0]
        self.assertGreater(self.hub._zetoni[zeton][2], prej["dodano"])
        self.assertIsNone(self.hub.vpisi_v_krog(zeton, self.k_b, "B", "tv")[1])
        self.assertEqual(self.krog.clani[self.b + "-os"], prej)

    def test_meja_prihodnosti_je_kot_na_androidu(self):
        for zamik, velja in ((295, True), (303, False)):
            for sosed in (True, False):
                with self.subTest(zamik=zamik, sosed=sosed):
                    _pozabi(self.krog, self.b)
                    self.krog.zdruzi(self.vnos(self.b, self.k_b, self.k_a, time.time() + zamik), preveri_podpise=sosed)
                    self.assertEqual(self.krog.je_clan(self.b), velja)
                    self.krog.clani.pop(self.b, None)
                    self.clan_b()
                    self.krog.zdruzi({"umiki": self.umik(self.b, time.time() + zamik, self.k_b)}, preveri_podpise=sosed)
                    self.assertEqual(self.krog.je_clan(self.b), not velja)

    def test_ponoven_vpis_ne_podpise_casa_ki_ga_je_izbrala_naprava(self):
        """Nepotrjenemu clanu cas lahko spremeni naprava sama; z nasim podpisom je ne bi bilo vec mogoce odstraniti."""
        for cas in (link_krog.NAJVEC_CAS, time.time() + 600, time.time() - 50):
            for sprememba in ({"podpis": ""}, {"platforma": "android"}):
                with self.subTest(cas=cas, sprememba=sprememba):
                    _pozabi(self.krog, self.b)
                    self.clan_b()
                    self.krog.clani[self.b].update(sprememba, dodano=cas)
                    prej = dict(self.krog.clani[self.b])
                    self.hub._zetoni["z"] = (self.b, "B", self.zdaj - 1, "", link_hub_streznik.ZASLON, self.k_b)
                    self.assertIsNone(self.hub.vpisi_v_krog("z", self.k_b, "Kuhinja", "tv")[1])
                    self.assertEqual(self.krog.clani[self.b], dict(prej, ime="Kuhinja"))
                    self.krog.zdruzi({"umiki": self.umik(self.b, time.time())}, preveri_podpise=True)
                    self.assertFalse(self.krog.je_clan(self.b))

    def test_nov_clan_s_starim_id_jem_umaknjen_v_istem_krogu_ne_podpise_druge(self):
        zdaj, c = time.time(), self.kljuc("c")
        i = link_krog.id_iz_kljuca(c)
        podpis = base64.b64encode(link_kripto.podpisi(self.poti[self.k_b], link_krog.podatki_clana(i, c, "tv", zdaj - 50, "tv-star"))).decode()
        krog = {"clani": {**self.vnos("tv-star", self.k_b, self.k_a, zdaj - 300)["clani"],
                          i: {"kljuc": c, "ime": "x", "platforma": "tv", "dodano": zdaj - 50, "dodal": "tv-star", "podpis": podpis}}}
        self.krog.zdruzi({**krog, "umikiPrej": self.umik("tv-star", zdaj - 100)}, preveri_podpise=True)
        self.assertFalse(self.krog.je_clan("tv-star"))
        self.assertFalse(self.krog.je_clan(i))

    def test_lastna_odjava_starega_id_ja_po_zagonu_ni_odstranitev(self):
        self.clan_b()
        self.krog.dodaj("tv-star", self.k_b, "TV", "tv", self.nas, dodano=self.zdaj - 400)
        self.krog.zdruzi({"umiki": self.umik("tv-star", self.zdaj - 200, self.k_b)}, preveri_podpise=True)
        krog = link_krog.Krog(self.krog.pot)
        self.assertFalse(_je_odstranjena(krog, "tv-star"))
        krog.zdruzi({"umiki": self.umik("tv-star", self.zdaj - 100)}, preveri_podpise=True)
        self.assertFalse(krog.je_clan("tv-star"))
        self.assertEqual(list(krog.json()["odstranitve"]["tv-star"]), [self.b])
        self.assertTrue(_je_odstranjena(krog, "tv-star"))

    def test_umik_med_ponovnim_vpisom_velja(self):
        """Umik, ki pride med preverjanjem in zapisom vpisa, starega zetona ne spremeni v novo seznanitev."""
        self.clan_b()
        self.hub._zetoni["z"] = (self.b, "B", self.zdaj - 501, "", link_hub_streznik.ZASLON, self.k_b)
        with mock.patch.object(self.hub, "_vezi_na_kljuc", side_effect=lambda *_: self.krog.umakni(self.b, self.nas)):
            self.assertEqual(self.hub.vpisi_v_krog("z", self.k_b, "B", "tv")[1], "umaknjen")
        self.assertFalse(self.krog.je_clan(self.b))

    def test_umik_kadar_koli_med_vpisom_velja(self):
        """Umik (tudi odjava, ki jo naprava poslje hkrati z vpisom) pride za vsakim klicem, kjer ga zaklep kroga dovoli."""
        zdaj, vrinjenih = time.time(), 0
        klici = [(self.krog, i) for i in ("clan", "clan_za_id", "je_umaknjen", "vpis_po_umiku", "posodobi_ime")]
        klici += [(self.hub, i) for i in ("_zapis_zetona", "_porok_naprave", "_isti_kljuc", "_vezi_na_kljuc")]
        for cas in (link_krog.NAJVEC_CAS, zdaj + 600, zdaj - 500, None):        # None: naprava se ni clan
            for mesto in range(1, 30):
                for kdo, zamik in [(k, z) for k in ((self.k_b, self.k_porok) if cas else (self.k_porok,)) for z in (1, -0.01)]:
                    _pozabi(self.krog, self.b)
                    self.clan_b()
                    self.krog.clani[self.b].update(podpis="", dodano=cas or 0)
                    if cas is None:
                        del self.krog.clani[self.b]
                    self.hub._zetoni["z"] = (self.b, "B", zdaj - 1, "", link_hub_streznik.ZASLON, self.k_b)
                    umik, stevec = {"umiki": self.umik(self.b, time.time() + zamik, kdo)}, [0]

                    def po(pravi):
                        def klic(*a, **k):
                            izid = pravi(*a, **k)
                            if not self.krog._zaklep._is_owned():
                                stevec[0] += 1
                                if stevec[0] == mesto:
                                    self.krog.zdruzi(umik, preveri_podpise=True)
                            return izid
                        return klic
                    with contextlib.ExitStack() as s:
                        for o, i in klici:
                            s.enter_context(mock.patch.object(o, i, side_effect=po(getattr(o, i))))
                        self.hub.vpisi_v_krog("z", self.k_b, "Kuhinja", "tv")
                    if stevec[0] < mesto:
                        continue
                    vrinjenih += 1
                    with self.subTest(cas=cas, mesto=mesto, zamik=zamik, sama=kdo == self.k_b):
                        self.assertFalse(self.krog.je_clan(self.b))
        self.assertGreater(vrinjenih, 40)

    def test_vrnjena_naprava_izgubi_stara_dovoljenja_pred_koncem_vpisa(self):
        """Dovoljenja izpred umika vzame ista nit: ob odgovoru sredisca jih naprava nima vec."""
        self.clan_b()
        self.krog.umakni(self.b, self.nas, self.zdaj)
        time.sleep(0.01)
        self.hub._zetoni["z"] = (self.b, "B", time.time() + 1, "", link_hub_streznik.ZASLON, self.k_b)
        niti = []
        with mock.patch.object(link_dostop, "ob_umiku_iz_kroga",
                               side_effect=lambda jedra, vracajo=None: niti.append((set(vracajo or ()), threading.get_ident()))):
            self.assertIsNone(self.hub.vpisi_v_krog("z", self.k_b, "B", "tv")[1])
        self.assertTrue(self.krog.je_clan(self.b))
        self.assertIn(({self.b}, threading.get_ident()), niti)

    def test_starejsi_umik_odstranjene_naprave_ne_javi_spremembe_vsakic(self):
        self.clan_b()
        krog = self.vnos(self.b, self.k_b, self.k_b, self.zdaj - 100)
        krog.update(umiki=self.umik(self.b, self.zdaj - 130, self.k_porok), umikiPrej=self.umik(self.b, self.zdaj - 90, self.k_porok))
        self.krog.clani[self.b].update(podpis="", dodano=self.zdaj - 100)
        for _ in range(3):
            self.krog.zdruzi(json.dumps(krog), preveri_podpise=True)
        self.assertFalse(self.krog.je_clan(self.b))
        self.assertFalse(self.krog.zdruzi(json.dumps(krog), preveri_podpise=True))

    def test_ponoven_vpis_spremeni_samo_ime_ki_ga_uporabnik_ni_izbral(self):
        self.clan_b()
        self.assertTrue(self.krog.posodobi_ime(self.b, self.k_b, "Kuhinja"))
        self.assertEqual(link_krog.Krog(self.krog.pot).clan(self.b)["ime"], "Kuhinja")
        self.assertFalse(self.krog.posodobi_ime(self.b, self.k_a, "Tuja"))
        self.krog.preimenuj(self.b, "Dnevna")
        self.assertTrue(self.krog.posodobi_ime(self.b, self.k_b, "Kuhinja"))
        self.assertEqual(self.krog.clan(self.b)["ime"], "Dnevna")
        self.krog.umakni(self.b, self.nas)
        self.krog.clani[self.b].pop("imenovano")
        self.assertFalse(self.krog.posodobi_ime(self.b, self.k_b, "Kuhinja"))
        self.assertEqual(self.krog.clani[self.b]["ime"], "Dnevna")

    def test_ime_z_neveljavnim_znakom_ne_ustavi_shranjevanja(self):
        """Samotnega surogata ni mogoce zapisati v UTF-8: poznejsa odstranitev bi po zagonu izginila."""
        poti = {"vpis": lambda ime: self.assertIsNone(self.hub.vpisi_v_krog("z", self.k_b, ime, "tv")[1]),
                "trust.names": lambda ime: self.krog.zdruzi_imena({"clani": {self.b: {"kljuc": self.k_b, "ime": ime, "imenovano": time.time()}}}),
                "uporabnik": lambda ime: self.krog.preimenuj(self.b, ime)}
        for pot, poslji in poti.items():
            with self.subTest(pot):
                _pozabi(self.krog, self.b)
                self.clan_b()
                self.hub._zetoni["z"] = (self.b, "B", self.zdaj - 1, "", link_hub_streznik.ZASLON, self.k_b)
                poslji("Kuh\ud800inja")
                self.assertEqual(self.krog.clan(self.b)["ime"], "Kuhinja")
                self.krog.umakni(self.b, self.nas)
                self.assertFalse(link_krog.Krog(self.krog.pot).je_clan(self.b))

    def test_ime_brez_casa_se_med_napravama_ne_menja(self):
        """Ime, ki ga je naprava sporocila enemu sredisci, nima casa: izmenjava kroga ga ne prenasa, sicer se imeni menjavata."""
        self.clan_b()
        sosed = link_krog.Krog(os.path.join(self.mapa, "sosed.json"))
        sosed.zdruzi(self.krog.json(), lokalno=True)
        self.krog.posodobi_ime(self.b, self.k_b, "Kuhinja")
        for _ in range(3):
            nas, njihov = self.krog.json(), sosed.json()
            self.assertFalse(self.krog.zdruzi(njihov, preveri_podpise=True))
            self.assertFalse(sosed.zdruzi(nas, preveri_podpise=True))
        self.assertEqual(self.krog.clan(self.b)["ime"], "Kuhinja")

    def test_meja_prihodnosti_na_sekundo(self):
        zdaj = time.time()
        with mock.patch.object(link_krog.time, "time", return_value=zdaj):
            for zamik, velja in ((298.9, True), (299.1, False)):
                self.krog.clani.pop(self.b, None)
                self.krog.zdruzi(self.vnos(self.b, self.k_b, self.k_a, zdaj + zamik), preveri_podpise=True)
                self.assertEqual(self.krog.je_clan(self.b), velja)

    def test_odhod_s_casom_dalec_v_prihodnosti_podpise_sredisce(self):
        """Naprava s pokvarjeno uro se po odhodu sicer ne bi mogla vec seznaniti."""
        self.clan_b()
        for cas in (link_krog.NAJVEC_CAS, self.zdaj + 600, "x", None):
            with self.subTest(cas=cas):
                _pozabi(self.krog)
                self.clan_b()
                umik = self.umik(self.b, cas if isinstance(cas, float) else self.zdaj, self.k_b)
                umik[self.b]["umaknjeno"] = cas
                self.assertEqual(self.hub.odidi("b", umik if cas != "x" else {self.b: 5}), [self.b])
                self.assertFalse(self.krog.je_clan(self.b))
                self.assertLess(self.krog.umaknjen_ob(self.b), time.time() + 60)

    def test_odjemalec_ob_odhodu_podpise_samo_svoje(self):
        self.krog.dodaj("pc-star", self.k_nas, "PC", "linux", self.nas, dodano=time.time() + 60)
        poslano = []
        with mock.patch.object(link_hub, "_zahteva", lambda url, telo, **k: (poslano.append(telo), (200, {}))[1]):
            self.assertTrue(link_hub.odidi("wss://192.0.2.71:8990/cast/ws", "z", "f"))
        umiki = poslano[0]["umiki"]
        self.assertEqual(set(umiki), {self.nas, "pc-star"})
        for i, u in umiki.items():
            self.assertGreater(u["umaknjeno"], self.krog.clan(i)["dodano"])
            self.assertTrue(link_krog.preveri_podpis(self.k_nas, link_krog.podatki_umika(i, u["umaknjeno"], u["umaknil"]), u["podpis"]))
        with mock.patch.object(link_krog, "javni_kljuc_b64", side_effect=OSError), \
                mock.patch.object(link_hub, "_zahteva", lambda url, telo, **k: (200, {})):
            self.assertTrue(link_hub.odidi("wss://192.0.2.71:8990/cast/ws", "z", "f"), "brez kljuca odide kot doslej")

    def test_poroka_vprasamo_brez_zaklepa_kroga(self):
        """link_dostop pod svojim zaklepom bere krog: vprasanje pod zaklepom kroga bi se lahko zataknilo."""
        self.clan_b()
        pod = []
        with mock.patch.object(link_dostop, "je_porok", side_effect=lambda _i: pod.append(self.krog._zaklep._is_owned()) or True):
            self.krog.zdruzi({"umiki": self.umik(self.b, self.zdaj)}, preveri_podpise=True)
        self.assertEqual(set(pod), {False})



class OdstranjenoVrneSamoPolnDostop(unittest.TestCase):
    """Lastnik, 27. 12. 2026: odstranjeno napravo vrne samo naprava s polnim dostopom, odjavljeno vsaka. Skupna tabela z
    Androidom (KrogSosedTest: vrneSamoPolnDostop, starVnosNeVrne, poLastniOdjavi, nakljucnaPrimerjava)."""
    setUp, kljuc, seja = SkupnaPravilaKroga.setUp, SkupnaPravilaKroga.kljuc, SkupnaPravilaKroga.seja
    vnos, umik = SkupnaPravilaKroga.vnos, SkupnaPravilaKroga.umik

    def nov(self, *idji, dodal="n-0123456789abcdef"):
        """Drugo sredisce z istimi clani; [idji] so id-ji naprave b."""
        self.t = time.time() - 1000
        k = link_krog.Krog(os.path.join(tempfile.mkdtemp(dir=self.mapa), "krog.json"))
        for i, kljuc in ((self.porok, self.k_porok), (self.a, self.k_a), *((i, self.k_b) for i in idji)):
            k.dodaj(i, kljuc, i, "tv", dodal, dodano=self.t)
        return k

    def odstrani(self, i, cas, kdo=None):
        """Umiki, kot jih podpise Krog.umakni: s starim id-jem gre tudi id iz kljuca."""
        return {"umiki": {**self.umik(i, self.t + cas, kdo), **self.umik(self.b, self.t + cas, kdo)}}

    def vrne(self, kdo, cas, i=None):
        return self.vnos(i or self.b, self.k_b, kdo, self.t + cas)

    def po_poteh(self):
        for sosed in (True, False):
            for polje in ("umiki", "umikiPrej", "odstranitve"):
                with self.subTest(sosed=sosed, polje=polje):
                    def umik(cas, kdo=None, i=None, polje=polje):
                        u = self.umik(i or self.b, self.t + cas, kdo)
                        return {polje: {k: {v.pop("umaknil"): v} for k, v in u.items()} if polje == "odstranitve" else u}
                    yield umik, lambda k, krog, sosed=sosed: k.zdruzi(krog, preveri_podpise=sosed)

    def test_odstranjene_ne_vrne_clan_brez_polnega_dostopa(self):
        for umik, prejmi in self.po_poteh():
            for znan in (True, False):
                k = self.nov(*([self.b] if znan else []))
                prejmi(k, umik(100))
                for i in (self.b, self.b + "-zz"):
                    prejmi(k, self.vrne(self.k_a, 200, i))
                    self.assertFalse(k.je_clan(i))
                    self.assertTrue(k.je_umaknjen(i))
                self.assertIsNone(k.clan_za_id(self.b))
                self.assertTrue(_je_odstranjena(k, self.b))
                prejmi(k, self.vrne(self.k_porok, 300))
                self.assertTrue(k.je_clan(self.b))
                self.assertFalse(_je_odstranjena(k, self.b))

    def test_vrstni_red_ne_odloca(self):
        for umik, prejmi in self.po_poteh():
            k = self.nov(self.b)
            prejmi(k, self.vrne(self.k_a, 200))
            self.assertTrue(k.je_clan(self.b), "dokler odstranitve ne poznamo")
            prejmi(k, umik(100))
            self.assertFalse(k.je_clan(self.b), "vrnitev brez pravice pade, ko odstranitev izvemo")
            prejmi(k, self.vrne(self.k_a, 200))
            self.assertFalse(k.je_clan(self.b))
            k = self.nov(self.b)
            prejmi(k, {**self.vrne(self.k_a, 200), **umik(100)})
            self.assertFalse(k.je_clan(self.b), "v istem krogu")
            k = self.nov(self.b)
            for krog in (self.vrne(self.k_porok, 200), umik(100), umik(100)):
                prejmi(k, krog)
            self.assertTrue(k.je_clan(self.b), "umik izpred vrnitve s pravico")

    def test_podpisan_cas_je_na_androidu_isti(self):
        """Android ga za preverbo zaokrozi iz desetiskega zapisa (HALF_UP), Python iz dvojiskega: pri pol milisekunde se razlikujeta."""
        from decimal import ROUND_HALF_UP, Decimal

        def android(cas):
            return str(Decimal(repr(cas)).quantize(Decimal("0.001"), ROUND_HALF_UP))
        zdaj = float(int(time.time()))
        sporni = [c for c in (zdaj + n / 1000 + 0.0005 for n in range(40)) if android(c) != "%.3f" % c]
        self.assertTrue(sporni)
        for cas in sporni:
            k = self.nov()
            with mock.patch.object(k, "_zadnji_umik", return_value=round(cas - 0.0015, 3)):
                po = k.vpis_po_umiku(self.b, self.k_b)
            self.assertEqual("%.3f" % po, android(po), "seznanitev po umiku")
            self.assertGreaterEqual(po - round(cas - 0.0015, 3), link_krog.ODMEV_S)
            k.dodaj(self.nas, link_krog.javni_kljuc_b64(), "Mi", "linux", self.nas, dodano=self.t)
            k.dodaj("tv-x", self.k_b, "B", "tv", self.nas, dodano=cas)
            self.assertEqual("%.3f" % k.clani["tv-x"]["dodano"], android(k.clani["tv-x"]["dodano"]), "vpis")
            self.assertEqual(link_krog._ms(k.clani["tv-x"]["dodano"]), link_krog._ms(cas), "vrstni red ostane")
            with mock.patch.object(link_krog.time, "time", return_value=cas):
                odhod = k.umiki_odhoda()[self.nas]["umaknjeno"]
            self.assertEqual("%.3f" % odhod, android(odhod), "odhod")
            self.assertTrue(k.umakni("tv-x", self.nas, cas + 1))
            for i in ("tv-x", self.b):
                self.assertEqual("%.3f" % k.umiki[i]["umaknjeno"], android(k.umiki[i]["umaknjeno"]), "umik")

    def test_umik_velja_za_vsa_imena_tudi_pri_starem_nezaokrozenem_casu(self):
        """Ura vpisa prehiteva, cas pa je iz starejse razlicice (ni cel ms): umik enega imena odstrani tudi drugo."""
        for n in range(100):
            k, cas = self.nov(), round(self.t + 3600 + n * 1.237, 3) + (0.0015 if n % 2 else n / 100000)
            with mock.patch.object(link_krog, "_za_podpis", lambda c: c):
                for i in (self.b, "tv-x"):
                    k.dodaj(i, self.k_b, "B", "tv", "n-0123456789abcdef", dodano=cas)
            self.assertTrue(k.umakni(self.b, self.nas))
            self.assertFalse(k.je_clan("tv-x"), cas)

    def test_naknadni_podpis_prevlada_nad_nepodpisanim_izvirnikom(self):
        """Vrstnik vrne isti vnos se brez podpisa: nasega podpisanega ne izrine."""
        for del_ms in (0.2, 0.5, 0.7):
            k = self.nov()
            cas = int(self.t) + del_ms / 1000
            k.dodaj(self.nas, link_krog.javni_kljuc_b64(), "Mi", "linux", self.nas, dodano=self.t)
            k.clani[self.nas].update(dodano=cas, podpis="")
            izvirnik = json.loads(json.dumps(k.json()))
            self.assertEqual(k.podpisi_lastne(), [self.nas])
            self.assertEqual(k.clani[self.nas]["dodano"], cas, "novejsi cas bi preskocil umik")
            k.zdruzi(izvirnik, preveri_podpise=True)
            self.assertTrue(k.clani[self.nas].get("podpis"), del_ms)
            x = self.nov()                      # umik iz starejse razlicice (vpis + 1 ms) velja tudi po naknadnem podpisu
            x.dodaj(self.nas, link_krog.javni_kljuc_b64(), "Mi", "linux", self.nas, dodano=self.t)
            x.clani[self.nas].update(dodano=cas, podpis="")
            x.umiki[self.nas] = {"umaknjeno": cas + 0.001, "umaknil": self.nas, "podpis": ""}
            self.assertFalse(x.je_clan(self.nas))
            x.podpisi_lastne()
            self.assertFalse(x.je_clan(self.nas), del_ms)

    def test_star_ali_nepodpisan_vnos_ne_vrne(self):
        for umik, prejmi in self.po_poteh():
            k = self.nov(self.b)
            prejmi(k, umik(100))
            prejmi(k, self.vrne(self.k_porok, 50, self.b + "-os"))
            self.assertIsNone(k.clan_za_id(self.b))
            prejmi(k, self.vrne(self.k_porok, 150, self.b + "-os"))
            self.assertTrue(k.je_clan(self.b + "-os"))
            k = self.nov(self.b)
            k.clani[self.b]["dodano"] = self.t + 200
            prejmi(k, umik(100))
            self.assertFalse(k.je_clan(self.b), "novejsi cas brez podpisa")

    def test_umik_velja_za_vse_id_je_naprave(self):
        for umik, prejmi in self.po_poteh():
            k = self.nov(self.b, self.b + "-os", "tv-star")
            prejmi(k, umik(100, i=self.b + "-os"))
            for i in (self.b, self.b + "-os", "tv-star"):
                self.assertFalse(k.je_clan(i), i)
                self.assertTrue(k.je_umaknjen(i), i)
                self.assertAlmostEqual(k.umaknjen_ob(i), self.t + 100, places=2)
            self.assertFalse(link_krog.Krog(k.pot).je_clan(self.b), "tudi po zagonu")
            k = self.nov(self.b, "tv-star")
            prejmi(k, umik(100, i="tv-star"))
            self.assertFalse(k.je_clan("tv-star"))
            self.assertTrue(k.je_clan(self.b), "star id je samo ime")

    def test_po_lastni_odjavi_jo_vrne_vsak_clan(self):
        for umik, prejmi in self.po_poteh():
            k = self.nov(self.b)
            prejmi(k, umik(100, self.k_b))
            self.assertFalse(k.je_clan(self.b))
            self.assertFalse(_je_odstranjena(k, self.b))
            prejmi(k, self.vrne(self.k_b, 200))
            self.assertFalse(k.je_clan(self.b), "sama se ne vrne")
            prejmi(k, self.vrne(self.k_a, 200))
            self.assertTrue(k.je_clan(self.b))
            k = self.nov(self.b)
            prejmi(k, self.vrne(self.k_a, 200))
            prejmi(k, umik(100, self.k_b))
            self.assertTrue(k.je_clan(self.b), "v obratnem vrstnem redu")

    def test_odjava_ne_prekrije_odstranitve(self):
        for umik, prejmi in self.po_poteh():
            for prej in (True, False):
                for vmes in (True, False):
                    k = self.nov(self.b)
                    for krog in ([umik(100)] if prej else []) + [umik(150, self.k_b)] + ([self.vrne(self.k_a, 200)] if vmes else []) \
                            + ([] if prej else [umik(100)]) + [self.vrne(self.k_a, 200)]:
                        prejmi(k, krog)
                    self.assertFalse(k.je_clan(self.b), (prej, vmes))
                    k = link_krog.Krog(k.pot)
                    self.assertTrue(_je_odstranjena(k, self.b), (prej, vmes))
                    prejmi(k, self.vrne(self.k_a, 210))
                    self.assertFalse(k.je_clan(self.b), "tudi po ponovnem zagonu")
                    for krog in (self.vrne(self.k_porok, 300), umik(400, self.k_b), self.vrne(self.k_a, 500)):
                        prejmi(k, krog)
                    self.assertTrue(k.je_clan(self.b), "vrnitev s pravico konca odstranitev")

    def test_vrnitev_s_pravico_ki_jo_je_prekrila_odjava(self):
        """Krog po odstranitvi, vrnitvi in odjavi: vrnitve kot clanstva ne vidimo, odstranitev pa je koncana."""
        for umik, prejmi in self.po_poteh():
            k = self.nov(self.b)
            for krog in (umik(100), umik(400, self.k_b), self.vrne(self.k_porok, 300)):
                prejmi(k, krog)
            self.assertFalse(k.je_clan(self.b))
            prejmi(k, self.vrne(self.k_a, 500))
            self.assertTrue(k.je_clan(self.b))

    def test_naprava_svojo_novo_seznanitev_prizna(self):
        for umik, prejmi in self.po_poteh():
            for kdo in (self.k_b, self.k_porok):
                k = self.nov(self.b)
                with mock.patch.object(link_krog, "javni_kljuc_b64", return_value=self.k_b):
                    prejmi(k, umik(100, kdo))
                    prejmi(k, self.vrne(self.k_a, 200))
                self.assertTrue(k.je_clan(self.b))

    def test_nova_naprava_ki_je_odstranjena_se_ne_vpise_sama(self):
        for umik, prejmi in self.po_poteh():
            k = self.nov()
            prejmi(k, {**self.vrne(self.k_b, 200), **umik(100)})
            self.assertFalse(k.je_clan(self.b))
            self.assertTrue(_je_odstranjena(k, self.b))

    def test_odhod_in_pospravljanje_nista_odstranitev(self):
        zdaj = time.time()
        for ime, odide in (("odhod", lambda: self.hub.odidi("b")), ("pospravljanje", lambda: self.krog.pospravi(self.nas, zdaj))):
            with self.subTest(ime):
                _pozabi(self.krog, self.b)
                self.krog.stiki.clear()
                self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=zdaj - 200 * 86400)
                self.hub._zetoni["b"] = (self.b, "B", zdaj - 300, "", "", self.k_b)
                self.krog.zabelezi_stik([self.porok], zdaj)
                self.assertIn(self.b, odide())
                self.assertFalse(self.krog.je_clan(self.b))
                k = link_krog.Krog(shutil.copy(self.krog.pot, os.path.join(self.mapa, "drug.json")))
                for _ in range(2):
                    self.assertFalse(_je_odstranjena(k, self.b))
                    k.zdruzi(self.krog.json(), preveri_podpise=True)      # nas umik se vrne od soseda
                k.zdruzi(self.vnos(self.b, self.k_b, self.k_a, time.time() + 1), preveri_podpise=True)
                self.assertTrue(k.je_clan(self.b))

    def test_odhod_da_umik_vsem_id_jem(self):
        """Starejse razlicice sorodnih id-jev ne povezejo: vsak mora imeti svoj umik."""
        for i in (self.b, self.b + "-os"):
            self.krog.dodaj(i, self.k_b, "B", "tv", self.nas, dodano=time.time() - 500)
        self.hub._zetoni["b"] = (self.b, "B", time.time() - 300, "", "", self.k_b)
        self.assertEqual(self.hub.odidi("b"), sorted((self.b, self.b + "-os")))
        self.assertEqual(set(self.krog.umiki), {self.b, self.b + "-os"})

    def test_nadgradnja_clanov_ne_odstrani(self):
        """Zapis 1.0.149 stanja vrnitev nima: kdor je bil ze vrnjen, ostane, nova odstranitev pa velja."""
        for umik, prejmi in self.po_poteh():
            k = self.nov(self.b)
            prejmi(k, self.vrne(self.k_a, 200))
            self.brez_vrnitev(k.pot)
            k = link_krog.Krog(k.pot)
            prejmi(k, umik(100))
            self.assertTrue(k.je_clan(self.b))
            prejmi(k, umik(250))
            self.assertFalse(k.je_clan(self.b))
            self.brez_vrnitev(k.pot)
            k = link_krog.Krog(k.pot)
            self.assertTrue(_je_odstranjena(k, self.b), "umaknjeno je odstranil podpisnik umika")

    def brez_vrnitev(self, pot):
        with open(pot, encoding="utf-8") as d:
            star = json.load(d)
        self.assertTrue(star.pop("krajevno"))
        os.remove(pot + "-krajevno.json")
        with open(pot, "w", encoding="utf-8") as d:
            json.dump(star, d)

    def test_starejsi_program_stanja_vrnitev_ne_izbrise(self):
        """Program z razlicico 1.0.149, ki se tece, datoteko zapise brez stanja vrnitev."""
        for umik, prejmi in self.po_poteh():
            k = self.nov(self.b)
            prejmi(k, umik(100))
            prejmi(k, umik(150, self.k_b))
            self.brez_vrnitev(k.pot)
            k.preimenuj(self.a, "Novo ime")
            for krog in (k, link_krog.Krog(k.pot)):
                self.assertTrue(_je_odstranjena(krog, self.b))

    def test_stanje_vrnitev_ne_gre_drugim(self):
        k = self.nov(self.b)
        k.zdruzi({"umiki": self.umik(self.b, self.t + 100)}, preveri_podpise=True)
        self.assertLessEqual(set(k.json()), {"v", "clani", "umiki", "umikiPrej", "odstranitve"})

    def test_drug_program_izve_za_vrnitev(self):
        """Browser in Control delita datoteko: vrnitev, ki jo je sprejel eden, velja tudi pri drugem."""
        k = self.nov(self.b)
        drugi = link_krog.Krog(k.pot)
        k.zdruzi(self.vrne(self.k_porok, 200), preveri_podpise=True)
        k.zdruzi({"umiki": self.umik(self.b, self.t + 100)}, preveri_podpise=True)
        self.assertTrue(k.je_clan(self.b))
        drugi.preimenuj(self.a, "Novo ime")
        self.assertEqual(drugi.vrnjeno, k.vrnjeno)
        self.assertTrue(drugi.je_clan(self.b))

    def test_dokaz_o_vrnitvi_ostane(self):
        """Naprava, ki odstranitve ne pozna, vnosa s pravico ne zamenja z vnosom navadnega clana."""
        k, tretja = self.nov(self.b), self.nov(self.b)
        tretja.zdruzi({"umiki": self.umik(self.b, self.t + 100)}, preveri_podpise=True)
        for krog in (self.vrne(self.k_porok, 200), self.vrne(self.k_a, 300)):
            k.zdruzi(krog, preveri_podpise=True)
        self.assertGreaterEqual(k.zadnji_stik(self.b), self.t + 300, "za pospravljanje je naprava dejavna")
        tretja.zdruzi(k.json(), preveri_podpise=True)
        self.assertTrue(k.je_clan(self.b) and tretja.je_clan(self.b))

    def test_kljuc_odstranjene_naprave_ostane_po_zagonu(self):
        """Znizan cas ne ustreza vec podpisu; brez vnosa bi pozabili, cigav je star id."""
        k = self.nov("tv-star")
        k.zdruzi(self.vrne(self.k_a, 200, "tv-star"), preveri_podpise=True)
        k.zdruzi({"umiki": self.umik("tv-star", self.t + 100)}, preveri_podpise=True)
        self.assertFalse(k.je_clan("tv-star"))
        self.assertEqual(link_krog.Krog(k.pot).clani["tv-star"]["kljuc"], self.k_b)

    def test_zagon_ne_izgubi_clana_podpisnika_z_zamenjanim_kljucem(self):
        """Podpis je bil preverjen ob prejemu; po zamenjavi kljuca starega id-ja (ali v drugem vrstnem redu) ne ustreza vec."""
        for podpisnik in ("a-star", "z-star"):          # v datoteki pred njim in za njim
            k = self.nov()
            k.clani[self.b] = dict(self.vrne(self.k_a, 200)["clani"][self.b], id=self.b, dodal=podpisnik)
            k.clani[podpisnik] = dict(k.clani[self.a], id=podpisnik)
            k._shrani()
            znova = link_krog.Krog(k.pot)
            self.assertTrue(znova.je_clan(self.b), podpisnik)
            self.assertFalse(znova._potrjen(znova.clani[self.b]), "neustrezen podpis ni potrditev")

    def test_prvi_zagon_obdrzi_vrnjeno_napravo(self):
        """Datoteka brez krajevnega stanja: clani veljajo, tudi ce jih je po umiku vrnil navaden clan."""
        k = self.nov()
        k.zdruzi(self.vrne(self.k_a, 200), preveri_podpise=True)
        zapis = {**k.json(), "umikiPrej": self.umik(self.b, self.t + 100)}
        self.brez_vrnitev(k.pot)
        with open(k.pot, "w", encoding="utf-8") as d:
            json.dump(zapis, d)
        for _ in range(2):
            k = link_krog.Krog(k.pot)
            self.assertTrue(k.je_clan(self.b))
            k.preimenuj(self.a, "Ime %f" % time.time())

    def test_odjava_starega_id_ja_v_istem_krogu_ni_odstranitev(self):
        """Lastnika starega id-ja pove sele vnos iz istega kroga (primerjava z Androidom, seme 31)."""
        for podpisnik, odstranjena in ((self.k_a, False), (self.k_porok, True)):
            k = self.nov()
            t = self.t
            u = self.umik("pc-star", t + 100, podpisnik)["pc-star"]
            krog = {"clani": self.vnos("pc-star", self.k_a, self.k_porok, t + 50)["clani"],
                    "odstranitve": {"pc-star": {u["umaknil"]: {p: u[p] for p in ("umaknjeno", "podpis")}}}}
            self.polni.add(self.a)
            k.zdruzi(krog, preveri_podpise=True)
            self.polni.discard(self.a)
            self.assertFalse(k.je_clan("pc-star"))
            self.assertEqual(_je_odstranjena(k, "pc-star"), odstranjena)

    def test_vnos_starejsi_od_umika_starega_id_ja_ne_vrne(self):
        k = self.nov()
        k.dodaj("tv-star", self.k_b, "B", "tv", "n-0123456789abcdef", dodano=self.t)
        k.zdruzi({"umiki": self.umik("tv-star", self.t + 200)}, preveri_podpise=True)
        k.zdruzi(self.vrne(self.k_porok, 150), preveri_podpise=True)
        self.assertFalse(k.je_clan(self.b))
        k.zdruzi(self.vrne(self.k_porok, 250), preveri_podpise=True)
        self.assertTrue(k.je_clan(self.b))

    def test_priznana_vrnitev_ostane_tudi_brez_poroka(self):
        k = self.nov(self.b)
        k.zdruzi({"umiki": self.umik(self.b, self.t + 100, self.k_b)}, preveri_podpise=True)
        k.zdruzi(self.vrne(self.k_porok, 200), preveri_podpise=True)
        k.clani.pop(self.porok)
        k.dodaj(self.nas, self.k_nas, "R", "linux", "n-0123456789abcdef", dodano=self.t)
        nas = {"umaknjeno": self.t + 150, "umaknil": self.nas,
               "podpis": link_krog.podpisi(link_krog.podatki_umika(self.b, self.t + 150, self.nas))}
        k.zdruzi({"umiki": {self.b: nas}}, preveri_podpise=True)
        self.assertTrue(k.je_clan(self.b))
        self.assertIn(self.nas, k.odstranitve[self.b], "umik je bil sprejet")

    def test_star_id_odstranjen_preden_poznamo_kljuc(self):
        k = self.nov()
        k.zdruzi({"umiki": self.umik("tv-star", self.t + 100)}, preveri_podpise=True)
        k.zdruzi(self.vrne(self.k_a, 200, "tv-star"), preveri_podpise=True)
        self.assertFalse(k.je_clan("tv-star"))
        k.zdruzi(self.vrne(self.k_porok, 300, "tv-star"), preveri_podpise=True)
        self.assertTrue(k.je_clan("tv-star"))

    def test_umik_zniza_samo_id_je_ki_jih_zadeva(self):
        for umaknjen, ostaneta in ((self.b, False), ("tv-star", True)):
            k = self.nov()
            for i, cas in ((self.b, 200), (self.b + "-os", 200), ("tv-star", 50)):
                k.dodaj(i, self.k_b, "B", "tv", "n-0123456789abcdef", dodano=self.t + cas)
            k.zdruzi({"umiki": self.umik(umaknjen, self.t + 100)}, preveri_podpise=True)
            self.assertEqual([k.je_clan(i) for i in (self.b, self.b + "-os", "tv-star")], [ostaneta, ostaneta, False])
            self.assertEqual(k.clani[self.b]["dodano"] == self.t + 200, ostaneta)

    def test_stanje_vrnitev_se_samo_poveca_in_shrani(self):
        k = self.nov(self.b)
        self.brez_vrnitev(k.pot)
        k = link_krog.Krog(k.pot)
        k.zdruzi(k.json(), preveri_podpise=True)            # krog se ne spremeni, stanje prvega zagona pa se zapise
        with open(k.pot, encoding="utf-8") as d:
            self.assertEqual(json.load(d)["krajevno"]["vrnjeno"][self.b], self.t)
        drug = link_krog.Krog(k.pot)
        for program, cas in ((k, 200), (drug, 300)):
            program.zdruzi({"umiki": self.umik(self.b, self.t + 100)}, preveri_podpise=True)
            program.zdruzi(self.vrne(self.k_porok, cas), preveri_podpise=True)
        self.assertEqual(link_krog.Krog(k.pot).vrnjeno[self.b], self.t + 300)
        k._povecaj(k.vrnjeno, self.b, self.t + 400)
        k._preberi()
        self.assertEqual(k.vrnjeno[self.b], self.t + 400)

    def med_presojo(self, k):
        """Drug program je datoteko zapisal, ko je [k] prejet krog ze presojal: novo stanje vidi sele pred zapisom."""
        prava, klici = k._osvezi, iter([lambda: None, lambda: None])        # zaklepa datoteke ni dobil
        return mock.patch.object(k, "_osvezi", side_effect=lambda: next(klici, prava)())

    def test_odstranitev_starega_id_ja_umakne_tudi_kljuc(self):
        """Kar podpise ta naprava ob odstranitvi »tv-x«, ustavi vrnitev pod vsakim id-jem v vsakem vrstnem redu in kanalu."""
        for sosed in (True, False):
            for red in itertools.permutations(("tuj", "umik", "porok", "vrnitev")):
                nas = self.nov("tv-x")
                self.assertTrue(nas.umakni("tv-x", self.nas, self.t + 100))
                umiki = nas.json()["umiki"]
                self.assertEqual(set(umiki), {"tv-x", self.b})
                self.assertEqual(len({(u["umaknjeno"], u["umaknil"]) for u in umiki.values()}), 1)
                k = self.nov()
                k.dodaj(self.nas, self.k_nas, "Nas", "linux", self.nas, dodano=self.t)
                krogi = {"tuj": self.vnos("tv-x", self.k_a, self.k_a, self.t + 80), "umik": {"umiki": umiki},
                         "porok": self.vnos("tv-x", self.k_b, self.k_porok, self.t + 70), "vrnitev": self.vrne(self.k_a, 200)}
                for ime in red:
                    k.zdruzi(krogi[ime], preveri_podpise=sosed)
                for q in (k, link_krog.Krog(k.pot)):
                    self.assertIsNone(q.clan_za_id(self.b), red)
                    self.assertTrue(q.je_clan(self.a))

    def test_umik_enega_od_id_jev_naprave_ne_odstrani(self):
        k = self.nov("tv-x", self.b)
        self.assertTrue(k.umakni("tv-x", self.nas, self.t + 100))
        self.assertEqual(set(k.json()["umiki"]), {"tv-x"})
        self.assertTrue(k.je_clan(self.b))
        self.assertTrue(k.umakni(self.b, self.nas, self.t + 110))
        k = self.nov("tv-x")
        self.assertTrue(k.umakni("tv-x", self.nas, self.t + 100, odjava=True))
        self.assertFalse(k.odstranjeno, "odjava ni odstranitev, tudi pod id-jem iz kljuca")

    def test_clan_ne_izrine_z_laznim_starim_id(self):
        """Navaden clan nekoc odstranjen »tv-x« pripise veljavnemu clanu: ta ostane, po odjavi pa ga
        vrne poln dostop (skupno pravilo z Androidom: odstranitev starejse razlicice je huje obiti)."""
        for cas in (50, 200):
            for stari in (False, True):
                with self.subTest(cas=cas, stari=stari):
                    k = self.nov()
                    umik = {"umiki": self.umik("tv-x", self.t + 100)}
                    k.zdruzi(self.vrne(self.k_a, cas), preveri_podpise=True)
                    for krog in (umik, self.vrne(self.k_a, 60, "tv-x"), umik):
                        k.zdruzi(krog, preveri_podpise=True)
                    self.assertTrue(k.je_clan(self.b))
                    if stari:
                        with open(k.pot, encoding="utf-8") as d:
                            zapis = json.load(d)
                        for polje in ("krajevno", "umikiPrej", "odstranitve"):
                            zapis.pop(polje, None)
                        with open(k.pot, "w", encoding="utf-8") as d:
                            json.dump(zapis, d)
                    zagnan = link_krog.Krog(k.pot)
                    k.preimenuj(self.a, "Novo ime")
                    for q in (k, zagnan, link_krog.Krog(k.pot)):
                        self.assertTrue(q.je_clan(self.b))
                    k.zdruzi({"umiki": self.umik(self.b, self.t + 300, self.k_b)}, preveri_podpise=True)
                    k.zdruzi(self.vrne(self.k_a, 350), preveri_podpise=True)
                    self.assertFalse(k.je_clan(self.b))
                    k.zdruzi(self.vrne(self.k_porok, 360), preveri_podpise=True)
                    self.assertTrue(k.je_clan(self.b))
                    k.zdruzi({"umiki": self.umik(self.b, self.t + 400, self.k_b)}, preveri_podpise=True)
                    k.zdruzi(self.vrne(self.k_a, 450), preveri_podpise=True)
                    self.assertTrue(k.je_clan(self.b), "vrnitev s polnim dostopom konca tudi odstranitev imena")

    def test_odstranitev_starejse_razlicice_velja_ko_je_ime_povezano(self):
        """Starejsa razlicica podpise samo umik imena; ko krog ve, cigavo je, navaden clan naprave ne vrne pod id-jem iz kljuca."""
        for umik, prejmi in self.po_poteh():
            for znan in (True, False):
                k = self.nov(*(["tv-x"] if znan else []))
                prejmi(k, umik(100, i="tv-x"))
                if not znan:
                    prejmi(k, self.vrne(self.k_a, 50, "tv-x"))
                for i in (self.b, self.b + "-os"):
                    prejmi(k, self.vrne(self.k_a, 200, i))
                for q in (k, link_krog.Krog(k.pot)):
                    self.assertIsNone(q.clan_za_id(self.b))
                prejmi(k, self.vrne(self.k_porok, 300))
                self.assertTrue(k.je_clan(self.b))

    def test_dokaz_gre_naprej_tudi_za_odstranitev_imena(self):
        k = self.nov("tv-x")
        for krog in ({"umiki": self.umik("tv-x", self.t + 100)}, self.vrne(self.k_porok, 200),
                     {"umiki": self.umik(self.b, self.t + 300, self.k_b)}, self.vrne(self.k_a, 400)):
            k.zdruzi(krog, preveri_podpise=True)
        self.assertIn(self.b, k.json()["vrnitve"])

    def test_prvi_zagon_s_to_razlicico_obdrzi_clana_s_starim_id(self):
        """Naprava, vrnjena se po starih pravilih: odstranitev, za katero izvemo pozneje, je ne izloci."""
        for i in ("tv-x", self.b):
            k = self.nov()
            zapis = {"v": 1, "clani": {**k.json()["clani"], **self.vrne(self.k_a, 200, i)["clani"]}, "umiki": {}}
            os.remove(k._pot_krajevnega())
            with open(k.pot, "w", encoding="utf-8") as d:
                json.dump(zapis, d)
            k = link_krog.Krog(k.pot)
            k.zdruzi({"umiki": self.umik(i, self.t + 100)}, preveri_podpise=True)
            for q in (k, link_krog.Krog(k.pot)):
                self.assertTrue(q.je_clan(i))

    def test_ime_z_nasim_kljucem_ne_konca_odstranitve(self):
        """Navaden clan odstranjeno ime pripise nam: nasega vnosa ne zavrnemo, imena druge naprave pa s tem ne sprosti."""
        nas = link_krog.javni_kljuc_b64()
        for umik, prejmi in self.po_poteh():
            k = self.nov("tv-x")
            for krog in (umik(100, i="tv-x"), self.vnos("tv-x", nas, self.k_a, self.t + 150), self.vrne(self.k_a, 200, "tv-x")):
                prejmi(k, krog)
            for q in (k, link_krog.Krog(k.pot)):
                self.assertFalse(q.je_clan("tv-x"))

    def prekrita_vrnitev(self, i, od=100):
        """Odstranil in vrnil porok, nato lastna odjava in vrnitev navadnega clana: dokaza v `clani` ni vec."""
        k = self.nov()
        for krog in ({"umiki": self.umik(i, self.t + od)}, self.vrne(self.k_porok, 200, i),
                     {"umiki": self.umik(i, self.t + 300, self.k_b)}, self.vrne(self.k_a, 400, i)):
            k.zdruzi(krog, preveri_podpise=True)
        self.assertTrue(k.je_clan(i))
        return k

    def test_dokaz_o_vrnitvi_gre_s_krogom_naprej(self):
        for i in (self.b, self.b + "-os", "tv-x"):
            for sosed in (True, False):
                with self.subTest(i=i, sosed=sosed):
                    k = self.prekrita_vrnitev(i)
                    for _korak in range(3):                       # tudi po zagonu in prek naprave, ki ga je dobila od druge
                        krog = json.loads(json.dumps(link_krog.Krog(k.pot).json()))
                        self.assertEqual(set(krog["vrnitve"][i]), {self.porok})
                        self.assertEqual(set(krog["vrnitve"][i][self.porok]), {"kljuc", "platforma", "dodano", "podpis"})
                        k = self.nov()
                        self.assertTrue(k.zdruzi(krog, preveri_podpise=sosed))
                        self.assertTrue(k.je_clan(i))
                        self.assertFalse(k.zdruzi(krog, preveri_podpise=sosed), "isti krog ni sprememba")

    def test_dokaz_o_vrnitvi_ne_konca_poznejse_odstranitve(self):
        for i in (self.b, "tv-x"):
            krog = self.prekrita_vrnitev(i).json()
            for zadnji in (True, False):
                k = self.nov()
                krogi = [{"umiki": self.umik(i, self.t + 250)}, krog]
                for x in krogi if zadnji else krogi[::-1]:
                    k.zdruzi(x, preveri_podpise=True)
                k.zdruzi(self.vrne(self.k_a, 420, i), preveri_podpise=True)
                self.assertFalse(k.je_clan(i))
                k.zdruzi({"umiki": self.umik(i, self.t + 500)}, preveri_podpise=True)
                k.zdruzi(self.vrne(self.k_a, 600, i), preveri_podpise=True)
                self.assertFalse(k.je_clan(i))

    def test_ponarejen_dokaz_o_vrnitvi_ne_velja(self):
        def vrnitev(kdo, i, cas, **drugo):
            c = self.vrne(kdo, cas, i)["clani"][i]
            return {"vrnitve": {i: {c["dodal"]: {**{p: c[p] for p in ("kljuc", "platforma", "dodano", "podpis")}, **drugo}}}}
        self.nov()
        prihodnost = time.time() + 10 * 86400 - self.t
        for ime, krog in (("navaden clan", vrnitev(self.k_a, self.b, 200)), ("naprava sama", vrnitev(self.k_b, self.b, 200)),
                          ("drug cas", vrnitev(self.k_porok, self.b, 90, dodano=self.t + 200)), ("prihodnost", vrnitev(self.k_porok, self.b, prihodnost)),
                          ("tuj kljuc", vrnitev(self.k_porok, self.b, 200, kljuc=self.k_a)), ("brez podpisa", vrnitev(self.k_porok, self.b, 200, podpis="")),
                          ("id drugega kljuca", {"vrnitve": {self.b: {self.porok: self.vnos(self.b, self.k_a, self.k_porok, self.t + 200)["clani"][self.b]}}}),
                          ("smeti", {"vrnitve": {self.b: {self.porok: 5}, "x": [], 3: None}}), ("smeti", {"vrnitve": 7})):
            with self.subTest(ime=ime):
                k = self.nov()
                k.zdruzi({"umiki": self.umik(self.b, self.t + 100)}, preveri_podpise=True)
                k.zdruzi(krog, preveri_podpise=True)
                k.zdruzi(self.vrne(self.k_a, 300), preveri_podpise=True)
                self.assertFalse(k.je_clan(self.b))
        k = self.nov()
        k.zdruzi({"umiki": self.umik(self.b, self.t + 100)}, preveri_podpise=True)
        self.assertTrue(k.zdruzi(vrnitev(self.k_porok, self.b, 200), preveri_podpise=True), "sosedje ga morajo dobiti")
        self.assertFalse(k.zdruzi(vrnitev(self.k_porok, self.b, 200), preveri_podpise=True))
        self.assertFalse(k.je_clan(self.b), "dokaz sam ne naredi clana")
        k.zdruzi(self.vrne(self.k_a, 300), preveri_podpise=True)
        self.assertTrue(k.je_clan(self.b))

    def test_dokaz_o_vrnitvi_prezivi_odhod_podpisnika_in_starejso_razlicico(self):
        k = self.prekrita_vrnitev(self.b)
        with open(k.pot, encoding="utf-8") as d:
            zapis = json.load(d)
        zapis.pop("vrnitve")
        with open(k.pot, "w", encoding="utf-8") as d:
            json.dump(zapis, d)
        k = link_krog.Krog(k.pot)
        self.assertIn(self.b, k.json()["vrnitve"], "1.0.149 polje zavrze, stranska datoteka ga ima")
        k.zdruzi({"umiki": self.umik(self.porok, self.t + 450)}, preveri_podpise=True)
        self.assertTrue(k.je_clan(self.b))

    def test_dokaz_ostane_tudi_ce_podpisnik_poln_dostop_dobi_pozneje(self):
        for ob_odjavi in (True, False):                    # poln dostop ima samo ob odjavi ali samo ob vnosu, ki dokaz prekrije
            self.polni.discard(self.porok)
            k = self.nov()
            k.zdruzi(self.vrne(self.k_porok, 200), preveri_podpise=True)
            for krog, polni in (({"umiki": self.umik(self.b, self.t + 300, self.k_b)}, ob_odjavi), (self.vrne(self.k_a, 400), not ob_odjavi),
                                ({"umiki": self.umik(self.b, self.t + 100)}, True)):
                (self.polni.add if polni else self.polni.discard)(self.porok)
                k.zdruzi(krog, preveri_podpise=True)
            self.assertTrue(k.je_clan(self.b), ob_odjavi)
            self.assertIn(self.b, k.json()["vrnitve"])

    def test_nadgradnja_pusti_podpis_starejsega_sorodnega_clana(self):
        """Krog 1.0.149: en id naprave je odstranjen, drug ostane clan. Cas in podpis njegovega vnosa morata ostati."""
        drugi = self.b + "-os"
        k = self.nov()
        zapis = {"v": 1, "clani": {**k.json()["clani"], **self.vrne(self.k_a, 1, drugi)["clani"], **self.vrne(self.k_a, 1)["clani"]},
                 "umiki": self.umik(self.b, self.t + 50, self.k_a)}
        os.remove(k._pot_krajevnega())
        with open(k.pot, "w", encoding="utf-8") as d:
            json.dump(zapis, d)
        k = link_krog.Krog(k.pot)
        vnos = k.json()["clani"][drugi]
        self.assertEqual(vnos["dodano"], zapis["clani"][drugi]["dodano"])
        self.assertTrue(k.je_clan(drugi))
        self.assertTrue(k._potrjen(k.clan(drugi)))
        sosed = self.nov()
        sosed.zdruzi({"clani": {drugi: vnos}}, preveri_podpise=True)
        self.assertTrue(sosed.je_clan(drugi))
        with mock.patch.object(link_krog, "_ob_spremembi") as sprememba:
            os.utime(k.pot)
            k._osvezi()
        sprememba.assert_not_called()

    def test_datoteko_zaklene_pred_krogom(self):
        """Obraten vrstni red bi ob zasedeni datoteki ustavil vse, ki krog samo berejo."""
        from core import shramba_json
        nas = link_krog.javni_kljuc_b64()
        nas_id = link_krog.id_iz_kljuca(nas)
        k = self.nov(self.b)
        k.dodaj(nas_id, nas, "Mi", "linux", nas_id, dodano=self.t)
        k.clani[nas_id].pop("podpis", None)
        pravi, drzi_krog = shramba_json.zaklep, []

        def zaklep(*a, **kw):
            drzi_krog.append(k._zaklep._is_owned())
            return pravi(*a, **kw)
        imena = {"clani": {self.a: {"kljuc": self.k_a, "ime": "Drugo", "imenovano": time.time()}}}
        with mock.patch.object(shramba_json, "zaklep", zaklep):
            for ime, klic in (("posodobi", lambda: k.posodobi_ime(self.b, self.k_b, "Novo")), ("preimenuj", lambda: k.preimenuj(self.b, "Moje")),
                              ("zdruzi_imena", lambda: k.zdruzi_imena(imena)), ("podpisi", k.podpisi_lastne)):
                with self.subTest(ime=ime):
                    drzi_krog.clear()
                    self.assertTrue(klic())
                    self.assertEqual(drzi_krog, [False])

    def test_odjava_med_cakanjem_na_datoteko(self):
        """pozabi_krog lahko krogu vzame pot, preden ta zaklene datoteko: brez izjeme in brez zapisa nazaj."""
        class Krog(link_krog.Krog):
            odjavi = False

            @property
            def pot(self):
                pot = self._pot
                if self.odjavi:
                    self._pot = None
                return pot

            @pot.setter
            def pot(self, pot):
                self._pot = pot
        self.nov(self.b)
        for ime in ("preimenuj", "zdruzi"):
            with self.subTest(ime=ime):
                k = Krog(self.nov(self.b).pot)
                pot = k.pot
                with open(pot, encoding="utf-8") as d:
                    prej = d.read()
                k.odjavi = True
                if ime == "preimenuj":
                    k.preimenuj(self.b, "Moje")
                else:
                    k.zdruzi({"umiki": self.umik(self.b, self.t + 100)}, preveri_podpise=True)
                with open(pot, encoding="utf-8") as d:
                    self.assertEqual(d.read(), prej)

    def test_po_odjavi_drug_program_kroga_ne_zapise_nazaj(self):
        """Odjavljena naprava prejsnjih naprav ne pozna vec, tudi ce ima drug program krog se v pomnilniku."""
        for ime, klic in (("preimenuj", lambda k: k.preimenuj(self.a, "Moje")), ("umik", lambda k: k.umakni(self.a, self.nas)),
                          ("branje", lambda k: k._osvezi()), ("stik", lambda k: k.zabelezi_stik([self.a])),
                          ("med zapisom", lambda k: k._shrani())):
            with self.subTest(ime=ime):
                self.krog = link_krog.krog()
                self.krog.dodaj(self.a, self.k_a, "A", "tv", self.nas)
                drug = link_krog.Krog(self.krog.pot)
                drug.zabelezi_stik([self.a])
                self.assertTrue(drug.je_clan(self.a))
                link_krog.pozabi_krog()
                drug._stiki_zapisani = 0.0
                klic(drug)
                self.assertFalse(os.path.exists(drug.pot))
                self.assertFalse(os.path.exists(drug._pot_stikov()))
                self.assertEqual((drug.json()["clani"], drug.json()["umiki"]), ({}, {}))
                self.assertFalse(drug.zadnji_stik(self.a))
                drug.dodaj(self.b, self.k_b, "B", "tv", self.nas)      # nov krog: brez prejsnjih naprav
                self.assertEqual(set(link_krog.Krog(drug.pot).json()["clani"]), {self.b})
                link_krog.pozabi_krog()

    def test_odjava_pocaka_na_zapis_drugega_programa(self):
        """Odjava sredi zapisa (po branju stanja, pred zapisom datotek): datoteki po njej ne smeta ostati."""
        self.krog = link_krog.krog()
        self.krog.dodaj(self.a, self.k_a, "A", "tv", self.nas)
        drug, niti = link_krog.Krog(self.krog.pot), []
        krajevna = drug._pot_krajevnega

        def med_zapisom():
            if not niti:
                niti.append(threading.Thread(target=link_krog.pozabi_krog, daemon=True))
                niti[0].start()
                niti[0].join(0.2)
            return krajevna()
        with mock.patch.object(drug, "_pot_krajevnega", med_zapisom):
            drug.preimenuj(self.a, "Moje")
        self.assertTrue(niti)
        niti[0].join(10)
        self.assertFalse(niti[0].is_alive())
        self.assertEqual([p for p in (drug.pot, krajevna()) if os.path.exists(p)], [])

    def _med_odjavo(self, drug, metoda, klic, rok=0.2):
        """Med `klic` drugega programa, tik pred `metoda`, se zacne odjava; vrne poti, ki po njej ostanejo."""
        prava, niti = getattr(drug, metoda), []

        def vmes(*a, **k):
            izid = prava(*a, **k)
            if not niti:
                niti.append(threading.Thread(target=link_krog.pozabi_krog, daemon=True))
                niti[0].start()
                niti[0].join(rok)
            return izid
        with mock.patch.object(drug, metoda, vmes):
            klic(drug)
        self.assertTrue(niti)
        niti[0].join(10)
        self.assertFalse(niti[0].is_alive())
        return [p for p in (drug.pot, drug._pot_krajevnega(), drug._pot_stikov()) if os.path.exists(p)]

    def _drug_program(self):
        self.krog = link_krog.krog()
        self.krog.dodaj(self.a, self.k_a, "A", "tv", self.nas)
        return link_krog.Krog(self.krog.pot)

    def test_odjava_med_zapisom_stikov(self):
        self.assertEqual(self._med_odjavo(self._drug_program(), "_osvezi", lambda k: k.zabelezi_stik([self.a])), [])
        from core import shramba_json
        drug = self._drug_program()
        with mock.patch.object(shramba_json, "zaklep", lambda *_a, **_k: contextlib.nullcontext(False)):
            drug.zabelezi_stik([self.a])                           # zaseden zaklep: na disk sele ob naslednjem stiku
        self.assertFalse(os.path.exists(drug._pot_stikov()))
        drug.zabelezi_stik([self.a])
        self.assertTrue(os.path.exists(drug._pot_stikov()))

    def test_odjava_ki_zaklepa_stikov_ne_docaka(self):
        """Zapis stikov drzi zaklep dlje, kot odjava caka: id-ji prejsnjih naprav ne ostanejo na disku."""
        from core import shramba_json
        drug = self._drug_program()
        prava, odjave = shramba_json.atomsko_odpri, []

        @contextlib.contextmanager
        def zapis(pot, *a, **k):
            with prava(pot, *a, **k) as d:
                if pot == drug._pot_stikov() and not odjave:
                    odjave.append(1)
                    link_krog.pozabi_krog()                    # zaklepa ne dobi in vseeno brise
                yield d
        with mock.patch.object(shramba_json, "atomsko_odpri", zapis), \
                mock.patch.object(shramba_json, "zaklep", lambda *_a, **_k: contextlib.nullcontext(True)):
            drug.zabelezi_stik(self.a, time.time() + link_krog.STIKI_ZAPIS_S)
        self.assertEqual(odjave, [1])
        self.assertFalse(os.path.exists(drug._pot_stikov()))
        drug.zabelezi_stik(self.a, time.time() + 3 * link_krog.STIKI_ZAPIS_S)
        self.assertFalse(os.path.exists(drug._pot_stikov()))

    def test_odjava_med_zapisom_brez_zaklepa(self):
        """Zaklep je zaseden (tretji program) in nihce ne caka: zapis, koncan po odjavi, se umakne."""
        from core import shramba_json
        drug = self._drug_program()
        with mock.patch.object(shramba_json, "zaklep", lambda *_a, **_k: contextlib.nullcontext(False)):
            self.assertEqual(self._med_odjavo(drug, "_pot_krajevnega", lambda k: k.preimenuj(self.a, "Moje"), 10), [])
        self.assertEqual(drug.json()["clani"], {})

    def test_nov_krog_po_odjavi_ne_dobi_starih_naprav(self):
        """Drug program med odjavo in novo prijavo ni bral: krog.json vidi le kot spremenjen."""
        for ime, klic in (("branje", lambda k: k._osvezi()), ("ime", lambda k: k.preimenuj(self.b, "Moje")),
                          ("umik", lambda k: k.umakni(self.a, self.nas))):
            with self.subTest(ime=ime):
                drug = self._drug_program()
                link_krog.pozabi_krog()
                link_krog.krog().dodaj(self.b, self.k_b, "B", "tv", self.nas)
                klic(drug)
                for k in (drug, link_krog.Krog(drug.pot)):
                    self.assertEqual(set(k.json()["clani"]), {self.b})
                    self.assertEqual(k.json()["umiki"], {})
                link_krog.pozabi_krog()

    def test_krog_s_povezave_izpred_odjave_se_ne_vrne(self):
        from core import link_hub
        self._drug_program()
        krog = self.krog.json()
        sporocilo = json.dumps({"type": "trust.update", "payload": krog})

        def povezava():
            return link_hub.Povezava("wss://127.0.0.1:1/cast/ws", "z", self.nas, "Racunalnik", odtis="ab" * 32)

        def prejme(p):
            p.odjemalec, p.tece = mock.Mock(prejmi=mock.Mock(side_effect=[sporocilo, None])), True
            p._poslusaj()
        stara = povezava()
        oznaka = link_krog.oznaka_odjave()
        link_krog.pozabi_krog()
        prejme(stara)
        self.assertFalse(stara.aktivna)
        self.assertFalse(link_krog.sprejmi(krog, oznaka))          # odjava tik pred zapisom
        self.assertFalse(os.path.exists(link_krog._pot_kroga()))
        prejme(povezava())                                         # nova prijava krog spet dobi
        self.assertTrue(link_krog.krog().je_clan(self.a))

    def test_odgovor_iz_casa_pred_odjavo_kroga_ne_vrne(self):
        """Odjava med cakanjem na odgovor sredisca: krog v odgovoru je se stari. Vsi stirje klicatelji."""
        from core import link_hub, link_mesh, link_tls, safeer_link
        wss, odtis = "wss://127.0.0.1:1/cast/ws", "ab" * 32
        sosed = {"id": self.a, "naslov": wss}
        mesh = lambda: link_mesh.MeshPovezovalec(self.hub, self.nas)._odpri(sosed)      # noqa: E731
        link = types.SimpleNamespace(_clan_kroga=lambda: True, _ime=lambda: "x", _odjav=0)
        potrdilo = mock.patch.object(link_tls, "potrdilo_huba", return_value=(odtis, self.k_a))
        for ime, klic, vmes in (
                ("vstopnica", lambda: link_hub.vzemi_vstopnico_s_podpisom(wss, self.nas, odtis), "ticket"),
                ("vpis", lambda: link_hub.vpisi_v_krog(wss, "z", odtis, "x", self.nas), "enroll"),
                ("mesh", mesh, "potrdilo"),
                ("zaseden", lambda: safeer_link.SafeerLink._prijava_ob_zasedenem(link, wss), "id")):
            with self.subTest(ime=ime), potrdilo as p, mock.patch.object(link_krog, "podpisi", return_value="x"), \
                    mock.patch.object(link_krog, "javni_kljuc_b64", return_value=self.k_nas), \
                    mock.patch.object(link_krog, "dokaz_kljuca", return_value={}):
                self._drug_program()
                stari, klici = self.krog.json(), []

                def odjava(korak, vmes=vmes, klici=klici):
                    klici.append(korak)
                    if korak == vmes:
                        link_krog.pozabi_krog()

                def zahteva(naslov, *_a, stari=stari, **_k):
                    korak = naslov.rsplit("/", 1)[1]
                    odjava(korak)
                    return 200, {"nonce": "n", "fp": odtis} if korak == "challenge" else {"ring": stari}
                p.side_effect = lambda *_a: (odjava("potrdilo"), mock.DEFAULT)[1]
                link._id = lambda: (odjava("id"), self.nas)[1]             # po preverbi clanstva, pred prijavo
                with mock.patch.object(link_hub, "_zahteva", zahteva):
                    klic()
                self.assertIn(vmes, klici)
                self.assertIn(klici[-1], ("ticket", "enroll"))                 # odgovor s krogom je res prisel
                self.assertEqual(link_krog.krog().json()["clani"], {})
                self.assertFalse(os.path.exists(link_krog._pot_kroga()))

    def test_povezava_izpred_odjave_se_ne_odpre_znova(self):
        from core import link_hub
        self._drug_program()
        stara = link_hub.Povezava("wss://127.0.0.1:1/cast/ws", "z", self.nas, "Racunalnik", odtis="ab" * 32)
        link_krog.pozabi_krog()
        with mock.patch.object(link_hub, "_zahteva", return_value=(0, {})) as zahteva:
            self.assertFalse(stara._odpri())
            zahteva.assert_not_called()
            self.assertTrue(stara._ustavljen)
            nova = link_hub.Povezava("wss://127.0.0.1:1/cast/ws", "z", self.nas, "Racunalnik", odtis="ab" * 32)
            self.assertFalse(nova._odpri())
            zahteva.assert_called()
            self.assertFalse(nova._ustavljen)

    def test_napaka_branja_oznake_ni_odjava(self):
        """Prevec odprtih datotek (EMFILE) ob enem branju ne sme izbrisati vseh seznanitev in kroga."""
        import builtins
        link_krog.pozabi_krog()
        self.krog = link_krog.krog()
        self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas)
        zeton = self.hub._nov_zeton("tv-x", "TV", porok=link_hub_streznik.ZASLON)
        prava, napake = builtins.open, []

        def odpri(pot, *a, **k):
            if str(pot).endswith("-odjava"):
                napake.append(pot)
                raise OSError(24, "Too many open files")
            return prava(pot, *a, **k)
        with mock.patch.object(builtins, "open", odpri):
            self.assertIsNotNone(self.hub._zapis_zetona(zeton))
            self.krog._na_disku = None                                 # datoteka se je spremenila: oznaka se bere
            self.assertTrue(link_krog.krog().je_clan(self.b))
        self.assertTrue(napake)
        self.assertIn(zeton, self.hub._zetoni)
        self.assertTrue(link_krog.krog().je_clan(self.b))

    def test_umik_zapisa_brez_zaklepa_ne_izbrise_novega_kroga(self):
        """Zapis brez zaklepa, vmes odjava in nova prijava v drugem programu: nov krog ostane."""
        from core import shramba_json
        drug = self._drug_program()
        prej, prava, nov = os.stat(drug.pot).st_ino, drug._odtis_datoteke, []

        def odtis():
            if not nov and os.stat(drug.pot).st_ino != prej:           # drug program je ravno zapisal
                link_krog.pozabi_krog()
                nov.append(link_krog.krog())
                nov[0].dodaj(self.b, self.k_b, "B", "tv", self.nas)
            return prava()
        with mock.patch.object(shramba_json, "zaklep", lambda *_a, **_k: contextlib.nullcontext(False)), \
                mock.patch.object(drug, "_odtis_datoteke", odtis):
            drug.preimenuj(self.a, "Moje")
        self.assertTrue(nov)
        for k in (drug, nov[0], link_krog.Krog(drug.pot)):
            k._osvezi()
            self.assertEqual(set(k.json()["clani"]), {self.b})

    def test_umik_zapisa_nov_krog_loci_tudi_z_isto_stevilko_datoteke(self):
        """Datotecni sistem lahko stevilko izbrisane datoteke takoj da novi: sama ne pove, da je krog nas."""
        drug = self._drug_program()
        stat, fstat, prava, nov = os.stat, os.fstat, drug._odtis_datoteke, []
        prej = stat(drug.pot).st_ino

        def ista(s):
            return types.SimpleNamespace(**{**{i: getattr(s, i) for i in dir(s) if i.startswith("st_")}, "st_ino": 7})

        def odtis():
            if not nov and stat(drug.pot).st_ino != prej:
                link_krog.pozabi_krog()
                nov.append(link_krog.krog())
                nov[0].dodaj(self.b, self.k_b, "B", "tv", self.nas)
            return prava()
        from core import shramba_json
        with mock.patch.object(shramba_json, "zaklep", lambda *_a, **_k: contextlib.nullcontext(False)), \
                mock.patch.object(os, "stat", lambda *a, **k: ista(stat(*a, **k))), \
                mock.patch.object(os, "fstat", lambda *a, **k: ista(fstat(*a, **k))), \
                mock.patch.object(drug, "_odtis_datoteke", odtis):
            drug.preimenuj(self.a, "Moje")
        self.assertTrue(nov)
        self.assertEqual(set(link_krog.Krog(drug.pot).json()["clani"]), {self.b})

    def test_napaka_prvega_branja_oznake_ni_odjava(self):
        """Program se zazene, ko oznake odjave se ni mogoce prebrati: seznanitve na disku ostanejo."""
        import builtins
        pot = os.path.join(os.path.dirname(link_krog._pot_kroga()), "zetoni-prvo.json")
        for odjavljena in (True, False):
            with self.subTest(odjavljena=odjavljena):
                if odjavljena:
                    link_krog.pozabi_krog()
                else:
                    os.remove(link_krog._pot_kroga() + "-odjava")
                stara = link_hub_streznik.Hub(pot_zetonov=pot)
                zeton = stara._nov_zeton("tv-x", "TV", porok=link_hub_streznik.ZASLON)
                stara._shrani_zetone()
                link_krog._znane_oznake.clear()                        # nov proces
                prava = builtins.open

                def odpri(p, *a, prava=prava, **k):
                    if str(p).endswith("-odjava"):
                        raise OSError(24, "Too many open files")
                    return prava(p, *a, **k)
                with mock.patch.object(builtins, "open", odpri):
                    nova = link_hub_streznik.Hub(pot_zetonov=pot)
                self.assertIsNotNone(nova._zapis_zetona(zeton))
                self.assertIn(zeton, link_hub_streznik.Hub(pot_zetonov=pot)._zetoni)
                link_krog.pozabi_krog()
                self.assertIsNone(nova._zapis_zetona(zeton))           # prava odjava pa velja

    def test_neznana_oznaka_ohrani_stike_in_ne_odpre_povezave(self):
        """Izgubljeni casi stika bi zivo napravo pospravili; povezava z neznano oznako bi se pozneje ustavila za vedno."""
        import builtins
        from core import safeer_link
        self._drug_program()
        stik = time.time() - 100
        link_krog.krog().zabelezi_stik(self.a, stik)
        link_krog._krog = None                                         # nov proces
        link_krog._znane_oznake.clear()
        prava = builtins.open

        def odpri(p, *a, **k):
            if str(p).endswith("-odjava"):
                raise OSError(24, "Too many open files")
            return prava(p, *a, **k)
        link = mock.MagicMock(povezava=None)
        with mock.patch.object(builtins, "open", odpri), mock.patch.object(link_hub, "Povezava") as povezava, \
                mock.patch.object(safeer_link.threading, "Timer") as casovnik:
            k = link_krog.krog()
            safeer_link.SafeerLink._povezi_zaklenjeno(link)
            povezava.assert_not_called()
            casovnik.assert_called_once()
            casovnik.return_value.start.assert_called_once_with()
        znova = casovnik.call_args.args[1]
        znova()
        link._povezi.assert_called_once_with()
        link.povezava = object()                                       # medtem povezan: povezave ne prekine
        znova()
        link._povezi.assert_called_once_with()
        self.assertTrue(link_krog.krog().je_clan(self.a))
        self.assertAlmostEqual(k.stiki.get(self.a, 0.0), stik, places=3)

    def test_oznaka_berljiva_sele_po_zapisu_ne_izbrise_kroga_in_stikov(self):
        """Vsa branja do zapisa spodletijo, prvo za njim uspe: sprememba oznake takrat ni odjava."""
        self._drug_program()
        prava = link_krog._oznaka_odjave
        for ime, dejanje in (("krog", lambda k: k.preimenuj(self.a, "Moje")),
                             ("stiki", lambda k: k.zabelezi_stik(self.a, time.time() + link_krog.STIKI_ZAPIS_S))):
            with self.subTest(ime=ime):
                pot = link_krog._pot_kroga() + ("-stiki.json" if ime == "stiki" else "")
                prej = os.stat(pot).st_ino if os.path.exists(pot) else None
                bral = []

                def oznaka(p, pot=pot, prej=prej, bral=bral):
                    if os.path.exists(pot) and os.stat(pot).st_ino != prej:
                        bral.append(1)
                        return prava(p)
                    return link_krog.NEZNANA_OZNAKA
                with mock.patch.object(link_krog, "_oznaka_odjave", oznaka):
                    k = link_krog.Krog(link_krog._pot_kroga())
                    dejanje(k)
                self.assertTrue(bral)
                self.assertTrue(os.path.exists(pot))
                self.assertTrue(link_krog.Krog(k.pot).je_clan(self.a))
                self.assertTrue(k.je_clan(self.a))

    def test_ena_napaka_branja_brez_odjave_ni_odjava(self):
        """Naprava se nikoli ni bila odjavljena: datoteke z oznako ni, nato branje enkrat spodleti."""
        import builtins
        with contextlib.suppress(FileNotFoundError):
            os.remove(link_krog._pot_kroga() + "-odjava")
        link_krog._znane_oznake.clear()
        self.assertEqual(link_krog.oznaka_odjave(), "")
        with mock.patch.object(builtins, "open", side_effect=OSError(24, "Too many open files")):
            self.assertEqual(link_krog.oznaka_odjave(), "")

    def test_prijava_s_qr_izpred_odjave_ne_velja(self):
        skrivnost = "s" * 32
        sha = hashlib.sha256(skrivnost.encode()).hexdigest()
        qr_id = self.hub.zacni_qr("pc-x", "X", "windows", sha, "p" * 32)[0]
        self.assertIsNotNone(self.hub.qr_podatki(qr_id, skrivnost)[0])
        link_krog.pozabi_krog()
        self.assertEqual(self.hub.odobri_qr(qr_id, skrivnost, self.nas, link_hub_streznik.ZASLON)[1], "qr_ne_obstaja")
        nov = self.hub.zacni_qr("pc-x", "X", "windows", sha, "p" * 32)[0]
        self.assertIsNotNone(self.hub.qr_podatki(nov, skrivnost)[0])

    def test_zeton_prebran_pred_odjavo_ne_odpre_nove_povezave(self):
        """Odjava med branjem zetona in nastankom povezave: povezava nosi oznako izpred odjave."""
        from core import safeer_link
        self._drug_program()
        nastale = []

        class Povezava(link_hub.Povezava):
            def povezi(self):
                nastale.append(self)
                return self._odpri()

        def odtis():
            if not nastale and not odjave:
                odjave.append(1)
                link_krog.pozabi_krog()                                # tik pred vrnjenim zetonom
            return "ab" * 32
        odjave = []
        link = mock.MagicMock(povezava=None, control=False, datoteke=None, programi=None, zaslon=None)
        link._hub.return_value, link._zeton.side_effect = "wss://127.0.0.1:1/cast/ws", lambda: (odtis(), "z")[1]
        link._id.return_value, link._ime.return_value, link._odtis.side_effect = self.nas, "x", odtis
        with mock.patch.object(link_hub, "Povezava", Povezava), mock.patch.object(link_hub, "_zahteva", return_value=(0, {})) as zahteva:
            safeer_link.SafeerLink._povezi_zaklenjeno(link)
        self.assertEqual((len(odjave), len(nastale)), (1, 1))
        zahteva.assert_not_called()

    def _link_med_odjavo(self, uspe=True):
        """Safeer Link, v katerem se naprava odjavi, medtem ko sredisce potrjuje kodo."""
        from core import safeer_link
        L = safeer_link.SafeerLink
        link = mock.MagicMock(povezava=None, _hub_gostitelj=None, _prijava={"odtis": "ab" * 32}, _qr_rod=3)
        link.nastavitve.podatki = {"hub_url": "wss://127.0.0.1:1/cast/ws"}
        link._hub.side_effect = lambda: link.nastavitve.podatki.get("hub_url", "")
        link._zeton_http.return_value = None
        link._prekini_qr.side_effect = lambda: L._prekini_qr(link)
        link._odjav = 0
        link._preklici_prijave.side_effect = lambda: L._preklici_prijave(link)

        def potrdi(*_a, **_k):
            if uspe:
                L._pozabi_napravo(link)
            return "zeton", ""
        return L, link, mock.patch.object(link_hub, "potrdi_kodo", potrdi)

    def test_seznanitev_v_teku_odjava_preklice(self):
        self._drug_program()
        L, link, koda = self._link_med_odjavo()
        with koda:
            L._potrdi_kodo(link, "123456")
        self.assertNotIn("control_token", link.nastavitve.podatki)
        self.assertGreater(link._qr_rod, 3)                            # tudi cakanje na odobritev kode QR
        link._povezi.assert_not_called()

    def test_vpis_kode_povabila_ki_ga_prehiti_odjava(self):
        self._drug_program()
        for odjava in (True, False):
            with self.subTest(odjava=odjava):
                L, link, koda = self._link_med_odjavo(odjava)
                with koda, mock.patch.object(link_hub, "poisci_hube_mdns", return_value=[{"naslov": "wss://127.0.0.2:1/x", "tls": True}]), \
                        mock.patch.object(link_hub, "ima_odprto_kodo", return_value=True), \
                        mock.patch.object(link_hub, "zacni_seznanitev", return_value={"odtis": "ab" * 32}), \
                        mock.patch("core.link_seja.po_prijavi"):
                    izid = L._pridruzi_s_kodo_povabila(link, "123456")
                self.assertEqual("control_token" in link.nastavitve.podatki, not odjava)
                self.assertEqual(izid["ok"], not odjava)

    def test_koda_potrjena_sredi_odjave(self):
        """Sredisce kodo potrdi, ko odjava caka na omrezje ali ustavlja gostovanje: naprava ostane odjavljena, brez povezave."""
        self._drug_program()
        for korak in ("odidi", "koncaj"):
            for vpis in ("_potrdi_kodo", "_pridruzi_s_kodo_povabila"):
                with self.subTest(korak=korak, vpis=vpis):
                    L, link, _ = self._link_med_odjavo()
                    link._hub_gostitelj = mock.Mock()
                    link._zeton_http.return_value = "star"
                    zacni, potrjeno, odjavljeno = threading.Event(), threading.Event(), threading.Event()

                    def potrdi(*_a, **_k):
                        zacni.set()
                        self.assertTrue(odjavljeno.wait(10))
                        return "zeton", ""

                    def vmes(*_a, **_k):
                        odjavljeno.set()
                        self.assertTrue(potrjeno.wait(10))

                    def vpisi():
                        getattr(L, vpis)(link, "123456")
                        potrjeno.set()
                    if korak == "koncaj":
                        link._hub_gostitelj.koncaj.side_effect = vmes
                    with mock.patch.object(link_hub, "potrdi_kodo", potrdi), \
                            mock.patch.object(link_hub, "odidi", side_effect=vmes if korak == "odidi" else None), \
                            mock.patch.object(link_hub, "poisci_hube_mdns", return_value=[{"naslov": "wss://127.0.0.2:1/x", "tls": True}]), \
                            mock.patch.object(link_hub, "ima_odprto_kodo", return_value=True), \
                            mock.patch.object(link_hub, "zacni_seznanitev", return_value={"odtis": "ab" * 32}), \
                            mock.patch("core.link_seja.po_prijavi"):
                        nit = threading.Thread(target=vpisi, daemon=True)
                        nit.start()
                        self.assertTrue(zacni.wait(10))
                        L._pozabi_napravo(link)
                        nit.join(10)
                    self.assertFalse(nit.is_alive())
                    self.assertNotIn("control_token", link.nastavitve.podatki)
                    link._povezi.assert_not_called()

    def test_odjava_velja_tudi_ce_branje_oznake_spodleti(self):
        import builtins
        self._drug_program()
        prej, prava = link_krog.oznaka_odjave(), builtins.open

        def odpri(p, *a, **k):
            if str(p).endswith("-odjava"):
                raise OSError(24, "Too many open files")
            return prava(p, *a, **k)
        with mock.patch.object(builtins, "open", odpri):
            link_krog.pozabi_krog()
            po = link_krog.oznaka_odjave()
        self.assertNotEqual(po, prej)
        self.assertEqual(po, link_krog.oznaka_odjave())

    def test_vabilo_in_koda_izpred_odjave_ne_veljata(self):
        qr_id, skrivnost = self.hub.ustvari_pridruzitev(link_hub_streznik.ZASLON)
        self.assertIsNotNone(self.hub.zacni_seznanitev("tv-y", "TV"))
        link_krog.pozabi_krog()
        self.assertEqual(self.hub.pridruzi(qr_id, skrivnost, "tv-x", "TV"), (None, "qr_ne_obstaja"))
        self.assertEqual(self.hub._prijave, {})
        nov_id, nova = self.hub.ustvari_pridruzitev(link_hub_streznik.ZASLON)
        self.assertIsNotNone(self.hub.pridruzi(nov_id, nova, "tv-x", "TV")[0])

    def test_nedosegljiva_datoteka_kroga_ne_izprazni(self):
        k = self.nov(self.b)
        with mock.patch.object(link_krog.os, "stat", side_effect=PermissionError):
            k._osvezi()
        self.assertTrue(k.je_clan(self.b))

    def test_starejsa_razlicica_odstranitev_drugih_ne_izbrise(self):
        k = self.nov(self.b)
        for kdo in (self.k_a, self.k_porok):
            self.polni.add(link_krog.id_iz_kljuca(kdo))
            k.zdruzi({"umiki": self.umik(self.b, self.t + (100 if kdo == self.k_a else 200), kdo)}, preveri_podpise=True)
        druge = k.json()["odstranitve"]
        self.assertIn(self.b, druge)
        with open(k.pot, encoding="utf-8") as d:
            zapis = json.load(d)
        for polje in ("krajevno", "umikiPrej", "odstranitve"):
            zapis.pop(polje, None)
        with open(k.pot, "w", encoding="utf-8") as d:
            json.dump(zapis, d)
        self.assertEqual(link_krog.Krog(k.pot).json()["odstranitve"], druge)

    def test_nepotrjen_vnos_starejse_razlicice_ne_preglasi_odjave(self):
        """1.0.149 umika kljuca ne vodi: sorodni vnos brez podpisa, ki ga zapise, odjavljene naprave ne vrne."""
        k = self.nov(self.b)
        k.zdruzi({"umiki": self.umik(self.b, self.t + 300, self.k_b)}, preveri_podpise=True)
        with open(k.pot, encoding="utf-8") as d:
            zapis = json.load(d)
        for polje in ("krajevno", "umikiPrej", "odstranitve"):
            zapis.pop(polje, None)
        i = self.b + "-os"
        zapis["clani"][i] = {"kljuc": self.k_b, "ime": "x", "platforma": "tv", "dodano": self.t + 400, "dodal": self.a}
        with open(k.pot, "w", encoding="utf-8") as d:
            json.dump(zapis, d)
        nov = link_krog.Krog(k.pot)
        k.preimenuj(self.a, "Novo ime")
        for q in (nov, k, link_krog.Krog(k.pot)):
            self.assertFalse(q.je_clan(i))

    def test_brez_odstranitve_dokaza_ne_posiljamo(self):
        k = self.nov()
        k.zdruzi(self.vrne(self.k_porok, 200), preveri_podpise=True)
        self.assertNotIn("vrnitve", k.json())
        k = self.nov()
        k.zdruzi({"umiki": self.umik(self.b, self.t + 100)}, preveri_podpise=True)
        k.zdruzi(self.vrne(self.k_porok, 200), preveri_podpise=True)
        self.assertNotIn("vrnitve", k.json(), "dokaz je ze v clanih")
        k.zdruzi({"umiki": self.umik(self.b, self.t + 500)}, preveri_podpise=True)
        k = self.prekrita_vrnitev(self.b)
        self.assertIn("vrnitve", k.json())
        k.zdruzi({"umiki": self.umik(self.b, self.t + 500)}, preveri_podpise=True)
        self.assertNotIn("vrnitve", k.json(), "poznejse odstranitve ne konca")
        k = self.nov()
        for krog in (self.vrne(self.k_porok, 200), {"umiki": self.umik(self.b, self.t + 300, self.k_b)}, self.vrne(self.k_a, 400)):
            k.zdruzi(krog, preveri_podpise=True)
        self.assertEqual(k.clan(self.b)["dodal"], self.a)
        self.assertNotIn("vrnitve", k.json(), "samo odjava")

    def test_ime_vrne_samo_polni_dostop_za_to_ime(self):
        for star in ("tv-x", self.b.replace("n-", "tv") + "-dolgo-staro-ime"):
            for umik, prejmi in self.po_poteh():
                for red in itertools.permutations(range(3)):
                    k = self.nov()
                    krogi = umik(100, i=star), self.vrne(self.k_porok, 250), self.vrne(self.k_a, 200, star)
                    for j in red:
                        prejmi(k, krogi[j])
                    self.assertEqual((k.je_clan(self.b), k.je_clan(star)), (True, False))
                    self.assertEqual(set(k.odstranjeno), {star})
                    prejmi(k, self.vrne(self.k_porok, 300, star))
                    self.assertTrue(k.je_clan(star))

    def test_odstranitev_izpred_odjave_med_programoma(self):
        """Odstranitev, starejsa od lastne odjave, pozna samo en program (nakljucna zaporedja, 3402)."""
        for i in ("tv-x", self.b + "-os"):
            a = self.nov()
            a.zdruzi(self.vrne(self.k_a, 200, i), preveri_podpise=True)
            a.zdruzi({"umiki": self.umik(self.b, self.t + 180, self.k_b)}, preveri_podpise=True)
            b = link_krog.Krog(a.pot)
            self.assertTrue(b.je_clan(i))
            a.zdruzi({"umiki": self.umik(self.b, self.t + 110)}, preveri_podpise=True)
            b.preimenuj(self.a, "Novo ime")
            for k in (a, b, link_krog.Krog(a.pot)):
                self.assertFalse(k.je_clan(i))

    def test_umik_drugega_programa_velja_takoj(self):
        """Sredisce kroga po zapisu drugega programa se ni bralo: zetona izpred umika ne sme priznati (varnostni pregled F19)."""
        k = self.nov(self.b)
        with mock.patch.object(link_krog, "_krog", k):
            self.assertTrue(link_krog.krog().je_clan(self.b))
            link_krog.Krog(k.pot).zdruzi({"umiki": self.umik(self.b, self.t + 100)}, preveri_podpise=True)
            self.assertFalse(link_krog.krog().je_clan(self.b))
        k = self.nov(self.b)
        link_krog.Krog(k.pot).zdruzi({"umiki": self.umik(self.b, self.t + 100)}, preveri_podpise=True)
        k.dodaj(self.b + "-os", self.k_b, "X", "tv", self.nas, pogoj=lambda: k.je_clan(self.b))
        self.assertFalse(k.je_clan(self.b + "-os"), "pogoj vpisa se presodi po zadnjem stanju")

    def test_programa_ne_odlocata_hkrati(self):
        from core import shramba_json
        k = self.nov(self.b)
        prosto = []

        def pogoj():
            with shramba_json.zaklep(k.pot, 0.0) as drzi:
                prosto.append(drzi)
            return True
        self.assertTrue(k.dodaj(self.b + "-os", self.k_b, "X", "tv", self.nas, pogoj=pogoj))
        self.assertEqual(prosto, [False])
        self.assertTrue(link_krog.Krog(k.pot).je_clan(self.b + "-os"), "zapis pod istim zaklepom")
        with shramba_json.zaklep(k.pot, 0.0) as drzi:
            self.assertTrue(drzi, "po izmenjavi je zaklep prost")

    def test_drug_program_izve_za_umik_ze_odstranjene_naprave(self):
        """Za odstranitev »tv-x« vesta oba, za poznejsi umik kljuca samo eden (nakljucna zaporedja dveh programov, 4519)."""
        a = self.nov()
        a.zdruzi(self.vrne(self.k_a, 300), preveri_podpise=True)
        a.zdruzi(self.vrne(self.k_a, 90, "tv-x"), preveri_podpise=True)
        a.zdruzi({"umiki": self.umik("tv-x", self.t + 330)}, preveri_podpise=True)
        b = link_krog.Krog(a.pot)
        self.assertTrue(b.je_clan(self.b), "umik starega id-ja velja le zanj")
        a.zdruzi({"umiki": self.umik(self.b + "-os", self.t + 60)}, preveri_podpise=True)
        self.assertFalse(a.je_clan(self.b))
        b.preimenuj(self.a, "Novo ime")
        for k in (a, b, link_krog.Krog(a.pot)):
            self.assertFalse(k.je_clan(self.b))

    def test_umaknjen_vnos_ne_dokazuje_clanstva_drugega_programa(self):
        """Program, ki za odstranitev ve, ima isti id samo se kot odjavljen: vrnitve ni sprejel."""
        a = self.nov(self.b + "-os")
        a.zdruzi({"umiki": self.umik(self.b + "-os", self.t + 50, self.k_b)}, preveri_podpise=True)
        a.zdruzi(self.vrne(self.k_a, 70, "tv-x"), preveri_podpise=True)
        b = link_krog.Krog(a.pot)
        a.zdruzi(self.odstrani("tv-x", 100), preveri_podpise=True)
        with self.med_presojo(b):
            b.zdruzi(self.vrne(self.k_a, 200, self.b + "-os"), preveri_podpise=True)
        a.preimenuj(self.a, "Novo ime")
        for k in (a, b, link_krog.Krog(a.pot)):
            self.assertIsNone(k.clan_za_id(self.b))

    def test_nepotrjen_vnos_drugega_programa_ne_preglasi_odjave(self):
        for prvi_pise, i in ((p, i) for p in (False, True) for i in (self.b, self.b + "-os")):
            with self.subTest(prvi_pise=prvi_pise, i=i):
                a = self.nov(i)
                b = link_krog.Krog(a.pot)
                vnos = self.vrne(self.k_a, 200, i)
                vnos["clani"][i].pop("podpis")
                if prvi_pise:
                    b.zdruzi(vnos)
                with self.med_presojo(a):
                    a.zdruzi({"umiki": self.umik(self.b, self.t + 100, self.k_b)}, preveri_podpise=True)
                with self.med_presojo(b):
                    b.zdruzi(vnos)
                b.preimenuj(self.a, "Drugo ime")
                a.preimenuj(self.a, "Novo ime")
                for k in (a, b, link_krog.Krog(a.pot)):
                    self.assertFalse(k.je_clan(i))
                    self.assertEqual(k.clani[i]["kljuc"], self.k_b)

    def test_drug_program_odstranjene_ne_obudi(self):
        """Dva programa na isti datoteki: kdor umika se ni videl, ima clana v pomnilniku in ga ob zapisu ne sme vrniti."""
        for i in (self.b, self.b + "-os", "tv-star"):
            for prvi_pise in (False, True):                # A izve za umik pred zapisom B ali po njem
                for odjava in (False, True):
                    for vrnjen in (False, True):
                        with self.subTest(i=i, prvi_pise=prvi_pise, odjava=odjava, vrnjen=vrnjen):
                            a = self.nov()
                            a.zdruzi(self.vrne(self.k_a, 200, i), preveri_podpise=True)
                            b = link_krog.Krog(a.pot)
                            umik = {"umiki": self.umik(self.b if i != "tv-star" else i, self.t + 100, self.k_b if odjava else None)}
                            if prvi_pise:
                                b.preimenuj(self.a, "Novo ime")
                            with self.med_presojo(a):
                                a.zdruzi(umik, preveri_podpise=True)
                            if vrnjen:
                                a.zdruzi(self.vrne(self.k_porok, 300, i), preveri_podpise=True)
                            clan = a.je_clan(i)
                            b.preimenuj(self.a, "Drugo ime")
                            a.preimenuj(self.a, "Tretje ime")
                            for k in (a, b, link_krog.Krog(a.pot)):
                                self.assertEqual(k.je_clan(i), clan)
                            self.assertEqual(clan, vrnjen or odjava)      # odjavljeno vrne vsak clan
                            self.assertEqual(link_krog.Krog(a.pot).clani[i]["kljuc"], self.k_b, "cigav je id")

    def test_vrnitev_poroka_ki_je_odsel_velja_v_drugem_programu(self):
        a = self.nov()
        a.zdruzi(self.vrne(self.k_a, 150), preveri_podpise=True)
        b = link_krog.Krog(a.pot)
        a.zdruzi({"umiki": self.umik(self.b, self.t + 100)}, preveri_podpise=True)
        a.zdruzi(self.vrne(self.k_porok, 200), preveri_podpise=True)
        for i, kljuc in ((self.porok, self.k_porok), (self.a, self.k_a)):          # oba podpisnika odideta
            a.zdruzi({"umiki": self.umik(i, self.t + 300, kljuc)}, preveri_podpise=True)
        b.preimenuj(self.b, "Novo ime")
        for k in (b, link_krog.Krog(a.pot)):
            self.assertEqual([k.je_clan(i) for i in (self.b, self.porok, self.a)], [True, False, False])

    def test_odstranitev_starega_id_ja_velja_za_napravo_ko_izvemo_kljuc(self):
        """Porok odstrani »tv-x«, preden poznamo njegov kljuc: umakne tudi id iz kljuca, zato ga ni treba ugibati."""
        nas = link_krog.javni_kljuc_b64()
        for umik, prejmi in self.po_poteh():
            for podtaknjen in (None, nas, self.k_porok):       # M »tv-x« najprej pripise nasi ali porokovi napravi
                for skupaj in (True, False):
                    with self.subTest(podtaknjen=podtaknjen, skupaj=skupaj):
                        k = self.nov()
                        odstranitev = {p: {**v, **umik(100)[p]} for p, v in umik(100, i="tv-x").items()}
                        if podtaknjen:
                            odstranitev.update(self.vnos("tv-x", podtaknjen, self.k_a, self.t + 60))
                        vnos = self.vnos("tv-x", self.k_b, self.k_porok if podtaknjen else self.k_a, self.t + 70)
                        if skupaj and not podtaknjen:
                            prejmi(k, {**odstranitev, **vnos})
                        else:
                            prejmi(k, odstranitev)
                            prejmi(k, vnos)
                        if podtaknjen:
                            prejmi(k, self.vnos("tv-x", nas, self.k_a, self.t + 150))
                        for i in (self.b, "tv-y", "tv-x"):
                            prejmi(k, self.vrne(self.k_a, 200, i))
                            for krog in (k, link_krog.Krog(k.pot)):
                                self.assertFalse(krog.je_clan(i) and krog.clani[i]["kljuc"] == self.k_b, i)
                        prejmi(k, self.vrne(self.k_porok, 300))
                        for krog in (k, link_krog.Krog(k.pot)):
                            self.assertTrue(krog.je_clan(self.b))

    def test_drug_program_odstranjene_ne_sprejme_pod_drugim_id(self):
        for star, nov in (("tv-x", self.b), ("tv-x", "tv-y"), (self.b, "tv-y"), (self.b, self.b + "-os"), ("tv-x", "tv-x")):
            for cas in (90, 200):                              # vnos je lahko tudi antedatiran
                for vrnil in (self.k_a, self.k_porok):
                    with self.subTest(star=star, nov=nov, cas=cas, vrnil=vrnil):
                        a = self.nov(star)
                        b = link_krog.Krog(a.pot)
                        a.zdruzi(self.odstrani(star, 100), preveri_podpise=True)
                        with self.med_presojo(b):
                            b.zdruzi(self.vrne(vrnil, cas, nov), preveri_podpise=True)
                        a.preimenuj(self.a, "Novo ime")
                        for k in (a, b, link_krog.Krog(a.pot)):
                            self.assertEqual(k.je_clan(nov), vrnil == self.k_porok and cas == 200)

    def test_prejet_krog_presoja_po_zadnjem_zapisu_drugega_programa(self):
        a = self.nov()
        b = link_krog.Krog(a.pot)
        a.zdruzi(self.vrne(self.k_a, 50), preveri_podpise=True)
        b.zdruzi({"umiki": self.umik(self.b, self.t + 100, self.k_b)}, preveri_podpise=True)      # odjava: kljuc pozna samo a
        a.preimenuj(self.a, "Novo ime")
        for k in (a, b, link_krog.Krog(a.pot)):
            self.assertFalse(k.je_clan(self.b))

    def test_zapis_starejse_razlicice_ne_preklice_odjave(self):
        k = self.nov("tv-x")
        with open(k.pot, encoding="utf-8") as d:
            prej = json.load(d)
        k.zdruzi({"umiki": self.umik("tv-x", self.t + 100, self.k_b)}, preveri_podpise=True)
        self.assertFalse(k.je_clan("tv-x"))
        prej.pop("krajevno")
        with open(k.pot, "w", encoding="utf-8") as d:
            json.dump(prej, d)
        self.assertFalse(link_krog.Krog(k.pot).je_clan("tv-x"))

    def test_odstranitev_se_presodi_tudi_pod_poznejso_odjavo(self):
        """»tv-x« je porokova: njena poznejsa odjava prekrije odstranitev, ki jo je prej podpisal drug porok."""
        from core import link_dostop
        k = self.nov()
        with mock.patch.object(link_dostop, "je_porok", return_value=True):
            k.zdruzi({"umiki": self.umik("tv-x", self.t + 100)}, preveri_podpise=True)
            k.zdruzi({"umiki": self.umik("tv-x", self.t + 150, self.k_a)}, preveri_podpise=True)
            k.zdruzi(self.vnos("tv-x", self.k_a, self.k_porok, self.t + 50), preveri_podpise=True)
        self.assertTrue(k._odprta_odstranitev("tv-x"))

    def test_zapis_starejse_razlicice_odstranjene_ne_vrne(self):
        """1.0.149, ki med posodobitvijo se tece, zavrze krajevno stanje ali zapise krog izpred odstranitve."""
        for star, sorodni in ((self.b, self.b + "-os"), (self.b + "-os", self.b), ("tv-x", "tv-x")):
            for izpred in (False, True):
                with self.subTest(star=star, izpred=izpred):
                    k = self.nov(*{star, sorodni})
                    with open(k.pot, encoding="utf-8") as d:
                        prej = json.load(d)
                    k.zdruzi(self.odstrani(star, 100), preveri_podpise=True)
                    with open(k.pot, encoding="utf-8") as d:
                        zapis = prej if izpred else json.load(d)
                    if izpred:                          # sprejela jo je pod drugim id-jem
                        zapis["clani"].update(self.vrne(self.k_a, 200, "tv-y")["clani"])
                    for polje in ("krajevno", "umikiPrej", "odstranitve"):
                        zapis.pop(polje, None)
                    with open(k.pot, "w", encoding="utf-8") as d:
                        json.dump(zapis, d)
                    nov = link_krog.Krog(k.pot)
                    k.preimenuj(self.a, "Novo ime")
                    for krog in (nov, k, link_krog.Krog(k.pot)):
                        self.assertFalse(krog.je_clan(sorodni) or krog.je_clan(star) or krog.je_clan("tv-y"))
                        krog.zdruzi(self.vrne(self.k_a, 200, "tv-y"), preveri_podpise=True)
                        self.assertFalse(krog.je_clan("tv-y"))

    def test_priznana_vrnitev_prezivi_zagon_tudi_brez_podpisnika(self):
        """Znanega umika ob branju datoteke ne presojamo znova: podpisnik vrnitve je krog medtem lahko zapustil."""
        k = self.nov(self.b)
        k.zdruzi({"umiki": self.umik(self.b, self.t + 100, self.k_b)}, preveri_podpise=True)
        k.zdruzi(self.vrne(self.k_a, 200), preveri_podpise=True)
        k.zdruzi({"umiki": self.umik(self.a, self.t + 300)}, preveri_podpise=True)
        drug = link_krog.Krog(k.pot)
        for program in (drug, k):
            program.preimenuj(self.porok, "Ime %d" % id(program))
            self.assertTrue(link_krog.Krog(k.pot).je_clan(self.b))

    def test_clan_ni_odstranjen(self):
        """Seznanitev na tej napravi po odstranitvi: dokler je clan, ni odstranjen."""
        k = self.nov(self.b)
        k.zdruzi({"umiki": self.umik(self.b, self.t + 100)}, preveri_podpise=True)
        self.assertTrue(_je_odstranjena(k, self.b))
        k.dodaj(self.b, self.k_b, "B", "tv", "n-0123456789abcdef", dodano=self.t + 200)
        self.assertTrue(k.je_clan(self.b))
        self.assertFalse(_je_odstranjena(k, self.b))

    def test_nov_sorodni_id_ne_preglasi_odstranitve(self):
        """Program ze znane naprave ni nova seznanitev: drugje odstranjena naprava bi se sicer z njim vrnila."""
        zdaj = time.time()
        for dodal in (self.nas, "n-0123456789abcdef"):
            with self.subTest(dodal=dodal):
                _pozabi(self.krog, self.b, self.b + "-os")
                self.krog.dodaj(self.b, self.k_b, "B", "tv", dodal, dodano=zdaj - 500)
                self.hub._zetoni["z"] = (self.b, "B", zdaj - 300, "", link_hub_streznik.ZASLON, self.k_b)
                zeton, napaka = self.hub.sorodni_zeton("z", self.b + "-os", "B")
                self.assertIsNone(napaka)
                self.assertIsNone(self.hub.vpisi_v_krog(zeton, self.k_b, "B", "tv")[1])
                vnos = self.krog.clan(self.b + "-os")
                self.assertAlmostEqual(vnos["dodano"], zdaj - 500, places=2)
                self.assertEqual((vnos["dodal"], bool(vnos.get("podpis"))), (self.nas, True) if dodal == self.nas else ("", False))
                drugje = link_krog.Krog()
                drugje.dodaj(self.b, self.k_b, "B", "tv", "n-0123456789abcdef", dodano=zdaj - 500)
                drugje.dodaj(self.porok, self.k_porok, "P", "tv", "n-0123456789abcdef", dodano=zdaj - 500)
                drugje.dodaj(self.nas, self.k_nas, "R", "linux", "n-0123456789abcdef", dodano=zdaj - 500)
                drugje.zdruzi({"umiki": self.umik(self.b, zdaj - 100)}, preveri_podpise=True)
                drugje.zdruzi(self.krog.json(), preveri_podpise=True)
                self.assertIsNone(drugje.clan_za_id(self.b))

    def test_zeton_starega_id_ja_pade_z_umikom_kljuca(self):
        zdaj = time.time()
        for vezan in (self.k_b, ""):
            with self.subTest(vezan=bool(vezan)):
                _pozabi(self.krog, self.b, "tv-star")
                self.krog.dodaj(self.b, self.k_b, "B", "tv", self.nas, dodano=zdaj - 500)
                self.hub._zetoni["s"] = ("tv-star", "B", time.time() - 0.01, "", link_hub_streznik.ZASLON, vezan)
                self.krog.zdruzi({"umiki": self.umik(self.b, zdaj - 100)}, preveri_podpise=True)
                if vezan:
                    self.assertIsNone(self.hub.naprava_zetona("s"))
                dokaz = self.podpis_dokaza("s", "tv-star")
                self.assertIsNotNone(self.hub.vpisi_v_krog("s", self.k_b, "B", "tv", dokaz)[1])
                self.assertIsNone(self.krog.clan_za_id(self.b))
                time.sleep(0.01)
                nov = self.hub._nov_zeton("tv-star", "B", porok=link_hub_streznik.ZASLON)
                self.assertIsNone(self.hub.vpisi_v_krog(nov, self.k_b, "B", "tv", self.podpis_dokaza(nov, "tv-star"))[1])
                self.assertTrue(self.krog.je_clan("tv-star"), "nova seznanitev na zaslonu jo vrne")
                self.assertFalse(_je_odstranjena(self.krog, self.b))

    def podpis_dokaza(self, zeton, i):
        return base64.b64encode(link_kripto.podpisi(self.poti[self.k_b], link_krog.podatki_dokaza(self.hub.odtis, zeton, i))).decode()

    def test_umik_sorodnega_id_ja_med_vpisom(self):
        """Tudi umik drugega id-ja iste naprave, celo z zgodnejsim casom od ze znanega, ustavi vpis, ki tece."""
        for prej in (None, 5000):
            with self.subTest(prej=prej):
                _pozabi(self.krog, self.b, self.b + "-os")
                zdaj = time.time()
                if prej:
                    self.krog.zdruzi({"umikiPrej": self.umik(self.b, zdaj + prej)}, preveri_podpise=True)
                time.sleep(0.01)
                zeton = self.hub._nov_zeton(self.b, "B", porok=link_hub_streznik.ZASLON)
                pravi = self.hub._vezi_na_kljuc

                def vmes(*a, **k):
                    self.krog.zdruzi({"umiki": self.umik(self.b + "-os", time.time())}, preveri_podpise=True)
                    return pravi(*a, **k)
                with mock.patch.object(self.hub, "_vezi_na_kljuc", side_effect=vmes):
                    self.assertEqual(self.hub.vpisi_v_krog(zeton, self.k_b, "B", "tv")[1], "umaknjen")
                self.assertIsNone(self.krog.clan_za_id(self.b))

    def test_nakljucna_zaporedja_proti_modelu(self):
        """Neodvisen model tabele. Vsa dejstva pridejo trikrat v nakljucnem redu, vmes so ponovni zagoni; izid ni odvisen od reda.
        Tretja naprava dobi vse samo prek druge in ne sme obdrzati nikogar, ki ga model steje za odstranjenega."""
        r = random.Random(int(os.environ.get("SEME", "27122026")))
        k_p2 = self.kljuc("porok2")
        p2, idji = link_krog.id_iz_kljuca(k_p2), (self.b, self.b + "-os")
        polni = set()

        def clanica(d, i):
            od = max((c for v, _i, c, k in d if v == "O" and k in polni), default=0)
            zadnji = max([od] + [c for v, _i, c, _k in d if v == "L"])
            vnosi = [(i_, c, k) for v, i_, c, k in d if v == "V"] + [(self.b, 1, self.k_porok)]
            vrnitev = max((c for _i, c, k in vnosi if k in polni), default=0)
            return any(i_ == i and c >= zadnji and (not od or vrnitev > od or k in polni) for i_, c, k in vnosi)

        def nova():
            k = self.nov()
            k.dodaj(p2, k_p2, "P2", "tv", "n-0123456789abcdef", dodano=self.t)
            k.zdruzi({"clani": self.vrne(self.k_porok, 1)["clani"]}, shrani=False)
            k._shrani()
            return k
        self.nov()
        with mock.patch.object(link_dostop, "je_porok", side_effect=lambda i: i in {link_krog.id_iz_kljuca(k) for k in polni}):
            for st in range(int(os.environ.get("KROGOV", "40"))):
                casi = r.sample(range(10, 100), 6)
                d = []
                for c in casi[:r.randrange(2, 7)]:
                    v = r.choice("OOLVV")
                    d.append((v, r.choice(idji), c, self.k_b if v == "L" else r.choice((self.k_porok, k_p2) + ((self.k_a,) if v == "V" else ()))))
                polni.clear()
                polni.update(r.choice(((self.k_porok, k_p2), (self.k_porok,), (k_p2,), ())))
                sosed, k = r.random() < .5, nova()

                def krog(f):
                    v, i, c, kdo = f
                    return self.vrne(kdo, c, i) if v == "V" else {r.choice(("umiki", "umikiPrej")): self.umik(i, self.t + c, kdo)}
                for _ in range(3):
                    for f in r.sample(d, len(d)):
                        k.zdruzi(krog(f), preveri_podpise=sosed)
                        if r.random() < .17:
                            k = link_krog.Krog(k.pot)
                opis = (st, [(v, i[18:], c, link_krog.id_iz_kljuca(q)[:6]) for v, i, c, q in d], len(polni), sosed)
                for i in idji:
                    self.assertEqual(k.je_clan(i), clanica(d, i), (i[18:], opis))
                prva, tretja, svoji = nova(), nova(), set(polni)
                for _ in range(3):
                    for f in r.sample(d, len(d)):
                        polni.update((self.k_porok, k_p2))
                        prva.zdruzi(krog(f), preveri_podpise=sosed)
                        polni.intersection_update(svoji)
                        if r.random() < .33:
                            tretja.zdruzi(prva.json(), preveri_podpise=sosed)
                for _ in range(3):
                    tretja.zdruzi(prva.json(), preveri_podpise=sosed)
                for i in idji:
                    if len(svoji) == 2:
                        self.assertEqual(tretja.je_clan(i), prva.je_clan(i), ("prek tretje", i[18:], opis))
                    elif tretja.je_clan(i):
                        self.assertTrue(clanica(d, i), ("prek tretje", i[18:], opis))
                self.assertFalse(tretja.zdruzi(prva.json(), preveri_podpise=sosed), ("se ne umiri", opis))


if __name__ == "__main__":
    unittest.main()
