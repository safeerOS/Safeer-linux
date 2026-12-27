"""Seznanitev s kodo naprave (11. 10. 2026, lastnik: »vsaka naprava se lahko spari z vsako napravo«).

Naprava, ki se prijavlja, pokaze poleg QR kode se svojo 6-mestno kodo (ista prijava s QR kodo, Hub dobi samo SHA-256
kode). Clan Linka jo vpise v »Vpiši kodo z druge naprave« in s tem napravo dovoli. Tukaj: Hub (iskanje po kodi,
omejitev ugibanja, stari odjemalci brez kode), odjemalec (link_hub.zacni_qr, odobri_kodo).
"""
import hashlib
import hmac
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

from core import link_hub, link_hub_streznik, spake2


def _zacasni_hubi(stevilo):
    """Hubi za preizkus na nakljucnih vratih, z zacasnim potrdilom in zetoni - nikoli v pravih nastavitvah
    uporabnika in nikoli na privzetih vratih (11. 10. 2026 so prvi preizkusi zapisali zetone v pravi
    ~/.config/safeer-browser/hub-zetoni.json; odstranjeno)."""
    mapa = tempfile.mkdtemp(prefix="safeer-koda-")
    zaplate = [mock.patch.object(link_hub, "NASTAVITVE_MAPA", mapa),
               mock.patch.object(link_hub_streznik, "PRIVZETA_VRATA", 0),
               mock.patch.object(link_hub_streznik.HubStreznik, "_ze_gosti_lokalno", staticmethod(lambda: False)),
               mock.patch.object(link_hub_streznik, "_na_privzetih_vratih_ze_tece_hub", lambda *a, **k: False)]
    for z in zaplate:
        z.start()
    hubi = []
    for i in range(stevilo):
        h = link_hub_streznik.HubStreznik(tls_mapa=mapa + "/tls%d" % i)
        if not h.zazeni():
            break
        hubi.append(h)

    def pospravi():
        for h in hubi:
            h.ustavi()
        for z in zaplate:
            z.stop()
        shutil.rmtree(mapa, ignore_errors=True)
    if len(hubi) != stevilo:
        pospravi()
        raise unittest.SkipTest("huba ni bilo mogoce zagnati")
    return hubi, pospravi


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


class Naprava:
    """Naprava, ki pokaze kodo: tako kot Mobile (IzzivKode) odgovarja na izzive sredisca."""

    def __init__(self, hub, koda, dev="n-nov", prevzem="p" * 24):
        self.hub, self.dev, self.prevzem = hub, dev, prevzem
        self.s = spake2.Spake2.odjemalec(koda, dev, "safeer-link-hub", hub.odtis.encode(), dev.encode())
        self.qr_id, napaka = hub.zacni_qr(dev, "Nov racunalnik", "linux", _sha("dolga-skrivnost-qr"), prevzem,
                                          self.s.sporocilo().hex())
        assert napaka is None, napaka
        self._konec = threading.Event()
        threading.Thread(target=self._odgovarjaj, daemon=True).start()

    def _odgovarjaj(self):
        videni = None
        while not self._konec.wait(0.01):
            r = self.hub.qr_izziv(self.qr_id, self.dev, self.prevzem, "")
            if r and r[0] != videni:
                videni = r[0]
                cb = self.s.zakljuci(r[0])[1]
                if self.s.preveri(r[1]):
                    self.hub.qr_izziv(self.qr_id, self.dev, self.prevzem, cb.hex())

    def ustavi(self):
        self._konec.set()


