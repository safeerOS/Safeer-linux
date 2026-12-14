"""Skrita okna razdelkov se po mirovanju sprostijo (spletni proces vrne pomnilnik); 12. 12. 2026: 4 spletni procesi po 8 dneh."""
import os
import unittest

from core.skriti_pogledi import SkritiPogledi

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Ura:
    t = 1000.0

    def __call__(self):
        return self.t


class SkritiPogledi_(unittest.TestCase):
    def setUp(self):
        self.ura = Ura()
        self.s = SkritiPogledi(meja_s=600, ura=self.ura)

    def test_pred_mejo_ni_sprostitve_po_meji_je(self):
        self.s.skrij("nastavitve")
        self.ura.t += 599
        self.assertEqual(self.s.za_sprostitev(), [])
        self.ura.t += 1
        self.assertEqual(self.s.za_sprostitev(), ["nastavitve"])

    def test_ponoven_prikaz_ponastavi_cas(self):
        self.s.skrij("nastavitve")
        self.ura.t += 700
        self.s.pokazi("nastavitve")
        self.assertEqual(self.s.za_sprostitev(), [])

    def test_vsa_imena_se_sprostijo_zadrzi_odloca_gostitelj(self):
        for ime in ("sporocila", "zapiski", "nastavitve", "predvajalnik"):
            self.s.skrij(ime)
        self.ura.t += 10_000
        self.assertEqual(sorted(self.s.za_sprostitev()), ["nastavitve", "predvajalnik", "sporocila", "zapiski"])
        self.assertEqual(sorted(self.s.za_sprostitev(lambda ime: ime == "predvajalnik")),
                         ["nastavitve", "sporocila", "zapiski"])

    def test_zadrzi_pogoj_prepreci_sprostitev(self):
        self.s.skrij("nastavitve")
        self.ura.t += 10_000
        self.assertEqual(self.s.za_sprostitev(zadrzi=lambda ime: True), [])

    def test_zadrzan_par_dobi_nov_cas_skritja(self):
        self.s.skrij("predvajalnik")
        self.ura.t += 10_000
        self.assertEqual(self.s.za_sprostitev(lambda ime: True), [])      # igra: cas se osvezi
        self.ura.t += 599
        self.assertEqual(self.s.za_sprostitev(), [])                       # igranje je koncano, mirovanje se steje od zdaj
        self.ura.t += 1
        self.assertEqual(self.s.za_sprostitev(), ["predvajalnik"])

    def test_zadrzan_pred_mejo_in_konec_igranja_pred_iztekom(self):
        self.s.skrij("predvajalnik")
        for _ in range(9):                         # igra 9 min, cas se osvezuje ze pred mejo
            self.ura.t += 60
            self.assertEqual(self.s.za_sprostitev(lambda ime: True), [])
        self.ura.t += 60
        self.assertEqual(self.s.za_sprostitev(), [])        # 600 s od skritja: brez osvezitve pred mejo bi se ze sprostil
        self.ura.t += 539
        self.assertEqual(self.s.za_sprostitev(), [])
        self.ura.t += 1
        self.assertEqual(self.s.za_sprostitev(), ["predvajalnik"])

    def test_pozabi_odstrani_par(self):
        self.s.skrij("nastavitve")
        self.ura.t += 10_000
        self.s.pozabi("nastavitve")
        self.assertEqual(self.s.za_sprostitev(), [])


class _Gradnik:
    def __init__(self, ime):
        self.ime, self.stars = ime, None


class _Sklad:
    """Lazni Gtk.Stack: samo otroci, kot jih bere KanaliSporocil.odpni."""
    def __init__(self, *otroci):
        self.otroci = list(otroci)
        for o in self.otroci:
            o.stars = self

    def get_first_child(self):
        return self.otroci[0] if self.otroci else None

    def remove(self, o):
        self.otroci.remove(o)
        o.stars = None


def _naslednji(o):
    st = o.stars
    if st is None:
        return None
    i = st.otroci.index(o)
    return st.otroci[i + 1] if i + 1 < len(st.otroci) else None


class OdpniKanale(unittest.TestCase):
    def test_odpni_odpne_vse_kanale_in_pozabi_plast(self):
        from core.os_kanali_sporocil import KanaliSporocil
        a, b = _Gradnik("a"), _Gradnik("b")
        sklad = _Sklad(a, b)
        a.get_next_sibling = lambda a=a: _naslednji(a)
        b.get_next_sibling = lambda b=b: _naslednji(b)
        pogled = object()
        k = KanaliSporocil.__new__(KanaliSporocil)
        k.plasti = {id(pogled): {"sklad": sklad, "pogled": pogled, "kanal": "a"}}
        k.odpni(pogled)
        self.assertIsNone(a.stars)
        self.assertIsNone(b.stars)
        self.assertEqual(k.plasti, {})
        k.odpni(pogled)       # ponovni klic ne pade

    def test_odpni_neznan_pogled_ni_napaka(self):
        from core.os_kanali_sporocil import KanaliSporocil
        k = KanaliSporocil.__new__(KanaliSporocil)
        k.plasti = {}
        k.odpni(object())


def telo_sprostitve(py):
    return py.split("def _sprosti_okno_s_pogledom(self")[1].split("\n    def ")[0]


