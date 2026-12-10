"""Seja deljenja zaslona s pravo povezavo TLS (core/link_zaslon.py): slika in zvok tja, vnos nazaj.

Namesto ffmpeg tece majhna skripta, ki brez prestanka pise bajte; televizor je odjemalec v eni niti
(neblokirajoca vticnica + select), da sam nima tekme med branjem in pisanjem. Vnos se ne izvede: seja dobi
lazni `Vnos`, ki dogodke samo steje - preizkus se uporabnikove miske in tipkovnice ne dotakne.

Kaj mora veljati (krog 106):
- slika, zvok in vnos tecejo hkrati, okvirji pridejo celi;
- televizor, ki ne bere vec, seje ne drzi v nedogled (omejitev pisanja), in zataknjena stara seja ne ustavi nove;
- konec stare seje ne podre nove;
- kdor pride z napacnim zetonom ali brez TLS, seje ne podre.

Krog 113: gledalec, ki je zdoma, pride do seje prek vrat Huba (pot /cast/desktop, Global Link) - isti pretok v
isti kakovosti in z zvokom kot doma; napacen zeton pri Hubu ne dobi nicesar in seje ne podre.
"""
import json
import os
import shutil
import socket
import ssl
import stat
import tempfile
import threading
import time
import unittest
from unittest import mock

from core import link_datoteke, link_hub_streznik, link_zaslon
from core import link_gledalec
from core import os_deskriptorji

LAZNI_FFMPEG = '''#!/usr/bin/env python3
import os, sys, time
razmik = float(os.environ.get("SAFEER_LAZNI_FFMPEG_RAZMIK_S", "0.0005"))
kos = bytes(int(os.environ.get("SAFEER_LAZNI_FFMPEG_KOS", "1500")))
if "s16le" not in sys.argv:
    kos = bytes.fromhex("0000000109f00000016588") + kos + bytes([128])
izhod = sys.stdout.buffer
try:
    while True:
        izhod.write(kos)
        izhod.flush()
        if razmik:
            time.sleep(razmik)
except (BrokenPipeError, KeyboardInterrupt):
    pass
'''


class _LazniVnos:
    """Namesto core.link_vnos.Vnos: dogodke steje, na racunalniku ne naredi nicesar."""

    mozno = True

    def __init__(self) -> None:
        self.stevilo = 0

    def izvedi(self, dogodek) -> bool:
        self.stevilo += 1
        return True

    def sprosti_vse(self) -> None:
        pass