class HubKodaNaprave(unittest.TestCase):
    def setUp(self):
        self.hub = link_hub_streznik.Hub(odtis="ab" * 32)
        self.ura = [1000.0]
        self.hub.ura = lambda: self.ura[0]
        self.hub.cakanje_kode_s = 30.0       # prava koda konca takoj; PBKDF2 na pocasnem racunalniku traja vec sekund
        self.naprava = Naprava(self.hub, "123456")
        self.addCleanup(self.naprava.ustavi)
        self.qr_id = self.naprava.qr_id

    def test_qr_id_je_hex_kot_ga_sprejme_android(self):
        # Safeer na Androidu (QrPrijavaActivity.razcleni) sprejme samo qr_id [0-9a-f]{8,64}; base64url
        # (npr. »4gWc_ZSzSkse2-Bh«) je telefon zavrnil z »Ta koda ni koda za prijavo v Safeer« (12. 10. 2026).
        self.assertRegex(self.qr_id, r"^[0-9a-f]{8,64}$")

    def test_clan_dovoli_s_kodo_brez_qr_id(self):
        podatki, napaka = self.hub.qr_podatki("", "123456")
        self.assertEqual((podatki or {}).get("name"), "Nov racunalnik", napaka)
        podatki, napaka = self.hub.odobri_qr("", "123456", "n-telefon", link_hub_streznik.ZASLON)
        self.assertIsNone(napaka)
        stanje, zeton = self.hub.prevzemi_qr(self.qr_id, "n-nov", "p" * 24)
        self.assertEqual(stanje, "odobreno")
        self.assertTrue(zeton)

    def test_qr_deluje_kot_prej(self):
        podatki, napaka = self.hub.odobri_qr(self.qr_id, "dolga-skrivnost-qr", "n-telefon", link_hub_streznik.ZASLON)
        self.assertIsNone(napaka)
        # Koda ni skrivnost QR in obratno: dolga skrivnost brez qr_id ni koda.
        self.assertEqual(self.hub.odobri_qr("", "dolga-skrivnost-qr", "n-telefon", link_hub_streznik.ZASLON)[1], "qr_ne_obstaja")

    def test_napacna_koda_in_ista_naprava(self):
        self.hub.cakanje_kode_s = 0.2
        self.assertEqual(self.hub.odobri_qr("", "654321", "n-telefon", link_hub_streznik.ZASLON), (None, "qr_ne_obstaja"))
        self.assertEqual(self.hub.odobri_qr("", "12345", "n-telefon", link_hub_streznik.ZASLON), (None, "qr_ne_obstaja"))
        self.hub.cakanje_kode_s = 30.0
        self.assertEqual(self.hub.odobri_qr("", "123456", "n-nov")[1], "ista_naprava")

    def test_ugibanje_je_omejeno(self):
        self.hub.cakanje_kode_s = 0.05
        for i in range(link_hub_streznik.NAJVEC_KODA_NAPAK):
            self.assertEqual(self.hub.odobri_qr("", "%06d" % (900000 + i), "n-telefon", link_hub_streznik.ZASLON)[1], "qr_ne_obstaja")
        # Tudi prava koda zdaj caka: ugibalec ne ve, ali je zadel.
        self.assertEqual(self.hub.odobri_qr("", "123456", "n-telefon", link_hub_streznik.ZASLON)[1], "prevec_poskusov")
        self.ura[0] += 61
        self.hub.cakanje_kode_s = 30.0
        self.assertIsNone(self.hub.odobri_qr("", "123456", "n-telefon", link_hub_streznik.ZASLON)[1])

    def test_star_odjemalec_brez_kode(self):
        self.hub.cakanje_kode_s = 0.2
        qr_id, _ = self.hub.zacni_qr("n-star", "Star", "android", _sha("x" * 32), "q" * 24)
        self.assertEqual(self.hub.odobri_qr("", "000000", "n-telefon", link_hub_streznik.ZASLON)[1], "qr_ne_obstaja")
        self.assertIsNone(self.hub.odobri_qr(qr_id, "x" * 32, "n-telefon", link_hub_streznik.ZASLON)[1])

    def test_izziv_samo_med_vpisom_in_samo_s_skrivnostjo_prevzema(self):
        self.assertIsNone(self.hub.qr_izziv(self.qr_id, "n-nov", "p" * 24, ""))

    def test_neveljavna_tocka_ob_zacetku(self):
        self.assertEqual(self.hub.zacni_qr("n-x", "X", "linux", _sha("y" * 32), "q" * 24, "04" + "11" * 64),
                         (None, "neveljavno"))

    def test_potekla_koda(self):
        self.ura[0] += link_hub_streznik.PIN_VELJA_S + 1
        self.assertEqual(self.hub.odobri_qr("", "123456", "n-telefon", link_hub_streznik.ZASLON)[1], "qr_ne_obstaja")


