"""Mikrofon v naslovni vrstici brskalnika Safeer OS (lastnik 17. 12. 2026: »Mikrofon v naslovni vrstici brskalnika
Safeer OS: začnem? (da«). Izgovorjeno gre po ISTI poti kot natipkano (core/os_splet._vnesi_naslov: naslov ali iskanje);
napake so vidne, nikoli tisina; prenos prepoznave samo po potrditvi."""
import json
import os
import tempfile
import unittest
from unittest import mock

from core import os_splet
from core.os_splet import BESEDILA, VdelaniSplet

KORENSKA = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Vnos:
    def __init__(self):
        self.besedilo, self.namig = "", ""

    def set_text(self, b):
        self.besedilo = b

    def get_text(self):
        return self.besedilo

    def set_placeholder_text(self, b):
        self.namig = b

    def grab_focus(self):
        self.fokus = True

    def select_region(self, a, b):
        self.izbrano = (a, b)

    def get_delegate(self):
        return mock.Mock(has_focus=lambda: getattr(self, "fokus", False))


class _GLib:
    def __init__(self):
        self.casovniki = []

    def idle_add(self, f, *a):
        f(*a)

    def timeout_add_seconds(self, s, f, *a):
        self.casovniki.append(f)
        return 1


def _splet():
    s = VdelaniSplet.__new__(VdelaniSplet)
    s.jezik = "sl"
    s.vnos = _Vnos()
    s.GLib = _GLib()
    s.mikrofon = mock.Mock()
    s._vnesi_naslov = mock.Mock()
    s._vprasaj = mock.Mock()
    s._glas = None
    s._osvezi_orodja = lambda: s.vnos.set_text("safeer.si")
    return s


class Izid(unittest.TestCase):
    def test_besedilo_se_vpise_in_caka_na_enter(self):
        # Pregled 17. 12.: glas iz okolice (TV, druga oseba) ne sme sam odpreti naslova; kot na namizju.
        s = _splet()
        s._glas_izid({"izid": "besedilo", "besedilo": "vreme ljubljana"})
        self.assertEqual(s.vnos.besedilo, "vreme ljubljana")
        self.assertEqual(s.vnos.izbrano, (0, -1))
        s._vnesi_naslov.assert_not_called()

    def test_casovnik_ne_povozi_novega_poslusanja(self):
        s = _splet()
        s._glas_izid({"izid": "ni_razumel", "besedilo": ""})
        s._glas = mock.Mock(stanje="poslusam")
        s._glas_stanje("poslusam")
        s.GLib.casovniki[0]()
        self.assertEqual(s.vnos.namig, BESEDILA["sl"]["glas_poslusam"])

    def test_esc_preklice_samo_med_poslusanjem(self):
        s = _splet()
        self.assertFalse(s._glas_preklici_ob("Escape"))
        s._glas = mock.Mock(stanje="poslusam")
        self.assertFalse(s._glas_preklici_ob("Return"))
        self.assertTrue(s._glas_preklici_ob("Escape"))
        s._glas.preklici.assert_called_once()
        s._glas = mock.Mock(stanje="")
        self.assertFalse(s._glas_preklici_ob("Escape"))

    def test_napaka_je_vidna_in_ne_odpre(self):
        for izid, kljuc in (("ni_razumel", "glas_ni_razumel"), ("mikrofon", "glas_mikrofon"),
                            ("omrezje", "glas_omrezje"), ("napaka", "glas_napaka")):
            s = _splet()
            s._glas_izid({"izid": izid, "besedilo": ""})
            self.assertEqual(s.vnos.namig, BESEDILA["sl"][kljuc])
            s._vnesi_naslov.assert_not_called()
            s.GLib.casovniki[0]()
            self.assertEqual(s.vnos.namig, BESEDILA["sl"]["naslov"], "namig se vrne")

    def test_preklic_tih(self):
        s = _splet()
        s._glas_izid({"izid": "preklic", "besedilo": ""})
        self.assertEqual(s.vnos.namig, "")
        s._vnesi_naslov.assert_not_called()

    def test_preklic_in_napaka_vrneta_naslov_strani(self):
        s = _splet()
        s.vnos.set_text("safeer.si")
        s._glas_stanje("poslusam")
        self.assertEqual(s.vnos.besedilo, "")
        s._glas_izid({"izid": "preklic", "besedilo": ""})
        self.assertEqual(s.vnos.besedilo, "safeer.si")
        s._glas_izid({"izid": "ni_razumel", "besedilo": ""})
        self.assertEqual(s.vnos.besedilo, "", "napaka je najprej vidna v polju")
        s.GLib.casovniki[-1]()
        self.assertEqual(s.vnos.besedilo, "safeer.si")
        s.vnos.set_text("")
        s.vnos.grab_focus()                           # uporabnik pise: naslova mu ne vrinemo
        s.GLib.casovniki[-1]()
        self.assertEqual(s.vnos.besedilo, "")

    def test_stanje_v_namigu(self):
        s = _splet()
        s._glas_stanje("poslusam")
        self.assertEqual(s.vnos.namig, BESEDILA["sl"]["glas_poslusam"])
        s.mikrofon.add_css_class.assert_called_with("poslusam")
        s._glas_stanje("")
        self.assertEqual(s.vnos.namig, BESEDILA["sl"]["naslov"])
        s.mikrofon.remove_css_class.assert_called_with("poslusam")


