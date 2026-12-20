"""Krajevni posrednik Safeer Internet Gatewaya: protokoli programov, izbira poti, preklop ob izpadu.

Programi so pravi (vticnice, kjer je mogoce tudi curl), ponudnik je referencni (tests/pomoc_internet.py),
»domaci internet« je sonda z vbrizganim odgovorom.
"""
import json
import hashlib
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import unittest

from core import gneca as gneca_modul
from core import link_internet as li
from core import link_internet_posrednik as lp

import pomoc_internet as pi


class LazniSistemski:
    def __init__(self, podprt=True):
        self._podprt = podprt
        self.klici = []
        self._nastavljen = False

    def podprt(self):
        return self._podprt

    def nastavljen(self):
        return self._nastavljen

    def vklopi(self, vrata):
        self.klici.append(("vklopi", vrata))
        self._nastavljen = True
        return True

    def izklopi(self):
        if self._nastavljen:
            self.klici.append(("izklopi",))
        self._nastavljen = False
        return True

    def ob_zagonu(self):
        self.klici.append(("ob_zagonu",))


class LazniScit:
    """Razresevalnik na 127.0.0.1 kot Scit: ime iz `blokirana` dobi NXDOMAIN, drugo SERVFAIL (kot ob izpadu)."""

    def __init__(self, blokirana=("blokirano.test",)):
        self.blokirana = set(blokirana)
        self.vprasana = []
        self.u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.u.bind(("127.0.0.1", 0))
        self.vrata = self.u.getsockname()[1]
        threading.Thread(target=self._zanka, daemon=True).start()

    def _zanka(self):
        while True:
            try:
                paket, od = self.u.recvfrom(1500)
            except OSError:
                return                                  # zaprto: konec niti
            i, oznake = 12, []
            while i < len(paket) and paket[i]:
                oznake.append(paket[i + 1:i + 1 + paket[i]].decode())
                i += 1 + paket[i]
            ime = ".".join(oznake)
            self.vprasana.append(ime)
            koda = 0x8183 if ime in self.blokirana else 0x8182
            try:
                self.u.sendto(paket[:2] + struct.pack("!HHHHH", koda, 1, 0, 0, 0) + paket[12:i + 5], od)
            except OSError:
                return

    def zapri(self):
        self.u.close()


def _pocakaj(pogoj, rok=5.0):
    konec = time.monotonic() + rok
    while time.monotonic() < konec:
        if pogoj():
            return True
        time.sleep(0.02)
    return pogoj()


class Osnova(unittest.TestCase):
    PROTOKOL = 2

    def setUp(self):
        self.mapa = tempfile.mkdtemp(prefix="safeer-internet-")
        self.odjemalec, self.ponudnik, self.zica = pi.povezi(protokol=self.PROTOKOL)
        self.naprave = [{"id": "tel", "ime": "Telefon", "zmoznosti": ["url", "internet.gateway"]},
                        {"id": "tv", "ime": "Televizor", "zmoznosti": ["url"]}]
        self.fiksna = {"dela": True}
        self.sonda = lp.Sonda(lambda _d: None, cilji=(("x", 1),), dosegljiv=lambda _c, _r: self.fiksna["dela"])
        self.sistemski = LazniSistemski()
        self.obvestila = []
        self.u = lp.InternetUpravitelj(self.odjemalec, lambda: self.naprave, os.path.join(self.mapa, "internet.json"),
                                       sistemski=self.sistemski, obvesti=lambda k, p: self.obvestila.append((k, p)),
                                       sonda=self.sonda, krajevni_cilj=lambda _h: False)   # preizkusi ciljajo 127.0.0.1
        self.u.vrata = 0                       # katerakoli prosta vrata
        self.u.dns_sistema = None              # neodvisno od Scita in DNS tega racunalnika
        self.u.zaupana = lambda _i: True       # krog zaupanja preverja test_samodejno_samo_naprava_iz_kroga
        self.strezniki = []

    def tearDown(self):
        self.u.ustavi()
        for s in self.strezniki:
            s.zapri()
        self.zica.zapri()
        shutil.rmtree(self.mapa, ignore_errors=True)

    def streznik(self, obravnava=pi.odmev):
        s = pi.Streznik(obravnava)
        self.strezniki.append(s)
        return s

    def nacin_izpad(self, **nastavitve):
        """Vklopi nacin »izpad« in pocaka, da zanka sonde opravi svoj prvi krog. Brez tega se njen izid (domaci
        internet dela) lahko vrine med izrecna kroga preizkusa in ponastavi stetje zaporednih enakih izidov -
        preizkus bi bil odvisen od hitrosti racunalnika (padel tek v CI, 4. 10. 2026). Naslednji krog zanke pride
        sele cez SONDA_DELA_S, torej po koncu preizkusa."""
        pred = self.sonda.preverjeno
        izid = self.u.nastavi(nacin="izpad", **nastavitve)
        self.assertTrue(_pocakaj(lambda: self.sonda.preverjeno > pred), "zanka sonde ni opravila prvega kroga")
        with self.sonda._zaklep:        # prvi krog je do konca presojen
            pass
        return izid

    def povezi(self):
        c = socket.create_connection(("127.0.0.1", self.u.posrednik.vrata), timeout=5)
        c.settimeout(8)
        return c

    def socks5(self, host, vrata, ime=True):
        c = self.povezi()
        c.sendall(b"\x05\x01\x00")
        self.assertEqual(c.recv(2), b"\x05\x00")
        if ime:
            c.sendall(b"\x05\x01\x00\x03" + bytes([len(host)]) + host.encode() + struct.pack("!H", vrata))
        else:
            c.sendall(b"\x05\x01\x00\x01" + socket.inet_aton(host) + struct.pack("!H", vrata))
        odgovor = b""
        while len(odgovor) < 10:
            kos = c.recv(10 - len(odgovor))
            if not kos:
                break
            odgovor += kos
        return c, odgovor


