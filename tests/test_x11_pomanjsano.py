"""Tiho obnovljen Splet se ne sme niti za hip pokazati (lastnik, 26. 12. 2026: »Popravi še kratek prikaz Spleta ob
posodobitvi«). Izmerjeno na X11/Muffin z GTK4: minimize() pred prikazom okno najprej pokaže, zahteva za pomanjšanje pa se
včasih izgubi. core/x11.prikazi_pomanjsano mu zato da prazno obliko, dokler ni res pomanjšano."""
import ctypes
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import gi
    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk
except (ImportError, ValueError):
    Gdk = None

from core import x11  # noqa: E402


@unittest.skipIf(Gdk is None, "GTK 4 ni na voljo")
class PrikaziPomanjsano(unittest.TestCase):
    def setUp(self):
        self.cas, self.tik, self.klici, self.stanje = 0.0, None, [], Gdk.ToplevelState(0)
        self.okno = mock.Mock(spec=["realize", "minimize", "maximize", "set_visible", "get_visible", "is_active",
                                        "get_decorated", "set_decorated"])
        self.okno.get_decorated.return_value = False
        self.okno.get_visible.return_value = True
        self.okno.is_active.return_value = False
        for ime in ("realize", "minimize", "maximize", "set_visible", "set_decorated"):
            getattr(self.okno, ime).side_effect = lambda *a, i=ime: self.klici.append((i, *a))
        self.povrsina = mock.Mock()
        self.povezava = mock.Mock()
        self.povezava.skrij_obliko.side_effect = lambda x, skrij: self.klici.append(("skrij", x, skrij))
        for zaplata in (mock.patch.object(x11, "povezava", return_value=self.povezava),
                        mock.patch.object(x11, "xid", return_value=7)):
            zaplata.start()
            self.addCleanup(zaplata.stop)
        self.povrsina.get_state.side_effect = lambda: self.stanje

    def pokazi(self, povrsina=True, **kw):
        glib = mock.Mock()
        glib.timeout_add.side_effect = lambda _ms, f: setattr(self, "tik", f) or 1
        with mock.patch.object(x11, "povrsina_x11", return_value=self.povrsina if povrsina else None):
            x11.prikazi_pomanjsano(self.okno, glib, **kw)

    def do(self, cas):
        """Tiki po 50 ms do casa; False, ko se je opazovanje koncalo."""
        while self.cas < cas:
            self.cas += 0.05
            if not self.tik():
                return False
        return True

    def skrito(self):
        return [k[2] for k in self.klici if k[0] == "skrij"][-1]

    def test_skrito_ze_pred_prikazom_in_vidno_sele_po_animaciji(self):
        self.pokazi()
        self.assertEqual(self.klici, [("realize",), ("skrij", 7, True), ("minimize",), ("maximize",), ("set_visible", True)])
        self.assertTrue(self.do(0.2))
        self.stanje = Gdk.ToplevelState.MINIMIZED
        self.assertTrue(self.do(0.6))
        self.assertTrue(self.skrito())              # animacija pomanjsanja se tece
        self.assertFalse(self.do(1.5))
        self.assertFalse(self.skrito())
        self.povrsina.minimize.assert_not_called()

    def test_izgubljena_zahteva_se_ponovi(self):
        self.pokazi()
        self.okno.is_active.return_value = True             # fokus je dal upravitelj oken, ne uporabnik
        self.assertTrue(self.do(0.7))
        self.assertEqual(self.povrsina.minimize.call_count, 2)
        self.assertTrue(self.skrito())

    def test_uporabnik_odpre_okno_prej(self):
        for opis in ("obnovljeno", "prekinjeno", "zaprto"):
            with self.subTest(opis):
                self.setUp()
                self.pokazi()
                self.do(0.1)
                if opis == "obnovljeno":
                    self.stanje = Gdk.ToplevelState.MINIMIZED
                    self.do(0.2)
                    self.stanje = Gdk.ToplevelState(0)
                elif opis == "prekinjeno":
                    x11.prekini_pomanjsano(self.okno)
                    self.assertFalse(self.skrito())  # takoj, ne sele ob naslednjem tiku
                else:
                    self.okno.get_visible.return_value = False
                self.assertFalse(self.do(self.cas + 0.05))
                self.assertFalse(self.skrito())
                self.povrsina.minimize.assert_not_called()

    def test_upravitelj_oken_ne_pomanjsa_okno_ne_ostane_nevidno(self):
        self.pokazi()
        self.assertFalse(self.do(10))
        self.assertLessEqual(self.cas, 4.2)
        self.assertFalse(self.skrito())

    def test_napaka_med_opazovanjem_okna_ne_pusti_nevidnega(self):
        self.pokazi()
        self.povrsina.get_state.side_effect = RuntimeError("povrsina je unicena")
        self.assertFalse(self.do(0.1))
        self.assertFalse(self.skrito())

    def test_okno_z_naslovno_vrstico_se_ne_pokaze_in_ne_poveca(self):
        """Obliko odjemalca narise upravitelj oken v svojem okvirju: brez okvirja ni cesa pokazati."""
        self.okno.get_decorated.return_value = True
        self.pokazi(povecaj=False)
        self.assertNotIn(("maximize",), self.klici)
        self.assertLess(self.klici.index(("set_decorated", False)), self.klici.index(("set_visible", True)))
        self.okno.get_decorated.return_value = False
        self.pokazi(povecaj=False)                          # ponovni klic okvirja ne pozabi
        x11.prekini_pomanjsano(self.okno)
        self.assertEqual(self.klici[-1], ("set_decorated", True))

    def test_brez_x11_brez_opazovanja(self):
        self.pokazi(povrsina=False)                         # Wayland stanja »pomanjsano« ne pove
        self.assertIsNone(self.tik)
        self.assertEqual(self.klici, [("realize",), ("minimize",), ("maximize",), ("set_visible", True)])

    def test_prekinitev_brez_opazovanja_ne_naredi_nic(self):
        x11.prekini_pomanjsano(self.okno)
        self.assertEqual(self.klici, [])