class _Televizor:
    """Odjemalec seje. `beri = False` pomeni televizor, ki je obstal: povezava ostane, bere pa ne vec.

    `zmoznosti`: kaj gledalec zna (kot `caps` v screen.start). `odmev`: gledalec z 'rtt' vrne vsak ping v obvestilu
    (vrstica {"vrsta":"rtt",...}) - a samo, ce mu je glava toka to potrdila - po `zamik_s` sekundah."""

    def __init__(self, seja: dict, vnos_na_s: float = 0.0, zeton=None, hub_vrata: int = 0,
                 zmoznosti=(), odmev: bool = False, zamik_s: float = 0.0) -> None:
        #: `hub_vrata`: gledalec zdoma - povezava gre na vrata Huba in se z zahtevo HTTP nadgradi v pretok.
        self.prek_huba = bool(hub_vrata)
        self.odgovor_huba = ""
        self.vrata = hub_vrata or seja["port"]
        self.zeton = seja["token"] if zeton is None else zeton
        self.vnos_na_s = vnos_na_s
        self.zmoznosti = set(zmoznosti)
        self.odmev = odmev
        self.zamik_s = zamik_s
        #: Telesa obvestil (okvir vrste 3) in pingi v njih; odmevi, ki cakajo na svoj cas: (kdaj, vrstica).
        self.obvestila = []
        self.pingi = []
        self.odmevi = []
        self.odmevov = 0
        #: Bajti toka po glavi (z glavami okvirjev) - kot `b` v odmevu gledalca.
        self.bajtov = 0
        self.glava = None
        self.okvirjev = {1: 0, 2: 0, 3: 0, 4: 0}
        self.poslanih = 0
        self.napaka = ""
        self.konec_toka = False
        self.beri = True
        self.ustavi = threading.Event()
        self.povezan = threading.Event()
        self.koncan = threading.Event()
        self.nit = threading.Thread(target=self._teci, daemon=True)
        self.nit.start()

    def _razcleni(self, zbrano: bytearray) -> None:
        while len(zbrano) >= 5:
            vrsta, dolzina = zbrano[0], int.from_bytes(zbrano[1:5], "big")
            if vrsta not in (1, 2, 3, 4) or not 0 < dolzina <= 8 * 1024 * 1024:
                self.napaka = "pokvarjen okvir: vrsta %d, dolzina %d" % (vrsta, dolzina)
                return
            if len(zbrano) < 5 + dolzina:
                return
            telo = bytes(zbrano[5:5 + dolzina])
            del zbrano[:5 + dolzina]
            self.bajtov += 5 + dolzina
            ostanek = telo
            if vrsta == 1:
                glava = bytes.fromhex("0000000109f00000016588")
                if not telo.startswith(glava) or not telo.endswith(bytes([128])):
                    self.napaka = "manjka cela slika"
                    return
                ostanek = telo[len(glava):-1]
            if vrsta in (1, 2) and ostanek.count(0) != len(ostanek):
                self.napaka = "pokvarjeno telo okvirja vrste %d" % vrsta
                return
            self.okvirjev[vrsta] += 1
            if vrsta == 3:
                self._obvestilo(telo)

    def _obvestilo(self, telo: bytes) -> None:
        try:
            obvestilo = json.loads(telo)
        except ValueError:
            self.napaka = "obvestilo ni JSON: %r" % telo[:60]
            return
        self.obvestila.append(obvestilo)
        ping = obvestilo.get("rtt") if isinstance(obvestilo, dict) else None
        if not isinstance(ping, dict):
            return
        self.pingi.append(ping)
        if self.odmev and "rtt" in self.zmoznosti and (self.glava or {}).get("rtt"):
            odgovor = {"vrsta": "rtt", "n": ping["n"], "t": ping["t"], "r": int(time.monotonic() * 1000),
                       "b": self.bajtov, "fps": 59.8, "mbps": 4.12, "dek": 12, "zastoji": 0, "izpusceno": 0}
            if not self.odmevov and not self.odmevi:
                odgovor.update(pot="neposredno", rok=42)
            self.odmevi.append((time.monotonic() + self.zamik_s, (json.dumps(odgovor) + "\n").encode()))

    def _teci(self) -> None:
        s = None
        try:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            s = ctx.wrap_socket(socket.create_connection(("127.0.0.1", self.vrata), timeout=20))  # glava seje: PrekHuba
            if self.prek_huba:
                s.sendall(("GET /cast/desktop HTTP/1.1\r\nHost: safeer\r\nConnection: Upgrade\r\n"
                           "Upgrade: safeer-desktop\r\nX-Safeer-Desktop: %s\r\n\r\n" % self.zeton).encode())
                glava_http = b""
                while not glava_http.endswith(b"\r\n\r\n") and len(glava_http) < 4096:
                    znak = s.recv(1)
                    if not znak:
                        self.konec_toka = True
                        return
                    glava_http += znak
                self.odgovor_huba = glava_http.split(b"\r\n", 1)[0].decode("ascii", "replace")
                if " 101 " not in self.odgovor_huba:
                    return
            else:
                s.sendall(("SAFEER-ZASLON %s\n" % self.zeton).encode())
            vrstica = b""
            while not vrstica.endswith(b"\n"):
                znak = s.recv(1)
                if not znak:
                    self.konec_toka = True
                    return
                vrstica += znak
            self.glava = json.loads(vrstica)
            self.povezan.set()
            s.setblocking(False)
            zbrano = bytearray()
            caka = b""
            caka_odmev = False
            naslednji = time.monotonic()
            while not self.ustavi.is_set() and not self.napaka:
                zdaj = time.monotonic()
                if not caka and self.odmevi and self.odmevi[0][0] <= zdaj:
                    caka, caka_odmev = self.odmevi.pop(0)[1], True
                if self.vnos_na_s and not caka and zdaj >= naslednji:
                    caka, caka_odmev = b'{"vrsta":"premik","dx":1,"dy":0}\n', False
                    naslednji = max(naslednji + 1.0 / self.vnos_na_s, zdaj - 0.01)
                if caka:
                    try:
                        poslano = s.send(caka)
                        caka = caka[poslano:]
                        if not caka:
                            if caka_odmev:
                                self.odmevov += 1
                            else:
                                self.poslanih += 1
                    except (ssl.SSLWantWriteError, ssl.SSLWantReadError):
                        pass
                if self.beri:
                    try:
                        kos = s.recv(262144)
                        if not kos:
                            self.konec_toka = True
                            return
                        zbrano += kos
                        self._razcleni(zbrano)
                        continue
                    except (ssl.SSLWantReadError, ssl.SSLWantWriteError):
                        pass
                cakaj = 0.05
                if self.vnos_na_s:
                    cakaj = max(0.0, min(cakaj, naslednji - time.monotonic()))
                if self.odmevi:
                    cakaj = max(0.0, min(cakaj, self.odmevi[0][0] - time.monotonic()))
                # Brez meje 1024: poln tek preizkusov ima vec odprtih deskriptorjev (select je padel, 4. 11. 2026).
                os_deskriptorji.pripravljeni([s] if self.beri else [], [s] if caka else [], cakaj)
        except (OSError, ssl.SSLError, ValueError):
            if not self.ustavi.is_set():
                self.konec_toka = True
        finally:
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass
            self.koncan.set()

    def zapri(self) -> None:
        self.ustavi.set()
        self.nit.join(5)


def _pocakaj(pogoj, najdlje: float = 5.0, korak: float = 0.02) -> bool:
    konec = time.monotonic() + najdlje
    while time.monotonic() < konec:
        if pogoj():
            return True
        time.sleep(korak)
    return bool(pogoj())


