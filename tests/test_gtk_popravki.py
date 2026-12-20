"""GtkAtSpiSocket brez starsa ne sme sesuti procesa (core/gtk_popravki.py; Link padel 19. in 20. 12. 2026).

Otroski proces: GTK, vticnica AT-SPI brez starsa, gtk_accessible_get_accessible_parent - tocno pot, ki jo GTK 4.14 ubere
ob org.a11y.atspi.Cache GetItems (jedro 20. 12. 2026 01:22)."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

KOREN = Path(__file__).resolve().parent.parent
OTROK = r"""
import ctypes, sys
sys.path.insert(0, sys.argv[1])
if sys.argv[2] == "s":
    from core import gtk_popravki
    print("popravljeno", gtk_popravki.vticnica_dostopnosti(), flush=True)
gtk = ctypes.CDLL("libgtk-4.so.1")
if not hasattr(gtk, "gtk_at_spi_socket_new"):
    print("brez-vticnice"); sys.exit(0)
gtk.gtk_accessible_get_type.restype = gtk.gtk_at_spi_socket_get_type.restype = ctypes.c_size_t
go = ctypes.CDLL("libgobject-2.0.so.0")
go.g_type_class_ref.restype = go.g_type_interface_peek.restype = ctypes.c_void_p
go.g_type_class_ref.argtypes = [ctypes.c_size_t]
go.g_type_interface_peek.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
vm = go.g_type_interface_peek(go.g_type_class_ref(gtk.gtk_at_spi_socket_get_type()), gtk.gtk_accessible_get_type())
print("mesto", "polno" if (ctypes.c_void_p * 5).from_address(vm)[4] else "prazno", flush=True)
gtk.gtk_init()
gtk.gtk_at_spi_socket_new.restype = ctypes.c_void_p
gtk.gtk_at_spi_socket_new.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p]
gtk.gtk_accessible_get_accessible_parent.restype = ctypes.c_void_p
gtk.gtk_accessible_get_accessible_parent.argtypes = [ctypes.c_void_p]
v = gtk.gtk_at_spi_socket_new(b"org.example.Safeer", b"/org/example/safeer", None)
if not v:
    print("brez-vodila"); sys.exit(0)      # brez vodila dostopnosti (xvfb v CI) vticnice ni
print("stars", gtk.gtk_accessible_get_accessible_parent(v), flush=True)
"""


@unittest.skipUnless(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"), "GTK rabi zaslon (xvfb-run)")
class VticnicaBrezStarsa(unittest.TestCase):
    def _pozeni(self, popravek):
        return subprocess.run([sys.executable, "-I", "-c", OTROK, str(KOREN), "s" if popravek else "n"],
                              capture_output=True, text=True, timeout=60)

    def test_s_popravkom_brez_sesutja(self):
        r = self._pozeni(True)
        if "brez-vticnice" in r.stdout:
            self.skipTest("GTK brez GtkAtSpiSocket")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("mesto polno", r.stdout)      # po popravku ima vticnica funkcijo za starsa (tudi brez vodila)
        if "brez-vodila" not in r.stdout:
            self.assertIn("stars None", r.stdout)

    def test_brez_popravka_gtk_414_pade(self):
        """Dokaz, da je popravek potreben: brez njega GTK 4.14 pade (novejsi GTK ne - takrat preskok)."""
        r = self._pozeni(True)
        if "popravljeno False" in r.stdout or "brez-vticnice" in r.stdout:
            self.skipTest("ta GTK ima get_accessible_parent sam")
        b = self._pozeni(False)
        self.assertIn("mesto prazno", b.stdout)
        if "brez-vodila" not in b.stdout:
            self.assertEqual(b.returncode, -11, b.stdout + b.stderr)


class OsPopraviObZagonu(unittest.TestCase):
    def test_safeer_os_popravi_ob_zagonu(self):
        src = (KOREN / "safeer_os.py").read_text(encoding="utf-8")
        i, j = src.index("from gi.repository import WebKit as WebKit2"), src.index("gtk_popravki.vticnica_dostopnosti()")
        self.assertLess(i, j)
        self.assertLess(j, src.index("class SafeerOS(Gtk.Application)"))


if __name__ == "__main__":
    unittest.main()
