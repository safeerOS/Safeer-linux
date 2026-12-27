"""Regresijski preizkusi za najdbe PREGLED-136 (QR vabilo, sistemska sporocila, zrcalo skrivnosti, skrivni dodatki, HTTPS)."""
import hashlib
import json
import os
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from core import https_nadgradnja as H  # noqa: E402
from core import link_hub, link_hub_streznik, link_kazalec, os_katalog, skrivni_dodatki  # noqa: E402


class _LaznaPovezava:
    def __init__(self, pid="p1"):
        self.podatki = {"id": pid}
        self.poslano = []

    def poslji(self, besedilo):
        self.poslano.append(json.loads(besedilo))


class TestPregled136(unittest.TestCase):
    def test_qr_vabilo_s_presledkom_se_porabi_enkrat(self):
        # PREGLED-136 #5: qr_id z vodilnim/koncnim presledkom ne sme izdati drugega zetona.
        hub = link_hub_streznik.Hub()
        qr_id, skrivnost = hub.ustvari_pridruzitev(link_hub_streznik.ZASLON)
        z1, n1 = hub.pridruzi(" " + qr_id + " ", skrivnost, "naprava-1", "Prva")
        self.assertIsNotNone(z1)
        self.assertIsNone(n1)
        z2, n2 = hub.pridruzi(" " + qr_id + " ", skrivnost, "naprava-2", "Druga")
        self.assertIsNone(z2)
        self.assertEqual(n2, "qr_ne_obstaja")

    def test_qr_prijava_preklic_s_presledkom_odstrani_vnos(self):
        # PREGLED-136 #5: preklici_qr s presledkom mora dejansko odstraniti vnos.
        hub = link_hub_streznik.Hub()
        odtis = hashlib.sha256(b"tajna-koda").hexdigest()
        qr_id, napaka = hub.zacni_qr("naprava-qr", "TV", "android", odtis, "poll-secret-12345678")
        self.assertIsNone(napaka)
        self.assertTrue(hub.preklici_qr(" " + qr_id + " ", "naprava-qr", "poll-secret-12345678"))
        self.assertFalse(hub.preklici_qr(qr_id, "naprava-qr", "poll-secret-12345678"))

    def test_hub_blokira_sistemska_sporocila_naprave(self):
        # PREGLED-136 #6: prijavljena naprava ne sme posredovati cast.devices / trust.update / pair.code drugi napravi.
        hub = link_hub_streznik.Hub()
        p1, p2 = _LaznaPovezava("dev-a"), _LaznaPovezava("dev-b")
        hub.obdelaj(p1, json.dumps({"id": "1", "type": "cast.register",
                                    "payload": {"device_id": "dev-a", "name": "A", "role": "receiver",
                                                "capabilities": ["url"], "platform": "tv", "protocol": "1"}}))
        hub.obdelaj(p2, json.dumps({"id": "2", "type": "cast.register",
                                    "payload": {"device_id": "dev-b", "name": "B", "role": "receiver",
                                                "capabilities": ["url"], "platform": "tv", "protocol": "1"}}))
        p2.poslano.clear()
        for tip in ("cast.devices", "cast.devices.delta", "trust.update", "trust.proposal", "pair.code", "pair.done"):
            odg = json.loads(hub.obdelaj(p1, json.dumps({"id": "x", "type": tip, "target": "dev-b", "payload": {}})))
            self.assertEqual(odg["status"], "rejected", tip)
            self.assertEqual(odg["error_code"], "sistemsko", tip)
        self.assertEqual(p2.poslano, [])

    def test_zrcalo_ne_prepise_poskodovane_datoteke_in_pozabi_skrivnost(self):
        # PREGLED-136 #2 in #3: poskodovan JSON ne sme biti prepisan s praznim slovarjem; pozabi izbrise iz zrcala.
        with tempfile.TemporaryDirectory() as d:
            pot = os.path.join(d, "zrcalo.json")
            prej = os_katalog.ZRCALO_POT
            os_katalog.ZRCALO_POT = pot
            try:
                with open(pot, "w", encoding="utf-8") as f:
                    f.write("{pokvarjeno")
                os_katalog._zrcalo_shrani("nova", "tajno")
                with open(pot, encoding="utf-8") as f:
                    self.assertEqual(f.read(), "{pokvarjeno")
                os.unlink(pot)
                os_katalog._zrcalo_shrani("k1", "v1")
                os_katalog._zrcalo_shrani("k2", "v2")
                self.assertEqual(os_katalog._zrcalo_beri(), {"k1": "v1", "k2": "v2"})
                os_katalog._zrcalo_pozabi("k1")
                self.assertEqual(os_katalog._zrcalo_beri(), {"k2": "v2"})
            finally:
                os_katalog.ZRCALO_POT = prej
                os_katalog._ZRCALO_POZABLJENO.discard("k1")
                os_katalog._ZRCALO_POZABLJENO.discard("k2")
                os_katalog._ZRCALO_POZABLJENO.discard("nova")

    def test_skrivni_dodatki_drugi_kljuc_in_poizvedba(self):
        # PREGLED-136 #9: kljuc v poizvedbi se ohrani ob dejanski(); drugi kljuc za nadomestkom dodatka se skrije.
        dodatek = "https://addon.example/manifest.json?api_key=MOJ_SKRIVNI_KLJUC_123456"
        p = skrivni_dodatki.skrivna_predpona_dodatka(dodatek)
        self.assertIsNotNone(p)
        self.assertIn("api_key=MOJ_SKRIVNI_KLJUC_123456", p)
        z = skrivni_dodatki.odkleni(dodatek)
        self.assertNotIn("MOJ_SKRIVNI_KLJUC_123456", z)
        self.assertTrue(z.endswith("/manifest.json"))
        self.assertEqual(skrivni_dodatki.dejanski(z), dodatek)
        osnova_z = z[:-len("/manifest.json")]
        self.assertEqual(skrivni_dodatki.dejanski(osnova_z + "/catalog/movie.json"),
                         "https://addon.example/catalog/movie.json?api_key=MOJ_SKRIVNI_KLJUC_123456")

        osnova = "https://stremio.example/apikey=PRVI_KLJUC_1234567890"
        skrivni_dodatki.odkleni(osnova + "/manifest.json")
        tok = osnova + "/stream/movie?token=DRUGI_ZETON_ABCDEF123456"
        skrit_tok = skrivni_dodatki.skrij_tok(tok)
        self.assertNotIn("PRVI_KLJUC_1234567890", skrit_tok)
        self.assertNotIn("DRUGI_ZETON_ABCDEF123456", skrit_tok)
        self.assertEqual(skrivni_dodatki.dejanski(skrit_tok), tok)

    def test_https_preusmeritev_na_drug_http_gostitelj_brez_zanke(self):
        # PREGLED-136 #15: https://a.example -> http://b.example -> ne sprozi neskoncne zanke.
        class _Dogodek:
            STARTED, REDIRECTED, COMMITTED, FINISHED = range(4)

        W = types.SimpleNamespace(LoadEvent=_Dogodek, network_error_quark=lambda: "net",
                                  NetworkError=types.SimpleNamespace(CANCELLED="CANCELLED"))

        class _GLib:
            def __init__(self):
                self.prosto = []
            def timeout_add(self, _ms, _cb):
                return 1
            def source_remove(self, _st):
                pass
            def idle_add(self, cb):
                self.prosto.append(cb)
            def pozeni(self):
                while self.prosto:
                    self.prosto.pop(0)()

        class _Pogled:
            def __init__(self):
                self.uri = ""
                self.nalozeno = []
                self.ustavljen = 0
            def connect(self, _ime, _cb):
                pass
            def get_uri(self):
                return self.uri
            def load_uri(self, uri):
                self.nalozeno.append(uri)
            def stop_loading(self):
                self.ustavljen += 1

        p, g, s = _Pogled(), _GLib(), H.Seja()
        v = H.Pogled(p, s, W, g, lambda _u: "GET")
        p.uri = "http://a.example/"
        v.load_changed(p, _Dogodek.STARTED)
        self.assertEqual(p.ustavljen, 1)
        g.pozeni()
        self.assertEqual(p.nalozeno, ["https://a.example/"])
        # Streznik preusmeri na http://b.example/: zabelezi povratek za a.example in b.example, ne nadgrajuje znova.
        p.uri = "http://b.example/"
        v.load_changed(p, _Dogodek.REDIRECTED)
        g.pozeni()
        self.assertEqual(p.nalozeno, ["https://a.example/"])
        self.assertIsNone(s.nadgradnja("http://a.example/", "GET"))
        self.assertIsNone(s.nadgradnja("http://b.example/", "GET"))

    def test_kazalec_sprememba_predpomni_sliko_in_png_velja(self):
        # Predpomnjenje oblike kazalca in hiter PNG (1. 12. 2026).
        surov = link_kazalec.png(2, 2, [0xFFFFFFFF, 0x00000000, 0x80402010, 0xFF112233])
        self.assertTrue(surov.startswith(b"\x89PNG\r\n\x1a\n"))
        sp = link_kazalec.Sprememba()
        m1 = sp.naslednje({"x": 10, "y": 20, "serija": 1, "ime": "left_ptr", "viden": True,
                           "png": surov, "xhot": 1, "yhot": 2}, (0, 0), (1920, 1080), (1920, 1080))
        self.assertIn("slika", m1)
        m2 = sp.naslednje({"x": 15, "y": 25, "serija": 1, "ime": "left_ptr", "viden": True},
                          (0, 0), (1920, 1080), (1920, 1080))
        self.assertEqual(m2["kazalec"], [15, 25])
        self.assertNotIn("slika", m2)
        self.assertTrue(link_hub._isti_odtis("AA:BB", "aabb"))
        self.assertFalse(link_hub._isti_odtis("AA:BB", "aabc"))