class _Osnova(unittest.TestCase):
    #: Hitrost laznega zajema: privzeto majhni kosi z razmikom (kot slika v zivo); "hitro" napolni vticnico takoj.
    HITRO = False

    def setUp(self):
        self.mapa = tempfile.mkdtemp(prefix="safeer-zaslon-seja-")
        try:
            link_datoteke.zagotovi_potrdilo(os.path.join(self.mapa, "tls"))
        except Exception as e:  # noqa: BLE001 - brez orodja za potrdilo preizkusa ni mogoce izvesti
            shutil.rmtree(self.mapa, ignore_errors=True)
            self.skipTest("potrdila ni mogoce ustvariti: %s" % e)
        self.ffmpeg = os.path.join(self.mapa, "lazni-ffmpeg")
        with open(self.ffmpeg, "w", encoding="utf-8") as d:
            d.write(LAZNI_FFMPEG)
        os.chmod(self.ffmpeg, os.stat(self.ffmpeg).st_mode | stat.S_IXUSR)
        self._okolje = {k: os.environ.get(k) for k in ("DISPLAY", "SAFEER_LAZNI_FFMPEG_RAZMIK_S", "SAFEER_LAZNI_FFMPEG_KOS",
                                                       "SAFEER_ZASLON_MERITVE", "SAFEER_ZASLON_RTT", "SAFEER_ZASLON_GPU")}
        # Lazni ffmpeg ne zna preizkusa graficne (gpu_lestvica_mozna): na racunalniku z VAAPI bi preizkus cakal nanj.
        os.environ["SAFEER_ZASLON_GPU"] = "0"
        # Ne preizkusa VAAPI (kot CI brez /dev/dri): 1. 12. 2026 je vaapi_deluje lazni ffmpeg zagnal s capture_output, ta
        # pise brez konca in communicate je v ~3 s pobral 3 GiB (z mejo pomnilnika vsak tek 137) na racunalniku z renderD128.
        vaapi = mock.patch.object(link_zaslon, "vaapi_naprava", return_value=None)
        vaapi.start()
        self.addCleanup(vaapi.stop)
        os.environ.setdefault("DISPLAY", ":0")
        # Povzetki sej gredo v zacasno datoteko, nikoli v uporabnikove nastavitve.
        self.povzetki = os.path.join(self.mapa, "meritve", "zaslon-seje.jsonl")
        os.environ["SAFEER_ZASLON_MERITVE"] = self.povzetki
        os.environ.pop("SAFEER_ZASLON_RTT", None)
        if self.HITRO:
            os.environ["SAFEER_LAZNI_FFMPEG_RAZMIK_S"] = "0"
            os.environ["SAFEER_LAZNI_FFMPEG_KOS"] = "32768"
        self.z = link_zaslon.Zaslon(tls_mapa=os.path.join(self.mapa, "tls"), vklopljeno=True, ffmpeg=self.ffmpeg)
        self.televizorji = []

    def tearDown(self):
        for t in self.televizorji:
            t.zapri()
        # Nit seje zapise povzetek (in z njim mapo meritve/) sele po ustavi(): brez cakanja bi ga zapisala v ze
        # pobrisano zacasno mapo in jo s tem ustvarila znova - vsak preizkus bi pustil mapo v /tmp.
        self.z.ustavi(pocakaj_s=5.0)
        for n in threading.enumerate():
            if n.name == "safeer-zaslon":
                n.join(5.0)             # tudi stara seja, ki jo je zamenjala nova (StaraInNovaSeja)
        for k, v in self._okolje.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.mapa, ignore_errors=True)

    def zacni(self, zmoznosti=None) -> dict:
        """Seja za televizor; `zmoznosti` so `caps` iz screen.start (brez njih kot starejsi televizor)."""
        seja = self.z.zacni("tv-test", zmoznosti=list(zmoznosti)) if zmoznosti is not None else self.z.zacni("tv-test")
        self.vnos = _LazniVnos()
        self.z._vnos = self.vnos            # pred povezavo televizorja: noben dogodek ne pride do pravega vnosa
        return seja

    def televizor(self, seja: dict, **kw) -> _Televizor:
        t = _Televizor(seja, **kw)
        self.televizorji.append(t)
        return t


class SlikaZvokInVnos(_Osnova):
    def test_slika_in_vnos_hkrati(self):
        tv = self.televizor(self.zacni(), vnos_na_s=2000)
        self.assertTrue(tv.povezan.wait(8), "televizor se ni povezal")
        self.assertEqual(tv.glava["v"], 2)
        time.sleep(3.0)
        self.assertEqual(tv.napaka, "")
        self.assertFalse(tv.konec_toka, "seja se je koncala po %d okvirjih slike in %d dogodkih vnosa"
                         % (tv.okvirjev[1], tv.poslanih))
        self.assertGreater(tv.okvirjev[1], 300)
        self.assertGreater(tv.poslanih, 1000)
        self.assertTrue(_pocakaj(lambda: self.vnos.stevilo > 1000), "racunalnik je dobil le %d dogodkov" % self.vnos.stevilo)
        self.assertTrue(self.z.stanje()["povezan"])


