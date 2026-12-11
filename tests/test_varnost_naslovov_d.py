"""Odprte varnostne tocke (D5, V1, V2, V7, V8): pripenjanje naslovov in vdelan IPv4. Brez pravega omrezja."""
import contextlib
import http.server
import os
import socket
import tempfile
import threading
import urllib.error
import urllib.request
from unittest import mock

import pytest

from core import debrid, plakati_predpomnilnik as pp, varen_naslov, webtor, zakoniti_viri
from core.sporocila import chatwoot, slike

JAVNI, DOMAC, GUA = "93.184.216.34", "192.168.1.5", "2606:2800:220:1:248:1893:25c8:1946"
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c636000000200"
                    "0001e221bc330000000049454e44ae426082")
NZB = b'<?xml version="1.0"?><nzb xmlns="http://www.newzbin.com/DTD/2003/nzb"><file/></nzb>'


class _Streznik(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.zahteve.append((self.path, dict(self.headers)))
        if self.path.startswith("/skok"):
            self.send_response(302)
            self.send_header("Location", "http://%s/x.png" % DOMAC)
            self.end_headers()
            return
        vrsta, telo = (("image/png", PNG) if self.path.endswith(".png") else
                       ("application/x-nzb", NZB) if self.path.startswith("/nzb") else ("application/json", b"{}"))
        self.send_response(200)
        self.send_header("Content-Type", vrsta)
        self.send_header("Content-Length", str(len(telo)))
        self.end_headers()
        self.wfile.write(telo)

    def log_message(self, *a):
        pass


@pytest.fixture
def streznik():
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Streznik)
    s.zahteve = []
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


@contextlib.contextmanager
def omrezje(imena, na_streznik=(), streznik=None):
    """Lazni DNS (ime -> seznam odgovorov po vrsti, zadnji velja naprej) in povezave: gostitelji iz `na_streznik` gredo
    na krajevni streznik, vsi drugi neuspesno. Vrne seznam gostiteljev, na katere se je koda poskusila povezati."""
    prava_razresitev, prava_povezava = socket.getaddrinfo, socket.create_connection
    klici, povezave = {}, []

    def razresi(ime, vrata, *a, **k):
        if ime not in imena:
            return prava_razresitev(ime, vrata, *a, **k)
        i = klici[ime] = klici.get(ime, -1) + 1
        odgovor = imena[ime][min(i, len(imena[ime]) - 1)]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (n, vrata or 0)) for n in odgovor]

    def povezi(naslov, *a, **k):
        povezave.append(naslov[0])
        if naslov[0] in na_streznik:
            return prava_povezava(("127.0.0.1", streznik.server_address[1]), *a, **k)
        raise OSError("brez omrezja")

    brez_posrednika = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
    with mock.patch.dict(os.environ, brez_posrednika, clear=True), \
            mock.patch.object(socket, "getaddrinfo", razresi), mock.patch.object(socket, "create_connection", povezi):
        yield povezave


# ---------------------------------------------------------------- D5

@pytest.mark.parametrize("naslov", ["64:ff9b::7f00:1", "64:ff9b::c0a8:101", "::c0a8:101", "::7f00:1"])
def test_d5_vdelan_ipv4_ni_javen(naslov):
    assert not webtor.javen_ip(naslov)
    assert slike.javni_naslov("x.example", lambda *_: [(0, 0, 0, "", (naslov, 0))]) == ""


def test_d5_javni_ostane_javen():
    for n in (JAVNI, GUA, "64:ff9b::5db8:d822"):
        assert webtor.javen_ip(n)
        assert slike.javni_naslov("x.example", lambda *_: [(0, 0, 0, "", (n, 0))]) == n


# ---------------------------------------------------------------- V2 Chatwoot

def test_v2_zeton_po_http_ne_gre_na_naslov_iz_druge_razresitve():
    a = chatwoot.ChatwootAdapter("k", "http://chat.dom.example", 1, zeton="t")
    with omrezje({"chat.dom.example": [[DOMAC], [JAVNI]]}) as povezave:
        with pytest.raises(Exception):
            a.povezi()
    assert set(povezave) <= {DOMAC}


