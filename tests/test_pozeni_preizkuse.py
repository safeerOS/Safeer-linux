# -*- coding: utf-8 -*-
"""tools/pozeni-preizkuse.sh: pytest dobi okolje kot v CI, brez spremenljivk zive seje."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SKRIPTA = Path(__file__).resolve().parent.parent / "tools" / "pozeni-preizkuse.sh"


class Okolje(unittest.TestCase):
    def test_spremenljivke_zive_seje_ne_pridejo_v_pytest(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "girepository-1.0").mkdir()
            (Path(d) / "girepository-1.0" / "WebKit-6.0.typelib").write_bytes(b"")
            stub = Path(d) / "xvfb-run"
            stub.write_text("#!/bin/sh\nenv\n")        # namesto pytest izpise okolje, ki bi ga dobil
            stub.chmod(0o755)
            zive = ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "SAFEER_LUPINA_VTIC", "QT_QPA_PLATFORM")
            okolje = dict(os.environ, PATH=d + os.pathsep + os.environ["PATH"], SAFEER_WEBKIT_LIB=d,
                          **{ime: "xcb" for ime in zive})
            izid = subprocess.run(["bash", str(SKRIPTA)], env=okolje, capture_output=True, text=True, timeout=60)
            self.assertEqual(izid.returncode, 0, izid.stderr)
            imena = {v.split("=", 1)[0] for v in izid.stdout.splitlines()}
            self.assertIn("PYTHONPATH", imena)              # nadomestek je res stekel
            self.assertEqual(sorted(imena & set(zive)), [])
