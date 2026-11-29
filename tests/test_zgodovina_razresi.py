"""Nadaljuj z gledanjem in priljubljeni: shranjen film, ki ga katalog po zagonu nima, se najde po naslovu in letu."""
import types
import unittest

from core import os_katalog

K = os_katalog.Katalog


class _Police:
    def __init__(self, opis, priljubljeni=()):
        self.opis, self.pr = opis, list(priljubljeni)

    def kljuc_za_id(self, ident):
        return ("k", self.opis) if self.opis and self.opis.get("id") == ident else None

    def priljubljene(self):
        return self.pr


class _Mc:
    def __init__(self, vnosi, napaka=False):
        self.vnosi, self.napaka, self.klici = vnosi, napaka, []

    def catalog(self, query="", kind="vse", **kw):
        if self.napaka:
            raise OSError("brez omrezja")
        self.klici.append((query, kind))
        return {"vnosi": self.vnosi}

    def resolve(self, ident, pripravi_torrent=True, p2p=False):
        return {"id": ident, "url": "https://x/" + ident, "p2p": p2p}


def _self(opis, vnosi, priljubljeni=(), napaka=False):
    s = types.SimpleNamespace(police=_Police(opis, priljubljeni), mc=_Mc(vnosi, napaka))
    s._opis_shranjenega = lambda i: K._opis_shranjenega(s, i)
    return s


class ZgodovinaTest(unittest.TestCase):
    OPIS = {"id": "stara", "naslov": "The Ghost", "vrsta": "film", "leto": 2024}

    def test_najde_po_id(self):
        s = _self(self.OPIS, [{"id": "stara", "naslov": "The Ghost", "vrsta": "film"}])
        self.assertEqual(K._razresi_iz_zgodovine(s, "stara")["id"], "stara")

    def test_najde_po_naslovu_in_letu_ko_je_id_drug(self):
        s = _self(self.OPIS, [{"id": "druga", "naslov": "the ghost", "vrsta": "film", "leto": "2019"},
                              {"id": "nova", "naslov": "the ghost", "vrsta": "film", "leto": "2024"}])
        self.assertEqual(K._razresi_iz_zgodovine(s, "stara")["id"], "nova")

    def test_priljubljeni(self):
        pr = [{"k": "x", "m": {"id": "p1", "naslov": "Alien", "vrsta": "film"}}]
        s = _self({}, [{"id": "n1", "naslov": "Alien", "vrsta": "film"}], priljubljeni=pr)
        self.assertEqual(K._razresi_iz_zgodovine(s, "p1")["id"], "n1")

    def test_ni_v_katalogu_ali_brez_omrezja_je_none(self):
        self.assertIsNone(K._razresi_iz_zgodovine(_self(self.OPIS, []), "stara"))
        self.assertIsNone(K._razresi_iz_zgodovine(_self(self.OPIS, [], napaka=True), "stara"))

    def test_glasba_in_neznano_ne_isce(self):
        s = _self({"id": "g", "naslov": "Pesem", "vrsta": "glasba"}, [{"id": "g", "naslov": "Pesem", "vrsta": "glasba"}])
        self.assertIsNone(K._razresi_iz_zgodovine(s, "g"))
        self.assertEqual(s.mc.klici, [])
        self.assertIsNone(K._razresi_iz_zgodovine(_self({}, []), "ne-obstaja"))

    def test_p2p_se_prenese(self):
        s = _self(self.OPIS, [{"id": "stara", "naslov": "The Ghost", "vrsta": "film"}])
        self.assertTrue(K._razresi_iz_zgodovine(s, "stara", True)["p2p"])


if __name__ == "__main__":
    unittest.main()
