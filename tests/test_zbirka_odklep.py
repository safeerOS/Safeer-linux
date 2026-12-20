"""Zaklenjena zbirka gesel: razkrij zahteva odklep in ponovi iskanje (testni PC 29. 11. 2026)."""
import os
import stat
import sys
import tempfile
import types
import unittest
from unittest import mock

from core import os_katalog


class _Zbirka:
    def __init__(self, zaklenjena=True):
        self.zaklenjena = zaklenjena

    def get_locked(self):
        return self.zaklenjena


class _Storitev:
    def __init__(self, zbirka, odklenem=True):
        self.zbirka, self.odklenem, self.klici = zbirka, odklenem, 0

    def get_collections(self):
        return [self.zbirka]

    def unlock_sync(self, seznam, _c):
        self.klici += 1
        if self.odklenem:
            self.zbirka.zaklenjena = False
        return (len(seznam) if self.odklenem else 0), seznam


def _secret(zbirka, storitev):
    S = types.SimpleNamespace()
    S.ServiceFlags = types.SimpleNamespace(LOAD_COLLECTIONS=2)
    S.Service = types.SimpleNamespace(get_sync=lambda f, c: storitev)
    S.password_lookup_sync = lambda sh, at, c: None if zbirka.zaklenjena else "TAJNO"
    return S


class OdklepTest(unittest.TestCase):
    def setUp(self):
        self.mapa = tempfile.TemporaryDirectory()
        self.addCleanup(self.mapa.cleanup)
        self.zrcalo = os.path.join(self.mapa.name, "zrcalo.json")
        p = mock.patch.object(os_katalog, "ZRCALO_POT", self.zrcalo)
        p.start()
        self.addCleanup(p.stop)

    def _razkrij(self, odklenem):
        z = _Zbirka()
        st = _Storitev(z, odklenem)
        S = _secret(z, st)
        with mock.patch.object(os_katalog, "_zbirka", return_value=(S, object())), \
                mock.patch.object(os_katalog.sys, "platform", "linux"):
            try:
                return os_katalog.razkrij("zbirka:abc"), st
            except RuntimeError as e:
                return e, st

    def test_zaklenjena_se_odklene_in_kljuc_se_prebere(self):
        v, st = self._razkrij(True)
        self.assertEqual(v, "TAJNO")
        self.assertEqual(st.klici, 1)

    def test_preklican_poziv_ostane_napaka(self):
        v, st = self._razkrij(False)
        self.assertIsInstance(v, RuntimeError)

    def test_odklenjena_zbirka_brez_zadetka_ne_poziva(self):
        z = _Zbirka(False)
        st = _Storitev(z)
        S = _secret(z, st)
        S.password_lookup_sync = lambda *a: None
        with mock.patch.object(os_katalog, "_zbirka", return_value=(S, object())), \
                mock.patch.object(os_katalog.sys, "platform", "linux"):
            with self.assertRaises(RuntimeError):
                os_katalog.razkrij("zbirka:abc")
        self.assertEqual(st.klici, 0)


class ZrcaloTest(unittest.TestCase):
    def setUp(self):
        self.mapa = tempfile.TemporaryDirectory()
        self.addCleanup(self.mapa.cleanup)
        self.zrcalo = os.path.join(self.mapa.name, "m", "zrcalo.json")
        p = mock.patch.object(os_katalog, "ZRCALO_POT", self.zrcalo)
        p.start()
        self.addCleanup(p.stop)
        p2 = mock.patch.object(os_katalog.sys, "platform", "linux")
        p2.start()
        self.addCleanup(p2.stop)
        # Vsak preizkus s svojim seznamom pozabljenih oznak: test_pozabi_izbrise_zrcalo pozabi »abc«, naslednji
        # preizkus pa isto oznako uporabi znova (v izdelku se oznaka nikoli ne ponovi; CodeRabbit, kos 10).
        p3 = mock.patch.object(os_katalog, "_ZRCALO_POZABLJENO", set())
        p3.start()
        self.addCleanup(p3.stop)

    def _s(self, zaklenjena, odklenem=False):
        z = _Zbirka(zaklenjena)
        st = _Storitev(z, odklenem)
        return _secret(z, st), st

    def test_uspesno_branje_zrcali_in_zaklenjena_zbirka_potem_ne_poziva(self):
        S, _ = self._s(False)
        with mock.patch.object(os_katalog, "_zbirka", return_value=(S, object())):
            self.assertEqual(os_katalog.razkrij("zbirka:abc"), "TAJNO")
        self.assertEqual(stat.S_IMODE(os.stat(self.zrcalo).st_mode), 0o600)
        S2, st2 = self._s(True)          # naslednji zagon: zbirka zaklenjena
        with mock.patch.object(os_katalog, "_zbirka", return_value=(S2, object())):
            self.assertEqual(os_katalog.razkrij("zbirka:abc"), "TAJNO")
        self.assertEqual(st2.klici, 0)   # brez poziva za geslo
        S2.password_lookup_sync = lambda *a: self.fail("zaklenjene zbirke ne sprasujemo")
        with mock.patch.object(os_katalog, "_zbirka", return_value=(S2, object())):
            self.assertEqual(os_katalog.razkrij("zbirka:abc"), "TAJNO")

    def test_pozabi_izbrise_zrcalo(self):
        S, _ = self._s(False)
        S.password_clear_sync = lambda *a: True
        with mock.patch.object(os_katalog, "_zbirka", return_value=(S, object())):
            os_katalog.razkrij("zbirka:abc")
            os_katalog.pozabi("zbirka:abc")
        self.assertNotIn("abc", os_katalog._zrcalo_beri())

    def test_skrij_zrcali(self):
        S, _ = self._s(False)
        S.COLLECTION_DEFAULT = None
        S.password_store_sync = lambda *a: True
        with mock.patch.object(os_katalog, "_zbirka", return_value=(S, object())):
            v = os_katalog.skrij("skrivnost")
        self.assertEqual(os_katalog._zrcalo_beri()[v[len("zbirka:"):]], "skrivnost")


if __name__ == "__main__":
    unittest.main()
