#!/usr/bin/env python3
"""CodeRabbit kos 16: uninstall.sh ne brise vticnice in zaklepa ene instance, ce je namescen paketni brskalnik.

Korak 1 namenoma pusti procese paketa; starejsa razlicica paketa drzi $CONFIG_DIR/safeer.sock in safeer.lock
(flock). Ce ju odstranitev klona izbrise, drugi zagon ne najde primarne instance in dobi svoj zaklep.
Skripta tece v lazni domaci mapi; pkill, dpkg in flatpak so nadomestki (kot tests/test_uninstall_poti.py)."""

import os
import shutil
import subprocess
import tempfile
import unittest

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class VticnicaInZaklep(unittest.TestCase):
    def setUp(self):
        self.dom = tempfile.mkdtemp(prefix="safeer-kos16-")
        self.addCleanup(shutil.rmtree, self.dom, True)
        self.profil = os.path.join(self.dom, ".config", "safeer-mint")
        os.makedirs(self.profil)
        for ime in ("safeer.sock", "safeer.lock"):
            open(os.path.join(self.profil, ime), "w").close()
        self.bin = os.path.join(self.dom, "bin")
        os.makedirs(self.bin)
        self.namesceni = os.path.join(self.dom, "namesceni")
        open(self.namesceni, "w").close()
        for ime, telo in {"pkill": "exit 1", "flatpak": "exit 1", "update-desktop-database": "exit 0",
                          "gtk-update-icon-cache": "exit 0",
                          "dpkg": f'[ "$1" = -s ] && grep -qx "$2" "{self.namesceni}"'}.items():
            pot = os.path.join(self.bin, ime)
            with open(pot, "w") as f:
                f.write("#!/bin/sh\n" + telo + "\n")
            os.chmod(pot, 0o755)

    def _ostalo(self, *argumenti):
        subprocess.run(["bash", os.path.join(KOREN, "uninstall.sh"), *argumenti],
                       env={"HOME": self.dom, "PATH": self.bin + ":/usr/bin:/bin"}, check=True,
                       stdout=subprocess.DEVNULL, timeout=30)
        return sorted(i for i in ("safeer.sock", "safeer.lock") if os.path.exists(os.path.join(self.profil, i)))

    def test_paket_namescen_ohrani_vticnico_in_zaklep(self):
        with open(self.namesceni, "w") as f:
            f.write("safeer-browser\n")
        self.assertEqual(self._ostalo(), ["safeer.lock", "safeer.sock"])

    def test_brez_paketa_pocisti_vticnico_in_zaklep(self):
        self.assertEqual(self._ostalo(), [])


if __name__ == "__main__":
    unittest.main()
