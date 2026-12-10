"""Upravljanje s programi: ena resnica za priljubljene/pripete in predpomnilnik seznama .desktop (pregled 10. 12. 2026)."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from core import os_programi, priljubljeno


def _vnos(mapa, ime, naziv, dodatno=""):
    with open(os.path.join(mapa, ime), "w", encoding="utf-8") as f:
        f.write("[Desktop Entry]\nType=Application\nName=%s\nExec=true\n%s" % (naziv, dodatno))


class Osnova(unittest.TestCase):
    def setUp(self):
        self.mapa = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.mapa, True)
        self.vnosi = os.path.join(self.mapa, "applications")
        os.makedirs(self.vnosi)
        _vnos(self.vnosi, "a.desktop", "Alfa")
        _vnos(self.vnosi, "b.desktop", "Beta")
        self.shramba = os_programi.Shramba(os.path.join(self.mapa, "os.json"))
        self.pril = priljubljeno.Priljubljeno(os.path.join(self.mapa, "priljubljeno.json"))
        self.p = os_programi.Programi(self.shramba, mape=[self.vnosi], namizja=["X-Cinnamon"],
                                      priljubljeni=lambda: self.pril)

    def pripeti(self):
        return [x["id"] for x in self.p.seznam() if x["pripet"]]


class EnVirPripetih(Osnova):
    def test_priljubljen_v_plosci_je_pripet_na_domacem(self):
        self.pril.preklopi("program", "ta:a.desktop", True)
        self.assertEqual(self.pripeti(), ["a.desktop"])

    def test_pripet_na_domacem_je_priljubljen_v_plosci(self):
        self.p.pripni("b.desktop", True)
        self.assertEqual(self.pril.stanje()["programi"], ["ta:b.desktop"])
        self.p.pripni("b.desktop", False)
        self.assertEqual(self.pril.stanje()["programi"], [])

    def test_stari_pripeti_se_enkrat_prenesejo(self):
        self.shramba.set("pripeti", ["b.desktop"])
        self.assertEqual(self.pripeti(), ["b.desktop"])
        self.assertEqual(self.shramba.get("pripeti"), [])
        self.p.pripni("b.desktop", False)
        self.assertEqual(self.pripeti(), [], "preneseni se ne sme vrniti")


class Predpomnilnik(Osnova):
    def test_vnos_se_prebere_enkrat_in_znova_po_spremembi(self):
        with mock.patch.object(os_programi, "preberi_vnos", wraps=os_programi.preberi_vnos) as beri:
            self.p.seznam()
            self.p.seznam()
            self.assertEqual(beri.call_count, 2)
            _vnos(self.vnosi, "a.desktop", "Alfa nova")        # urejen na mestu: mtime mape se ne spremeni
            self.assertIn("Alfa nova", [x["ime"] for x in self.p.seznam()])
            self.assertEqual(beri.call_count, 3)


if __name__ == "__main__":
    unittest.main()