class OdjemalecKodaNaprave(unittest.TestCase):
    def test_zacni_qr_ima_kodo_in_dolgo_skrivnost(self):
        poslano = {}

        def zahteva(url, telo=None, zeton=None, timeout=5.0, pripeti=None):
            poslano["telo"], poslano["pripeti"] = telo, pripeti
            return 200, {"qr_id": "ab" * 12, "expires_in_seconds": 300}, "f" * 64

        with mock.patch.object(link_hub.link_tls, "zahteva", zahteva):
            p = link_hub.zacni_qr("wss://192.0.2.71:8990/cast/ws", "n-pc", "PC")
        self.assertRegex(p["koda"], r"^\d{6}$")
        self.assertEqual(len(p["skrivnost"]), 32, "telefoni preverjajo dolzino skrivnosti QR (16..128)")
        self.assertNotIn("code_sha256", poslano["telo"])
        self.assertNotIn(_sha(p["koda"]), str(poslano["telo"]))
        self.assertEqual(len(poslano["telo"]["pake_pb"]), 130)
        self.assertEqual(poslano["pripeti"], "f" * 64, "start je pripet na potrdilo, vpleteno v SPAKE2")
        self.assertNotIn(p["koda"], str(poslano["telo"]))
        self.assertNotIn(p["koda"], p["povezava"])

    def test_qr_lastnega_huba_nosi_naslov_v_domacem_omrezju(self):
        # Prijava na lastni Hub (127.0.0.1): v QR mora iti naslov, ki ga telefon doseze (12. 10. 2026).
        def zahteva(url, telo=None, zeton=None, timeout=5.0, pripeti=None):
            return 200, {"qr_id": "ab" * 12, "address": "192.0.2.74:8990", "expires_in_seconds": 300}, "f" * 64

        with mock.patch.object(link_hub.link_tls, "zahteva", zahteva):
            p = link_hub.zacni_qr("wss://127.0.0.1:8990/cast/ws", "n-pc", "PC")
            tuj = link_hub.zacni_qr("wss://192.0.2.71:8990/cast/ws", "n-pc", "PC")
        self.assertEqual(p["naslov"], "192.0.2.74:8990")
        self.assertIn("192.0.2.74", p["povezava"])
        self.assertNotIn("127.0.0.1", p["povezava"])
        self.assertEqual(tuj["naslov"], "192.0.2.71:8990", "tuj Hub ostane na svojem naslovu")

    def test_odobri_kodo_odgovori(self):
        klici = []

        def zahteva(odgovor):
            def z(url, telo=None, zeton=None, timeout=5.0, pripeti=None):
                klici.append((url, telo, zeton))
                return odgovor + ("f" * 64,)
            return z
        primeri = [((200, {"approved": True, "name": "Racunalnik"}), {"ok": True, "ime": "Racunalnik"}),
                   ((404, {"code": "qr_ne_obstaja"}), {"ok": False, "razlog": "qr_ne_obstaja"}),
                   ((400, {"code": "qr_ne_obstaja"}), {"ok": False, "razlog": "qr_ne_obstaja"}),
                   ((429, {"code": "prevec_poskusov"}), {"ok": False, "razlog": "prevec_poskusov"}),
                   ((409, {"code": "ista_naprava"}), {"ok": False, "razlog": "ista_naprava"}),
                   ((401, {}), {"ok": False, "razlog": "ni_seznanjena"}),
                   ((0, {}), {"ok": False, "razlog": "ni_huba"})]
        for odgovor, pricakovano in primeri:
            with mock.patch.object(link_hub.link_tls, "zahteva", zahteva(odgovor)):
                self.assertEqual(link_hub.odobri_kodo("wss://h:8990/cast/ws", "zeton", "f" * 64, "123 456"), pricakovano)
        url, telo, zeton = klici[0]
        self.assertTrue(url.endswith("/cast/pair/qr/approve"))
        self.assertEqual(telo, {"qr_id": "", "secret": "123456"})
        self.assertEqual(zeton, "zeton")
        self.assertEqual(link_hub.odobri_kodo("wss://h:8990/cast/ws", "z", "f", "12"), {"ok": False, "razlog": "qr_ne_obstaja"})