class Protokoli(Osnova):
    def setUp(self):
        super().setUp()
        self.u.nastavi(nacin="vedno")

    def test_socks5_z_imenom_gre_skozi_telefon(self):
        s = self.streznik()
        c, odgovor = self.socks5("localhost", s.vrata)
        self.assertEqual(odgovor[:2], b"\x05\x00")
        c.sendall(b"zdravo")
        self.assertEqual(c.recv(100), b"zdravo")
        c.close()
        self.assertEqual(self.ponudnik.odprtih_skupaj, 1)
        self.assertEqual(self.ponudnik.zahtevane_poti, ["mobile"])

    def test_ime_ki_ga_scit_zavrne_ne_gre_skozi_telefon(self):
        scit = LazniScit()
        self.addCleanup(scit.zapri)
        self.u.dns_sistema = ("127.0.0.1", scit.vrata)
        s = self.streznik()
        _c, odgovor = self.socks5("blokirano.test", s.vrata)
        self.assertEqual(odgovor[:2], b"\x05\x04", "program dobi »ime ne obstaja«")
        self.assertEqual(self.ponudnik.zahtevane_poti, [], "telefon imena ne vidi")
        c, odgovor = self.socks5("localhost", s.vrata)    # SERVFAIL (Scit brez krajevnega DNS) ni zavrnitev
        self.assertEqual(odgovor[:2], b"\x05\x00")
        c.close()
        self.assertEqual(self.ponudnik.odprtih_skupaj, 1)

    def test_dovoljeno_ime_si_zapomnimo(self):
        """Dovoljeno ime vprasamo enkrat (~50 ms prek resolved), zavrnjenega vsakic (zavrnitev je takojsnja)."""
        scit = LazniScit()
        self.addCleanup(scit.zapri)
        self.u.dns_sistema = ("127.0.0.1", scit.vrata)
        self.assertFalse(self.u._scit_zavrne("Dovoljeno.test"))
        self.assertFalse(self.u._scit_zavrne("dovoljeno.test."))
        self.assertTrue(self.u._scit_zavrne("blokirano.test"))
        self.assertTrue(self.u._scit_zavrne("blokirano.test"))
        self.assertEqual(scit.vprasana.count("Dovoljeno.test") + scit.vprasana.count("dovoljeno.test"), 1)
        self.assertEqual(scit.vprasana.count("blokirano.test"), 2)
        self.u._dns_dovoljeno.update({"x%d" % i: time.monotonic() + 60 for i in range(lp.NAJVEC_DOVOLJENIH)})
        self.assertFalse(self.u._scit_zavrne("novo.test"))
        self.assertLessEqual(len(self.u._dns_dovoljeno), lp.NAJVEC_DOVOLJENIH, "spomin je omejen")

    def test_scit_zavrne_samo_nxdomain(self):
        scit = LazniScit()
        self.addCleanup(scit.zapri)
        self.assertTrue(lp.scit_zavrne("blokirano.test", ("127.0.0.1", scit.vrata)))
        self.assertFalse(lp.scit_zavrne("dovoljeno.test", ("127.0.0.1", scit.vrata)))
        self.assertFalse(lp.scit_zavrne("blokirano.test", None), "ne vprasamo")
        self.assertFalse(lp.scit_zavrne("127.0.0.1", ("127.0.0.1", scit.vrata)), "naslov IP ni ime")
        self.assertFalse(lp.scit_zavrne("a" * 64 + ".test", ("127.0.0.1", scit.vrata)), "neveljavno ime")
        tih = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        tih.bind(("127.0.0.1", 0))
        self.addCleanup(tih.close)
        zacetek = time.monotonic()
        self.assertFalse(lp.scit_zavrne("blokirano.test", tih.getsockname(), rok=0.2), "brez odgovora ni zavrnitve")
        self.assertLess(time.monotonic() - zacetek, 1.0, "rok je omejen")

    def test_socks5_z_naslovom(self):
        s = self.streznik()
        c, odgovor = self.socks5("127.0.0.1", s.vrata, ime=False)
        self.assertEqual(odgovor[:2], b"\x05\x00")
        c.sendall(b"abc")
        self.assertEqual(c.recv(100), b"abc")
        c.close()

    def test_socks5_samo_connect(self):
        c = self.povezi()
        c.sendall(b"\x05\x01\x00")
        c.recv(2)
        c.sendall(b"\x05\x03\x00\x01\x7f\x00\x00\x01\x00\x50")       # UDP ASSOCIATE
        self.assertEqual(c.recv(10)[:2], b"\x05\x07")
        c.close()
        self.assertEqual(self.ponudnik.odprtih_skupaj, 0)

    def test_socks4a(self):
        s = self.streznik()
        c = self.povezi()
        c.sendall(b"\x04\x01" + struct.pack("!H", s.vrata) + b"\x00\x00\x00\x01" + b"uporabnik\x00" + b"localhost\x00")
        self.assertEqual(c.recv(8)[:2], b"\x00\x5a")
        c.sendall(b"stiri")
        self.assertEqual(c.recv(100), b"stiri")
        c.close()

    def test_http_connect(self):
        s = self.streznik()
        c = self.povezi()
        c.sendall(("CONNECT 127.0.0.1:%d HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n" % (s.vrata, s.vrata)).encode())
        self.assertTrue(c.recv(200).startswith(b"HTTP/1.1 200 "))
        c.sendall(b"tunel")
        self.assertEqual(c.recv(100), b"tunel")
        c.close()

    def test_navaden_http_se_prepise_v_obliko_izvora(self):
        videno = {}

        def http(c):
            zbrano = b""
            while b"\r\n\r\n" not in zbrano:
                zbrano += c.recv(4096)
            videno["glava"] = zbrano.decode()
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
        s = self.streznik(http)
        c = self.povezi()
        c.sendall(("GET http://127.0.0.1:%d/pot/datoteka?x=1 HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n"
                   "Proxy-Connection: keep-alive\r\nProxy-Authorization: Basic skrivnost\r\nAccept: */*\r\n\r\n"
                   % (s.vrata, s.vrata)).encode())
        self.assertTrue(pi.preberi_vse(c, 8).endswith(b"\r\n\r\nok"))
        vrstice = videno["glava"].split("\r\n")
        self.assertEqual(vrstice[0], "GET /pot/datoteka?x=1 HTTP/1.1")
        self.assertIn("Connection: close", vrstice)
        self.assertFalse(any(v.lower().startswith("proxy-") for v in vrstice), "glave za posrednika ne smejo do streznika")
        self.assertIn("Accept: */*", vrstice)

    def test_zahteva_v_obliki_izvora_ni_posredniska(self):
        """Spletna stran, ki poklice http://127.0.0.1:vrata/, ne sme skozi posrednika nikamor."""
        c = self.povezi()
        c.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        self.assertTrue(c.recv(200).startswith(b"HTTP/1.1 400 "))
        self.assertEqual(self.ponudnik.odprtih_skupaj, 0)
        c.close()

    def test_napaka_ponudnika_v_jeziku_programa(self):
        self.ponudnik.dovoljenje = "pending"
        _c, odgovor = self.socks5("localhost", 80)
        self.assertEqual(odgovor[:2], b"\x05\x02", "socks5: »ni dovoljeno«")
        c = self.povezi()
        c.sendall(b"CONNECT example.org:443 HTTP/1.1\r\n\r\n")
        o = c.recv(500).decode()
        self.assertTrue(o.startswith("HTTP/1.1 403 "), o)
        self.assertIn("X-Safeer-Reason: permission_required", o)
        self.assertEqual(self.u.stanje()["napaka"], "permission_required")

    def test_cilj_ne_odgovarja(self):
        prost = socket.socket()
        prost.bind(("127.0.0.1", 0))
        vrata = prost.getsockname()[1]
        prost.close()
        _c, odgovor = self.socks5("127.0.0.1", vrata, ime=False)
        self.assertEqual(odgovor[:2], b"\x05\x05", "socks5: »povezava zavrnjena«")

    @unittest.skipUnless(shutil.which("curl"), "curl ni namescen")
    def test_curl_skozi_socks5_in_http(self):
        def http(c):
            zbrano = b""
            while b"\r\n\r\n" not in zbrano:
                zbrano += c.recv(4096)
            telo = b"x" * 300000
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(telo) + telo)
        s = self.streznik(http)
        vrata = self.u.posrednik.vrata
        for posrednik in ("socks5h://127.0.0.1:%d" % vrata, "http://127.0.0.1:%d" % vrata, "socks4a://127.0.0.1:%d" % vrata):
            # --noproxy '' : curl sicer za 127.0.0.1 posrednika preskoci.
            o = subprocess.run(["curl", "-sS", "--noproxy", "", "-x", posrednik, "-o", "/dev/null", "-w", "%{http_code} %{size_download}",
                                "--max-time", "20", "http://127.0.0.1:%d/velika" % s.vrata], capture_output=True, text=True)
            self.assertEqual(o.stdout.strip(), "200 300000", posrednik + " " + o.stderr)
        self.assertEqual(self.ponudnik.odprtih_skupaj, 3)
        self.assertFalse(self.zica.prekoraceno)


