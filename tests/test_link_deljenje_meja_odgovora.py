"""Link Core uskladitev s TV (13. 12. 2026, najdba F3): odgovor oddaljenega huba se bere z mejo 1 MiB, ne brez nje."""
import os
import tempfile
import unittest
from unittest import mock

from core import link_deljenje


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


class _GetPovezava(_Povezava):
    def request(self, *a, **k): pass


class MejaPrejema(unittest.TestCase):
    def _prevzem(self, tok, meja=1024 * 1024):
        with tempfile.TemporaryDirectory() as d:
            delno = os.path.join(d, "delno")
            with mock.patch.object(link_deljenje.link_tls, "_PripetaHttps", lambda *a, **k: _GetPovezava(tok)), \
                    mock.patch.object(link_deljenje, "NAJVEC_PREJEM", meja):
                r = link_deljenje._prevzem_enkrat("h", 1, "o", "/p", delno, "")
            return r, os.path.exists(delno)

    def test_napovedana_prevelika_velikost_se_ne_bere(self):
        tok = _Tok(napovedano=10 * 1024 * 1024)
        r, obstaja = self._prevzem(tok)
        self.assertEqual(r[0], "koncno")
        self.assertEqual(tok.prebrano, 0)
        self.assertFalse(obstaja)

    def test_neskoncen_tok_brez_napovedi_se_prekine_in_delno_zavrze(self):
        tok = _Tok()
        r, obstaja = self._prevzem(tok)
        self.assertEqual(r[0], "koncno")
        self.assertLessEqual(tok.prebrano, 1024 * 1024 + 64 * 1024)
        self.assertFalse(obstaja)

    def test_meja_je_nad_najvecjo_zakonito_velikostjo(self):
        self.assertGreater(link_deljenje.NAJVEC_PREJEM, link_deljenje.link_delta.NAJVEC_VELIKOST)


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

    def test_tok_pod_mejo_se_prekine_z_razlogom_in_delno_zavrze(self):
        r, obstaja, trajalo = self._prevzem(1024)          # 1 KiB/s
        self.assertEqual(r[:2], ("koncno", "prenos prepocasen"))
        self.assertFalse(obstaja)
        self.assertLess(trajalo, 200)                       # prekinitev po oknu, ne po koncu toka

    def test_tok_tik_nad_mejo_pride_skozi(self):
        r, obstaja, _ = self._prevzem(40 * 1024)           # 40 KiB/s > 32 KiB/s
        self.assertEqual(r[0], "ok")
        self.assertTrue(obstaja)


if __name__ == "__main__":
    unittest.main()
