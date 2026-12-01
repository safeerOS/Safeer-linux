"""Vticnica TLS za dve niti (core/link_vticnik.py).

Preizkusamo s pravo povezavo TLS na zanki in s pravimi nitmi: napaka, ki jo modul odpravlja, je tekma
med bralno in pisalno nitjo v OpenSSL in je z lazno vticnico ni mogoce pokazati.

Ozadje (krog 102): navaden ssl.SSLSocket s casovno omejitvijo je ob hkratnem branju in pisanju v
delcku sekunde vrnil b"" - povezava Linka je bila videti zaprta, sredisce jo je zaprlo, kosi tokov
Safeer Internet Gatewaya so se izgubili. Skripta, ki to pokaze na surovi vticnici, je v
outputs/krog102/tls_tekma.py; tu preverjamo, da ovita vticnica tega ne pocne in da podatki pridejo celi.
"""
import hashlib
import os
import shutil
import socket
import ssl
import struct
import tempfile
import threading
import time
import unittest

from core import link_datoteke, link_hub, link_vticnik


def _par_tls(mapa: str):
    """Povezan par vticnic TLS (odjemalec, streznik) na zanki."""
    kljuc, potrdilo, _odtis = link_datoteke.zagotovi_potrdilo(mapa)
    ks = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ks.load_cert_chain(potrdilo, kljuc)
    ko = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ko.check_hostname = False
    ko.verify_mode = ssl.CERT_NONE
    posluh = socket.socket()
    posluh.bind(("127.0.0.1", 0))
    posluh.listen(1)
    sprejeta = {}

    def sprejmi():
        c, _ = posluh.accept()
        sprejeta["s"] = ks.wrap_socket(c, server_side=True)

    nit = threading.Thread(target=sprejmi, daemon=True)
    nit.start()
    odjemalec = ko.wrap_socket(socket.create_connection(posluh.getsockname(), timeout=5))
    nit.join(5)
    posluh.close()
    return odjemalec, sprejeta["s"]


class _Osnova(unittest.TestCase):
    def setUp(self):
        self.mapa = tempfile.mkdtemp(prefix="safeer-vticnik-")
        try:
            a, b = _par_tls(self.mapa)
        except Exception as e:  # noqa: BLE001 - brez orodja za potrdilo testa ni mogoce izvesti
            shutil.rmtree(self.mapa, ignore_errors=True)
            self.skipTest("potrdila ni mogoce ustvariti: %s" % e)
        for s in (a, b):
            s.settimeout(25.0)          # kot povezave Linka: z omejitvijo je vticnica pod OpenSSL neblokirajoca
        self.a = link_vticnik.zavaruj(a)
        self.b = link_vticnik.zavaruj(b)

    def tearDown(self):
        for s in (self.a, self.b):
            try:
                s.close()
            except Exception:
                pass
        shutil.rmtree(self.mapa, ignore_errors=True)


