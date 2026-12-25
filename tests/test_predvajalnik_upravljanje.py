"""Predvajalnik in mini predvajalnik Medijskega centra: ista povezava in ves nabor upravljanja (lastnik, 25. 12. 2026).

Vsi prikazi (vrstica »Predvaja se«, okno Safeer Player, pripomocek na namizju, sistem prek MPRIS) kazejo isto stanje in
imajo iste ukaze: ustavi pospravi okno, premik se vidi tudi v premoru, YouTube ima polozaj, vrsta datotek nakljucno in ponovi."""
import json
import os
import tempfile
import unittest
from unittest import mock

from core import os_media_besedila, os_mpris
from core.os_predvajalnik import Predvajalnik
from tests import test_os_predvajalnik as TP
from tests import test_zdaj_predvaja as TZ
from tests.test_medijski_center_videz import _beri, _funkcija, _node

YT = "59o4m222aVw"


class Povezava(TZ._Lupina):
    def setUp(self):
        super().setUp()
        import safeer_os
        self.S = safeer_os.SafeerOS
        S = self.S
        for ime in ("_po_skoku", "_medijske_moznosti", "_odpri_razdelek"):
            if hasattr(S, ime):
                setattr(type(self.l), ime, getattr(S, ime))
        self.l._osvezi_medijski_drsnik = mock.MagicMock()
        self.l._shrani_medijski_napredek = mock.MagicMock()
        self.l._ustavi_neposredni_medij = mock.MagicMock()
        self.l._pot_lokalnega_videa = lambda uri: ""
        self.l._mpris = mock.MagicMock()
        self.l._medijski_predvajalnik_okno = mock.MagicMock()

    def _datoteka(self, stanje="predvaja", pozicija=100.0):
        servis = mock.MagicMock(stanje=stanje, vrsta=[1])
        servis.trenutna.uri = "file:///filmi/a.mkv"
        servis.podatki.return_value = {"stanje": stanje, "naslov": "A", "vrsta": "video", "pozicija": pozicija, "trajanje": 6000.0}
        servis.trajanje.return_value = 6000.0
        servis.skok.return_value = True
        self.l._medijski_predvajalnik = servis
        return servis

    def test_ustavi_pospravi_tudi_okno(self):
        # X v vrstici, pripomocek na namizju in sistem posljejo »ustavi«: krajevni film je pustil crno okno z naslovom.
        self._datoteka()
        self.assertTrue(self.l._medijski_ukaz("ustavi"))
        self.l._ustavi_neposredni_medij.assert_called_once_with()

    def test_premik_v_premoru_se_vidi_povsod(self):
        # Ura (_medijski_tik) med premorom ne javlja: brez dogodka so vrstica, okno in sistem ostali pri starem casu.
        self._datoteka("premor")
        self.assertTrue(self.l._medijski_ukaz("skok", 1800.0))
        self.assertEqual([p["pozicija"] for v, p in self.dogodki if v == "predvajalnik"], [1800.0])
        self.l._osvezi_medijski_drsnik.assert_called_once()
        self.l._mpris.javi_skok.assert_called_once_with(1800.0)

    def test_premakni_za_deset_sekund(self):
        servis = self._datoteka(pozicija=4.0)
        self.assertTrue(self.l._medijski_ukaz("premakni", 10))
        servis.skok.assert_called_with(14.0, True)      # naprej na naslednjo kljucno sliko
        self.assertTrue(self.l._medijski_ukaz("premakni", -10))
        servis.skok.assert_called_with(0.0, False)
        servis.skok.return_value = False
        self.dogodki.clear()
        self.assertFalse(self.l._medijski_ukaz("premakni", 10))
        self.assertEqual(self.dogodki, [])

    def test_cel_zaslon_iz_vrstice(self):
        self._datoteka()
        self.l._nastavi_cel_zaslon_okna = mock.MagicMock()
        self.assertTrue(self.l._medijski_ukaz("cel_zaslon"))
        self.l._medijski_predvajalnik_okno.present.assert_called_once_with()
        self.l._nastavi_cel_zaslon_okna.assert_called_once_with(self.l._medijski_predvajalnik_okno, True)

    def test_moznosti_podnapisov_in_zvoka(self):
        servis = self._datoteka()
        servis.podnapisi.return_value = {"moznosti": [{"kljuc": "z:0", "jezik": "sl"}], "izbran": "z:0"}
        servis.zvocni_toki.return_value = {"moznosti": [{"kljuc": 0, "ime": "Slovenščina", "jezik": "sl"},
                                                        {"kljuc": 1, "ime": "English", "jezik": "en"}], "izbran": 1}
        self.l._ime_podnapisa = lambda m: "Slovenščina"
        self.l._mb = lambda k: k
        self.assertEqual(self.l._medijske_moznosti(), {
            "podnapisi": [{"kljuc": "z:0", "ime": "Slovenščina"}], "podnapis": "z:0",
            "zvoki": [{"kljuc": 0, "ime": "Slovenščina"}, {"kljuc": 1, "ime": "English"}], "zvok": 1})
        self.l._medijski_ukaz("zvok", 0)
        servis.izberi_zvok.assert_called_once_with(0)
        self.l._medijski_predvajalnik = None
        self.assertEqual(self.l._medijske_moznosti(), {"podnapisi": [], "podnapis": "izklop", "zvoki": [], "zvok": -1})

    def test_spotify_ima_naslednjo_in_prejsnjo(self):
        racun = mock.MagicMock()
        racun.predvajanje.return_value = {"naslov": "Circles", "izvajalec": "Post Malone", "igra": True}
        self.l._katalog._mc = mock.MagicMock(_spotify=racun)
        last = os_mpris.lastnosti(self.l._mpris_podatki())
        self.assertTrue(last["CanGoNext"] and last["CanGoPrevious"])
        self.l._odpri_razdelek = mock.MagicMock(return_value=True)
        self.assertTrue(self.l._medijski_ukaz("odpri"))
        self.l._odpri_razdelek.assert_called_once_with("media")
        self.assertTrue(self.l._medijski_podatki()["vrstaStrani"])      # Namizje.qml: gumba nista onemogocena

    def test_youtube_ima_polozaj_in_premik(self):
        self._igra_yt()
        self.l._katalog.yt_sporocilo(json.dumps({"v": YT, "stanje": 1, "cas": 30, "trajanje": 200}))
        p = self.l._medijski_podatki()
        self.assertEqual((p["pozicija"], p["trajanje"]), (30, 200))
        self.assertTrue(os_mpris.lastnosti(self.l._mpris_podatki())["CanSeek"])
        self.assertTrue(self.l._medijski_ukaz("skok", 90.0))
        self.l._katalog_youtube_ukaz.assert_called_with("seekTo", 90.0)
        self.assertEqual(self.l._medijski_podatki()["pozicija"], 90.0)
        self.assertEqual(self.dogodki[-1][1]["pozicija"], 90.0)
        self.assertTrue(self.l._medijski_ukaz("skok", 900.0))
        self.l._katalog_youtube_ukaz.assert_called_with("seekTo", 200.0)     # ne cez konec

    def test_youtube_ukaz_pred_pripravljenim_predvajalnikom_pocaka(self):
        # Stran z videom se se nalaga: skript predvajalnika nima, premor se je izgubil in skladba je vseeno zaigrala.
        k = self.l._katalog
        k.izvedi("mediaPredvajaj", ["seznam:a"])
        k._youtube_ukaz = mock.MagicMock(return_value=True)
        self.l._katalog_youtube_ukaz = lambda *a: self.S._katalog_youtube_ukaz(self.l, *a)
        self.l._medijski_skladba, self.l._medijski_pogled = True, mock.MagicMock()
        self.assertTrue(self.l._medijski_ukaz("premor"))
        self.assertEqual(self.l._medijski_podatki()["stanje"], "premor")          # vidno takoj
        k.yt_sporocilo(json.dumps({"v": YT, "stanje": 1}))
        k._youtube_ukaz.assert_called_once_with("pauseVideo")
        k.yt_sporocilo(json.dumps({"v": YT, "stanje": 2}))
        k.yt_sporocilo(json.dumps({"v": YT, "stanje": 1}))                       # nadaljevanje: ukaz velja samo enkrat
        k._youtube_ukaz.assert_called_once_with("pauseVideo")

    def test_youtube_premor_in_nadaljuj_med_nalaganjem(self):
        k = self.l._katalog
        k.izvedi("mediaPredvajaj", ["seznam:a"])
        k._youtube_ukaz = mock.MagicMock(return_value=True)
        self.assertTrue(k.yt_odlozi("pauseVideo") and k.yt_odlozi("playVideo"))
        self.assertEqual(k.yt_podatki()["stanje"], "predvaja")
        k.yt_sporocilo(json.dumps({"v": YT, "stanje": 1}))
        k._youtube_ukaz.assert_not_called()
        self.assertFalse(k.yt_odlozi("pauseVideo"))                              # ze igra: ukaz gre naravnost

    def test_youtube_v_zivo_in_neveljavne_vrednosti(self):
        self._igra_yt()
        for slab in ("x", True, None, -5, float("nan"), float("inf")):
            self.l._katalog.yt_sporocilo(json.dumps({"v": YT, "stanje": 1, "cas": slab, "trajanje": slab}))
            p = self.l._medijski_podatki()
            self.assertEqual((p["pozicija"], p["trajanje"]), (0, 0), slab)
        self.l._katalog.yt_sporocilo(json.dumps({"v": YT, "stanje": 1, "cas": 30, "trajanje": 200, "zivo": True}))
        self.assertEqual(self.l._medijski_podatki()["trajanje"], 0)
        self.assertFalse(self.l._medijski_ukaz("skok", 10.0))

    def test_cas_nad_eno_uro(self):
        self.assertEqual(self.S._medijski_cas_besedilo(7503), "2:05:03")
        self.assertEqual(self.S._medijski_cas_besedilo(303), "5:03")

    def _okno(self, stanje, indeks=0, skupaj=1):
        l = mock.MagicMock()
        servis = l._medijski_predvajalnik
        servis.stanje, servis.napaka, servis.indeks, servis.vrsta = stanje, "", indeks, [mock.MagicMock()] * skupaj
        l._mb = lambda k: k
        l._medijski_podatki.return_value = {"vrsta": "video", "pozicija": 0, "trajanje": 0}
        for v in servis.vrsta:
            v.naslov = "x"
        servis.trenutna.naslov, servis.trenutna.vrsta = "A", "video"
        self.S._osvezi_medijski_predvajalnik(l)
        return l

    def test_okno_ustavljeno_ponudi_predvajanje(self):
        self.assertIn("▶", self._okno("ustavljeno")._medijski_premor.set_label.call_args.args[0])
        self.assertIn("▶", self._okno("premor")._medijski_premor.set_label.call_args.args[0])
        self.assertIn("⏸", self._okno("predvaja")._medijski_premor.set_label.call_args.args[0])

    def test_okno_korak_na_voljo_med_nalaganjem(self):
        for nalaga in (True, False):
            l = mock.MagicMock()
            for ime in ("_medijski_drsnik", "_medijski_nazaj10", "_medijski_naprej10", "_medijski_cas"):
                setattr(l, ime, mock.MagicMock())
            l._medijski_vlecem, l._medijski_cas_besedilo, l._mb = False, str, str
            self.S._osvezi_medijski_drsnik(l, {"vrsta": "video", "trajanje": 0, "pozicija": 0, "nalaga": nalaga})
            l._medijski_naprej10.set_sensitive.assert_called_with(nalaga)
            l._medijski_drsnik.set_sensitive.assert_called_with(False)

    def test_okno_prejsnja_naslednja_samo_ce_obstajata(self):
        l = self._okno("predvaja", 0, 2)
        l._medijski_prejsnja.set_sensitive.assert_called_with(False)
        l._medijski_naslednja.set_sensitive.assert_called_with(True)


