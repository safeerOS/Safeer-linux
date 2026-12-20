"""Najdbe pregleda CodeRabbit nad celotno kodo (20. 12. 2026), vsaka s preizkusom, ki brez popravka pade."""
import json
import re
import threading
import unittest
from pathlib import Path
from unittest import mock

KOREN = Path(__file__).resolve().parent.parent


class VmesnikNaprave(unittest.TestCase):
    def test_vsaka_obdelana_metoda_je_v_vmesniku_dbus(self):
        """Teamwork in TeamworkStanje sta bili obdelani, v XML pa ne: locen Control je klic zavrnil (UnknownMethod),
        Safeer OS je to bral kot »stari_control« in »Nadaljuj tukaj« je tiho ostal brez Teamworka."""
        vir = (KOREN / "safeer_control.py").read_text(encoding="utf-8")
        xml = vir[vir.index('VMESNIK_NAPRAVE = """'):vir.index("def _izvozi_naprave")]
        v_xml = set(re.findall(r'<method name="(\w+)"', xml))
        telo = vir[vir.index("def _naprave_metoda"):]
        telo = telo[:telo.index("\n    def ", 10)]
        obdelane = set(re.findall(r'metoda == "(\w+)"', telo))
        self.assertGreater(len(obdelane), 20)
        self.assertEqual(sorted(obdelane - v_xml), [])
        # Stevilo vhodnih argumentov se ujema s klicem v Safeer OS (podpis sestavi iz stevila argumentov).
        self.assertEqual(len(re.findall(r'direction="in"', re.search(r'<method name="Teamwork">.*?</method>', xml).group(0))), 1)
        self.assertNotIn('direction="in"', re.search(r'<method name="TeamworkStanje">.*?</method>', xml).group(0))


class PonudbaTretjeNaprave(unittest.TestCase):
    def test_iskanje_datoteke_ne_caka_na_glavni_niti(self):
        """files.list tretje naprave caka do 15 s (prek D-Bus do 60 s): prej na glavni niti, namizje je ta cas stalo."""
        import safeer_os as so
        spusti, klici, predvajano, na_glavni = threading.Event(), [], [], []

        def control(metoda, *a):
            klici.append((metoda, threading.current_thread() is threading.main_thread()))
            spusti.wait(10)
            return {"ok": True, "server": {"host": "x"}, "kljuc": "k2"}

        class Lazni:
            okno = object()
            okno_predvajalnik = None
            _medijski_klicatelj = 1

            def _predvajaj_z_naprave(self, streznik, kljuc, vnosi, i, **k):
                predvajano.append((streznik, kljuc, vnosi[0]["id"], k))
                return True

        ponudba = json.dumps({"item": {"id": "mapa/film.mkv", "naslov": "Film", "video": True}, "server_device": "n-tel",
                              "position_ms": 7000, "od": "n-tv", "kljuc": "k1"})
        with mock.patch.object(so, "_control_naprave", side_effect=control), \
                mock.patch.object(so.GLib, "idle_add", side_effect=lambda f, *a: na_glavni.append(f)):
            self.assertTrue(so.SafeerOS._predvajaj_ponudbo(Lazni(), ponudba))      # vrne se, se preden naprava odgovori
            self.assertEqual(predvajano, [])
            spusti.set()
            for nit in threading.enumerate():
                if nit.name == "safeer-ponudba-datoteke":
                    nit.join(10)
        self.assertEqual(klici, [("Datoteke", False)])
        self.assertEqual(len(na_glavni), 1)
        self.assertFalse(na_glavni[0]())                                          # idle_add: enkrat
        self.assertEqual(predvajano[0][:3], ({"host": "x"}, "k2", "mapa/film.mkv"))
        self.assertEqual(predvajano[0][3]["zacetek"], 7)

    def test_brez_streznika_ostane_spletni_tok(self):
        """Iskanje ne uspe (naprava ne odgovori ali klic vrze): kot prej se predvaja spletni naslov ponudbe."""
        import safeer_os as so
        for odgovor in ({"ok": False, "koda": "cas"}, RuntimeError("vodilo")):
            with self.subTest(str(odgovor)):
                neposredno, na_glavni = [], []

                class Lazni:
                    okno = object()
                    okno_predvajalnik = None
                    _medijski_klicatelj = 1

                    def _predvajaj_neposredno(self, naslov, **k):
                        neposredno.append((naslov, k["vrsta"], k["zacetek"]))
                        return True

                ponudba = {"item": {"id": "a/b.mp3", "naslov": "Radio", "zvok": "https://primer.example/tok", "radio": True},
                           "server_device": "n-tel", "position_ms": 3000}
                with mock.patch.object(so, "_control_naprave", side_effect=[odgovor]), \
                        mock.patch.object(so.GLib, "idle_add", side_effect=lambda f, *a: na_glavni.append(f)):
                    self.assertTrue(so.SafeerOS._predvajaj_ponudbo(Lazni(), ponudba))
                    for nit in threading.enumerate():
                        if nit.name == "safeer-ponudba-datoteke":
                            nit.join(10)
                self.assertEqual(len(na_glavni), 1)
                self.assertFalse(na_glavni[0]())
                self.assertEqual(neposredno, [("https://primer.example/tok", "radio", 3)])