def test_v2_domaci_chatwoot_po_http_dela(streznik):
    a = chatwoot.ChatwootAdapter("k", "http://chat.dom.example", 1, zeton="t")
    with omrezje({"chat.dom.example": [[DOMAC]]}, {DOMAC, "chat.dom.example"}, streznik):
        a.povezi()
    assert {k.lower(): v for k, v in streznik.zahteve[0][1].items()}.get("api_access_token") == "t", streznik.zahteve


# ---------------------------------------------------------------- V1 debrid

def test_v1_kljuc_po_http_ne_gre_na_javni_naslov():
    with omrezje({"hydra.local": [[JAVNI]]}) as povezave:
        debrid.indeksator_preveri("http://hydra.local", "k" * 32, rok=3)
    assert povezave == []


def test_v1_domaci_indeksator_po_http_dela(streznik):
    with omrezje({"hydra.local": [[DOMAC]]}, {DOMAC, "hydra.local"}, streznik):
        debrid.indeksator_preveri("http://hydra.local", "k" * 32, rok=3)
    assert len(streznik.zahteve) == 1


def test_v1_nzb_javnega_indeksatorja_ne_gre_v_domace_omrezje():
    with omrezje({"ix.example": [[JAVNI]], "nzb.example": [[DOMAC]]}) as povezave:
        assert debrid.usenet_nzb("https://nzb.example/get?apikey=k", 3, "https://ix.example")[0] is None
    assert povezave == []


def test_v1_nzb_domacega_indeksatorja_dela(streznik):
    with omrezje({"hydra.local": [[DOMAC, GUA]]}, {DOMAC, GUA}, streznik):
        assert debrid.usenet_nzb("http://hydra.local/nzb", 3, "http://hydra.local") == (NZB, "")


def test_v1_local_z_javnim_ipv6_gre_samo_na_domaci_naslov(streznik):
    with omrezje({"hydra.local": [[DOMAC, GUA]]}, {DOMAC, GUA, "hydra.local"}, streznik) as povezave:
        debrid.indeksator_preveri("http://hydra.local", "k" * 32, rok=3)
    assert povezave == [DOMAC] and len(streznik.zahteve) == 1


# ---------------------------------------------------------------- V7 zakoniti viri

def test_v7_tok_in_stran_postaje_ne_v_domace_omrezje():
    viri = zakoniti_viri.ZakonitiViri()
    with omrezje({"radio.example": [[DOMAC]]}) as povezave:
        assert viri._glava_toka("https://radio.example/stream") is None
        assert viri.tokovi_postaje({"domaca_stran": "https://radio.example/"}) == []
    assert povezave == []


def test_v7_javna_postaja_gre_na_preverjeni_naslov():
    viri = zakoniti_viri.ZakonitiViri()
    with omrezje({"radio.example": [[JAVNI]]}) as povezave:
        viri._glava_toka("https://radio.example/stream")
    assert povezave == [JAVNI]


def test_v7_katalog_ne_sledi_v_domace_omrezje(streznik):
    viri = zakoniti_viri.ZakonitiViri()
    # Privzeti odpiralec kataloga, dodan samo http: sicer zahteva pade ze pred povezavo in preusmeritev ni preizkusena.
    s_http = lambda z, **k: varen_naslov.odpri_varno(z, dovoli_http=True, **k)  # noqa: E731
    with mock.patch.object(zakoniti_viri, "odpri_varno", s_http), \
            omrezje({"api.example": [[JAVNI]]}, {JAVNI, "api.example", DOMAC}, streznik) as povezave:
        with pytest.raises(OSError):
            viri._json("http://api.example/skok")
    assert [p for p, _ in streznik.zahteve] == ["/skok"] and povezave == [JAVNI]


# ---------------------------------------------------------------- V8 plakati

def _plakat(url, imena, na_streznik, streznik):
    with tempfile.TemporaryDirectory() as m, mock.patch.dict(os.environ, {"SAFEER_PLAKATI_MAPA": m}):
        with omrezje(imena, na_streznik, streznik) as povezave:
            return pp.predpomni(url), povezave