class IzbiraPoti(Osnova):
    def test_izklopljeno_posrednika_ni(self):
        self.assertFalse(self.u.posrednik.tece)
        self.u.nastavi(nacin="izklopljeno")
        self.assertFalse(self.u.posrednik.tece)
        self.assertEqual(self.u.stanje()["nacin"], "izklopljeno")
        self.assertEqual(self.sistemski.klici, [])

    def test_privzeto_samodejno_ob_izpadu_in_gneci(self):
        """Lastnik 5. 11. 2026: telefon pomaga brez vklopa - privzeto ob izpadu in ob gneci (vse nove povezave)."""
        self.assertEqual((self.u.nacin, self.u.gneca, self.u.izbrano), ("izpad", "vse", False))
        st = self.u.stanje()
        self.assertEqual((st["nacin"], st["gneca"]["nastavitev"], st["gneca"]["velja"]), ("izpad", "vse", True))

    def test_stara_privzeta_nastavitev_ni_izbira(self):
        """Do 5. 11. 2026 se je »izklopljeno« shranilo ob vsaki ustavitvi, tudi brez izbire: to ni izbira uporabnika."""
        with open(self.u.pot_nastavitev, "w") as f:
            json.dump({"nacin": "izklopljeno", "naprava": "", "pot": "mobile", "sistemski": True, "gneca": "izklopljeno",
                       "vrata": 47890, "poraba": {}}, f)
        drugi = lp.InternetUpravitelj(self.odjemalec, lambda: self.naprave, self.u.pot_nastavitev, sonda=self.sonda)
        self.assertEqual((drugi.nacin, drugi.gneca, drugi.izbrano), ("izpad", "vse", False))

    def test_izbira_uporabnika_ostane(self):
        """Kdor je nacin ali gneco izbral sam, mu je ne spremenimo - tudi starega »izpad« brez gnece ne."""
        with open(self.u.pot_nastavitev, "w") as f:
            json.dump({"nacin": "izpad", "gneca": "izklopljeno"}, f)
        drugi = lp.InternetUpravitelj(self.odjemalec, lambda: self.naprave, self.u.pot_nastavitev, sonda=self.sonda)
        self.assertEqual((drugi.nacin, drugi.gneca, drugi.izbrano), ("izpad", "izklopljeno", True))
        self.u.nastavi(nacin="izklopljeno")
        self.u.ustavi()
        tretji = lp.InternetUpravitelj(self.odjemalec, lambda: self.naprave, self.u.pot_nastavitev, sonda=self.sonda)
        self.assertEqual((tretji.nacin, tretji.izbrano), ("izklopljeno", True), "izklop uporabnika ostane izklop")
        self.u.nastavi(gneca="oddaje")
        self.u.ustavi()
        cetrti = lp.InternetUpravitelj(self.odjemalec, lambda: self.naprave, self.u.pot_nastavitev, sonda=self.sonda)
        self.assertEqual(cetrti.gneca, "oddaje")

    def test_izpad_dokler_domaci_internet_dela_gre_neposredno(self):
        s = self.streznik()
        self.nacin_izpad(sistemski=True)
        c, odgovor = self.socks5("127.0.0.1", s.vrata, ime=False)
        self.assertEqual(odgovor[:2], b"\x05\x00")
        c.sendall(b"doma")
        self.assertEqual(c.recv(100), b"doma")
        c.close()
        self.assertEqual(self.ponudnik.odprtih_skupaj, 0, "dokler domaci internet dela, telefona ne uporabljamo")
        self.assertFalse(self.u.prek_telefona)
        self.assertNotIn(("vklopi", self.u.posrednik.vrata), self.sistemski.klici)

    def test_izpad_preklopi_na_telefon_in_nazaj(self):
        s = self.streznik()
        self.nacin_izpad(sistemski=True)
        self.fiksna["dela"] = False
        self.sonda.preveri()
        self.assertTrue(self.sonda.dela, "en neuspel krog se ni izpad")
        self.sonda.preveri()
        self.assertFalse(self.sonda.dela)
        self.assertTrue(self.u.prek_telefona)
        self.assertTrue(_pocakaj(lambda: ("vklopi", self.u.posrednik.vrata) in self.sistemski.klici))
        self.assertEqual(self.obvestila[-1][0], "prek_telefona")
        self.assertEqual(self.obvestila[-1][1]["telefon"], "Telefon")
        c, odgovor = self.socks5("127.0.0.1", s.vrata, ime=False)
        self.assertEqual(odgovor[:2], b"\x05\x00")
        c.sendall(b"mobilno")
        self.assertEqual(c.recv(100), b"mobilno")
        c.close()
        self.assertEqual(self.ponudnik.odprtih_skupaj, 1)
        # Domaci internet se vrne: novi tokovi spet neposredno, sistemski posrednik nazaj.
        self.fiksna["dela"] = True
        self.sonda.preveri()
        self.sonda.preveri()
        self.assertFalse(self.u.prek_telefona)
        self.assertTrue(_pocakaj(lambda: self.sistemski.klici[-1] == ("izklopi",)))
        self.assertEqual(self.obvestila[-1][0], "nazaj_doma")
        c, _odgovor = self.socks5("127.0.0.1", s.vrata, ime=False)
        c.close()
        self.assertEqual(self.ponudnik.odprtih_skupaj, 1)

    def test_prva_povezava_ob_izpadu_gre_ze_skozi_telefon(self):
        """Sonda izpada se ni opazila, neposredna povezava pa pade: ta ista povezava mora skozi telefon."""
        s = self.streznik()
        self.nacin_izpad()
        self.fiksna["dela"] = False
        izvirna = socket.create_connection

        def brez_omrezja(naslov, timeout=None, **kw):
            if threading.current_thread().name == "safeer-internet-povezava":
                raise OSError(101, "Network is unreachable")
            return izvirna(naslov, timeout=timeout, **kw)
        socket.create_connection = brez_omrezja
        try:
            c, odgovor = self.socks5("127.0.0.1", s.vrata, ime=False)
        finally:
            socket.create_connection = izvirna
        self.assertEqual(odgovor[:2], b"\x05\x00")
        c.sendall(b"takoj")
        self.assertEqual(c.recv(100), b"takoj")
        c.close()
        self.assertEqual(self.ponudnik.odprtih_skupaj, 1)
        self.assertTrue(self.u.prek_telefona)

    def test_napaka_cilja_ob_delujocem_internetu_ni_izpad(self):
        self.nacin_izpad()
        prost = socket.socket()
        prost.bind(("127.0.0.1", 0))
        vrata = prost.getsockname()[1]
        prost.close()
        _c, odgovor = self.socks5("127.0.0.1", vrata, ime=False)
        self.assertEqual(odgovor[:2], b"\x05\x05")
        self.assertEqual(self.ponudnik.odprtih_skupaj, 0)
        self.assertFalse(self.u.prek_telefona)

    def test_brez_telefona_ni_preklopa(self):
        self.naprave[:] = [n for n in self.naprave if n["id"] != "tel"]
        s = self.streznik()
        self.u.nastavi(nacin="izpad", sistemski=True)
        time.sleep(0.2)
        self.assertEqual(self.sonda.preverjeno, 0.0, "brez telefona v Linku zanka sonde ne meri (brez prometa)")
        self.fiksna["dela"] = False
        self.sonda.preveri()
        self.sonda.preveri()
        self.assertFalse(self.sonda.dela)
        self.assertFalse(self.u.prek_telefona, "brez telefona ni kam preklopiti")
        time.sleep(0.2)
        self.assertNotIn("vklopi", [k[0] for k in self.sistemski.klici])
        # Domaci internet ne dela in telefona ni: povezava se zavrne (ne gre neposredno in ne obvisi).
        _c, odgovor = self.socks5("127.0.0.1", s.vrata, ime=False)
        self.assertEqual(odgovor[:2], b"\x05\x03")
        self.assertEqual(self.u.stanje()["napaka"], "ni_telefona")
        self.assertEqual(self.ponudnik.odprtih_skupaj, 0)

    def test_izbran_telefon_ki_ga_ni_se_ne_zamenja_z_drugim(self):
        self.naprave.append({"id": "tel2", "ime": "Drugi telefon", "zmoznosti": ["internet.gateway"]})
        self.u.nastavi(nacin="vedno", naprava="tel2")
        self.assertEqual(self.u.telefon(), "tel2")
        self.naprave.pop()
        self.assertIsNone(self.u.telefon(), "izbran je bil drug telefon; tega ne uporabimo brez vprasanja")
        self.u.nastavi(naprava="")
        self.assertEqual(self.u.telefon(), "tel")

    def test_samodejno_samo_naprava_iz_kroga(self):
        """Tuja naprava v Linku, ki oglasa internet.gateway, samodejno ne dobi prometa tega racunalnika."""
        self.naprave.insert(0, {"id": "tuj", "ime": "Tuj telefon", "zmoznosti": ["internet.gateway"]})
        self.u.zaupana = lambda i: i == "tel"
        self.assertEqual(self.u.telefon(), "tel", "prvi iz kroga, ne prvi v seznamu")
        self.u.zaupana = lambda _i: False
        self.assertIsNone(self.u.telefon(), "brez naprave iz kroga ni samodejne poti")
        self.assertEqual([t["id"] for t in self.u.telefoni()], ["tuj", "tel"], "vmesnik ju se vedno pokaze")
        self.u.nastavi(naprava="tuj")
        self.assertEqual(self.u.telefon(), "tuj", "izrecna izbira uporabnika velja")
        self.assertFalse(lp.v_krogu_zaupanja(""), "prazen id ni clan")

    def test_sistemski_posrednik_je_privzeto_vklopljen_in_se_da_izklopiti(self):
        """Brez sistemskega posrednika brskalnik ob izpadu ne dela, dokler ga uporabnik rocno ne nastavi."""
        self.assertTrue(self.u.sistemski_vklopljen)
        self.assertEqual(self.sistemski.klici, [], "dokler je nacin izklopljen, se sistema ne dotaknemo")
        self.u.nastavi(nacin="vedno")
        self.assertTrue(_pocakaj(lambda: ("vklopi", self.u.posrednik.vrata) in self.sistemski.klici))
        self.u.nastavi(sistemski=False)
        self.assertTrue(_pocakaj(lambda: self.sistemski.klici[-1] == ("izklopi",)))
        self.u.nastavi(sistemski=True)
        self.assertTrue(_pocakaj(lambda: self.sistemski.klici[-1] == ("vklopi", self.u.posrednik.vrata)))
        self.u.nastavi(nacin="izklopljeno")
        self.assertTrue(_pocakaj(lambda: self.sistemski.klici[-1] == ("izklopi",)))
        self.assertFalse(self.u.posrednik.tece)

    def test_izklopljen_sistemski_posrednik_ostane_izklopljen(self):
        self.u.nastavi(nacin="vedno", sistemski=False)
        time.sleep(0.3)
        self.assertNotIn("vklopi", [k[0] for k in self.sistemski.klici])
        drugi = lp.InternetUpravitelj(self.odjemalec, lambda: self.naprave, self.u.pot_nastavitev, sistemski=LazniSistemski(),
                                      sonda=self.sonda)
        self.assertFalse(drugi.sistemski_vklopljen, "izbira prezivi ponovni zagon")

    def test_po_izklopu_na_vratih_nihce_ne_poslusa(self):
        self.u.nastavi(nacin="vedno")
        vrata = self.u.posrednik.vrata
        socket.create_connection(("127.0.0.1", vrata), timeout=2).close()
        self.u.nastavi(nacin="izklopljeno")

        def zaprto():
            try:
                socket.create_connection(("127.0.0.1", vrata), timeout=1).close()
                return False
            except OSError:
                return True
        self.assertTrue(_pocakaj(zaprto, 3), "posrednik po izklopu se poslusa")

    def test_ustavitev_vrne_sistemski_posrednik(self):
        self.u.nastavi(nacin="vedno", sistemski=True)
        self.assertTrue(_pocakaj(lambda: self.sistemski.nastavljen()))
        self.u.ustavi()
        self.assertFalse(self.sistemski.nastavljen(), "ob izhodu sistemski posrednik ne sme ostati nas")


