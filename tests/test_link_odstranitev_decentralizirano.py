"""Odstranitev naprave v decentraliziranem Linku: tri vozlisca (vsako s svojim krogom, kljucem, dostopom in srediscem),
umik potuje po mesh.trust, nobeno vozlisce ni stalno sredisce."""
import base64
import contextlib
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

import test_link_podpis_sredisca as P
import test_link_stran_dogodki as STRAN
from core import link_dostop, link_hub_streznik, link_kripto, link_krog, safeer_link
from core.spake2 import Spake2
from test_link_hub_preimenuj import LaznaPovezava, _javni, _prijava
from test_pregled_link_hub import _streznik_na_zanki

L = safeer_link.SafeerLink


class Vozlisce:
    def __init__(self, test, ime):
        self.ime = ime
        self.mapa = os.path.join(test.mapa, ime)
        os.makedirs(self.mapa)
        self.kljuc = _javni(self.mapa, ime)
        self.id = link_krog.id_iz_kljuca(self.kljuc)
        self.polni = set()
        self.krog = link_krog.Krog(os.path.join(self.mapa, "krog.json"))
        self.hub = self.vrata = None


class TriVozlisca(unittest.TestCase):
    post, pridruzi = P.PodpisSredisca.post, P.PodpisSredisca.pridruzi

    def setUp(self):
        self.mapa = tempfile.mkdtemp(prefix="safeer-vozlisca-")
        self.addCleanup(shutil.rmtree, self.mapa, ignore_errors=True)
        p = mock.patch.object(link_krog, "_zasedeni_klici", [])
        p.start()
        self.addCleanup(p.stop)
        self.x, self.y, self.z = (Vozlisce(self, i) for i in "xyz")
        self.poti = {}
        self.k_a, self.k_b = (self.nov_kljuc(i) for i in "ab")
        self.a, self.b = (link_krog.id_iz_kljuca(k) for k in (self.k_a, self.k_b))
        with self.na(self.x):
            for v in (self.x, self.y, self.z):
                self.x.krog.dodaj(v.id, v.kljuc, v.ime, "linux", self.x.id)
            self.x.krog.dodaj(self.a, self.k_a, "A", "android", self.x.id)
        for v in (self.y, self.z):
            self.uskladi(self.x, v, preveri=False)
            v.polni.add(self.y.id)          # Y je clan ozjega kroga na drugih dveh
        self.x.polni.add(self.y.id)
        for v in (self.x, self.y, self.z):
            self.sredisce(v)

    def nov_kljuc(self, ime):
        k = _javni(self.mapa, ime)
        self.poti[k] = os.path.join(self.mapa, ime + ".pem")
        return k

    @contextlib.contextmanager
    def na(self, v):
        """Koda tece »na napravi v«: njen kljuc, krog in dovoljenja."""
        def polni():
            return {j: set(link_dostop.VSE_ZMOZNOSTI) for j in v.polni}

        with mock.patch.object(link_krog, "_pot_kljuca", return_value=os.path.join(v.mapa, v.ime + ".pem")), \
                mock.patch.object(link_krog, "_pot_kroga", return_value=v.krog.pot), \
                mock.patch.object(link_krog, "_mapa_nastavitev", return_value=v.mapa), \
                mock.patch.object(link_krog, "_javni", None), mock.patch.object(link_krog, "_krog", v.krog), \
                mock.patch.object(link_dostop, "_nalozen", side_effect=polni):
            yield v

    def sredisce(self, v):
        with self.na(v):
            v.hub = link_hub_streznik.Hub(odtis="ab" * 32, nas_id=v.id, pot_zetonov=os.path.join(v.mapa, "zetoni.json"))
            v.vrata = _streznik_na_zanki(self, v.hub, v.mapa)

    def uskladi(self, od, k, preveri=True):
        with self.na(od):
            krog = od.krog.json()
        with self.na(k):
            k.krog.zdruzi(krog, preveri_podpise=preveri)

    def dostavi(self, od, k, sporocila):
        with self.na(k):
            k.hub.obdelaj_soseda(od.id, LaznaPovezava(), sporocila[-1])

    def krogi(self, povezava):
        sporocila = [s for s in povezava.poslano if s.get("type") == "mesh.trust"]
        povezava.poslano.clear()
        return sporocila

    def uveljavi(self, od, k):
        """Sprememba, ki jo je na `od` naredil vmesnik: sredisce jo ob uveljavitvi kroga poslje sosedu `k`."""
        sosed = LaznaPovezava()
        with self.na(od):
            od.hub._sosedje[k.id] = sosed
            od.hub.uveljavi_krog()
            od.hub._sosedje.pop(k.id, None)
        return self.krogi(sosed)

    def prek(self, od, sred, do):
        """Umik z `od` pride na `sred`, ta ga sam poslje naprej na `do`."""
        naprej = LaznaPovezava()
        sporocila = self.uveljavi(od, sred)
        self.assertTrue(sporocila, "sosed ni dobil kroga")
        with self.na(sred):
            sred.hub._sosedje[do.id] = naprej
        self.dostavi(od, sred, sporocila)
        dalje = self.krogi(naprej)
        self.assertTrue(dalje, "srednji ni poslal naprej")
        self.dostavi(od, sred, sporocila)                    # isto se enkrat: nic novega, nic naprej
        with self.na(sred):
            sred.hub.uveljavi_krog()
            sred.hub._sosedje.pop(do.id, None)
        self.assertEqual(self.krogi(naprej), [])
        return dalje

    def vrne_se(self, od, k):
        """`k` se spet poveze z `od`: krog dobi ob vzpostavitvi sosedske povezave."""
        sosed = LaznaPovezava()
        with self.na(od):
            od.hub.dodaj_soseda(k.id, sosed, od.id)
            od.hub._sosedje.pop(k.id, None)
        self.dostavi(od, k, self.krogi(sosed))

    def dokaz(self, vezava, device_id, kljuc):
        podatki = "safeer-link-pair\n%s\n%s\n%s" % ("ab" * 32, vezava, device_id)
        return {"pubkey": kljuc, "proof": base64.b64encode(link_kripto.podpisi(self.poti[kljuc], podatki.encode())).decode()}

    def prijava_s_podpisom(self, v, pricakovano):
        """B se srediscu `v` prijavi s podpisom svojega kljuca."""
        self.vrata = v.vrata
        koda, izziv = self.post("/cast/auth/challenge", {"device_id": self.b}, pricakovano=0)
        if koda != 200:
            self.assertEqual(pricakovano, 401)
            return
        podpis = link_kripto.podpisi(self.poti[self.k_b], link_krog.podatki_za_podpis("ab" * 32, izziv["nonce"], self.b))
        self.post("/cast/auth/ticket", {"device_id": self.b, "nonce": izziv["nonce"],
                                        "signature": base64.b64encode(podpis).decode()}, pricakovano=pricakovano)

    def vpisi_b(self, po_qr, podpisana):
        """A na X povabi, B se pridruzi (QR ali koda), vpise kljuc in odpre povezavo. Vrne (zeton, povezava)."""
        if podpisana:
            self.x.polni.add(self.a)
        with self.na(self.x):
            self.vrata = self.x.vrata
            v = self.post("/cast/pair/qr/invite", {}, self.x.hub._nova_seja(self.a, self.k_a))
            if po_qr:
                zeton = self.pridruzi(v, self.b, self.k_b)
            else:
                p = self.post("/cast/pair/start", {"device_id": self.b, "name": "B"})["pair_id"]
                s = Spake2.odjemalec(v["pin"], self.b, link_hub_streznik.IDENTITETA_HUBA, b"ab" * 32, p.encode())
                o = self.post("/cast/pair/spake", {"pair_id": p, "device_id": self.b, "pb": s.sporocilo().hex()})
                cb = s.zakljuci(bytes.fromhex(o["pa"]))[1]
                zeton = self.post("/cast/pair/finish", {"pair_id": p, "device_id": self.b, "cb": cb.hex(),
                                                        **self.dokaz(p, self.b, self.k_b)})["token"]
            self.post("/cast/trust/enroll", {"name": "B", "platform": "android", "pubkey": self.k_b,
                                             **self.dokaz(zeton, self.b, self.k_b)}, zeton)
            self.assertEqual(bool(self.x.krog.vnos_z_podpisom(self.b)[1]) and self.x.krog.clan(self.b)["dodal"] == self.x.id,
                             podpisana)
            povezava = LaznaPovezava()
            povezava.podatki = {"id": self.b, "podpis": False, "izdano": time.time(), "stars": "",
                                "kljuc": self.x.hub._kljuc_naprave(self.b)}
            self.x.hub.obdelaj(povezava, _prijava(self.b, "B"))
            self.assertIs(self.x.hub.najdi(self.b).povezava, povezava)
        return zeton, povezava

    def odstrani_na(self, v, device_id, gosti=False, rezerva=False, hub="wss://127.0.0.1:8779/ws"):
        """Gumb »Odstrani« na `v`; `gosti`: vmesnik in sredisce sta v istem programu, sicer je vmesnik povezan na `hub`."""
        g = mock.MagicMock()
        g.streznik.hub = v.hub
        g.gostimo.return_value = True
        g.v_rezervi.return_value = rezerva
        most = mock.MagicMock(_hub_gostitelj=g if gosti or rezerva else None)
        most._hub.return_value = hub
        with self.na(v):
            L._odstrani_napravo(most, device_id)
        return [c.args[1] for c in most._odziv.call_args_list if c.args[0] == "odstranjeno"]

    def brez_dostopa(self, v, zeton, povezava=None):
        with self.na(v):
            self.assertIsNone(v.hub.naprava_zetona(zeton))
            self.assertEqual(v.hub.porok_zetona(zeton), "")
            self.assertIsNone(v.krog.clan_za_id(self.b))
            self.assertFalse(link_dostop.je_porok(self.b))
            if povezava is not None:
                self.assertIsNot(getattr(v.hub.najdi(self.b), "povezava", None), povezava)
            self.vrata = v.vrata
            self.post("/cast/trust/enroll", {"name": "B", "platform": "android", "pubkey": self.k_b,
                                             **self.dokaz(zeton, self.b, self.k_b)}, zeton, 401)
            self.prijava_s_podpisom(v, 401)

    def veljaven(self, v, zeton):
        with self.na(v):
            self.assertEqual(((v.hub.naprava_zetona(zeton) or ("",))[0], bool(v.krog.clan_za_id(self.b))), (self.b, True))

    def test_od_konca_do_konca(self):
        for po_qr in (True, False):
            for podpisana in (True, False):
                with self.subTest(po_qr=po_qr, podpisana=podpisana):
                    self.setUp()
                    zeton, povezava = self.vpisi_b(po_qr, podpisana)
                    self.x.polni.add(self.b)
                    self.uskladi(self.x, self.y)
                    self.uskladi(self.x, self.z)            # Z ima B, nato je nedosegljiv
                    with self.na(self.y):                   # brez podpisa Y B-ja sploh ne pozna (pot z nagrobnikom)
                        (self.assertIsNotNone if podpisana else self.assertIsNone)(self.y.krog.clan_za_id(self.b))
                    with self.na(self.x):
                        stari = self.x.krog.json()
                        self.assertTrue(link_dostop.je_porok(self.b))
                    with self.na(self.y):
                        self.assertTrue(self.y.krog.umakni(self.a, self.y.id))
                    self.dostavi(self.y, self.x, self.uveljavi(self.y, self.x))
                    self.veljaven(self.x, zeton)            # brez kaskade: odstranitev A ne odstrani B
                    self.assertEqual(self.odstrani_na(self.y, self.b), [{"id": self.b, "ok": True}])
                    sporocila = self.uveljavi(self.y, self.x)     # Y ni sredisce, na katerem je B vpisan
                    self.dostavi(self.y, self.x, sporocila)
                    self.brez_dostopa(self.x, zeton, povezava)
                    with self.na(self.x):                    # star krog z B ne vrne
                        self.x.krog.zdruzi(stari, preveri_podpise=True)
                    self.brez_dostopa(self.x, zeton)
                    self.x.krog = link_krog.Krog(self.x.krog.pot)      # zamenjava sredisca: vse iz shranjenega stanja
                    self.sredisce(self.x)
                    self.brez_dostopa(self.x, zeton)
                    self.vrne_se(self.x, self.z)             # Z se vrne
                    with self.na(self.z):
                        self.assertIsNone(self.z.krog.clan_za_id(self.b))
                        self.vrata = self.z.vrata
                        self.prijava_s_podpisom(self.z, 401)

    def test_umik_gre_prek_srednjega_vozlisca(self):
        for gosti in (False, True):
            with self.subTest(gosti=gosti):
                self.setUp()
                zeton, _ = self.vpisi_b(True, False)
                self.uskladi(self.x, self.y)
                self.uskladi(self.x, self.z)
                sosed = LaznaPovezava()
                if gosti:
                    self.y.hub._sosedje[self.x.id] = sosed
                self.assertEqual(self.odstrani_na(self.y, self.b, gosti), [{"id": self.b, "ok": True}])
                if gosti:                                    # sredisce v istem programu poslje takoj samo
                    poslano = self.krogi(sosed)
                    self.y.hub._sosedje.clear()
                    self.dostavi(self.y, self.x, poslano)
                    self.brez_dostopa(self.x, zeton)
                else:
                    self.dostavi(self.x, self.z, self.prek(self.y, self.x, self.z))
                    self.brez_dostopa(self.x, zeton)
                    with self.na(self.z):
                        self.assertIsNone(self.z.krog.clan_za_id(self.b))

    def test_kjer_odstranjevalec_nima_polnega_dostopa_naprava_ostane(self):
        zeton, _ = self.vpisi_b(True, False)
        self.uskladi(self.x, self.y)
        self.x.polni.discard(self.y.id)
        self.assertEqual(self.odstrani_na(self.y, self.b), [{"id": self.b, "ok": True}])
        self.dostavi(self.y, self.x, self.uveljavi(self.y, self.x))
        self.veljaven(self.x, zeton)

    def test_nedosegljivi_gosti_sam(self):
        """B se med odsotnostjo umika prijavi pri Z (Z ga se pozna); ko Z umik dobi, B izpade in ne pride nazaj na X."""
        zeton, _povezava = self.vpisi_b(True, True)
        self.uskladi(self.x, self.y)
        self.uskladi(self.x, self.z)
        self.assertEqual(self.odstrani_na(self.y, self.b), [{"id": self.b, "ok": True}])
        self.dostavi(self.y, self.x, self.uveljavi(self.y, self.x))
        with self.na(self.z):
            seja = self.z.hub._nova_seja(self.b, self.k_b)
            povezava = LaznaPovezava()
            povezava.podatki = {"id": self.b, "podpis": True, "izdano": time.time(), "stars": "", "kljuc": self.k_b}
            self.z.hub.obdelaj(povezava, _prijava(self.b, "B"))
            self.vrata = self.z.vrata
            self.post("/cast/trust/enroll", {"name": "B", "platform": "android", "pubkey": self.k_b,
                                             **self.dokaz(seja, self.b, self.k_b)}, seja)
        self.uskladi(self.z, self.x)                         # Z-jev stari krog na X ne vrne B
        self.brez_dostopa(self.x, zeton)
        self.vrne_se(self.x, self.z)
        self.brez_dostopa(self.z, seja, povezava)
        self.uskladi(self.z, self.x)
        self.brez_dostopa(self.x, zeton)

    def test_vabilo_in_prijava_umaknjenega_se_zapreta_po_sinhronizaciji(self):
        self.x.polni.add(self.a)
        with self.na(self.x):
            self.vrata = self.x.vrata
            v = self.post("/cast/pair/qr/invite", {}, self.x.hub._nova_seja(self.a, self.k_a))
            p = self.post("/cast/pair/start", {"device_id": self.b, "name": "B"})["pair_id"]
        self.uskladi(self.x, self.y)
        self.assertEqual(self.odstrani_na(self.y, self.a), [{"id": self.a, "ok": True}])
        self.dostavi(self.y, self.x, self.uveljavi(self.y, self.x))
        with self.na(self.x):
            self.assertNotIn(p, self.x.hub._prijave)
            self.vrata = self.x.vrata
            self.pridruzi(v, self.b, self.k_b, pricakovano=404)

    def test_sebe_sorodne_in_neznane_ne_odstrani(self):
        with self.na(self.y):
            self.y.krog.dodaj("safeer-os-y", self.y.kljuc, "y", "linux", self.y.id)
        for i in (self.y.id, "safeer-os-y", "telefon-1", ""):
            with self.subTest(id=i):
                self.assertEqual(self.odstrani_na(self.y, i), [{"id": i, "ok": False}])
        with self.na(self.y):
            self.assertIsNotNone(self.y.krog.clan_za_id(self.y.id))

    def test_vec_id_jev_istega_kljuca_gre_hkrati(self):
        self.vpisi_b(True, True)
        with self.na(self.x):
            self.x.krog.dodaj(self.b + "-os", self.k_b, "B os", "android", self.x.id)
            self.x.krog.dodaj("telefon-b", self.k_b, "B staro", "android", self.x.id)
        self.uskladi(self.x, self.y, preveri=False)
        self.assertEqual(self.odstrani_na(self.y, "telefon-b"), [{"id": "telefon-b", "ok": True}])
        self.dostavi(self.y, self.x, self.uveljavi(self.y, self.x))
        for v in (self.y, self.x):
            with self.na(v):
                for i in (self.b, self.b + "-os", "telefon-b"):
                    self.assertIsNone(v.krog.clan_za_id(i), (v.ime, i))

    def test_umik_s_ponarejenim_podpisnikom_ne_velja(self):
        """Umik v imenu Y (poln dostop), podpisan z drugim kljucem, na X ne odstrani nikogar."""
        zeton, _ = self.vpisi_b(True, False)
        ob = round(time.time() + 1, 3)
        podpis = base64.b64encode(link_kripto.podpisi(self.poti[self.k_a], link_krog.podatki_umika(self.b, ob, self.y.id)))
        with self.na(self.x):
            self.x.krog.zdruzi({"umiki": {self.b: {"umaknjeno": ob, "umaknil": self.y.id, "podpis": podpis.decode()}}},
                               preveri_podpise=True)
        self.veljaven(self.x, zeton)

    def test_brez_gostovanja_sporocilo_ne_obljublja_drugih(self):
        for rezerva, hub in ((True, "wss://127.0.0.1:8779/ws"), (False, "wss://192.168.1.5:8779/ws"), (False, "")):
            with self.subTest(rezerva=rezerva, hub=hub):
                self.setUp()
                self.vpisi_b(True, True)
                self.uskladi(self.x, self.y)
                self.assertEqual(self.odstrani_na(self.y, self.b, rezerva=rezerva, hub=hub),
                                 [{"id": self.b, "ok": True, "tukaj": True}])

    def test_most_strani_vodi_do_odstranitve(self):
        most = mock.MagicMock()
        most._v_ozadju = lambda f: f()
        rezultat = mock.Mock()
        rezultat.to_string.return_value = json.dumps({"t": safeer_link.ZETON_MOSTU, "m": "odstraniNapravo", "a": ["n-1"]})
        L._na_sporocilo(most, None, rezultat)
        most._odstrani_napravo.assert_called_once_with("n-1")

    def vzdevki_lastnega_kljuca(self, stevilka):
        """A (brez dostopa) si sam umakne odvecni imeni in ostane clan: novo ime iz kljuca, ki ga ni bilo, in staro ime."""
        ime = "%s-z%d" % (self.a, stevilka)
        podpis = base64.b64encode(link_kripto.podpisi(self.poti[self.k_a], link_krog.podatki_umika(ime, 1.0, self.a)))
        self.x.krog.zdruzi({"umiki": {ime: {"umaknjeno": 1.0, "umaknil": self.a, "podpis": podpis.decode()}}},
                           preveri_podpise=True)
        self.assertIn(ime, self.x.krog.umiki)
        self.x.krog.dodaj("staro-%d" % stevilka, self.k_a, "A", "android", self.x.id)
        self.assertTrue(self.x.krog.umakni("staro-%d" % stevilka, self.a))
        self.assertIsNotNone(self.x.krog.clan_za_id(self.a))

    def test_clan_brez_dostopa_z_vedno_novimi_imeni_ne_zapira_prijav(self):
        with self.na(self.x):
            self.vrata = self.x.vrata
            self.vzdevki_lastnega_kljuca(1)
            time.sleep(0.02)
            v = self.post("/cast/pair/qr/invite", {}, self.x.hub._nova_seja(self.y.id, self.y.kljuc))
            p = self.post("/cast/pair/start", {"device_id": self.b, "name": "B"})["pair_id"]
            self.vzdevki_lastnega_kljuca(2)
            self.x.hub.preklici_umaknjene()
            self.assertIn(p, self.x.hub._prijave)
            self.pridruzi(v, self.b, self.k_b)

    def test_clan_brez_dostopa_z_istim_imenom_vedno_znova_ne_zapira_prijav(self):
        def umik(cas):   # star datum: A ostane clan, `videno` pa se ob vsakem novejsem nagrobniku obnovi
            ime = self.a + "-z"
            podpis = base64.b64encode(link_kripto.podpisi(self.poti[self.k_a], link_krog.podatki_umika(ime, cas, self.a)))
            self.x.krog.zdruzi({"umiki": {ime: {"umaknjeno": cas, "umaknil": self.a, "podpis": podpis.decode()}}},
                               preveri_podpise=True)
            self.assertEqual(self.x.krog.umiki[ime]["umaknjeno"], cas)
        with self.na(self.x):
            self.vrata = self.x.vrata
            umik(1.0)
            time.sleep(0.02)
            p = self.post("/cast/pair/start", {"device_id": self.b, "name": "B"})["pair_id"]
            umik(2.0)
            self.x.hub.preklici_umaknjene()
            self.assertIn(p, self.x.hub._prijave)

    def test_odstranitev_po_starem_umiku_imena_se_vedno_zapre_prijavo(self):
        with self.na(self.x):
            self.vrata = self.x.vrata
            self.vzdevki_lastnega_kljuca(1)
            time.sleep(0.02)
            p = self.post("/cast/pair/start", {"device_id": self.b, "name": "B"})["pair_id"]
            self.assertTrue(self.x.krog.umakni(self.a, self.x.id))
            self.x.hub.preklici_umaknjene()
            self.assertNotIn(p, self.x.hub._prijave)

    def test_seznam_nedosegljivih(self):
        self.vpisi_b(True, False)
        with self.na(self.x):
            most = mock.MagicMock(naprave_vse=[{"id": self.y.id}])
            seznam = {n["id"]: n for n in L._nedosegljive(most)}
            self.assertEqual(sorted(seznam), sorted([self.z.id, self.a, self.b]))
            self.assertIn("dostop", seznam[self.b])
            self.assertEqual(seznam[self.b]["imeKrog"], "B")