class StaraInNovaSeja(_Osnova):
    HITRO = True

    def _zataknjena(self):
        """Seja, v kateri televizor ne bere vec: racunalnikovo pisanje obstane, ko se vticnica napolni."""
        tv = self.televizor(self.zacni())
        self.assertTrue(tv.povezan.wait(8))
        self.assertTrue(_pocakaj(lambda: tv.okvirjev[1] > 20), "slika ni stekla")
        tv.beri = False
        time.sleep(0.6)
        return tv

    def test_zataknjena_stara_seja_ne_ustavi_nove(self):
        self._zataknjena()
        tv2 = self.televizor(self.zacni())
        self.assertTrue(tv2.povezan.wait(8), "nova seja se ni povezala")
        self.assertTrue(_pocakaj(lambda: tv2.okvirjev[1] > 50, 4.0),
                        "nova seja je povezana, slike pa ne dobi (%d okvirjev): stara seja jo drzi" % tv2.okvirjev[1])
        self.assertEqual(tv2.napaka, "")

    def test_konec_stare_seje_ne_podre_nove(self):
        tv1 = self._zataknjena()
        tv2 = self.televizor(self.zacni())
        self.assertTrue(tv2.povezan.wait(8), "nova seja se ni povezala")
        tv1.zapri()                         # stari televizor dokoncno odide: stara seja se sele zdaj konca
        time.sleep(1.5)
        pred = tv2.okvirjev[1]
        self.assertFalse(tv2.konec_toka, "konec stare seje je zaprl novo")
        self.assertTrue(_pocakaj(lambda: tv2.okvirjev[1] > pred + 50, 4.0),
                        "nova seja po koncu stare ne dobi vec slike (napaka gledalca: %r)" % tv2.napaka)
        self.assertTrue(self.z.stanje()["tece"])
        self.assertTrue(self.z.stanje()["povezan"])


class TelevizorKiNeBere(_Osnova):
    HITRO = True

    def test_seja_se_konca_po_omejitvi_pisanja(self):
        staro = getattr(link_zaslon, "ROK_PISANJA_S", None)
        # 2 s (v produkciji 20 s): 0,5 s je na pocasnem CI (izsek 1/6, 17. 11. 2026) kos bralec zastal dlje, seja se je
        # koncala po omejitvi pisanja ze PRED zaustavitvijo branja (trajanje_s 0,6; _proces je bil None) in test je padel.
        link_zaslon.ROK_PISANJA_S = 2.0
        try:
            tv = self.televizor(self.zacni())
            self.assertTrue(tv.povezan.wait(8))
            # Zajem zgrabimo takoj, ko obstaja: po koncu seje je _proces spet None.
            self.assertTrue(_pocakaj(lambda: self.z._proces is not None, 8.0), "zajem se ni zagnal")
            zajem = self.z._proces
            self.assertTrue(_pocakaj(lambda: tv.okvirjev[1] > 20), "slika ni stekla")
            self.assertTrue(self.z.stanje()["tece"],
                            "seja se je koncala se pred zaustavitvijo branja (bralec je zastal dlje od roka pisanja)")
            tv.beri = False
            self.assertTrue(_pocakaj(lambda: not self.z.stanje()["tece"], 12.0),
                            "televizor ne bere, seja pa po omejitvi pisanja se vedno tece")
            self.assertTrue(_pocakaj(lambda: zajem.poll() is not None, 4.0), "zajem slike po koncu seje se tece")
        finally:
            if staro is None:
                del link_zaslon.ROK_PISANJA_S
            else:
                link_zaslon.ROK_PISANJA_S = staro


class TujaPovezava(_Osnova):
    def test_napacen_zeton_ne_podre_seje(self):
        seja = self.zacni()
        tuj = self.televizor(seja, zeton="napacen-zeton")
        self.assertTrue(tuj.koncan.wait(8))
        self.assertIsNone(tuj.glava)                 # brez pravega zetona ne dobi niti glave
        tv = self.televizor(seja)
        self.assertTrue(tv.povezan.wait(8), "po tuji povezavi pravi televizor ne pride vec do seje")
        self.assertTrue(_pocakaj(lambda: tv.okvirjev[1] > 20), "slika ni stekla")

    def test_pozdrav_z_ne_ascii_znaki_ne_podre_seje(self):
        seja = self.zacni()
        tuj = self.televizor(seja, zeton="napa\u010den-\u017eeton")
        self.assertTrue(tuj.koncan.wait(8))
        self.assertIsNone(tuj.glava)
        tv = self.televizor(seja)
        self.assertTrue(tv.povezan.wait(8), "po tujem pozdravu pravi televizor ne pride vec do seje")

    def test_povezava_brez_tls_ne_podre_seje(self):
        seja = self.zacni()
        s = socket.create_connection(("127.0.0.1", seja["port"]), timeout=5)
        s.sendall(b"GET / HTTP/1.0\r\n\r\n")
        s.settimeout(5)
        try:
            self.assertEqual(s.recv(64), b"")        # nicesar ne dobi
        except OSError:
            pass                                     # ali pa je povezava prekinjena: prav tako v redu
        s.close()
        tv = self.televizor(seja)
        self.assertTrue(tv.povezan.wait(8), "po povezavi brez TLS pravi televizor ne pride vec do seje")
        self.assertTrue(_pocakaj(lambda: tv.okvirjev[1] > 20), "slika ni stekla")


