import unittest
from unittest import mock

from core import navidezni_zaslon as nz


class _Proc:
    def __init__(self, dnevnik):
        self.d = dnevnik

    def terminate(self):
        self.d.append("odjemalec_ustavljen")

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.d.append("odjemalec_ubit")


class NavideznZaslonTest(unittest.TestCase):
    def test_nov_izhod_samo_ce_natanko_en(self):
        self.assertEqual(nz.nov_izhod(["eDP-1"], ["eDP-1", "DVI-I-1-1"]), "DVI-I-1-1")
        self.assertIsNone(nz.nov_izhod(["eDP-1"], ["eDP-1"]))
        self.assertIsNone(nz.nov_izhod(["eDP-1"], ["eDP-1", "A", "B"]))

    def test_izhodi_xrandr_samo_povezani(self):
        izpis = "Screen 0: minimum 8 x 8\neDP-1 connected primary 1920x1080+0+0\nHDMI-1 disconnected\n"
        self.assertEqual(nz.izhodi_xrandr(lambda u: izpis), ["eDP-1"])

    def test_vrstni_red_ustavitve_monitor_najprej(self):
        d = []

        def zazeni(ukaz):
            d.append("xrandr:" + " ".join(ukaz[1:]))
            return ""

        def pisi(pot, v):
            d.append("pisi:" + pot.rsplit("/", 1)[1])
            return True

        z = nz.NavideznZaslon(["x"], zazeni=zazeni, pisi=pisi, spi=lambda s: None)
        z.izhod = "DVI-I-1-1"
        z.proces = _Proc(d)
        z.ustavi()
        self.assertEqual(d, ["xrandr:--output DVI-I-1-1 --off", "odjemalec_ustavljen", "pisi:remove_all"])
        self.assertIsNone(z.izhod)

    def test_nevarno_ime_izhoda_ne_gre_v_xrandr(self):
        klici = []
        nz.varno_izklopi("--slabo;x y", lambda u: klici.append(u) or "")
        self.assertEqual(klici, [])

    def test_brez_modula_ni_poskusa(self):
        with mock.patch.object(nz, "modul_nalozen", return_value=False):
            self.assertIsNone(nz.NavideznZaslon(["x"]).zacni())


if __name__ == "__main__":
    unittest.main()


class EdidTest(unittest.TestCase):
    def test_privzeti_edid_je_veljaven(self):
        from core import evdi_odjemalec as eo
        e = eo.edid_privzet()
        self.assertEqual(len(e), 128)
        self.assertEqual(e[:8], bytes([0, 255, 255, 255, 255, 255, 255, 0]))
        self.assertEqual(sum(e) % 256, 0)
        self.assertIn(b"Safeer", e)
        self.assertEqual(e[54:56], bytes([0x02, 0x3A]))   # 148,5 MHz (1920x1080@60)

    def test_uvoz_ne_nalozi_knjiznice(self):
        # uvoz modula sam ne sme zahtevati libevdi (nalozi se sele ob Odjemalec())
        from core import evdi_odjemalec as eo
        with self.assertRaises(ValueError):
            eo.Odjemalec(b"\x00" * 10, lib=object())