class DomaceOmrezje(Osnova):
    """Cilji v domacem omrezju gredo vedno neposredno - tudi ko gre internet skozi telefon."""

    def test_kateri_cilji_so_krajevni(self):
        for cilj in ("192.168.0.1", "10.1.2.3", "172.16.5.5", "127.0.0.1", "169.254.10.10", "localhost", "tiskalnik",
                     "nas.local", "Tiskalnik.Local.", "::1", "[fe80::1]", "fd12:3456::1", "fe80::1%eth0"):
            self.assertTrue(lp.je_krajevni_cilj(cilj), cilj)
        for cilj in ("safeer.si", "8.8.8.8", "172.32.0.1", "example.org.", "2606:4700::1111", "local.example.com", "",
                     "192.168.0.1.nip.io", "64:ff9b:1::808:808"):
            self.assertFalse(lp.je_krajevni_cilj(cilj), cilj)

    def test_naprava_v_domacem_omrezju_z_zavitim_naslovom(self):
        """Zavita zanka (::ffff:127.0.0.1, NAT64 64:ff9b:1::/48) je krajevni konec releja, ne domace omrezje -
        isto pravilo kot link_sprotno.vrsta_naslova (6. 11. 2026)."""
        for n in ("::ffff:127.0.0.1", "64:ff9b:1::7f00:1", "64:ff9b::7f00:1", "::", "::1", "127.0.0.1", "8.8.8.8",
                  "64:ff9b:1::808:808", ""):
            self.assertFalse(lp.je_v_domacem_omrezju(n), n)
        for n in ("192.168.1.20", "::ffff:192.168.1.20", "64:ff9b:1::c0a8:114", "fd00::5", "10.0.0.2"):
            self.assertTrue(lp.je_v_domacem_omrezju(n), n)

    def test_krajevni_cilj_ne_gre_skozi_telefon(self):
        s = self.streznik()
        self.u._krajevni_cilj = lp.je_krajevni_cilj
        self.u.nastavi(nacin="vedno")
        c, odgovor = self.socks5("127.0.0.1", s.vrata, ime=False)
        self.assertEqual(odgovor[:2], b"\x05\x00")
        c.sendall(b"tiskalnik")
        self.assertEqual(c.recv(100), b"tiskalnik")
        c.close()
        self.assertEqual(self.ponudnik.odprtih_skupaj, 0, "krajevni cilj ne sme do telefona")
        self.assertEqual(self.zica.gor.po_vrsti.get("internet.open", 0), 0)

    def test_krajevni_cilj_ki_ne_odgovarja_javi_napako(self):
        self.u._krajevni_cilj = lp.je_krajevni_cilj
        self.u.nastavi(nacin="vedno")
        prost = socket.socket()
        prost.bind(("127.0.0.1", 0))
        vrata = prost.getsockname()[1]
        prost.close()
        _c, odgovor = self.socks5("127.0.0.1", vrata, ime=False)
        self.assertEqual(odgovor[0], 5)
        self.assertNotEqual(odgovor[1], 0)
        self.assertEqual(self.ponudnik.odprtih_skupaj, 0)


