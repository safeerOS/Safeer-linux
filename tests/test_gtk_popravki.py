"""GtkAtSpiSocket brez starsa ne sme sesuti procesa (core/gtk_popravki.py; Link padel 19. in 20. 12. 2026).

Otroski proces: GTK, vticnica AT-SPI brez starsa, gtk_accessible_get_accessible_parent - tocno pot, ki jo GTK 4.14 ubere
ob org.a11y.atspi.Cache GetItems (jedro 20. 12. 2026 01:22)."""
import os
import ctypes
import subprocess
import sys
import unittest
from pathlib import Path

KOREN = Path(__file__).resolve().parent.parent
OTROK = r"""
import ctypes, sys
sys.path.insert(0, sys.argv[1])
# PR_SET_DUMPABLE=0: namerno sesutje otroka (nacin n) ne pusti jedra v coredumpctl (core_pattern je cev, RLIMIT ne velja)
ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)
if sys.argv[2] == "p":
    # Neznana postavitev: mesto prvega otroka prazno -> popravek ne sme pisati (varovalo po pregledu 1.0.147).
    g = ctypes.CDLL("libgtk-4.so.1")
    if not hasattr(g, "gtk_at_spi_socket_get_type"):
        print("brez-vticnice"); sys.exit(0)
    o = ctypes.CDLL("libgobject-2.0.so.0")
    g.gtk_accessible_get_type.restype = g.gtk_at_spi_socket_get_type.restype = ctypes.c_size_t
    o.g_type_class_ref.restype = o.g_type_interface_peek.restype = ctypes.c_void_p
    o.g_type_class_ref.argtypes = [ctypes.c_size_t]
    o.g_type_interface_peek.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    m = (ctypes.c_void_p * 6).from_address(
        o.g_type_interface_peek(o.g_type_class_ref(g.gtk_at_spi_socket_get_type()), g.gtk_accessible_get_type()))
    if m[4]:
        print("ze-polno"); sys.exit(0)   # GTK ze ima starsa: nic ne brisemo, da ne lazno pricakujemo praznega mesta
    m[5] = None
    from core import gtk_popravki
    print("popravljeno", gtk_popravki.vticnica_dostopnosti(), "mesto", "polno" if m[4] else "prazno", flush=True)
    sys.exit(0)
if sys.argv[2] in ("s", "ss"):
    from core import gtk_popravki
    print("popravljeno", gtk_popravki.vticnica_dostopnosti(), flush=True)
    print("skrbnik", type(gtk_popravki._brez_starsa).__name__, flush=True)
if sys.argv[2] == "ss":
    print("drugic", gtk_popravki.vticnica_dostopnosti(), flush=True)     # ponovni klic ne pise in ne pade
if sys.argv[2] in ("s", "ss") and gtk_popravki._brez_starsa is not None:
    # Klic skozi vstavljeno mesto tabele, neodvisno od vodila dostopnosti (v CI vticnice ni mogoce ustvariti).
    _g, _o = ctypes.CDLL("libgtk-4.so.1"), ctypes.CDLL("libgobject-2.0.so.0")
    _g.gtk_accessible_get_type.restype = _g.gtk_at_spi_socket_get_type.restype = ctypes.c_size_t
    _o.g_type_class_ref.restype = _o.g_type_interface_peek.restype = ctypes.c_void_p
    _o.g_type_class_ref.argtypes = [ctypes.c_size_t]
    _o.g_type_interface_peek.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    _m = (ctypes.c_void_p * 5).from_address(
        _o.g_type_interface_peek(_o.g_type_class_ref(_g.gtk_at_spi_socket_get_type()), _g.gtk_accessible_get_type()))
    print("klic", ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p)(_m[4])(None), flush=True)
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
        nacin = popravek if isinstance(popravek, str) else ("s" if popravek else "n")
        return subprocess.run([sys.executable, "-I", "-c", OTROK, str(KOREN), nacin],
                              capture_output=True, text=True, timeout=60)

    def test_s_popravkom_brez_sesutja(self):
        r = self._pozeni(True)
        if "brez-vticnice" in r.stdout:
            self.skipTest("GTK brez GtkAtSpiSocket")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("mesto polno", r.stdout)      # po popravku ima vticnica funkcijo za starsa (tudi brez vodila)
        if "popravljeno True" in r.stdout:
            self.assertIn("klic None", r.stdout)    # vstavljena funkcija je klicljiva in vrne NULL (tudi v CI)
            self.assertIn("skrbnik int", r.stdout)  # naslov mmap, ne ctypes (ta umre z interpreterjem)
        if "brez-vodila" in r.stdout:
            self.skipTest("brez vodila dostopnosti: pot skozi GTK (gtk_accessible_get_accessible_parent) ni izvedena")
        self.assertIn("stars None", r.stdout)

    def test_brez_popravka_gtk_414_pade(self):
        """Dokaz, da je popravek potreben: brez njega GTK 4.14 pade (novejsi GTK ne - takrat preskok)."""
        r = self._pozeni(True)
        if "popravljeno False" in r.stdout or "brez-vticnice" in r.stdout:
            self.skipTest("ta GTK ima get_accessible_parent sam")
        b = self._pozeni(False)
        self.assertIn("mesto prazno", b.stdout)
        if "brez-vodila" in b.stdout:
            self.skipTest("brez vodila dostopnosti: sesutje brez popravka ni izvedeno (mesto je dokazano prazno)")
        self.assertEqual(b.returncode, -11, b.stdout + b.stderr)

    def test_neznana_postavitev_brez_pisanja(self):
        """Prazno mesto prvega otroka = neznana tabela: popravek vrne False in mesta starsa ne zapolni."""
        r = self._pozeni("p")
        if "brez-vticnice" in r.stdout or "ze-polno" in r.stdout:
            self.skipTest("GTK brez GtkAtSpiSocket ali ze ima get_accessible_parent")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("popravljeno False mesto prazno", r.stdout)

    def test_ponovni_klic_je_varen(self):
        """Control v procesu Safeer OS poklice popravek drugic: mesto je polno, drugi klic vrne False."""
        r = self._pozeni("ss")
        if "brez-vticnice" in r.stdout or "popravljeno False" in r.stdout:
            self.skipTest("popravek na tem GTK ni vstavljen")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("drugic False", r.stdout)
        self.assertIn("mesto polno", r.stdout)
        self.assertIn("skrbnik int", r.stdout)


class SkrbnikNiPython(unittest.TestCase):
    """Strojni ukaz vrne NULL in ne vstopi v interpreter (prezivi Py_Finalize, ctypes ne)."""

    def test_klic_vrne_null(self):
        sys.path.insert(0, str(KOREN))
        from core import gtk_popravki
        naslov = gtk_popravki._naslov_skrbnika()
        if naslov is None:
            self.skipTest("na tej arhitekturi ni strojnega skrbnika")
        self.assertIsInstance(naslov, int)
        klic = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p)(naslov)
        self.assertIsNone(klic(None))
        self.assertIsNone(klic(ctypes.c_void_p(1)))


class OsPopraviObZagonu(unittest.TestCase):
    #: Vsak proces z WebKitom: (datoteka, razred aplikacije). Samostojna brskalnik in Control nista v procesu Safeer OS.
    PROCESI = (("safeer_os.py", "class SafeerOS(Gtk.Application)"),
               ("safeer_brskalnik.py", "class SafeerBrskalnik(Gtk.Application)"),
               ("safeer_control.py", "class SafeerControl(_OSNOVA)"))

    def test_vsi_procesi_popravijo_ob_zagonu(self):
        for datoteka, razred in self.PROCESI:
            with self.subTest(datoteka):
                src = (KOREN / datoteka).read_text(encoding="utf-8")
                self.assertEqual(src.count("gtk_popravki.vticnica_dostopnosti()"), 1)
                i = src.index("from gi.repository import WebKit as WebKit2")
                k = src.index("zasebni_webkit.preveri_nas_webkit(WebKit2)")
                j = src.index("gtk_popravki.vticnica_dostopnosti()")
                self.assertLess(i, k)
                self.assertLess(k, j)
                self.assertLess(j, src.index(razred))
                # takoj za preverbo WebKita: vmes samo uvoz modula in komentar, nobene druge kode
                vmes = [v for v in src[k:j].splitlines()[1:] if v.strip() and not v.lstrip().startswith("#")]
                self.assertEqual(vmes, ["from core import gtk_popravki  # noqa: E402"])


if __name__ == "__main__":
    unittest.main()