def _zeton_poroka(test, hub, device_id):
    """Zeton naprave s polnim dostopom: samo ta sme dodati napravo brez dokaza kljuca (star id)."""
    p = mock.patch.object(link_hub_streznik.link_dostop, "je_porok", side_effect=lambda i: i == link_hub_streznik.link_krog.id_iz_kljuca("AAAA"))
    p.start()
    test.addCleanup(p.stop)
    return hub._nov_zeton(device_id, "Telefon", porok=link_hub_streznik.ZASLON, kljuc="AAAA")


class VZivo(unittest.TestCase):
    """Cela pot cez TLS: nova naprava odpre prijavo (QR + koda), clan Linka vpise kodo, nova naprava dobi zeton."""

    @classmethod
    def setUpClass(cls):
        (cls.streznik,), cls.pospravi = _zacasni_hubi(1)
        cls.naslov = "wss://127.0.0.1:%d%s" % (cls.streznik.vrata, link_hub_streznik.POT_WS)

    @classmethod
    def tearDownClass(cls):
        cls.pospravi()

    def test_koda_naprave_od_zacetka_do_zetona(self):
        prijava = link_hub.zacni_qr(self.naslov, "n-nov-pc", "Nov racunalnik", "linux")
        self.assertTrue(prijava and not prijava.get("napaka"), prijava)
        self.assertEqual(link_hub.stanje_qr(self.naslov, prijava, "n-nov-pc"), (None, "caka"))
        zeton_clana = _zeton_poroka(self, self.streznik.hub, "n-telefon")
        napacna = "%06d" % ((int(prijava["koda"]) + 1) % 1000000)
        self.assertEqual(link_hub.odobri_kodo(self.naslov, zeton_clana, self.streznik.odtis, napacna),
                         {"ok": False, "razlog": "qr_ne_obstaja"})
        self.assertEqual(link_hub.odobri_kodo(self.naslov, "ni-zeton", self.streznik.odtis, prijava["koda"]),
                         {"ok": False, "razlog": "ni_seznanjena"})
        izid = {}
        clan = threading.Thread(target=lambda: izid.update(
            link_hub.odobri_kodo(self.naslov, zeton_clana, self.streznik.odtis, prijava["koda"])))
        clan.start()
        zeton, razlog = None, ""
        konec = time.time() + 15
        while not zeton and time.time() < konec:
            zeton, razlog = link_hub.stanje_qr(self.naslov, prijava, "n-nov-pc")
            time.sleep(0.2)
        clan.join(10)
        self.assertEqual(izid, {"ok": True, "ime": "Nov racunalnik"})
        self.assertTrue(prijava["izziv"].preverjeno)
        self.assertTrue(zeton, razlog)
        self.assertEqual(self.streznik.hub.naprava_zetona(zeton)[0], "n-nov-pc")


class OdjemalecIzziv(unittest.TestCase):
    """Naprava s kodo ne dokazuje nicesar srediscu, ki kode ne pozna, in po vec ugibanjih odneha."""

    def test_napacen_ca_brez_cb_in_meja_ugibanj(self):
        izziv = link_hub.IzzivKode("123456", "n-pc", "f" * 64)
        for i in range(link_hub.NAJVEC_NEUSPELIH_IZZIVOV):
            hub = spake2.Spake2.streznik("654321", "safeer-link-hub", "n-pc", b"f" * 64, b"n-pc")
            pa, ca = hub.sporocilo(), hub.zakljuci(izziv.pb)[1]
            self.assertIsNone(izziv.odgovor(pa.hex(), ca.hex()))
        self.assertTrue(izziv.prevec)
        self.assertFalse(izziv.preverjeno)


