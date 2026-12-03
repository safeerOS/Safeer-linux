"""Safeer OS za racunalnik (preobleka cez Linux Mint): programi, sistem, datoteke in stran - brez zaslona."""
import os
import re
import tempfile
import time
import unittest
from unittest import mock

import json

from core import os_datoteke, os_jbl, os_omrezje, os_programi, os_sistem, os_zvok

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _beri(*deli):
    with open(os.path.join(KOREN, *deli), encoding="utf-8") as f:
        return f.read()


def _pisi(pot, vsebina):
    with open(pot, "w", encoding="utf-8") as f:
        f.write(vsebina)


def _vnos(mapa, ime, vsebina):
    with open(os.path.join(mapa, ime), "w", encoding="utf-8") as f:
        f.write("[Desktop Entry]\nType=Application\n" + vsebina)


class Programi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.mapa = os.path.join(self.tmp.name, "applications")
        os.makedirs(self.mapa)
        _vnos(self.mapa, "firefox.desktop", "Name=Firefox\nName[sl]=Firefox\nComment=Browse\nExec=firefox %u\nIcon=firefox\nCategories=Network;WebBrowser;\n")
        _vnos(self.mapa, "cinnamon-settings-themes.desktop", "Name=Themes\nExec=cinnamon-settings themes\nIcon=themes\nCategories=Settings;DesktopSettings;\nOnlyShowIn=X-Cinnamon;\n")
        _vnos(self.mapa, "kde-only.desktop", "Name=KDE stvar\nExec=kstvar\nOnlyShowIn=KDE;\n")
        _vnos(self.mapa, "skrit.desktop", "Name=Skrit\nExec=skrit\nNoDisplay=true\n")
        _vnos(self.mapa, "htop.desktop", "Name=htop\nExec=htop\nTerminal=true\n")
        _vnos(self.mapa, "ni-namescen.desktop", "Name=Manjka\nExec=manjka\nTryExec=ta-program-ne-obstaja-123\n")
        _vnos(self.mapa, "igra.desktop", "Name=Sah\nExec=sah\nCategories=Game;BoardGame;Settings;\n")
        _vnos(self.mapa, "safeer-os.desktop", "Name=Safeer OS\nExec=safeer-os\n")
        self.shramba = os_programi.Shramba(os.path.join(self.tmp.name, "os.json"))
        self.p = os_programi.Programi(self.shramba, mape=[self.mapa], namizja=["X-Cinnamon"])

    def tearDown(self):
        self.tmp.cleanup()

    def test_seznam_kot_meni(self):
        ids = {e["id"]: e for e in self.p.seznam()}
        self.assertEqual(set(ids), {"firefox.desktop", "cinnamon-settings-themes.desktop", "igra.desktop"})
        self.assertEqual(ids["firefox.desktop"]["skupina"], "splet")
        self.assertEqual(ids["cinnamon-settings-themes.desktop"]["skupina"], "sistem")
        self.assertEqual(ids["igra.desktop"]["skupina"], "igre", "igra ostane igra, tudi z nastavitvami")

    def test_zagon_samo_s_seznama(self):
        zagnani = []
        self.assertTrue(self.p.zazeni("firefox.desktop", lambda pot: zagnani.append(pot) or True))
        self.assertEqual(zagnani, [os.path.join(self.mapa, "firefox.desktop")])
        for slab in ("../firefox.desktop", "/usr/share/applications/firefox.desktop", "skrit.desktop", "firefox", ""):
            self.assertFalse(self.p.zazeni(slab, lambda pot: True), slab)
        self.assertEqual(self.shramba.get("uporaba")["firefox.desktop"]["n"], 1)
        self.assertEqual([e for e in self.p.seznam() if e["id"] == "firefox.desktop"][0]["uporaba"], 1)

    def test_skrij_z_domacega(self):
        oznaka = self.p.seznam()[0]["id"]
        self.p.skrij_domov(oznaka)
        self.assertTrue(next(x for x in self.p.seznam() if x["id"] == oznaka)["skrit"])
        self.p.pripni(oznaka, True)             # pripenjanje skritje razveljavi
        z = next(x for x in self.p.seznam() if x["id"] == oznaka)
        self.assertEqual((z["pripet"], z["skrit"]), (True, False))
        self.assertEqual(self.p.skrij_domov("../zlo.desktop"), [])

    def test_nadzor_javi_namestitev_programa(self):
        """Program, namescen med delovanjem: eno obvestilo po zadnji spremembi; druge datoteke ne stejejo."""
        self.assertEqual(self.p.mape(), [self.mapa])
        self.assertTrue(os_programi.NadzorProgramov.zadeva("a.desktop") and os_programi.NadzorProgramov.zadeva("a.desktop.dpkg-new"))
        self.assertFalse(os_programi.NadzorProgramov.zadeva("mimeinfo.cache") or os_programi.NadzorProgramov.zadeva(""))
        try:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import GLib
        except Exception:  # noqa: BLE001
            self.skipTest("brez GLib")
        klici = []
        nadzor = os_programi.NadzorProgramov(self.p.mape(), lambda: klici.append(len(self.p.seznam())), zamik_ms=150)
        self.assertEqual(nadzor.zacni(), 1)
        self.assertEqual(nadzor.zacni(), 1, "drugi klic ne podvoji nadzora")
        kontekst = GLib.MainContext.default()

        def vrti(sekund, do=lambda: False):
            konec = time.monotonic() + sekund
            while time.monotonic() < konec and not do():
                kontekst.iteration(False)
                time.sleep(0.01)

        try:
            _pisi(os.path.join(self.mapa, "mimeinfo.cache"), "x")            # ni zaganjalnik
            vrti(0.6)
            self.assertEqual(klici, [])
            # Upravljalnik paketov: zacasna datoteka, nato pravo ime - vec sprememb zapored, eno obvestilo.
            _vnos(self.mapa, "photosuite.desktop.dpkg-new", "Name=PhotoSuite\nExec=photosuite\n")
            os.rename(os.path.join(self.mapa, "photosuite.desktop.dpkg-new"), os.path.join(self.mapa, "photosuite.desktop"))
            vrti(3.0, lambda: bool(klici))
            vrti(0.5)
            self.assertEqual(klici, [4], "eno obvestilo, in takrat je novi program ze v seznamu")
            os.remove(os.path.join(self.mapa, "photosuite.desktop"))
            vrti(3.0, lambda: len(klici) > 1)
            self.assertEqual(klici, [4, 3], "odstranitev programa")
        finally:
            nadzor.koncaj()
        _vnos(self.mapa, "pozneje.desktop", "Name=Pozneje\nExec=pozneje\n")
        vrti(0.6)
        self.assertEqual(len(klici), 2, "po koncu nadzora ni obvestil")

    def test_nadzor_razporedi_mape_ki_jih_se_ni(self):
        """Za mapo z zaganjalniki, ki je se ni, spremljamo najblizjo obstojeco nadrejeno mapo."""
        obstojece = {"/usr/share/applications", "/var/lib", "/home/a/.local/share", "/home/a/.local/share/applications", "/"}
        spremljane, cakane = os_programi.NadzorProgramov.razporedi(
            ["/home/a/.local/share/applications", "/usr/share/applications", "/usr/share/applications",
             "/var/lib/flatpak/exports/share/applications", "/home/a/.local/share/flatpak/exports/share/applications",
             "/var/lib/snapd/desktop/applications"], obstaja=lambda m: m in obstojece)
        self.assertEqual(spremljane, ["/home/a/.local/share/applications", "/usr/share/applications"])
        self.assertEqual(cakane, {"/var/lib": {"flatpak", "snapd"}, "/home/a/.local/share": {"flatpak"}})
        # Kandidati so vse mape; seznam za branje ostane samo obstojece.
        self.assertEqual(self.p.kandidati(), [self.mapa])
        from core import link_programi
        koren = os.path.realpath(self.tmp.name)
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": os.path.join(koren, "doma"), "XDG_DATA_DIRS": koren}):
            kandidati = link_programi._kandidati_map()
            self.assertIn(os.path.join(koren, "doma", "applications"), kandidati)
            self.assertIn(os.path.join(koren, "doma", "flatpak", "exports", "share", "applications"), kandidati)
            self.assertEqual(len(kandidati), len(set(kandidati)))
            self.assertEqual([m for m in link_programi._mape_vnosov() if m.startswith(koren)],
                             [os.path.join(koren, "applications")])

    def test_nadzor_opazi_prvi_program_v_mapi_ki_je_se_ni(self):
        """Prvi program Flatpak na svezem racunalniku: mape z zaganjalniki se ni, nastane z namestitvijo."""
        try:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import GLib
        except Exception:  # noqa: BLE001
            self.skipTest("brez GLib")
        koren = os.path.join(self.tmp.name, "var-lib")
        os.makedirs(koren)
        nova = os.path.join(koren, "flatpak", "exports", "share", "applications")
        programi = os_programi.Programi(self.shramba, mape=[self.mapa, nova], namizja=["X-Cinnamon"])
        self.assertEqual(programi.kandidati(), [self.mapa, nova])
        klici = []
        nadzor = os_programi.NadzorProgramov(programi.kandidati, lambda: klici.append(len(programi.seznam())), zamik_ms=150)
        self.assertEqual(nadzor.zacni(), 1, "spremlja obstojeco mapo; nove se ni")
        kontekst = GLib.MainContext.default()

        def vrti(sekund, do=lambda: False):
            konec = time.monotonic() + sekund
            while time.monotonic() < konec and not do():
                kontekst.iteration(False)
                time.sleep(0.01)

        try:
            _pisi(os.path.join(koren, "nekaj-drugega"), "x")                    # tuja sprememba v nadrejeni mapi
            vrti(0.8)
            self.assertEqual(klici, [])
            os.makedirs(nova)                                                   # namestitev ustvari mape ...
            _vnos(nova, "org.primer.Risar.desktop", "Name=Risar\nExec=flatpak run org.primer.Risar\n")   # ... in zaganjalnik
            vrti(4.0, lambda: bool(klici))
            vrti(0.5)
            self.assertEqual(klici, [4], "prvi program v novi mapi je v seznamu, eno obvestilo")
            self.assertEqual(nadzor.zacni(), 2, "nova mapa je zdaj spremljana")
            _vnos(nova, "org.primer.Drugi.desktop", "Name=Drugi\nExec=flatpak run org.primer.Drugi\n")
            vrti(3.0, lambda: len(klici) > 1)
            self.assertEqual(klici, [4, 5], "naslednji program v novi mapi")
        finally:
            nadzor.koncaj()

    def test_pripenjanje_se_shrani(self):
        self.p.pripni("firefox.desktop", True)
        self.p.pripni("ne-obstaja.desktop", True)
        self.assertEqual(os_programi.Shramba(self.shramba.pot).get("pripeti"), ["firefox.desktop"])
        self.p.pripni("firefox.desktop", False)
        self.assertEqual(os_programi.Shramba(self.shramba.pot).get("pripeti"), [])


