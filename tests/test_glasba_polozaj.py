"""A6: dolg zvok z diska (podcast) si zapomni polozaj in tam nadaljuje; kratke skladbe zacnejo od zacetka."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import os_knjiznica, os_police

import safeer_os


class Polozaj(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        koren = Path(td.name)
        self.pot = str((koren / "oddaja.mp3").resolve())
        Path(self.pot).write_bytes(b"x")
        self.kn = os_knjiznica.Knjiznica(koren / "m.sqlite3")
        self.kn.dodaj([self.pot])

    def test_knjiznica_hrani_samo_dolg_zvok(self):
        self.kn.shrani_napredek(self.pot, 100, 200)
        self.assertEqual(self.kn.dobi(self.pot)["pozicija"], 0)
        self.kn.shrani_napredek(self.pot, 700, os_police.DOLG_ZVOK_S + 100)
        v = self.kn.dobi(self.pot)
        self.assertEqual((v["pozicija"], v["ogledano"]), (700, 0))

    def test_predvajanje_nadaljuje_na_polozaju(self):
        self.kn.shrani_napredek(self.pot, 700, os_police.DOLG_ZVOK_S + 100)
        os_ = mock.MagicMock()
        os_._medijska_knjiznica.return_value = self.kn
        safeer_os.SafeerOS._odpri_lokalni_medij(os_, self.pot)
        argi = os_._predvajaj_neposredno.call_args.kwargs
        self.assertEqual(argi["zacetek"], 700)
        self.assertEqual(argi["seznam"][argi["zacni"]].zacetek, 700)

    def test_pot_za_shranjevanje_napredka(self):
        from gi.repository import Gio
        os_ = mock.MagicMock()
        os_._medijska_knjiznica.return_value = self.kn
        os_._katalog = None
        uri = Gio.File.new_for_path(self.pot).get_uri()
        self.assertEqual(safeer_os.SafeerOS._pot_lokalnega_videa(os_, uri), self.pot)
        self.kn.odstrani(self.pot)
        # Datoteka izven knjiznice: napredek hrani katalog (kot doslej).
        self.assertEqual(safeer_os.SafeerOS._pot_lokalnega_videa(os_, uri), "")

    def test_skladbo_iz_kataloga_vodi_katalog(self):
        from gi.repository import Gio
        uri = Gio.File.new_for_path(self.pot).get_uri()
        os_ = mock.MagicMock()
        os_._medijska_knjiznica.return_value = self.kn
        os_._pot_lokalnega_videa = lambda u: safeer_os.SafeerOS._pot_lokalnega_videa(os_, u)
        os_._katalog.vnos_predvajanega.return_value = {"id": "x"}
        os_._medijski_predvajalnik.trenutna.uri = uri
        os_._medijski_predvajalnik.stanje = "predvaja"
        safeer_os.SafeerOS._shrani_medijski_napredek(os_, {"pozicija": 700, "trajanje": 3000})
        os_._katalog.shrani_napredek.assert_called_once_with(uri, 700, 3000)


if __name__ == "__main__":
    unittest.main()