class PrekHuba(_Osnova):
    """Gledalec zdoma: do seje pride prek vrat Huba (Global Link pripelje samo do njih), ne na vrata seje."""

    def setUp(self):
        super().setUp()
        self.hub = link_hub_streznik.HubStreznik(tls_mapa=os.path.join(self.mapa, "tls"))
        self.hub._ze_gosti_lokalno = staticmethod(lambda: False)
        self.hub.zaslon = lambda: self.z
        with mock.patch.object(link_hub_streznik, "PRIVZETA_VRATA", 0):
            self.assertTrue(self.hub.zazeni())

    def tearDown(self):
        super().tearDown()
        self.hub.ustavi()

    def zacni_prek_huba(self) -> dict:
        seja = self.z.zacni("tv-test", prek_huba=True)
        self.vnos = _LazniVnos()
        self.z._vnos = self.vnos
        return seja

    def test_slika_in_vnos_prek_huba(self):
        # Kakovosti zaradi poti prek Huba ne nizamo: ista slika, iste slike na sekundo in isti zvok kot doma.
        doma = self.z.zacni("tv-test", "najvisja")
        seja = self.z.zacni("tv-test", "najvisja", prek_huba=True)
        self.vnos = _LazniVnos()
        self.z._vnos = self.vnos
        self.assertIs(seja["relay"], True)
        for kljuc in ("quality", "width", "height", "fps", "audio", "codec"):
            self.assertEqual(seja[kljuc], doma[kljuc], "prek Huba se %s ne sme razlikovati od seje doma" % kljuc)
        self.assertEqual(seja["quality"], "najvisja")
        tv = self.televizor(seja, vnos_na_s=200, hub_vrata=self.hub.vrata)
        # 20 s: glava seje pride sele, ko kodirnik (ffmpeg) tece; pod polno obremenjenim racunalnikom (vec agentov,
        # 4. 11. 2026) je 8 s enkrat ni dovolj - Hub je ze odgovoril 101. Ob padcu pove se, kako se je tok koncal.
        self.assertTrue(tv.povezan.wait(20), "gledalec prek Huba se ni povezal (%s, konec toka %r, napaka %r)"
                        % (tv.odgovor_huba, tv.konec_toka, tv.napaka))
        self.assertIn(" 101 ", tv.odgovor_huba)
        self.assertEqual(tv.glava["v"], 2)
        self.assertEqual(tv.glava["fps"], doma["fps"])
        self.assertEqual(tv.glava["zvok"] is None, doma["audio"] is None)
        self.assertTrue(_pocakaj(lambda: tv.okvirjev[1] > 100), "slika prek Huba ni stekla (%d okvirjev)" % tv.okvirjev[1])
        if doma["audio"] is not None:
            self.assertTrue(_pocakaj(lambda: tv.okvirjev[2] > 10), "zvok prek Huba ne tece (%d okvirjev)" % tv.okvirjev[2])
        self.assertTrue(_pocakaj(lambda: self.vnos.stevilo > 50), "vnos prek Huba ne pride (%d)" % self.vnos.stevilo)
        self.assertEqual(tv.napaka, "")
        self.assertTrue(self.z.stanje()["povezan"])
        # Konec seje na racunalniku: gledalec dobi konec toka, nit Huba se vrne (naslednja seja spet dela).
        self.z.ustavi()
        self.assertTrue(_pocakaj(lambda: tv.konec_toka or tv.koncan.is_set(), 6.0), "gledalec po koncu seje ne dobi konca toka")
        tv2 = self.televizor(self.zacni_prek_huba(), hub_vrata=self.hub.vrata)
        self.assertTrue(tv2.povezan.wait(8), "druga seja prek Huba se ni povezala (%s)" % tv2.odgovor_huba)
        self.assertTrue(_pocakaj(lambda: tv2.okvirjev[1] > 20), "druga seja prek Huba nima slike")

    def test_napacen_zeton_pri_hubu_ne_dobi_nicesar_in_ne_podre_seje(self):
        seja = self.zacni_prek_huba()
        tuj = self.televizor(seja, zeton="napacen-zeton", hub_vrata=self.hub.vrata)
        self.assertTrue(tuj.koncan.wait(8))
        self.assertIn(" 404 ", tuj.odgovor_huba)
        self.assertIsNone(tuj.glava)
        tv = self.televizor(seja, hub_vrata=self.hub.vrata)
        self.assertTrue(tv.povezan.wait(8), "po tuji zahtevi pravi gledalec ne pride vec do seje (%s)" % tv.odgovor_huba)
        self.assertTrue(_pocakaj(lambda: tv.okvirjev[1] > 20), "slika ni stekla")

    def test_brez_seje_hub_odgovori_404(self):
        tuj = self.televizor({"port": 0, "token": "karkoli"}, hub_vrata=self.hub.vrata)
        self.assertTrue(tuj.koncan.wait(8))
        self.assertIn(" 404 ", tuj.odgovor_huba)

    def test_drugi_gledalec_med_sejo_ne_dobi_nicesar(self):
        seja = self.zacni_prek_huba()
        tv = self.televizor(seja, hub_vrata=self.hub.vrata)
        self.assertTrue(tv.povezan.wait(8))
        self.assertTrue(_pocakaj(lambda: self.z.stanje()["povezan"]))
        drugi = self.televizor(seja, hub_vrata=self.hub.vrata)
        self.assertTrue(drugi.koncan.wait(8))
        self.assertIn(" 404 ", drugi.odgovor_huba, "zeton seje, ki ze tece, ne odpre druge povezave")
        self.assertFalse(tv.konec_toka)

    def test_seja_za_gledalca_zdoma_sprejme_tudi_neposredno_povezavo(self):
        # Preizkus »tudi doma prek interneta« in vrnitev domov sredi dneva: vrata seje ostanejo odprta.
        tv = self.televizor(self.zacni_prek_huba())
        self.assertTrue(tv.povezan.wait(8))
        self.assertTrue(_pocakaj(lambda: tv.okvirjev[1] > 20), "slika ni stekla")


