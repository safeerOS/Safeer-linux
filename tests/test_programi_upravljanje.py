"""Upravljanje s programi: ena resnica za priljubljene/pripete in predpomnilnik seznama .desktop (pregled 10. 12. 2026)."""
import json
import os
import shutil
import subprocess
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


class BrezDiska(Osnova):
    def test_seznam_ne_preverja_priljubljenih_datotek(self):
        """Priljubljena datoteka je lahko na odklopljenem omreznem disku: seznam programov je ne sme cakati."""
        self.pril.preklopi("program", "ta:a.desktop", True)
        with mock.patch.object(self.pril, "stanje", side_effect=AssertionError("stanje() bere datoteke")):
            self.assertEqual(self.pripeti(), ["a.desktop"])


class Predpomnilnik(Osnova):
    def test_vnos_se_prebere_enkrat_in_znova_po_spremembi(self):
        with mock.patch.object(os_programi, "preberi_vnos", wraps=os_programi.preberi_vnos) as beri:
            self.p.seznam()
            self.p.seznam()
            self.assertEqual(beri.call_count, 2)
            _vnos(self.vnosi, "a.desktop", "Alfa nova")        # urejen na mestu: mtime mape se ne spremeni
            self.assertIn("Alfa nova", [x["ime"] for x in self.p.seznam()])
            self.assertEqual(beri.call_count, 3)


class OknaNaWaylandu(unittest.TestCase):
    """Wayland seznama oken ne da: stran to pove, namesto da blok tiho izgine."""

    @unittest.skipUnless(shutil.which("node"), "node ni namescen")
    def test_blok_oken_pove_da_ni_na_voljo(self):
        js = os.path.join(os.path.dirname(__file__), "..", "assets", "os", "os.js")
        with open(js, encoding="utf-8") as f:
            izvor = f.read()
        funkcija = izvor[izvor.index("function narisiOkna(okna)"):izvor.index("// ------------------------------------------------------------------ datoteke")]
        preizkus = """
        var S = {zacetek: {wayland: WAYLAND}}, el = function (z, r, v) { return {razred: r, textContent: v, appendChild: function () {}}; };
        var blok = {hidden: true}, vrsta = {otroci: [], set innerHTML(v) { this.otroci = []; }, appendChild: function (x) { this.otroci.push(x); }};
        var $ = function (id) { return id === "blokOkna" ? blok : vrsta; }, t = function (k) { return k; }, ubezi = String;
        %s
        narisiOkna([]);
        console.log(JSON.stringify([blok.hidden, vrsta.otroci.map(function (x) { return x.textContent; })]));
        """ % funkcija
        for wayland, cakano in (("true", [False, ["oknaWayland"]]), ("false", [True, []])):
            izid = subprocess.run(["node", "-e", preizkus.replace("WAYLAND", wayland)], capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(izid.stdout), cakano)


if __name__ == "__main__":
    unittest.main()
