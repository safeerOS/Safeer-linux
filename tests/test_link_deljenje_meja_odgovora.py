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


if __name__ == "__main__":
    unittest.main()
