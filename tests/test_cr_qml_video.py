"""Okno QML namizja: izbira naprave med filmom poslje sliko, ne samo zvoka (pregled 20. 12. 2026).

Preizkus izvorne kode: Qt preizkusi tecejo samo v CI. Vedenje iste logike (izhod.js + gostitelj z video())
pokriva tests/test_cr_kos03.py za delovno povrsino."""
import re
import unittest
from pathlib import Path

KOREN = Path(__file__).resolve().parent.parent
VRSTE = r"/^(video|tv|film|serija|filmi|serije|dvd)$/"


class GostiteljIzhodaQml(unittest.TestCase):
    def setUp(self):
        qml = (KOREN / "assets/os/qml/Namizje.qml").read_text(encoding="utf-8")
        zacetek = qml.index("function gost() {")
        self.gost = qml[zacetek:qml.index("function narisi()", zacetek)]

    def test_gostitelj_pove_ali_se_predvaja_video(self):
        self.assertIn("video: function ()", self.gost)
        self.assertIn("koren.medij", self.gost)
        self.assertIn('p.stanje !== "ustavljeno"', self.gost)
        self.assertIn(VRSTE, self.gost)

    def test_ista_pravila_kot_safeer_os_in_delovna_povrsina(self):
        for ime in ("assets/os/os.js", "assets/os/delovna.js"):
            self.assertIn(VRSTE, (KOREN / ime).read_text(encoding="utf-8"), ime)
        self.assertIn("o.video && o.video()", (KOREN / "assets/os/izhod.js").read_text(encoding="utf-8"))

    def test_obvestilo_ima_besedilo_v_slovarju_namizja(self):
        self.assertIn('k === "filmNaNapravo" ? "predvajaNa" : k', self.gost)
        slovar = (KOREN / "assets/os/besedila-namizja.js").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"^\s*predvajaNa:", slovar, re.M)), 6)

    def test_stanje_predvajalnika_ima_vrsto(self):
        vir = "".join(p.read_text(encoding="utf-8") for p in sorted((KOREN / "core").glob("os_predvajalnik*.py")))
        self.assertIn('"vrsta": self.trenutna.vrsta', vir)


class PlosekNaDrsnikuBrezKoraka(unittest.TestCase):
    def test_izjema_stepup_ne_ustavi_ploska(self):
        kavc = (KOREN / "assets/os/kavc.js").read_text(encoding="utf-8")
        f = kavc[kavc.index("function smerPloska"):]
        self.assertRegex(f[:900], r"try \{[^}]*el\.stepUp\(\)[^}]*\} catch \(e\) \{ premakni\(smer\); return; \}")


class ImenaDatotekKotGoloBesedilo(unittest.TestCase):
    def test_lastnosti_ne_razlagajo_oznak_v_imenu(self):
        """Ime datoteke »<b>a« ali pot z oznakami se izpise dobesedno (Text sicer sam zazna oblikovanje)."""
        qml = (KOREN / "assets/os/qml/Lastnosti.qml").read_text(encoding="utf-8")
        self.assertIn('text: okno.l.ime || ""; textFormat: Text.PlainText', qml)
        self.assertIn("text: modelData; textFormat: Text.PlainText", qml)


if __name__ == "__main__":
    unittest.main()
