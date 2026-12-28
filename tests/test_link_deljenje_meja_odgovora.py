"""Link Core uskladitev s TV (13. 12. 2026, najdba F3): odgovor oddaljenega huba se bere z mejo 1 MiB, ne brez nje."""
import http.client
import os
import socket
import tempfile
import threading
import time
import unittest
from unittest import mock

from core import link_deljenje
from core import link_viri


class _Odgovor:
    status = 200

    def __init__(self, bajti: int):
        self.ostalo = bajti
        self.prebrano = 0

    def read(self, n=None):
        k = self.ostalo if n is None else min(n, self.ostalo)
        self.ostalo -= k
        self.prebrano += k
        return b"x" * k


class _Povezava:
    def __init__(self, odgovor):
        self._o = odgovor

    def putrequest(self, *a, **k): pass
    def putheader(self, *a, **k): pass
    def endheaders(self): pass
    def send(self, kos): pass
    def getresponse(self): return self._o
    def close(self): pass


class MejaOdgovora(unittest.TestCase):
    def _oddaja(self, bajtov):
        o = _Odgovor(bajtov)
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"a")
        try:
            with mock.patch.object(link_deljenje.link_tls, "_PripetaHttps", lambda *a, **k: _Povezava(o)):
                r = link_deljenje._oddaja("h", 1, "o", "z", "/p", f.name, 1, "s", 0, False, lambda n: None)
        finally:
            os.unlink(f.name)
        return o, r

    def test_prevelik_odgovor_se_ne_prebere_do_konca(self):
        o, r = self._oddaja(50 * 1024 * 1024)
        self.assertLessEqual(o.prebrano, 1024 * 1024 + 1)
        self.assertEqual(r[0], "napaka")

    def test_majhen_odgovor_ostane_veljaven(self):
        o, r = self._oddaja(0)
        self.assertEqual(r[0], "ok")


class _Tok:
    """Odgovor GET: status 200, neskoncen tok ali napovedana velikost."""
    status = 200

    def __init__(self, napovedano=None):
        self.napovedano = napovedano
        self.prebrano = 0

    def getheader(self, ime, privzeto=None):
        if ime == "Content-Length" and self.napovedano is not None:
            return str(self.napovedano)
        return privzeto

    def read(self, n=None):
        k = n or 65536
        if self.prebrano > 64 * 1024 * 1024:
            return b""           # varovalo preizkusa: tok bi bil sicer neskoncen
        self.prebrano += k
        return b"x" * k

    read1 = read


class _GetPovezava(_Povezava):
    def request(self, *a, **k): pass


class MejaPrejema(unittest.TestCase):
    """Meja je rezerva na disku, ne velikost: posiljanje dovoli 1 TiB (link_posiljanje.NAJVECJA_DATOTEKA)."""

    def _prevzem(self, tok, prosto):
        with tempfile.TemporaryDirectory() as d:
            disk = mock.Mock(side_effect=lambda m: mock.Mock(free=prosto - tok.prebrano))
            with mock.patch.object(link_deljenje.link_tls, "_PripetaHttps", lambda *a, **k: _GetPovezava(tok)), \
                    mock.patch.object(link_deljenje.shutil, "disk_usage", disk), \
                    mock.patch.object(link_deljenje, "PROSTOR_NA_BAJTOV", 1024 * 1024):
                return link_deljenje._prevzemi("wss://h:1/x", "o", "/p", "a.bin", "", d, spi=lambda s: None), os.listdir(d)

    def test_napovedana_velikost_brez_prostora_se_ne_bere(self):
        tok = _Tok(napovedano=100 * 1024 ** 3)
        r, ostanki = self._prevzem(tok, 50 * 1024 ** 3)
        self.assertEqual((r[0], r[1], tok.prebrano, ostanki), (None, "ni prostora", 0, []))

    def test_neskoncen_tok_brez_napovedi_ne_napolni_diska(self):
        tok = _Tok()
        r, ostanki = self._prevzem(tok, link_viri.NAJMANJ_REZERVE_DISKA + 4 * 1024 * 1024)
        self.assertEqual((r[0], r[1], ostanki), (None, "ni prostora", []))
        self.assertLessEqual(tok.prebrano, 6 * 1024 * 1024)

    def test_velika_datoteka_s_prostorom_se_bere(self):
        tok = _Tok(napovedano=20 * 1024 ** 3)             # nad nekdanjo mejo 8 GiB
        self._prevzem(tok, 1024 ** 4)
        self.assertGreater(tok.prebrano, 0)


