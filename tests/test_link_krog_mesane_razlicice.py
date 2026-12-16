"""Umik in ponovna seznanitev med novo in staro logiko kroga (stari TV, telefon, Linux pred to spremembo)."""
import importlib.util
import subprocess
import sys
import time
import unittest

from core import link_krog
from tests import test_link_krog_umik_matrika as tm


def _stari_krog():
    """link_krog iz origin/main kot locen modul (logika naprav, ki se niso posodobljene)."""
    izvor = subprocess.run(["git", "show", "origin/main:core/link_krog.py"], capture_output=True, text=True,
                           check=True).stdout
    spec = importlib.util.spec_from_loader("link_krog_stari", loader=None)
    modul = importlib.util.module_from_spec(spec)
    sys.modules["link_krog_stari"] = modul
    exec(compile(izvor, "link_krog_stari", "exec"), modul.__dict__)
    return modul


class MesaneRazlicice(unittest.TestCase):
    _vnos = tm.Matrika._vnos

    @classmethod
    def setUpClass(cls):
        import tempfile
        cls.mapa = tempfile.mkdtemp(prefix="safeer-mesane-")
        cls.o, cls.b = tm._Kljuc(cls.mapa), tm._Kljuc(cls.mapa)

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.mapa, ignore_errors=True)

    def _par(self, zdaj, dodano):
        stari = _stari_krog()
        nov, star = link_krog.Krog(), stari.Krog()
        jaz = link_krog.id_iz_kljuca(link_krog.javni_kljuc_b64())
        for k in (nov, star):
            k.dodaj(jaz, link_krog.javni_kljuc_b64(), "Jaz", "linux", jaz, dodano=zdaj - 1000)
            k.dodaj(self.o.id, self.o.javni, "O", "tv", jaz, dodano=zdaj - 900)
            k.zdruzi({"clani": {self.b.id: self._vnos(dodano, "brez")}})
        return nov, star, jaz

    def test_umik_med_razlicicama(self):
        zdaj = time.time()
        # Ura naprave prehiteva (ura, ki prehiteva), ali vpis dalec v prihodnosti.
        for dodano in (zdaj - 100, zdaj + 3600, zdaj + 9 * 365 * 86400, link_krog.NAJVEC_CAS / 2 - 0.002):
            for smer in ("nov->star", "star->nov"):
                with self.subTest(dodano=dodano, smer=smer):
                    nov, star, jaz = self._par(zdaj, dodano)
                    izvor, cilj = (nov, star) if smer == "nov->star" else (star, nov)
                    izvor.umakni(self.b.id, jaz)
                    cilj.zdruzi(izvor.json())
                    self.assertFalse(izvor.je_clan(self.b.id))
                    self.assertFalse(cilj.je_clan(self.b.id))
                    # Ponovna seznanitev na izvoru velja tudi na cilju.
                    umaknjen = izvor.umaknjen_ob(self.b.id)
                    izvor.dodaj(self.b.id, self.b.javni, "B", "tv", jaz, dodano=max(time.time(), umaknjen + 0.001))
                    cilj.zdruzi(izvor.json())
                    self.assertTrue(izvor.je_clan(self.b.id))
                    self.assertTrue(cilj.je_clan(self.b.id))


if __name__ == "__main__":
    unittest.main()
