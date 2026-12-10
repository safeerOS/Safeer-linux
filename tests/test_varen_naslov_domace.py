"""Pregled popravka L1: preverjen naslov je tisti, na katerega se povezemo; domace omrezje velja po pravilu aplikacije
(core/os_media.py PreverjenSkok): zacetni naslov, ki ga je izbral uporabnik, je lahko domac, z javne strani ne."""
import socket
import urllib.error
import urllib.request
from unittest import mock

import pytest

from core import ikone_strani, varen_naslov
from core.sporocila.chatwoot import ChatwootAdapter

JAVNI, ZASEBNI = "93.184.216.34", "192.168.1.20"


def _dns(*naslovi_po_klicih):
    klici = list(naslovi_po_klicih)

    def odgovor(gostitelj, vrata, *a, **k):
        try:
            socket.inet_aton(gostitelj)
            n = gostitelj
        except OSError:
            n = klici.pop(0) if len(klici) > 1 else klici[0]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (n, vrata))]
    return odgovor


def test_pripet_je_preverjen_naslov_dns_rebinding():
    videno = []

    def odpri(self, zahteva, *a, **k):
        videno.append(zahteva._varen_pripeto[2])
    with mock.patch("socket.getaddrinfo", side_effect=_dns(JAVNI, ZASEBNI)), \
            mock.patch.object(urllib.request.OpenerDirector, "open", odpri):
        varen_naslov.odpri_varno("https://zlo.example/x")
    assert videno == [[JAVNI]]


def test_preusmeritev_na_zaseben_naslov_zavrnjena_s_sporocilom():
    zahteva = urllib.request.Request("http://javna.example/a")
    with mock.patch("socket.getaddrinfo", side_effect=_dns(JAVNI)):
        with pytest.raises(urllib.error.HTTPError, match="zavrnjena"):
            varen_naslov.VarenSkok(dovoli_http=True).redirect_request(
                zahteva, None, 302, "Found", {}, "http://169.254.169.254/ukradeno")


class _Odgovor:
    def __init__(self, telo, vrsta):
        self.telo, self.headers = telo, {"Content-Type": vrsta}

    def read(self, n):
        return self.telo[:n]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _ikona(stran, href, naslov_strani):
    odprti = []

    def odpri(self, zahteva, *a, **k):
        odprti.append(zahteva.full_url)
        if zahteva.full_url == stran:
            return _Odgovor(('<link rel="icon" href="%s">' % href).encode(), "text/html")
        return _Odgovor(b"\x89PNG", "image/png")
    with mock.patch("socket.getaddrinfo", side_effect=_dns(naslov_strani)), \
            mock.patch.object(urllib.request.OpenerDirector, "open", odpri):
        return ikone_strani.ikona_strani(stran), odprti


@pytest.mark.parametrize("stran,naslov", [("http://192.168.1.20/", ZASEBNI), ("http://nas.local/", ZASEBNI),
                                          ("https://nas.example/", ZASEBNI)])
def test_domaci_portal_dobi_ikono(stran, naslov):
    ikona, _ = _ikona(stran, "/ikona.png", naslov)
    assert ikona.startswith("data:image/png")


def test_javna_stran_ne_dobi_ikone_iz_domacega_omrezja():
    _, odprti = _ikona("https://javna.example/", "http://192.168.1.1/skrivno.png", JAVNI)
    assert "https://javna.example/" in odprti
    assert not any("192.168" in u for u in odprti)


@pytest.mark.parametrize("url", ["https://chatwoot.lan", "https://192.168.1.20", "https://localhost:3000",
                                 "http://localhost:3000", "https://chatwoot.example.test",
                                 "http://192.168.1.1"])
def test_chatwoot_dovoljeni_naslovi(url):
    with mock.patch("core.sporocila.chatwoot.urlopen", return_value=_Odgovor(b"{}", "application/json")) as u, \
            mock.patch.object(_Odgovor, "read", lambda self, n=-1: self.telo):
        ChatwootAdapter("cw", url, 1, "zeton")._api("/x")
    assert u.called


