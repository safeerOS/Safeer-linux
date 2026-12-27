"""Umik clana kroga v vseh kombinacijah: cas vpisa, podpis vpisa, pot in ura naprave."""
import contextlib
import json
import math
import os
import shutil
import subprocess
import tempfile
import time
import types
import unittest
from unittest import mock

from core import link_dostop, link_kripto, link_krog

OPENSSL = shutil.which("openssl") or ""   # polna pot (Suricode 16. 12. 2026)


class _Kljuc:
    def __init__(self, mapa):
        self.pem = os.path.join(mapa, "k%d.pem" % len(os.listdir(mapa)))
        if not OPENSSL:
            raise unittest.SkipTest("openssl ni na PATH")
        subprocess.run([OPENSSL, "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", self.pem],
                       check=True, capture_output=True)
        der = subprocess.run([OPENSSL, "pkey", "-in", self.pem, "-pubout", "-outform", "DER"],
                             check=True, capture_output=True).stdout
        import base64
        self.javni = base64.b64encode(der).decode("ascii")
        self.id = link_krog.id_iz_kljuca(self.javni)

    def podpisi(self, podatki):
        import base64
        return base64.b64encode(link_kripto.podpisi(self.pem, podatki)).decode("ascii")


class Matrika(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mapa = tempfile.mkdtemp(prefix="safeer-matrika-")
        cls.o = _Kljuc(cls.mapa)          # drug veljaven clan
        cls.b = _Kljuc(cls.mapa)          # naprava, ki jo umikamo

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.mapa, ignore_errors=True)

    def setUp(self):
        # Umik druge naprave velja samo od naprave s polnim dostopom (test_link_podpis_sredisca.UmikSamoSPolnimDostopom).
        p = mock.patch.object(link_dostop, "je_porok", return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def _krog(self, zdaj):
        k = link_krog.Krog()
        jaz = link_krog.id_iz_kljuca(link_krog.javni_kljuc_b64())
        k.dodaj(jaz, link_krog.javni_kljuc_b64(), "Jaz", "linux", jaz, dodano=zdaj - 1000)
        k.dodaj(self.o.id, self.o.javni, "O", "tv", jaz, dodano=zdaj - 900)
        k.zdruzi({"clani": {self.b.id: {"kljuc": self.b.javni, "ime": "B", "platforma": "tv",
                                        "dodano": zdaj - 800, "dodal": self.o.id}}})
        return k, jaz

    def _vnos(self, dodano, podpis):
        v = {"kljuc": self.b.javni, "ime": "B", "platforma": "tv", "dodano": dodano}
        podatki = lambda dodal: link_krog.podatki_clana(self.b.id, self.b.javni, "tv", dodano, dodal)  # noqa: E731
        if podpis == "brez":
            v["dodal"] = self.o.id
        elif podpis == "ponarejen":
            v["dodal"], v["podpis"] = "n-ffffffffffffffff", self.b.podpisi(podatki("n-ffffffffffffffff"))
        elif podpis == "sam":
            v["dodal"], v["podpis"] = self.b.id, self.b.podpisi(podatki(self.b.id))
        else:
            v["dodal"], v["podpis"] = self.o.id, self.o.podpisi(podatki(self.o.id))
        return v

    def test_matrika(self):
        zdaj = time.time()
        for dodano in (zdaj - 100, zdaj + 9 * 365 * 86400, link_krog.NAJVEC_CAS):
            for podpis in ("brez", "ponarejen", "sam", "drug"):
                for pot in ("trust.update", "mesh.trust"):
                    for ura in (1000.0, None):
                        with self.subTest(dodano=dodano, podpis=podpis, pot=pot, ura=ura):
                            self._celica(zdaj, dodano, podpis, pot, ura)

    def _celica(self, zdaj, dodano, podpis, pot, ura):
        k, jaz = self._krog(zdaj)
        k.zdruzi({"clani": {self.b.id: self._vnos(dodano, podpis)}}, preveri_podpise=(pot == "mesh.trust"))
        potrjen = podpis == "drug" and k.clani[self.b.id]["dodano"] == dodano

        # Nalaganje z diska ne spremeni vpisa (tudi z uro 1970).
        pot_d = os.path.join(self.mapa, "krog.json")
        with open(pot_d, "w", encoding="utf-8") as d:
            json.dump(k.json(), d)
        # Samo ura modula link_krog (ne globalni time.time, ki ga berejo tudi niti drugih preizkusov).
        ura_p = (mock.patch.object(link_krog, "time", types.SimpleNamespace(time=lambda: ura)) if ura
                 else contextlib.nullcontext())
        with ura_p:
            k2 = link_krog.Krog(pot_d)
        self.assertEqual(k2.clani[self.b.id]["dodano"], k.clani[self.b.id]["dodano"])

        # Oddaljen podpisan umik (drug clan, zdaj) velja, razen za vpis, ki ga je potrdil drug clan in je novejsi
        # (prava vrnitev - model zaupanja: clan, ki podpise vpis, ga lahko vrne).
        k3, _ = self._krog(zdaj)
        k3.zdruzi({"clani": {self.b.id: self._vnos(dodano, podpis)}}, preveri_podpise=(pot == "mesh.trust"))
        ob = zdaj
        umik = {"umaknjeno": ob, "umaknil": self.o.id,
                "podpis": self.o.podpisi(link_krog.podatki_umika(self.b.id, ob, self.o.id))}
        k3.zdruzi({"umiki": {self.b.id: umik}}, preveri_podpise=True)
        if potrjen and dodano > ob:
            self.assertTrue(k3.je_clan(self.b.id))
        else:
            self.assertFalse(k3.je_clan(self.b.id))

        # Lokalni umik velja in to tudi pove (potrjen vpis na sami meji: umik bi jo presegel - glasna zavrnitev);
        # ponovna seznanitev potem dela.
        if potrjen and dodano >= link_krog.NAJVEC_CAS:
            self.assertFalse(k.umakni(self.b.id, jaz))
            self.assertTrue(k.je_clan(self.b.id))
            return
        with ura_p:
            self.assertTrue(k.umakni(self.b.id, jaz))
        self.assertFalse(k.je_clan(self.b.id))
        umaknjen = k.umaknjen_ob(self.b.id)
        self.assertIsNotNone(umaknjen)
        k.dodaj(self.b.id, self.b.javni, "B", "tv", jaz, dodano=max(time.time(), umaknjen + 0.001))
        self.assertTrue(k.je_clan(self.b.id))

    def test_vpis_enak_casu_umika_ne_vrne_naprave(self):
        zdaj = time.time()
        k, jaz = self._krog(zdaj)
        self.assertTrue(k.umakni(self.b.id, jaz))
        t = k.umaknjen_ob(self.b.id)
        for preveri in (False, True):
            k.zdruzi({"clani": {self.b.id: {"kljuc": self.b.javni, "ime": "B", "platforma": "tv",
                                            "dodano": t, "dodal": self.o.id}}}, preveri_podpise=preveri)
            self.assertFalse(k.je_clan(self.b.id))

    def test_nepodpisan_vnos_ne_izbrise_potrditve(self):
        zdaj = time.time()
        k, _ = self._krog(zdaj)
        k.zdruzi({"clani": {self.b.id: self._vnos(zdaj - 50, "drug")}}, preveri_podpise=True)
        self.assertTrue(k._potrjen(k.clani[self.b.id]))
        k.zdruzi({"clani": {self.b.id: self._vnos(zdaj - 49.999, "brez")}})
        self.assertTrue(k._potrjen(k.clani[self.b.id]))
        star = zdaj - 100
        k.zdruzi({"umiki": {self.b.id: {"umaknjeno": star, "umaknil": self.o.id, "podpis": self.o.podpisi(
            link_krog.podatki_umika(self.b.id, star, self.o.id))}}}, preveri_podpise=True)
        self.assertTrue(k.je_clan(self.b.id))

    def test_najvecji_float_se_da_umakniti(self):
        import sys
        zdaj = time.time()
        k, jaz = self._krog(zdaj)
        k.zdruzi({"clani": {self.b.id: self._vnos(sys.float_info.max, "drug")}}, preveri_podpise=True)
        k.umakni(self.b.id, jaz)
        self.assertFalse(k.je_clan(self.b.id))

    def test_preimenovanje_na_meji_pove_resnico(self):
        zdaj = time.time()
        k, _ = self._krog(zdaj)
        k.zdruzi({"clani": {self.b.id: dict(self._vnos(zdaj - 800, "brez"), ime="X",
                                            imenovano=link_krog.NAJVEC_CAS)}}, lokalno=True)   # z diska
        # Cas nad mejo bi ob ponovnem zagonu in pri sosedih izgubil prednost: preimenovanje se glasno zavrne.
        self.assertFalse(k.preimenuj(self.b.id, "Novo", link_krog.NAJVEC_CAS + 0.001))
        self.assertEqual(k.clani[self.b.id]["ime"], "X")

    def test_umik_ob_nic_ne_pokvari_zapisa(self):
        zdaj = time.time()
        k, _ = self._krog(zdaj)
        k.zdruzi({"umiki": {self.b.id: {"umaknjeno": 0.0, "umaknil": "x"}}}, lokalno=True)
        self.assertIn(self.b.id, self._znova(k).clani)
        # Pod 3-decimalno locljivostjo (Gemini 1.0.144): znizan `dodano` bi bil negativen in zapis bi izginil.
        k.zdruzi({"umiki": {self.b.id: {"umaknjeno": 0.0005, "umaknil": "x"}}}, lokalno=True)
        self.assertIn(self.b.id, self._znova(k).clani)

    def test_potrjena_vrnitev_ob_casu_umika_odstrani_nadgrobnik(self):
        zdaj = time.time()
        k, jaz = self._krog(zdaj)
        self.assertTrue(k.umakni(self.b.id, jaz))
        t = k.umaknjen_ob(self.b.id)
        k.zdruzi({"clani": {self.b.id: self._vnos(t, "drug")}}, preveri_podpise=True)
        self.assertTrue(k.je_clan(self.b.id))
        self.assertNotIn(self.b.id, k.umiki)
        self.assertTrue(self._znova(k).je_clan(self.b.id))

    def test_odhod_naprave_jo_umakne(self):
        """Naprava, ki sama zapusti Link, je umaknjena tudi z nepotrjenim casom vpisa na meji."""
        from core import link_hub_streznik as lhs
        zdaj = time.time()
        k, _ = self._krog(zdaj)
        k.zdruzi({"clani": {self.b.id: self._vnos(link_krog.NAJVEC_CAS - 0.0005, "brez")}})
        hub = lhs.Hub(odtis="aa" * 32, nas_id="hub-a")
        with mock.patch.object(lhs.link_krog, "krog", return_value=k), \
                mock.patch.object(lhs.Hub, "naprava_zetona", return_value=(self.b.id,)):
            self.assertEqual(hub.odidi("z"), [self.b.id])
        self.assertFalse(k.je_clan(self.b.id))
        self.assertLess(k.umaknjen_ob(self.b.id), zdaj + 3600)

    def test_ime_potrjenega_vpisa_se_ne_zaklene(self):
        """Nepotrjen vnos z istim kljucem sme potrjenemu vpisu prinesti novejse ime, a ne casa imena v prihodnosti."""
        zdaj = time.time()
        k, _ = self._krog(zdaj)
        k.zdruzi({"clani": {self.b.id: self._vnos(zdaj - 700, "drug")}}, preveri_podpise=True)
        self.assertTrue(k._potrjen(k.clani[self.b.id]))
        k.zdruzi({"clani": {self.b.id: dict(self._vnos(zdaj - 700, "brez"), ime="Tuje", imenovano=link_krog.NAJVEC_CAS)}},
                 preveri_podpise=True)
        self.assertNotEqual(k.clani[self.b.id]["ime"], "Tuje")
        self.assertTrue(k.preimenuj(self.b.id, "Moje"))
        k.zdruzi({"clani": {self.b.id: dict(self._vnos(zdaj - 700, "brez"), ime="Novo", imenovano=time.time() + 5)}},
                 preveri_podpise=True)
        self.assertEqual(k.clani[self.b.id]["ime"], "Novo")

    def test_odhod_pove_resnico(self):
        """Ce umik ne uspe (potrjen vpis na meji), odhod naprave tega ne javi kot uspeh."""
        from core import link_hub_streznik as lhs
        zdaj = time.time()
        k, _ = self._krog(zdaj)
        k.zdruzi({"clani": {self.b.id: self._vnos(link_krog.NAJVEC_CAS - 0.0005, "drug")}}, preveri_podpise=True)
        self.assertTrue(k.je_clan(self.b.id))
        hub = lhs.Hub(odtis="aa" * 32, nas_id="hub-a")
        with mock.patch.object(lhs.link_krog, "krog", return_value=k), \
                mock.patch.object(lhs.Hub, "naprava_zetona", return_value=(self.b.id,)):
            self.assertEqual(hub.odidi("z"), [])

    def _znova(self, k):
        """Krog po ponovnem zagonu (z diska)."""
        pot = os.path.join(self.mapa, "cikel.json")
        with open(pot, "w", encoding="utf-8") as d:
            json.dump(k.json(), d)
        return link_krog.Krog(pot)

    def test_cikel_dodaj_umakni_znova(self):
        """Dva kroga (lokalni in oddaljen) in lokalni po ponovnem zagonu se po vsakem koraku ujemajo; vsak korak
        uspe povsod ali se glasno zavrne."""
        zdaj = time.time()
        for zacetek in (zdaj, link_krog.NAJVEC_CAS - 0.0005):
            for podpis in ("brez", "drug"):
                with self.subTest(zacetek=zacetek, podpis=podpis):
                    k, jaz = self._krog(zdaj)
                    dalec, _ = self._krog(zdaj)
                    k.zdruzi({"clani": {self.b.id: self._vnos(zacetek, podpis)}}, preveri_podpise=True)
                    dalec.zdruzi(k.json())
                    for _ in range(2):
                        ok = k.umakni(self.b.id, jaz)
                        self.assertEqual(ok, not k.je_clan(self.b.id))
                        dalec.zdruzi(k.json())
                        for drug in (dalec, self._znova(k)):
                            self.assertEqual(drug.je_clan(self.b.id), k.je_clan(self.b.id))
                        if not ok:
                            break
                        umaknjen = k.umaknjen_ob(self.b.id)
                        dodano = max(time.time(), umaknjen + 0.001)
                        vpisan = k.dodaj(self.b.id, self.b.javni, "B", "tv", jaz, dodano=dodano)
                        self.assertEqual(vpisan, k.je_clan(self.b.id))
                        dalec.zdruzi(k.json())
                        for drug in (dalec, self._znova(k)):
                            self.assertEqual(drug.je_clan(self.b.id), k.je_clan(self.b.id))
                        if not vpisan:
                            break

    def test_nepotrjen_cas_ne_pripelje_do_meje(self):
        """Nepotrjen vpis blizu meje: umik in ponovna seznanitev uspeta dvakrat, potrjen vpis ostane umakljiv."""
        zdaj = time.time()
        pol = link_krog.NAJVEC_CAS / 2
        for zacetek in (link_krog.NAJVEC_CAS - 0.0025, link_krog.NAJVEC_CAS - 0.002, link_krog.NAJVEC_CAS - 0.001,
                        pol - 0.002, pol - 0.0005, pol + 0.0005):
            with self.subTest(zacetek=zacetek):
                k, jaz = self._krog(zdaj)
                k.zdruzi({"clani": {self.b.id: self._vnos(zacetek, "brez")}}, preveri_podpise=True)
                for _ in range(2):
                    self.assertTrue(k.umakni(self.b.id, jaz))
                    dodano = max(time.time(), k.umaknjen_ob(self.b.id) + 0.001)
                    self.assertTrue(k.dodaj(self.b.id, self.b.javni, "B", "tv", jaz, dodano=dodano))
                self.assertTrue(k.umakni(self.b.id, jaz))

    @staticmethod
    def _na_tri_decimalke(o):
        """Zapis kot na Androidu (JsonLahki.stevilo: casi na 3 decimalke)."""
        if isinstance(o, dict):
            return {k: (float("%.3f" % v) if k in ("dodano", "umaknjeno", "imenovano") and isinstance(v, float)
                        else Matrika._na_tri_decimalke(v)) for k, v in o.items()}
        return o

    def test_umik_nepotrjenega_prezivi_zapis_na_tri_decimalke(self):
        """Nepotrjen vpis nad polovico meje: po umiku in zapisu na 3 decimalke (Android) naprava ostane umaknjena."""
        zdaj = time.time()
        for zacetek in (6e11, link_krog.NAJVEC_CAS - 0.0005):
            with self.subTest(zacetek=zacetek):
                k, jaz = self._krog(zdaj)
                k.zdruzi({"clani": {self.b.id: self._vnos(zacetek, "brez")}}, preveri_podpise=True)
                dalec, _ = self._krog(zdaj)
                dalec.zdruzi(k.json())
                self.assertTrue(k.umakni(self.b.id, jaz))
                dalec.zdruzi(k.json(), preveri_podpise=True)
                for krog in (k, dalec):
                    self.assertFalse(krog.je_clan(self.b.id))
                    zapis = self._na_tri_decimalke(krog.json())
                    c, u = zapis["clani"].get(self.b.id), zapis["umiki"][self.b.id]
                    # Android ob nalaganju (zdruzi brez varujUmike) vrne clana, ce dodano >= umaknjeno.
                    self.assertTrue(c is None or c["dodano"] < u["umaknjeno"], (c, u))
                # Odmev soseda s staro logiko (dodano = nextafter(umik)) ne pokvari zapisa - tudi s ponarejenim ali
                # lastnim podpisom naprave (pregled Gemini 1.0.144: podpis, ki ga ne potrdi drug clan, ne velja).
                ob = k.umaknjen_ob(self.b.id)
                for vrsta in ("brez", "ponarejen", "sam"):
                    for cas in (math.nextafter(ob, -math.inf), ob - 0.0001):
                        for preveri in (True, False):
                            odmev = dict(self._vnos(cas, vrsta))
                            k.zdruzi({"clani": {self.b.id: odmev}}, preveri_podpise=preveri)
                            zapis = self._na_tri_decimalke(k.json())
                            c, u = zapis["clani"].get(self.b.id), zapis["umiki"][self.b.id]
                            self.assertTrue(c is None or c["dodano"] < u["umaknjeno"], ("odmev", vrsta, preveri, c, u))

    def test_ime_podpisanega_vnosa_se_ne_zaklene(self):
        """Veljavno podpisan vnos z istim casom ne prinese casa imena v prihodnosti (ime ni v podpisu)."""
        zdaj = time.time()
        k, _ = self._krog(zdaj)
        k.zdruzi({"clani": {self.b.id: self._vnos(zdaj - 700, "drug")}}, preveri_podpise=True)
        tuj = dict(self._vnos(zdaj - 700, "drug"), ime="Tuje", imenovano=link_krog.NAJVEC_CAS)
        k.zdruzi({"clani": {self.b.id: tuj}},
                 preveri_podpise=True)
        self.assertNotEqual(k.clani[self.b.id]["ime"], "Tuje")
        self.assertTrue(k.preimenuj(self.b.id, "Moje"))

    def test_odhod_z_aliasom_na_meji_pove_resnico(self):
        """Ce naprava z zetonom ostane v krogu, je odhod zavrnjen, tudi ce je odsel njen alias (enako kot Android)."""
        from core import link_hub_streznik as lhs
        zdaj = time.time()
        k, _ = self._krog(zdaj)
        alias = self.b.id + "-os"
        dodano = link_krog.NAJVEC_CAS - 0.0005
        podatki = link_krog.podatki_clana(alias, self.b.javni, "tv", dodano, self.o.id)
        k.zdruzi({"clani": {alias: {"kljuc": self.b.javni, "ime": "B", "platforma": "tv", "dodano": dodano,
                                    "dodal": self.o.id, "podpis": self.o.podpisi(podatki)}}}, preveri_podpise=True)
        self.assertTrue(k.je_clan(alias) and k.je_clan(self.b.id))
        hub = lhs.Hub(odtis="aa" * 32, nas_id="hub-a")
        with mock.patch.object(lhs.link_krog, "krog", return_value=k), \
                mock.patch.object(lhs.Hub, "naprava_zetona", return_value=(alias,)):
            self.assertEqual(hub.odidi("z"), [])


if __name__ == "__main__":
    unittest.main()