class SistemPremik(unittest.TestCase):
    def test_seeked_enkrat(self):
        m = os_mpris.Mpris.__new__(os_mpris.Mpris)
        m._GLib, m._vodilo, m._lastnik = mock.MagicMock(), mock.MagicMock(), 1
        m.javi_skok(12.0)
        self.assertEqual(m._vodilo.emit_signal.call_count, 1)
        m._vodilo.reset_mock()
        m._podatki = lambda: {"stanje": "premor", "pozicija": 5, "trajanje": 100}
        ukazi = []
        m._ukaz = lambda u, v=None: (ukazi.append((u, v)), m.javi_skok(v), True)[2]        # ukaz premik javi tudi sam
        parametri = mock.MagicMock()
        parametri.unpack.return_value = (os_mpris.MIKRO * 10,)
        m._klic(None, None, None, os_mpris.V_PREDVAJALNIK, "Seek", parametri, mock.MagicMock())
        self.assertEqual(m._vodilo.emit_signal.call_count, 1)
        # Relativni premik kot gumba +-10 s; kot cilj se je pri redkih kljucnih slikah vrnil na isto mesto (v zivo).
        self.assertEqual(ukazi, [("premakni", 10.0)])
        m._lastnik = None
        m._vodilo.reset_mock()
        m.javi_skok(12.0)
        m._vodilo.emit_signal.assert_not_called()