@pytest.mark.parametrize("url", ["file:///etc/passwd", "http://93.184.216.34", "http://chatwoot.example.test"])
def test_chatwoot_zeton_ne_gre_v_cistopisu(url):
    with mock.patch("core.sporocila.chatwoot.urlopen") as u:
        with pytest.raises(ValueError):
            ChatwootAdapter("cw", url, 1, "zeton")._api("/x")
    assert not u.called


def test_odlocitev_domace_izhaja_iz_pripetih_naslovov():
    """DNS portala odgovori najprej javno, nato zasebno: javna stran ne sme dobiti dovoljenja za domace omrezje."""
    _, odprti = _ikona("http://zlo.example/", "/skrivno.png", JAVNI)
    assert odprti
    odprti = []

    def odpri(self, zahteva, *a, **k):
        odprti.append(zahteva.full_url)
        return _Odgovor(b'<link rel="icon" href="/skrivno.png">', "text/html")
    with mock.patch("socket.getaddrinfo", side_effect=_dns(JAVNI, ZASEBNI)), \
            mock.patch.object(urllib.request.OpenerDirector, "open", odpri):
        ikone_strani.ikona_strani("http://zlo.example/")
    assert not any("skrivno" in u for u in odprti)


def test_povezava_gre_na_preverjen_naslov_ne_na_ime():
    """Brez pripenjanja bi se http.client povezal na ime in ga razresil znova (DNS rebinding)."""
    cilji = []

    def povezi(naslov, *a, **k):
        cilji.append(naslov[0])
        raise OSError("preizkus: brez omrezja")
    with mock.patch("socket.getaddrinfo", side_effect=_dns(JAVNI, ZASEBNI)), \
            mock.patch("socket.create_connection", side_effect=povezi), \
            mock.patch("urllib.request.getproxies", return_value={}):
        with pytest.raises(urllib.error.URLError):
            varen_naslov.odpri_varno("http://zlo.example/x", dovoli_http=True)
    assert cilji == [JAVNI]


def test_odstotni_zapis_v_imenu_je_zavrnjen():
    with mock.patch("socket.getaddrinfo", side_effect=_dns(JAVNI)):
        with pytest.raises(varen_naslov.ZavrnjenNaslov):
            varen_naslov.preveri_naslov("https://a%2eb.example.com/")


def test_domac_portal_z_napako_strani_se_vedno_dobi_favicon():
    def odpri(self, zahteva, *a, **k):
        if zahteva.full_url == "http://192.168.1.20/":
            raise urllib.error.HTTPError(zahteva.full_url, 401, "prijava", {}, None)
        return _Odgovor(b"\x89PNG", "image/png")
    with mock.patch("socket.getaddrinfo", side_effect=_dns(ZASEBNI)), \
            mock.patch.object(urllib.request.OpenerDirector, "open", odpri):
        assert ikone_strani.ikona_strani("http://192.168.1.20/").startswith("data:image/png")


def test_domaci_radio_je_se_vedno_neposredni_zvok():
    from core import os_media
    with mock.patch("socket.getaddrinfo", side_effect=_dns(ZASEBNI)), \
            mock.patch.object(urllib.request.OpenerDirector, "open",
                              lambda self, z, *a, **k: _Odgovor(b"x", "audio/mpeg")):
        assert os_media.je_neposredni_zvok("http://192.168.1.20:8000/tok")


@pytest.mark.parametrize("cilj,ostane", [("https://api.example/b", True), ("https://tujec.example/b", False)])
def test_zeton_ne_gre_s_preusmeritvijo_na_drug_gostitelj(cilj, ostane):
    zahteva = urllib.request.Request("https://api.example/a", headers={"Authorization": "Bearer skrivno"})
    with mock.patch("socket.getaddrinfo", side_effect=_dns(JAVNI)):
        nova = varen_naslov.VarenSkok().redirect_request(zahteva, None, 302, "Found", {}, cilj)
    assert nova.has_header("Authorization") is ostane


