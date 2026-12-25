"""Safeer OS: »Odpri povezavo« iz sporočila in klici v vgrajeni brskalnik.

Tretji neodvisni pregled pred izdajo (7. 10. 2026):
  - povezava z veliko začetnico v shemi (»Https://…«, tako pišejo telefonske tipkovnice) se je v meniju ponudila, klik pa
    ni naredil nič: stran je shemo preverjala brez razlike med velikimi in malimi črkami, gostitelj z razliko;
  - povezava iz sporočila se je odprla v TRENUTNEM zavihku vgrajenega brskalnika in zamenjala stran, ki jo je imel
    uporabnik tam odprto.
Kateri naslovi se v meniju sploh ponudijo (zavajajoči ne), preverja tests/test_os_kopiranje.py.
"""
import os
import types
import unittest
from unittest import mock

from core import os_splet

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def beri(*deli):
    with open(os.path.join(KOREN, *deli), encoding="utf-8") as f:
        return f.read()


class Lupina(unittest.TestCase):
    def setUp(self):
        import safeer_os
        self.os_ = safeer_os

    def _lazna(self):
        lazna = mock.MagicMock()
        lazna._pokazi_spletni_nacin.return_value = True
        lazna._spletni.odpri.return_value = True
        lazna._spletni.odpri_povezavo.return_value = True
        return lazna

    def test_velikost_crk_v_shemi_ni_pomembna(self):
        for naslov in ("Https://example.org/a", "HTTP://EXAMPLE.ORG", "https://example.org/"):
            lazna = self._lazna()
            self.assertTrue(self.os_.SafeerOS._splet(lazna, naslov), naslov)
            lazna._spletni.odpri_povezavo.assert_called_once_with(naslov)

    def test_naslov_ki_se_ne_bo_odprl_ne_zozi_lupine(self):
        # Prej: lupina se je zožila v način Splet, šele nato je brskalnik naslov zavrnil.
        for naslov in ("javascript:alert(1)", "file:///etc/passwd", "ftp://example.org/", "https://", "http:///pot",
                       "example.org", "safeer://home"):
            lazna = self._lazna()
            self.assertFalse(self.os_.SafeerOS._splet(lazna, naslov), naslov)
            lazna._pokazi_spletni_nacin.assert_not_called()
            lazna._spletni.odpri.assert_not_called()
            lazna._spletni.odpri_povezavo.assert_not_called()

    def test_prazen_naslov_samo_pokaze_brskalnik(self):
        lazna = self._lazna()
        self.assertTrue(self.os_.SafeerOS._splet(lazna, ""))
        lazna._pokazi_spletni_nacin.assert_called_once_with()
        lazna._spletni.odpri.assert_not_called()

    def test_povezava_iz_sporocila_gre_v_nov_zavihek(self):
        lazna = self._lazna()
        self.assertTrue(self.os_.SafeerOS._splet(lazna, "https://example.org/", True))
        lazna._spletni.odpri_povezavo.assert_called_once_with("https://example.org/")
        lazna._spletni.odpri.assert_not_called()
        lazna = self._lazna()
        self.assertTrue(self.os_.SafeerOS._splet(lazna, "https://example.org/"))        # brez oznake enako
        lazna._spletni.odpri_povezavo.assert_called_once_with("https://example.org/")
        lazna._spletni.odpri.assert_not_called()

    def test_most_posreduje_nov_zavihek(self):
        self.assertIn('"splet": lambda: self._splet(str(a[0]) if a else "", len(a) > 1 and a[1] in (True, "aplikacija"),\n'
                      '                                         len(a) > 1 and a[1] == "aplikacija"),', beri("safeer_os.py"))

    def test_ploscica_aplikacije(self):
        # B1 (5. 11. 2026): ploscica spletne aplikacije ne prepise strani v trenutnem zavihku.
        lazna = self._lazna()
        lazna._spletni.odpri_aplikacijo.return_value = True
        self.assertTrue(self.os_.SafeerOS._splet(lazna, "https://mail.example/", True, True))
        lazna._spletni.odpri_aplikacijo.assert_called_once_with("https://mail.example/")
        lazna._spletni.odpri.assert_not_called()
        js = beri("assets", "os", "os.js")
        risi = js.split("function narisiSpletnoZacetno() {", 1)[1].split("\n  }\n", 1)[0]
        self.assertIn('odpriVSpletu(a.url, "aplikacija")', risi)
        self.assertIn('[naslov, novZavihek === "aplikacija" ? "aplikacija" : true]', js)

    def test_vse_ploscice_spletnih_aplikacij_uporabijo_isti_zavihek(self):
        # Od 1.0.150 povezava odpre nov zavihek, zato mora ploscica povedati, da je aplikacija (sicer se kopicijo).
        for pot, klic in ((("qml", "Programi.qml"), 'koren.klic("splet", [p.url, "aplikacija"]); return'),
                          (("delovna.js",), 'if (p.naprava === "splet") { klic("splet", [p.url, "aplikacija"]); return; }'),
                          (("delovna.js",), 'function () { klic("splet", [p.url, "aplikacija"]); }'),
                          (("os.js",), 'klic(kotMedij ? "medij" : "splet", kotMedij ? [a.url] : [a.url, "aplikacija"]);'),
                          (("os.js",), 'odpriVSpletu(spletniNaslov, namera.razlog === "aplikacija" && "aplikacija");')):
            self.assertIn(klic, beri("assets", "os", *pot))

    def test_ploscica_aplikacije_brez_glavnega_okna(self):
        # CodeRabbit 9. 11. 2026: brez vidnega glavnega okna (okno razdelka, Safeer Player) gre ploscica v Splet na
        # namizju - tudi tam obstojeci zavihek istega izvora ali nov zavihek, ne trenutni zavihek.
        lazna = self._lazna()
        lazna.okno = None
        lazna._splet_na_namizju.return_value = True
        self.assertTrue(self.os_.SafeerOS._splet(lazna, "https://mail.example/", True, True))
        lazna._splet_na_namizju.assert_called_once_with("https://mail.example/", aplikacija=True)
        for aplikacija, klic in ((True, "odpri_aplikacijo"), (False, "odpri_povezavo")):
            lazna = mock.MagicMock()
            lazna._peskovnik_na_voljo.return_value = True
            with mock.patch.object(self.os_, "x11"), mock.patch.object(self.os_, "_v_ospredje"):
                self.assertTrue(self.os_.SafeerOS._splet_na_namizju(lazna, "https://mail.example/", aplikacija=aplikacija))
            getattr(lazna._spletni_namizje, klic).assert_called_once_with("https://mail.example/")
            for drugi in {"odpri", "odpri_povezavo", "odpri_aplikacijo"} - {klic}:
                getattr(lazna._spletni_namizje, drugi).assert_not_called()


