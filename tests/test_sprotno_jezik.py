"""Sprotna pretvorba izbere zvocno sled v zelenem jeziku (core/link_sprotno.py; Android Pretok.kt)."""
import unittest
from unittest import mock

from core import link_sprotno


def _razred():
    return next(c for c in vars(link_sprotno).values()
                if isinstance(c, type) and hasattr(c, "ukaz") and hasattr(c, "zvocna_sled"))


class JezikZvoka(unittest.TestCase):
    def test_izberi_sled(self):
        self.assertEqual(link_sprotno.izberi_sled(["por", "eng"], ["en"]), 1)
        self.assertEqual(link_sprotno.izberi_sled(["por", "en"], ["en"]), 1)
        self.assertEqual(link_sprotno.izberi_sled(["eng", "slv"], ["sl", "en"]), 1)
        self.assertEqual(link_sprotno.izberi_sled(["ger", "eng"], ["de"]), 0)
        self.assertEqual(link_sprotno.izberi_sled(["deu", "eng"], ["de"]), 0)
        self.assertEqual(link_sprotno.izberi_sled(["", "por"], ["en"]), 0, "brez zadetka prva sled")
        self.assertEqual(link_sprotno.izberi_sled([], ["en"]), 0)

    def test_razlicice_jezika(self):
        """26. 12. 2026: ffprobe vrne oznako iz seznama HLS nespremenjeno (es-419, zh-Hans, iw)."""
        yt = ["ar", "es", "es-419", "iw", "nl-nl", "zh-hans", "zh-hant"]
        for zelja, indeks in ((["es-419", "es"], 2), (["es"], 1), (["nl-nl", "nl"], 4), (["nl"], 4), (["he"], 3), (["iw"], 3),
                              (["zh-hant", "zh"], 6), (["zh"], 5), (["es-us", "es"], 1), (["fr"], 0)):
            self.assertEqual(link_sprotno.izberi_sled(yt, zelja), indeks, zelja)
        self.assertEqual(link_sprotno.izberi_sled(["por", "spa"], ["es-419", "es"]), 1, "tricrkovna oznaka")
        self.assertEqual(link_sprotno.izberi_sled(["en-us", "sl"], ["sl", "en"]), 1, "vrstni red zelja")
        for koda, oznake in (("nl", ("nld", "dut")), ("cs", ("ces", "cze")), ("he", ("heb",)), ("pl", ("pol",)), ("sv", ("swe",)),
                             ("da", ("dan",)), ("no", ("nor",)), ("fi", ("fin",)), ("el", ("ell", "gre")), ("tr", ("tur",)),
                             ("ar", ("ara",)), ("hu", ("hun",)), ("ro", ("ron", "rum")), ("uk", ("ukr",)), ("sk", ("slk", "slo")),
                             ("bg", ("bul",)), ("mk", ("mkd", "mac")), ("id", ("ind",)), ("vi", ("vie",)), ("th", ("tha",))):
            for o in oznake:
                self.assertEqual(link_sprotno.izberi_sled(["en", o], [koda]), 1, o)
        self.assertEqual(link_sprotno.jeziki_zahteve(["es-419", "ES", "zh-Hans", "x-1"]), ["es-419", "es", "zh-hans"])
        self.assertEqual(link_sprotno.jeziki_zahteve(["es_419", "es-", "../a", "e"]), [])

    def test_tricrkovna_zelja_in_norvescina(self):
        """Zelja in sled sta lahko vsaka v svoji obliki (slv proti sl); bokmal in nynorsk sta norvescina."""
        for sledi, zelja in ((["en", "sl"], ["slv"]), (["en", "de"], ["ger"]), (["en", "de-at"], ["deu"]), (["en", "nb"], ["no"]),
                             (["en", "nor"], ["nb"]), (["en", "nob"], ["nb"]), (["en", "nno"], ["no"]), (["en", "nb-no"], ["nor"]),
                             (["en", "zh-hans"], ["chi"]), (["en", "fra"], ["fre"])):
            self.assertEqual(link_sprotno.izberi_sled(sledi, zelja), 1, (sledi, zelja))
        self.assertEqual(link_sprotno.izberi_sled(["nor", "en"], ["sv", "en"]), 1, "svedscina ni norvescina")

    def test_jeziki_zahteve(self):
        self.assertEqual(link_sprotno.jeziki_zahteve(["EN", "sl", "en", "x", "de"]), ["en", "sl"], "najvec 4 vnosi zahteve")
        self.assertEqual(link_sprotno.jeziki_zahteve("en"), [])
        self.assertEqual(link_sprotno.jeziki_zahteve(None), [])

    def test_ukaz_in_izbira_sledi(self):
        cls = _razred()
        o = cls.__new__(cls)
        with mock.patch.object(cls, "ffmpeg", lambda self: "ffmpeg"), \
                mock.patch.object(cls, "programski_kodirnik", lambda self: "libx264"):
            self.assertIn("0:a:1?", o.ukaz("vhod", "izhod", 0, 0, 1080, None, zvocna_sled=1))
            self.assertIn("0:a:0?", o.ukaz("vhod", "izhod", 0, 0, 1080, None))
        with mock.patch.object(cls, "ffprobe", lambda self: "ffprobe"), \
                mock.patch.object(link_sprotno.subprocess, "run", return_value=mock.Mock(stdout="por\neng\n")):
            self.assertEqual(o.zvocna_sled("http://x", ["en"]), 1)
            self.assertEqual(o.zvocna_sled("http://x", []), 0)


if __name__ == "__main__":
    unittest.main()