class Vezava(unittest.TestCase):
    def test_safeer_os_skrije_sprosti_in_pokaze(self):
        with open(os.path.join(KOREN, "safeer_os.py"), encoding="utf-8") as f:
            py = f.read()
        self.assertIn("self._skriti.skrij(i)", py, "zaprtje okna razdelka zabelezi cas skritja")
        self.assertIn("self._skriti.pokazi(ime)", py, "ponovno odprtje ponastavi cas")
        self.assertIn("def _sprosti_skrite(self)", py)
        telo = py.split("def _sprosti_skrite(self)")[1].split("\n    def ")[0]
        ime_telo = py.split("def _sprosti_skrito_ime(self")[1].split("\n    def ")[0]
        self.assertIn("_unici_pogled(pogled)", telo_sprostitve(py), "pogled se sprosti z run_dispose")
        self.assertIn("self._sprosti_okno_s_pogledom(okno, pogled)", ime_telo)
        self.assertIn("self.okna_razdelkov.pop(ime", ime_telo, "par izgine iz slovarja, naslednje odprtje ga ustvari znova")
        self.assertIn("GLib.timeout_add_seconds(60, self._sprosti_skrite)", py)
        self.assertEqual(py.count('self._skriti.skrij("predvajalnik")'), 1,
                         "samo pot delovne povrsine; samostojni Player s Spletom ne sme izgubiti zadnjega okna")
        self.assertIn('self._skriti.pokazi("predvajalnik")', py)
        self.assertIn("kanali.odpni(pogled)", telo_sprostitve(py), "kanali Sporocil se odpnejo, ne unicijo")
        self.assertIn("self.pogledi[:] = [p for p in self.pogledi if p is not pogled]", telo_sprostitve(py),
                      "sprosceni pogled ne sme ostati v seznamu pogledov (uhajanje, razposiljanje dogodkov uniceni pogled)")
        self.assertIn("new Event('pagehide')", py, "Zapiski: stran shrani, preden se sprosti")
        self.assertIn("finally:\n            okno.destroy()", py, "okno se uniči tudi ob napaki pri pogledu")
        self.assertIn("self._shrani_pred_sprostitvijo.discard(i), True)[3]", py,
                      "zaprtje okna razdelka zahteva nov pagehide Zapiskov pred sprostitvijo")
        self.assertIn("imena = self._skriti.za_sprostitev(self._skrit_zadrzan)\n        except Exception", py,
                      "napaka v pogoju zadrzi ne ustavi casovnika")
        self.assertLess(telo_sprostitve(py).index("try:"), telo_sprostitve(py).index("kanali.odpni(pogled)"),
                        "odpenjanje kanalov je v try: okno se unici tudi ob napaki")
        self.assertIn("self._shrani_pred_sprostitvijo.discard(ime)", py.split("def _sprosti_skrito_ime")[1].split("\n    def ")[0],
                      "zastarela zastavica Zapiskov se pocisti")
        self.assertIn("self._sprosti_skrito_ime(ime)", telo, "napaka pri enem imenu ne ustavi casovnika")
        zadrzan = py.split("def _skrit_zadrzan(self")[1].split("\n    def ")[0]
        self.assertIn("_medijska_plast is not None", zadrzan)
        self.assertIn('"predvaja", "premor"', zadrzan, "predvajalnik z igro ali premorom se ne sprosti")


class SprostitevKoncaProces(unittest.TestCase):
    """Preizkus 14. 12. 2026 (testni PC, 0.4.99): okno Nastavitve se je po 10 min sprostilo, njegov spletni proces (183 MiB)
    pa je ostal - WebProcessCache ga drzi do 30 min. Sprostitev mora proces koncati takoj, pred run_dispose."""

    def test_proces_se_konca_pred_dispose_in_brez_obnove(self):
        import sys
        from types import SimpleNamespace
        if KOREN not in sys.path:
            sys.path.insert(0, KOREN)
        import safeer_os
        klici = []

        class Pogled:
            def terminate_web_process(self):
                klici.append(("konec", getattr(self, "_safeer_zaprt", False)))

            def stop_loading(self):
                klici.append(("stop", None))

            def run_dispose(self):
                klici.append(("dispose", None))

        class Okno:
            def set_child(self, _o):
                pass

            def destroy(self):
                klici.append(("unici", None))

        pogled = Pogled()
        gost = SimpleNamespace(pogledi=[pogled], _katalog_pogled=None, _prekrivanja={}, _kanali_sporocil=None)
        safeer_os.SafeerOS._sprosti_okno_s_pogledom(gost, Okno(), pogled)
        imena = [k for k, _ in klici]
        self.assertIn("konec", imena, "spletni proces sproscenega okna se mora koncati (ne cakati v WebProcessCache)")
        self.assertLess(imena.index("konec"), imena.index("dispose"), "po run_dispose pogleda ni vec mogoce klicati")
        self.assertTrue(dict(klici)["konec"], "pogled je oznacen zaprt pred koncem: obnova ob padcu ga ne nalozi znova")
        self.assertEqual(imena[-1], "unici")
        self.assertNotIn(pogled, gost.pogledi)


if __name__ == "__main__":
    unittest.main()