class StariTelefon(Osnova):
    PROTOKOL = 1

    def test_telefon_brez_nadzora_pretoka_se_ne_uporablja(self):
        self.u.nastavi(nacin="vedno")
        zacetek = time.monotonic()
        _c, odgovor = self.socks5("example.org", 443)
        self.assertEqual(odgovor[:2], b"\x05\x03")
        _c, odgovor = self.socks5("example.org", 443)           # drugic brez ponovnega cakanja na odgovor
        self.assertEqual(odgovor[:2], b"\x05\x03")
        self.assertEqual(self.u.stanje()["napaka"], "old_provider")
        self.assertEqual(self.ponudnik.odprtih_skupaj, 0)
        self.assertLess(time.monotonic() - zacetek, li.ROK_STANJA_S + 3)


    def test_z_diagnosticno_zastavico_dela_brez_oken(self):
        """Samo za diagnostiko: telefon s protokolom 1 se sme uporabiti, ce to rocno vklopimo."""
        s = self.streznik()
        self.u.stari_ponudniki = True
        self.u.nastavi(nacin="vedno")
        c, odgovor = self.socks5("localhost", s.vrata)
        self.assertEqual(odgovor[:2], b"\x05\x00")
        c.sendall(b"zdravo")
        self.assertEqual(c.recv(100), b"zdravo")
        c.close()
        self.assertEqual(self.zica.gor.po_vrsti.get("internet.window", 0), 0, "stari telefon oken ne pozna")


class DiagnosticnaZastavica(Osnova):
    """`stari_ponudniki` ne sme izklopiti nadzora pretoka pri telefonu, ki ga zna (izmerjeno v krogu 102:
    po ponovnem zagonu Controla protokol se ni bil znan, tok je stekel brez oken in obstal po 128 KiB)."""

    def test_nov_telefon_vedno_najprej_vprasamo(self):
        vsebina = os.urandom(600 * 1024)
        s = self.streznik(lambda c: c.sendall(vsebina))
        self.u.stari_ponudniki = True
        self.u.nastavi(nacin="vedno")
        self.assertEqual(self.odjemalec.protokol("tel"), 0, "pred prvo povezavo protokola se ne poznamo")
        c, odgovor = self.socks5("localhost", s.vrata)
        self.assertEqual(odgovor[:2], b"\x05\x00")
        prejeto = pi.preberi_vse(c, 15.0)
        self.assertEqual(hashlib.sha256(prejeto).hexdigest(), hashlib.sha256(vsebina).hexdigest())
        self.assertEqual(self.odjemalec.protokol("tel"), 2)
        self.assertGreaterEqual(self.zica.gor.po_vrsti.get("internet.window", 0), 1, "tok mora teci z okni")
        self.assertFalse(self.zica.prekoraceno)
        c.close()


