"""Krajevne datoteke v Medijskem centru: zvrst (A4), koncnice (A5), meja 500 (A2), predpomnilnik oznak (A3)."""
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from core import os_media

KLICI = []
ZVRSTI = {}


class _Oznake(dict):
    pictures = None
    tags = None


def _mutagen(pot, easy=False):
    KLICI.append(pot)
    o = _Oznake()
    z = ZVRSTI.get(os.path.basename(pot))
    if z:
        o["genre"] = [z]
    return o


def _datoteka(koren, ime, cas=None):
    p = Path(koren) / ime
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    if cas:
        os.utime(p, (cas, cas))
    return p


class Krajevne(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.glasba = Path(self.td.name) / "glasba"
        self.glasba.mkdir()
        self.center = os_media.MediaCenter(str(Path(self.td.name) / "nast"), roots=[self.glasba])
        KLICI.clear()
        ZVRSTI.clear()
        p = mock.patch.dict(sys.modules, {"mutagen": types.SimpleNamespace(File=_mutagen)})
        p.start()
        self.addCleanup(p.stop)

    def test_zvrst_se_prebere_in_filter_je_ne_skrije(self):
        _datoteka(self.glasba, "a.mp3")
        _datoteka(self.glasba, "b.mp3")
        ime, oznaka_j, _ = os_media.zakoniti_viri.GLASBENE_ZVRSTI["jazz"]
        ZVRSTI["a.mp3"] = oznaka_j
        vnosi = {v["naslov"]: v for v in self.center._local_items()}
        self.assertEqual(vnosi["a"]["zanri"], oznaka_j)
        self.assertEqual([v["naslov"] for v in self.center.catalog("", "glasba", "jazz", samo_lokalno=True)["vnosi"]], ["a"])
        with mock.patch.object(self.center, "_personal_items", return_value=[]), \
                mock.patch.object(self.center._zakoniti_viri, "get", return_value=[]):
            r = self.center.catalog("", "glasba", "jazz")
        self.assertEqual([v["naslov"] for v in r["vnosi"]], ["a"])

    def test_koncnice_kot_v_datotekah(self):
        for ime in ("v.ogv", "s.avif", "f.mpg"):
            _datoteka(self.glasba, ime)
        self.assertEqual(sorted(v["naslov"] for v in self.center._local_items()), ["f", "s", "v"])

    def test_meja_obdrzi_najnovejse_in_pove(self):
        for i in range(6):
            _datoteka(self.glasba, "s%d.mp3" % i, cas=1_000_000 + i)
        with mock.patch.object(os_media, "MAX_FILES", 4):
            r = self.center.catalog("", "glasba", samo_lokalno=True)
        self.assertEqual(sorted(v["naslov"] for v in r["vnosi"]), ["s2", "s3", "s4", "s5"])
        self.assertEqual(r["krajevno"], {"prikazanih": 4, "vseh": 6})

    def test_odpri_sprejme_vse_prikazane_koncnice(self):
        from core import gostitelj, varuh_procesov
        for ime in ("v.ogv", "s.avif", "p.ts"):
            pot = _datoteka(self.glasba, ime)
            with mock.patch.object(gostitelj, "orodje", return_value="/usr/bin/xdg-open"), \
                    mock.patch.object(varuh_procesov, "zazeni_program", return_value=1), \
                    mock.patch("subprocess.Popen"):
                self.assertTrue(os_media.odpri(str(pot)), ime)

    def test_obvestila_o_meji_ni_pri_radiu_in_tv(self):
        for i in range(6):
            _datoteka(self.glasba, "s%d.mp3" % i)
        with mock.patch.object(os_media, "MAX_FILES", 4), \
                mock.patch.object(self.center, "_personal_items", return_value=[]), \
                mock.patch.object(self.center._zakoniti_viri, "get", return_value=[]):
            for vrsta in ("", "vse", "glasba", "film", "slika"):
                self.assertTrue(self.center.catalog("", vrsta, samo_lokalno=True)["krajevno"], vrsta)
            for vrsta in ("vse", "glasba", "film"):
                self.assertTrue(self.center.catalog("", vrsta)["krajevno"], vrsta)
            for vrsta in ("radio", "tv-v-zivo"):
                self.assertEqual(self.center.catalog("", vrsta)["krajevno"], {}, vrsta)
                self.assertEqual(self.center.catalog("", vrsta, samo_lokalno=True)["krajevno"], {}, vrsta)

    def test_nobena_podmapa_se_ne_izgubi(self):
        for i in range(90):
            _datoteka(self.glasba, "m%02d/s%02d.mp3" % (i, i))
        self.assertEqual(len(self.center._local_items()), 90)

    def test_druga_stran_ima_krajevne(self):
        for i in range(30):
            _datoteka(self.glasba, "s%02d.mp3" % i, cas=1_000_000 + i)
        with mock.patch.object(self.center, "_personal_items", return_value=[]), \
                mock.patch.object(self.center._zakoniti_viri, "get", return_value=[]):
            r = self.center.catalog("", "glasba", page=2)
        self.assertEqual(len(r["vnosi"]), 30 - os_media.NA_STRAN)

    def test_lastni_viri_ne_zamaknejo_strani(self):
        for i in range(30):
            _datoteka(self.glasba, "s%02d.mp3" % i, cas=1_000_000 + i)
        vir = [{"id": "r%d" % i, "naslov": "vir %02d" % i, "vrsta": "glasba", "url": "https://example.test/%d.mp3" % i}
               for i in range(5)]
        with mock.patch.object(self.center, "_personal_items", return_value=[]), \
                mock.patch.object(self.center, "_vnosi_virov", return_value=vir), \
                mock.patch.object(self.center._zakoniti_viri, "get", return_value=[]):
            prva, druga = (self.center.catalog("", "glasba", page=n) for n in (1, 2))
        self.assertEqual((prva["skupaj"], druga["skupaj"], len(druga["vnosi"])), (35, 35, 35 - os_media.NA_STRAN))

    def test_oznake_se_berejo_samo_ob_spremembi(self):
        p = _datoteka(self.glasba, "a.mp3", cas=1_000_000)
        self.center._local_items()
        prvic = len(KLICI)
        self.center._local_items()
        self.assertEqual(len(KLICI), prvic)
        os.utime(p, (2_000_000, 2_000_000))
        self.center._local_items()
        self.assertGreater(len(KLICI), prvic)


if __name__ == "__main__":
    unittest.main()