class LinkVmesnik(unittest.TestCase):
    def setUp(self):
        self.js = (KOREN / "assets/link/link.js").read_text(encoding="utf-8")
        self.html = (KOREN / "assets/link/index.html").read_text(encoding="utf-8")

    def test_tipke_predvajalnika_ne_zajamejo_vzdrzevanja_daljinca(self):
        """».tipke button« je zajel tudi gumbe daljinca (restart, clear_cache): sli so se prejsnjemu prejemniku predvajanja."""
        self.assertIn('document.querySelectorAll("#predvajalnik .tipke button")', self.js)
        self.assertNotIn('document.querySelectorAll(".tipke button")', self.js)
        predvajalnik = self.html[self.html.index('id="predvajalnik"'):self.html.index('id="daljinecVecPanel"')]
        self.assertIn('data-ukaz="pause"', predvajalnik)
        self.assertNotIn('data-ukaz="restart"', predvajalnik)
        self.assertIn('data-ukaz="restart"', self.html)

    def test_po_posiljanju_se_pobrise_samo_poslani_osnutek(self):
        veja = self.js[self.js.index('p.stanje === "poslano"'):]
        veja = veja[:veja.index('p.stanje === "napaka"')]
        self.assertIn("v.value === poslanoBesedilo", veja)
        self.assertNotIn('if (v) v.value = "";', veja)
        self.assertRegex(self.js, r"poslanoBesedilo = v \? v\.value : vsebina;\s+most\.posljiBesedilo")

    def test_dostopnost_vrstic_in_odgovora(self):
        self.assertIn('li.setAttribute("role", "button")', self.js)
        self.assertIn('id="daljinecOdgovor" role="status"', self.html)

    def test_pozen_posnetek_ne_odpre_skrite_plosce(self):
        d = (KOREN / "assets/link/daljinec.js").read_text(encoding="utf-8")
        posnetek = d[d.index("function posnetek()"):d.index("function pokaziPosnetek")]
        self.assertIn("if (zahteva !== stanje.posnetekZahteva) return;", posnetek)
        skrij = d[d.index("function preklopiPosnetek"):d.index("function pripni")]
        self.assertIn("stanje.posnetekZahteva = (stanje.posnetekZahteva || 0) + 1;", skrij)


class PotekGradnje(unittest.TestCase):
    def setUp(self):
        import yaml
        self.besedilo = (KOREN / ".github/workflows/linux-packages.yml").read_text(encoding="utf-8")
        self.posli = yaml.safe_load(self.besedilo)["jobs"]

    def test_koraki_v_vsebniku_brez_basha_nimajo_zavitih_oklepajev(self):
        """V vsebniku koraki tecejo s sh (dash): »lib{icu,jxl}*« se ne razsiri, zanka preverb RUNPATH je bila prazna."""
        for ime, posel in self.posli.items():
            if "container" not in posel:
                continue
            for korak in posel.get("steps", []):
                if "run" not in korak or "bash" in str(korak.get("shell", "")):
                    continue
                for vrstica in korak["run"].splitlines():
                    if vrstica.lstrip().startswith("#"):
                        continue
                    brez_izrazov = re.sub(r"\$\{\{.*?\}\}|\$\{[^}]*\}", "", vrstica)
                    self.assertNotRegex(brez_izrazov, r"\{[^{}\s]*,[^{}\s]*\}", "%s / %s" % (ime, korak.get("name")))

    def test_safeer_player_je_v_izdaji(self):
        """Lastnik 20. 12. 2026: paket se je gradil in preizkusal, v izdajo pa ni prisel."""
        from tools import ci_izdaja
        self.assertIn("safeer-player", ci_izdaja.ARTEFAKTI)
        for ime in ("paketi-izdaje", "release", "beta-izdaja"):
            prenosi = [k["with"]["name"] for k in self.posli[ime]["steps"] if "download-artifact" in str(k.get("uses", ""))]
            self.assertIn("safeer-player", prenosi, ime)
            ukazi = "\n".join(str(k.get("run", "")) for k in self.posli[ime]["steps"])
            self.assertIn("artifacts/safeer-player/safeer-player_*_amd64.deb", ukazi, ime)


if __name__ == "__main__":
    unittest.main()
