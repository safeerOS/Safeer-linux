#!/usr/bin/env python3
"""Pregled 1.0.148 (Grok): uninstall.sh ohrani skupni profil, sezname in vticnico, kadar jih uporablja druga
namestitev - tudi safeer-os-app, safeer-player in Flatpak Safeer OS (zaganjalnik nastavi XDG_* na ~/.config in
~/.local/share). Paket v stanju rc (odstranjen, ne ociscen) ni namestitev: dpkg -s zanj vrne 0.
Predpomnilnik se brise vedno (namenoma, tests/test_uninstall_poti.py), zato ga preizkus ne preverja.
Skripta tece v lazni domaci mapi; pkill, dpkg in flatpak so nadomestki (kot tests/test_uninstall_poti.py)."""

import os
import shutil
import subprocess
import tempfile
import unittest

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

MAPE = {
    "profil": ".config/safeer-mint/settings.json",
    "seznami": ".local/share/safeer-mint/threat-intel/x",
    "vticnica": ".config/safeer-mint/safeer.sock",
}


class SkupniPodatki(unittest.TestCase):
    def setUp(self):
        self.dom = tempfile.mkdtemp(prefix="safeer-g148-")
        self.addCleanup(shutil.rmtree, self.dom, True)
        for pot in MAPE.values():
            os.makedirs(os.path.dirname(os.path.join(self.dom, pot)), exist_ok=True)
            open(os.path.join(self.dom, pot), "w").close()
        self.bin = os.path.join(self.dom, "bin")
        os.makedirs(self.bin)
        self.stanja = os.path.join(self.dom, "stanja")  # vrstice "<paket> <Status>"
        self.flatpaki = os.path.join(self.dom, "flatpaki")
        open(self.stanja, "w").close()
        open(self.flatpaki, "w").close()
        nadomestki = {
            "pkill": "exit 1",
            "dpkg": ('[ "$1" = -s ] || exit 1\n'
                     f'st=$(grep "^$2 " "{self.stanja}" | cut -d" " -f2-)\n'
                     '[ -n "$st" ] || exit 1\n'
                     'printf "Package: %s\\nStatus: %s\\n" "$2" "$st"'),
            "flatpak": f'[ "$1" = info ] && grep -qx "$2" "{self.flatpaki}"',
            "update-desktop-database": "exit 0",
            "gtk-update-icon-cache": "exit 0",
        }
        for ime, telo in nadomestki.items():
            pot = os.path.join(self.bin, ime)
            with open(pot, "w") as f:
                f.write("#!/bin/sh\n" + telo + "\n")
            os.chmod(pot, 0o755)

    def _pozeni(self, *argumenti):
        subprocess.run(["bash", os.path.join(KOREN, "uninstall.sh"), *argumenti],
                       env={"HOME": self.dom, "PATH": self.bin + ":/usr/bin:/bin"}, check=True,
                       stdout=subprocess.DEVNULL, timeout=30)
        return {k for k, p in MAPE.items() if os.path.exists(os.path.join(self.dom, p))}

    def _paket(self, ime, status):
        with open(self.stanja, "a") as f:
            f.write(f"{ime} {status}\n")

    def test_safeer_os_app_ohrani_profil_in_sezname(self):
        self._paket("safeer-os-app", "install ok installed")
        self.assertEqual(self._pozeni("--purge"), set(MAPE))

    def test_safeer_player_ohrani_profil(self):
        self._paket("safeer-player", "install ok installed")
        self.assertEqual(self._pozeni("--purge"), set(MAPE))

    def test_flatpak_safeer_os_ohrani_profil(self):
        with open(self.flatpaki, "w") as f:
            f.write("io.github.memelandfaner.SafeerOS\n")
        self.assertEqual(self._pozeni("--purge"), set(MAPE))

    def test_napol_namescen_paket_se_steje(self):
        self._paket("safeer-os", "install ok unpacked")
        self.assertEqual(self._pozeni("--purge"), set(MAPE))

    def test_odstranjen_neociscen_paket_ni_namestitev(self):
        self._paket("safeer-browser", "deinstall ok config-files")
        self._paket("safeer-os", "deinstall ok config-files")
        self.assertEqual(self._pozeni("--purge"), set())


if __name__ == "__main__":
    unittest.main()
