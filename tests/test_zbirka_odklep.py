"""Zaklenjena zbirka gesel: razkrij zahteva odklep in ponovi iskanje (testni PC 29. 11. 2026)."""
import sys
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


if __name__ == "__main__":
    unittest.main()