class GledalecLinuxPrekHuba(_Osnova):
    """Pravi gledalec Linux (core/link_gledalec) do prave seje prek pravega Huba - isti protokol kot Android TV."""

    def setUp(self):
        super().setUp()
        self.hub = link_hub_streznik.HubStreznik(tls_mapa=os.path.join(self.mapa, "tls"))
        self.hub._ze_gosti_lokalno = staticmethod(lambda: False)
        self.hub.zaslon = lambda: self.z
        with mock.patch.object(link_hub_streznik, "PRIVZETA_VRATA", 0):
            self.assertTrue(self.hub.zazeni())
        self.klici = 0

    def tearDown(self):
        super().tearDown()
        self.hub.ustavi()

    def vrata_huba(self) -> int:
        self.klici += 1
        return self.hub.vrata

    def seja_zdoma(self, **spremembe) -> dict:
        seja = self.z.zacni("tv-test", prek_huba=True)
        self.vnos = _LazniVnos()
        self.z._vnos = self.vnos
        return {**seja, **spremembe}

    def gledalec(self, seja, naslov=""):
        g = link_gledalec.Gledalec(naslov, seja, vrata_huba=self.vrata_huba)
        self.addCleanup(g.zapri)
        return g

    def test_brez_naslova_slika_in_vnos_prek_huba(self):
        g = self.gledalec(self.seja_zdoma())
        glava = g.povezi()
        self.assertEqual(glava.podatki["v"], 2)
        self.assertEqual(next(g.okvirji())[0] in (1, 2, 3), True)
        for _ in range(60):
            g.poslji({"vrsta": "premik", "dx": 1, "dy": 1})
        self.assertTrue(_pocakaj(lambda: self.vnos.stevilo > 50), "vnos prek Huba ne pride (%d)" % self.vnos.stevilo)

    def test_neposredna_pot_huba_ne_vprasa(self):
        g = self.gledalec(self.seja_zdoma(), "127.0.0.2")
        g.kandidati = ["127.0.0.1"]
        g.neposredni_prvi = True
        g.povezi()
        self.assertEqual(self.klici, 0)

    def test_naslov_zanke_gre_najprej_prek_huba(self):
        # 127.x v seznamu naprav je krajevni konec posrednika, ne domaci naslov naprave.
        self.gledalec(self.seja_zdoma(), "127.0.0.1").povezi()
        self.assertEqual(self.klici, 1)

    def test_gostitelj_brez_relay_huba_ne_vprasa(self):
        seja = self.seja_zdoma()
        del seja["relay"]
        with self.assertRaises(link_gledalec.NapakaGledalca):
            self.gledalec(seja).povezi()
        self.assertEqual(self.klici, 0)

    def test_napacen_odtis_zeton_ne_gre_na_pot(self):
        seja = self.seja_zdoma(fp="ab" * 32)
        with mock.patch.object(self.z, "caka", wraps=self.z.caka) as caka:
            with self.assertRaisesRegex(link_gledalec.NapakaGledalca, "Odtis"):
                self.gledalec(seja).povezi()
            time.sleep(0.5)
            caka.assert_not_called()
        self.assertEqual(self.klici, 1)

    def test_odgovor_ki_ni_101(self):
        seja = self.seja_zdoma(token="napacen-zeton")
        with self.assertRaises(link_gledalec.NapakaGledalca):
            self.gledalec(seja).povezi()

    def test_zeton_z_novo_vrstico_ne_gre_v_glavo(self):
        seja = self.seja_zdoma(token="a\r\nX-Drugo: 1")
        with self.assertRaises(link_gledalec.NapakaGledalca):
            self.gledalec(seja).povezi()
        self.assertEqual(self.klici, 0)