if __name__ == "__main__":
    unittest.main()


# --- PREGLED-137: regresije popravkov ---------------------------------------------------------------

def test_za_prikaz_ne_pusti_dela_kljuca_v_poizvedbi():
    from core import skrivni_dodatki as sd
    for kljuc in ("MOJ_SKRIVNI_KLJUC_123456", "123456"):
        izhod = sd.za_prikaz("https://addon.example/manifest.json?api_key=" + kljuc)
        assert kljuc not in izhod and "api_key" not in izhod, izhod


def test_build_deb_oznaka_webkit_postinst_je_v_prvem_stolpcu():
    # vstavi_skripte.sh zahteva celovrsticno ujemanje (grep -cx): zamaknjena oznaka zlomi gradnjo paketa.
    import os
    koren = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for ime in ("build_deb.sh", "build_os_deb.sh"):
        vrstice = open(os.path.join(koren, ime), encoding="utf-8").read().splitlines()
        oznake = [v for v in vrstice if "@safeer-webkit-postinst@" in v]
        assert oznake and all(v == "# @safeer-webkit-postinst@" for v in oznake), (ime, oznake)


# --- PREGLED-138: N1, N2, N3, N4 ----------------------------------------------------------------------

def test_za_prikaz_in_zakrij_skrijeta_drugi_kljuc_za_nadomestkom():
    # PREGLED-138 N1: tudi drugi kljuc v poti za nadomestkom safeer-skrito-... ne sme uiti v dnevnik.
    from core import skrivni_dodatki as sd
    osnova = "https://stremio.example/apikey=PRVI_KLJUC_1234567890"
    sd.odkleni(osnova + "/manifest.json")
    url_pot = osnova + "/resolve/realdebrid/DRUGI_KLJUC_ABCDEF123456/movie.mkv"
    zakrito = sd.zakrij("redirect " + url_pot)
    assert "PRVI_KLJUC_1234567890" not in zakrito, zakrito
    assert "DRUGI_KLJUC_ABCDEF123456" not in zakrito, zakrito
    # Pravilo gostitelja (webtor /s/<koda>) velja tudi za ostanek za nadomestkom.
    assert "AbC7" not in sd.za_prikaz("https://webtor.io/safeer-skrito-0123456789abcdef/s/AbC7")
    # Obicajna pot brez druge skrivnosti ostane vidna.
    assert sd.za_prikaz(sd.skrij(osnova + "/manifest.json")).endswith("/…/manifest.json")


