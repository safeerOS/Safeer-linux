import ast
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from core import varen_xml

KOREN = Path(__file__).resolve().parent.parent

#: Goli razclenjevalnik XML, ki sme ostati v core/ in packaging/ samo z dokumentirano lastno zascito (pot brez .py ->
#: dovoljene metode in oznaka zascite, ki mora biti v datoteki). Vse drugo mora skozi varen_xml.
DOVOLJEN_GOLI_RAZCLENJEVALNIK = {
    "core/usenet_nzb": ({"XMLPullParser"}, "_besedilo"),
    # build-time preverjanje lastnih metainfo datotek repozitorija (ne nezaupan vhod); skript se kopira brez core/.
    "packaging/check_version": ({"parse"}, "lastne datoteke repozitorija"),
}
NEVARNI_KLICI = {"fromstring", "parse", "XMLPullParser", "parseString", "XML", "iterparse"}
GOLI_MODULI = ("ET", "ElementTree", "minidom", "expat", "pulldom", "sax")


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

    def test_goli_razclenjevalnik_samo_z_dokumentirano_zascito(self):
        """AST pregled core/ in packaging/: ET.fromstring/parse/XMLPullParser, minidom, sax, pulldom in uvoz teh
        imen (from xml.etree.ElementTree import fromstring) smejo biti samo v datotekah iz
        DOVOLJEN_GOLI_RAZCLENJEVALNIK, vsaka pa mora vsebovati svojo oznako zascite. Nov gol razclenjevalnik
        drugje ta test podre - takrat ga preusmeri na varen_xml ali zascito dokumentiraj tu."""
        poti = sorted((KOREN / "core").rglob("*.py")) + sorted((KOREN / "packaging").rglob("*.py"))
        for pot in poti:
            modul = pot.relative_to(KOREN).with_suffix("").as_posix()
            drevo = ast.parse(pot.read_text(), filename=str(pot))
            dovoljene, oznaka = DOVOLJEN_GOLI_RAZCLENJEVALNIK.get(modul, (set(), None))
            for vozlisce in ast.walk(drevo):
                if isinstance(vozlisce, ast.Attribute):
                    vrednost = vozlisce.value
                    if vozlisce.attr in NEVARNI_KLICI and isinstance(vrednost, ast.Name) and vrednost.id in GOLI_MODULI:
                        self.assertIn(vozlisce.attr, dovoljene,
                                      "%s: gol %s.%s brez dokumentirane zascite" % (modul, vrednost.id, vozlisce.attr))
                if isinstance(vozlisce, ast.ImportFrom):
                    # saxutils (escape) razclenjevalnik ni; ostalo iz xml.dom / xml.sax / xml.etree je.
                    ime = vozlisce.module or ""
                    for a in vozlisce.names:
                        if ime.startswith(("xml.dom", "xml.sax", "xml.etree")) and ime != "xml.sax.saxutils" \
                                and a.name in NEVARNI_KLICI | {"minidom", "pulldom", "parseString"}:
                            self.assertIn(a.name, dovoljene, "%s: uvoz golega %s.%s" % (modul, ime, a.name))
                if isinstance(vozlisce, (ast.Import, ast.ImportFrom)):
                    imena = [a.name for a in vozlisce.names] + [getattr(vozlisce, "module", None) or ""]
                    self.assertFalse(any(ime and "minidom" in ime for ime in imena), "%s: minidom" % modul)
            if modul in DOVOLJEN_GOLI_RAZCLENJEVALNIK:
                self.assertIn(oznaka, pot.read_text(),
                              "%s: manjka dokumentirana zascita %s" % (modul, oznaka))

    def test_varen_xml_nima_omejitve_velikosti_meje_da_klicatelj(self):
        # Odlocitev (10. 12. 2026, dokumentirana v core/varen_xml.py): meje da klicatelj, ne ta modul.
        # Tu je zapisana, da je ne bi kdo tiho spremenil: vhod 1 MiB brez DTD se razcleni, velikost omeji klicatelj.
        velik = b"<a>" + b"x" * (1024 * 1024) + b"</a>"
        self.assertEqual(len(varen_xml.fromstring(velik).text), 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