class MeritveSeje(_Osnova):
    """1. faza (meritve): seja meri, nic ne spremeni. Ping v toku dobi samo gledalec, ki ga zna (caps 'rtt') in mu ga
    glava potrdi; starejsi gledalec dobi iste bajte kot doslej."""

    def _meritve(self) -> dict:
        return self.z.stanje().get("meritve") or {}

    def test_brez_zmoznosti_ni_utripa(self):
        tv = self.televizor(self.zacni(), odmev=True)
        self.assertTrue(tv.povezan.wait(8))
        time.sleep(2.0)
        self.assertNotIn("rtt", tv.glava)
        self.assertNotIn("kodirnik", tv.glava)
        self.assertEqual(tv.okvirjev[3], 0, "starejsi gledalec ne sme dobiti nobenega novega okvirja")
        self.assertGreater(tv.okvirjev[1], 20)
        self.assertEqual(tv.napaka, "")

    def test_stikalo_izklopi_utrip(self):
        os.environ["SAFEER_ZASLON_RTT"] = "0"
        tv = self.televizor(self.zacni(["handoff", "gop", "rtt"]), zmoznosti=("rtt",), odmev=True)
        self.assertTrue(tv.povezan.wait(8))
        time.sleep(1.2)
        self.assertNotIn("rtt", tv.glava)
        self.assertEqual(tv.okvirjev[3], 0)

    def test_utrip_z_zmoznostjo(self):
        tv = self.televizor(self.zacni(["handoff", "gop", "rtt"]), zmoznosti=("handoff", "gop", "rtt"))
        self.assertTrue(tv.povezan.wait(8))
        self.assertIs(tv.glava.get("rtt"), True)
        self.assertIn(tv.glava.get("kodirnik"), ("vaapi", "x264"))
        time.sleep(2.0)
        self.assertGreaterEqual(len(tv.pingi), 3, "ping vsake pol sekunde")
        self.assertEqual(tv.napaka, "")
        for ping in tv.pingi:
            self.assertEqual(sorted(ping), ["n", "t", "z"])
        self.assertEqual([p["n"] for p in tv.pingi], list(range(1, len(tv.pingi) + 1)))

    def test_rtt_izmerjen(self):
        tv = self.televizor(self.zacni(["rtt"]), zmoznosti=("rtt",), odmev=True, zamik_s=0.05)
        self.assertTrue(tv.povezan.wait(8))
        self.assertTrue(_pocakaj(lambda: self._meritve().get("rtt_ms") is not None, 5.0), "odmeva ni")
        m = self._meritve()
        self.assertGreaterEqual(m["rtt_ms"], 50)
        self.assertLess(m["rtt_ms"], 1000)
        self.assertEqual(m["gledalec"].get("pot"), "neposredno")
        self.assertEqual(m["gledalec"].get("fps"), 59.8)
        self.assertEqual(self.vnos.stevilo, 0, "odmev ni dogodek vnosa")
        self.assertEqual(self.z.stanje()["vnosov"], 0)
        self.assertIn(self.z.stanje()["kodirnik"], ("vaapi", "x264"))
        # Naslednji pingi nosijo zadnji zamik (`z`) za prikaz na gledalcu.
        self.assertTrue(_pocakaj(lambda: any(p["z"] >= 50 for p in tv.pingi), 3.0))
        self.assertEqual(tv.napaka, "")

    def test_gledalec_ki_ne_odgovarja(self):
        tv = self.televizor(self.zacni(["rtt"]), zmoznosti=("rtt",), odmev=False)
        self.assertTrue(tv.povezan.wait(8))
        self.assertTrue(_pocakaj(lambda: len(tv.pingi) >= 2, 4.0))
        prej = self._meritve()["odprt_ping_ms"]
        time.sleep(1.0)
        m = self._meritve()
        self.assertGreater(m["odprt_ping_ms"], prej)
        self.assertGreater(m["pingov"], 2)
        self.assertIsNone(m["rtt_ms"])
        self.assertIsNone(m["cakanje_eff_ms"])
        self.assertFalse(tv.konec_toka, "gledalec, ki ne odgovarja, ostane povezan (1. faza samo meri)")
        self.assertEqual(tv.napaka, "")
        self.assertTrue(self.z.stanje()["povezan"])

    def test_meritve_v_stanju(self):
        seja = self.zacni()
        self.assertNotIn("meritve", self.z.stanje(), "brez gledalca ni meritev")
        tv = self.televizor(seja)
        self.assertTrue(tv.povezan.wait(8))
        self.assertTrue(_pocakaj(lambda: (self._meritve().get("poslano_mbps") or 0) > 0, 5.0))
        m = self._meritve()
        self.assertGreaterEqual(m["zasedenost"], 0.0)
        self.assertLessEqual(m["zasedenost"], 1.0)
        self.assertEqual(m["pot"], "neposredno")
        self.z.ustavi()
        self.assertNotIn("meritve", self.z.stanje())

    def test_povzetek_seje(self):
        tv = self.televizor(self.zacni())
        self.assertTrue(tv.povezan.wait(8))
        self.assertTrue(_pocakaj(lambda: tv.okvirjev[1] > 20), "slika ni stekla")
        time.sleep(1.2)
        self.assertFalse(os.path.exists(self.povzetki), "povzetek je sele ob koncu seje")
        # ustavi(pocakaj_s) se vrne sele, ko je povzetek zapisan (izhod programa, tearDown) - brez cakanja na datoteko.
        self.z.ustavi(pocakaj_s=6.0)

        def vrstice():
            try:
                with open(self.povzetki, encoding="utf-8") as d:
                    return d.read().splitlines()
            except OSError:
                return []
        self.assertEqual(len(vrstice()), 1, "ustavi(pocakaj_s) se je vrnil pred povzetkom seje")
        time.sleep(0.3)
        self.assertEqual(len(vrstice()), 1)
        povzetek = json.loads(vrstice()[0])
        for kljuc in ("pot", "kodek", "kakovost", "trajanje_s", "kodirnik", "mbps_p50", "rtt_p50_ms"):
            self.assertIn(kljuc, povzetek)
        self.assertEqual((povzetek["pot"], povzetek["kodek"]), ("neposredno", "h264"))
        self.assertEqual(povzetek["kakovost"], link_zaslon.PRIVZETA_KAKOVOST)
        self.assertGreaterEqual(povzetek["trajanje_s"], 1.0)
        self.assertGreater(povzetek["mbps_p50"], 0)
        self.assertGreater(povzetek["slika_mb"], 0)

    def test_seja_brez_slike_ni_v_zbirki(self):
        """Zajem, ki ne da nobene slike: povzetek gre v dnevnik, v zbirko meritev pa ne (pokvaril bi porazdelitve)."""
        z = link_zaslon.Zaslon(tls_mapa=os.path.join(self.mapa, "tls"), vklopljeno=True, ffmpeg="/bin/true")
        self.addCleanup(z.ustavi)
        seja = z.zacni("tv-test")
        tv = self.televizor(seja)
        self.assertTrue(tv.povezan.wait(8))
        self.assertTrue(_pocakaj(lambda: not z.stanje()["tece"], 6.0), "seja brez slike se ni koncala")
        time.sleep(0.3)
        self.assertFalse(os.path.exists(self.povzetki))


