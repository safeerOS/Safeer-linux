"""Datoteke: prostor na disku in najvecje datoteke za skupni prostor (core/os_datoteke.py)."""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import os_datoteke as o  # noqa: E402


class Prostor(unittest.TestCase):
    def setUp(self):
        self.dom = tempfile.mkdtemp(prefix="safeer-prostor-")
        os.makedirs(os.path.join(self.dom, "Videi"))
        os.makedirs(os.path.join(self.dom, ".skrito"))
        os.makedirs(os.path.join(self.dom, "node_modules"))
        for pot, mb in (("Videi/film.mkv", 300), ("velik.zip", 150), ("majhen.txt", 1),
                        (".skrito/skrit.bin", 400), ("node_modules/x.bin", 500)):
            with open(os.path.join(self.dom, pot), "wb") as d:
                d.truncate(mb * 1024 * 1024)   # redka datoteka: hitro, brez porabe diska

    def tearDown(self):
        shutil.rmtree(self.dom, ignore_errors=True)

    def test_najvecje(self):
        self.assertEqual([e["ime"] for e in o.najvecje(self.dom)], ["film.mkv", "velik.zip"])  # >=100 MB, brez skritih in kode

    def test_malo_prostora_meja(self):
        # 24. 12. 2026: 25 GB od 468 GB ni »malo« (isto pravilo kot »O tem računalniku«); 1,2 GB je.
        gb = 1024 ** 3
        for skupaj, prosto, malo in ((468, 25, False), (468, 1, True), (128, 10, True), (20, 4, True), (1000, 40, False)):
            st = mock.Mock(f_blocks=skupaj, f_bavail=prosto, f_frsize=gb)
            with mock.patch.object(o.os, "statvfs", return_value=st, create=True):
                self.assertEqual(o.prostor("/x")["malo"], malo, (skupaj, prosto))

    def test_namizje_prostor_osvezuje(self):
        # Številka se je izmerila le ob zagonu: obvestilo je kazalo 1,2 GB, ko je bilo prostih že 25 GB.
        koren = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for pot, vzorec in (("assets/os/qml/Datoteke.qml", r"Timer \{[^}]*repeat: true[^}]*panel\.preveriProstor\(\)"),
                            ("assets/os/delovna.js", r"setInterval\(preveriProstor, \d+\)")):
            with open(os.path.join(koren, pot), encoding="utf-8") as d:
                self.assertRegex(d.read(), vzorec, pot)

    def test_prostor(self):
        p = o.prostor(self.dom)
        self.assertGreater(p["skupaj"], 0)
        self.assertIn(p["malo"], (True, False))
        self.assertEqual(o.prostor("/ne/obstaja")["prosto"], -1)


if __name__ == "__main__":
    unittest.main()
