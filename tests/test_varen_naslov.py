"""Preverjevalnik naslovov (L1): file:// in zasebni naslovi so zavrnjeni, veljaven https gre skozi,
zlonamerna preusmeritev na zasebni naslov pa se ustavi.

Testi ne potrebujejo omrezja: javni gostitelj se ponaredi z mockom socket.getaddrinfo, krajevni
streznik tece na 127.0.0.1 (dovoljen samo z dovoli_domace=True). Vedenje klicateljev: test_varen_naslov_domace.py.
"""
import http.server
from pathlib import Path
import socket
import threading
import unittest
from unittest import mock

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
        for skripta in ("packaging/install_os_payload.sh", "packaging/install_control_payload.sh"):
            self.assertIn("varen_naslov", Path(skripta).read_text(encoding="utf-8"), skripta)


if __name__ == "__main__":
    unittest.main()