class Klik(unittest.TestCase):
    def test_brez_namestitve_vprasa_in_prenese_samo_po_da(self):
        s = _splet()
        s._glas = mock.Mock()
        s._glas.zacni.return_value = "potrebna_namestitev"
        s._glas.velikost_prenosa.return_value = 190_000_000
        s._glas_klik()
        s._glas.namesti.assert_not_called()
        naslov, opis, gumbi, ob_odgovoru = s._vprasaj.call_args[0][:4]
        self.assertIn("190", opis)
        ob_odgovoru(0)
        s._glas.namesti.assert_not_called()
        ob_odgovoru(1)
        s._glas.namesti.assert_called_once()


    def test_prenos_drugje_ni_tisina(self):
        s = _splet()
        s._glas = mock.Mock()
        s._glas.zacni.return_value = "namescam_drugje"
        s._glas_klik()
        self.assertEqual(s.vnos.namig, BESEDILA["sl"]["glas_namescam"])
        s._vprasaj.assert_not_called()


class Besedila(unittest.TestCase):
    def test_vsi_jeziki(self):
        for j in BESEDILA:
            for k in ("glas", "glas_poslusam", "glas_prepoznavam", "glas_namescam", "glas_prenos_naslov",
                      "glas_prenos_opis", "glas_prenesi", "glas_ni_razumel", "glas_omrezje", "glas_mikrofon",
                      "glas_napaka"):
                self.assertTrue(BESEDILA[j].get(k), (j, k))
            self.assertIn("{mb}", BESEDILA[j]["glas_prenos_opis"], j)


try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("WebKit", "6.0")
    from gi.repository import Gdk, Gio, GLib, Gtk, WebKit
except (ImportError, ValueError):
    WebKit = None


@unittest.skipUnless(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"), "potrebuje zaslon")
@unittest.skipUnless(WebKit, "potrebuje WebKitGTK 6.0")
class PraviKonstruktor(unittest.TestCase):
    """Drugi razredi konstruktor obidejo (__new__); tu se Splet res sestavi, z mikrofonom in brez njega."""

    def _splet(self, **k):
        Gtk.init()
        from core import config as _config
        mapa = tempfile.TemporaryDirectory(prefix="safeer-glas-")
        self.addCleanup(mapa.cleanup)
        datoteka = os.path.join(mapa.name, "settings.json")
        with open(datoteka, "w", encoding="utf-8") as f:
            json.dump({"doh_enabled": False, "easylist_enabled": False, "first_run_completed": True}, f)
        with mock.patch.object(_config, "CONFIG_DIR", mapa.name), mock.patch.object(_config, "CONFIG_FILE", datoteka):
            nastavitve = _config.ConfigManager()
        with mock.patch("core.threat_intel.skupna", side_effect=RuntimeError("brez vira groženj v preizkusu")):
            return VdelaniSplet(Gtk, Gdk, Gio, GLib, WebKit, KORENSKA, lambda: "sl", None, prvi_zavihek=False,
                                config=nastavitve, **k)

    def test_mikrofon_samo_kjer_govor_dela(self):
        self.assertIsNone(self._splet().mikrofon)
        govor = mock.Mock()
        govor.stanje.return_value = {"podprto": False}
        self.assertIsNone(self._splet(govor=govor).mikrofon)
        govor.stanje.return_value = {"podprto": True, "namesceno": True}
        govor.poslusaj.return_value = True
        s = self._splet(govor=govor)
        self.assertIsNotNone(s.mikrofon)
        s.mikrofon.emit("clicked")
        self.assertEqual(govor.poslusaj.call_args[0][0], "sl")
        govor.preklici.assert_not_called()
        s.mikrofon.emit("unmap")                      # vrstica ni vec vidna: mikrofon se ustavi
        govor.preklici.assert_called_once()

    def test_esc_na_gumbu_preklice(self):
        """Po kliku z misko je fokus na gumbu, ne v polju: Esc mora priti do preklica (neodvisni pregled 17. 12. 2026)."""
        govor = mock.Mock()
        govor.stanje.return_value = {"podprto": True, "namesceno": True}
        govor.poslusaj.return_value = True
        s = self._splet(govor=govor)
        s.mikrofon.emit("clicked")
        krmilniki = [k for k in s.mikrofon.observe_controllers() if isinstance(k, Gtk.EventControllerKey)]
        esc = [k.emit("key-pressed", Gdk.KEY_Escape, 9, Gdk.ModifierType(0)) for k in krmilniki]
        self.assertIn(True, esc)
        govor.preklici.assert_called_once()


class Napeljava(unittest.TestCase):
    def test_safeer_os_poda_govor_obema_brskalnikoma(self):
        with open(os.path.join(KORENSKA, "safeer_os.py"), encoding="utf-8") as f:
            vir = f.read()
        self.assertEqual(vir.count("govor=self.govor"), 2)
        self.assertIn("govor=None", open(os_splet.__file__, encoding="utf-8").read())


if __name__ == "__main__":
    unittest.main()