class DokazQr(unittest.TestCase):
    """Pot QR: sredisce ob zetonu dokaze, da pozna skrivnost iz QR (kot TV e45e8ffe); brez dokaza zetona ni."""

    @classmethod
    def setUpClass(cls):
        (cls.streznik,), cls.pospravi = _zacasni_hubi(1)
        cls.naslov = "wss://127.0.0.1:%d%s" % (cls.streznik.vrata, link_hub_streznik.POT_WS)

    @classmethod
    def tearDownClass(cls):
        cls.pospravi()

    def test_qr_od_zacetka_do_zetona_z_dokazom(self):
        prijava = link_hub.zacni_qr(self.naslov, "n-qr-pc", "PC", "linux")
        hub = self.streznik.hub
        self.assertIsNone(hub.odobri_qr(prijava["qr_id"], prijava["skrivnost"], "n-telefon", link_hub_streznik.ZASLON)[1])
        odgovori, prava = [], link_hub._zahteva

        def zahteva(*a, **k):
            odgovori.append(prava(*a, **k))
            return odgovori[-1]
        with mock.patch.object(link_hub, "_zahteva", zahteva):
            zeton, razlog = link_hub.stanje_qr(self.naslov, prijava, "n-qr-pc")
        self.assertTrue(zeton, razlog)
        # Enak izracun kot TV in Mobile: kljuc je skrivnost iz QR, sporocilo odtis (male crke).
        self.assertEqual(odgovori[-1][1].get("qr_dokaz"),
                         hmac.new(prijava["skrivnost"].encode(), self.streznik.odtis.lower().encode(),
                                  hashlib.sha256).hexdigest())

    def test_zeton_brez_veljavnega_dokaza_zavrnjen(self):
        prijava = {"qr_id": "q", "prevzem": "p" * 24, "odtis": "f" * 64, "skrivnost": "s" * 32}
        # Brez polja qr_dokaz: starejse sredisce - sporocilo namesto neskoncnega obnavljanja kode.
        for dodatno, razlog in (({}, "hub_star"), ({"qr_dokaz": "0" * 64}, "caka"), ({"qr_dokaz": "ž"}, "caka")):
            odgovor = dict({"approved": True, "token": "saf_lazni"}, **dodatno)
            with mock.patch.object(link_hub.link_tls, "zahteva", lambda *a, **k: (200, odgovor, "")):
                self.assertEqual(link_hub.stanje_qr("wss://h:8990/cast/ws", prijava, "x"), (None, razlog), dodatno)


class PrevzemAtomsko(unittest.TestCase):
    """Odobritev med dvema zaklepoma obravnave /qr/status: zeton ne sme priti brez dokaza."""

    def test_odobritev_med_povprasevanjem(self):
        (streznik,), pospravi = _zacasni_hubi(1)
        self.addCleanup(pospravi)
        naslov = "wss://127.0.0.1:%d%s" % (streznik.vrata, link_hub_streznik.POT_WS)
        prijava = link_hub.zacni_qr(naslov, "n-qr-pc", "PC", "linux")
        hub, prava = streznik.hub, streznik.hub._zaklep

        class Zaklep:
            globina, odobreno = 0, False

            def __enter__(self):
                prava.acquire()
                self.globina += 1

            def __exit__(self, *a):
                self.globina -= 1
                zunanji = self.globina == 0
                prava.release()
                if zunanji and not self.odobreno:   # telefon poskenira takoj po prvem zaklepu streznika
                    self.odobreno = True
                    hub.odobri_qr(prijava["qr_id"], prijava["skrivnost"], "n-telefon", link_hub_streznik.ZASLON)
        hub._zaklep = Zaklep()
        izidi = [link_hub.stanje_qr(naslov, prijava, "n-qr-pc") for _ in range(2)]
        self.assertTrue(any(zeton for zeton, _ in izidi), izidi)


