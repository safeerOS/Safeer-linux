"""Suricode 12. 12. 2026: dpkg-query z absolutno potjo, posnetek brez podane poti ne v skupnem /tmp/safeer-os.png."""
import os
import re
import unittest

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def beri(ime):
    with open(os.path.join(KOREN, ime), encoding="utf-8") as f:
        return f.read()


class Suricode1212(unittest.TestCase):
    def test_dpkg_query_z_absolutno_potjo(self):
        py = beri("safeer_control.py")
        self.assertNotIn('subprocess.run(["dpkg-query"', py)
        self.assertIn("dpkg_pot.dpkg_query()", py)
        self.assertIn('"/usr/bin/dpkg-query"', beri("core/dpkg_pot.py"))

    def test_posnetek_brez_poti_ni_skupni_tmp(self):
        py = beri("safeer_os.py")
        self.assertNotIn('else "/tmp/safeer-os.png"', py)
        self.assertIsNone(re.search(r'"/tmp/safeer-os\.png"', py))

    def test_zasebna_pot_posnetka_je_v_lastni_mapi(self):
        # Funkcija je brez Gtk: izvlecemo samo njeno telo in jo izvedemo.
        py = beri("safeer_os.py")
        telo = "def _zasebna_pot_posnetka" + py.split("def _zasebna_pot_posnetka")[1].split("\ndef ")[0]
        ns = {"os": os}
        exec(telo, ns)
        a, b = ns["_zasebna_pot_posnetka"](), ns["_zasebna_pot_posnetka"]()
        try:
            self.assertNotEqual(a, b)
            self.assertNotEqual(os.path.dirname(a), "/tmp")
            self.assertEqual(os.stat(os.path.dirname(a)).st_mode & 0o777, 0o700)
        finally:
            for p in (a, b):
                os.rmdir(os.path.dirname(p))


if __name__ == "__main__":
    unittest.main()
