"""Plosca Datoteke (pregled 10. 12.): napake mape, rez pri 5000, skrite, razvrscanje, filter, iskanje, drobtinice, tipke."""
import os
import unittest
from unittest import mock

from core import os_datoteke

import test_qml_dodatki as qd


class Pogled(qd.Osnova):
    def _odpri(self, pot, n):
        self._js('datoteke.odpriLokalno("%s")' % pot)
        self.assertTrue(self._pocakaj(lambda: self._js("datoteke.nalaga") is False and self._js("datoteke.prikazani.length") == n))

    def _imena(self):
        return [e["ime"] for e in self._js("datoteke.prikazani")]

    def test_manjkajoca_mapa_ni_prazna(self):
        self._namizje()
        self._odpri(self.DOM + "/ni-je", 0)
        self.assertEqual(self._js("datoteke.stanje"), "ni_mape")
        self.assertEqual(self._js("datoteke.prazno()"), "Mape ni več.")

    def test_rez_in_stevilo(self):
        with mock.patch.object(os_datoteke, "NAJVEC_V_MAPI", 3):
            self._namizje()
            self._odpri(self.dok, 3)
        self.assertEqual(self._obj("stanjeSeznama").property("text"), "3 elementi · prikazanih 3 od 4")

    def test_razvrscanje_filter_skrite_iskanje_tipke(self):
        with open(os.path.join(self.dok, ".skrita"), "w") as f:
            f.write("x")
        self.odgovori["isciDatoteke"] = [{"ime": "daljna.txt", "pot": self.DOM + "/daljna.txt", "mapa": False, "vrsta": "dokument"}]
        self._namizje()
        self._odpri_dokumente()
        self._js('datoteke.razvrstiPo("ime")')
        self._js('datoteke.razvrstiPo("ime")')
        self.assertEqual(self._imena(), ["Projekti", "pesem.mp3", "jezero.png", "beri.txt"])
        self._js('datoteke.razvrstiPo("ime")')
        self._js('datoteke.razvrstiPo("velikost")')
        self.assertEqual(self._imena(), ["Projekti", "beri.txt", "pesem.mp3", "jezero.png"])
        self._js('datoteke.razvrsti = ""')
        self._js('datoteke.filterVrsta = "slika"')
        self.assertEqual(self._imena(), ["jezero.png"])
        self._js('datoteke.filterVrsta = ""')
        self._js('datoteke.filter = "mp3 pes"')
        self.assertEqual(self._imena(), ["pesem.mp3"])
        self._js('datoteke.filter = ""')
        self._js('datoteke.skociNa("j")')
        self.assertEqual(self._js("datoteke.izbraniVnosi()")[0]["ime"], "jezero.png")
        self._js('datoteke.skrite = true; datoteke.nalozi(false)')
        self.assertTrue(self._pocakaj(lambda: ".skrita" in self._imena()))
        self.assertEqual(self._js("datoteke.drobtinice(datoteke.vir.pot)[1].pot"), self.dok if self._js("koren.dom") == self.DOM
                         else "/" + self.dok.split("/")[1])
        self._js("datoteke.vnesiPot()")
        self.assertEqual(self._obj("vnosPoti").property("text"), self.dok)
        self._js('datoteke.odpri({ vrsta: "iskanje", pot: "@iskanje", niz: "daljna" })')
        self.assertTrue(self._klicano("isciDatoteke", ["daljna", 200]))
        self.assertTrue(self._pocakaj(lambda: self._imena() == ["daljna.txt"]))


class Rok(unittest.TestCase):
    def test_omrezna_mapa_ima_rok(self):
        import time
        with mock.patch.object(os_datoteke, "ROK_OMREZNE_MAPE_S", 0.05), \
                mock.patch.object(os_datoteke, "_preglej", lambda *a: time.sleep(1)):
            self.assertEqual(os_datoteke.preglej("/run/user/1/gvfs/smb")["napaka"], "ne_odziva")




if __name__ == "__main__":
    unittest.main()
