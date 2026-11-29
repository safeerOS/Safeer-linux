import unittest

from core import razporeditev_zaslonov as r

DVA_RAZSIRJENA = """Screen 0: minimum 320 x 200, current 3360 x 1080
HDMI-1 connected 1920x1080+1440+0 (normal left inverted right x axis y axis) 510mm x 290mm
VGA-1 connected primary 1440x900+0+0 (normal left inverted right x axis y axis) 410mm x 256mm
   1440x900      59.89*+
DP-1 disconnected (normal left inverted right x axis y axis)
"""
EN = "VGA-1 connected primary 1440x900+0+0 (normal) 410mm x 256mm\nHDMI-1 disconnected\n"
DRUGI_IZKLOPLJEN = "VGA-1 connected primary 1440x900+0+0 (normal)\nHDMI-1 connected (normal left inverted right x axis y axis)\n"
PODVOJENO = "VGA-1 connected primary 1440x900+0+0 (normal)\nHDMI-1 connected 1440x900+0+0 (normal)\n"


def _x(besedilo):
    return lambda ukaz: besedilo


class RazporeditevTest(unittest.TestCase):
    def test_glavni_je_primarni_ne_prvi_v_izpisu(self):
        s = r.izhodi(_x(DVA_RAZSIRJENA))
        self.assertEqual(r.glavni(s)["ime"], "VGA-1")
        self.assertEqual(r.nacin(s), "razsirjeno")

    def test_en_zaslon(self):
        self.assertEqual(r.stanje(_x(EN))["nacin"], "en_zaslon")
        self.assertFalse(r.stanje(_x(EN))["vec"])

    def test_samo_prvi_in_podvojeno(self):
        self.assertEqual(r.nacin(r.izhodi(_x(DRUGI_IZKLOPLJEN))), "samo_prvi")
        self.assertEqual(r.nacin(r.izhodi(_x(PODVOJENO))), "podvojeno")

    def test_ukazi(self):
        s = r.izhodi(_x(DVA_RAZSIRJENA))
        self.assertEqual(r.ukaz_za("razsirjeno", s), ["xrandr", "--output", "VGA-1", "--primary", "--auto", "--output", "HDMI-1", "--auto", "--right-of", "VGA-1"])
        self.assertIn("--same-as", r.ukaz_za("podvojeno", s))
        self.assertEqual(r.ukaz_za("samo_prvi", s)[-2:], ["HDMI-1", "--off"])
        self.assertIsNone(r.ukaz_za("razsirjeno", r.izhodi(_x(EN))))
        self.assertIsNone(r.ukaz_za("neznano", s))

    def test_nastavi_zazene_ukaz(self):
        klici = []

        def z(u):
            klici.append(u)
            return DVA_RAZSIRJENA
        izid = r.nastavi("razsirjeno", z)
        self.assertTrue(izid["ok"])
        self.assertEqual(klici[1][0], "xrandr")
        self.assertEqual(r.nastavi("razsirjeno", _x(EN))["koda"], "ni_dveh_zaslonov")


if __name__ == "__main__":
    unittest.main()
