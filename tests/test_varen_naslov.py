"""Preverjevalnik naslovov (L1): file:// in zasebni naslovi so zavrnjeni, veljaven https gre skozi,
zlonamerna preusmeritev na zasebni naslov pa se ustavi.

Testi ne potrebujejo omrezja: javni gostitelj se ponaredi z mockom socket.getaddrinfo, krajevni
streznik tece na 127.0.0.1 (dovoljen samo z dovoli_domace=True). Vedenje klicateljev: test_varen_naslov_domace.py.
"""
import contextlib
import http.server
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from unittest import mock

KOREN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOREN / "tools"))

from core import varen_naslov
from core.varen_naslov import ZavrnjenNaslov, odpri_varno, preveri_naslov

JAVNI_IP = "93.184.216.34"  # example.com - samo kot ponarejen javni naslov v mocku


def _javni_getaddrinfo(gostitelj, vrata, *args, **kwargs):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (JAVNI_IP, vrata))]


class PreveriNaslovTest(unittest.TestCase):
    def test_file_zavrnjen(self):
        with self.assertRaises(ZavrnjenNaslov):
            preveri_naslov("file:///etc/passwd")

    def test_ftp_in_gopher_zavrnjena(self):
        for url in ("ftp://example.com/x.m3u", "gopher://example.com/x"):
            with self.assertRaises(ZavrnjenNaslov, msg=url):
                preveri_naslov(url)

    def test_zasebni_ip_zavrnjeni(self):
        for url in ("http://127.0.0.1/x.m3u", "http://127.0.0.1:8080/x",
                    "http://169.254.169.254/latest/meta-data/",
                    "http://192.168.1.1/x", "http://10.0.0.5/x", "http://172.16.0.9/x",
                    "https://127.0.0.1/x"):
            with self.assertRaises(ZavrnjenNaslov, msg=url):
                preveri_naslov(url, dovoli_http=True)

    def test_http_localhost_brez_dovoljenja_zavrnjen_z_dovoljenjem_dovoljen(self):
        with self.assertRaises(ZavrnjenNaslov):
            preveri_naslov("http://localhost:8080/api", dovoli_http=True)
        self.assertEqual(preveri_naslov("http://localhost:8080/api", dovoli_domace=True),
                         "http://localhost:8080/api")

    def test_poverilnice_v_naslovu_zavrnjene(self):
        with self.assertRaises(ZavrnjenNaslov):
            preveri_naslov("https://uporabnik:geslo@example.com/x")

    def test_veljaven_https_gre_skozi(self):
        with mock.patch("socket.getaddrinfo", side_effect=_javni_getaddrinfo):
            self.assertEqual(preveri_naslov("https://example.com/seznam.m3u"),
                             "https://example.com/seznam.m3u")

    def test_http_javni_brez_dovoljenja_zavrnjen_z_dovoljenjem_dovoljen(self):
        with mock.patch("socket.getaddrinfo", side_effect=_javni_getaddrinfo):
            with self.assertRaises(ZavrnjenNaslov):
                preveri_naslov("http://example.com/seznam.m3u")
            self.assertEqual(preveri_naslov("http://example.com/seznam.m3u", dovoli_http=True),
                             "http://example.com/seznam.m3u")

    def test_gostitelj_z_zasebnim_naslovom_v_dns_zavrnjen(self):
        def _mesano(gostitelj, vrata, *args, **kwargs):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (JAVNI_IP, vrata)),
                    (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.1", vrata))]
        with mock.patch("socket.getaddrinfo", side_effect=_mesano):
            with self.assertRaises(ZavrnjenNaslov):
                preveri_naslov("https://example.com/x")

    def test_odpri_varno_file_zavrnjen(self):
        with self.assertRaises(ZavrnjenNaslov):
            odpri_varno("file:///etc/passwd", dovoli_http=True)

    def test_odpri_varno_zasebni_ip_zavrnjen(self):
        with self.assertRaises(ZavrnjenNaslov):
            odpri_varno("http://169.254.169.254/latest/meta-data/", dovoli_http=True)


class _PreusmeritevHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/ok":
            telo = b"deluje"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(telo)))
            self.end_headers()
            self.wfile.write(telo)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):
        pass


class PreusmeritevTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.streznik = http.server.HTTPServer(("127.0.0.1", 0), _PreusmeritevHandler)
        cls.vrata = cls.streznik.server_address[1]
        cls.nit = threading.Thread(target=cls.streznik.serve_forever, daemon=True)
        cls.nit.start()

    @classmethod
    def tearDownClass(cls):
        cls.streznik.shutdown()
        cls.streznik.server_close()

    def test_krajevni_naslov_z_dovoljenjem_deluje(self):
        with odpri_varno(f"http://127.0.0.1:{self.vrata}/ok", dovoli_domace=True, timeout=10) as odgovor:
            self.assertEqual(odgovor.read(), b"deluje")


class TovorTest(unittest.TestCase):
    def test_nov_modul_v_tovorih(self):
        for skripta in ("packaging/install_os_payload.sh",):
            self.assertIn("varen_naslov", Path(skripta).read_text(encoding="utf-8"), skripta)


# --- Preusmeritveni ostanki L1, naloga 2 -------------------------------------
# Klicatelji, ki so imeli zacetni naslov varen, preusmeritev pa nepreverjeno:
# os_media.je_neposredni_zvok in _tmdb/watch_regions, debrid.izmeri,
# podnapisi_splet._odpri, twitch_hls._beri, ci_porocilo.api_iz_zetona ter
# ci_artefakt._api in ci_izdaja._api. Preizkus: dva krajevna streznika (A na
# 127.0.0.1 preusmeri, B na 127.0.0.2 vrne vsebino) + mock DNS, ki zacetno
# ime razresi v javni IP, in mock povezave, ki ta IP pelje na 127.0.0.1.
# Brez popravka gol urlopen preusmeritvi sledi in vsebina pride skozi;
# s popravkom (odpri_varno) se skok na zasebni naslov ustavi.
_TESTNI_GOSTITELJI = ("zacetek.test", "usher.ttvnw.net", "api.themoviedb.org", "api.github.com")
_VRATA_TLS_A = 0  # vrata krajevnega TLS streznika A; nastavi setUpClass
_izvirni_getaddrinfo = socket.getaddrinfo
_izvirni_create_connection = socket.create_connection


def _getaddrinfo_mock(gostitelj, vrata, *args, **kwargs):
    if gostitelj in _TESTNI_GOSTITELJI:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (JAVNI_IP, vrata))]
    return _izvirni_getaddrinfo(gostitelj, vrata, *args, **kwargs)


def _create_connection_mock(naslov, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
    if naslov[0] in _TESTNI_GOSTITELJI or naslov[0] == JAVNI_IP:
        # Fiksni naslovi (TMDB, api.github.com) nimajo vrat v naslovu: 443 peljemo
        # na krajevni TLS streznik A, drugace na ista vrata na 127.0.0.1.
        vrata = _VRATA_TLS_A if naslov[1] == 443 else naslov[1]
        return _izvirni_create_connection(("127.0.0.1", vrata), timeout, source_address)
    return _izvirni_create_connection(naslov, timeout, source_address)


@contextlib.contextmanager
def _mockano_omrezje():
    """Mock DNS + povezava + nepreverjen TLS (samopodpisano potrdilo preizkusa);
    velja enako za gol urlopen (brez popravka) in za odpri_varno (s popravkom).
    Okolje ima lahko http(s)_proxy: brez pociscenja bi urlopen preizkusna
    imena peljal prek proxyja (in TMDB celo na pravi API) namesto na krajevni
    streznik. Globalni odpiralec si proxy zapomni ob prvem klicu, zato ga tu
    pozabimo, da se zgradi nov brez proxyja."""
    brez_proxyja = {k: "" for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
                                    "all_proxy", "ALL_PROXY")}
    star_odpiralec = urllib.request._opener
    with mock.patch("socket.getaddrinfo", side_effect=_getaddrinfo_mock), \
            mock.patch("socket.create_connection", side_effect=_create_connection_mock), \
            mock.patch("ssl._create_default_https_context",
                       return_value=ssl._create_unverified_context()), \
            mock.patch.dict(os.environ, brez_proxyja):
        urllib.request._opener = None
        try:
            yield
        finally:
            urllib.request._opener = star_odpiralec


class _KlicateljRocaj(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        pot = self.path.split("?", 1)[0]
        koda, glave, telo = self.server.tabela.get(pot, (404, {}, b""))
        if isinstance(telo, str):
            telo = telo.encode()
        self.send_response(koda)
        for k, v in glave.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(telo)))
        self.end_headers()
        self.wfile.write(telo)

    def log_message(self, *args):
        pass


class PreusmeritevKlicateljiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mapa = tempfile.mkdtemp(prefix="safeer-varen-naslov-tls-")
        potrdilo = os.path.join(cls.mapa, "p.pem")
        kljuc = os.path.join(cls.mapa, "k.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                        "-subj", "/CN=zacetek.test", "-keyout", kljuc, "-out", potrdilo],
                       check=True, capture_output=True)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(potrdilo, kljuc)
        cls.tls_a = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _KlicateljRocaj)
        cls.tls_a.socket = tls.wrap_socket(cls.tls_a.socket, server_side=True)
        cls.tls_a.tabela = {}
        cls.tls_b = http.server.ThreadingHTTPServer(("127.0.0.2", 0), _KlicateljRocaj)
        cls.tls_b.socket = tls.wrap_socket(cls.tls_b.socket, server_side=True)
        cls.tls_b.tabela = {}
        cls.http_a = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _KlicateljRocaj)
        cls.http_a.tabela = {}
        cls.http_b = http.server.ThreadingHTTPServer(("127.0.0.2", 0), _KlicateljRocaj)
        cls.http_b.tabela = {}
        cls.vrata_tls_a = cls.tls_a.server_address[1]
        global _VRATA_TLS_A
        _VRATA_TLS_A = cls.vrata_tls_a
        cls.vrata_tls_b = cls.tls_b.server_address[1]
        cls.vrata_http_a = cls.http_a.server_address[1]
        cls.vrata_http_b = cls.http_b.server_address[1]
        cls.strezniki = (cls.tls_a, cls.tls_b, cls.http_a, cls.http_b)
        for s in cls.strezniki:
            threading.Thread(target=s.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        for s in cls.strezniki:
            s.shutdown()
            s.server_close()
        shutil.rmtree(cls.mapa, ignore_errors=True)

    def setUp(self):
        # Kljuca TMDB ni v kodi: klicatelja TMDB preizkusa dobita lazen kljuc iz okolja (brez njega se zahteva ne naredi).
        okolje = mock.patch.dict(os.environ, {"SAFEER_TMDB_API_KEY": "ab" * 16})
        okolje.start()
        self.addCleanup(okolje.stop)

    def _nastavi_preusmeritev_tls(self, zacetna_pot, telo_cilj, vrsta="application/json"):
        self.tls_b.tabela = {"/cilj": (200, {"Content-Type": vrsta}, telo_cilj)}
        self.tls_a.tabela = {zacetna_pot: (302, {"Location": "https://127.0.0.2:%d/cilj" % self.vrata_tls_b}, b"")}

    def _nastavi_preusmeritev_http(self, zacetna_pot, telo_cilj, vrsta="audio/mpeg"):
        self.http_b.tabela = {"/zvok": (200, {"Content-Type": vrsta}, telo_cilj)}
        self.http_a.tabela = {zacetna_pot: (302, {"Location": "http://127.0.0.2:%d/zvok" % self.vrata_http_b}, b"")}

    def test_je_neposredni_zvok_zavrne_preusmeritev_na_zasebni_naslov(self):
        self._nastavi_preusmeritev_http("/tok", b"x" * 2048)
        from core import os_media
        with _mockano_omrezje():
            self.assertFalse(os_media.je_neposredni_zvok("http://zacetek.test:%d/tok" % self.vrata_http_a))

    def test_je_neposredni_zvok_brez_preusmeritve_deluje(self):
        self.http_a.tabela = {"/ok": (200, {"Content-Type": "audio/mpeg"}, b"x" * 2048)}
        from core import os_media
        with _mockano_omrezje():
            self.assertTrue(os_media.je_neposredni_zvok("http://zacetek.test:%d/ok" % self.vrata_http_a))

    def test_debrid_izmeri_zavrne_preusmeritev_na_zasebni_naslov(self):
        self._nastavi_preusmeritev_tls("/meritev", b"x" * 131072, "application/octet-stream")
        from core import debrid, debrid_pravila as P
        with _mockano_omrezje():
            self.assertIsNone(debrid.izmeri(P.TORBOX, "https://zacetek.test:%d/meritev" % self.vrata_tls_a))

    def test_podnapisi_odpri_zavrne_preusmeritev_na_zasebni_naslov(self):
        self._nastavi_preusmeritev_tls("/zacetek", b'{"subtitles": []}')
        from core import podnapisi_splet
        with _mockano_omrezje():
            with self.assertRaises(Exception):
                with podnapisi_splet._odpri("https://zacetek.test:%d/zacetek" % self.vrata_tls_a) as o:
                    o.read()

    def test_twitch_beri_zavrne_preusmeritev_na_zasebni_naslov(self):
        self._nastavi_preusmeritev_tls("/x.m3u8", "#EXTM3U\n#EXT-X-VERSION:3\n",
                                       "application/vnd.apple.mpegurl")
        from core import twitch_hls
        with _mockano_omrezje():
            koda, besedilo = twitch_hls._beri("https://usher.ttvnw.net:%d/x.m3u8" % self.vrata_tls_a)
        self.assertNotEqual(koda, 200)
        self.assertEqual(besedilo, "")

    def test_tmdb_watch_regions_zavrne_preusmeritev_na_zasebni_naslov(self):
        self._nastavi_preusmeritev_tls("/3/watch/providers/regions",
                                       b'{"results": [{"iso_3166_1": "SI"}]}')
        from core.os_media import MediaCenter
        mc = object.__new__(MediaCenter)
        mc._tmdb_cache = {}
        with _mockano_omrezje():
            self.assertEqual(mc.watch_regions("sl"), {"regions": []})

    def test_tmdb_zavrne_preusmeritev_na_zasebni_naslov(self):
        self._nastavi_preusmeritev_tls("/3/movie/1", b'{"id": 1, "title": "x"}')
        from core.os_media import MediaCenter
        mc = object.__new__(MediaCenter)
        mc._tmdb_cache = {}
        mc._predpomnilnik_lock = threading.RLock()
        mc._predpomnilnik = {"tmdb": {}, "katalog": {}}
        mc._nalozi_predpomnilnik = lambda: mc._predpomnilnik
        mc._shrani_predpomnilnik = lambda: None
        mc._pocisti_predpomnilnika = lambda: None
        with _mockano_omrezje():
            with self.assertRaises(Exception):
                mc._tmdb("/movie/1")

    def test_ci_artefakt_api_zavrne_preusmeritev_na_zasebni_naslov(self):
        self._nastavi_preusmeritev_tls("/repos/x/y", b'{"ok": true}')
        import ci_artefakt as ca
        with _mockano_omrezje(), mock.patch.dict(
                os.environ, {"GITHUB_API_URL": "https://zacetek.test:%d" % self.vrata_tls_a}):
            with self.assertRaises(Exception):
                ca._api("zeton")("/repos/x/y")

    def test_ci_izdaja_api_zavrne_preusmeritev_na_zasebni_naslov(self):
        self._nastavi_preusmeritev_tls("/repos/x/y", b'{"ok": true}')
        import ci_izdaja as ci
        with _mockano_omrezje(), mock.patch.dict(
                os.environ, {"GITHUB_API_URL": "https://zacetek.test:%d" % self.vrata_tls_a}):
            with self.assertRaises(Exception):
                ci._api("zeton")("/repos/x/y")

    def test_ci_porocilo_api_zavrne_preusmeritev_na_zasebni_naslov(self):
        self._nastavi_preusmeritev_tls("/repos/x", b'{"ok": true}')
        import ci_porocilo as cp
        with _mockano_omrezje():
            with self.assertRaises(Exception):
                cp.api_iz_zetona("zeton")("/repos/x")

    def test_preveri_naslov_gostitelji(self):
        # Allowlist gostiteljev velja za zacetni naslov; VarenSkok jo uporabi tudi za vsak skok.
        with mock.patch("socket.getaddrinfo", side_effect=_javni_getaddrinfo):
            self.assertEqual(preveri_naslov("https://usher.ttvnw.net/x.m3u8", gostitelji=(".ttvnw.net",)),
                             "https://usher.ttvnw.net/x.m3u8")
            with self.assertRaises(ZavrnjenNaslov):
                preveri_naslov("https://example.com/x", gostitelji=(".ttvnw.net",))


class PreusmeritevOstankiTest(unittest.TestCase):
    def test_klicatelji_uporabljajo_varen_naslov(self):
        for pot in ("core/os_media.py", "core/debrid.py", "core/podnapisi_splet.py", "core/twitch_hls.py",
                    "tools/ci_porocilo.py", "tools/ci_artefakt.py", "tools/ci_izdaja.py"):
            besedilo = Path(pot).read_text(encoding="utf-8")
            # assertTrue namesto assertIn: ob padcu ne izpise celotne datoteke.
            self.assertTrue("varen_naslov" in besedilo, pot)
            self.assertTrue("urllib.request.urlopen" not in besedilo, pot)


if __name__ == "__main__":
    unittest.main()