class Sistem(unittest.TestCase):
    def test_baterija(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(os_sistem.baterija(d))
            os.makedirs(os.path.join(d, "BAT1"))
            _pisi(os.path.join(d, "BAT1", "capacity"), "87\n")
            _pisi(os.path.join(d, "BAT1", "status"), "Charging\n")
            self.assertEqual(os_sistem.baterija(d), {"odstotek": 87, "polni": True, "polna": False})

    def test_nmcli_ubezi(self):
        self.assertEqual(os_sistem._razdeli("wifi:connected:Moj\\:dom"), ["wifi", "connected", "Moj:dom"])

    def test_zvok_iz_pactl(self):
        izpisi = {"get-sink-volume": "Volume: front-left: 29491 /  45% / -20.81 dB,   front-right: 29491 /  45%",
                  "get-sink-mute": "Mute: no"}

        def zazeni(ukaz, cas=4.0):
            return izpisi.get(ukaz[1]) if ukaz[0] == "pactl" else None
        with mock.patch.object(os_sistem, "_zazeni", zazeni):
            self.assertEqual(os_sistem.zvok(), {"glasnost": 45, "utisan": False})

    def test_samo_znani_ukazi(self):
        pognani = []
        with mock.patch.object(os_sistem, "_v_ozadju", lambda u: pognani.append(u) or True), \
                mock.patch.object(os_sistem.shutil, "which", lambda x, path=None: "/usr/bin/" + x):
            self.assertTrue(os_sistem.odpri_nastavitve("themes"))
            self.assertTrue(os_sistem.odpri_nastavitve("posodobitve"))
            self.assertFalse(os_sistem.odpri_nastavitve("themes; rm -rf ~"))
            self.assertFalse(os_sistem.odpri_nastavitve("--help"))
            self.assertTrue(os_sistem.napajanje("zakleni"))
            self.assertFalse(os_sistem.napajanje("rm"))
        self.assertEqual(pognani, [["cinnamon-settings", "themes"], ["mintupdate"],
                                   ["cinnamon-screensaver-command", "--lock"]])


class Omrezje(unittest.TestCase):
    IZPISI = {
        ("-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"):
            "enp1s0:ethernet:connected:Žična povezava 1\nwlp2s0:wifi:disconnected:\ndocker0:bridge:connected (externally):docker0\n"
            "enp9:ethernet:unmanaged:\n",
        ("radio", "wifi"): "enabled\n",
        ("-t", "-f", "NAME,TYPE,DEVICE,ACTIVE", "connection", "show"):
            "Žična povezava 1:802-3-ethernet:enp1s0:yes\nDom\\: zgoraj:802-11-wireless::no\ndocker0:bridge:docker0:yes\n",
    }

    def _nmcli(self, argumenti, cas=6.0):
        self.klici.append(argumenti)
        if argumenti[:3] == ["-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY"]:
            return 0, "*:Dom\\: zgoraj:40:WPA2\n:Dom\\: zgoraj:80:WPA2\n:Kavarna:55:--\n::30:WPA2\n:Sosed:70:WPA2\n", ""
        if argumenti[:3] == ["device", "wifi", "connect"]:
            return (0, "", "") if argumenti[-1] == "pravo" else (4, "", "Error: Secrets were required, but not provided.")
        return 0, self.IZPISI.get(tuple(argumenti), ""), ""

    def setUp(self):
        self.klici = []
        self.popravek = mock.patch.object(os_omrezje, "_nmcli", self._nmcli)
        self.popravek.start()

    def tearDown(self):
        self.popravek.stop()

    def test_stanje(self):
        st = os_omrezje.stanje()
        self.assertEqual([n["vrsta"] for n in st["naprave"]], ["ethernet", "wifi"], "brez mostov in neupravljanih")
        self.assertTrue(st["wifi_vklopljen"])
        imena = [o["ime"] for o in st["omrezja"]]
        self.assertEqual(imena, ["Dom: zgoraj", "Sosed", "Kavarna"], "povezano najprej, nato po signalu; brez skritih")
        dom = st["omrezja"][0]
        self.assertTrue(dom["povezano"] and dom["shranjeno"] and dom["zasciteno"])
        self.assertFalse(st["omrezja"][2]["zasciteno"])
        self.assertEqual([p["ime"] for p in st["shranjene"]], ["Žična povezava 1", "Dom: zgoraj"])

    def test_povezi_in_pozabi(self):
        self.assertEqual(os_omrezje.povezi("Sosed", "narobe"), {"ok": False, "napaka": "geslo"})
        self.assertEqual(os_omrezje.povezi("Sosed", "pravo"), {"ok": True, "napaka": ""})
        self.assertIn(["device", "wifi", "connect", "Sosed", "password", "pravo"], self.klici)
        self.assertFalse(os_omrezje.pozabi("docker0"), "samo wifi/ethernet s seznama")
        self.assertFalse(os_omrezje.pozabi("--help"))
        self.assertTrue(os_omrezje.pozabi("Dom: zgoraj"))
        self.assertIn(["connection", "delete", "id", "Dom: zgoraj"], self.klici)


class Datoteke(unittest.TestCase):
    def test_mape_pregled_iskanje(self):
        with tempfile.TemporaryDirectory() as dom:
            os.makedirs(os.path.join(dom, ".config"))
            os.makedirs(os.path.join(dom, "Dokumenti", "Projekti"))
            os.makedirs(os.path.join(dom, ".skrito"))
            _pisi(os.path.join(dom, "Dokumenti", "porocilo.odt"), "x")
            _pisi(os.path.join(dom, ".skrito", "porocilo-skrito.odt"), "x")
            with open(os.path.join(dom, ".config", "user-dirs.dirs"), "w") as f:
                f.write('XDG_DOCUMENTS_DIR="$HOME/Dokumenti"\nXDG_MUSIC_DIR="$HOME/Glasba"\n')
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": os.path.join(dom, ".config")}):
                mape = os_datoteke.uporabniske_mape(dom)
            self.assertEqual([m["vrsta"] for m in mape], ["HOME", "DOCUMENTS"])
            r = os_datoteke.preglej(os.path.join(dom, "Dokumenti"))
            self.assertEqual([(e["ime"], e["mapa"], e["vrsta"]) for e in r["elementi"]],
                             [("Projekti", True, "mapa"), ("porocilo.odt", False, "dokument")])
            self.assertEqual(os_datoteke.preglej(os.path.join(dom, "ni"))["napaka"], "ni_mape")
            self.assertEqual([z["ime"] for z in os_datoteke.isci("POROC", dom)], ["porocilo.odt"])
            self.assertEqual(os_datoteke.isci("p", dom), [])

    def test_nadzor_map_pravila(self):
        """Kaj je sprememba seznama: nova, izbrisana, preimenovana datoteka takoj; rast pocasneje; skrite nic."""
        n = os_datoteke.NadzorMap
        self.assertEqual(n.hitrost("created", "a.txt"), n.HITRO_MS)
        self.assertEqual(n.hitrost("deleted", "a.txt"), n.HITRO_MS)
        self.assertEqual(n.hitrost("moved-in", "a.txt"), n.HITRO_MS)
        self.assertEqual(n.hitrost("moved-out", "a.txt"), n.HITRO_MS)
        # Prenos se konca s preimenovanjem zacasne datoteke v pravo ime - tudi, ce je bila zacasna skrita.
        self.assertEqual(n.hitrost("renamed", ".film.mkv.part", "film.mkv"), n.HITRO_MS)
        self.assertEqual(n.hitrost("changed", "film.mkv"), n.POCASI_MS)
        self.assertEqual(n.hitrost("changes-done-hint", "film.mkv"), n.POCASI_MS)
        self.assertLess(n.HITRO_MS, n.POCASI_MS)
        for vrsta, ime, drugo in (("created", ".goutputstream-X1", ""), ("renamed", ".a", ".b"), ("created", "", ""),
                                  ("attribute-changed", "a.txt", ""), ("unmounted", "a", "")):
            self.assertEqual(n.hitrost(vrsta, ime, drugo), 0, (vrsta, ime, drugo))
        with tempfile.TemporaryDirectory() as dom:
            self.assertEqual(n.veljaven(dom + "/"), os.path.abspath(dom))
            for slab in (os.path.join(dom, "ni"), "relativna/pot", "", None, "@nosilci", "~"):
                self.assertEqual(n.veljaven(slab), "", slab)
        self.assertEqual((n.veljaven("@nedavno"), n.veljaven("@smeti")), ("@nedavno", "@smeti"))

    def test_nadzor_map_javi_spremembo_drugega_programa(self):
        """Datoteka, ki jo v prikazano mapo doda, preimenuje ali izbrise drug program (lastnik, 4. 10. 2026)."""
        try:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import GLib
        except Exception:  # noqa: BLE001
            self.skipTest("brez GLib")
        n = os_datoteke.NadzorMap
        kontekst = GLib.MainContext.default()

        def vrti(sekund, do=lambda: False):
            konec = time.monotonic() + sekund
            while time.monotonic() < konec and not do():
                kontekst.iteration(False)
                time.sleep(0.01)

        with tempfile.TemporaryDirectory() as dom, mock.patch.object(n, "HITRO_MS", 100), \
                mock.patch.object(n, "POCASI_MS", 500), mock.patch.object(n, "NAJMANJ_MED_MS", 200):
            dom = os.path.realpath(dom)
            mapa, druga = os.path.join(dom, "Prejemi"), os.path.join(dom, "Dokumenti")
            os.makedirs(mapa)
            os.makedirs(druga)
            klici = []
            nadzor = n(klici.append, lambda: None)
            try:
                self.assertFalse(nadzor.spremljaj("okno", os.path.join(dom, "ni-mape")))
                self.assertTrue(nadzor.spremljaj("okno", mapa + "/"))
                self.assertEqual(nadzor.pogledi(), [mapa])

                def po(dejanje, sporocilo):
                    """Po dejanju mora priti (vsaj eno) novo obvestilo za prikazano mapo."""
                    vrti(1.2)                                    # pozni dogodki prejsnjega dejanja
                    prej = len(klici)
                    dejanje()
                    vrti(4.0, lambda: len(klici) > prej)
                    self.assertGreater(len(klici), prej, sporocilo)
                    self.assertEqual(set(klici[prej:]), {mapa}, sporocilo)

                _pisi(os.path.join(mapa, ".zacasna"), "x")       # skrita datoteka: seznam je ne kaze
                vrti(0.8)
                self.assertEqual(klici, [])
                po(lambda: _pisi(os.path.join(mapa, "film.mkv.part"), "x"), "prenos se zacne")

                def raste():
                    for _ in range(5):
                        with open(os.path.join(mapa, "film.mkv.part"), "a", encoding="utf-8") as f:
                            f.write("x" * 1000)
                        vrti(0.03)
                po(raste, "datoteka raste")
                po(lambda: os.rename(os.path.join(mapa, "film.mkv.part"), os.path.join(mapa, "film.mkv")), "prenos koncan")
                po(lambda: os.remove(os.path.join(mapa, "film.mkv")), "datoteka izbrisana")
                po(lambda: os.makedirs(os.path.join(mapa, "Nova mapa")), "nova mapa")

                # Razpakiranje arhiva: veliko datotek zapored - obvestil je malo (najvec eno na NAJMANJ_MED_MS).
                vrti(1.2)
                prej = len(klici)
                for i in range(60):
                    _pisi(os.path.join(mapa, "kos-%02d.txt" % i), "x")
                    vrti(0.01)
                vrti(1.5)
                self.assertTrue(1 <= len(klici) - prej <= 8, len(klici) - prej)

                # Druga stran kaze isto mapo; prva odpre drugo mapo: prvo se vedno spremljamo zaradi druge strani.
                self.assertTrue(nadzor.spremljaj("delovna", mapa))
                self.assertTrue(nadzor.spremljaj("okno", druga))
                self.assertEqual(nadzor.pogledi(), sorted([mapa, druga]))
                po(lambda: _pisi(os.path.join(mapa, "se-ena.txt"), "x"), "mapo kaze se druga stran")
                # Nobena stran je ne kaze vec: obvestil zanjo ni.
                self.assertTrue(nadzor.spremljaj("delovna", "@nedavno"))
                vrti(1.2)
                prej = len(klici)
                _pisi(os.path.join(mapa, "nihce-ne-gleda.txt"), "x")
                vrti(1.0)
                self.assertEqual(klici[prej:], [])
                _pisi(os.path.join(druga, "pismo.odt"), "x")
                vrti(4.0, lambda: len(klici) > prej)
                self.assertEqual(set(klici[prej:]), {druga})
                # Seznam nedavnih vodi GTK: spremembo javi zunanji klic, in samo, ce ga katera stran kaze.
                vrti(1.2)
                prej = len(klici)
                nadzor.zunanja("@nedavno")
                nadzor.zunanja("@smeti")
                vrti(3.0, lambda: len(klici) > prej)
                vrti(0.6)
                self.assertEqual(klici[prej:], ["@nedavno"])
                # Zaprto okno: njegovega pogleda ne spremljamo vec.
                nadzor.obdrzi({"delovna"})
                nadzor.spremljaj("delovna", "@nedavno")
                self.assertEqual(nadzor.pogledi(), ["@nedavno"])
            finally:
                nadzor.koncaj()
            prej = len(klici)
            _pisi(os.path.join(druga, "po-koncu.txt"), "x")
            vrti(0.8)
            self.assertEqual(klici[prej:], [], "po koncu nadzora ni obvestil")

    def test_nadzor_map_smeti_ki_jih_se_ni(self):
        """Smeti na svezem racunalniku se ni: nastanejo ob prvem brisanju (v drugem programu) - tudi to opazimo."""
        try:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import GLib
        except Exception:  # noqa: BLE001
            self.skipTest("brez GLib")
        n = os_datoteke.NadzorMap
        kontekst = GLib.MainContext.default()

        def vrti(sekund, do=lambda: False):
            konec = time.monotonic() + sekund
            while time.monotonic() < konec and not do():
                kontekst.iteration(False)
                time.sleep(0.01)

        with tempfile.TemporaryDirectory() as dom, mock.patch.object(n, "HITRO_MS", 100), \
                mock.patch.object(n, "NAJMANJ_MED_MS", 200), \
                mock.patch.dict(os.environ, {"XDG_DATA_HOME": os.path.realpath(dom)}):
            dom = os.path.realpath(dom)
            klici = []
            nadzor = n(klici.append)
            try:
                self.assertTrue(nadzor.spremljaj("delovna", "@smeti"))
                datoteke = os.path.join(dom, "Trash", "files")
                os.makedirs(datoteke)
                _pisi(os.path.join(datoteke, "izbrisano.txt"), "x")
                vrti(4.0, lambda: bool(klici))
                self.assertEqual(set(klici), {"@smeti"})
                vrti(1.0)
                prej = len(klici)
                _pisi(os.path.join(datoteke, "se-eno.txt"), "x")       # mapa Smeti je zdaj spremljana neposredno
                vrti(4.0, lambda: len(klici) > prej)
                self.assertGreater(len(klici), prej)
            finally:
                nadzor.koncaj()


def _vol(p):
    return {"front-left": {"value_percent": "%d%%" % p}, "front-right": {"value_percent": "%d%%" % p}}


IZHODI = [
    {"index": 51, "name": "alsa_output.hdmi3", "description": "Tiger Lake HDMI 3", "mute": False, "volume": _vol(100),
     "active_port": "[Out] HDMI3", "ports": [{"name": "[Out] HDMI3", "description": "HDMI / DisplayPort 3 Output",
                                              "type": "HDMI", "availability": "not available"}],
     "properties": {"device.product.name": "Tiger Lake-LP"}},
    {"index": 54, "name": "alsa_output.speaker", "description": "Tiger Lake Speaker", "mute": False, "volume": _vol(40),
     "active_port": "[Out] Speaker", "ports": [{"name": "[Out] Speaker", "description": "Speaker", "type": "Speaker",
                                                "availability": "unknown"}],
     "properties": {"device.product.name": "Tiger Lake-LP"}},
    {"index": 1325, "name": "bluez_output.4C.1", "description": "JBL BAR 300", "mute": False, "volume": _vol(27),
     "properties": {"device.bus": "bluetooth"}},
    {"index": 1400, "name": "safeer_link_zvok", "description": "TV (Safeer Link)", "mute": False, "volume": _vol(100),
     "properties": {}},
]
VHODI = [
    {"index": 1, "name": "bluez_output.4C.1.monitor", "properties": {"device.class": "monitor"}, "volume": _vol(100)},
    {"index": 56, "name": "alsa_input.mic", "description": "Digital Microphone", "mute": True, "volume": _vol(80),
     "active_port": "[In] Mic1", "ports": [{"name": "[In] Mic1", "description": "Digital Microphone", "type": "Mic"}],
     "properties": {"device.product.name": "Tiger Lake-LP"}},
]
TOKOVI = [
    {"index": 1268, "sink": 1325, "corked": True, "mute": False, "volume": {"mono": {"value_percent": "100%"}},
     "properties": {"application.name": "Safeer Browser", "application.process.binary": "WebKitWebProcess", "media.name": "error"}},
    {"index": 1301, "sink": 1325, "corked": False, "mute": False, "volume": _vol(70),
     "properties": {"application.name": "Safeer Browser", "application.process.binary": "WebKitWebProcess", "media.name": "YouTube"}},
    {"index": 1302, "sink": 54, "corked": False, "mute": False, "volume": _vol(50),
     "properties": {"application.name": "Rhythmbox", "application.process.binary": "rhythmbox", "media.name": "Pesem"}},
]


class Zvok(unittest.TestCase):
    def setUp(self):
        self.klici = []

        def pactl(argumenti, cas=4.0):
            self.klici.append(list(argumenti))
            if argumenti == ["get-default-sink"]:
                return 0, "bluez_output.4C.1\n"
            if argumenti == ["get-default-source"]:
                return 0, "alsa_input.mic\n"
            if argumenti[:2] == ["-f", "json"]:
                return 0, json.dumps({"sinks": IZHODI, "sources": VHODI, "sink-inputs": TOKOVI}[argumenti[3]])
            return 0, ""
        self.popravek = mock.patch.object(os_zvok, "_pactl", pactl)
        self.popravek.start()
        self.addCleanup(self.popravek.stop)

    def test_izhodi_vhodi_programi(self):
        izhodi = os_zvok.izhodi()
        # HDMI brez zaslona in navidezni izhod Linka nista na seznamu; privzeti je prvi.
        self.assertEqual([i["id"] for i in izhodi], ["bluez_output.4C.1", "alsa_output.speaker"])
        self.assertEqual((izhodi[0]["ime"], izhodi[0]["vrsta"], izhodi[0]["glasnost"]), ("JBL BAR 300", "bluetooth", 27))
        self.assertEqual((izhodi[1]["ime"], izhodi[1]["podnapis"], izhodi[1]["vrsta"]), ("Speaker", "Tiger Lake-LP", "zvocniki"))
        vhodi = os_zvok.vhodi()
        self.assertEqual([(v["id"], v["utisan"], v["vrsta"]) for v in vhodi], [("alsa_input.mic", True, "mikrofon")])
        programi = os_zvok.programi()
        self.assertEqual([p["ime"] for p in programi], ["Rhythmbox", "Safeer Browser"])
        brskalnik = programi[1]
        self.assertEqual((brskalnik["tokovi"], brskalnik["predvaja"], brskalnik["naslov"], brskalnik["izhod"]),
                         ([1268, 1301], True, "YouTube", "bluez_output.4C.1"))

    def test_dejanja_samo_za_znane(self):
        self.assertTrue(os_zvok.nastavi_izhod("alsa_output.speaker"))
        self.assertIn(["set-default-sink", "alsa_output.speaker"], self.klici)
        self.assertIn(["move-sink-input", "1302", "alsa_output.speaker"], self.klici)
        self.assertFalse(os_zvok.nastavi_izhod("; rm -rf ~"))
        self.assertFalse(os_zvok.nastavi_vhod("bluez_output.4C.1.monitor"))
        self.assertTrue(os_zvok.glasnost_programa("WebKitWebProcess|Safeer Browser", 180))
        self.assertIn(["set-sink-input-volume", "1301", "150%"], self.klici)
        self.assertTrue(os_zvok.premakni_program("rhythmbox|Rhythmbox", "bluez_output.4C.1"))
        self.assertFalse(os_zvok.premakni_program("rhythmbox|Rhythmbox", "neznan"))

    def test_naprave_linka(self):
        with tempfile.TemporaryDirectory() as mapa:
            os.makedirs(os.path.join(mapa, "safeer-link"))
            _pisi(os.path.join(mapa, "safeer-link", "stanje.json"), json.dumps({
                "povezan": True, "zvok": {"naprava": "tv-1", "ime": "Philips", "stanje": "tece"},
                "naprave": [{"id": "tv-1", "ime": "Philips", "zmoznosti": ["url", "audio"]},
                            {"id": "tel", "ime": "Telefon", "zmoznosti": ["url"]}]}))
            with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": mapa}):
                l = os_zvok.link_naprave()
                self.assertEqual([n["id"] for n in l["naprave"]], ["tv-1"])
                self.assertEqual(l["zvok"]["stanje"], "tece")
                _pisi(os.path.join(mapa, "safeer-link", "stanje.json"), json.dumps({"povezan": False, "naprave": [
                    {"id": "tv-1", "ime": "Philips", "zmoznosti": ["audio"]}]}))
                self.assertEqual(os_zvok.link_naprave()["naprave"], [])
            with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": os.path.join(mapa, "ni")}):
                self.assertEqual(os_zvok.link_naprave()["naprave"], [])


class Jbl(unittest.TestCase):
    AVAHI = ('+;enp1s0;IPv4;JBL\\032BAR\\032300;_jbl-product._tcp;local\n'
             '=;enp1s0;IPv4;JBL\\032BAR\\032300;_jbl-product._tcp;local;audiocast_3ab7.local;192.168.1.50;59152;'
             '"bootid=x" "security=https 3.0" "MAC=00:1B:44:11:3A:B7" "uuid=uuid:FF"\n'
             '=;enp1s0;IPv6;JBL\\032BAR\\032300;_jbl-product._tcp;local;audiocast_3ab7.local;fe80::1;59152;"MAC=00:1B:44:11:3A:B7"\n')

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": self.tmp.name})
        p.start()
        self.addCleanup(p.stop)

    def test_najdi_in_prepoznaj_izhod(self):
        r = mock.Mock(stdout=self.AVAHI)
        with mock.patch.object(os_jbl.shutil, "which", lambda x: "/usr/bin/" + x), \
                mock.patch.object(os_jbl.subprocess, "run", lambda *a, **k: r):
            self.assertEqual(os_jbl.najdi(), [{"ime": "JBL BAR 300", "naslov": "192.168.1.50", "mac": "00:1B:44:11:3A:B7"}])
        self.assertFalse(os_jbl.je_vrstica("bluez_output.00_1B_44_11_3A_B8.1"))     # izklopljeno
        os_jbl._shrani({"vklop": True, "bt": "00:1B:44:11:3A:B8", "naslov": "192.168.1.50", "ime": "JBL BAR 300"})
        self.assertTrue(os_jbl.je_vrstica("bluez_output.00_1B_44_11_3A_B8.1"))
        self.assertFalse(os_jbl.je_vrstica("bluez_output.00_11_22_33_44_55.1"))
        self.assertFalse(os_jbl.je_vrstica("alsa_output.speaker"))

    def test_potrdilo_samo_z_ujemajocim_odtisom(self):
        class Odgovor:
            def __init__(self, b): self.b = b
            def read(self): return self.b
            def __enter__(self): return self
            def __exit__(self, *a): return False
        self.assertFalse(os_jbl.prenesi_potrdilo(lambda url, timeout: Odgovor(b"ponaredek")))
        self.assertFalse(os.path.exists(os.path.join(os_jbl.mapa(), "Cert.pem")))
        self.assertFalse(os_jbl.ima_potrdilo())
        # brez potrdila ni ukazov, tudi ce je dodatek oznacen kot vklopljen
        os_jbl._shrani({"vklop": True, "naslov": "192.168.1.50"})
        with mock.patch.object(os_jbl, "_zahteva", side_effect=AssertionError("ne sme klicati")):
            self.assertFalse(os_jbl.preklopi("tv"))
        self.assertFalse(os_jbl.preklopi("reboot"))
        with self.assertRaises(ValueError):
            os_jbl._zahteva("192.168.0.1/../x", "getStatusEx")


class Stran(unittest.TestCase):
    def test_elementi_in_prevodi(self):
        html = _beri("assets", "os", "index.html")
        js = _beri("assets", "os", "os.js")
        # Elementi, ki jih stran ustvari sama (el.id = "..."), niso v index.html.
        sproti = set(re.findall(r'\.id = "([\w]+)"', js))
        for oznaka in set(re.findall(r'\$\("([\w]+)"\)', js)) - sproti:
            self.assertIn('id="%s"' % oznaka, html, oznaka)
        besedila = _beri("assets", "os", "besedila.js")
        glavni, _, dodatki = besedila.partition("\n};")
        bloki = re.split(r"\n  (sl|en|de|es|fr|it): \{", glavni)[1:]
        jeziki = dict(zip(bloki[0::2], bloki[1::2]))
        # Besedila, dodana za glavnim slovarjem (Object.assign po jezikih), veljajo enako: vsak kljuc v vseh jezikih.
        for j, blok in re.findall(r"Object\.assign\(BESEDILA_OS\.(\w+), \{(.*?)\}\);", dodatki, re.S):
            jeziki[j] += "\n" + blok
        self.assertEqual(sorted(jeziki), ["de", "en", "es", "fr", "it", "sl"])
        kljuci = {j: set(re.findall(r'(?:^|[\n{,])[ \t]*"?([\w-]+)"?:\s*"', v)) for j, v in jeziki.items()}
        for j in jeziki:
            self.assertEqual(kljuci[j], kljuci["sl"], j)
        rabljeni = set(re.findall(r'data-t="([\w-]+)"', html)) | set(re.findall(r'\bt\("([\w-]+)"\s*[,)]', js))
        self.assertFalse(rabljeni - kljuci["sl"], rabljeni - kljuci["sl"])
        # Vsak modul in orodje iz os_sistem ima besedilo.
        for m in os_sistem.MODULI:
            self.assertIn("m_" + m, kljuci["sl"])
        for o in os_sistem.ORODJA:
            self.assertIn("o_" + o, kljuci["sl"])

    def test_preimenovanje_naprave_pove_razlog(self):
        js = _beri("assets", "os", "os.js")
        besedila = _beri("assets", "os", "besedila.js")
        self.assertIn('t("napPreimenovanje") + razlogImena(r)', js)
        self.assertIn('var kljuc = "napIme_" + String((r && r.koda) || "");', js)
        # Kode, ki jih pri preimenovanju vrneta Safeer OS (_control_naprave) in Safeer Control (Preimenuj, napaka_huba).
        for koda in ("stari_control", "ni_controla", "hub_ni_znan", "sredisce_ne_zna", "naprava_ni_v_krogu", "naprava_ni_seznanjena"):
            self.assertEqual(besedila.count('"napIme_%s":' % koda), 6, koda)
        self.assertIn('return {"ok": False, "koda": "stari_control"}', _beri("safeer_os.py"))
        control = _beri("safeer_control.py")
        self.assertIn('"koda": "" if ok else n.get("koda", "")', control)

    def test_most_metode(self):
        js = _beri("assets", "os", "os.js")
        # Metode kataloga Medijskega centra (media*) so v core/os_katalog.py (Katalog.METODE).
        py = _beri("safeer_os.py") + _beri("core", "os_katalog.py")
        for metoda in set(re.findall(r'klic\("(\w+)"', js)):
            self.assertIn('"%s":' % metoda, py, metoda)

    def test_povezovanje_brez_vsiljevanja(self):
        py = _beri("safeer_os.py")
        js = _beri("assets", "os", "os.js")
        # Ob zagonu ni prijavnega okna; Naprave povedo, ali je v omrezju Safeer Link.
        self.assertNotIn('GLib.timeout_add(1200, lambda: (self._prijava(), False)[1])', py)
        self.assertIn('izid["hubi"] = hubi_v_omrezju(cakaj=hubi != "ozadje")', py)
        self.assertIn('t("novOpisHub", { ime: hubi[0].ime })', js)
        self.assertIn('id="napraveNamig"', _beri("assets", "os", "index.html"))
        link = _beri("assets", "link", "link.js")
        self.assertIn('prijava.ponovno = setTimeout', link)

    def test_scit_v_nastavitvah(self):
        html = _beri("assets", "os", "index.html")
        js = _beri("assets", "os", "os.js")
        py = _beri("safeer_os.py")
        self.assertIn('id="blokScit"', html)
        self.assertIn('stikalo("scitStikalo", "scit"', js)
        self.assertIn('klic("scitVklop", [v])', js)
        for k in ('"scit": self.scit.stanje', '"scitVklop"', "self.scit.zacni_ce_vklopljen()", "self.scit.koncaj()"):
            self.assertIn(k, py, k)
        besedila = _beri("assets", "os", "besedila.js")
        for k in ("scitNapaka_pravilo", "scitNapaka_ni_resolved", "scitNapaka_vrata", "scitNapaka_ni_omrezja"):
            self.assertIn(k + ":", besedila)
        for k in ("oglasi", "groznje", "prevare", "malware", "phishing", "botnet"):
            self.assertIn("scitKat_%s:" % k, besedila)

    def test_zvok_desni_klik_in_nastavitev(self):
        vrstica = _beri("assets", "os", "vrstica.js")
        js = _beri("assets", "os", "os.js")
        self.assertIn('$("sZvok").addEventListener("contextmenu"', vrstica)
        self.assertIn('klic("domov", ["zvok"])', vrstica)
        # Tudi plosca Zvok Nastavitev GNOME (Ubuntu) odpre stran Zvok Safeer OS (19. 10. 2026).
        self.assertIn('if (n.modul === "sound" || n.modul === "p:sound") { pojdi("zvok"); return; }', js)
        besedila = _beri("assets", "os", "besedila.js")
        for vrsta in ("zvocniki", "slusalke", "hdmi", "bluetooth", "usb", "mikrofon"):
            self.assertIn("tip_%s:" % vrsta, besedila)


if __name__ == "__main__":
    unittest.main()


class Samozagon(unittest.TestCase):
    """Safeer OS se ob prijavi v racunalnik zazene samo, ce je uporabnik to SAM vklopil v Nastavitvah. Do razlicice
    0.4.64 si je program zagon ob prijavi ob prvem odprtju vklopil sam (uporabnik ga je lahko le naknadno izklopil)."""

    def setUp(self):
        import safeer_os
        self.os_ = safeer_os
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.vnos = os.path.join(self.tmp.name, "autostart", "safeer-os.desktop")
        p = mock.patch.object(safeer_os, "SAMOZAGON", self.vnos)
        p.start()
        self.addCleanup(p.stop)
        self.shramba = os_programi.Shramba(os.path.join(self.tmp.name, "os.json"))

    def _odpri(self, **polja):
        """Zagon programa do prvega odprtja (do_activate) na laznem programu - brez zaslona, signalov in oken."""
        lazni = mock.Mock()
        lazni.delovna, lazni.okno, lazni.okno_delovna, lazni.namizje = False, None, None, False
        lazni._cakajoca_datoteka, lazni._cakajoca_ponudba = "", None
        lazni._prvic, lazni.posnetek, lazni.shramba = True, "", self.shramba
        lazni._zacni_s_predvajalnikom = False        # zagon s --predvajalnik ima svoj preizkus (test_os_predvajalnik_okno)
        # Delovna povrsina: Scit in zagon ob prijavi uredi _ob_namizju (skupno ob zagonu in ob _vklopi_delovno).
        lazni._namizje_pripravljeno = False
        lazni._delovna_v_ozadju = False              # Wayland: delovna samo s storitvami (SafeerOS._delovna_v_ozadju)
        lazni._ob_namizju = lambda: self.os_.SafeerOS._ob_namizju(lazni)
        for ime, vrednost in polja.items():
            setattr(lazni, ime, vrednost)
        with mock.patch.object(self.os_, "GLib"), mock.patch.object(self.os_, "Gio"):
            self.os_.SafeerOS.do_activate(lazni)
        return lazni

    def test_prvo_odprtje_zagona_ob_prijavi_ne_vklopi(self):
        lazni = self._odpri()
        lazni._ustvari_okno.assert_called_once()
        self.assertFalse(self.os_.je_samozagon())
        self.assertFalse(os.path.exists(self.vnos))            # program sam ne zapise nicesar

    def test_samodejno_vklopljen_zagon_ob_prijavi_se_ob_posodobitvi_enkrat_izklopi(self):
        """Stanje po starejsi razlicici: zagon ob prijavi je vklopil program. Prvi zagon nove razlicice ga izklopi;
        ko ga uporabnik potem v Nastavitvah vklopi sam, ostane vklopljen."""
        self.assertTrue(self.os_.nastavi_samozagon(True))
        self.shramba.set("samozagon", True)
        self._odpri()
        self.assertFalse(self.os_.je_samozagon())
        self.assertTrue(os.path.exists(self.vnos))             # vnos ostane, izklopljen (preglasi tudi sistemskega)
        lazni = mock.Mock()
        lazni.shramba = self.shramba
        self.assertTrue(self.os_.SafeerOS._samozagon(lazni, True))     # stikalo v Nastavitvah
        self._odpri()
        self._odpri(delovna=True)
        self.assertTrue(self.os_.je_samozagon())

    def test_tudi_ob_zagonu_kot_delovna_povrsina(self):
        self.assertTrue(self.os_.nastavi_samozagon(True))
        self.shramba.set("samozagon", True)
        lazni = self._odpri(delovna=True)
        lazni._ustvari_delovno.assert_called_once()
        self.assertFalse(self.os_.je_samozagon())

    def test_preverjevalni_zagon_ne_spreminja_nicesar(self):
        self.assertTrue(self.os_.nastavi_samozagon(True))
        self.shramba.set("samozagon", True)
        self._odpri(posnetek="/tmp/ni.png")
        self.assertTrue(self.os_.je_samozagon())


class PreimenovanjeNaprav(unittest.TestCase):
    """Ime naprave hrani sredisce in ga vidijo vse naprave: Safeer OS ga spremeni prek Controla (D-Bus Preimenuj)."""

    def test_preimenovanje_naprav(self):
        koren = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(koren, "safeer_os.py"), encoding="utf-8") as f:
            os_py = f.read()
        self.assertIn('"vseNaprave": vse_naprave', os_py)
        self.assertIn('"preimenujNapravo"', os_py)
        self.assertIn('_control_naprave("Preimenuj"', os_py)
        with open(os.path.join(koren, "safeer_control.py"), encoding="utf-8") as f:
            control = f.read()
        self.assertIn('<method name="Preimenuj">', control)
        self.assertIn('link_deljenje.preimenuj_napravo(', control)
        self.assertIn('"ta": n.get("id", "") == link._id()', control)
        with open(os.path.join(koren, "assets", "os", "os.js"), encoding="utf-8") as f:
            js = f.read()
        self.assertIn('klic("preimenujNapravo", [id, ime])', js)
        self.assertIn('klic("vseNaprave")', js)
        with open(os.path.join(koren, "assets", "os", "index.html"), encoding="utf-8") as f:
            html = f.read()
        self.assertIn('id="seznamNaprav"', html)
        with open(os.path.join(koren, "assets", "os", "besedila.js"), encoding="utf-8") as f:
            b = f.read()
        for kljuc in ("seznamNaprav", "preimenuj:", "shraniIme", "vnesiIme", "preimenovano", "napPreimenovanje", "preimenujNamig", "plat_tv", "plat_web"):
            self.assertEqual(b.count(kljuc + ("" if kljuc.endswith(":") else ":")), 6, kljuc)

    def test_posiljanje_datotek_napravi(self):
        """Most za »Poslji na napravo« v Datotekah: cilji so naprave z zmoznostjo "file" (brez tega racunalnika),
        oddaja gre prek Controla; starejsi Control, ki metode se nima, dobi svojo kodo."""
        import safeer_os
        naprave = [{"id": "tv", "ime": "TV", "platforma": "tv", "vrsta": "screen", "zmoznosti": ["file", "files"]},
                   {"id": "ura", "ime": "Ura", "platforma": "wear", "zmoznosti": ["remote"]},
                   {"id": "jaz", "ime": "Jaz", "platforma": "linux", "ta": True, "zmoznosti": ["file"]}]
        with mock.patch.object(safeer_os, "_control_naprave", return_value={"ok": True, "naprave": naprave}):
            self.assertEqual(safeer_os.naprave_za_posiljanje(),
                             [{"id": "tv", "ime": "TV", "platforma": "tv", "vrsta": "screen"}])
        with mock.patch.object(safeer_os, "_control_naprave", return_value={"ok": False, "koda": "ni_controla"}):
            self.assertEqual(safeer_os.naprave_za_posiljanje(), [])
        koren = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(koren, "safeer_os.py"), encoding="utf-8") as f:
            os_py = f.read()
        self.assertIn('"napraveZaPosiljanje": naprave_za_posiljanje', os_py)
        self.assertIn('"Poslji", str(a[0]) if a else ""', os_py)
        self.assertIn('"posljiStanje": lambda: _control_naprave("PosljiStanje", str(a[0]) if a else "")', os_py)
        # Neznana metoda na vodilu = tece starejsi Control.
        with mock.patch.object(safeer_os, "_zagotovi_control", return_value=True), \
                mock.patch.object(safeer_os.Gio, "bus_get_sync") as vodilo:
            vodilo.return_value.call_sync.side_effect = Exception(
                "GDBus.Error:org.freedesktop.DBus.Error.UnknownMethod: No such method “Poslji”")
            self.assertEqual(safeer_os._control_naprave("Poslji", "tv", "[]"), {"ok": False, "koda": "stari_control"})
            vodilo.return_value.call_sync.side_effect = Exception("Timeout was reached")
            self.assertEqual(safeer_os._control_naprave("Seznam")["koda"], "napaka")
