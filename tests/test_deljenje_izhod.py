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