class Brskalnik(unittest.TestCase):
    """VdelaniSplet.odpri_povezavo: stran, ki jo ima uporabnik odprto, ostane."""

    def _brskalnik(self, uri, ima_zavihek=True):
        pogled = mock.Mock()
        pogled.get_uri.return_value = uri
        pogled._safeer_https = None   # brez nadgradnje https (core/https_nadgradnja; https:// ostane enak)
        brskalnik = types.SimpleNamespace(koren=KOREN, trenutni=lambda: pogled if ima_zavihek else None,
                                          nov_zavihek=mock.Mock())
        # Od 4. 11. 2026 nalaganje gre skozi zascito hladnega zagona; brez nje (_zascita_zagona ni) takoj load_uri.
        brskalnik._nalozi_zasciteno = lambda p, u: os_splet.VdelaniSplet._nalozi_zasciteno(brskalnik, p, u)
        return brskalnik, pogled

    def test_v_zavihku_z_zacetno_stranjo_se_odpre_tam(self):
        for uri in (None, "", "file://" + os.path.join(KOREN, "ui", "splet.html")):
            brskalnik, pogled = self._brskalnik(uri)
            self.assertTrue(os_splet.VdelaniSplet.odpri_povezavo(brskalnik, "https://example.org/x"), uri)
            pogled.load_uri.assert_called_once_with("https://example.org/x")
            brskalnik.nov_zavihek.assert_not_called()

    def test_odprta_stran_ostane(self):
        # about:blank je prazno prijavno okno, ki ga je odprla stran: povezava od drugod ga ne zamenja.
        for uri in ("https://banka.example/obrazec", "http://192.0.2.1/", "file:///tmp/dokument.html", "about:blank"):
            brskalnik, pogled = self._brskalnik(uri)
            self.assertTrue(os_splet.VdelaniSplet.odpri_povezavo(brskalnik, "https://example.org/x"), uri)
            pogled.load_uri.assert_not_called()
            brskalnik.nov_zavihek.assert_called_once_with("https://example.org/x")

    def test_brez_zavihka_odpre_novega(self):
        brskalnik, pogled = self._brskalnik("", ima_zavihek=False)
        self.assertTrue(os_splet.VdelaniSplet.odpri_povezavo(brskalnik, "https://example.org/x"))
        brskalnik.nov_zavihek.assert_called_once_with("https://example.org/x")

    def test_neveljaven_naslov(self):
        for naslov in ("javascript:alert(1)", "file:///etc/passwd", "https://", ""):
            brskalnik, pogled = self._brskalnik("https://banka.example/")
            self.assertFalse(os_splet.VdelaniSplet.odpri_povezavo(brskalnik, naslov), naslov)
            pogled.load_uri.assert_not_called()
            brskalnik.nov_zavihek.assert_not_called()


