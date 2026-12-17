"""Splosen sloj glasovnega vnosa (lastnik 17. 12. 2026: mikrofon v naslovni vrstici brskalnika Safeer OS; isti sloj je
podlaga za ukaze Lini prek glasu). Izidi so enaki kot na Androidu (GlasPravila, veja glas-povratna-1712): besedilo,
preklic (tiho), ni_razumel, omrezje, mikrofon, napaka - nikoli tisina. Kaj besedilo pomeni (naslov, iskanje, ukaz),
odloci klicatelj."""
import unittest

from core import glas_vnos as gv


class Izidi(unittest.TestCase):
    def test_besedilo(self):
        self.assertEqual(gv.izid("besedilo", {"besedilo": "  vreme ljubljana "}),
                         {"izid": "besedilo", "besedilo": "vreme ljubljana"})

    def test_prazno_besedilo_in_tisina_ni_razumel(self):
        self.assertEqual(gv.izid("besedilo", {"besedilo": "   "})["izid"], "ni_razumel")
        self.assertEqual(gv.izid("besedilo", {})["izid"], "ni_razumel")
        self.assertEqual(gv.izid("tisina", {})["izid"], "ni_razumel")

    def test_preklic(self):
        self.assertEqual(gv.izid("preklicano", {})["izid"], "preklic")
        self.assertEqual(gv.izid("napaka", {"razlog": "preklicano"})["izid"], "preklic")

    def test_napake(self):
        self.assertEqual(gv.izid("napaka", {"razlog": "mikrofon"})["izid"], "mikrofon")
        self.assertEqual(gv.izid("napaka", {"razlog": "prenos"})["izid"], "omrezje")
        self.assertEqual(gv.izid("napaka", {"razlog": "prepoznava"})["izid"], "napaka")
        self.assertEqual(gv.izid("napaka", {})["izid"], "napaka")
        self.assertEqual(gv.izid("nekaj_novega", {})["izid"], "napaka", "neznan dogodek ni tisina")

    def test_vmesni_dogodki_niso_izid(self):
        for v in ("poslusam", "prepoznavam", "raven", "delno", "namescam", "namesceno"):
            self.assertIsNone(gv.izid(v, {}), v)

    def test_sporocilo_za_vsak_izid_razen_preklica_in_besedila(self):
        self.assertIsNone(gv.sporocilo("besedilo"))
        self.assertIsNone(gv.sporocilo("preklic"))
        for i in ("ni_razumel", "omrezje", "mikrofon", "napaka"):
            self.assertTrue(gv.sporocilo(i), i)


class _Govor:
    def __init__(self, stanje):
        self._stanje, self.klici = stanje, []

    def stanje(self):
        return dict(self._stanje)

    def poslusaj(self, jezik, dogodek):
        self.klici.append(("poslusaj", jezik))
        self.dogodek = dogodek
        return True

    def ustavi(self):
        self.klici.append(("ustavi",))

    def preklici(self):
        self.klici.append(("preklici",))

    def namesti(self, dogodek):
        self.klici.append(("namesti",))
        self.dogodek = dogodek
        return True