class HkratnoBranjeInPisanje(_Osnova):
    def test_velik_promet_v_eno_in_potrditve_v_drugo_smer(self):
        """Slika tokov Internet Gatewaya: veliki okvirji v eno smer, majhni v drugo, stiri niti."""
        okvirjev, velikost = 600, 34000
        majhnih, majhen = 1500, 350
        napake = []
        prejeto = {"a": hashlib.sha256(), "b": hashlib.sha256(), "a_n": 0, "b_n": 0}
        poslano = {"a": hashlib.sha256(), "b": hashlib.sha256()}
        cilj = {"a": majhnih * majhen, "b": okvirjev * velikost}

        def bralec(s, kdo):
            try:
                while prejeto[kdo + "_n"] < cilj[kdo]:
                    kos = s.recv(65536)
                    if not kos:
                        napake.append("%s: recv je vrnil b'' po %d B od %d" % (kdo, prejeto[kdo + "_n"], cilj[kdo]))
                        return
                    prejeto[kdo].update(kos)
                    prejeto[kdo + "_n"] += len(kos)
            except Exception as e:  # noqa: BLE001
                napake.append("%s branje: %s: %s" % (kdo, type(e).__name__, e))

        def pisec(s, kdo, stevilo, dolzina):
            try:
                for i in range(stevilo):
                    kos = (struct.pack(">I", i) * (dolzina // 4 + 1))[:dolzina]
                    poslano[kdo].update(kos)
                    s.sendall(kos)
            except Exception as e:  # noqa: BLE001
                napake.append("%s pisanje: %s: %s" % (kdo, type(e).__name__, e))

        niti = [threading.Thread(target=bralec, args=(self.a, "a"), daemon=True),
                threading.Thread(target=bralec, args=(self.b, "b"), daemon=True),
                threading.Thread(target=pisec, args=(self.a, "a", okvirjev, velikost), daemon=True),
                threading.Thread(target=pisec, args=(self.b, "b", majhnih, majhen), daemon=True)]
        for n in niti:
            n.start()
        for n in niti:
            n.join(40)
        self.assertEqual(napake, [])
        self.assertFalse(any(n.is_alive() for n in niti), "prenos se ni koncal")
        self.assertEqual(prejeto["b_n"], okvirjev * velikost)
        self.assertEqual(prejeto["a_n"], majhnih * majhen)
        self.assertEqual(prejeto["b"].hexdigest(), poslano["a"].hexdigest(), "veliki okvirji so prisli spremenjeni")
        self.assertEqual(prejeto["a"].hexdigest(), poslano["b"].hexdigest(), "majhni okvirji so prisli spremenjeni")

    def test_okvirja_dveh_piscev_se_ne_prepleteta(self):
        """Dve niti pisejo v isto vticnico: vsak sendall mora priti cel, ne zmesan z drugim."""
        na_pisca, napake = 300, []

        def pisec(oznaka: int, dolzina: int):
            try:
                telo = bytes([oznaka]) * dolzina
                for _ in range(na_pisca):
                    self.a.sendall(struct.pack(">BI", oznaka, dolzina) + telo)
            except Exception as e:  # noqa: BLE001
                napake.append("pisanje: %s" % e)

        pisca = [threading.Thread(target=pisec, args=(1, 20000), daemon=True),
                 threading.Thread(target=pisec, args=(2, 333), daemon=True)]
        for p in pisca:
            p.start()
        zbrano = b""
        videni = {1: 0, 2: 0}
        while videni[1] + videni[2] < 2 * na_pisca:
            while len(zbrano) < 5:
                zbrano += self.b.recv(65536)
            oznaka, dolzina = struct.unpack(">BI", zbrano[:5])
            self.assertIn(oznaka, (1, 2), "glava okvirja je pokvarjena - okvirja sta se prepletla")
            while len(zbrano) < 5 + dolzina:
                zbrano += self.b.recv(65536)
            telo, zbrano = zbrano[5:5 + dolzina], zbrano[5 + dolzina:]
            self.assertEqual(telo, bytes([oznaka]) * dolzina)
            videni[oznaka] += 1
        for p in pisca:
            p.join(10)
        self.assertEqual(napake, [])
        self.assertEqual(videni, {1: na_pisca, 2: na_pisca})


class OmejitevInKonec(_Osnova):
    def test_casovna_omejitev_velja_in_ne_pokvari_povezave(self):
        self.a.settimeout(0.2)
        zacetek = time.monotonic()
        with self.assertRaises(socket.timeout):
            self.a.recv(100)
        self.assertLess(time.monotonic() - zacetek, 2.0)
        self.assertGreaterEqual(time.monotonic() - zacetek, 0.15)
        self.b.sendall(b"potem pride")
        self.a.settimeout(5.0)
        self.assertEqual(self.a.recv(100), b"potem pride")
        self.assertEqual(self.a.gettimeout(), 5.0)

    def test_pisanje_ima_lahko_svojo_omejitev(self):
        """Pretok v zivo: branje caka poljubno dolgo, pisanje pa ne - kdor nicesar ne vzame, ga ni vec."""
        self.a.settimeout(None)
        self.a.nastavi_rok_pisanja(0.4)
        prebrano = {}

        def beri():
            try:
                prebrano["kos"] = self.a.recv(100)
            except Exception as e:  # noqa: BLE001
                prebrano["napaka"] = e

        bralec = threading.Thread(target=beri, daemon=True)
        bralec.start()
        zacetek = time.monotonic()
        with self.assertRaises(socket.timeout):
            self.a.sendall(bytes(32 * 1024 * 1024))          # druga stran ne bere: vticnica se napolni
        trajalo = time.monotonic() - zacetek
        self.assertGreaterEqual(trajalo, 0.35)
        self.assertLess(trajalo, 5.0)
        # Branje omejitve pisanja ni dobilo: se vedno caka in dobi, kar pride.
        time.sleep(0.3)
        self.assertTrue(bralec.is_alive(), "bralna nit se je koncala: %r" % (prebrano,))
        self.b.sendall(b"pride")
        bralec.join(5)
        self.assertEqual(prebrano.get("kos"), b"pride")

    def test_brez_svoje_omejitve_velja_za_pisanje_ista_kot_za_branje(self):
        self.a.settimeout(0.4)
        zacetek = time.monotonic()
        with self.assertRaises(socket.timeout):
            self.a.sendall(bytes(32 * 1024 * 1024))
        self.assertLess(time.monotonic() - zacetek, 5.0)

    def test_po_prekinjenem_pisanju_se_ne_pise_vec(self):
        """Omejitev sredi zapisa: OpenSSL ima zapis ze pripravljen, drugacni podatki za njim bi tok pokvarili."""
        self.a.settimeout(None)
        self.a.nastavi_rok_pisanja(0.3)
        with self.assertRaises(socket.timeout):
            self.a.sendall(bytes(32 * 1024 * 1024))
        zacetek = time.monotonic()
        with self.assertRaises(ConnectionError):
            self.a.sendall(b"naslednji okvir")
        self.assertLess(time.monotonic() - zacetek, 0.2, "zapora mora javiti takoj, ne sele po omejitvi")

    def test_zaprtje_druge_strani_je_pravi_konec(self):
        self.b.sendall(b"zadnje")
        self.b.close()
        self.assertEqual(self.a.recv(100), b"zadnje")
        self.assertEqual(self.a.recv(100), b"")

    def test_close_zbudi_nit_ki_bere(self):
        """Bralna nit caka na podatke; close() iz druge niti jo mora zbuditi takoj, ne sele ob omejitvi."""
        izid = {}

        def beri():
            zacetek = time.monotonic()
            try:
                izid["kos"] = self.a.recv(100)
            except Exception as e:  # noqa: BLE001
                izid["napaka"] = e
            izid["cas"] = time.monotonic() - zacetek

        nit = threading.Thread(target=beri, daemon=True)
        nit.start()
        time.sleep(0.2)
        self.a.close()
        nit.join(5)
        self.assertFalse(nit.is_alive(), "bralna nit se po close() ni zbudila")
        self.assertLess(izid["cas"], 3.0)
        self.assertTrue(isinstance(izid.get("napaka"), ConnectionError) or izid.get("kos") == b"")

    def test_pisanje_po_zaprtju_je_napaka_povezave(self):
        self.a.close()
        with self.assertRaises(OSError):
            self.a.sendall(b"x")

    def test_recv_into(self):
        self.b.sendall(b"v medpomnilnik")
        medpomnilnik = bytearray(64)
        n = self.a.recv_into(medpomnilnik)
        self.assertEqual(bytes(medpomnilnik[:n]), b"v medpomnilnik")

    def test_klici_mimo_kljucavnice_niso_dovoljeni(self):
        """makefile() in podobni bi brali naravnost iz ovite vticnice: mimo kljucavnice in neblokirajoce."""
        for ime in ("makefile", "read", "write", "sendfile", "unwrap"):
            with self.assertRaises(AttributeError, msg=ime):
                getattr(self.a, ime)

    def test_ostalo_gre_na_pravo_vticnico(self):
        self.assertEqual(self.a.getpeername()[0], "127.0.0.1")
        self.assertTrue(str(self.a.version()).startswith("TLS"))
        self.assertGreaterEqual(self.a.fileno(), 0)

    def test_prednostno_pisanje_prehiti_zaporedno_sliko(self):
        """Prednostni okvir (kazalec) se vrine pred cakalno vrsto obicajnih okvirjev deterministično."""
        self.a.settimeout(5)
        self.b.settimeout(5)
        vrstni_red = []
        prvi_drzi = threading.Event()
        spusti_prvega = threading.Event()
        obicajni_caka = threading.Event()
        prednostni_caka = threading.Event()
        pravi_send = self.a._s.send
        stevec = [0]

        def zadrzani_send(podatki):
            stevec[0] += 1
            if stevec[0] == 1:
                prvi_drzi.set()
                spusti_prvega.wait(5)
            vrstni_red.append(bytes(podatki[:1]))
            return pravi_send(podatki)

        self.a._s.send = zadrzani_send
        try:
            def bralec():
                try:
                    while self.b.recv(4096):
                        pass
                except OSError:
                    pass

            threading.Thread(target=bralec, daemon=True).start()
            t1 = threading.Thread(target=lambda: self.a.sendall(b"A" * 64), daemon=True)
            t1.start()
            self.assertTrue(prvi_drzi.wait(2))

            def obicajni():
                obicajni_caka.set()
                self.a.sendall(b"V" * 64)

            def prednostni():
                prednostni_caka.set()
                self.a.sendall_prednostno(b"K" * 64)

            t_v = threading.Thread(target=obicajni, daemon=True)
            t_v.start()
            self.assertTrue(obicajni_caka.wait(2))
            t_k = threading.Thread(target=prednostni, daemon=True)
            t_k.start()
            self.assertTrue(prednostni_caka.wait(2))
            # Pocakaj, da se prednostna nit registrira v _prednost_caka, nato spusti prvega pisalca.
            rok = time.monotonic() + 2.0
            while self.a._prednost_caka == 0 and time.monotonic() < rok:
                time.sleep(0.005)
            self.assertEqual(self.a._prednost_caka, 1)
            spusti_prvega.set()
            t1.join(5)
            t_k.join(5)
            t_v.join(5)
            self.assertEqual(vrstni_red, [b"A", b"K", b"V"])
        finally:
            self.a._s.send = pravi_send


class Ovijanje(unittest.TestCase):
    def test_navadna_vticnica_ostane_kot_je(self):
        a, b = socket.socketpair()
        try:
            self.assertIs(link_vticnik.zavaruj(a), a)
            link_vticnik.brez_zamika(a)          # socketpair nima TCP_NODELAY: klic ne sme pasti
            link_vticnik.brez_zamika(object())
            link_vticnik.omeji_neposlano(a)      # socketpair nima TCP_NOTSENT_LOWAT: klic ne sme pasti
            link_vticnik.omeji_neposlano(object())
        finally:
            a.close()
            b.close()

    @unittest.skipUnless(hasattr(socket, "TCP_NOTSENT_LOWAT"), "TCP_NOTSENT_LOWAT je samo na Linuxu")
    def test_omeji_neposlano_nastavi_lowat(self):
        posluh = socket.socket()
        posluh.bind(("127.0.0.1", 0))
        posluh.listen(1)
        a = socket.create_connection(posluh.getsockname(), timeout=5)
        b, _ = posluh.accept()
        posluh.close()
        try:
            link_vticnik.omeji_neposlano(a, 16384)
            vrednost = a.getsockopt(socket.IPPROTO_TCP, socket.TCP_NOTSENT_LOWAT)
            self.assertEqual(vrednost, 16384)
        finally:
            a.close()
            b.close()


@unittest.skipUnless(hasattr(socket, "TCP_INFO"), "TCP_INFO je samo na Linuxu")
class StanjeTcp(unittest.TestCase):
    """tcp_info(): samo branje stanja jedra (meritve seje zaslona in poti soseda)."""

    def test_tcp_info_na_zanki(self):
        posluh = socket.socket()
        posluh.bind(("127.0.0.1", 0))
        posluh.listen(1)
        a = socket.create_connection(posluh.getsockname(), timeout=5)
        b, _ = posluh.accept()
        posluh.close()
        try:
            prej = link_vticnik.tcp_info(a)
            a.sendall(b"x" * 200000)
            prejeto = 0
            b.settimeout(5)
            while prejeto < 200000:
                prejeto += len(b.recv(65536))
            zdaj = link_vticnik.tcp_info(a)
            for info in (prej, zdaj):
                self.assertIsNotNone(info)
                self.assertEqual(info["state"], 1)                      # TCP_ESTABLISHED
                self.assertGreaterEqual(info["rtt_us"], 0)
                self.assertGreaterEqual(info["neposlano"], 0)
                # segs_out steje tudi gole potrditve, data_segs_out samo podatke.
                self.assertLessEqual(info["data_segs_out"], info["segs_out"])
            self.assertGreaterEqual(zdaj["bytes_sent"] - prej["bytes_sent"], 200000)
            # Delez iz bajtov (ne iz segmentov); na zanki ni izgub.
            self.assertEqual(link_vticnik.delez_retrans(prej, zdaj), 0.0)
            self.assertEqual(link_vticnik.delez_retrans({"bytes_sent": 1000, "bytes_retrans": 0, "segs_out": 10},
                                                        {"bytes_sent": 3000, "bytes_retrans": 100, "segs_out": 90}),
                             0.05)
            self.assertEqual(link_vticnik.delez_retrans({"total_retrans": 0, "data_segs_out": 10},
                                                        {"total_retrans": 2, "data_segs_out": 50}), 0.05)
            self.assertIsNone(link_vticnik.delez_retrans(zdaj, zdaj), "brez prometa delez ni znan")
            self.assertIsNone(link_vticnik.delez_retrans(None, zdaj))
        finally:
            a.close()
            b.close()

    def test_tcp_info_skozi_varno_tls(self):
        mapa = tempfile.mkdtemp(prefix="safeer-vticnik-tcp-")
        try:
            try:
                a, b = _par_tls(mapa)
            except Exception as e:  # noqa: BLE001 - brez orodja za potrdilo testa ni mogoce izvesti
                self.skipTest("potrdila ni mogoce ustvariti: %s" % e)
            a.settimeout(5.0)
            va, vb = link_vticnik.zavaruj(a), link_vticnik.zavaruj(b)
            try:
                self.assertIsInstance(va, link_vticnik.VarnaTls)
                va.sendall(b"pozdrav")
                self.assertEqual(vb.recv(64), b"pozdrav")
                info = link_vticnik.tcp_info(va)
                self.assertIsNotNone(info)
                self.assertEqual(info["state"], 1)
                self.assertGreater(info["bytes_sent"], 0)
            finally:
                va.close()
                vb.close()
        finally:
            shutil.rmtree(mapa, ignore_errors=True)

    def test_brez_tcp_vrne_none(self):
        a, b = socket.socketpair()
        try:
            self.assertIsNone(link_vticnik.tcp_info(a))
        finally:
            a.close()
            b.close()
        self.assertIsNone(link_vticnik.tcp_info(object()))
        zaprta = socket.socket()
        zaprta.close()
        self.assertIsNone(link_vticnik.tcp_info(zaprta))


def _okvir_streznika(telo: bytes, opkoda: int = 0x1, zadnji: bool = True) -> bytes:
    glava = bytes([(0x80 if zadnji else 0) | opkoda])
    if len(telo) < 126:
        glava += bytes([len(telo)])
    elif len(telo) < 65536:
        glava += bytes([126]) + struct.pack(">H", len(telo))
    else:
        glava += bytes([127]) + struct.pack(">Q", len(telo))
    return glava + telo


class OdjemalecPreziviOmejitev(unittest.TestCase):
    """WsOdjemalec.prejmi(): casovna omejitev sredi okvirja ne sme pokvariti toka."""

    def setUp(self):
        self.a, self.b = socket.socketpair()
        self.a.settimeout(0.2)
        self.o = link_hub.WsOdjemalec("ws://127.0.0.1:1/cast/ws")
        self.o.vticnik = self.a

    def tearDown(self):
        self.a.close()
        self.b.close()

    def test_omejitev_sredi_okvirja(self):
        okvir = _okvir_streznika(("x" * 5000).encode())
        self.b.sendall(okvir[:3])                # glava in pol razsirjene dolzine
        with self.assertRaises(socket.timeout):
            self.o.prejmi()
        self.b.sendall(okvir[3:900])             # del telesa
        with self.assertRaises(socket.timeout):
            self.o.prejmi()
        self.b.sendall(okvir[900:] + _okvir_streznika(b"drugi"))
        self.assertEqual(self.o.prejmi(), "x" * 5000)
        self.assertEqual(self.o.prejmi(), "drugi")

    def test_omejitev_med_deli_razdeljenega_sporocila(self):
        self.b.sendall(_okvir_streznika(b"prvi del, ", zadnji=False))
        with self.assertRaises(socket.timeout):
            self.o.prejmi()
        self.b.sendall(_okvir_streznika(b"", opkoda=0x9))                      # ping vmes ne prekine sporocila
        self.b.sendall(_okvir_streznika(b"drugi del", opkoda=0x0, zadnji=True))
        self.assertEqual(self.o.prejmi(), "prvi del, drugi del")

    def test_prevelik_okvir_se_zavrne_pred_branjem(self):
        self.b.sendall(bytes([0x81, 127]) + struct.pack(">Q", link_hub.NAJVECJE_SPOROCILO + 1))
        with self.assertRaises(ConnectionError):
            self.o.prejmi()


if __name__ == "__main__":
    unittest.main()


class OhraniZivost(unittest.TestCase):
    def test_keepalive_in_roki(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            link_vticnik.ohrani_zivost(s)
            self.assertEqual(s.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE), 1)
            if hasattr(socket, "TCP_KEEPIDLE"):
                self.assertEqual(s.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE), link_vticnik.ZIVOST_MIROVANJE_S)
                self.assertEqual(s.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL), link_vticnik.ZIVOST_PRESLEDEK_S)
                self.assertEqual(s.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT), link_vticnik.ZIVOST_POSKUSI)
        finally:
            s.close()

    def test_brez_vticnice_ne_pade(self):
        link_vticnik.ohrani_zivost(object())
