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


if __name__ == "__main__":
    unittest.main()