def test_v8_dns_rebinding_ne_pride_do_zanke(streznik):
    pot, povezave = _plakat("http://slike.example/a.png", {"slike.example": [[JAVNI], ["127.0.0.1"]]},
                            {JAVNI, "slike.example"}, streznik)
    assert povezave == [JAVNI]


def test_v8_javni_streznik_ne_preusmeri_v_domace_omrezje(streznik):
    pot, povezave = _plakat("http://slike.example/skok", {"slike.example": [[JAVNI]]},
                            {JAVNI, "slike.example", DOMAC}, streznik)
    assert pot is None and DOMAC not in povezave


@pytest.mark.parametrize("ime,naslovi", [(DOMAC, None), ("nas.local", [[DOMAC, GUA]])])
def test_v8_plakat_domacega_streznika_dela(streznik, ime, naslovi):
    pot, _ = _plakat("http://%s/a.png" % ime, {ime: naslovi} if naslovi else {}, {DOMAC, ime, GUA}, streznik)
    assert pot


def test_v8_zanka_ostane_zavrnjena(streznik):
    pot, povezave = _plakat("http://zanka.example/a.png", {"zanka.example": [["127.0.0.1"]]}, set(), streznik)
    assert pot is None and povezave == []


# ---------------------------------------------------------------- V4 zanka (127/8, ::1) tudi z dovoli_domace=True

@pytest.mark.parametrize("cilj", ["127.0.0.1", "127.0.0.2", "[::1]", "[::ffff:127.0.0.1]", "[64:ff9b::7f00:1]", "localhost"])
def test_v4_preusmeritev_iz_domacega_omrezja_na_zanko_zavrnjena(cilj):
    zahteva = urllib.request.Request("http://%s/x" % DOMAC)
    with pytest.raises(urllib.error.HTTPError):
        varen_naslov.VarenSkok(dovoli_http=True, dovoli_domace=True).redirect_request(
            zahteva, None, 302, "Found", {}, "http://%s:8000/y" % cilj)


def test_v4_preusmeritev_znotraj_zanke_dela():
    zahteva = urllib.request.Request("http://127.0.0.1:8096/x")
    assert varen_naslov.VarenSkok(dovoli_http=True, dovoli_domace=True).redirect_request(
        zahteva, None, 302, "Found", {}, "http://127.0.0.1:8096/y") is not None


def _portal_z_ikono_na_zanki(portal_ip, streznik):
    from core import ikone_strani
    stran = b'<link rel="icon" href="http://127.0.0.1:%d/ikona.png">' % streznik.server_address[1]

    class _Portal(_Streznik):
        def do_GET(self):
            if self.path != "/portal":
                return super().do_GET()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(stran)))
            self.end_headers()
            self.wfile.write(stran)

    streznik.RequestHandlerClass = _Portal
    with omrezje({"portal.example": [[portal_ip]]}, {portal_ip, "portal.example", "127.0.0.1"}, streznik) as povezave:
        ikone_strani.ikona_strani("http://portal.example/portal")
    return povezave


def test_v4_ikona_s_portala_na_tem_racunalniku_dela(streznik):
    from core import ikone_strani

    class _Portal(_Streznik):
        def do_GET(self):
            if self.path != "/portal":
                return super().do_GET()
            stran = b'<link rel="icon" href="/ikona.png">'
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(stran)))
            self.end_headers()
            self.wfile.write(stran)

    streznik.RequestHandlerClass = _Portal
    with omrezje({}, {"127.0.0.1"}, streznik):      # brez posrednika iz okolja
        ikona = ikone_strani.ikona_strani("http://127.0.0.1:%d/portal" % streznik.server_address[1])
    assert ikona.startswith("data:image/png")


def test_v4_ikona_s_portala_v_domacem_omrezju_ne_na_zanko(streznik):
    assert "127.0.0.1" not in _portal_z_ikono_na_zanki(DOMAC, streznik)


def test_v4_nzb_domacega_indeksatorja_ne_na_zanko():
    with omrezje({"hydra.local": [[DOMAC]]}) as povezave:
        assert debrid.usenet_nzb("https://127.0.0.1:9/nzb", 3, "http://hydra.local")[0] is None
    assert povezave == []