class StranPonudiOdstranitev(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "ni node")
    def test_gumb_na_plosci_naprave(self):
        n = STRAN.NAPRAVE
        s = STRAN._stran([["__most", {}], ["naprave", n], ["__nastavi", "gumbOdstrani", "hidden", True], ["__odpri", n[0]],
                          ["__klik", "gumbOdstrani"], ["__klik", "gumbOdstrani"]])
        self.assertFalse(s[2]["gumbOdstrani"]["skrit"])
        self.assertEqual(s[3]["klici"], [], "prvi pritisk samo vprasa")
        self.assertEqual(s[4]["klici"], [["odstrani", "n-tel"]])

    @unittest.skipUnless(shutil.which("node"), "ni node")
    def test_potrditev_pokaze_ime_iz_kroga(self):
        """Ime v seznamu poslje sosed; potrditev pove, koga bo krog res odstranil (brez vnosa v krogu: id)."""
        for imeKrog, pricakovano in (("Televizor", "Televizor"), ("", "n-tel")):
            with self.subTest(imeKrog=imeKrog):
                n = [dict(STRAN.NAPRAVE[0], ime="gostov telefon", imeKrog=imeKrog), STRAN.NAPRAVE[1]]
                s = STRAN._stran([["__most", {}], ["naprave", n], ["__odpri", n[0]], ["__klik", "gumbOdstrani"]])
                besedilo = s[2]["gumbOdstrani"]["besedilo"]
                self.assertIn(pricakovano, besedilo)
                self.assertNotIn("gostov telefon", besedilo)

    @unittest.skipUnless(shutil.which("node"), "ni node")
    def test_odstranjena_samo_tukaj(self):
        s = STRAN._stran([["__most", {}], ["naprave", STRAN.NAPRAVE], ["odstranjeno", {"id": "n-izg", "ok": True, "tukaj": True}]])
        self.assertIn("samo tukaj", s[1]["opombaOdstranjena"]["besedilo"])

    @unittest.skipUnless(shutil.which("node"), "ni node")
    def test_nedosegljiva_je_v_seznamu_in_izid_se_pove(self):
        n = STRAN.NAPRAVE
        s = STRAN._stran([["__most", {}], ["naprave", n], ["odstranjeno", {"id": "n-izg", "ok": True}]])
        self.assertIn("Izgubljeni", s[0]["seznamNaprav"]["vsebina"])
        self.assertFalse(s[1]["opombaOdstranjena"]["skrit"])
        self.assertIn("odstranjena", s[1]["opombaOdstranjena"]["besedilo"])


if __name__ == "__main__":
    unittest.main()
