"""Razsirjen zaslon: deljenje zaslona zajame izbrani izhod (navidezni monitor), sicer primarni monitor."""
import unittest
from unittest import mock

from core import link_deljenje, x11

MONITORJI = [
    {"ime": "VGA-1", "x": 0, "y": 0, "sirina": 1440, "visina": 900, "primarni": True},
    {"ime": "DVI-I-1-1", "x": 1440, "y": 0, "sirina": 1920, "visina": 1080, "primarni": False},
]


class _Povezava:
    def monitorji(self):
        return MONITORJI


def _obmocje(izhod):
    d = link_deljenje.DeljenjeZaslona("", "", "", "x", "c", "TV")
    with mock.patch.object(link_deljenje, "IZHOD_ZAJEMA", izhod), \
            mock.patch("core.seja_prikaza.je_wayland", return_value=False), \
            mock.patch.object(x11, "Povezava", _Povezava), \
            mock.patch.object(x11, "primarni_monitor", return_value=MONITORJI[0]):
        d._pripravi_zajem()
    return d._obmocje


class IzhodZajemaTest(unittest.TestCase):
    def test_brez_izhoda_primarni_monitor(self):
        self.assertEqual(_obmocje(""), (0, 0, 1440, 900))

    def test_izbrani_izhod_je_navidezni_monitor(self):
        self.assertEqual(_obmocje("DVI-I-1-1"), (1440, 0, 1920, 1080))

    def test_neznan_izhod_ostane_primarni(self):
        self.assertEqual(_obmocje("HDMI-9"), (0, 0, 1440, 900))


if __name__ == "__main__":
    unittest.main()


class UvoziSafeerOsTest(unittest.TestCase):
    """Moduli, ki jih mostovi Zasloni kličejo kot globalna imena, morajo biti uvoženi na vrhu safeer_os.py
    (29. 11. 2026: manjkajoč uvoz link_zaslon je podrl »Razširi« šele ob pritisku na gumb)."""

    def test_globalna_imena_so_uvozena(self):
        import ast
        import os
        pot = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "safeer_os.py")
        drevo = ast.parse(open(pot, encoding="utf-8").read())
        uvozeni = set()
        for n in drevo.body:
            if isinstance(n, ast.ImportFrom):
                uvozeni |= {a.asname or a.name for a in n.names}
            elif isinstance(n, ast.Import):
                uvozeni |= {(a.asname or a.name).split(".")[0] for a in n.names}
        for ime in ("link_zaslon", "link_deljenje", "navidezni_zaslon", "link_prostori", "en_proces"):
            self.assertIn(ime, uvozeni, ime)