@pytest.mark.parametrize("zanka", ["64:ff9b::7f00:1", "::7f00:1"])
def test_v4_plakat_ne_gre_na_vdelano_zanko(streznik, zanka):
    _pot, povezave = _plakat("http://zanka.example/a.png", {"zanka.example": [[zanka]]}, {zanka}, streznik)
    assert povezave == []


# ---------------------------------------------------------------- pregled 12. 12.: shema, koncna pika, .local po http


@pytest.mark.parametrize("naslov", ["file:///etc/hostname", "data:text/plain,x", "ftp://ftp.example/x"])
def test_zeton_samo_http_in_https(naslov):
    with omrezje({"ftp.example": [[JAVNI]]}) as povezave:
        with pytest.raises(urllib.error.URLError, match="ni dovoljena"):
            varen_naslov.odpri_z_zetonom(urllib.request.Request(naslov), 3)
    assert povezave == []


@pytest.mark.parametrize("naslovi", [[JAVNI], [DOMAC], [DOMAC, GUA], ["127.0.0.1"]])
def test_zeton_po_https_javni_domaci_in_ta_racunalnik(naslovi):
    with omrezje({"strez.example": [naslovi]}) as povezave:
        with pytest.raises(urllib.error.URLError):
            varen_naslov.odpri_z_zetonom(urllib.request.Request("https://strez.example/x"), 3)
    assert povezave == naslovi


def test_zeton_po_https_ne_na_povezavno_lokalni():
    with omrezje({"meta.example": [["169.254.169.254"]]}) as povezave:
        with pytest.raises(urllib.error.URLError):
            varen_naslov.odpri_z_zetonom(urllib.request.Request("https://meta.example/x"), 3)
    assert povezave == []


@pytest.mark.parametrize("ime", ["nas.local.", "router.lan.", "localhost.", "sub.localhost"])
def test_krajevno_ime_s_piko_prek_posrednika(ime):
    with mock.patch.dict(os.environ, {"https_proxy": "http://proxy.example:3128"}, clear=True), \
            mock.patch.object(socket, "getaddrinfo", side_effect=socket.gaierror):
        with pytest.raises(varen_naslov.ZavrnjenNaslov, match="krajevno ime"):
            varen_naslov.preveri_naslov("https://%s/x" % ime)


def test_nzb_po_http_local_z_javnim_ipv6_gre_domov(streznik):
    with omrezje({"hydra.local": [[GUA, DOMAC]]}, {DOMAC, GUA, "hydra.local"}, streznik) as povezave:
        assert debrid.usenet_nzb("http://hydra.local/nzb?apikey=k", 3, "http://hydra.local") == (NZB, "")
    assert povezave == [DOMAC]


def test_nzb_po_http_local_samo_javni_ipv6_zavrnjen():
    with omrezje({"hydra.local": [[GUA]]}) as povezave:
        assert debrid.usenet_nzb("http://hydra.local/nzb?apikey=k", 3, "http://hydra.local")[0] is None
    assert povezave == []


@pytest.mark.parametrize("naslovi", [[DOMAC, GUA], [GUA, DOMAC]])
def test_chatwoot_local_z_javnim_ipv6_dela(streznik, naslovi):
    a = chatwoot.ChatwootAdapter("k", "http://chat.local", 1, zeton="t")
    with omrezje({"chat.local": [naslovi]}, {DOMAC, GUA, "chat.local"}, streznik) as povezave:
        a.povezi()
    assert povezave == [DOMAC] and len(streznik.zahteve) == 1


def test_samo_domaci_velja_tudi_po_preusmeritvi():
    from core import varen_naslov
    skok = varen_naslov.VarenSkok(dovoli_http=True, dovoli_domace=True, samo_domaci=True)
    zahteva = urllib.request.Request("http://hydra.local/nzb?apikey=k")
    with omrezje({"hydra.local": [[GUA]]}):
        with pytest.raises(urllib.error.HTTPError):
            skok.redirect_request(zahteva, None, 302, "Found", {}, "http://hydra.local/nzb2?apikey=k")