class NastavitveInStanje(Osnova):
    def test_nastavitve_prezivijo_ponovni_zagon(self):
        self.u.nastavi(nacin="izpad", naprava="tel", sistemski=True, pot="any")
        vrata = self.u.posrednik.vrata
        self.u.ustavi()
        drugi = lp.InternetUpravitelj(self.odjemalec, lambda: self.naprave, self.u.pot_nastavitev, sonda=self.sonda)
        self.assertEqual((drugi.nacin, drugi.naprava, drugi.sistemski_vklopljen, drugi.pot, drugi.vrata),
                         ("izpad", "tel", True, "any", vrata))

    def test_neveljavne_nastavitve(self):
        self.assertFalse(self.u.nastavi(nacin="hitro")["ok"])
        self.assertFalse(self.u.nastavi(pot="satelit")["ok"])
        self.assertEqual((self.u.nacin, self.u.izbrano), ("izpad", False), "neveljavna zahteva ni izbira")

    def test_pokvarjena_datoteka_nastavitev(self):
        with open(self.u.pot_nastavitev, "w") as f:
            f.write("{ni json")
        drugi = lp.InternetUpravitelj(self.odjemalec, lambda: self.naprave, self.u.pot_nastavitev, sonda=self.sonda)
        self.assertEqual(drugi.nacin, "izpad")

    def test_zasedena_vrata_naslednja(self):
        zasedena = socket.socket()
        zasedena.bind(("127.0.0.1", 0))
        zasedena.listen(1)
        self.u.vrata = zasedena.getsockname()[1]
        self.u.nastavi(nacin="vedno")
        self.assertTrue(self.u.posrednik.tece)
        self.assertNotEqual(self.u.posrednik.vrata, zasedena.getsockname()[1])
        self.assertEqual(self.u.stanje()["posrednik"]["vrata"], self.u.posrednik.vrata)
        zasedena.close()

    def test_poraba_se_steje_in_shrani(self):
        s = self.streznik()
        self.u.nastavi(nacin="vedno")
        c, _ = self.socks5("127.0.0.1", s.vrata, ime=False)
        c.sendall(b"x" * 5000)
        prejeto = b""
        while len(prejeto) < 5000:
            prejeto += c.recv(65536)
        c.close()
        self.assertTrue(_pocakaj(lambda: self.u.stanje()["poraba"]["seja"] == 10000))
        stanje = self.u.stanje()
        self.assertEqual(stanje["poraba"]["danes"], 10000)
        self.assertEqual(stanje["poraba"]["mesec"], 10000)
        self.u.ustavi()
        with open(self.u.pot_nastavitev) as f:
            self.assertEqual(json.load(f)["poraba"]["mesec_bajti"], 10000)

    def test_stanje_ima_vse_za_vmesnik(self):
        self.u.nastavi(nacin="vedno")
        self.assertTrue(_pocakaj(self.sistemski.nastavljen), "v nacinu »vedno« je sistemski posrednik nas")
        s = self.u.stanje(vprasaj=True)
        self.assertEqual(s["telefon"], "tel")
        self.assertEqual(s["telefoni"], [{"id": "tel", "ime": "Telefon"}])
        self.assertEqual(s["protokol"], 2)
        self.assertEqual(s["ponudnik"]["permission"], "allowed")
        self.assertFalse(s["brez_odgovora"])
        self.assertTrue(s["posrednik"]["tece"])
        self.assertEqual(s["sistemski"], {"vklopljen": True, "podprt": True, "nastavljen": True})

    def test_stanje_pove_da_telefon_ne_odgovarja(self):
        """Telefon oglasa deljenje, na vprasanje pa molci (starejsi Safeer OS): vmesnik to pove, ne caka v nedogled."""
        self.ponudnik.protokol = 1
        self.u.nastavi(nacin="vedno")
        prej = li.ROK_STANJA_S
        li.ROK_STANJA_S = 0.4
        try:
            # vprasaj() ima privzeti rok kot privzeto vrednost parametra: klicemo ga s krajsim rokom.
            izvirni = self.odjemalec.vprasaj
            self.odjemalec.vprasaj = lambda naprava, cas=0.4: izvirni(naprava, cas)
            s = self.u.stanje(vprasaj=True)
            self.assertIsNone(s["ponudnik"])
            self.assertTrue(s["brez_odgovora"])
            self.assertTrue(self.u.stanje()["brez_odgovora"], "tudi brez novega vprasanja, dokler velja")
        finally:
            li.ROK_STANJA_S = prej

    def test_okolje_za_ukazno_vrstico(self):
        self.u.nastavi(nacin="vedno")
        o = self.u.okolje()
        self.assertEqual(o["ALL_PROXY"], "socks5h://127.0.0.1:%d" % self.u.posrednik.vrata)
        self.assertEqual(o["HTTPS_PROXY"], "http://127.0.0.1:%d" % self.u.posrednik.vrata)


class LazniNadzor:
    """Namesto core/gneca.Nadzornik: gneco preizkus razglasi sam (detektor ima svoje preizkuse v test_gneca.py)."""

    def __init__(self):
        self.gneca = False
        self.ob_spremembi = None
        self.zagonov = 0
        self.tece = False

    def zazeni(self):
        self.zagonov += 1
        self.tece = True

    def ustavi(self):
        self.tece = False
        if self.gneca:
            self.gneca = False
            self.ob_spremembi(False)

    def stanje(self):
        return {"gneca": self.gneca, "osnova_ms": 33.0, "internet_ms": 203.0 if self.gneca else 34.0,
                "prehod_ms": 0.4, "metoda": "icmp", "meri": self.tece}

    def javi(self, gneca):
        self.gneca = gneca
        self.ob_spremembi(gneca)