class SondaInOdpetaPrijava(unittest.TestCase):
    def setUp(self):
        self.hub = link_hub_streznik.Hub()
        self.hub.odtis = "f" * 64
        self.hub.cakanje_kode_s = 0.2

    def _sonda(self):
        w = spake2.w_iz_kode("123456", b"n-zlo")
        pb = spake2.kodiraj(spake2._pomnozi(w, spake2.NN)).hex()
        qr_id, napaka = self.hub.zacni_qr("n-zlo", "Z", "linux", _sha("z" * 32), "z" * 24, pb)
        self.assertIsNone(napaka)
        return qr_id

    def test_sonda_ne_sesuje_in_ne_zaklene_kode(self):
        qr_id, videno, prost = self._sonda(), [], []
        prava = spake2.Spake2.zakljuci

        def zakljuci(s, pb):
            def poskusi():
                if self.hub._zaklep.acquire(timeout=1):
                    prost.append(True)
                    self.hub._zaklep.release()
                else:
                    prost.append(False)
            nit = threading.Thread(target=poskusi)
            nit.start()
            nit.join()
            return prava(s, pb)

        def vprasaj():
            rok = time.monotonic() + 30       # PBKDF2 na pocasnem racunalniku traja dlje od pol sekunde
            while time.monotonic() < rok:
                i = self.hub.qr_izziv(qr_id, "n-zlo", "z" * 24, "")
                if i:
                    videno.append(i)
                    return
                time.sleep(0.005)
        nit = threading.Thread(target=vprasaj)
        nit.start()
        with mock.patch.object(spake2.Spake2, "zakljuci", zakljuci):
            self.assertEqual(self.hub.odobri_qr("", "123456", "n-telefon", link_hub_streznik.ZASLON), (None, "qr_ne_obstaja"))
        nit.join()
        self.assertTrue(videno, "sonda dobi izziv kot vsaka druga prijava")
        self.assertEqual(prost, [True], "PBKDF2 in tocke se ne racunajo pod kljucavnico")
        self.assertEqual(self.hub.odobri_qr("", "123456", "n-telefon", link_hub_streznik.ZASLON)[1], "qr_ne_obstaja", "ne sme obstati zasedeno")

    def test_preklicana_med_iskanjem_ne_dobi_zetona(self):
        qr_id = self._sonda()
        p = self.hub._qr_prijave[qr_id]
        self.assertTrue(self.hub.preklici_qr(qr_id, "n-zlo", "z" * 24))
        with mock.patch.object(self.hub, "_qr_po_kodi", return_value=(qr_id, p, None)), \
                mock.patch.object(self.hub, "_nov_zeton") as nov:
            self.assertEqual(self.hub.odobri_qr("", "123456", "n-telefon", link_hub_streznik.ZASLON), (None, "qr_ne_obstaja"))
            self.assertEqual(self.hub.qr_podatki("", "123456"), (None, "qr_ne_obstaja"))
        nov.assert_not_called()


class VecHubov(unittest.TestCase):
    """Z Link Mesh ima Hub vsaka naprava: clan vpise kodo pri SVOJEM Hubu. Naprava, ki se prijavlja, zato isto kodo
    prijavi pri vseh Hubih v omrezju in prevzame zeton od tistega, pri katerem je bila dovoljena."""

    @classmethod
    def setUpClass(cls):
        (cls.a, cls.b), cls.pospravi = _zacasni_hubi(2)
        pot = link_hub_streznik.POT_WS
        cls.na = "wss://127.0.0.1:%d%s" % (cls.a.vrata, pot)
        cls.nb = "wss://127.0.0.1:%d%s" % (cls.b.vrata, pot)

    @classmethod
    def tearDownClass(cls):
        cls.pospravi()

    def test_dovoljeno_pri_drugem_hubu(self):
        from core import safeer_link
        link = safeer_link.SafeerLink.__new__(safeer_link.SafeerLink)
        odzivi, dogodek = [], threading.Event()

        def odziv(vrsta, podatki):
            odzivi.append((vrsta, podatki))
            if vrsta in ("qr", "seznanitev"):
                dogodek.set()
        link._odziv = odziv
        link._qr_rod, link._qr, link._qr_dodatne = 0, None, []
        link._hub = lambda: self.na
        link._id = lambda: "n-nov-pc"
        link._ime = lambda: "Nov PC"
        link._v_ozadju = lambda f: f()
        link.nastavitve = mock.MagicMock()
        link.nastavitve.podatki = {}
        link._zapomni_seznanitev = lambda: None
        link._povezi = lambda: None
        link._zaupaj_ob_prijavi = False
        link.ob_seznanitvi = None
        hubi = [{"naslov": self.na, "tls": True}, {"naslov": self.nb, "tls": True}]
        with mock.patch.object(safeer_link.link_hub, "poisci_hube_mdns", return_value=hubi), \
                mock.patch.object(safeer_link.link_seja, "po_prijavi"), \
                mock.patch.object(safeer_link.link_hub, "qr_svg", return_value="<svg/>"):
            nit = threading.Thread(target=link._zacni_qr_notranje, daemon=True)
            nit.start()
            self.assertTrue(dogodek.wait(10), "QR s kodo se mora pokazati")
            koda = odzivi[0][1]["koda"]
            konec = time.time() + 10
            while not link._qr_dodatne and time.time() < konec:
                time.sleep(0.1)
            self.assertEqual([n for n, _ in link._qr_dodatne], [self.nb], "koda je prijavljena tudi pri drugem Hubu")
            dogodek.clear()
            zeton_clana = _zeton_poroka(self, self.b.hub, "n-telefon")
            self.assertTrue(link_hub.odobri_kodo(self.nb, zeton_clana, self.b.odtis, koda)["ok"])
            self.assertTrue(dogodek.wait(10), "po potrditvi pri drugem Hubu se naprava prijavi")
            link._qr_rod += 1
            nit.join(5)
        self.assertEqual(odzivi[-1], ("seznanitev", True))
        self.assertEqual(link.nastavitve.podatki["hub_url"], self.nb)
        self.assertEqual(link.nastavitve.podatki["hub_fp"], self.b.odtis.lower())
        self.assertEqual(self.b.hub.naprava_zetona(link.nastavitve.podatki["control_token"])[0], "n-nov-pc")
        # Prijava pri prvem Hubu je preklicana: koda tam ne velja vec.
        zeton_a = self.a.hub._nov_zeton("n-tablica", "Tablica")
        self.assertEqual(link_hub.odobri_kodo(self.na, zeton_a, self.a.odtis, koda)["razlog"], "qr_ne_obstaja")


