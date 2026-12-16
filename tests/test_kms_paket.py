"""Pomocnik KMS v paketu Safeer OS: namescen, a ne vklopljen.

install_os_payload.sh kopira core/link_kms_pomocnik.py v $LIB/core/ in obe enoti
v $LIB/packaging/systemd/ (644). Ne vklopi ju (ni systemctl enable, ni deb-systemd-helper).
ExecStart kaze v /usr/lib/safeer-os. Safeer Control prebere zaslon_kms, privzeto False.

Pozeni iz korena: python3 -m unittest tests/test_kms_paket.py
"""
from __future__ import annotations

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

KOREN = Path(__file__).resolve().parent.parent
SKRIPTA = KOREN / "packaging" / "install_os_payload.sh"
ENOTA = KOREN / "packaging" / "systemd" / "safeer-kms.service"
EXEC = "ExecStart=/usr/bin/python3 -I /usr/lib/safeer-os/core/link_kms_pomocnik.py"
INSTALL_ENOT = (
    'install -m 644 "$ROOT/packaging/systemd/safeer-kms.service" '
    '"$ROOT/packaging/systemd/safeer-kms.socket" "$LIB/packaging/systemd/"'
)


class KmsPaket(unittest.TestCase):
    def test_tovor_namesti_pomocnika_in_enoti_brez_vklopa(self):
        skripta = SKRIPTA.read_text(encoding="utf-8")
        self.assertIn(INSTALL_ENOT, skripta)
        self.assertNotIn("systemctl enable", skripta)
        self.assertNotIn("deb-systemd-helper", skripta)
        moduli = re.search(r"for modul in (.*?); do", skripta, re.S)
        self.assertIsNotNone(moduli)
        imena = moduli.group(1).replace("\\\n", " ").split()
        self.assertIn("link_kms_pomocnik", imena)
        with tempfile.TemporaryDirectory() as mapa:
            prefix = Path(mapa) / "usr"
            izid = subprocess.run(
                ["bash", str(SKRIPTA), str(prefix)],
                check=False, capture_output=True, text=True)
            self.assertEqual(izid.returncode, 0, (izid.stderr or "")[-800:])
            lib = prefix / "lib" / "safeer-os"
            pomocnik = lib / "core" / "link_kms_pomocnik.py"
            self.assertTrue(pomocnik.is_file(), pomocnik)
            self.assertEqual(pomocnik.stat().st_mode & 0o777, 0o644)
            for ime in ("safeer-kms.service", "safeer-kms.socket"):
                pot = lib / "packaging" / "systemd" / ime
                self.assertTrue(pot.is_file(), pot)
                self.assertEqual(pot.stat().st_mode & 0o777, 0o644)
                self.assertFalse((prefix / "lib" / "systemd" / "system" / ime).exists(), ime)
            namesceno = (lib / "packaging" / "systemd" / "safeer-kms.service").read_text(encoding="utf-8")
            self.assertIn(EXEC, namesceno)

    def test_execstart_kaze_v_safeer_os(self):
        besedilo = ENOTA.read_text(encoding="utf-8")
        self.assertIn(EXEC, besedilo)
        self.assertNotIn("/usr/lib/safeer/core/link_kms_pomocnik.py", besedilo)
        # test_kms3_enota_utrjena_brez_korena bere iste kljuce; poti ne preverja.
        self.assertIn("DynamicUser=yes", besedilo)
        self.assertIn("AmbientCapabilities=CAP_SYS_ADMIN", besedilo)

    def test_control_prebere_zaslon_kms(self):
        # safeer_control.py (GTK) tu ni uvozljen; isto kot tests/test_zaslon_privzeto.py.
        koda = (KOREN / "safeer_control.py").read_text(encoding="utf-8")
        self.assertIn("link_zaslon.Zaslon(", koda)
        klic = koda.split("link_zaslon.Zaslon(", 1)[1][:800]
        self.assertIn('bool(self.nastavitve.get("zaslon_kms", False))', klic)
        self.assertNotIn('get("zaslon_kms", True)', koda)


if __name__ == "__main__":
    unittest.main()