class Gneca(Osnova):
    """Pomoc ob gneci: domaca linija je zasicena, nove povezave gredo skozi telefon - samo po mobilnem omrezju."""

    def setUp(self):
        super().setUp()
        self.u.ustavi()
        self.naprave[0]["naslov"] = "192.168.1.20"          # telefon je doma (LAN)
        self.nadzor = LazniNadzor()
        self.u = lp.InternetUpravitelj(self.odjemalec, lambda: self.naprave, os.path.join(self.mapa, "internet.json"),
                                       sistemski=self.sistemski, obvesti=lambda k, p: self.obvestila.append((k, p)),
                                       sonda=self.sonda, krajevni_cilj=lambda _h: False, nadzor=self.nadzor)
        self.u.vrata = 0
        self.u.dns_sistema = None
        self.u.zaupana = lambda _i: True
        # Nastavljena pot telefona za izpad; gneca mora vseeno zahtevati mobilno. Izhodisce preizkusov gnece je
        # izklopljeno (vsak preizkus vklopi, kar preverja); privzeto stanje preverja test_privzeto_samodejno.
        self.u.nastavi(pot="any", nacin="izklopljeno", gneca="izklopljeno")

    def tearDown(self):
        super().tearDown()
        self.assertIsNone(gneca_modul.odpiralnik(), "po ustavitvi odpiralnik oddaj ni vec nas")

    def gneca(self, ali=True, vprasaj=True):
        if vprasaj:
            self.assertIsNotNone(self.odjemalec.vprasaj("tel"))
        self.nadzor.javi(ali)

    def odmev_skozi(self, s, besedilo=b"x"):
        c, odgovor = self.socks5("127.0.0.1", s.vrata, ime=False)
        self.assertEqual(odgovor[:2], b"\x05\x00")
        c.sendall(besedilo)
        self.assertEqual(c.recv(100), besedilo)
        return c

    def test_izklopljena_gneca(self):
        self.nacin_izpad()
        st = self.u.stanje()["gneca"]
        self.assertEqual((st["nastavitev"], st["velja"], st["dejavna"]), ("izklopljeno", False, False))
        self.assertEqual(self.nadzor.zagonov, 0, "izklopljena pomoc ob gneci ne meri")
        self.assertIsNone(gneca_modul.odpiralnik())
        self.nadzor.gneca = True                      # tudi ce bi bila gneca, izklopljene pomoci ne uporabimo
        s = self.streznik()
        self.odmev_skozi(s).close()
        self.assertEqual(self.ponudnik.odprtih_skupaj, 0)

    def test_nove_povezave_skozi_mobilno_omrezje_obstojece_ostanejo(self):
        s = self.streznik()
        self.nacin_izpad(gneca="vse", sistemski=True)
        self.assertEqual(self.nadzor.zagonov, 1)
        prej = self.odmev_skozi(s, b"pred")                 # odprta pred gneco: neposredno
        self.assertEqual(self.ponudnik.odprtih_skupaj, 0)
        self.gneca()
        st = self.u.stanje()
        self.assertTrue(st["gneca"]["dejavna"])
        self.assertFalse(st["prek_telefona"], "to ni izpad: obvestila o izpadu ni")
        self.assertEqual(self.obvestila, [])
        self.assertTrue(_pocakaj(lambda: ("vklopi", self.u.posrednik.vrata) in self.sistemski.klici),
                        "ob gneci gredo programi skozi posrednik")
        med = self.odmev_skozi(s, b"med gneco")
        self.assertEqual(self.ponudnik.odprtih_skupaj, 1)
        self.assertEqual(self.ponudnik.zahtevane_poti[-1], li.POT_MOBILNA, "samo mobilno omrezje, ne nastavljena »any«")
        prej.sendall(b"se vedno")
        self.assertEqual(prej.recv(100), b"se vedno")
        self.assertEqual(self.ponudnik.odprtih_skupaj, 1, "obstojeca povezava se ne premakne")
        self.assertEqual(self.u.stanje()["gneca"]["tokov"], 1)
        self.gneca(False, vprasaj=False)
        self.assertTrue(_pocakaj(lambda: self.sistemski.klici[-1] == ("izklopi",)))
        self.odmev_skozi(s, b"po gneci").close()
        self.assertEqual(self.ponudnik.odprtih_skupaj, 1, "po gneci nove povezave spet neposredno")
        med.sendall(b"tok ostane")
        self.assertEqual(med.recv(100), b"tok ostane", "tok skozi telefon ostane do konca")
        for c in (prej, med):
            c.close()
        self.assertEqual(self.u.stanje()["gneca"]["skupaj"], 1)

    def test_telefon_po_wifi_se_ne_uporabi(self):
        """Telefon odpre po Wi-Fi (isti domaci usmerjevalnik): tok zapremo, povezava gre tiho neposredno."""
        s = self.streznik()
        self.nacin_izpad(gneca="vse")
        self.gneca()
        self.ponudnik.vrsta_poti = "wifi"
        self.odmev_skozi(s).close()
        self.assertEqual(self.ponudnik.odprtih_skupaj, 1)
        self.assertTrue(_pocakaj(lambda: not self.ponudnik.tokovi), "tok po Wi-Fi je zaprt")
        self.assertTrue(self.u.stanje()["gneca"]["premor"])
        self.odmev_skozi(s).close()
        self.assertEqual(self.ponudnik.odprtih_skupaj, 1, "v premoru telefona ne sprasujemo")
        self.assertEqual(self.obvestila, [])

    def test_telefon_brez_mobilnega_omrezja_se_ne_poskusi(self):
        self.ponudnik.vrsta_poti = "wifi"                # stanje telefona: samo Wi-Fi
        s = self.streznik()
        self.nacin_izpad(gneca="vse")
        self.gneca()
        self.assertFalse(self.u.stanje()["gneca"]["dejavna"])
        self.odmev_skozi(s).close()
        self.assertEqual(self.ponudnik.odprtih_skupaj, 0)

    def test_neuspeh_telefona_je_tih(self):
        s = self.streznik()
        self.nacin_izpad(gneca="vse")
        self.gneca()
        self.ponudnik.napaka_odpiranja = "no_mobile"
        self.odmev_skozi(s).close()                      # program dobi neposredno povezavo, ne napake
        self.assertEqual(self.ponudnik.odprtih_skupaj, 0)
        self.assertTrue(self.u.stanje()["gneca"]["premor"])
        self.assertEqual(self.u.zadnja_napaka, "")
        self.assertEqual(self.obvestila, [])

    def test_napaka_cilja_ne_da_telefona_v_premor(self):
        s = self.streznik()
        self.nacin_izpad(gneca="vse")
        self.gneca()
        self.ponudnik.napaka_odpiranja = "dns_failed"
        self.odmev_skozi(s).close()
        self.assertFalse(self.u.stanje()["gneca"]["premor"])

    def test_telefon_zdoma_ni_drug_vir(self):
        """Telefon prek Global Linka (naslov zanke) ali brez naslova: skozenj bi sel promet spet po domaci liniji."""
        s = self.streznik()
        self.nacin_izpad(gneca="vse")
        for naslov in ("127.0.0.1", "", "1.2.3.4"):
            self.naprave[0]["naslov"] = naslov
            self.gneca()
            self.assertFalse(self.u.stanje()["gneca"]["telefon_doma"], naslov)
            self.odmev_skozi(s).close()
        self.assertEqual(self.ponudnik.odprtih_skupaj, 0)
        self.assertFalse(self.u._meri_gneco(), "telefona ni doma: ne merimo")

    def test_samo_velika_posiljanja(self):
        s = self.streznik()
        self.nacin_izpad(gneca="oddaje", sistemski=True)
        self.assertEqual(gneca_modul.odpiralnik(), self.u._odpri_za_oddajo)
        self.gneca()
        self.odmev_skozi(s).close()
        self.assertEqual(self.ponudnik.odprtih_skupaj, 0, "programi ostanejo neposredno")
        self.assertFalse(self.u.gneca_sistemski)
        v = self.u._odpri_za_oddajo("127.0.0.1", s.vrata, 3.0)
        self.assertIsNotNone(v)
        v.sendall(b"oddaja")
        v.settimeout(5)
        self.assertEqual(v.recv(100), b"oddaja")
        v.close()
        self.assertEqual(self.ponudnik.odprtih_skupaj, 1)
        self.assertEqual(self.ponudnik.zahtevane_poti[-1], li.POT_MOBILNA)
        self.gneca(False, vprasaj=False)
        self.assertIsNone(self.u._odpri_za_oddajo("127.0.0.1", s.vrata, 3.0), "brez gnece neposredno")
        self.assertNotIn(("vklopi", self.u.posrednik.vrata), self.sistemski.klici)
        self.u.nastavi(gneca="izklopljeno")
        self.assertIsNone(gneca_modul.odpiralnik())

    def test_ime_ki_ga_scit_zavrne_ne_gre_skozi_telefon_ob_gneci(self):
        """Telefon bi ime razresil sam (mobilni DNS) mimo Scita: zavrnjeno ime gre neposredno, kjer ga Scit zavrne."""
        scit = LazniScit()
        self.addCleanup(scit.zapri)
        self.u.dns_sistema = ("127.0.0.1", scit.vrata)
        s = self.streznik()
        self.nacin_izpad(gneca="vse")
        self.gneca()
        self.assertTrue(self.u.stanje()["gneca"]["dejavna"])
        _c, odgovor = self.socks5("blokirano.test", s.vrata)
        self.assertNotEqual(odgovor[1:2], b"\x00", "ime .test se neposredno ne razresi")
        self.assertEqual(self.ponudnik.zahtevane_poti, [], "zavrnjenega imena telefon sploh ne dobi")
        self.assertIn("blokirano.test", scit.vprasana)
        c, odgovor = self.socks5("localhost", s.vrata)
        self.assertEqual(odgovor[:2], b"\x05\x00")
        c.close()
        self.assertEqual(self.ponudnik.odprtih_skupaj, 1, "dovoljeno ime gre ob gneci skozi telefon")

    def test_izpad_ostane_kot_prej(self):
        """Gneca ne spremeni preklopa ob izpadu: obvestilo, nastavljena pot telefona, sistemski posrednik."""
        s = self.streznik()
        self.nacin_izpad(gneca="vse", sistemski=True)
        self.gneca()
        self.fiksna["dela"] = False
        self.sonda.preveri()
        self.sonda.preveri()
        self.assertTrue(self.u.prek_telefona)
        self.assertEqual(self.obvestila[-1][0], "prek_telefona")
        self.assertFalse(self.u.stanje()["gneca"]["dejavna"], "ob izpadu odloca izpad, ne gneca")
        self.assertFalse(self.u._meri_gneco(), "ob izpadu gnece ne merimo")
        self.odmev_skozi(s).close()
        self.assertEqual(self.ponudnik.zahtevane_poti[-1], "any")
        self.fiksna["dela"] = True
        self.sonda.preveri()
        self.sonda.preveri()
        self.assertEqual(self.obvestila[-1][0], "nazaj_doma")

    def test_neznano_stanje_telefona_ga_vprasa(self):
        s = self.streznik()
        self.nacin_izpad(gneca="vse")
        self.gneca(vprasaj=False)
        self.assertTrue(_pocakaj(lambda: self.u.stanje()["gneca"]["dejavna"]), "po odgovoru telefona pomoc deluje")
        self.odmev_skozi(s).close()
        self.assertEqual(self.ponudnik.odprtih_skupaj, 1)

    def test_nastavitev(self):
        self.assertEqual(self.u.nastavi(gneca="mogoce")["koda"], "napacna_zahteva")
        self.nacin_izpad(gneca="vse")
        with open(self.u.pot_nastavitev) as f:
            self.assertEqual(json.load(f)["gneca"], "vse")
        drugi = lp.InternetUpravitelj(self.odjemalec, lambda: self.naprave, self.u.pot_nastavitev, nadzor=LazniNadzor())
        self.assertEqual(drugi.gneca, "vse")
        self.u.nastavi(nacin="vedno")
        self.assertFalse(self.nadzor.tece, "gneca velja samo v nacinu »izpad«")
        st = self.u.stanje()["gneca"]
        self.assertEqual((st["nastavitev"], st["velja"]), ("vse", False))

    def test_stanje_gnece(self):
        self.nacin_izpad(gneca="vse")
        self.gneca()
        st = self.u.stanje()["gneca"]
        for k, v in {"nastavitev": "vse", "velja": True, "zaznana": True, "dejavna": True, "telefon_doma": True,
                     "premor": False, "osnova_ms": 33.0, "internet_ms": 203.0, "prehod_ms": 0.4, "metoda": "icmp"}.items():
            self.assertEqual(st[k], v, k)


