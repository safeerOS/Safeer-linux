import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from core import varen_xml

KOREN = Path(__file__).resolve().parent.parent


class VarenXmlTest(unittest.TestCase):
    def test_navaden_xml_deluje(self):
        self.assertEqual(varen_xml.fromstring(b"<a><b>x</b></a>").find("b").text, "x")

    def test_notranji_dtd_zavrnjen(self):
        with self.assertRaises(ET.ParseError):
            varen_xml.fromstring('<!DOCTYPE a [<!ENTITY e "x">]><a>&e;</a>')

    def test_utf16_dtd_zavrnjen(self):
        with self.assertRaises(ET.ParseError):
            varen_xml.fromstring('<?xml version="1.0" encoding="utf-16"?><!DOCTYPE a [<!ENTITY e "x">]><a>&e;</a>'.encode("utf-16"))

    def test_imenski_prostor_kot_pri_et(self):
        self.assertEqual(varen_xml.fromstring('<a xmlns="u:x"><b/></a>')[0].tag, "{u:x}b")

    def test_zunanji_dtd_brez_notranjega_dela_dovoljen(self):
        self.assertEqual(varen_xml.fromstring('<!DOCTYPE rss SYSTEM "http://x/r.dtd"><rss/>').tag, "rss")

    def test_moduli_ne_uporabljajo_golega_fromstring(self):
        for ime in ("dlna_zvocniki", "media_servers", "os_media", "predogled_datotek"):
            self.assertNotRegex((KOREN / "core" / (ime + ".py")).read_text(), r"(ET|ElementTree)\.fromstring\(", ime)


if __name__ == "__main__":
    unittest.main()