class Seja(unittest.TestCase):
    def _glas(self, stanje):
        self.izidi, self.stanja = [], []
        self.govor = _Govor(stanje)
        return gv.GlasVnos(self.govor, lambda: "sl", self.izidi.append, self.stanja.append)

    def test_poslusa_in_vrne_besedilo_enkrat(self):
        g = self._glas({"podprto": True, "namesceno": True})
        self.assertEqual(g.zacni(), "poslusam")
        self.govor.dogodek("poslusam", {})
        self.govor.dogodek("delno", {"besedilo": "vre"})
        self.govor.dogodek("besedilo", {"besedilo": "vreme"})
        self.assertEqual(self.izidi, [{"izid": "besedilo", "besedilo": "vreme"}])
        self.assertIn(("poslusaj", "sl"), self.govor.klici)
        self.assertEqual(self.stanja[0], "poslusam")
        self.assertEqual(self.stanja[-1], "")

    def test_nit_govora_konca_pred_vrnitvijo_klica(self):
        g = self._glas({"podprto": True, "namesceno": True})
        self.govor.poslusaj = lambda _j, dogodek: dogodek("napaka", {"razlog": "mikrofon"}) or True
        g.zacni()
        self.assertEqual((g.stanje, self.stanja[-1]), ("", ""))      # mikrofon ne obvisi na »Poslusam ...«
        self.assertEqual([i["izid"] for i in self.izidi], ["mikrofon"])

    def test_zavrnjen_zagon_vrne_stanje(self):
        g = self._glas({"podprto": True, "namesceno": True})
        self.govor.poslusaj = lambda _j, _d: False
        self.assertEqual(g.zacni(), "napaka")
        self.assertEqual(g.stanje, "")

    def test_drugi_klik_ustavi(self):
        g = self._glas({"podprto": True, "namesceno": True})
        g.zacni()
        self.govor.dogodek("poslusam", {})
        self.assertEqual(g.zacni(), "ustavljam")
        self.assertIn(("ustavi",), self.govor.klici)

    def test_ni_podprto(self):
        g = self._glas({"podprto": False})
        self.assertEqual(g.zacni(), "ni_podprto")
        self.assertEqual(self.izidi, [{"izid": "napaka", "besedilo": ""}])

    def test_ni_namesceno_ne_prenasa_brez_potrditve(self):
        g = self._glas({"podprto": True, "namesceno": False, "prenos": 190_000_000})
        self.assertEqual(g.zacni(), "potrebna_namestitev")
        self.assertEqual(g.velikost_prenosa(), 190_000_000)
        self.assertNotIn(("namesti",), self.govor.klici)

    def test_namestitev_po_potrditvi_nato_poslusa(self):
        g = self._glas({"podprto": True, "namesceno": False, "prenos": 1})
        self.assertEqual(g.namesti(), "namescam")
        self.govor.dogodek("namescam", {"odstotek": 50})
        self.govor._stanje["namesceno"] = True
        self.govor.dogodek("namesceno", {})
        self.assertIn(("poslusaj", "sl"), self.govor.klici)

    def test_prenos_drugje_med_vprasanjem_ne_zatakne(self):
        g = self._glas({"podprto": True, "namesceno": False, "namescam": True})
        self.assertEqual(g.namesti(), "namescam_drugje")
        self.assertEqual(g.stanje, "")

    def test_nit_prenosa_konca_pred_vrnitvijo_klica(self):
        g = self._glas({"podprto": True, "namesceno": False, "prenos": 1})
        self.govor.namesti = lambda dogodek: dogodek("napaka", {"razlog": "prenos"}) or True
        g.namesti()
        self.assertEqual(g.stanje, "")

    def test_skrit_gumb_ustavi_in_po_prenosu_ne_poslusa(self):
        g = self._glas({"podprto": True, "namesceno": False, "prenos": 1})
        g.namesti()
        g.skrij()
        self.govor._stanje["namesceno"] = True
        self.govor.dogodek("namesceno", {})
        self.assertNotIn(("poslusaj", "sl"), self.govor.klici)
        self.assertEqual(g.stanje, "")
        g.zacni()
        g.skrij()
        self.assertIn(("preklici",), self.govor.klici)

    def test_prenos_ze_tece_drugje(self):
        g = self._glas({"podprto": True, "namesceno": False, "namescam": True})
        self.assertEqual(g.zacni(), "namescam_drugje")
        self.assertNotIn(("namesti",), self.govor.klici)

    def test_preklici(self):
        g = self._glas({"podprto": True, "namesceno": True})
        g.zacni()
        g.preklici()
        self.govor.dogodek("preklicano", {})
        self.assertIn(("preklici",), self.govor.klici)
        self.assertEqual(self.izidi, [{"izid": "preklic", "besedilo": ""}])

    def test_neuspel_prenos_je_omrezje(self):
        g = self._glas({"podprto": True, "namesceno": False, "prenos": 1})
        g.namesti()
        self.govor.dogodek("napaka", {"razlog": "prenos"})
        self.assertEqual(self.izidi, [{"izid": "omrezje", "besedilo": ""}])


if __name__ == "__main__":
    unittest.main()