@unittest.skipIf(Gdk is None or not os.environ.get("DISPLAY"), "brez GTK 4 ali zaslona X")
class PravaOblika(unittest.TestCase):
    """Pravo okno: oblika je pred prikazom prazna, po prekinitvi spet cela (GTK-jeva prosojnost se ni vrnila)."""

    def test_oblika_okna(self):
        gi.require_version("Gtk", "4.0")
        from gi.repository import GLib, Gtk
        if not Gtk.init_check() or x11.povezava() is None:
            self.skipTest("GTK ne tece na X11")
        okno = Gtk.Window(default_width=200, default_height=100, decorated=False)
        self.addCleanup(okno.destroy)
        x11.prikazi_pomanjsano(okno, GLib)
        if not x11.xid(okno):
            self.skipTest("GTK ne tece na X11")
        self.assertEqual(self.oblika(okno), (1, 0))
        x11.prekini_pomanjsano(okno)
        oblikovano, sirina = self.oblika(okno)
        self.assertEqual(oblikovano, 0)
        self.assertGreater(sirina, 0)

    @staticmethod
    def oblika(okno):
        p, i = x11.povezava(), [ctypes.c_int() for _ in range(6)]
        u = [ctypes.c_uint() for _ in range(4)]
        ctypes.CDLL("libXext.so.6").XShapeQueryExtents(
            ctypes.c_void_p(p.dpy), ctypes.c_ulong(x11.xid(okno)), ctypes.byref(i[0]), ctypes.byref(i[1]),
            ctypes.byref(i[2]), ctypes.byref(u[0]), ctypes.byref(u[1]), ctypes.byref(i[3]), ctypes.byref(i[4]),
            ctypes.byref(i[5]), ctypes.byref(u[2]), ctypes.byref(u[3]))
        return i[0].value, u[0].value


if __name__ == "__main__":
    unittest.main()
