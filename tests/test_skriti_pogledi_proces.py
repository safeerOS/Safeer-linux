"""Sprostitev skritega okna konca spletni proces takoj (WebProcessCache bi ga drzal do 30 min); loceno od
test_skriti_pogledi.py, ker uvozi safeer_os in zato tece samo v poslu z nasim WebKitom."""
import os
import tempfile
import unittest
from unittest import mock

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class SprostitevKoncaProces(unittest.TestCase):
    """Preizkus 14. 12. 2026 (testni PC, 0.4.99): okno Nastavitve se je po 10 min sprostilo, njegov spletni proces (183 MiB)
    pa je ostal - WebProcessCache ga drzi do 30 min. Sprostitev mora proces koncati takoj, pred run_dispose."""

    def _sprosti(self, napaka_konca=False):
        import sys
        from types import SimpleNamespace
        if KOREN not in sys.path:
            sys.path.insert(0, KOREN)
        import safeer_os
        from core import os_stabilnost
        klici = []

        class Pogled:
            def connect(self, signal, fn):
                if signal == "web-process-terminated":
                    self._ob_padcu = fn

            def terminate_web_process(self):
                klici.append("konec")
                if napaka_konca:
                    raise RuntimeError("preizkus")
                # Najslabsi primer: signal pride takoj in kot sesutje (ne TERMINATED_BY_API) - obnova ga vseeno ne nalozi.
                self._ob_padcu(self, "sesutje")
                klici.append("padec")   # obravnavalec je tekel brez izjeme (sicer bi jo sprostitev tiho ujela)

            def reload(self):
                klici.append("reload")

            def stop_loading(self):
                klici.append("stop")

            def run_dispose(self):
                klici.append("dispose")

        class Okno:
            def set_child(self, _o):
                pass

            def destroy(self):
                klici.append("unici")

        WebKit2 = SimpleNamespace()
        GLib = SimpleNamespace(timeout_add=lambda _ms, fn: fn())   # zakasnjena obnova se izvede takoj
        pogled = Pogled()
        os_stabilnost.obnovi_ob_padcu(WebKit2, GLib, pogled, "preizkus-skriti", "nastavitve")
        gost = SimpleNamespace(pogledi=[pogled], _katalog_pogled=None, _prekrivanja={}, _kanali_sporocil=None)
        safeer_os.SafeerOS._sprosti_okno_s_pogledom(gost, Okno(), pogled)
        return klici, pogled, gost

    def test_proces_se_konca_pred_dispose_in_brez_obnove(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"XDG_STATE_HOME": d, "XDG_CACHE_HOME": d}):
            klici, pogled, gost = self._sprosti()
        self.assertEqual(klici.count("konec"), 1, "spletni proces sproscenega okna se konca natanko enkrat")
        self.assertLess(klici.index("konec"), klici.index("dispose"), "po run_dispose pogleda ni vec mogoce klicati")
        self.assertIn("padec", klici, "obnovi_ob_padcu je priklopljen in obravnavalec je tekel")
        self.assertNotIn("reload", klici, "obnova ob padcu sproscenega pogleda ne nalozi znova")
        self.assertEqual(klici[-1], "unici")
        self.assertNotIn(pogled, gost.pogledi)

    def test_napaka_pri_koncu_procesa_ne_ustavi_sprostitve(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"XDG_STATE_HOME": d, "XDG_CACHE_HOME": d}):
            klici, pogled, gost = self._sprosti(napaka_konca=True)
        self.assertEqual(klici.count("konec"), 1, "terminate_web_process je bil klican (in je padel)")
        self.assertIn("dispose", klici, "pogled se sprosti tudi, ce terminate_web_process pade")
        self.assertEqual(klici[-1], "unici", "okno se unici tudi ob napaki")
        self.assertNotIn(pogled, gost.pogledi)

if __name__ == "__main__":
    unittest.main()