def test_os_katalog_zrcalo_brez_zaklepa_ne_pise_in_ne_ustvari_mape():
    # PREGLED-137 #3 + PREGLED-138 N2: drzi=False ne prepise zrcala; pozabi na neobstojeci mapi je ne ustvari.
    import contextlib
    from unittest import mock
    from core import os_katalog as K
    from core import shramba_json

    @contextlib.contextmanager
    def ni_zaklepa(_pot):
        yield False

    with tempfile.TemporaryDirectory() as d:
        neobstojeca = os.path.join(d, "manjka", "zrcalo.json")
        pot = os.path.join(d, "zrcalo.json")
        prej = K.ZRCALO_POT
        try:
            K.ZRCALO_POT = neobstojeca
            K._zrcalo_pozabi("neobstojeca")
            assert not os.path.exists(os.path.dirname(neobstojeca))

            K.ZRCALO_POT = pot
            K._zrcalo_shrani("k1", "v1")
            with mock.patch.object(shramba_json, "zaklep_zapisa", ni_zaklepa):
                K._zrcalo_shrani("k2", "v2")
                K._zrcalo_pozabi("k1")
            assert K._zrcalo_beri() == {"k1": "v1"}
        finally:
            K.ZRCALO_POT = prej
            K._ZRCALO_POZABLJENO.discard("neobstojeca")
            K._ZRCALO_POZABLJENO.discard("k1")
            K._ZRCALO_POZABLJENO.discard("k2")


