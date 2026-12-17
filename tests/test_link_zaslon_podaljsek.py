"""Dodatni zaslon na zahtevo gledalca (lastnik 17. 12. 2026: »Uporabnik naj ima moznost ali uporabi zaslon tv kot dodatni
zaslon računalnika ali vidim isto kot na monitorju«).

screen.start z "extend": true prizge navidezni monitor (Safeer OS, evdi) za to napravo; neuspeh vrne kodo brez tihega
zrcaljenja. Ob screen.stop in ob novi seji drugega nacina se monitor, ki ga je prizgala seja, ugasne; monitor, ki ga je
uporabnik sam podaljsal v Safeer OS, ostane."""
import threading
import time
import unittest
from unittest import mock

from core import link_daljinec, link_zaslon


class _Os:
    """Namesto SafeerOS._navidezni_zaslon: belezi klice in nastavi podaljsek kot pravi."""

    def __init__(self, izid=None):
        self.klici = []
        self.izid = izid if izid is not None else {"ok": True, "aktiven": True, "izhod": "DVI-I-1-1"}

    def __call__(self, dejanje, naprava=""):
        self.klici.append((dejanje, naprava))
        if dejanje == "vklop" and self.izid.get("ok"):
            link_zaslon.nastavi_podaljsan(naprava, self.izid["izhod"])
        if dejanje == "izklop":
            link_zaslon.nastavi_podaljsan()
        return dict(self.izid) if dejanje == "vklop" else {"ok": True}


class _Lazni:
    def __init__(self):
        self.klici, self.ustavljen = [], 0

    def na_voljo(self):
        return {"dovoljeno": True, "mozno": True, "ffmpeg": True}

    def zacni(self, *a, **k):
        self.klici.append((a, k))
        izhod = link_zaslon.izhod_za_napravo(a[0])
        return {"port": 1, "screen": "desktop", "extended": bool(izhod and izhod == link_zaslon._PODALJSAN.get("izhod"))}

    def ustavi(self, *a, **k):
        self.ustavljen += 1

    def sme_ustaviti(self, *a):
        return True


def _pocakaj(izidi, rok=3.0):
    konec = time.monotonic() + rok
    while not izidi and time.monotonic() < konec:
        time.sleep(0.01)
    return izidi[-1]


