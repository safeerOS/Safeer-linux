"""Nova razlicica tece takoj po namestitvi (core/nova_razlicica.py; lastnik 18. 10. 2026: po `apt install` je stari
Safeer OS tekel se dneve). Spremljanje datoteke razlicice, cakanje na pravi trenutek, stanje in zagon nove razlicice."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

KOREN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOREN))
sys.path.insert(0, str(KOREN / "tests"))

from core import nova_razlicica as nr  # noqa: E402
from core.os_predvajalnik import Predvajalnik  # noqa: E402


try:
    from core import os_splet
except (ImportError, ValueError):
    os_splet = None


class LazniGLib:
    """Brez zanke: casovnike shranimo in jih sprozimo rocno."""

    def __init__(self):
        self.casovniki = {}
        self._n = 0

    def timeout_add_seconds(self, s, f):
        self._n += 1
        self.casovniki[self._n] = (s, f)
        return self._n

    def source_remove(self, n):
        self.casovniki.pop(n, None)


class Spremljanje(unittest.TestCase):
    """Pravi Gio.FileMonitor: dpkg zamenja datoteko s preimenovanjem iz .dpkg-new."""

    def setUp(self):
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
        self.Gio, self.GLib = Gio, GLib
        self._d = tempfile.TemporaryDirectory()
        self.mapa = Path(self._d.name) / "packaging"
        self.mapa.mkdir()
        self.pot = self.mapa / "VERSION_OS"
        self.pot.write_text("0.4.85\n")
        self.javljeno = []
        self.namescanje = [False]

    def tearDown(self):
        self._d.cleanup()

    def _spremljevalec(self):
        return nr.Spremljevalec(self.Gio, self.GLib, str(self.pot), "0.4.85", self.javljeno.append, zamik_s=1,
                                namescanje=lambda: self.namescanje[0])

    def _cakaj(self, s: float):
        konec = time.monotonic() + s
        kontekst = self.GLib.MainContext.default()
        while time.monotonic() < konec:
            kontekst.iteration(False)
            time.sleep(0.02)

    def _namesti(self, razlicica: str):
        nova = self.mapa / "VERSION_OS.dpkg-new"
        nova.write_text(razlicica + "\n")
        os.rename(nova, self.pot)

    def test_dpkg_zamenja_datoteko(self):
        s = self._spremljevalec()
        try:
            self._namesti("0.4.86")
            self._cakaj(3)
            self.assertEqual(self.javljeno, ["0.4.86"])
            # Ista razlicica se ne javi dvakrat; ista kot nasa sploh ne.
            self._namesti("0.4.86")
            self._cakaj(2.5)
            self.assertEqual(self.javljeno, ["0.4.86"])
        finally:
            s.ustavi()

    def test_caka_konec_namestitve_in_ne_ob_odstranitvi(self):
        s = self._spremljevalec()
        try:
            self.namescanje[0] = True
            self._namesti("0.4.87")
            self._cakaj(2.5)
            self.assertEqual(self.javljeno, [], "med dpkg se ne javi")
            self.namescanje[0] = False
            self._cakaj(2.5)
            self.assertEqual(self.javljeno, ["0.4.87"])
            self.pot.unlink()                     # odstranitev paketa: nic
            self._cakaj(2.5)
            self.assertEqual(self.javljeno, ["0.4.87"])
        finally:
            s.ustavi()

    def test_namescanje_iz_proc(self):
        with tempfile.TemporaryDirectory() as d:
            for pid, ime in (("12", "bash"), ("15", "dpkg"), ("x", "dpkg")):
                (Path(d) / pid).mkdir()
                (Path(d) / pid / "comm").write_text(ime + "\n")
            self.assertTrue(nr.namescanje_tece(d))
            (Path(d) / "15" / "comm").write_text("python3\n")
            self.assertFalse(nr.namescanje_tece(d))

    def test_stalni_cakalec_na_izklop_ni_namescanje(self):
        """Debian in Ubuntu: unattended-upgrade-shutdown tece ves cas in ima isto (skrajsano) ime kot prava posodobitev.
        Control zato nove razlicice ni nikoli javil in je po posodobitvi kazal belo okno (Toshiba, 26. 12. 2026)."""
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(os.path.join(d, "10"))
            for ukaz, tece in (("/usr/share/unattended-upgrades/unattended-upgrade-shutdown\0--wait-for-signal", False),
                               ("/usr/bin/unattended-upgrade", True)):
                for ime, vsebina in (("comm", "unattended-upgr\n"), ("cmdline", "/usr/bin/python3\0" + ukaz + "\0")):
                    with open(os.path.join(d, "10", ime), "w", encoding="utf-8") as f:
                        f.write(vsebina)
                self.assertIs(nr.namescanje_tece(d), tece, ukaz)
            os.remove(os.path.join(d, "10", "cmdline"))
            self.assertTrue(nr.namescanje_tece(d), "neznan ukaz: v dvomu se tece")
            # Cakalec ne sme skriti prave namestitve; njegovo ime v ukazu dpkg ni dovolj.
            for pid, comm, ukaz in (("10", "unattended-upgr", "/usr/bin/python3\0/x/unattended-upgrade-shutdown\0"),
                                    ("11", "dpkg", "dpkg\0-i\0unattended-upgrade-shutdown\0")):
                os.makedirs(os.path.join(d, pid), exist_ok=True)
                for ime, vsebina in (("comm", comm + "\n"), ("cmdline", ukaz)):
                    with open(os.path.join(d, pid, ime), "w", encoding="utf-8") as f:
                        f.write(vsebina)
            self.assertTrue(nr.namescanje_tece(d))


class Cakanje(unittest.TestCase):
    pravi_paketi = staticmethod(nr.paketi_nedokoncani)

    def setUp(self):
        p = mock.patch.object(nr, "paketi_nedokoncani", return_value="")     # ne stanje paketov tega racunalnika
        self.nedokoncani = p.start()
        self.addCleanup(p.stop)

    def _cakanje(self, zaposleno="", nedejaven=None, zaklenjeno=False, takoj=False):
        self.stanje = {"z": zaposleno, "n": nedejaven, "l": zaklenjeno}
        self.izvedeno = []
        self.obvestila = []
        self.glib = LazniGLib()
        return nr.Cakanje(self.glib, lambda: self.stanje["z"], lambda: self.stanje["n"], lambda: self.stanje["l"],
                          lambda: self.izvedeno.append(1), takoj=takoj, ob_cakanju=self.obvestila.append,
                          namescanje=lambda: self.stanje.get("i", False))

    def test_med_drugo_namestitvijo_se_ne_zazene_znova(self):
        """Nova razlicica caka na uporabnika, medtem apt zacne novo namestitev: zaklenjen zaslon ne sme zagnati napol nove."""
        c = self._cakanje(zaklenjeno=True, takoj=True)
        self.stanje["i"] = True
        c.zacni()
        self.assertEqual((self.izvedeno, c.razlog()), ([], "namestitev"))
        (_s, tik), = self.glib.casovniki.values()
        self.stanje["i"] = False
        tik()
        self.assertEqual(self.izvedeno, [1])

    def test_razlogi(self):
        c = self._cakanje(zaposleno="predvajanje")
        self.assertEqual(c.razlog(), "predvajanje")
        self.stanje["z"] = ""
        self.assertEqual(c.razlog(), "", "namizje ne pove nedejavnosti: takoj, ko nic ne tece")
        self.stanje["n"] = 30.0
        self.assertEqual(c.razlog(), "uporabnik")
        self.stanje["l"] = True
        self.assertEqual(c.razlog(), "", "zaklenjen zaslon")
        self.stanje["l"], self.stanje["n"] = False, float(nr.NEDEJAVEN_S)
        self.assertEqual(c.razlog(), "")
        c = self._cakanje(nedejaven=1.0, takoj=lambda: True)
        self.assertEqual(c.razlog(), "", "posodobitev iz Safeer OS ne caka na nedejavnost")
        c = self._cakanje(zaposleno="klic", takoj=True)
        self.assertEqual(c.razlog(), "klic", "klica ne prekine niti posodobitev iz Safeer OS")

    def test_pocaka_in_izvede_enkrat(self):
        c = self._cakanje(zaposleno="prenos")
        c.zacni()
        self.assertEqual(self.izvedeno, [])
        self.assertEqual(self.obvestila, ["prenos"])
        (_s, tik), = self.glib.casovniki.values()
        self.stanje["z"] = "predvajanje"
        self.assertTrue(tik())
        self.assertEqual(self.obvestila, ["prenos"], "obvestilo samo enkrat")
        self.stanje["z"] = ""
        self.assertFalse(tik())
        self.assertEqual(self.izvedeno, [1])
        self.assertFalse(tik())
        self.assertEqual(self.izvedeno, [1])

    def test_gumb_med_namestitvijo_pocaka_na_konec(self):
        """Gumb preskoci zaposlenost, namestitve nikoli; vec klikov ima en sam casovnik. Prenosa po namestitvi ne prekine sam
        (lahko je ze drug), ampak znova ponudi gumb."""
        c = self._cakanje(zaposleno="prenos")
        self.stanje["i"] = True
        c.zdaj()
        self.assertEqual(self.obvestila[-1:], ["namestitev"], "klik ima viden odziv")
        self.stanje["i"] = False
        self.assertTrue(list(self.glib.casovniki.values())[0][1]())
        self.assertEqual((self.izvedeno, self.obvestila), ([], ["namestitev", "prenos"]))
        c.zdaj()
        self.assertEqual(self.izvedeno, [1])
        c = self._cakanje()
        self.stanje["i"] = True
        c.zacni()
        for _ in range(40):
            c.zdaj()
        self.assertEqual((self.izvedeno, len(self.glib.casovniki)), ([], 1))
        (_s, tik), = self.glib.casovniki.values()
        for _ in range(500):
            self.assertTrue(tik())
        self.stanje.update(i=False, z="prenos")
        self.assertTrue(tik())
        self.stanje.update(z="", n=1.0)
        self.assertFalse(tik())
        self.assertEqual(self.izvedeno, [1], "zahteva ne caka na nedejavnost")

    def test_vrzel_med_zagoni_dpkg(self):
        """Synaptic, aptitude in PackageKit zazenejo dpkg veckrat: en pogled lahko pade v vrzel med njimi."""
        for zagon, cisti in (("zdaj", 1), ("zacni", 2)):
            with self.subTest(zagon):
                c = self._cakanje()
                pogledi = iter([False] * cisti)
                c._namescanje = lambda p=pogledi: next(p, True)
                getattr(c, zagon)()
                self.assertEqual((self.izvedeno, c.razlog_zadnji), ([], "namestitev"))

    def test_razpakiran_paket_ni_pripravljen(self):
        """Med zagonoma dpkg (kavlji, debconf) procesa ni, paket Safeer pa je razpakiran in se ne nastavljen."""
        with tempfile.TemporaryDirectory() as d:
            pot = os.path.join(d, "status")
            self.assertEqual(self.pravi_paketi(pot), "")
            for ime, stanje, nedokoncan in (("safeer-webkit", "unpacked", "unpacked"), ("vim", "unpacked", ""),
                                            ("safeer-os", "half-installed", "half-installed"),
                                            ("safeer-os", "installed", ""), ("safeer-os", "half-configured", "")):
                with open(pot, "w", encoding="utf-8") as f:
                    f.write("Package: bash\nStatus: install ok installed\n\nPackage: %s\nStatus: install ok %s\n" % (ime, stanje))
                self.assertEqual(self.pravi_paketi(pot), nedokoncan, (ime, stanje))
            with mock.patch("builtins.open") as odpri:
                self.assertEqual(self.pravi_paketi(pot), "")
            odpri.assert_not_called()               # nespremenjenega seznama (vec MB) ne beremo ob vsakem pogledu
            # Prekinjen dpkg stanja se ni prepisal v status, ampak ga ima v updates/ (poznejsa datoteka velja).
            os.mkdir(os.path.join(d, "updates"))
            for i, (stanje, izid) in enumerate((("half-installed", "half-installed"), ("unpacked", "unpacked"), ("installed", ""))):
                with open(os.path.join(d, "updates", "%04d" % i), "w", encoding="utf-8") as f:
                    f.write("Package: safeer-os\nStatus: install ok %s\n" % stanje)
                self.assertEqual(self.pravi_paketi(pot), izid, stanje)
            with open(os.path.join(d, "updates", "tmp.i"), "w", encoding="utf-8") as f:
                f.write("Package: safeer-os\nStatus: install ok half-installed\n")
            self.assertEqual(self.pravi_paketi(pot), "", "nedopisan zapis, ki ga prezre tudi dpkg")
        self.nedokoncani.return_value = "unpacked"
        for zagon in ("zdaj", "zacni"):
            c = self._cakanje()
            getattr(c, zagon)()
            self.assertEqual((self.izvedeno, c.namestitev()), ([], True), zagon)

    def test_obticala_namestitev_ne_ustavi_za_vedno(self):
        """Prekinjena namestitev pusti paket »unpacked« brez procesa: cakamo omejen cas, glavna zanka vmes ne spi."""
        self.nedokoncani.return_value = "unpacked"
        with mock.patch.object(nr.time, "monotonic", side_effect=lambda: self.ura), mock.patch.object(nr.time, "sleep") as spi:
            self.ura = 100.0
            c = self._cakanje()
            c.zdaj()
            (_s, tik), = self.glib.casovniki.values()
            self.ura += nr.NEDOKONCANO_S - 1
            self.assertTrue(tik())
            self.stanje["i"] = True                 # nova namestitev: rok tece znova od njenega konca
            self.assertTrue(tik())
            self.stanje["i"] = False
            self.ura += 5
            self.assertTrue(tik())
            self.assertEqual((self.izvedeno, spi.call_count), ([], 0))
            self.ura += nr.NEDOKONCANO_S
            self.assertFalse(tik())
            self.assertEqual(self.izvedeno, [1])

    def test_rok_stare_vrzeli_ne_velja_za_drugo_namestitev(self):
        with mock.patch.object(nr.time, "monotonic", side_effect=lambda: self.ura), mock.patch.object(nr.time, "sleep"):
            self.ura = 100.0
            c = self._cakanje(zaposleno="prenos")
            c.zacni()                                       # obvestilo z gumbom je ze prislo
            (_s, tik), = self.glib.casovniki.values()
            self.nedokoncani.return_value, self.stanje["z"] = "unpacked", ""
            tik()
            self.nedokoncani.return_value, self.stanje["z"] = "", "prenos"      # koncana; program je nato zaposlen
            tik()
            self.ura += nr.NEDOKONCANO_S * 5
            self.nedokoncani.return_value, self.stanje["z"] = "unpacked", ""    # vrzel druge namestitve
            tik()
            self.assertEqual(self.izvedeno, [])

    def test_napol_razpakiran_paket_samo_na_zahtevo(self):
        """half-installed: datoteke so lahko mesane; delujocega programa ne zamenjamo sami, gumb pa deluje."""
        self.nedokoncani.return_value = "half-installed"
        with mock.patch.object(nr.time, "monotonic", side_effect=lambda: self.ura), mock.patch.object(nr.time, "sleep") as spi:
            self.ura = 100.0
            c = self._cakanje(zaklenjeno=True)
            c.zacni()
            (_s, tik), = self.glib.casovniki.values()
            self.ura += nr.NEDOKONCANO_S + 1
            for _ in range(20):
                self.assertTrue(tik())
            self.assertEqual((self.izvedeno, self.obvestila, c.namestitev()), ([], ["namestitev", "nedokoncano"], False))
            naslov, besedilo, gumbi = nr.sporocilo(c, "sl", "Safeer OS", "2")
            self.assertEqual((naslov, len(gumbi)), ("Namestitev programa Safeer OS ni dokončana", 1))
            self.assertIn("safeer.si", besedilo)       # apt -f install paketa brez vira ne popravi
            c.zahtevaj()                    # odpiranje okna ni odlocitev za zagon napol razpakirane razlicice
            self.assertEqual(self.izvedeno, [])
            self.assertEqual(spi.call_count, 0, "cakanje brez konca ne sme ustavljati glavne zanke")
            c.zdaj()
            self.assertEqual(self.izvedeno, [1])

    def test_obvestilo_z_gumbom_pride_enkrat(self):
        """Ob namestitvi in prenosu hkrati je prvo obvestilo brez gumba; po namestitvi pride se eno, z gumbom."""
        for tiho, pricakovano in ((False, ["prenos", "prenos"]), (True, ["prenos"])):
            c = self._cakanje(zaposleno="prenos")
            self.stanje["i"] = True
            c.zacni(tiho=tiho)
            (_s, tik), = self.glib.casovniki.values()
            for i in (False, True, False, True, False):
                self.stanje["i"] = i
                tik()
            self.assertEqual(self.obvestila, pricakovano, tiho)

    def test_sporocilo_pove_da_namestitev_caka(self):
        c = self._cakanje(zaposleno="prenos")
        naslov, besedilo, gumbi = nr.sporocilo(c, "sl", "Safeer OS", "2")
        self.assertEqual((naslov, len(gumbi)), ("Safeer OS 2 je nameščen", 1))
        self.stanje["i"] = True
        naslov, besedilo, gumbi = nr.sporocilo(c, "sl", "Safeer OS", "2")
        self.assertEqual((naslov, gumbi), ("Safeer OS se posodablja", []))
        self.assertIn("terminal", besedilo)

    def test_tiho_ob_kliku_nato_obvesti_o_novem_razlogu(self):
        c = self._cakanje()
        self.stanje["i"] = True
        c.zacni(tiho=True)
        self.assertEqual(self.obvestila, [], "klik ze ima pogovorno okno")
        self.stanje.update(i=False, z="prenos")
        list(self.glib.casovniki.values())[0][1]()
        self.assertEqual(self.obvestila, ["prenos"], "po namestitvi caka na prenos: zdaj je gumb koristen")

    def test_odprt_synaptic_ni_namestitev(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "10"))
            for ime, tece in (("synaptic", False), ("aptitude", False), ("dpkg", True), ("apt-get", True)):
                with open(os.path.join(d, "10", "comm"), "w", encoding="utf-8") as f:
                    f.write(ime + "\n")
                self.assertIs(nr.namescanje_tece(d), tece, ime)

    def test_takoj_brez_cakanja_in_gumb(self):
        c = self._cakanje()
        c.zacni()
        self.assertEqual(self.izvedeno, [1])
        self.assertEqual(self.glib.casovniki, {})
        c = self._cakanje(zaposleno="predvajanje")
        c.zacni()
        c.zdaj()
        self.assertEqual(self.izvedeno, [1])
        self.assertEqual(self.glib.casovniki, {})


class Stanje(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory()
        self.okolje = mock.patch.dict(os.environ, {"SAFEER_NOVA_RAZLICICA_MAPA": os.path.join(self._d.name, "m")})
        self.okolje.start()

    def tearDown(self):
        self.okolje.stop()
        self._d.cleanup()

    def test_shrani_preberi_izbrise(self):
        self.assertTrue(nr.shrani_stanje("safeer-os", {"v": "0.4.86", "splet": ["https://a.si/"]}))
        pot = Path(nr.pot_stanja("safeer-os"))
        self.assertEqual(stat.S_IMODE(pot.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(pot.parent.stat().st_mode), 0o700)
        self.assertEqual(nr.preberi_stanje("safeer-os", "0.4.86")["splet"], ["https://a.si/"])
        self.assertFalse(pot.exists())
        self.assertEqual(nr.preberi_stanje("safeer-os", "0.4.86"), {})

    def test_ne_sledi_povezavi_in_ne_bere_tuje_zapisljive(self):
        """Neodvisni pregled 19. 10. 2026: stanje (zavihki, predvajanje) se prebere samo iz nase navadne datoteke."""
        nr.shrani_stanje("safeer-os", {"v": "0.4.86", "splet": ["https://a.si/"]})
        pot = Path(nr.pot_stanja("safeer-os"))
        drugje = Path(self._d.name) / "podtaknjeno.json"
        drugje.write_text(pot.read_text().replace("https://a.si/", "https://napad.example/"))
        pot.unlink()
        pot.symlink_to(drugje)
        self.assertEqual(nr.preberi_stanje("safeer-os", "0.4.86"), {}, "simbolni povezavi ne sledimo")
        self.assertFalse(pot.is_symlink(), "povezava se pospravi")
        self.assertTrue(drugje.exists(), "cilj povezave ostane nedotaknjen")
        nr.shrani_stanje("safeer-os", {"v": "0.4.86", "splet": ["https://a.si/"]})
        os.chmod(pot, 0o666)
        self.assertEqual(nr.preberi_stanje("safeer-os", "0.4.86"), {}, "datoteke, ki jo lahko pisejo drugi, ne beremo")

    def test_vsak_program_svojo_datoteko(self):
        """E2E 18. 10. 2026: vgrajeni Control je prebral (in izbrisal) stanje Safeer OS, ko sta imela isto pot."""
        nr.shrani_stanje("safeer-os", {"v": "0.4.86", "splet": ["https://a.si/"]})
        self.assertEqual(nr.preberi_stanje("safeer-control", "2.1.83"), {})
        self.assertEqual(nr.preberi_stanje("safeer-os", "0.4.86")["splet"], ["https://a.si/"])

    def test_staro_ali_druga_razlicica(self):
        nr.shrani_stanje("safeer-os", {"v": "0.4.86"})
        self.assertEqual(nr.preberi_stanje("safeer-os", "0.4.87"), {})
        nr.shrani_stanje("safeer-os", {"v": "0.4.86"})
        pot = Path(nr.pot_stanja("safeer-os"))
        d = json.loads(pot.read_text())
        d["cas"] -= nr.STANJE_VELJA_S + 1
        pot.write_text(json.dumps(d))
        self.assertEqual(nr.preberi_stanje("safeer-os", "0.4.86"), {})

    def test_zavihki_in_lokalni_medij(self):
        def splet(*uri):
            return SimpleNamespace(zavihki=[{"pogled": SimpleNamespace(get_uri=lambda u=u: u)} for u in uri])
        self.assertEqual(nr.zavihki([None, splet("https://a.si/", "file:///usr/lib/safeer-os/ui/splet.html", "about:blank"),
                                     splet("http://b.si/x?y=1", "https://a.si/")]),
                         ["https://a.si/", "http://b.si/x?y=1"])
        datoteka = Path(self._d.name) / "film v.mkv"
        datoteka.write_bytes(b"x")
        self.assertEqual(nr.lokalni_medij(datoteka.as_uri()), str(datoteka))
        self.assertEqual(nr.lokalni_medij(str(datoteka)), str(datoteka))
        self.assertEqual(nr.lokalni_medij("http://192.168.1.5:8096/Videos/1/stream?api_key=x"), "")
        self.assertEqual(nr.lokalni_medij("file:///ni/te/datoteke.mkv"), "")

    def test_velja_samo_namescen_paket(self):
        self.assertTrue(nr.velja("/usr/lib/safeer-os", {}))
        self.assertFalse(nr.velja("/usr/lib/safeer-os", {"FLATPAK_ID": "x"}))
        self.assertFalse(nr.velja("/tmp/.mount_x/usr/lib/safeer-os", {"APPIMAGE": "/a"}))
        self.assertFalse(nr.velja(str(KOREN), {}))


class Pogledi(unittest.TestCase):
    def test_zvok_in_klic_v_oknih(self):
        NONE = object()

        class WebView:
            def __init__(self, zvok=False, kamera=False):
                self._z, self._k = zvok, kamera
                self.otroci = []

            def is_playing_audio(self):
                return self._z

            def get_camera_capture_state(self):
                return "aktivno" if self._k else NONE

            def get_microphone_capture_state(self):
                return NONE

            def get_display_capture_state(self):
                return NONE

            def get_first_child(self):
                return None

            def get_next_sibling(self):
                return getattr(self, "brat", None)

        class Skatla(WebView):
            def __init__(self, *otroci):
                super().__init__()
                self.otroci = list(otroci)
                for a, b in zip(self.otroci, self.otroci[1:]):
                    a.brat = b

            def get_first_child(self):
                return self.otroci[0] if self.otroci else None

        WebKit = SimpleNamespace(WebView=type("Pravi", (), {}), MediaCaptureState=SimpleNamespace(NONE=NONE))
        # Samo pravi razred WebView steje: zamenjamo ga z nasim.
        WebKit.WebView = WebView
        Gtk = SimpleNamespace(Window=SimpleNamespace(list_toplevels=lambda: []))
        okno = Skatla(Skatla(), Skatla(Skatla(WebView())))
        self.assertEqual(nr.zaposlenost_pogledov(Gtk, WebKit, [okno]), "")
        okno = Skatla(Skatla(WebView()), Skatla(Skatla(WebView(zvok=True))))
        self.assertEqual(nr.zaposlenost_pogledov(Gtk, WebKit, [okno]), "predvajanje")
        okno = Skatla(Skatla(WebView(zvok=True)), Skatla(WebView(kamera=True)))
        self.assertEqual(nr.zaposlenost_pogledov(Gtk, WebKit, [okno]), "klic")


class Predvajanje(unittest.TestCase):
    """Obnova ustavljenega predvajanja: nalozi v premoru (brez zvoka) in skoci na shranjeni polozaj."""

    def test_v_premoru(self):
        from test_os_predvajalnik import Element
        element = Element()
        gst = SimpleNamespace(ElementFactory=SimpleNamespace(make=lambda *_: element),
                              State=SimpleNamespace(NULL="null", PLAYING="playing", PAUSED="paused"),
                              StateChangeReturn=SimpleNamespace(FAILURE="failure"),
                              Format=SimpleNamespace(TIME="time"), SECOND=1_000_000_000, CLOCK_TIME_NONE=2**64 - 1,
                              SeekFlags=SimpleNamespace(FLUSH=1, KEY_UNIT=2),
                              MessageType=SimpleNamespace(EOS="eos", ERROR="error", ASYNC_DONE="async_done"))
        p = Predvajalnik(gst)
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        film, drugi = Path(d.name) / "film.mkv", Path(d.name) / "drugi.mkv"
        film.write_bytes(b"x")
        drugi.write_bytes(b"x")
        p.dodaj(film.as_uri(), predvajaj=True, vrsta="video", naslov="Film", zacetek=95, v_premoru=True)
        self.assertEqual(p.stanje, "premor")
        self.assertNotIn("playing", element.stanja)
        self.assertEqual(element.stanja[-1], "paused")
        self.assertTrue(p.poskusi_nadaljevati())
        self.assertEqual(element.skoki[-1][2], 95 * 1_000_000_000)
        p.premor()                                  # uporabnik pritisne predvajaj
        self.assertEqual(p.stanje, "predvaja")
        p.dodaj(drugi.as_uri(), predvajaj=True)
        self.assertEqual(element.stanja[-1], "playing", "brez v_premoru kot prej")


class ZagonNoveRazlicice(unittest.TestCase):
    def test_pod_zaganjalnikom_koda_75(self):
        with mock.patch.dict(os.environ, {"SAFEER_OS_NADZOR": str(os.getppid())}):
            self.assertEqual(nr.znova("SAFEER_OS_NADZOR", "/ni/skripte.py", ["--delovna"]), nr.KODA_ZNOVA)

    def test_brez_zaganjalnika_exec_nove_kode(self):
        with tempfile.TemporaryDirectory() as d:
            nova = Path(d) / "nova.py"
            nova.write_text("import sys\nprint('NOVA', sys.argv[1:])\n")
            koda = ("import sys; sys.path.insert(0, %r)\n"
                    "from core import nova_razlicica as nr\n"
                    "nr.znova('SAFEER_OS_NADZOR', %r, ['--magnet', 'magnet:?xt=1', '--delovna', '--okno'])\n"
                    "print('STARA SE NI KONCALA')\n" % (str(KOREN), str(nova)))
            okolje = {k: v for k, v in os.environ.items() if k != "SAFEER_OS_NADZOR"}
            r = subprocess.run([sys.executable, "-c", koda], capture_output=True, text=True, env=okolje, timeout=60)
        self.assertEqual(r.stdout.strip(), "NOVA ['--delovna', '--okno']", r.stderr)

    def _zaganjalnik(self, ime_zaganjalnika, mapa_lib, skripta, program, argumenti):
        d = tempfile.mkdtemp(prefix="safeer-nova-")
        app = Path(d) / "lib" / mapa_lib
        (app / "core").mkdir(parents=True)
        (Path(d) / "bin").mkdir()
        (app / skripta).write_text(program)
        (app / "core" / "__init__.py").write_text("")
        (app / "core" / "os_stabilnost.py").write_text("def zabelezi_sesutje(*a, **k):\n    return 1\n")
        # --delovna gre pod varuha procesov (core/varuh_procesov.py), ki koda 75 obravnava enako kot zanka zaganjalnika.
        (app / "core" / "varuh_procesov.py").write_text((KOREN / "core" / "varuh_procesov.py").read_text())
        zag = Path(d) / "bin" / mapa_lib
        zag.write_text((KOREN / "packaging" / ime_zaganjalnika).read_text())
        zag.chmod(0o755)
        (Path(d) / "run").mkdir(mode=0o700)
        okolje = dict(os.environ, XDG_CACHE_HOME=str(Path(d) / "cache"), PYTHON=sys.executable,
                      SAFEER_OS_BREZ_FLATPAKA="1", SAFEER_OS_BREZ_OBSEGA="1", XDG_RUNTIME_DIR=str(Path(d) / "run"))
        r = subprocess.run(["bash", str(zag), *argumenti], capture_output=True, text=True, timeout=120, env=okolje)
        return r, app

    PROGRAM = ("import os, sys\n"
               "if '--vrni-mint' in sys.argv[1:]:\n    raise SystemExit(0)\n"
               "p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'zagoni')\n"
               "open(p, 'a').write(' '.join(sys.argv[1:]) + '|' + os.environ.get('%s', '') + '|' + str(os.getppid()) + chr(10))\n"
               "n = len(open(p).read().splitlines())\n"
               "raise SystemExit(75 if n == 1 else 0)\n")

    def test_zaganjalnik_os_zazene_novega(self):
        r, app = self._zaganjalnik("safeer-os-launcher", "safeer-os", "safeer_os.py", self.PROGRAM % "SAFEER_OS_NADZOR",
                                   ["--delovna", "--magnet", "magnet:?xt=urn:btih:1"])
        self.assertEqual(r.returncode, 0, r.stderr)
        zagoni = (app / "zagoni").read_text().splitlines()
        self.assertEqual(len(zagoni), 2)
        self.assertTrue(zagoni[0].startswith("--delovna --magnet magnet:?xt=urn:btih:1|"))
        self.assertTrue(zagoni[1].startswith("--delovna|"), zagoni[1])     # enkratni ukaz se ne ponovi
        for vrstica in zagoni:
            _arg, nadzor, stars = vrstica.split("|")
            self.assertEqual(nadzor, stars, "zaganjalnik (za --delovna varuh procesov) je stars in to pove")

    def test_zaganjalnik_os_zazene_novega_brez_varuha(self):
        """Drugi nacini (Safeer Player, okno) ostanejo v zanki zaganjalnika - koda 75 zazene nov zaganjalnik."""
        r, app = self._zaganjalnik("safeer-os-launcher", "safeer-os", "safeer_os.py", self.PROGRAM % "SAFEER_OS_NADZOR",
                                   ["--predvajalnik"])
        self.assertEqual(r.returncode, 0, r.stderr)
        zagoni = (app / "zagoni").read_text().splitlines()
        self.assertEqual([z.split("|")[0] for z in zagoni], ["--predvajalnik", "--predvajalnik"])
        for vrstica in zagoni:
            _arg, nadzor, stars = vrstica.split("|")
            self.assertEqual(nadzor, stars)

    def test_zaganjalnik_control_zazene_novega(self):
        r, app = self._zaganjalnik("safeer-control-launcher", "safeer-control", "safeer_control.py",
                                   self.PROGRAM % "SAFEER_CONTROL_NADZOR", ["--ozadje"])
        self.assertEqual(r.returncode, 0, r.stderr)
        zagoni = (app / "zagoni").read_text().splitlines()
        self.assertEqual([z.split("|")[0] for z in zagoni], ["--ozadje", "--ozadje"])


class ShraniInObnovi(unittest.TestCase):
    """Safeer OS pred koncem shrani zavihke Spleta in predvajanje; nova razlicica jih obnovi (ustavljeno ostane ustavljeno)."""

    def setUp(self):
        self._d = tempfile.TemporaryDirectory()
        self.okolje = mock.patch.dict(os.environ, {"SAFEER_NOVA_RAZLICICA_MAPA": os.path.join(self._d.name, "m")})
        self.okolje.start()
        import safeer_os
        self.os_ = safeer_os
        p = mock.patch.object(nr, "beri", return_value="")      # razlicica iz _app(), ne iz packaging/VERSION_OS tega drevesa
        p.start()
        self.addCleanup(p.stop)
        self.film = Path(self._d.name) / "film.mkv"
        self.film.write_bytes(b"x")

    def tearDown(self):
        self.okolje.stop()
        self._d.cleanup()

    def _app(self, stanje_predvajalnika):
        servis = SimpleNamespace(trenutna=SimpleNamespace(uri=self.film.as_uri(), naslov="Film", vrsta="video"),
                                 stanje=stanje_predvajalnika, podatki=lambda: {"pozicija": 754.6, "trajanje": 5400})
        zavihek = {"pogled": SimpleNamespace(get_uri=lambda: "https://www.24ur.com/")}
        # Odprta okna Safeer OS (lupina v svojem procesu: obnova tudi po sesutju) - Zapiski odprti, Nastavitve skrite.
        okna = {"zapiski": (SimpleNamespace(get_visible=lambda: True, get_surface=lambda: None), None),
                "nastavitve": (SimpleNamespace(get_visible=lambda: False), None)}
        app = mock.Mock(_ponovni_zagon=False, _koncano=False, _nova_razlicica="0.4.86", _medijski_predvajalnik=servis,
                        _spletni=SimpleNamespace(zavihki=[zavihek]), _spletni_namizje=None, okna_razdelkov=okna,
                        okno_predvajalnik=None, okno=None, _zavihki_cakajo=None,
                        _plosca_spleta=SimpleNamespace(get_visible=lambda: True, get_surface=lambda: None))
        # Pravo zbiranje stanja (skupno za novo razlicico in obnovo po sesutju pod varuhom).
        app._stanje_za_obnovo = lambda **kw: self.os_.SafeerOS._stanje_za_obnovo(app, **kw)
        return app

    def test_shrani_konca_in_obnovi_ustavljeno(self):
        app = self._app("premor")
        self.os_.SafeerOS._znova_v_novo(app)
        self.assertTrue(app._ponovni_zagon)
        app._koncaj.assert_called_once()
        app._shrani_medijski_napredek.assert_called_once()        # »Nadaljuj z ogledom« dobi zadnji polozaj
        nova = mock.Mock(_spletni=None, _spletni_namizje=None, okna_razdelkov={"zapiski": (mock.Mock(), None)})
        with mock.patch.object(self.os_, "RAZLICICA", "0.4.86"):
            self.os_.SafeerOS._obnovi_po_novi_razlicici(nova)
        nova._splet.assert_called_once_with("https://www.24ur.com/", True, tiho=False)    # Splet je bil spredaj
        nova._odpri_okno_razdelka.assert_called_once_with("zapiski", pomanjsano=False)
        args, kw = nova._predvajaj_neposredno.call_args
        self.assertEqual(args[0], self.film.as_uri())
        self.assertEqual((kw["zacetek"], kw["v_premoru"], kw["prikazi"], kw["vrsta"]), (754, True, False, "video"))

    def test_pomanjsano_okno_ostane_pomanjsano(self):
        """Zivo 25. 12. 2026: pomanjsana Sporocila so se po posodobitvi odprla cez namizje in zakrila zadetke lupe."""
        app = self._app("premor")
        pomanjsano = self.os_.Gdk.ToplevelState.MINIMIZED
        app.okna_razdelkov["zapiski"] = (SimpleNamespace(
            get_visible=lambda: True, get_surface=lambda: SimpleNamespace(get_state=lambda: pomanjsano)), None)
        self.os_.SafeerOS._znova_v_novo(app)
        nova = mock.Mock(_spletni=None, _spletni_namizje=None, okna_razdelkov={"zapiski": (mock.Mock(), None)})
        with mock.patch.object(self.os_, "RAZLICICA", "0.4.86"):
            self.os_.SafeerOS._obnovi_po_novi_razlicici(nova)
        nova._odpri_okno_razdelka.assert_called_once_with("zapiski", pomanjsano=True)

    def test_stanje_starejse_razlicice_odpre_okno_pomanjsano(self):
        """Zivo 25. 12. 2026: 1.0.149 seznama pomanjsanih ne zapise; pomanjsana Sporocila so se po posodobitvi na novo
        razlicico se enkrat odprla cez namizje. Brez podatka je mirno namizje: obnovljena okna cakajo pomanjsana."""
        from core import nova_razlicica
        nova_razlicica.shrani_stanje("safeer-os", {"iz": "0.4.110", "pid": 1, "splet": [], "v": "0.4.86",
                                                   "okna": ["zapiski", "predvajalnik"]})
        nova = mock.Mock(_spletni=None, _spletni_namizje=None, okna_razdelkov={"zapiski": (mock.Mock(), None)})
        with mock.patch.object(self.os_, "RAZLICICA", "0.4.86"):
            self.os_.SafeerOS._obnovi_po_novi_razlicici(nova)
        nova._odpri_okno_razdelka.assert_called_once_with("zapiski", pomanjsano=True)
        nova._odpri_predvajalnik.assert_called_once_with(pomanjsano=True)      # Medijski center (Safeer Player) enako

    def test_splet_ki_ni_bil_spredaj_se_obnovi_tiho(self):
        """Pomanjsan Splet in Splet v glavnem oknu z drugim razdelkom: zavihki nazaj brez prikaza v ospredju."""
        pomanjsano = self.os_.Gdk.ToplevelState.MINIMIZED
        app = self._app("premor")
        app._plosca_spleta = SimpleNamespace(get_visible=lambda: True,
                                             get_surface=lambda: SimpleNamespace(get_state=lambda: pomanjsano))
        self.os_.SafeerOS._znova_v_novo(app)
        nova = mock.Mock(_spletni=None, _spletni_namizje=None, okna_razdelkov={"zapiski": (mock.Mock(), None)})
        with mock.patch.object(self.os_, "RAZLICICA", "0.4.86"):
            self.os_.SafeerOS._obnovi_po_novi_razlicici(nova)
        nova._splet.assert_called_once_with("https://www.24ur.com/", True, tiho=True)
        nova._plosca_spleta.minimize.assert_not_called()          # odlocitev pade v _splet, pred prikazom okna

    def test_zaprt_splet_zavihke_obdrzi_in_ostane_zaprt(self):
        """Zaprta plosca zavihke se drzi (sprosti jih po 10 minutah): posnetek jih ohrani, po obnovi ostane zaprta."""
        app = self._app("premor")
        app._spletni = None
        zavihek = {"pogled": SimpleNamespace(get_uri=lambda: "https://a.example/")}
        app._spletni_namizje = SimpleNamespace(zavihki=[zavihek])
        app._plosca_spleta = SimpleNamespace(get_visible=lambda: False)
        self.os_.SafeerOS._znova_v_novo(app)
        nova = mock.Mock(_spletni=None, _spletni_namizje=None, okna_razdelkov={"zapiski": (mock.Mock(), None)})
        with mock.patch.object(self.os_, "RAZLICICA", "0.4.86"):
            self.os_.SafeerOS._obnovi_po_novi_razlicici(nova)
        nova._splet.assert_called_once_with("https://a.example/", True, tiho="zaprt")

    def test_zaprt_samo_ce_so_vsi_zavihki_v_zaprti_plosci(self):
        """Skrita plosca brez zavihkov (kanali Sporocil, lupa) ali Splet v pomanjsanem glavnem oknu: ne v zaprto."""
        def splet(*naslovi):
            return SimpleNamespace(zavihki=[{"pogled": SimpleNamespace(get_uri=lambda u=u: u)} for u in naslovi])

        pomanjsano = self.os_.Gdk.ToplevelState.MINIMIZED
        povrsina = SimpleNamespace(get_state=lambda: pomanjsano)
        for plosca, glavni, zaprt in (([], ["https://a.example/"], False), (["https://b.example/"], [], True),
                                      (["https://b.example/"], ["https://a.example/"], False), ([], [], False)):
            app = self._app("premor")
            app._spletni, app._spletni_namizje = splet(*glavni), splet(*plosca)
            app._plosca_spleta = SimpleNamespace(get_visible=lambda: False)
            app.okno = SimpleNamespace(get_visible=lambda: True, get_surface=lambda: povrsina)
            app._spletni_nacin = True
            oznake = self.os_.SafeerOS._stanje_za_obnovo(app)["pomanjsana"]
            self.assertIn("splet", oznake)
            self.assertEqual("splet-zaprt" in oznake, zaprt, (plosca, glavni))

    def test_dovoli_zavihki_zaprte_plosce_ob_glavnem_oknu_ne_gredo_v_stanje(self):
        """Zavihki zaprte plosce in pomanjsanega glavnega okna: pri »dovoli« se zaprti ne obnovijo (lahko bi igrali)."""
        def splet(uri):
            return SimpleNamespace(zavihki=[{"pogled": SimpleNamespace(get_uri=lambda: uri)}])

        povrsina = SimpleNamespace(get_state=lambda: self.os_.Gdk.ToplevelState.MINIMIZED)
        for nastavitev, naslovi in (("dovoli", ["https://a.example/"]),
                                    ("", ["https://a.example/", "https://b.example/"])):
            app = self._app("premor")
            app._spletni, app._spletni_namizje = splet("https://a.example/"), splet("https://b.example/")
            app._plosca_spleta = SimpleNamespace(get_visible=lambda: False)
            app.okno = SimpleNamespace(get_visible=lambda: True, get_surface=lambda: povrsina)
            app._spletni_nacin = True
            app._config_spleta = lambda: {"samodejno_predvajanje": nastavitev}
            self.assertEqual(self.os_.SafeerOS._stanje_za_obnovo(app)["splet"], naslovi, nastavitev)

    def test_dovoli_vidna_plosca_zavihek_vseeno_dobi(self):
        """Uporabnik je plosco po zagonu ze sam odprl: ni vec nevidna, zato zavihek dobi tudi pri »dovoli«."""
        lazna = mock.MagicMock()
        lazna._peskovnik_na_voljo.return_value = True
        lazna._plosca_spleta.get_visible.return_value = True
        lazna._config_spleta.return_value = {"samodejno_predvajanje": "dovoli"}
        with mock.patch.object(self.os_, "x11"):
            self.os_.SafeerOS._splet_na_namizju(lazna, "https://www.24ur.com/", tiho="zaprt")
        lazna._spletni_namizje.odpri_povezavo.assert_called_once_with("https://www.24ur.com/")

    def test_tiho_obnovljena_plosca_ima_velikost_in_monitor(self):
        lazna = mock.MagicMock()
        lazna._peskovnik_na_voljo.return_value = True
        lazna._plosca_spleta.get_visible.return_value = False
        lazna._delovno_obmocje.return_value = SimpleNamespace(x=1920, y=0, width=1600, height=900)
        with mock.patch.object(self.os_, "x11") as x:
            self.os_.SafeerOS._splet_na_namizju(lazna, "https://www.24ur.com/", tiho=True)
        lazna._plosca_spleta.set_default_size.assert_called_once_with(1600, 900)
        x.premakni.assert_called_once_with(lazna._plosca_spleta, 1920, 0)

    def test_dovoli_zaprt_splet_ne_gre_v_nevidno_glavno_okno(self):
        for nastavitev, klicev in (("dovoli", 0), ("", 1)):
            lazna = mock.MagicMock()
            lazna.okno.get_visible.return_value = True
            lazna._config_spleta.return_value = {"samodejno_predvajanje": nastavitev}
            self.os_.SafeerOS._splet(lazna, "https://www.24ur.com/", True, tiho="zaprt")
            self.assertEqual(lazna._spletni.odpri_povezavo.call_count, klicev, nastavitev)

    def test_drugi_casovnik_sprostitve_ne_nastane(self):
        lazna = mock.MagicMock()
        lazna._peskovnik_na_voljo.return_value = True
        lazna._config_spleta.return_value = {}
        lazna._plosca_spleta.get_visible.return_value = False
        lazna._sprosti_splet_id = 7
        with mock.patch.object(self.os_, "x11"), mock.patch.object(self.os_.GLib, "timeout_add_seconds") as cas:
            self.os_.SafeerOS._splet_na_namizju(lazna, "https://www.24ur.com/", tiho="zaprt")
        cas.assert_not_called()

    def test_prehodna_odpoved_peskovnika_tihih_zavihkov_ne_izgubi(self):
        app = self._app("premor")
        app._spletni_nacin = False
        app._plosca_spleta = SimpleNamespace(get_visible=lambda: False)
        self.os_.SafeerOS._znova_v_novo(app)
        nova = mock.Mock(_spletni=None, _spletni_namizje=None)
        nova._peskovnik_na_voljo.return_value = False
        with mock.patch.object(self.os_, "RAZLICICA", "0.4.86"), \
                mock.patch.object(self.os_.GLib, "timeout_add_seconds") as cas:
            self.os_.SafeerOS._obnovi_po_novi_razlicici(nova)
        nova._splet.assert_not_called()
        nova._peskovnik_na_voljo.return_value = True
        self.assertGreater(cas.call_args.args[0], self.os_.PESKOVNIK_PONOVNO_S)     # prej bi preverba vrnila staro
        self.assertFalse(cas.call_args.args[1]())       # enkratni ponovni poskus
        nova._splet.assert_called_once_with("https://www.24ur.com/", True, tiho=True)

    def test_pomanjsano_okno_se_odpre_brez_prikaza(self):
        """Okno razdelka in Safeer Player: nic v ospredje; okno, ki ga je uporabnik ze odprl, ostane, kot je."""
        for vidno in (False, True):
            lazna = mock.MagicMock()
            okno = lazna.okno_predvajalnik
            okno.get_visible.return_value = vidno
            lazna.okna_razdelkov = {"zapiski": (okno, None)}
            with mock.patch.object(self.os_, "x11") as x, mock.patch.object(self.os_, "_v_ospredje") as ospredje:
                self.os_.SafeerOS._odpri_okno_razdelka(lazna, "zapiski", pomanjsano=True)
                self.os_.SafeerOS._odpri_predvajalnik(lazna, pomanjsano=True)
            ospredje.assert_not_called()
            okno.maximize.assert_not_called()
            self.assertEqual([k.kwargs.get("povecaj", True) for k in x.prikazi_pomanjsano.call_args_list],
                             [] if vidno else [False, True])

    def test_novo_pomanjsano_okno_se_ustvari_brez_prikaza(self):
        """Po posodobitvi okna se ni: nastane skrito, pokaze ga samo x11.prikazi_pomanjsano."""
        for ime in ("zapiski", "predvajalnik"):
            for pomanjsano in (True, False):
                lazna = mock.MagicMock(okna_razdelkov={}, okno_predvajalnik=None, posnetek="")
                lazna._delovno_obmocje.return_value = SimpleNamespace(x=0, y=0, width=1600, height=900)
                with mock.patch.object(self.os_, "x11") as x, mock.patch.object(self.os_, "Gtk") as gtk, \
                        mock.patch.object(self.os_, "GLib"), mock.patch.object(self.os_, "_v_ospredje"), \
                        mock.patch.object(self.os_, "_razred_okna"), mock.patch.object(self.os_, "_tipke"):
                    okno = gtk.ApplicationWindow.return_value
                    okno.get_visible.return_value = False
                    if ime == "zapiski":
                        self.os_.SafeerOS._odpri_okno_razdelka(lazna, ime, pomanjsano=pomanjsano)
                    else:
                        self.os_.SafeerOS._ustvari_predvajalnik(lazna, pomanjsano=pomanjsano)
                self.assertEqual(okno.set_visible.called, not pomanjsano, ime)
                self.assertEqual(x.prikazi_pomanjsano.called, pomanjsano, ime)

    def test_uporabnik_odpre_okno_med_tihim_prikazom(self):
        okno = mock.Mock()
        with mock.patch.object(self.os_, "x11") as x, mock.patch.object(self.os_, "_cas_dogodka", return_value=1):
            self.os_._v_ospredje(okno)
        x.prekini_pomanjsano.assert_called_once_with(okno)

    def test_obnovljen_zavihek_ne_zamenja_uporabnikovega(self):
        """Uporabnik je pred obnovo sam odprl Splet: njegov zavihek ostane izbran; med obnovljenimi ostane zadnji."""
        class Splet:
            def __init__(self, aktivni):
                self.aktivni = aktivni
            def trenutni(self):
                return self.aktivni
            def izberi(self, p):
                self.aktivni = p
            def odpri_povezavo(self, naslov):
                if self.aktivni is None or self.aktivni.naslov:
                    self.aktivni = SimpleNamespace(naslov=naslov)
                self.aktivni.naslov = naslov
                self.zadnji = self.aktivni
                return True
        for prvi, pricakovan in ((SimpleNamespace(naslov="https://moj.example/"), "https://moj.example/"),
                                 (SimpleNamespace(naslov=""), "https://b.example/"), (None, "https://b.example/")):
            for glavno, spredaj in ((True, True), (True, False), (False, True), (False, False)):
                app = self._app("premor")
                app._spletni.zavihki = [{"pogled": SimpleNamespace(get_uri=lambda u=u: u)}
                                        for u in ("https://a.example/", "https://b.example/")]
                if not spredaj:
                    app._spletni_nacin, app._plosca_spleta = False, None
                self.os_.SafeerOS._znova_v_novo(app)
                splet = Splet(prvi and SimpleNamespace(naslov=prvi.naslov))
                lazna = mock.MagicMock(_spletni=splet, _spletni_namizje=None if glavno else splet, _zavihki_cakajo=None)
                lazna.okno.get_visible.return_value = glavno
                for ime in ("_splet", "_splet_na_namizju"):
                    setattr(lazna, ime, lambda *a, f=getattr(self.os_.SafeerOS, ime), l=lazna, **kw: f(l, *a, **kw))
                with mock.patch.object(self.os_, "x11"), mock.patch.object(self.os_, "RAZLICICA", "0.4.86"), \
                        mock.patch("core.os_splet._prost", lambda _s, p: p is not None and not p.naslov):
                    self.os_.SafeerOS._obnovi_po_novi_razlicici(lazna)
                self.assertEqual(splet.zadnji.naslov, "https://b.example/")
                self.assertEqual(splet.aktivni.naslov, pricakovan, (glavno, spredaj))

    def test_napaka_ob_izbiri_zavihka_ne_ustavi_obnove(self):
        """Predvajanje in ostali zavihki se obnovijo tudi, ce izbrani zavihek odpove."""
        for ime in ("trenutni", "izberi"):
            app = self._app("premor")
            self.os_.SafeerOS._znova_v_novo(app)
            splet = mock.Mock(**{ime + ".side_effect": RuntimeError("zavihek")})
            nova = mock.Mock(_spletni=splet, _spletni_namizje=None)
            with mock.patch.object(self.os_, "RAZLICICA", "0.4.86"), mock.patch("core.os_splet._prost", return_value=False):
                self.os_.SafeerOS._obnovi_po_novi_razlicici(nova)
            nova._splet.assert_called_once()
            nova._predvajaj_neposredno.assert_called_once()

    def test_odpoved_peskovnika_ob_obnovi_v_ospredju_ima_ponovni_poskus(self):
        """Prej so sli vsi zavihki takoj v privzeti brskalnik. Ponovni poskus (po 31 s) ne skoci v ospredje."""
        for na_voljo, tiho in ((True, True), (False, False)):
            app = self._app("premor")
            self.os_.SafeerOS._znova_v_novo(app)
            nova = mock.Mock(_spletni=None, _spletni_namizje=None, okno=None)     # vidno: test_splet_spredaj_brez_peskovnika
            nova._peskovnik_na_voljo.return_value = False
            with mock.patch.object(self.os_, "RAZLICICA", "0.4.86"), \
                    mock.patch.object(self.os_.GLib, "timeout_add_seconds") as cas:
                self.os_.SafeerOS._obnovi_po_novi_razlicici(nova)
            nova._splet.assert_not_called()
            nova._peskovnik_na_voljo.return_value = na_voljo
            cas.call_args.args[1]()
            nova._splet.assert_called_once_with("https://www.24ur.com/", True, tiho=tiho)

    def test_zavihki_med_cakanjem_na_peskovnik_pridejo_v_stanje(self):
        """Do ponovnega poskusa (31 s) so samo v pomnilniku: sesutje ali nov zagon vmes jih ne sme izgubiti."""
        for zaprt in (True, False):
            app = self._app("premor")
            app._spletni_nacin = False
            app._plosca_spleta = SimpleNamespace(get_visible=lambda: False) if zaprt else None
            if zaprt:
                app._spletni, app._spletni_namizje = None, app._spletni
            self.os_.SafeerOS._znova_v_novo(app)
            nova = self._app("premor")
            nova._spletni = nova._spletni_namizje = nova._plosca_spleta = None
            nova._spletni_nacin = False
            nova._peskovnik_na_voljo = lambda: False
            nova._splet = mock.Mock()
            nova._predvajaj_neposredno = mock.Mock()
            nova._odpri_okno_razdelka = mock.Mock()
            with mock.patch.object(self.os_, "RAZLICICA", "0.4.86"), \
                    mock.patch.object(self.os_.GLib, "timeout_add_seconds") as cas:
                self.os_.SafeerOS._obnovi_po_novi_razlicici(nova)
            stanje = self.os_.SafeerOS._stanje_za_obnovo(nova)
            self.assertIn("https://www.24ur.com/", stanje["splet"])
            self.assertIn("splet", stanje["pomanjsana"])
            if zaprt:       # medtem odprt zavihek ostane; pri »dovoli« zaprti ne smejo v pomanjsan Splet (lahko bi igrali)
                self.assertIn("splet-zaprt", stanje["pomanjsana"])
                nova._spletni = SimpleNamespace(zavihki=[{"pogled": SimpleNamespace(get_uri=lambda: "https://moj.example/")}])
                for nastavitev, naslovi in (("", ["https://moj.example/", "https://www.24ur.com/"]),
                                            ("dovoli", ["https://moj.example/"])):
                    nova._config_spleta = lambda n=nastavitev: {"samodejno_predvajanje": n}
                    self.assertEqual(self.os_.SafeerOS._stanje_za_obnovo(nova)["splet"], naslovi, nastavitev)
                nova._spletni = None
            self.assertTrue(cas.call_args.args[1]())        # peskovnika se vedno ni: zavihki cakajo, casovnik tece naprej
            self.assertEqual(self.os_.SafeerOS._stanje_za_obnovo(nova)["splet"], ["https://www.24ur.com/"])
            nova._peskovnik_na_voljo = lambda: True
            self.assertFalse(cas.call_args.args[1]())
            nova._splet.assert_called_once_with("https://www.24ur.com/", True, tiho="zaprt" if zaprt else True)
            self.assertEqual(self.os_.SafeerOS._stanje_za_obnovo(nova)["splet"], [])     # po poskusu velja pravi Splet

    def test_splet_spredaj_brez_peskovnika(self):
        """Vidno glavno okno se brez peskovnika ne vrine in zavihki cakajo; brez okna gredo v privzeti brskalnik."""
        for vidno in (True, False):
            app = self._app("premor")
            app._spletni_nacin, app._plosca_spleta = True, None
            app.okno = SimpleNamespace(get_visible=lambda: True)
            with mock.patch.object(self.os_, "_pomanjsano", return_value=False):
                self.os_.SafeerOS._znova_v_novo(app)
            nova = self._app("premor")
            nova.okno = SimpleNamespace(get_visible=lambda v=vidno: v)
            nova._spletni = None
            nova._peskovnik_na_voljo = lambda: False
            for ime in ("_splet", "_predvajaj_neposredno", "_odpri_okno_razdelka"):
                setattr(nova, ime, mock.Mock())
            with mock.patch.object(self.os_, "RAZLICICA", "0.4.86"), \
                    mock.patch.object(self.os_.GLib, "timeout_add_seconds") as cas:
                self.os_.SafeerOS._obnovi_po_novi_razlicici(nova)
            poskusi = 1
            while cas.call_args.args[1]():
                poskusi += 1
                self.assertLess(poskusi, 50)                # brez konca bi preverba tekla ves cas
            self.assertEqual(nova._splet.called, not vidno)
            self.assertEqual(bool(nova._zavihki_cakajo), vidno)
            self.assertEqual(poskusi > 1, vidno)

    def test_zavihek_ki_caka_na_zascito_pride_v_stanje(self):
        pogled = SimpleNamespace(get_uri=lambda: "")
        zascita_zagona = SimpleNamespace(cakajoci=lambda: [(pogled, "https://caka.example/")])
        splet = SimpleNamespace(zavihki=[{"pogled": pogled}], _zascita_zagona=zascita_zagona)
        self.assertEqual(nr.zavihki([splet]), ["https://caka.example/"])

    @unittest.skipIf(os_splet is None, "WebKitGTK 6.0 ni na voljo")
    def test_vsi_zavihki_ob_hladnem_zagonu(self):
        """Zascita zagona drzi naslov v cakanju, zavihek je se prazen: naslednja povezava ga ne sme prepisati."""
        from core import zascita
        zascita_zagona = zascita.ZascitaZagona(ura=lambda: 0.0)
        pogledi = [mock.Mock(_safeer_https=None, **{"get_uri.return_value": ""})]     # zacetna stran (se prazna)
        s = SimpleNamespace(koren=KOREN, _zascita_zagona=zascita_zagona, trenutni=lambda: pogledi[-1])

        def nov_zavihek(naslov, lokalno=False):
            pogledi.append(mock.Mock(_safeer_https=None, **{"get_uri.return_value": ""}))
            os_splet.VdelaniSplet._nalozi_zasciteno(s, pogledi[-1], naslov)

        s.nov_zavihek = nov_zavihek
        s._nalozi_zasciteno = lambda p, u: os_splet.VdelaniSplet._nalozi_zasciteno(s, p, u)
        for naslov in ("https://a.example/", "https://b.example/", "https://c.example/"):
            self.assertTrue(os_splet.VdelaniSplet.odpri_povezavo(s, naslov))
        self.assertEqual([u for _p, u in zascita_zagona.cakajoci()],
                         ["https://a.example/", "https://b.example/", "https://c.example/"])

    def test_uspan_zavihek_ostane_v_stanju(self):
        """Uspan zavihek ima prazen get_uri, naslov je v _safeer_spi_uri (core/splet_spanje.naslov_pogleda)."""
        from core import nova_razlicica
        uspan = mock.Mock(_safeer_spi_uri="https://spi.example/", _safeer_https=None, **{"get_uri.return_value": ""})
        splet = SimpleNamespace(zavihki=[{"pogled": uspan}])
        self.assertEqual(nova_razlicica.zavihki([splet]), ["https://spi.example/"])

    @unittest.skipIf(os_splet is None, "WebKitGTK 6.0 ni na voljo")
    def test_uspan_zavihek_ni_prost(self):
        uspan = mock.Mock(_safeer_spi_uri="https://spi.example/", _safeer_https=None, **{"get_uri.return_value": ""})
        s = SimpleNamespace(koren=KOREN, _zascita_zagona=None, trenutni=lambda: uspan, nov_zavihek=mock.Mock(),
                            _nalozi_zasciteno=mock.Mock())
        self.assertTrue(os_splet.VdelaniSplet.odpri_povezavo(s, "https://b.example/"))
        s.nov_zavihek.assert_called_once_with("https://b.example/")
        s._nalozi_zasciteno.assert_not_called()

    def test_obnova_v_ospredju_ne_prepise_zavihka(self):
        lazna = mock.Mock(okno=None)
        lazna._splet_na_namizju.return_value = True
        self.assertTrue(self.os_.SafeerOS._splet(lazna, "https://www.24ur.com/", True))
        lazna._splet_na_namizju.assert_called_once_with("https://www.24ur.com/", aplikacija=False)
        lazna = mock.MagicMock()
        lazna._peskovnik_na_voljo.return_value = True
        with mock.patch.object(self.os_, "x11"), mock.patch.object(self.os_, "_v_ospredje"):
            self.os_.SafeerOS._splet_na_namizju(lazna, "https://www.24ur.com/")
        lazna._spletni_namizje.odpri_povezavo.assert_called_once_with("https://www.24ur.com/")
        lazna._spletni_namizje.odpri.assert_not_called()

    def test_ploscica_splet_brez_niza_ne_prepise_odprte_strani(self):
        lazna = mock.MagicMock()
        lazna._peskovnik_na_voljo.return_value = True
        with mock.patch.object(self.os_, "x11"), mock.patch.object(self.os_, "_v_ospredje"):
            self.os_.SafeerOS._splet_na_namizju(lazna, "", domov=True)
        lazna._spletni_namizje.odpri_zacetno.assert_called_once_with()
        lazna._spletni_namizje.odpri.assert_not_called()

    @unittest.skipIf(os_splet is None, "brez WebKit")
    def test_zacetna_stran_v_novem_zavihku_ce_je_trenutni_zaseden(self):
        koren = tempfile.mkdtemp()
        domaca = "file://" + os.path.join(koren, "ui", "splet.html")
        for pogled, nov in ((SimpleNamespace(get_uri=lambda: "https://www.24ur.com/"), True),
                            (SimpleNamespace(get_uri=lambda: "", _safeer_spi_uri="https://uspan.example/"), True),
                            (SimpleNamespace(get_uri=lambda: domaca), False),
                            (SimpleNamespace(get_uri=lambda: "about:blank"), True),     # prazno okno za prijavo
                            (None, True)):
            s = mock.Mock(koren=koren, _zascita_zagona=None)
            s.trenutni.return_value = pogled
            s.domaci_uri.return_value = domaca
            os_splet.VdelaniSplet.odpri_zacetno(s)
            if nov:
                s.nov_zavihek.assert_called_once_with()
                s._nalozi_zasciteno.assert_not_called()
            else:
                s.nov_zavihek.assert_not_called()
                s._nalozi_zasciteno.assert_called_once_with(pogled, domaca)

    @unittest.skipIf(os_splet is None, "brez WebKit")
    def test_ploscica_ne_zavrze_strani_ki_caka_na_zascito(self):
        """Zavihek se kaze zacetno stran, zahtevana pa caka na zascito: nova nalozitev bi jo zavrgla."""
        koren = tempfile.mkdtemp()
        domaca = "file://" + os.path.join(koren, "ui", "splet.html")
        pogled = SimpleNamespace(get_uri=lambda: domaca)
        zascita = SimpleNamespace(cakajoci=lambda: [(pogled, "https://www.24ur.com/")])
        s = mock.Mock(koren=koren, _zascita_zagona=zascita)
        s.trenutni.return_value = pogled
        os_splet.VdelaniSplet.odpri_zacetno(s)
        s.nov_zavihek.assert_called_once_with()
        s._nalozi_zasciteno.assert_not_called()

    def test_splet_v_vidnem_glavnem_oknu_ni_oznacen_kot_zaprt(self):
        """Brez delovne povrsine je Splet v glavnem oknu; plosce na namizju ni, uporabnik pa zavihke gleda."""
        app = self._app("premor")
        app._plosca_spleta = None
        app.okno = SimpleNamespace(get_visible=lambda: True, get_surface=lambda: None)
        app._spletni_nacin = True
        self.assertNotIn("splet", self.os_.SafeerOS._stanje_za_obnovo(app)["pomanjsana"])
        app._spletni_nacin = False                    # glavno okno kaze drug razdelek: Spleta uporabnik ne gleda
        self.assertIn("splet", self.os_.SafeerOS._stanje_za_obnovo(app)["pomanjsana"])
        app._spletni_nacin = True
        app.okno = SimpleNamespace(get_visible=lambda: False)
        self.assertIn("splet", self.os_.SafeerOS._stanje_za_obnovo(app)["pomanjsana"])

    def test_stanje_starejse_razlicice_ali_brez_oznake(self):
        """Do 0.4.110 seznama ni: Splet se obnovi tiho. Seznam brez oznake: Splet je bil spredaj, obnovi se kot prej."""
        from core import nova_razlicica
        for dodatek, tiho in (({}, True), ({"pomanjsana": ["splet"]}, True), ({"pomanjsana": []}, False),
                              ({"pomanjsana": None}, False)):
            nova_razlicica.shrani_stanje("safeer-os", dict(dodatek, iz="0.4.110", pid=1, okna=[], v="0.4.86",
                                                           splet=["https://www.24ur.com/"]))
            nova = mock.Mock(_spletni=None, _spletni_namizje=None, okna_razdelkov={})
            with mock.patch.object(self.os_, "RAZLICICA", "0.4.86"):
                self.os_.SafeerOS._obnovi_po_novi_razlicici(nova)
            nova._splet.assert_called_once_with("https://www.24ur.com/", True, tiho=tiho)
            nova._plosca_spleta.minimize.assert_not_called()

    def test_tiho_v_glavnem_oknu_brez_prikaza_in_preklopa(self):
        okno = mock.Mock()
        okno.get_visible.return_value = True
        okno.is_active.return_value = False                 # sicer bi present() pred tiho vejo ostal neopazen
        lazna = mock.Mock(okno=okno)
        self.assertTrue(self.os_.SafeerOS._splet(lazna, "https://www.24ur.com/", True, tiho=True))
        lazna._spletni.odpri_povezavo.assert_called_once_with("https://www.24ur.com/")
        okno.present.assert_not_called()
        lazna._pokazi_spletni_nacin.assert_not_called()
        lazna._splet_na_namizju.assert_not_called()
        lazna = mock.Mock(okno=okno)
        lazna._peskovnik_na_voljo.return_value = False      # brez peskovnika WebKit: nic, tudi sporocila vmesniku ne
        self.assertFalse(self.os_.SafeerOS._splet(lazna, "https://www.24ur.com/", True, tiho=True))
        lazna._ustvari_spletni.assert_not_called()

    def test_uporabnikov_splet_prekine_tiho_pomanjsanje(self):
        lazna = mock.MagicMock()
        lazna._peskovnik_na_voljo.return_value = True
        with mock.patch.object(self.os_, "x11") as x11, mock.patch.object(self.os_, "_v_ospredje"):
            self.os_.SafeerOS._splet_na_namizju(lazna, "https://www.24ur.com/")
        x11.prekini_pomanjsano.assert_called_once_with(lazna._plosca_spleta)
        x11.prikazi_pomanjsano.assert_not_called()

    def test_tiho_na_namizju_plosca_nastane_pomanjsana(self):
        """Prikaz brez utripa je v core/x11.prikazi_pomanjsano (tests/test_x11_pomanjsano.py)."""
        lazna = mock.Mock(okno=None)
        lazna._splet_na_namizju.return_value = True
        self.assertTrue(self.os_.SafeerOS._splet(lazna, "https://www.24ur.com/", True, tiho=True))
        lazna._splet_na_namizju.assert_called_once_with("https://www.24ur.com/", aplikacija=False, tiho=True)
        for vidna in (False, True):         # skrita se pokaze pomanjsana; ze vidna (tudi pomanjsana) ostane, kjer je
            lazna = mock.MagicMock()
            lazna._peskovnik_na_voljo.return_value = True
            lazna._plosca_spleta.get_visible.return_value = vidna
            with mock.patch.object(self.os_, "x11") as x11, mock.patch.object(self.os_, "_v_ospredje") as v_ospredje:
                self.os_.SafeerOS._splet_na_namizju(lazna, "https://www.24ur.com/", tiho=True)
            self.assertEqual(x11.prikazi_pomanjsano.call_args_list,
                             [] if vidna else [mock.call(lazna._plosca_spleta, self.os_.GLib)])
            x11.prekini_pomanjsano.assert_not_called()
            lazna._plosca_spleta.set_visible.assert_not_called()
            v_ospredje.assert_not_called()
            lazna._plosca_spleta.present.assert_not_called()
            lazna._spletni_namizje.odpri_povezavo.assert_called_once_with("https://www.24ur.com/")
            lazna._spletni_namizje.odpri.assert_not_called()
        lazna = mock.MagicMock()                            # sveza plosca: brez odvecne zacetne strani
        lazna._peskovnik_na_voljo.return_value = True
        lazna._plosca_spleta.get_visible.return_value = False
        with mock.patch.object(self.os_, "x11"):
            self.os_.SafeerOS._splet_na_namizju(lazna, "https://www.24ur.com/", tiho=True)
        lazna._ustvari_splet_namizja.assert_called_once_with(prvi_zavihek=False)
        lazna = mock.MagicMock()                            # »dovoli« zvok: nic iz nevidnega okna
        lazna._peskovnik_na_voljo.return_value = True
        lazna._plosca_spleta.get_visible.return_value = False
        lazna._config_spleta.return_value = {"samodejno_predvajanje": "dovoli"}
        with mock.patch.object(self.os_, "x11"):
            self.assertFalse(self.os_.SafeerOS._splet_na_namizju(lazna, "https://www.24ur.com/", tiho="zaprt"))
        lazna._ustvari_splet_namizja.assert_not_called()
        lazna = mock.MagicMock()                            # zaprt Splet: zavihki nazaj, okno ostane zaprto
        lazna._config_spleta.return_value = {}
        lazna._peskovnik_na_voljo.return_value = True
        lazna._plosca_spleta.get_visible.return_value = False
        lazna._sprosti_splet_id = 0
        with mock.patch.object(self.os_, "x11"), mock.patch.object(self.os_.GLib, "timeout_add_seconds") as cas:
            self.os_.SafeerOS._splet_na_namizju(lazna, "https://www.24ur.com/", tiho="zaprt")
        lazna._plosca_spleta.set_visible.assert_not_called()
        lazna._spletni_namizje.odpri_povezavo.assert_called_once_with("https://www.24ur.com/")
        cas.assert_called_once_with(self.os_.SPROSTI_SPLET_PO_S, lazna._sprosti_splet_na_namizju)
        lazna = mock.MagicMock()
        lazna._peskovnik_na_voljo.return_value = False      # sicer bi zavihek odprl privzeti brskalnik, spredaj
        self.assertFalse(self.os_.SafeerOS._splet_na_namizju(lazna, "https://www.24ur.com/", tiho=True))
        lazna._odpri_v_brskalniku.assert_not_called()

    def test_izrecen_zagon_med_predvajanjem_nadaljuje(self):
        self.os_.SafeerOS._znova_v_novo(self._app("predvaja"))
        nova = mock.Mock(_spletni=None, _spletni_namizje=None)
        with mock.patch.object(self.os_, "RAZLICICA", "0.4.86"):
            self.os_.SafeerOS._obnovi_po_novi_razlicici(nova)
        self.assertFalse(nova._predvajaj_neposredno.call_args.kwargs["v_premoru"])

    def test_tok_s_streznika_ni_shranjen(self):
        app = self._app("premor")
        app._medijski_predvajalnik.trenutna.uri = "http://192.168.1.5:8096/Videos/1/stream?api_key=SKRIVNO"
        self.os_.SafeerOS._znova_v_novo(app)
        vsebina = Path(nr.pot_stanja("safeer-os")).read_text()
        self.assertNotIn("SKRIVNO", vsebina)
        self.assertNotIn("predvajanje", json.loads(vsebina))


class RazlicicaObZagonu(unittest.TestCase):
    def test_datoteka_zamenjana_po_kliku(self):
        """Klik pred zamenjavo VERSION_OS: stanje mora nositi razlicico, ki se res zazene, sicer jo ta zavrne."""
        import safeer_os
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(os.path.join(d, "packaging"))
            with open(os.path.join(d, "packaging", "VERSION_OS"), "w", encoding="utf-8") as f:
                f.write("9.9\n")
            app = mock.Mock(_ponovni_zagon=False, _koncano=False, _nova_razlicica="1")
            app._stanje_za_obnovo.return_value = {"splet": []}
            with mock.patch.object(safeer_os, "KOREN", d), \
                    mock.patch.object(safeer_os.nova_razlicica, "shrani_stanje") as shrani:
                safeer_os.SafeerOS._znova_v_novo(app)
            self.assertEqual(shrani.call_args[0][1]["v"], "9.9")


class Povezava(unittest.TestCase):
    """Safeer OS in Control: spremljanje ob zagonu, zaposlenost in zagon nove razlicice ob koncu main()."""

    def test_safeer_os(self):
        vir = (KOREN / "safeer_os.py").read_text(encoding="utf-8")
        zagon = vir[vir.index("    def do_startup(self) -> None:"):vir.index("    def do_shutdown(self)")]
        self.assertIn("self._spremljaj_novo_razlicico()", zagon)
        self.assertIn("self._obnovi_po_novi_razlicici", zagon)
        main = vir[vir.index("\ndef main("):]
        self.assertIn('nova_razlicica.znova("SAFEER_OS_NADZOR", os.path.abspath(__file__), _ZACETNI_ARGV[1:])', main)
        # Samo pravi zahtevek: lazni SafeerOS (MagicMock) v preizkusih main() ne sme sprozit exec (prej je pytest obvisel).
        self.assertIn('if getattr(app, "_ponovni_zagon", False) is True:', main)
        zap = vir[vir.index("    def _zaposleno(self)"):vir.index("    def _znova_v_novo(self)")]
        for kos in ('"predvajanje"', "zaposlenost_pogledov", "prenosi", "posodabljanje.tece()", 'budnost.dejavno("pomoc"',
                    "c.zaposlenost()"):
            self.assertIn(kos, zap)
        self.assertIn("self._posodobil_sam = True", vir)

    def test_safeer_control(self):
        vir = (KOREN / "safeer_control.py").read_text(encoding="utf-8")
        zagon = vir[vir.index("    def do_startup(self) -> None:"):]
        zagon = zagon[:zagon.index("\n    def ", 10)]
        self.assertIn("self._spremljaj_novo_razlicico()", zagon)
        self.assertIn('nova_razlicica.znova("SAFEER_CONTROL_NADZOR"', vir[vir.index("\ndef main("):])

    def test_besedila_v_vseh_jezikih(self):
        self.assertEqual(set(nr.BESEDILA), {"sl", "en", "de", "es", "fr", "it"})
        for jezik, b in nr.BESEDILA.items():
            self.assertEqual(set(b), {"naslov", "besedilo", "zdaj", "vredu", "naslov_namesca", "namesca", "naslov_pol", "pol"}, jezik)
        self.assertEqual(nr.besedila("sl", "Safeer OS", "0.4.86")["naslov"], "Safeer OS 0.4.86 je nameščen")

    def test_v_tovoru(self):
        for tovor in ("install_os_payload.sh", "install_control_payload.sh"):
            self.assertRegex((KOREN / "packaging" / tovor).read_text(), r"for modul in [^\n]*\bnova_razlicica\b")


if __name__ == "__main__":
    unittest.main()
