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
        self.assertTrue(self._caka_izklop())
        self.assertEqual(link_zaslon._PODALJSAN, {})

    def _caka_izklop(self, rok=3.0):
        konec = time.monotonic() + rok
        while time.monotonic() < konec:
            if ("izklop", "") in self.os.klici:
                return True
            time.sleep(0.01)
        return False

    def test_izklop_ne_tece_v_klicoci_niti(self):
        """Izklop monitorja (xrandr, konec evdi) traja sekunde: stop in preklop ne smeta zamrzniti glavne niti."""
        z = _Lazni()
        for dejanje, parametri in (("screen.stop", {}), ("screen.start", {"screen": "desktop"})):
            self._start(z, {"screen": "desktop", "extend": True})
            niti = []
            pravi = self.os

            def belezi(d, naprava="", niti=niti, pravi=pravi):
                if d == "izklop":
                    niti.append(threading.current_thread())
                return pravi(d, naprava)
            izidi = []
            with mock.patch.object(link_zaslon, "PODALJSEK", belezi):
                link_daljinec.izvedi_control(dejanje, parametri, lambda u: None, izidi.append,
                                             posiljatelj="tv", zaslon=z)
                self.assertIsNot(_pocakaj(niti), threading.current_thread(), dejanje)
                self.assertTrue(_pocakaj(izidi)["ok"])

    def _pocasen_izklop(self, sekund=0.6):
        """Pravi izklop (xrandr, konec evdi) traja sekunde; PODALJSEK tece pod kljucavnico."""
        self.izklop_tece = threading.Event()
        pravi = self.os

        def pocasen(d, naprava=""):
            r = pravi(d, naprava)
            if d == "izklop":
                self.izklop_tece.set()
                time.sleep(sekund)
            return r
        p = mock.patch.object(link_zaslon, "PODALJSEK", pocasen)
        p.start()
        self.addCleanup(p.stop)

    def _ukaz(self, dejanje, parametri, z, naprava="tv"):
        izidi, t = [], time.monotonic()
        link_daljinec.izvedi_control(dejanje, parametri, lambda u: None, izidi.append, posiljatelj=naprava, zaslon=z)
        return izidi, time.monotonic() - t

    def test_stop_in_takoj_start_ne_ustavita_glavne_niti(self):
        """Ponovni pregled 17. 12. 2026: TV ob menjavi nacina poslje stop in takoj start; start je na glavni niti cakal
        na izklop monitorja in namizje je zamrznilo."""
        self._pocasen_izklop()
        for naprava in ("tv", "telefon"):
            z = _Lazni()
            self.izklop_tece.clear()
            self._start(z, {"screen": "desktop", "extend": True})
            _, trajanje = self._ukaz("screen.stop", {}, z)
            self.assertLess(trajanje, 0.3)
            self.assertTrue(self.izklop_tece.wait(3))
            izidi, trajanje = self._ukaz("screen.start", {"screen": "desktop"}, z, naprava)
            self.assertLess(trajanje, 0.3, naprava)
            self.assertTrue(_pocakaj(izidi)["ok"])

    def test_stop_med_cakanjem_na_izklop_ne_zacne_seje(self):
        """Start brez extend caka v niti na izklop, vmes pride stop: po potrjenem stopu se seja ne sme zaceti."""
        self._pocasen_izklop()
        z = _Lazni()
        self._start(z, {"screen": "desktop", "extend": True})
        izidi, _ = self._ukaz("screen.start", {"screen": "desktop"}, z)
        self.assertTrue(self.izklop_tece.wait(3))
        stop, _ = self._ukaz("screen.stop", {}, z)
        self.assertTrue(stop[-1]["ok"])
        self.assertEqual(_pocakaj(izidi)["code"], "preklicano")
        self.assertEqual(len(z.klici), 1)

    def test_druga_naprava_med_cakanjem_pove_prevzeto(self):
        """Gledalec kodo "preklicano" razume kot svoj preklic in molci: ob zahtevi druge naprave bi obvisel na »Povezujem«
        (seja TV, 17. 12. 2026). Velja za cakanje na izklop in za vklop dodatnega zaslona."""
        self._pocasen_izklop()
        z = _Lazni()
        self._start(z, {"screen": "desktop", "extend": True})
        izidi, _ = self._ukaz("screen.start", {"screen": "desktop"}, z)
        self.assertTrue(self.izklop_tece.wait(3))
        self._ukaz("screen.start", {"screen": "desktop"}, z, "telefon")
        izid = _pocakaj(izidi)
        self.assertEqual((izid["ok"], izid["code"]), (False, "prevzeto"))
        self.assertIn("druga naprava", izid["message"])
        with mock.patch.object(link_zaslon, "prizgi_podaljsek",
                               lambda n, st: (link_zaslon.nova_zahteva("telefon"), {"ok": False, "koda": "preklicano"})[1]):
            izidi, _ = self._ukaz("screen.start", {"screen": "desktop", "extend": True}, z)
            izid = _pocakaj(izidi)
        self.assertEqual(izid["code"], "prevzeto")
        self.assertIn("druga naprava", izid["message"])

    def test_stop_med_vklopom_po_tuji_seji(self):
        """Pred tem je gledal telefon (Zaslon si ga zapomni): stop TV med vklopom mora preklicati start TV, telefonove
        seje pa ne sme koncati. Naprava brez cakajocega starta se vedno dobi ni_seje."""
        z = _Lazni()
        z.sme_ustaviti = lambda naprava, *a: naprava == "telefon"
        vklop, naprej = threading.Event(), threading.Event()
        pravi = self.os

        def pocasen(d, naprava=""):
            if d == "vklop":
                vklop.set()
                naprej.wait(3)
            return pravi(d, naprava)
        with mock.patch.object(link_zaslon, "PODALJSEK", pocasen):
            izidi, _ = self._ukaz("screen.start", {"screen": "desktop", "extend": True}, z)
            self.assertTrue(vklop.wait(3))
            tuj, _ = self._ukaz("screen.stop", {}, z, "tablica")
            self.assertEqual(tuj[-1]["code"], "ni_seje")
            stop, _ = self._ukaz("screen.stop", {}, z)
            self.assertTrue(stop[-1]["ok"], stop)
            naprej.set()
            self.assertEqual(_pocakaj(izidi)["code"], "preklicano")
        self.assertEqual((z.klici, z.ustavljen), ([], 0))
        self.assertEqual(link_zaslon._PODALJSAN, {}, "monitor se ugasne")
        for _ in range(100):
            if not link_zaslon.zacetek_caka("tv"):
                break
            time.sleep(0.01)
        self.assertEqual(self._ukaz("screen.stop", {}, z)[0][-1]["code"], "ni_seje")

    def test_dva_hitra_starta_extend_monitorja_ne_izgubita(self):
        """Prvi start je zastarel, drugi iste naprave ze uporablja isti monitor: prvi ga ne sme ugasniti."""
        z = _Lazni()
        pravi, prvi = link_zaslon.prizgi_podaljsek, []

        def prizgi(naprava, zahteva):
            r = pravi(naprava, zahteva)
            if not prvi:
                prvi.append(zahteva)
                link_zaslon.nova_zahteva(naprava)      # drugi start iste naprave pride tik po vklopu
            return r
        with mock.patch.object(link_zaslon, "prizgi_podaljsek", prizgi):
            izid = self._start(z, {"screen": "desktop", "extend": True})
        self.assertEqual(izid["code"], "preklicano")
        self.assertEqual(self.os.klici, [("vklop", "tv")])

    def test_zahteva_druge_naprave_stopa_ne_preklice(self):
        """Pregled 17. 12. 2026: stop naprave A in takoj start naprave B - monitor A se mora ugasniti."""
        self.assertTrue(link_zaslon.prizgi_podaljsek("tv", link_zaslon.nova_zahteva("tv"))["ok"])
        stop = link_zaslon.nova_zahteva("tv")
        link_zaslon.nova_zahteva("telefon")
        self.assertTrue(link_zaslon.pospravi_podaljsek("tv", stop))
        self.assertEqual(self.os.klici[-1], ("izklop", ""))

    def test_star_preklop_novejsega_monitorja_ne_ugasne(self):
        z = _Lazni()
        star = link_zaslon.nova_zahteva("telefon")
        self._start(z, {"screen": "desktop", "extend": True})
        self.assertFalse(link_zaslon.pospravi_podaljsek(zahteva=star))
        self.assertEqual(self.os.klici, [("vklop", "tv")])
        with mock.patch.object(link_zaslon, "nova_zahteva", return_value=star):
            izid = self._start(z, {"screen": "desktop"})
        self.assertEqual(izid["code"], "preklicano")
        self.assertEqual(len(z.klici), 1, "stara zahteva ne zacne seje")

    def _konec_seje(self, z):
        """Prava nit seje, ki ji gledalec izgine (brez screen.stop)."""
        z._seja_st += 1
        z._naprava = "tv"
        with mock.patch.object(z, "_sprejmi", return_value=None):
            z._streci(mock.Mock(), None, ["ffmpeg", "-"], z._seja_st)

    def test_konec_seje_brez_stopa_ugasne_monitor(self):
        """Neodvisni pregled 17. 12. 2026: TV je izgubil omrezje, neviden monitor je ostal na namizju."""
        self.assertTrue(link_zaslon.prizgi_podaljsek("tv", link_zaslon.nova_zahteva())["ok"])
        with mock.patch.object(link_zaslon, "PODALJSEK_POCAKA_S", 0.05):
            self._konec_seje(link_zaslon.Zaslon(ffmpeg="ffmpeg", vklopljeno=True))
            self.assertTrue(self._caka_izklop())

    def test_ponovna_povezava_monitor_obdrzi(self):
        self.assertTrue(link_zaslon.prizgi_podaljsek("tv", link_zaslon.nova_zahteva())["ok"])
        z = link_zaslon.Zaslon(ffmpeg="ffmpeg", vklopljeno=True)
        with mock.patch.object(link_zaslon, "PODALJSEK_POCAKA_S", 0.3):
            self._konec_seje(z)
            link_zaslon.nova_zahteva("tv")              # gledalec se je povezal znova
            with z._kljucavnica:
                z._seja_st += 1
                z._povezan = True
            self.assertFalse(self._caka_izklop(1.0))

    def test_zavrnjena_tuja_zahteva_monitorja_ne_pusti(self):
        """Med cakanjem druga naprava dobi zavrnitev (monitor je zaseden): monitor se vseeno ugasne."""
        self.assertTrue(link_zaslon.prizgi_podaljsek("tv", link_zaslon.nova_zahteva())["ok"])
        with mock.patch.object(link_zaslon, "PODALJSEK_POCAKA_S", 0.2):
            self._konec_seje(link_zaslon.Zaslon(ffmpeg="ffmpeg", vklopljeno=True))
            self.assertFalse(link_zaslon.prizgi_podaljsek("telefon", link_zaslon.nova_zahteva("telefon"))["ok"])
            self.assertTrue(self._caka_izklop())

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