class VrstaDatotek(TP.PredvajalnikTests):
    """Nakljucno in ponovi za vrsto domacega predvajalnika (prej samo za vrsto iz kataloga)."""

    def setUp(self):
        super().setUp()
        self.mapa = tempfile.TemporaryDirectory()
        self.addCleanup(self.mapa.cleanup)
        self.gst.SeekFlags.SNAP_AFTER = 4
        self.gst.State.READY = "ready"
        self.gst.StateChangeReturn.ASYNC = "async"
        self.p = next(v for v in vars(self).values() if isinstance(v, Predvajalnik))
        for i in range(6):
            self.p.dodaj(self._pot(i), naslov=str(i))
        self.p.predvajaj(2)

    def _pot(self, i):
        pot = os.path.join(self.mapa.name, "%d.mp3" % i)
        open(pot, "w").close()
        return "file://" + pot

    def _imena(self):
        return [v.naslov for v in self.p.vrsta]

    def test_nakljucno_in_nazaj(self):
        self.p.nastavi_nakljucno(True)
        self.assertEqual((self.p.indeks, self.p.trenutna.naslov), (0, "2"))
        self.assertEqual(sorted(self._imena()), list("012345"))
        self.assertTrue(self.p.podatki()["nakljucno"])
        self.p.dodaj(self._pot(6), naslov="6")
        self.p.predvajaj(3)
        zdaj = self.p.trenutna.naslov
        self.p.nastavi_nakljucno(False)
        self.assertEqual(self._imena(), list("0123456"))
        self.assertEqual(self.p.trenutna.naslov, zdaj)
        self.assertFalse(self.p.podatki()["nakljucno"])

    def test_po_koncanem_premiku_javi_dejansko_mesto(self):
        # Skok pristane na kljucni sliki; v premoru je cas sicer ostal na cilju, slika pa drugje (v zivo).
        mesta = []
        self.p.ob_skoku = mesta.append
        konec = mock.MagicMock(type=self.p.gst.MessageType.ASYNC_DONE)
        self.p._sporocilo(None, konec)
        self.assertEqual(mesta, [])
        self.p.skok(30.0)
        self.element.query_position = lambda _f: (True, 24_000_000_000)
        self.p._sporocilo(None, konec)
        self.p._sporocilo(None, konec)
        self.assertEqual(mesta, [24.0])

    def test_korak_naprej_ne_obstane_na_isti_kljucni_sliki(self):
        self.p.skok(30.0)
        self.p.skok(30.0, naprej=True)
        self.assertEqual([s[1] for s in self.element.skoki[-2:]], [3, 7])

    def _nalagam(self, zacetek=0):
        self.element.query_duration = lambda _f: (False, 0)
        self.p.dodaj(self._pot(7), predvajaj=True, zacetek=zacetek)

    def _pripravljen(self):
        del self.element.query_duration
        self.p._sporocilo(None, mock.MagicMock(type=self.p.gst.MessageType.ASYNC_DONE))

    def test_premik_med_nalaganjem_pocaka(self):
        self._nalagam()
        self.assertTrue(self.p.podatki()["nalaga"])
        self.element.skoki.clear()
        self.assertTrue(self.p.skok(90.0))
        self.assertEqual((self.element.skoki, self.p.podatki()["pozicija"]), ([], 90.0))
        self._pripravljen()
        self.assertEqual([s[2] for s in self.element.skoki], [90_000_000_000])
        self.assertFalse(self.p.podatki()["nalaga"])

    def test_premik_med_nalaganjem_steje_od_shranjenega_mesta(self):
        self._nalagam(zacetek=100)
        self.assertEqual(self.p.podatki()["pozicija"], 100)
        self.p.skok(0.0)                    # od zacetka: shranjeno mesto ne velja vec
        self.element.skoki.clear()
        self._pripravljen()
        self.assertEqual(self.element.skoki, [])

    def test_premik_med_nalaganjem_v_premoru(self):
        self._nalagam()
        self.p.premor()
        self.p.skok(90.0)
        self.element.skoki.clear()
        self._pripravljen()
        self.assertEqual([s[2] for s in self.element.skoki], [90_000_000_000])

    # --- najdbe neodvisnih pregledov 25. 12. 2026
    def _konec_priprave(self):
        self.p._sporocilo(None, mock.MagicMock(type=self.p.gst.MessageType.ASYNC_DONE))

    def test_zaporedna_koraka_stejeta_od_cilja(self):
        self.p._nalozeno = True
        self.assertTrue(self.p.skok(46.0))
        self.element.query_position = lambda _f: (True, 0)               # med skokom GStreamer pove 0
        self.assertEqual(self.p.podatki()["pozicija"], 46.0)
        self.element.query_position = lambda _f: (True, 45_000_000_000)
        self._konec_priprave()
        self.assertEqual(self.p.podatki()["pozicija"], 45.0)

    def test_konec_nalaganja_v_premoru_osvezi_prikaz(self):
        self._nalagam()
        self.p.premor()
        spremembe = []
        self.p.sprememba = lambda: spremembe.append(self.p.podatki()["nalaga"])
        self._pripravljen()
        self.assertEqual(spremembe, [False])

    def test_premik_med_nalaganjem_velja_tudi_blizu_konca(self):
        for zacetek, cilj in ((0, 170.0), (0, 500.0), (165, 175.0)):
            self._nalagam(zacetek=zacetek)
            self.element.skoki.clear()
            self.p.skok(cilj)
            self._pripravljen()
            self.assertEqual([s[2] for s in self.element.skoki], [int(min(cilj, 180.0)) * 1_000_000_000])

    def test_nadaljevanje_blizu_konca_zacne_od_zacetka(self):
        self._nalagam(zacetek=170)
        self.element.skoki.clear()
        self._pripravljen()
        self.assertEqual(self.element.skoki, [])

    def test_podnapis_med_nalaganjem_ohrani_shranjeno_mesto(self):
        self._nalagam(zacetek=100)
        self.element.query_position = lambda _f: (False, 0)
        self.p._znova_zazeni(-1)
        self.element.skoki.clear()
        self._pripravljen()
        self.assertEqual([s[2] for s in self.element.skoki], [100_000_000_000])

    def test_tok_brez_trajanja_premika_ne_obljubi(self):
        self._nalagam()
        self.p.skok(10.0)
        self._konec_priprave()                                           # nalozen, trajanja ni
        self.assertFalse(self.p.skok(20.0))

    def test_neposreden_premik_razveljavi_nadaljevanje(self):
        self._nalagam(zacetek=100)
        del self.element.query_duration                                  # dolzina znana, ASYNC_DONE se ni prisel
        self.element.skoki.clear()
        self.assertTrue(self.p.skok(110.0))
        self._konec_priprave()
        self.assertEqual([s[2] for s in self.element.skoki], [110_000_000_000])

    def test_premik_ne_ostane_naslednjemu_posnetku(self):
        mesta = []
        self.p.ob_skoku = mesta.append
        self.p.skok(30.0)
        self.p.predvajaj(1)
        self._konec_priprave()
        self.assertEqual(mesta, [])

    def test_premik_med_ponovno_povezavo_pocaka(self):
        # Zveza se prekine pri 25 s, posnetek se cez 2 s odpre znova: premik prekinjenega vira je zavrgel shranjeno mesto.
        self.p.dodaj("https://film.test/a.mkv", predvajaj=True, vrsta="video")
        self._konec_priprave()
        odlozeno = []
        self.p.zakasni = lambda _ms, f: odlozeno.append(f)
        self.assertTrue(self.p._obnovi_povezavo())
        self.element.query_position = lambda _f: (True, 0)
        self.assertEqual(self.p.podatki()["pozicija"], 25)
        self.p.poskusi_nadaljevati()                     # ura (_medijski_tik) tece tudi med cakanjem na povezavo
        self.assertEqual(self.p._cakaj_zacetek, 25)
        self.element.skoki.clear()
        self.assertTrue(self.p.skok(35.0))
        self.p.poskusi_nadaljevati()
        self.assertEqual(self.element.skoki, [])
        odlozeno[0]()
        self.assertEqual(self.p.podatki()["pozicija"], 35)
        self._konec_priprave()
        self.assertEqual([s[2] for s in self.element.skoki], [35_000_000_000])

    def test_prekinitev_med_premikom_ohrani_cilj(self):
        self.p.dodaj("https://film.test/a.mkv", predvajaj=True, vrsta="video")
        self._konec_priprave()
        self.p.zakasni = lambda _ms, _f: None
        self.p.skok(90.0)
        self.element.query_position = lambda _f: (True, 0)
        self.p._obnovi_povezavo()
        self.assertEqual(self.p._cakaj_zacetek, 90)

    def test_podnapis_v_premoru_pocaka_na_trajanje(self):
        self._nalagam()
        self._pripravljen()
        self.p.premor()
        self.p._znova_zazeni(-1)                         # na 25 s
        self.element.query_duration = lambda _f: (False, 0)
        self._konec_priprave()
        self.element.skoki.clear()
        del self.element.query_duration
        self.p.poskusi_nadaljevati()                     # ura
        self.assertEqual([s[2] for s in self.element.skoki], [25_000_000_000])

    def test_ponovno_odpiranje_brez_trajanja_ne_javi_konca_premika_in_ne_izgubi_mesta(self):
        self._nalagam()
        self._pripravljen()
        self.p.premor()
        self.p._znova_zazeni(-1)                         # na 25 s
        self.element.query_duration = lambda _f: (False, 0)
        self.element.query_position = lambda _f: (True, 0)
        skoki = []
        self.p.ob_skoku = skoki.append
        self._konec_priprave()                           # premika se ni bilo
        self.assertEqual(skoki, [])
        self.assertEqual(self.p.podatki()["pozicija"], 25)       # caka na trajanje: prikaz ne skoci na 0
        self.p._znova_zazeni(-1)                         # se ena menjava podnapisa pred premikom
        self.assertEqual(self.p._cakaj_zacetek, 25)

    def test_spletni_film_med_ponovnim_odpiranjem_ni_v_zivo(self):
        self.p.dodaj("https://film.test/a.mkv", predvajaj=True, vrsta="video")
        self._konec_priprave()
        self.p.zakasni = lambda _ms, _f: None
        self.assertTrue(self.p._obnovi_povezavo())
        self.element.query_duration = lambda _f: (False, 0)
        self.assertFalse(self.p.podatki()["zivo"])
        self._konec_priprave()                           # pozen ASYNC_DONE prekinjenega vira: vir se ni znova odprt
        self.assertEqual(self.p.podatki()["pozicija"], 25)

    def test_podnapis_v_premoru_pri_toku_brez_trajanja_ne_zamrzne_casa(self):
        self._nalagam()
        self._konec_priprave()
        self.p.premor()
        self.p._znova_zazeni(-1)
        self._konec_priprave()
        self.element.query_position = lambda _f: (True, 31_000_000_000)
        self.assertEqual(self.p.podatki()["pozicija"], 31)

    def test_odlozeni_korak_naprej_ne_pade_nazaj(self):
        for naprej, zastavice in ((True, 7), (False, 3)):
            self._nalagam()
            self.p.skok(10.0, naprej=naprej)
            self.element.skoki.clear()
            self._pripravljen()
            self.assertEqual([s[1] for s in self.element.skoki], [zastavice])

    def test_menjava_podnapisa_med_korakom_ohrani_cilj_in_smer(self):
        for pripravljen in (False, True):                # korak caka na nalaganje oziroma ze tece
            self._nalagam()
            if pripravljen:
                self._pripravljen()
            self.p.skok(40.6, naprej=True)
            self.p._znova_zazeni(-1)
            self.element.skoki.clear()
            (self._konec_priprave if pripravljen else self._pripravljen)()
            self.assertEqual([(s[1], s[2]) for s in self.element.skoki], [(7, 40_600_000_000)])
            self._konec_priprave()                       # korak je koncan
            self.p._znova_zazeni(-1)                     # koncan korak smeri ne pusti naslednjemu odpiranju
            self.element.skoki.clear()
            self._konec_priprave()
            self.assertEqual([s[1] for s in self.element.skoki], [3])

    def test_konec_premika_ujame_ura_ce_cevovod_se_preklaplja(self):
        # V zivo: ASYNC_DONE pride, ko gre playbin se iz PAUSED v PLAYING (get_state = ASYNC); drugega ASYNC_DONE ni,
        # prikazani cas je zato obstal na cilju, film pa je tekel.
        self._nalagam()
        self._pripravljen()
        koncani = []
        self.p.ob_skoku = koncani.append
        self.p.skok(30.0)
        self.element.get_state = lambda _t: (self.p.gst.StateChangeReturn.ASYNC, None, None)
        self._konec_priprave()
        self.element.query_position = lambda _f: (True, 33_000_000_000)
        self.p.poskusi_nadaljevati()                     # ura: premik se tece
        self.assertEqual((self.p.podatki()["pozicija"], koncani), (30, []))
        self.element.get_state = lambda _t: (self.p.gst.StateChangeReturn.SUCCESS, None, None)
        self.p.poskusi_nadaljevati()
        self.assertEqual((self.p.podatki()["pozicija"], koncani), (33, [33.0]))

    def test_podnapis_med_nalaganjem_ne_nadaljuje_tik_pred_koncem(self):
        self._nalagam()
        konec = (self.element.__class__.query_duration(self.element, None)[1]) // 1_000_000_000
        self.p.dodaj(self._pot(8), predvajaj=True, zacetek=konec - 5)
        self.p._znova_zazeni(-1)
        self.element.skoki.clear()
        self._pripravljen()
        self.assertEqual(self.element.skoki, [])         # »nadaljuj« v zadnjih 20 s zacne od zacetka

    def test_tok_brez_trajanja_po_odpiranju_kaze_svoj_cas(self):
        self.p.dodaj("https://film.test/tok", predvajaj=True, vrsta="video", zacetek=120)
        self.element.query_duration = lambda _f: (False, 0)
        self.element.query_position = lambda _f: (True, 1_000_000_000)
        self._konec_priprave()
        p = self.p.podatki()
        self.assertEqual((p["pozicija"], p["zivo"]), (120, False))
        self.element.query_position = lambda _f: (True, 4_000_000_000)   # tece, trajanja pa ni: v zivo
        self.p.poskusi_nadaljevati()
        p = self.p.podatki()
        self.assertEqual((p["pozicija"], p["zivo"]), (4, True))
        self.p._znova_zazeni(-1)
        self.assertEqual(self.p._cakaj_zacetek, 4)                       # ne staro mesto

    def test_polna_vrsta_ne_vrze_posnetka_ki_igra(self):
        self.p.vrsta = [self.p.vrsta[0]] + [self.p.vrsta[1]] * 499
        self.p.indeks = 0
        igra, rod = self.p.trenutna, self.p._rod
        self.p.dodaj(self._pot(6), naslov="6")
        self.assertIs(self.p.trenutna, igra)
        self.assertEqual((len(self.p.vrsta), self.p._rod), (500, rod))

    def test_v_zivo_premika_ni_niti_med_nalaganjem(self):
        self.element.query_duration = lambda _f: (False, 0)
        self.p.dodaj("https://tv.test/a.m3u8", predvajaj=True, vrsta="tv")
        self.assertFalse(self.p.skok(90.0))
        self.assertFalse(self.p.podatki()["nalaga"])

    def test_po_napaki_se_vrsta_ne_vrti(self):
        self.p.ponovi = True
        self.p.predvajaj(5)
        self.p._tiho_naprej("tok")
        self.assertNotEqual((self.p.stanje, self.p.indeks), ("predvaja", 0))

    def test_ponovi_vrsto(self):
        self.p.predvajaj(5)
        self.p.ponovi = True
        self.assertTrue(self.p.podatki()["ponovi"])
        self._konec()
        self.assertEqual((self.p.stanje, self.p.indeks), ("predvaja", 0))
        self.p.ponovi = False
        self.p.predvajaj(5)
        self._konec()
        self.assertEqual(self.p.stanje, "ustavljeno")

    def test_en_film_se_ne_ponavlja(self):
        self.p.ponovi = True
        self.p.zamenjaj_vrsto([self.p.vrsta[0]])
        self._konec()
        self.assertEqual(self.p.stanje, "ustavljeno")

    def _konec(self):
        self.p._sporocilo(None, mock.MagicMock(type=self.p.gst.MessageType.EOS))