class _PocasenTok:
    """Tok s stalno hitrostjo; ura skoci za sekundo pri vsakem branju (lazna ura, preizkus ne caka)."""
    status = 200

    def __init__(self, ura, bajtov_na_sekundo, trajanje_s):
        self.ura, self.bps, self.ostalo = ura, bajtov_na_sekundo, trajanje_s
        self.prebrano = 0

    def getheader(self, ime, privzeto=None):
        return privzeto

    def read(self, n=None):
        if self.ostalo <= 0:
            return b""
        self.ostalo -= 1
        self.ura[0] += 1.0
        self.prebrano += self.bps
        return b"x" * self.bps

    read1 = read


class NajmanjsaHitrost(unittest.TestCase):
    def _prevzem(self, bps, trajanje_s=600):
        ura = [1000.0]
        tok = _PocasenTok(ura, bps, trajanje_s)
        with tempfile.TemporaryDirectory() as d:
            delno = os.path.join(d, "delno")
            with mock.patch.object(link_deljenje.link_tls, "_PripetaHttps", lambda *a, **k: _GetPovezava(tok)), \
                    mock.patch.object(link_deljenje.time, "monotonic", lambda: ura[0]):
                r = link_deljenje._prevzem_enkrat("h", 1, "o", "/p", delno, "")
            return r, os.path.exists(delno), ura[0] - 1000.0

    def test_tok_pod_mejo_se_prekine_in_obdrzi_preneseno(self):
        r, obstaja, trajalo = self._prevzem(1024)          # 1 KiB/s
        self.assertEqual(r[:2], ("znova", "prenos prepocasen"))
        self.assertTrue(obstaja, "nov poskus nadaljuje z Range")
        self.assertLess(trajalo, 200)                       # prekinitev po oknu, ne po koncu toka

    def test_tok_tik_nad_mejo_pride_skozi(self):
        r, obstaja, _ = self._prevzem(40 * 1024)           # 40 KiB/s > 32 KiB/s
        self.assertEqual(r[0], "ok")
        self.assertTrue(obstaja)

    def test_kapljajoc_tok_prek_prave_vticnice_se_prekine(self):
        """HTTPResponse.read(64 KiB) caka na cel kos: tok po bajtu bi preverjanje hitrosti obsel (prava povezava, ne lazna)."""
        streznik = socket.create_server(("127.0.0.1", 0))
        konec = threading.Event()

        def kaplja():
            c, _ = streznik.accept()
            with c:
                c.recv(4096)
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000000\r\n\r\n")
                for _ in range(200):
                    if konec.wait(0.05):
                        return
                    try:
                        c.sendall(b"x")
                    except OSError:
                        return
        nit = threading.Thread(target=kaplja, daemon=True)
        nit.start()
        self.addCleanup(streznik.close)
        self.addCleanup(nit.join, 3)
        self.addCleanup(konec.set)
        vrata = streznik.getsockname()[1]
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(link_deljenje.link_tls, "_PripetaHttps",
                                  lambda h, p, o, t: http.client.HTTPConnection("127.0.0.1", vrata, timeout=10)), \
                mock.patch.object(link_deljenje, "OKNO_HITROSTI_S", 1.2):
            zacetek = time.monotonic()
            r = link_deljenje._prevzem_enkrat("h", 1, "o", "/p", os.path.join(d, "delno"), "")
            trajalo = time.monotonic() - zacetek
        self.assertEqual(r[:2], ("znova", "prenos prepocasen"))
        self.assertLess(trajalo, 8, "prekinitev med tokom (okno 1,2 s), ne sele ob njegovem koncu (10 s)")


if __name__ == "__main__":
    unittest.main()


def test_neizmerljiv_disk_ima_zgornjo_mejo(monkeypatch, tmp_path):
    """Ce prostora ni mogoce izmeriti, prejem ne sme biti brez meje (napovedana velikost in ze prejeto)."""
    from core import link_deljenje as d

    def brez_meritve(_):
        raise OSError("statvfs")
    monkeypatch.setattr(d.shutil, "disk_usage", brez_meritve)
    meja = d.MEJA_BREZ_MERITVE
    assert d._dovolj_prostora(str(tmp_path), meja)
    assert not d._dovolj_prostora(str(tmp_path), meja + 1)
    assert not d._dovolj_prostora(str(tmp_path), 0, prejeto=meja + 1)