def test_crpaj_kms_nastavi_kodek_na_procesu():
    # PREGLED-137 #6 + PREGLED-138 N4: na poti KMS (fps=None) mora _crpaj nastaviti proces.kodek.
    import io
    from core import link_zaslon as Z

    class _LazniProces:
        def __init__(self):
            self.stdout = io.BytesIO(b"")
            self.kodek = "h264"

    z = Z.Zaslon.__new__(Z.Zaslon)
    z._seja_st = 1
    z._zakasnitev_slike = None
    p = _LazniProces()
    z._crpaj(p, Z.OKVIR_SLIKA, None, 1024, kodek="hevc", fps=None)
    assert p.kodek == "hevc"


# --- PREGLED-137: preostale najdbe #5, #7, #8 ---------------------------------------------------------

def test_dejanski_in_skrij_tok_robni_primeri_137_5():
    from core import skrivni_dodatki as sd
    dodatek = "https://addon.example/manifest.json?api_key=MOJ_SKRIVNI_KLJUC_123456"
    z = sd.odkleni(dodatek)
    osnova_z = z[:-len("/manifest.json")]
    assert sd.dejanski(osnova_z + "?page=2") == "https://addon.example?api_key=MOJ_SKRIVNI_KLJUC_123456&page=2"
    assert sd.dejanski(osnova_z + "/catalog/m.json#frag") == (
        "https://addon.example/catalog/m.json?api_key=MOJ_SKRIVNI_KLJUC_123456#frag"
    )
    skrit = sd.skrij_tok(" " + osnova_z + "/stream?token=DRUGI_ZETON_9876543210")
    assert "DRUGI_ZETON_9876543210" not in skrit, skrit


def test_je_krajevni_naslov_ipv6_zavrne_6to4_teredo_in_nedolocen():
    from core import link_hub_streznik as H
    assert H._je_krajevni_naslov("fe80::1") is True
    assert H._je_krajevni_naslov("fd12:3456::1") is True
    assert H._je_krajevni_naslov("::1") is True
    assert H._je_krajevni_naslov("::FFFF:192.168.1.5") is True
    assert H._je_krajevni_naslov("::FFFF:8.8.8.8") is False
    assert H._je_krajevni_naslov("2002:0808:0808::1") is False
    assert H._je_krajevni_naslov("2001::1") is False
    assert H._je_krajevni_naslov("2001:db8::1") is False
    assert H._je_krajevni_naslov("::") is False


def test_ws_odjemalec_zavrne_presledek_pred_povezavo_in_neascii_accept():
    import pytest
    from core import link_hub as LH
    with pytest.raises(ValueError):
        LH.WsOdjemalec("ws://127.0.0.1:9/pot s presledkom").odpri()