for _ime in [i for i in dir(TP.PredvajalnikTests) if i.startswith("test_")]:
    setattr(VrstaDatotek, _ime, None)          # podedovani preizkusi tecejo v svoji datoteki


VRSTICA = """
var el = {};
function $(id) { return el[id] || (el[id] = { id: id, hidden: true, disabled: false, value: 0, textContent: "", title: "",
  innerHTML: "", atr: {}, classList: { toggle: function () {} }, setAttribute: function (k, v) { this.atr[k] = v; },
  focus: function () {}, appendChild: function () {} }); }
var document = { createElement: function () { return { remove: function () {} }; } };
var S = { mediaDragging: false }, kat = { aktivni: null }, IZ = { z: null };
function t(k) { return k; } function svg(x) { return x; } function nastaviSliko() {}
function oznaciTrenutnoSkladbo() {} function uskladiTrak() { return true; } function spNaTraku() { return false; }
function skladbaKataloga() { return kat.aktivni; } function vrstaNastavitev() { return "0"; }
function zapriVrstoPlosco() {} function zapriMoznosti() {} function narisiGlasnostTraku() {} function narisiVrstoTraku() {}
"""


class Vrstica(unittest.TestCase):
    def setUp(self):
        self.js = _beri("assets", "os", "os.js")
        self.html = _beri("assets", "os", "index.html")

    def _narisi(self, p, item=None):
        koda = "".join(_funkcija(self.js, f) for f in ("casMedija", "znakTraku", "narisiPolozajTraku", "narisiTrak"))
        return _node(VRSTICA + koda + "S.mediaPredvajalnik = %s; kat.aktivni = %s; kat.igra = true; narisiTrak();"
                     "var r = {}; Object.keys(el).forEach(function (k) { r[k] = { skrit: el[k].hidden, onem: el[k].disabled,"
                     " besedilo: el[k].textContent, atr: el[k].atr }; }); console.log(JSON.stringify(r));"
                     % (json.dumps(p), json.dumps(item)))

    FILM = {"stanje": "predvaja", "naslov": "Film", "vrsta": "video", "indeks": 0, "skupaj": 1, "pozicija": 7503,
            "trajanje": 9000, "podnapisi": True, "zvokov": 1}

    def test_film_ima_ves_nabor(self):
        r = self._narisi(self.FILM)
        self.assertEqual((r["mediaBarCas"]["besedilo"], r["mediaBarTrajanje"]["besedilo"]), ("2:05:03", "2:30:00"))
        for g in ("mediaNazaj10", "mediaNaprej10", "mediaBarMoznosti", "mediaBarCelZaslon"):
            self.assertFalse(r[g]["skrit"], g)
        self.assertTrue(r["mediaPremesaj"]["skrit"])

    def test_brez_izbire_in_v_zivo_ni_praznih_gumbov(self):
        r = self._narisi(dict(self.FILM, vrsta="radio", podnapisi=False))
        for g in ("mediaNazaj10", "mediaNaprej10", "mediaBarMoznosti", "mediaBarCelZaslon"):
            self.assertTrue(r[g]["skrit"], g)
        self.assertFalse(self._narisi(dict(self.FILM, podnapisi=False, zvokov=2))["mediaBarMoznosti"]["skrit"])

    def test_plosca_moznosti_narise_samo_zadnji_odgovor(self):
        r = _node("""var S = {}, odgovori = [], narisano = [];
        function $() { return { hidden: false }; }
        function klic() { return { then: function (f) { odgovori.push(f); } }; }
        function narisiMoznosti(m) { narisano.push(m); }
        %s
        naloziMoznosti(); naloziMoznosti(); odgovori[1]("nov"); odgovori[0]("star");
        console.log(JSON.stringify(narisano));""" % _funkcija(_beri("assets", "os", "os.js"), "naloziMoznosti"))
        self.assertEqual(r, ["nov"])

    def test_samostojni_player_vprasa_za_glasnost(self):
        # Brez namizja Safeer OS stanja sistema nihce ne posilja: drsnika glasnosti v vrstici ni bilo nikoli (v zivo).
        veja = _beri("assets", "os", "os.js").split("      if (PREDVAJALNIK) {", 1)[1].split("return;", 1)[0]
        r = _node("""var klici = 0, ob = {};
        function osveziStanje() { klici++; }
        var window = { addEventListener: function (d, f) { ob[d] = f; } };
        (function () { %s })(); var zacetek = klici; ob.focus();
        console.log(JSON.stringify([zacetek, klici]));""" % veja)
        self.assertEqual(r, [1, 2])

    def test_med_nalaganjem_je_korak_na_voljo(self):
        r = self._narisi(dict(self.FILM, pozicija=0, trajanje=0, nalaga=True))
        self.assertFalse(r["mediaNazaj10"]["skrit"] or r["mediaNaprej10"]["skrit"])
        self.assertTrue(r["mediaBarPolozaj"]["skrit"])
        self.assertEqual(r["mediaBarVrsta"]["besedilo"], "izhodNalagam")

    def test_vrsta_datotek_nakljucno_in_ponovi(self):
        r = self._narisi(dict(self.FILM, vrsta="medij", skupaj=5, nakljucno=True, ponovi=False))
        self.assertFalse(r["mediaPremesaj"]["skrit"] or r["mediaPonovi"]["skrit"])
        self.assertEqual((r["mediaPremesaj"]["atr"]["aria-pressed"], r["mediaPonovi"]["atr"]["aria-pressed"]), ("true", "false"))

    def test_youtube_polozaj_samo_iz_njegovega_stanja(self):
        yt = {"naslov": "Pesem", "okno_youtube": True, "zvok": True}
        p = {"stanje": "predvaja", "naslov": "Pesem", "vrsta": "medij", "izvor": "YouTube", "pozicija": 30, "trajanje": 200}
        self.assertFalse(self._narisi(p, yt)["mediaBarPolozaj"]["skrit"])
        self.assertTrue(self._narisi(dict(p, izvor="Datoteka"), yt)["mediaBarPolozaj"]["skrit"])   # ostanek prejsnjega vira

    def test_gumbi_imajo_dostopna_imena_v_vseh_jezikih(self):
        besedila = _beri("assets", "os", "besedila.js")
        for kljuc in ("mediaNazaj10", "mediaNaprej10", "mediaMoznosti", "mediaPodnapisi", "mediaIzklopljeno", "mediaZvocniPosnetek"):
            self.assertEqual(besedila.count('"%s":' % kljuc), 6, kljuc)
        for g, naslov in (("mediaNazaj10", "mediaNazaj10"), ("mediaNaprej10", "mediaNaprej10"),
                          ("mediaBarMoznosti", "mediaMoznosti"), ("mediaBarCelZaslon", "celozaslonsko")):
            self.assertRegex(self.html, r'id="%s"[^>]*data-naslov="%s"' % (g, naslov))
        for jezik in os_media_besedila.JEZIKI:
            for kljuc in ("nazaj_10", "naprej_10", "ustavi", "predvajaj"):
                self.assertNotIn(os_media_besedila.besedilo(kljuc, jezik), ("", kljuc), (jezik, kljuc))


if __name__ == "__main__":
    unittest.main()