class PovzetkiSej(unittest.TestCase):
    def test_zamenjava_nad_mejo_in_napaka_diska(self):
        mapa = tempfile.mkdtemp(prefix="safeer-povzetki-")
        try:
            pot = os.path.join(mapa, "meritve", "zaslon-seje.jsonl")
            with mock.patch.object(link_zaslon, "POVZETKI_NAJVEC_B", 100):
                for i in range(4):
                    link_zaslon.zapisi_povzetek({"seja": i, "polnilo": "x" * 40}, pot)
            with open(pot, encoding="utf-8") as d:
                zdaj = [json.loads(v)["seja"] for v in d]
            with open(pot + ".1", encoding="utf-8") as d:
                prej = [json.loads(v)["seja"] for v in d]
            # Vrstica ima ~60 B: pred tretjo je datoteka nad mejo (120 B) in gre v .1.
            self.assertEqual((prej, zdaj), ([0, 1], [2, 3]))
            # Mapa, v katero ni mogoce pisati: brez napake.
            link_zaslon.zapisi_povzetek({"seja": 9}, os.path.join(pot, "ni-mapa", "x.jsonl"))
        finally:
            shutil.rmtree(mapa, ignore_errors=True)

    def test_pot_iz_okolja(self):
        with mock.patch.dict(os.environ, {"SAFEER_ZASLON_MERITVE": "/tmp/x/seje.jsonl"}):
            self.assertEqual(link_zaslon.pot_povzetkov(), "/tmp/x/seje.jsonl")
        with mock.patch.dict(os.environ, {"SAFEER_ZASLON_MERITVE": ""}):
            self.assertTrue(link_zaslon.pot_povzetkov().endswith(os.path.join("meritve", "zaslon-seje.jsonl")))


class NavadnaSejaOstaneKotPrej(_Osnova):
    def test_odgovor_brez_releja_in_z_izbrano_kakovostjo(self):
        seja = self.z.zacni("tv-test", "srednja")
        self.assertIs(seja["relay"], False)
        self.assertEqual(seja["quality"], "srednja")


class PrevzetiPoSeji(unittest.TestCase):
    """Povezava, ki jo je Hub predal (prevzemi), gre niti SVOJE seje. 5. 11. 2026 (testni PC pod obremenitvijo): nit
    prejsnje seje je vzela povezavo nove seje in jo zaprla - gledalec je dobil 101 in nato konec toka."""

    def _zaslon(self, prevzeti, seja_st):
        z = link_zaslon.Zaslon.__new__(link_zaslon.Zaslon)
        z._kljucavnica = threading.Lock()
        z._prevzeti = list(prevzeti)
        z._seja_st = seja_st
        return z

    def test_stara_nit_ne_vzame_povezave_nove_seje(self):
        stara, nova = threading.Event(), threading.Event()
        z = self._zaslon([("povezava-stare", stara, 1), ("povezava-nove", nova, 2)], 2)
        self.assertIsNone(z._vzemi_prevzetega(1), "nit seje 1 ne sme vzeti povezave seje 2")
        self.assertTrue(stara.is_set(), "povezavo koncane seje Hub zapre")
        self.assertFalse(nova.is_set())
        self.assertEqual(z._vzemi_prevzetega(2), ("povezava-nove", nova))
        self.assertEqual(z._prevzeti, [])

    def test_brez_seje_niti_kot_prej(self):
        e = threading.Event()
        z = self._zaslon([("p", e, 3)], 3)
        self.assertEqual(z._vzemi_prevzetega(), ("p", e))


if __name__ == "__main__":
    unittest.main()