class KodaPovabila(unittest.TestCase):
    """Clan Linka vpise kodo, ki jo kaze DRUGA naprava v »Poveži naprave« (povabilo njenega sredisca, npr. nov
    telefon): to ni koda naprave, ki se prijavlja, zato se clan tej napravi pridruzi (kot na Androidu)."""

    @classmethod
    def setUpClass(cls):
        (cls.a, cls.b), cls.pospravi = _zacasni_hubi(2)
        pot = link_hub_streznik.POT_WS
        cls.na = "wss://127.0.0.1:%d%s" % (cls.a.vrata, pot)
        cls.nb = "wss://127.0.0.1:%d%s" % (cls.b.vrata, pot)

    @classmethod
    def tearDownClass(cls):
        cls.pospravi()

    def test_clan_se_pridruzi_s_kodo_povabila(self):
        from core import safeer_link
        qr_id, _s = self.b.hub.ustvari_pridruzitev(link_hub_streznik.ZASLON)
        pin = self.b.hub.pin_pridruzitve(qr_id)
        self.assertTrue(link_hub.ima_odprto_kodo(self.nb))
        self.assertFalse(link_hub.ima_odprto_kodo(self.na))
        link = safeer_link.SafeerLink.__new__(safeer_link.SafeerLink)
        link._odjav = 0
        odzivi = []
        link._odziv = lambda v, p: odzivi.append((v, p))
        zeton_a = self.a.hub._nov_zeton("n-racunalnik", "Racunalnik")
        link._hub = lambda: self.na
        link._odtis = lambda: self.a.odtis
        link._zeton_vabitelja = lambda: zeton_a
        link._id = lambda: "n-racunalnik"
        link._ime = lambda: "Racunalnik"
        link.nastavitve = mock.MagicMock()
        link.nastavitve.podatki = {}
        link._zapomni_seznanitev = lambda: None
        link._povezi = lambda: None
        link._zaupaj_ob_prijavi = False
        hubi = [{"naslov": self.na, "tls": True, "ime": "A"}, {"naslov": self.nb, "tls": True, "ime": "Nov telefon"}]
        with mock.patch.object(safeer_link.link_hub, "poisci_hube_mdns", return_value=hubi), \
                mock.patch.object(safeer_link.link_seja, "po_prijavi"):
            napacna = "%06d" % ((int(pin) + 1) % 1000000)
            link._odobri_kodo(napacna)
            self.assertEqual(odzivi[-1], ("kodaOdobrena", {"ok": False, "razlog": "qr_ne_obstaja"}))
            link._odobri_kodo(pin)
        self.assertEqual(odzivi[-1], ("kodaOdobrena", {"ok": True, "ime": "Nov telefon"}))
        self.assertEqual(link.nastavitve.podatki["hub_url"], self.nb)
        self.assertEqual(self.b.hub.naprava_zetona(link.nastavitve.podatki["control_token"])[0], "n-racunalnik")