class Zahteve(unittest.TestCase):
    def test_uid_iz_proc_net_tcp(self):
        vsebina = ("  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
                   "   0: 0100007F:BB12 0100007F:D5F2 01 00000000:00000000 00:00000000 00000000  1000        0 12345 1 0000 20 4 30 10 -1\n"
                   "   1: 0100007F:D5F2 0100007F:BB12 01 00000000:00000000 00:00000000 00000000  1001        0 12346 1 0000 20 4 30 10 -1\n")
        with tempfile.NamedTemporaryFile("w", delete=False) as f:
            f.write(vsebina)
        try:
            self.assertEqual(lp.uid_odjemalca(("127.0.0.1", 0xD5F2), 0xBB12, f.name), 1001)
            self.assertEqual(lp.uid_odjemalca(("127.0.0.1", 0xBB12), 0xD5F2, f.name), 1000)
            # Berljiva tabela brez vrstice: lastnik ni dokazan in povezava ne gre (prej None = dovoljeno; CodeRabbit kos 07).
            self.assertEqual(lp.uid_odjemalca(("127.0.0.1", 1), 2, f.name), lp.UID_NEZNAN)
            self.assertIsNone(lp.uid_odjemalca(("127.0.0.1", 1), 2, "/ni/te/datoteke"))
        finally:
            os.unlink(f.name)

    def test_cilji(self):
        self.assertEqual(lp._razdeli_cilj("example.org:8443", 443), ("example.org", 8443))
        self.assertEqual(lp._razdeli_cilj("example.org", 80), ("example.org", 80))
        self.assertEqual(lp._razdeli_cilj("[2001:db8::1]:443", 80), ("2001:db8::1", 443))
        for slab in ("", "a b:80", "host:0", "host:99999", "host:x", "a/b:80", "[::1"):
            with self.assertRaises((lp.NapakaZahteve, ValueError), msg=slab):
                lp._razdeli_cilj(slab, 80)

    def test_razlog_povezave(self):
        self.assertEqual(lp.razlog_povezave(socket.gaierror(-2, "Name or service not known")), "dns_failed")
        self.assertEqual(lp.razlog_povezave(socket.timeout()), "timeout")
        self.assertEqual(lp.razlog_povezave(OSError(101, "Network is unreachable")), "no_path")
        self.assertEqual(lp.razlog_povezave(ConnectionRefusedError(111, "refused")), "connect_failed")


class SondaTest(unittest.TestCase):
    def test_dva_zaporedna_izida_spremenita_stanje(self):
        izidi = {"ok": True}
        spremembe = []
        s = lp.Sonda(spremembe.append, cilji=(("a", 1), ("b", 2)), dosegljiv=lambda _c, _r: izidi["ok"])
        self.assertTrue(s.preveri())
        izidi["ok"] = False
        self.assertTrue(s.preveri(), "en izgubljen krog ni izpad")
        izidi["ok"] = True
        s.preveri()
        izidi["ok"] = False
        s.preveri()
        self.assertTrue(s.dela, "neuspeha nista bila zaporedna")
        self.assertFalse(s.preveri())
        self.assertEqual(spremembe, [False])
        izidi["ok"] = True
        s.preveri()
        self.assertFalse(s.dela)
        self.assertTrue(s.preveri())
        self.assertEqual(spremembe, [False, True])

    def test_dovolj_je_en_dosegljiv_cilj(self):
        s = lp.Sonda(lambda _d: None, cilji=(("a", 1), ("b", 2), ("c", 3)), dosegljiv=lambda c, _r: c[0] == "c")
        self.assertTrue(s.krog())

    def test_takoj_ob_lastni_napaki(self):
        spremembe = []
        s = lp.Sonda(spremembe.append, cilji=(("a", 1),), dosegljiv=lambda _c, _r: False)
        self.assertFalse(s.preveri(takoj=True))
        self.assertEqual(spremembe, [False])


if __name__ == "__main__":
    unittest.main()