class Podaljsek(unittest.TestCase):
    def setUp(self):
        link_zaslon.nastavi_podaljsan()
        self.os = _Os()
        p = mock.patch.object(link_zaslon, "PODALJSEK", self.os)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(link_zaslon.nastavi_podaljsan)

    def _start(self, zaslon, parametri):
        izidi = []
        link_daljinec.izvedi_control("screen.start", parametri, lambda u: None, izidi.append,
                                     posiljatelj="tv", zaslon=zaslon)
        return _pocakaj(izidi)

    def test_extend_prizge_monitor_za_napravo(self):
        z = _Lazni()
        izid = self._start(z, {"screen": "desktop", "extend": True})
        self.assertTrue(izid["ok"], izid)
        self.assertEqual(self.os.klici, [("vklop", "tv")])
        self.assertTrue(izid["data"].get("extended", False))

    def test_neuspeh_vrne_kodo_brez_seje(self):
        for koda in ("ni_modula", "ni_knjiznice", "ni_monitorja"):
            self.os.izid = {"ok": False, "koda": koda}
            z = _Lazni()
            izid = self._start(z, {"screen": "desktop", "extend": True})
            self.assertFalse(izid["ok"])
            self.assertEqual(izid["code"], koda)
            self.assertEqual(z.klici, [], "brez tihega zrcaljenja")

    def test_brez_safeer_os_ni_podaljsanja(self):
        with mock.patch.object(link_zaslon, "PODALJSEK", None):
            z = _Lazni()
            izid = self._start(z, {"screen": "desktop", "extend": True})
        self.assertFalse(izid["ok"])
        self.assertEqual(izid["code"], "ni_podaljsanja")
        self.assertEqual(z.klici, [])

    def test_extend_samo_true(self):
        z = _Lazni()
        izid = self._start(z, {"screen": "desktop", "extend": "da"})
        self.assertTrue(izid["ok"])
        self.assertEqual(self.os.klici, [])
        self.assertFalse(izid["data"].get("extended", False))

    def test_stop_pospravi_monitor_seje(self):
        z = _Lazni()
        self._start(z, {"screen": "desktop", "extend": True})
        izidi = []
        link_daljinec.izvedi_control("screen.stop", {}, lambda u: None, izidi.append, posiljatelj="tv", zaslon=z)
        self.assertTrue(izidi[-1]["ok"])
        self.assertEqual(self.os.klici[-1], ("izklop", ""))
        self.assertEqual(link_zaslon._PODALJSAN, {})

    def test_preklop_na_monitor_pospravi_in_zrcali(self):
        z = _Lazni()
        self._start(z, {"screen": "desktop", "extend": True})
        izid = self._start(z, {"screen": "desktop"})
        self.assertTrue(izid["ok"])
        self.assertEqual(self.os.klici, [("vklop", "tv"), ("izklop", "")])
        self.assertFalse(izid["data"].get("extended", False))

    def test_podaljsek_uporabnika_ostane(self):
        link_zaslon.nastavi_podaljsan("tv", "DVI-I-1-1")      # uporabnik v Safeer OS: »Podaljšaj na TV«
        z = _Lazni()
        self._start(z, {"screen": "desktop"})
        izidi = []
        link_daljinec.izvedi_control("screen.stop", {}, lambda u: None, izidi.append, posiljatelj="tv", zaslon=z)
        self.assertEqual(self.os.klici, [])
        self.assertEqual(link_zaslon._PODALJSAN.get("izhod"), "DVI-I-1-1")

    def test_uporabnik_prevzame_podaljsek_seje(self):
        z = _Lazni()
        self._start(z, {"screen": "desktop", "extend": True})
        link_zaslon.nastavi_podaljsan("tv", "DVI-I-1-1")      # uporabnik v pladnju podaljsa sam
        self._start(z, {"screen": "desktop"})
        self.assertEqual(self.os.klici, [("vklop", "tv")])

    def test_neuspela_seja_pospravi_podaljsek(self):
        z = _Lazni()
        z.zacni = mock.Mock(side_effect=RuntimeError("Tega zaslona ni mogoce zajeti"))
        izid = self._start(z, {"screen": "desktop", "extend": True})
        self.assertEqual(izid["code"], "ni_zajema")
        self.assertEqual(self.os.klici, [("vklop", "tv"), ("izklop", "")])

    def _pocasen_vklop(self):
        """Vklop, ki caka na dogodek (evdi do 8 s): vmes pride naslednji ukaz."""
        vklop_tece, naprej = threading.Event(), threading.Event()
        izvirni = self.os.__call__

        def os_klic(dejanje, naprava=""):
            if dejanje == "vklop":
                vklop_tece.set()
                naprej.wait(3)
            return izvirni(dejanje, naprava)
        link_zaslon.PODALJSEK = os_klic
        return vklop_tece, naprej

    def test_stop_med_vklopom_ne_zacne_seje(self):
        vklop_tece, naprej = self._pocasen_vklop()
        z = _Lazni()
        izidi = []
        link_daljinec.izvedi_control("screen.start", {"screen": "desktop", "extend": True}, lambda u: None,
                                     izidi.append, posiljatelj="tv", zaslon=z)
        self.assertTrue(vklop_tece.wait(3))
        stop = []
        link_daljinec.izvedi_control("screen.stop", {}, lambda u: None, stop.append, posiljatelj="tv", zaslon=z)
        naprej.set()
        izid = _pocakaj(izidi)
        self.assertFalse(izid["ok"])
        self.assertEqual(izid["code"], "preklicano")
        self.assertEqual(z.klici, [], "seja se po stopu ne sme zaceti")
        self.assertEqual(self.os.klici, [("vklop", "tv"), ("izklop", "")])
        self.assertEqual(link_zaslon._PODALJSAN, {})

    def test_preklop_med_vklopom_obvelja_novejsi(self):
        vklop_tece, naprej = self._pocasen_vklop()
        z = _Lazni()
        izidi = []
        link_daljinec.izvedi_control("screen.start", {"screen": "desktop", "extend": True}, lambda u: None,
                                     izidi.append, posiljatelj="tv", zaslon=z)
        self.assertTrue(vklop_tece.wait(3))
        drugi = self._start(z, {"screen": "desktop"})
        self.assertTrue(drugi["ok"])
        naprej.set()
        self.assertEqual(_pocakaj(izidi)["code"], "preklicano")
        self.assertEqual(len(z.klici), 1, "samo novejsa (zrcalna) seja")
        self.assertEqual(link_zaslon._PODALJSAN, {})

    def test_tujega_podaljska_ne_vzame(self):
        link_zaslon.nastavi_podaljsan("telefon", "DVI-I-1-1")
        z = _Lazni()
        izid = self._start(z, {"screen": "desktop", "extend": True})
        self.assertEqual(izid["code"], "ni_podaljsanja")
        self.assertEqual(self.os.klici, [])
        self.assertEqual(link_zaslon._PODALJSAN.get("naprava"), "telefon")

    def test_uporabnikov_podaljsek_te_naprave_ostane_po_stopu(self):
        link_zaslon.nastavi_podaljsan("tv", "DVI-I-1-1")
        z = _Lazni()
        izid = self._start(z, {"screen": "desktop", "extend": True})
        self.assertTrue(izid["ok"])
        self.assertTrue(izid["data"].get("extended", False))
        izidi = []
        link_daljinec.izvedi_control("screen.stop", {}, lambda u: None, izidi.append, posiljatelj="tv", zaslon=z)
        self.assertEqual(self.os.klici, [])
        self.assertEqual(link_zaslon._PODALJSAN.get("izhod"), "DVI-I-1-1")

    def test_izjema_vrne_odgovor_in_pospravi(self):
        z = _Lazni()
        z.zacni = mock.Mock(side_effect=ValueError("nepricakovano"))
        izid = self._start(z, {"screen": "desktop", "extend": True})
        self.assertFalse(izid["ok"])
        self.assertEqual(self.os.klici, [("vklop", "tv"), ("izklop", "")])

    def test_izjema_os_vrne_odgovor(self):
        link_zaslon.PODALJSEK = mock.Mock(side_effect=OSError("evdi"))
        izid = self._start(_Lazni(), {"screen": "desktop", "extend": True})
        self.assertFalse(izid["ok"])

    def test_stop_odgovori_tudi_ob_napaki_izklopa(self):
        z = _Lazni()
        self._start(z, {"screen": "desktop", "extend": True})
        link_zaslon.PODALJSEK = mock.Mock(side_effect=OSError("evdi"))
        izidi = []
        link_daljinec.izvedi_control("screen.stop", {}, lambda u: None, izidi.append, posiljatelj="tv", zaslon=z)
        self.assertTrue(izidi[-1]["ok"])

    def test_napaka_po_odgovoru_ne_odgovori_dvakrat(self):
        izidi = []

        def koncaj(r):
            izidi.append(r)
            raise ValueError("prenos odgovora")     # napaka PO odgovoru
        link_daljinec.izvedi_control("screen.start", {"screen": "desktop", "extend": True}, lambda u: None,
                                     koncaj, posiljatelj="tv", zaslon=_Lazni())
        _pocakaj(izidi)
        time.sleep(0.2)
        self.assertEqual(len(izidi), 1)
        self.assertTrue(izidi[0]["ok"])

    def test_druga_naprava_ne_pospravi(self):
        z = _Lazni()
        self._start(z, {"screen": "desktop", "extend": True})
        izidi = []
        link_daljinec.izvedi_control("screen.stop", {}, lambda u: None, izidi.append, posiljatelj="telefon", zaslon=z)
        self.assertEqual(self.os.klici, [("vklop", "tv")])

    def test_brez_knjiznice_ni_oglasa(self):
        with mock.patch("core.navidezni_zaslon.modul_nalozen", return_value=True), \
                mock.patch("ctypes.util.find_library", return_value=None):
            self.assertFalse(link_zaslon.podaljsek_mozen())

    def test_mozen_samo_z_os_in_modulom(self):
        with mock.patch("core.navidezni_zaslon.modul_nalozen", return_value=True), \
                mock.patch("ctypes.util.find_library", return_value="libevdi.so.1"):
            self.assertTrue(link_zaslon.podaljsek_mozen())
            with mock.patch.object(link_zaslon, "PODALJSEK", None):
                self.assertFalse(link_zaslon.podaljsek_mozen())
        with mock.patch("core.navidezni_zaslon.modul_nalozen", return_value=False):
            self.assertFalse(link_zaslon.podaljsek_mozen())


class Zmoznost(unittest.TestCase):
    def test_screen_extend_v_registru_in_prijavi(self):
        import os
        from core import link_zmoznosti
        koren = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(koren, "core", "safeer_link.py"), encoding="utf-8") as f:
            self.assertIn('+ (["screen.extend"] if self.zaslon is not None and _podaljsek_mozen() else [])',
                          f.read())
        self.assertIn("screen.extend", link_zmoznosti.ZMOZNOSTI)
        with open(os.path.join(koren, "safeer_os.py"), encoding="utf-8") as f:
            self.assertIn("link_zaslon.PODALJSEK = self._navidezni_zaslon", f.read())