class Aplikacija(unittest.TestCase):
    """VdelaniSplet.odpri_aplikacijo (B1): obstojeci zavihek istega izvora ali odpri_povezavo, nikoli trenutni zavihek."""

    def _brskalnik(self, uriji, trenutni=0):
        pogledi = []
        for uri in uriji:
            p = mock.Mock()
            p.get_uri.return_value = uri
            p._safeer_spi_uri = ""
            pogledi.append(p)
        brskalnik = types.SimpleNamespace(zavihki=[{"pogled": p} for p in pogledi], izberi=mock.Mock(),
                                          odpri_povezavo=mock.Mock(return_value=True),
                                          trenutni=lambda: pogledi[trenutni] if pogledi else None)
        return brskalnik, pogledi

    def test_preklop_na_odprto_aplikacijo(self):
        b, pogledi = self._brskalnik(["https://banka.example/obrazec", "https://mail.example/inbox/3"])
        self.assertTrue(os_splet.VdelaniSplet.odpri_aplikacijo(b, "https://mail.example/"))
        b.izberi.assert_called_once_with(pogledi[1])
        b.odpri_povezavo.assert_not_called()
        for p in pogledi:
            p.load_uri.assert_not_called()

    def test_ni_odprta_nov_zavihek(self):
        b, pogledi = self._brskalnik(["https://banka.example/obrazec"])
        self.assertTrue(os_splet.VdelaniSplet.odpri_aplikacijo(b, "https://mail.example/"))
        b.odpri_povezavo.assert_called_once_with("https://mail.example/")
        b.izberi.assert_not_called()
        pogledi[0].load_uri.assert_not_called()

    def test_drug_izvor_ni_ista_aplikacija(self):
        # http in drug podgostitelj nista isti izvor
        b, _ = self._brskalnik(["http://mail.example/", "https://x.mail.example/"])
        os_splet.VdelaniSplet.odpri_aplikacijo(b, "https://mail.example/")
        b.izberi.assert_not_called()
        b.odpri_povezavo.assert_called_once_with("https://mail.example/")

    def test_neveljaven_naslov(self):
        b, _ = self._brskalnik(["https://mail.example/"])
        self.assertFalse(os_splet.VdelaniSplet.odpri_aplikacijo(b, "javascript:alert(1)"))
        b.izberi.assert_not_called()


if __name__ == "__main__":
    unittest.main()