def test_chatwoot_http_po_imenu_samo_v_domacem_omrezju():
    for naslov, sme in ((ZASEBNI, True), (JAVNI, False)):
        with mock.patch("socket.getaddrinfo", side_effect=_dns(naslov)), \
                mock.patch("core.sporocila.chatwoot.urlopen", return_value=_Odgovor(b"{}", "application/json")) as u, \
                mock.patch.object(_Odgovor, "read", lambda self, n=-1: self.telo):
            klepet = ChatwootAdapter("cw", "http://chatwoot.dom:3000", 1, "zeton")
            if sme:
                klepet._api("/x")
            else:
                with pytest.raises(ValueError):
                    klepet._api("/x")
        assert u.called is sme


def test_posredniku_zaupamo_ko_krajevni_dns_ne_pozna_imena():
    def ni_dns(*a, **k):
        raise socket.gaierror("brez DNS")
    with mock.patch("socket.getaddrinfo", side_effect=ni_dns), \
            mock.patch("urllib.request.proxy_bypass", return_value=False):
        with mock.patch("urllib.request.getproxies", return_value={}):
            with pytest.raises(varen_naslov.ZavrnjenNaslov):
                varen_naslov.preveri_naslov("https://api.example/x")
        with mock.patch("urllib.request.getproxies", return_value={"https": "http://posrednik:3128"}):
            assert varen_naslov.preveri_naslov("https://api.example/x")
            izid = []
            with mock.patch.object(urllib.request.OpenerDirector, "open", lambda *a, **k: None):
                varen_naslov.odpri_varno("https://api.example/x", dovoli_domace=None, domace_izid=izid)
            assert izid == [False]  # nerazreseno ime ne dobi dovoljenja za domace omrezje


def test_posrednik_ne_odpre_domacega_naslova():
    with mock.patch("urllib.request.getproxies", return_value={"https": "http://posrednik:3128"}), \
            mock.patch("urllib.request.proxy_bypass", return_value=False):
        with pytest.raises(varen_naslov.ZavrnjenNaslov):
            varen_naslov.preveri_naslov("https://192.168.1.1/")


@pytest.mark.parametrize("naslov", ["::10.0.0.1", "64:ff9b::192.168.1.1", "64:ff9b::127.0.0.1", "::7f00:1",
                                    "2002:c0a8:0101::1", "224.0.0.1", "ff02::1"])
def test_vdelan_zasebni_ali_vecvrstni_naslov_ni_javen(naslov):
    with mock.patch.object(varen_naslov, "_naslovi", return_value=[naslov]):
        with pytest.raises(varen_naslov.ZavrnjenNaslov):
            varen_naslov.preveri_naslov("https://zlo.example/")


def test_nat64_javnega_naslova_ostane_dovoljen():
    with mock.patch.object(varen_naslov, "_naslovi", return_value=["64:ff9b::93.184.216.34"]):
        assert varen_naslov.preveri_naslov("https://javen.example/")


@pytest.mark.parametrize("naslov", ["169.254.169.254", "::ffff:169.254.169.254", "64:ff9b::169.254.169.254"])
@pytest.mark.parametrize("domace", [True, None])
def test_povezavni_lokalni_ipv4_zavrnjen_tudi_doma(naslov, domace):
    with mock.patch.object(varen_naslov, "_naslovi", return_value=[naslov]):
        with pytest.raises(varen_naslov.ZavrnjenNaslov):
            varen_naslov.preveri_naslov("https://doma.lan/", dovoli_domace=domace)


def test_preusmeritev_iz_doma_na_povezavni_lokalni_ipv4_zavrnjena():
    zahteva = urllib.request.Request("http://192.168.1.20/")
    with pytest.raises(urllib.error.HTTPError):
        varen_naslov.VarenSkok(dovoli_domace=True).redirect_request(
            zahteva, None, 302, "Found", {}, "http://169.254.169.254/latest/meta-data/")
