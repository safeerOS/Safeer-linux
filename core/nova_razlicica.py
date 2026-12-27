"""Nova razlicica tece takoj po namestitvi (lastnik, 18. 10. 2026: po `apt install` je stari Safeer OS tekel se dneve).

Paket .deb zamenja datoteke pod tekocim programom, Python pa ima staro kodo v pomnilniku - do odjave ali ponovnega zagona
racunalnika je tekla stara razlicica (in polovica nove: leni uvozi so brali nove module). Zdaj:

  * Spremljevalec: Gio.FileMonitor na mapi packaging/ namescenega programa (/usr/lib/safeer-os/packaging/VERSION_OS,
    /usr/lib/safeer-control/packaging/VERSION_CONTROL). dpkg datoteko zamenja s preimenovanjem iz .dpkg-new, zato
    spremljamo mapo. Ko je namestitev koncana (ni vec procesa dpkg/apt) in je razlicica v datoteki druga kot nasa, javi.
  * Cakanje: ponovni zagon samo, ko nic ne tece - predvajanje, klic (kamera, mikrofon ali deljenje zaslona v strani,
    gledanje ali deljenje zaslona v Linku), prenos (Splet, Link, posodobitev) - in ko ga uporabnik ne bo opazil: zaslon
    je zaklenjen ali uporabnik vsaj NEDEJAVEN_S ne dela nic (ce tega namizje ne pove, takoj, ko nic ne tece). Posodobitev,
    ki jo je uporabnik zagnal v Safeer OS, in gumb »Znova zazeni zdaj« ne cakata na nedejavnost.
  * Stanje: pred koncem se shranijo odprti zavihki Spleta in predvajanje (polozaj), nova razlicica jih obnovi. Datoteka je
    v XDG_RUNTIME_DIR (samo v pomnilniku, samo za uporabnika) in se po branju izbrise.
  * Zagon nove razlicice: proces pod zaganjalnikom (packaging/safeer-os-launcher, SAFEER_OS_NADZOR) konca s kodo
    KODA_ZNOVA in zaganjalnik zazene zaganjalnik nove razlicice (isti PID, profil AppArmor, nova pravila zaganjalnika);
    brez zaganjalnika se proces zamenja z novim (os.execv). Zapora je tekoca: konec gre skozi obicajni izhod (Scit vrne
    DNS, Link se pospravi, Mintov pult se vrne), kot bi uporabnik zaprl program.
"""
from __future__ import annotations

import json
import os
import stat
import sys
import time
from typing import Callable, Dict, Iterable, List, Optional, Sequence

#: Izhodna koda »zazeni novo razlicico« (EX_TEMPFAIL); zaganjalnik jo razume od 1.0.127 naprej.
KODA_ZNOVA = 75
#: Toliko sekund po zadnji spremembi mape packaging/ preverimo razlicico (dpkg zamenja vec datotek zaporedoma).
ZAMIK_S = 8
#: Kako pogosto cakanje preveri, ali je pravi trenutek za ponovni zagon.
POGLED_S = 20
#: Toliko sekund brez tipke in miske pomeni, da uporabnik ponovnega zagona ne bo opazil.
NEDEJAVEN_S = 120
#: Shranjeno stanje velja toliko sekund (stara datoteka ne sme obnoviti zavihkov ob naslednjem dnevu).
STANJE_VELJA_S = 600
#: Stanje za obnovo po sesutju (varuh, core/varuh_procesov.py): Safeer OS ga posname ob vsaki spremembi, zato je lahko
#: starejse od STANJE_VELJA_S, ce se dolgo ni nic spremenilo. Obnovi se samo ob ponovnem zagonu, ki ga sprozi varuh.
OBNOVA = "obnova.json"
OBNOVA_VELJA_S = 24 * 3600
NAJVEC_ZAVIHKOV = 50
#: Procesi, med katerimi namestitev paketov se tece (comm, najvec 15 znakov). Brez programov z oknom (synaptic,
#: aptitude): ti so lahko odprti ves dan, namestitev pa pri njih vedno izvede dpkg.
NAMESCANJE = ("dpkg", "apt", "apt-get", "unattended-upgr")
#: Kako pogosto ob izrecni zahtevi pogledamo, ali je namestitev koncana.
ZAHTEVA_POGLED_S = 2
#: Med dvema zagonoma dpkg iste namestitve je lahko kratek trenutek brez njega.
VRZEL_DPKG_S = 0.3
#: Razpakiran paket brez procesa dpkg/apt steje za namestitev najvec toliko casa: prekinjena namestitev ga pusti za vedno.
NEDOKONCANO_S = 120
#: Storitev Debiana in Ubuntuja, ki ves cas samo caka na izklop; comm ima enak kot unattended-upgrade, zato loci ukaz.
CAKALEC = "unattended-upgrade-shutdown"
#: Nacini zagona, ki jih nova razlicica ohrani (enkratni ukazi, npr. --magnet, se ne ponovijo).
NACINI = ("--namizje", "--delovna", "--okno", "--predvajalnik", "--ozadje")

BESEDILA: Dict[str, Dict[str, str]] = {
    "sl": {"naslov": "{program} {razlicica} je nameščen",
           "besedilo": "Nova različica se zažene sama, ko je ne boste uporabljali. Odprti zavihki in predvajanje ostanejo.",
           "zdaj": "Znova zaženi zdaj", "vredu": "V redu",
           "naslov_namesca": "{program} se posodablja",
           "namesca": "Namestitev še teče. Ko se konča in program nima drugega dela, se nova različica zažene sama. Če namestitev v terminalu čaka na odgovor, odgovorite nanj.",
           "naslov_pol": "Namestitev programa {program} ni dokončana",
           "pol": "Nekatere datoteke so morda še stare. Znova namestite zadnji paket Safeer s safeer.si. Program lahko vseeno zaženete znova."},
    "en": {"naslov": "{program} {razlicica} is installed",
           "besedilo": "The new version starts by itself when you are not using it. Open tabs and playback are kept.",
           "zdaj": "Restart now", "vredu": "OK",
           "naslov_namesca": "{program} is being updated",
           "namesca": "The installation is still running. When it finishes and the program is not busy, the new version starts by itself. If the installation is waiting for an answer in a terminal, answer it.",
           "naslov_pol": "The installation of {program} is not finished",
           "pol": "Some files may still be old. Install the latest Safeer package from safeer.si again. You can still restart the program."},
    "de": {"naslov": "{program} {razlicica} ist installiert",
           "besedilo": "Die neue Version startet von selbst, wenn Sie sie nicht verwenden. Offene Tabs und Wiedergabe bleiben erhalten.",
           "zdaj": "Jetzt neu starten", "vredu": "OK",
           "naslov_namesca": "{program} wird aktualisiert",
           "namesca": "Die Installation läuft noch. Sobald sie fertig ist und das Programm nichts anderes tut, startet die neue Version von selbst. Falls die Installation im Terminal auf eine Antwort wartet, beantworten Sie sie.",
           "naslov_pol": "Die Installation von {program} ist nicht abgeschlossen",
           "pol": "Einige Dateien sind möglicherweise noch alt. Installieren Sie das neueste Safeer-Paket von safeer.si erneut. Sie können das Programm trotzdem neu starten."},
    "es": {"naslov": "{program} {razlicica} está instalado",
           "besedilo": "La nueva versión se inicia sola cuando no la estés usando. Las pestañas abiertas y la reproducción se conservan.",
           "zdaj": "Reiniciar ahora", "vredu": "Aceptar",
           "naslov_namesca": "{program} se está actualizando",
           "namesca": "La instalación sigue en curso. Cuando termine y el programa no esté ocupado, la nueva versión se iniciará sola. Si la instalación espera una respuesta en la terminal, respóndela.",
           "naslov_pol": "La instalación de {program} no ha terminado",
           "pol": "Es posible que algunos archivos sigan siendo antiguos. Vuelve a instalar el último paquete de Safeer desde safeer.si. Aun así puedes reiniciar el programa."},
    "fr": {"naslov": "{program} {razlicica} est installé",
           "besedilo": "La nouvelle version démarre d'elle-même quand vous ne l'utilisez pas. Les onglets ouverts et la lecture sont conservés.",
           "zdaj": "Redémarrer maintenant", "vredu": "OK",
           "naslov_namesca": "{program} est en cours de mise à jour",
           "namesca": "L'installation est encore en cours. Une fois terminée et le programme inoccupé, la nouvelle version démarrera d'elle-même. Si l'installation attend une réponse dans un terminal, répondez-y.",
           "naslov_pol": "L'installation de {program} n'est pas terminée",
           "pol": "Certains fichiers sont peut-être encore anciens. Réinstallez le dernier paquet Safeer depuis safeer.si. Vous pouvez tout de même redémarrer le programme."},
    "it": {"naslov": "{program} {razlicica} è installato",
           "besedilo": "La nuova versione si avvia da sola quando non la usi. Le schede aperte e la riproduzione vengono mantenute.",
           "zdaj": "Riavvia ora", "vredu": "OK",
           "naslov_namesca": "{program} è in aggiornamento",
           "namesca": "L'installazione è ancora in corso. Quando termina e il programma non è occupato, la nuova versione si avvia da sola. Se l'installazione attende una risposta nel terminale, rispondi.",
           "naslov_pol": "L'installazione di {program} non è completata",
           "pol": "Alcuni file potrebbero essere ancora vecchi. Installa di nuovo l'ultimo pacchetto Safeer da safeer.si. Puoi comunque riavviare il programma."},
}


def besedila(jezik: str, program: str, razlicica: str) -> Dict[str, str]:
    b = BESEDILA.get((jezik or "en")[:2].lower(), BESEDILA["en"])
    return {k: v.format(program=program, razlicica=razlicica) for k, v in b.items()}


def sporocilo(cakanje: "Cakanje", jezik: str, program: str, razlicica: str) -> tuple:
    """(naslov, besedilo, gumbi) za obvestilo ali pogovorno okno. Med namestitvijo brez gumba: ne bi naredil nicesar."""
    b = besedila(jezik, program, razlicica)
    if cakanje.namestitev():
        return b["naslov_namesca"], b["namesca"], []
    pol = paketi_nedokoncani() == "half-installed"
    return b["naslov_pol" if pol else "naslov"], b["pol" if pol else "besedilo"], [("zdaj", b["zdaj"], cakanje.zdaj)]


def velja(koren: str, okolje: Optional[dict] = None) -> bool:
    """Samo namescen paket .deb: Flatpak in AppImage se posodobita drugace (stara mapa ostane nespremenjena), izvorne
    kode (razvoj) pa ne zaganjamo znova sami."""
    okolje = os.environ if okolje is None else okolje
    if okolje.get("FLATPAK_ID") or okolje.get("APPIMAGE"):
        return False
    if okolje.get("SAFEER_NOVA_RAZLICICA_MAPA"):      # preizkusi
        return True
    return os.path.abspath(koren).startswith("/usr/lib/")


def beri(pot: str) -> str:
    try:
        with open(pot, encoding="utf-8") as d:
            return d.read().strip()[:64]
    except OSError:
        return ""


def namescanje_tece(proc: str = "/proc", imena: Sequence[str] = NAMESCANJE) -> bool:
    """Ali tece dpkg ali apt (namestitev se ni koncana: postinst, sprozilci, druge pakete)."""
    try:
        vnosi = os.listdir(proc)
    except OSError:
        return False
    for vnos in vnosi:
        if not vnos.isdigit():
            continue
        try:
            with open(os.path.join(proc, vnos, "comm"), encoding="utf-8", errors="replace") as d:
                ime = d.read().strip()
        except OSError:
            continue
        if ime not in imena:
            continue
        try:
            with open(os.path.join(proc, vnos, "cmdline"), encoding="utf-8", errors="replace") as d:
                caka = ime == CAKALEC[:15] and CAKALEC in map(os.path.basename, d.read().split("\0"))
        except OSError:
            caka = False            # v dvomu namestitev se tece
        if not caka:
            return True
    return False


_paketi_prebrano: tuple = (None, "")        # (oznaka datoteke, izid): seznam paketov ima vec MB


def paketi_nedokoncani(pot: str = "/var/lib/dpkg/status") -> str:
    """"unpacked" ali "half-installed" (ta ima prednost), ce je tak kateri od paketov Safeer, sicer "" (med zagonoma dpkg procesa ni: kavlji, debconf).
    half-configured ne steje: datoteke so cele, ob neuspelem postinst pa bi tako ostal za vedno."""
    global _paketi_prebrano
    try:
        dnevnik = os.path.join(os.path.dirname(pot), "updates")     # prekinjen dpkg: stanje, ki ga v status se ni prepisal
        poti = [pot] + ([os.path.join(dnevnik, ime) for ime in sorted(os.listdir(dnevnik)) if ime.isdigit()] if os.path.isdir(dnevnik) else [])
        oznaka = [(p, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns) for p in poti for st in (os.stat(p),)]
        if oznaka == _paketi_prebrano[0]:
            return _paketi_prebrano[1]
        ime, stanja = b"", {}
        for p in poti:
            with open(p, "rb") as d:
                for v in d:
                    if v.startswith(b"Package: "):
                        ime = v[9:].strip()
                    elif v.startswith(b"Status: ") and ime.startswith(b"safeer"):
                        stanja[ime] = v.split()[-1].decode()
    except OSError:
        return ""
    izid = next((x for x in ("half-installed", "unpacked") if x in stanja.values()), "")
    _paketi_prebrano = (oznaka, izid)
    return izid


class Spremljevalec:
    """Javi novo razlicico v datoteki `pot`, ko je namestitev koncana: ob_novi(nova_razlicica) - najvec enkrat na razlicico."""

    def __init__(self, Gio, GLib, pot: str, trenutna: str, ob_novi: Callable[[str], None], zamik_s: int = ZAMIK_S,
                 namescanje: Callable[[], bool] = namescanje_tece) -> None:
        self.GLib = GLib
        self.pot, self.trenutna, self.ob_novi = pot, trenutna, ob_novi
        self.zamik_s = zamik_s
        self._namescanje = namescanje
        self._ime = os.path.basename(pot)
        self._casovnik = 0
        self._zapisano = False
        self.javljena = ""
        self._monitor = Gio.File.new_for_path(os.path.dirname(pot)).monitor_directory(
            Gio.FileMonitorFlags.WATCH_MOVES, None)
        self._monitor.connect("changed", self._ob_spremembi)

    def _ob_spremembi(self, _monitor, datoteka, druga, _dogodek) -> None:
        imena = {d.get_basename() for d in (datoteka, druga) if d is not None}
        if self._ime in imena:
            self.nacrtuj()

    def nacrtuj(self) -> None:
        if self._casovnik:
            self.GLib.source_remove(self._casovnik)
        self._casovnik = self.GLib.timeout_add_seconds(self.zamik_s, self._preveri)

    def _preveri(self) -> bool:
        self._casovnik = 0
        if self._namescanje():
            if not self._zapisano:
                self._zapisano = True
                print("[Safeer] nova razlicica: cakam na konec namestitve", file=sys.stderr, flush=True)
            self.nacrtuj()          # dpkg/apt se dela: pocakamo konec namestitve
            return False
        nova = beri(self.pot)
        if nova and nova != self.trenutna and nova != self.javljena:
            self.javljena = nova
            try:
                self.ob_novi(nova)
            except Exception as e:  # noqa: BLE001 - spremljanje ne sme podreti programa
                print("[Safeer] nova razlicica:", e, file=sys.stderr, flush=True)
        return False

    def ustavi(self) -> None:
        if self._casovnik:
            self.GLib.source_remove(self._casovnik)
            self._casovnik = 0
        try:
            self._monitor.cancel()
        except Exception:  # noqa: BLE001
            pass


class Cakanje:
    """Pocaka pravi trenutek za ponovni zagon in ga takrat izvede (glej opis modula).

    zaposleno() -> razlog ("" = nic ne tece); nedejaven_s() -> sekunde brez vnosa ali None (namizje ne pove);
    zaklenjeno() -> zaslon zaklenjen; izvedi() -> shrani stanje in konca. takoj: ne caka na nedejavnost."""

    def __init__(self, GLib, zaposleno: Callable[[], str], nedejaven_s: Callable[[], Optional[float]],
                 zaklenjeno: Callable[[], bool], izvedi: Callable[[], None], takoj=False,
                 ob_cakanju: Optional[Callable[[str], None]] = None, pogled_s: int = POGLED_S,
                 namescanje: Callable[[], bool] = namescanje_tece) -> None:
        self.GLib = GLib
        self.zaposleno, self.nedejaven_s, self.zaklenjeno, self.izvedi = zaposleno, nedejaven_s, zaklenjeno, izvedi
        self.takoj = takoj
        self._namescanje = namescanje
        self.ob_cakanju = ob_cakanju
        self.pogled_s = pogled_s
        self.razlog_zadnji = None
        self.koncano = False
        self.zahtevano = False
        self._povedano = set()      # kaj uporabnik ze ve: "namestitev" (brez gumba), "gumb"
        self._nedokoncano_od = None
        self._tiho = False
        self._vir = 0

    def razlog(self) -> str:
        """Zakaj se ne smemo zagnati znova ("" = zdaj je prav)."""
        z = self.zaposleno() or ""
        if z:
            return z
        if self._proces_tece():     # medtem se je zacela nova namestitev: zagnali bi napol zamenjano razlicico
            return "namestitev"
        takoj = self.takoj() if callable(self.takoj) else self.takoj
        if self.zahtevano or takoj or self.zaklenjeno():
            return ""
        n = self.nedejaven_s()
        if n is not None and n < NEDEJAVEN_S:
            return "uporabnik"
        return ""

    def zacni(self, tiho: bool = False) -> None:
        """tiho: uporabnik je kliknil in dobi pogovorno okno - prvega razloga ne ponovimo z obvestilom."""
        self._tiho = tiho
        if self._tik():
            self._vir = self.GLib.timeout_add_seconds(self.pogled_s, self._tik)
        self._tiho = False

    def zdaj(self) -> None:
        """Gumb »Znova zazeni zdaj«: prekine tudi prenos. Namestitev se mora koncati (sicer bi zagnali napol zamenjano
        razlicico): to povemo, in ce takrat se kaj tece, znova ponudimo gumb."""
        if self.koncano:
            return
        if self._med_namestitvijo():
            self._povedano = {"namestitev"}
            self.zahtevaj()
            if not self.koncano and self.ob_cakanju is not None:
                self.ob_cakanju("namestitev")
            return
        self._koncaj_cakanje()
        self.koncano = True
        self.izvedi()

    def zahtevaj(self) -> None:
        """Uporabnik zeli novo razlicico (odpira okno): ne cakamo na nedejavnost, prenosa ali klica pa ne prekinemo."""
        self._koncaj_cakanje()
        self.zahtevano = True
        if self._tik():
            self._vir = self.GLib.timeout_add_seconds(ZAHTEVA_POGLED_S, self._tik)

    def _proces_tece(self) -> bool:
        tece = self._namescanje()
        if tece:
            self._nedokoncano_od = None     # rok za nedokoncan paket tece od konca zadnjega procesa
        return tece

    def namestitev(self) -> bool:
        if self._proces_tece():
            return True
        if not paketi_nedokoncani():
            self._nedokoncano_od = None
            return False
        zdaj = time.monotonic()
        if self._nedokoncano_od is None:
            self._nedokoncano_od = zdaj
        return zdaj - self._nedokoncano_od < NEDOKONCANO_S

    def _med_namestitvijo(self) -> bool:
        """Zadnji pogled pred zagonom, dvakrat: Synaptic, aptitude in PackageKit zazenejo dpkg veckrat zapored."""
        if self.namestitev():
            return True
        time.sleep(VRZEL_DPKG_S)
        return self.namestitev()

    def _koncaj_cakanje(self) -> None:
        if self._vir:
            self.GLib.source_remove(self._vir)
            self._vir = 0

    def _tik(self) -> bool:
        if self.koncano:
            return False
        try:
            if self._nedokoncano_od is not None:
                self.namestitev()           # paket je medtem morda dokoncan: rok stare vrzeli ne velja za naslednjo
            razlog = self.razlog()
            if not razlog and paketi_nedokoncani() == "half-installed":
                # Datoteke so lahko mesane: delujocega programa ne zamenjamo sami, samo z gumbom »Znova zazeni zdaj«.
                razlog = "namestitev" if self.namestitev() else "nedokoncano"
            elif not razlog and self._med_namestitvijo():
                razlog = "namestitev"
        except Exception as e:  # noqa: BLE001 - pri dvomu pocakamo
            razlog = "napaka: %s" % e
        if razlog:
            if razlog != self.razlog_zadnji:
                print("[Safeer] nova razlicica caka: %s" % razlog, file=sys.stderr, flush=True)
            self.razlog_zadnji = razlog
            self._povej(razlog)
            return True
        self.koncano = True
        self._vir = 0
        self.izvedi()
        return False


    def _povej(self, razlog: str) -> None:
        """Najvec dve obvestili: med namestitvijo (brez gumba) in ko gumb »Znova zazeni zdaj« res deluje."""
        if self.ob_cakanju is None or "gumb" in self._povedano:
            return
        kaj = "namestitev" if razlog == "namestitev" or self.namestitev() else "gumb"
        if kaj not in self._povedano:
            self._povedano.add(kaj)
            if not self._tiho:
                self.ob_cakanju(razlog)


# ---------------------------------------------------------------------------------------------- stanje namizja
def _klic(Gio, GLib, ime: str, pot: str, vmesnik: str, metoda: str, vrne: str):
    vodilo = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    izid = vodilo.call_sync(ime, pot, vmesnik, metoda, None, GLib.VariantType(vrne), Gio.DBusCallFlags.NONE, 800, None)
    return izid.unpack()[0]


def nedejavnost_s(Gio, GLib) -> Optional[float]:
    """Sekunde brez tipke in miske: Muffin (Cinnamon) ali Mutter (GNOME) prek vodila seje, sicer razsiritev
    XScreenSaver na X11. None, ce tega ne pove nobeno.

    Wayland brez Mutterja (KDE, sway): XScreenSaver bi bral XWayland, ki vidi samo vnos v programe XWayland - med
    pisanjem v programu Wayland bi kazal »nedejaven« in nova razlicica bi zagnala znova sredi dela. Tam vrnemo 0
    (uporabnik je morda dejaven): ponovni zagon pocaka na zaklenjen zaslon ali gumb »Znova zazeni zdaj«."""
    for ime, pot in (("org.cinnamon.Muffin.IdleMonitor", "/org/cinnamon/Muffin/IdleMonitor/Core"),
                     ("org.gnome.Mutter.IdleMonitor", "/org/gnome/Mutter/IdleMonitor/Core")):
        try:
            return float(_klic(Gio, GLib, ime, pot, ime, "GetIdletime", "(t)")) / 1000.0
        except Exception:  # noqa: BLE001 - tega namizja ni
            continue
    from core import seja_prikaza
    if seja_prikaza.je_wayland():
        return 0.0
    return _nedejavnost_x11()


def _nedejavnost_x11() -> Optional[float]:
    if not os.environ.get("DISPLAY"):
        return None
    try:
        import ctypes
        import ctypes.util

        class _Info(ctypes.Structure):
            _fields_ = [("window", ctypes.c_ulong), ("state", ctypes.c_int), ("kind", ctypes.c_int),
                        ("til_or_since", ctypes.c_ulong), ("idle", ctypes.c_ulong), ("eventMask", ctypes.c_ulong)]
        x11 = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        xss = ctypes.CDLL(ctypes.util.find_library("Xss") or "libXss.so.1")
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XDefaultRootWindow.restype = ctypes.c_ulong
        x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        xss.XScreenSaverAllocInfo.restype = ctypes.POINTER(_Info)
        xss.XScreenSaverQueryInfo.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_Info)]
        zaslon = x11.XOpenDisplay(None)
        if not zaslon:
            return None
        try:
            info = xss.XScreenSaverAllocInfo()
            if not info or not xss.XScreenSaverQueryInfo(zaslon, x11.XDefaultRootWindow(zaslon), info):
                return None
            vrednost = float(info.contents.idle) / 1000.0
            x11.XFree(info)
            return vrednost
        finally:
            x11.XCloseDisplay(zaslon)
    except Exception:  # noqa: BLE001 - brez libXss ali X11
        return None


def zaslon_zaklenjen(Gio, GLib) -> bool:
    for ime, pot in (("org.cinnamon.ScreenSaver", "/org/cinnamon/ScreenSaver"),
                     ("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver"),
                     ("org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver")):
        try:
            return bool(_klic(Gio, GLib, ime, pot, ime, "GetActive", "(b)"))
        except Exception:  # noqa: BLE001
            continue
    return False


def zaposlenost_pogledov(Gtk, WebKit, okna: Optional[Iterable] = None) -> str:
    """Spletni pogledi v oknih procesa: zvok iz strani = »predvajanje«, kamera/mikrofon/deljenje zaslona = »klic«."""
    if okna is None:
        try:
            okna = list(Gtk.Window.list_toplevels())
        except Exception:  # noqa: BLE001
            okna = []
    nic = getattr(getattr(WebKit, "MediaCaptureState", None), "NONE", None)
    zvok = False
    sklad = list(okna)
    while sklad:
        g = sklad.pop()
        if isinstance(g, WebKit.WebView):
            for ime in ("get_camera_capture_state", "get_microphone_capture_state", "get_display_capture_state"):
                f = getattr(g, ime, None)
                try:
                    if f is not None and nic is not None and f() != nic:
                        return "klic"
                except Exception:  # noqa: BLE001
                    pass
            try:
                zvok = zvok or bool(g.is_playing_audio())
            except Exception:  # noqa: BLE001
                pass
        try:
            otrok = g.get_first_child()
        except Exception:  # noqa: BLE001
            otrok = None
        while otrok is not None:
            sklad.append(otrok)
            otrok = otrok.get_next_sibling()
    return "predvajanje" if zvok else ""


# ---------------------------------------------------------------------------------------------- shranjeno stanje
def pot_stanja(program: str, ime: str = "nova-razlicica.json") -> str:
    """Vsak program svojo datoteko (Safeer OS in Control v istem procesu: Control ne sme prebrati stanja Safeer OS)."""
    koren = os.environ.get("SAFEER_NOVA_RAZLICICA_MAPA") or os.environ.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid()
    return os.path.join(koren, program, ime)


def shrani_stanje(program: str, stanje: dict, ime: str = "nova-razlicica.json") -> bool:
    pot = pot_stanja(program, ime)
    try:
        os.makedirs(os.path.dirname(pot), mode=0o700, exist_ok=True)
        from core import shramba_json
        with shramba_json.atomsko_odpri(pot) as d:
            json.dump(dict(stanje, cas=time.time()), d, ensure_ascii=False)
        return True
    except OSError as e:
        print("[Safeer] stanje za novo razlicico:", e, file=sys.stderr, flush=True)
        return False


def preberi_stanje(program: str, razlicica: str = "", ime: str = "nova-razlicica.json",
                   velja_s: float = STANJE_VELJA_S) -> dict:
    """Shranjeno stanje (in datoteko izbrise); {} ce ga ni, je staro ali za drugo razlicico."""
    pot = pot_stanja(program, ime)
    try:
        # Samo navadna datoteka, ki je nasa in je drugi ne morejo pisati; simbolni povezavi ne sledimo (neodvisni
        # pregled 19. 10. 2026 - XDG_RUNTIME_DIR je sicer 0700, a odlocitev ne sme sloneti samo na tem).
        fd = os.open(pot, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, encoding="utf-8") as d:
            st = os.fstat(d.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o022:
                return {}
            stanje = json.load(d)
    except (OSError, ValueError):
        return {}
    finally:
        try:
            os.remove(pot)
        except OSError:
            pass
    if not isinstance(stanje, dict) or time.time() - float(stanje.get("cas") or 0) > velja_s:
        return {}
    if razlicica and stanje.get("v") and stanje.get("v") != razlicica:
        return {}
    return stanje


def zavihki(splet_objekti: Iterable) -> List[str]:
    """Naslovi odprtih zavihkov Spleta (http/https, brez podvojenih, najvec NAJVEC_ZAVIHKOV)."""
    izid: List[str] = []
    for splet in splet_objekti:
        # Ob hladnem zagonu zavihek se caka na zascito in naslova se nima.
        zascita = getattr(splet, "_zascita_zagona", None)
        caka = {id(p): u for p, u in zascita.cakajoci()} if zascita is not None else {}
        for z in list(getattr(splet, "zavihki", None) or []):
            try:
                # Uspan zavihek ima prazen get_uri, naslov hrani sam (splet_spanje.naslov_pogleda; brez uvoza: paketi).
                uri = str(caka.get(id(z["pogled"])) or getattr(z["pogled"], "_safeer_spi_uri", "")
                          or z["pogled"].get_uri() or "")
            except Exception:  # noqa: BLE001
                continue
            if uri.lower().startswith(("http://", "https://")) and uri not in izid:
                izid.append(uri)
    return izid[:NAJVEC_ZAVIHKOV]


def lokalni_medij(uri: str) -> str:
    """Pot datoteke za obnovo predvajanja ("" za tokove: njihov polozaj hrani »Nadaljuj z ogledom«, naslovi pa imajo
    lahko zetone streznikov, ki jih ne shranjujemo)."""
    uri = str(uri or "")
    if uri.startswith("file://"):
        from urllib.parse import unquote, urlparse
        uri = unquote(urlparse(uri).path)
    return uri if uri.startswith("/") and os.path.isfile(uri) else ""


# ---------------------------------------------------------------------------------------------- nova razlicica
def nacin_zagona(argv: Sequence[str]) -> List[str]:
    return [a for a in argv if a in NACINI]


def znova(spremenljivka_nadzora: str, skripta: str, argv: Sequence[str]) -> int:
    """Po koncu stare razlicice: KODA_ZNOVA, ce nas je zagnal zaganjalnik (ta zazene novega), sicer exec nove kode."""
    if os.environ.get(spremenljivka_nadzora) == str(os.getppid()):
        return KODA_ZNOVA
    for tok in (sys.stdout, sys.stderr):
        try:
            tok.flush()
        except Exception:  # noqa: BLE001
            pass
    from core import okolje_procesa, otroci
    # execv obide atexit: nasi dolgozivi otroci (ffmpeg, Safeer DRM, sway) bi ostali brez lastnika (naloga 41).
    otroci.pospravi_vse()
    py = okolje_procesa.python_ukaz()
    os.execv(py[0], py + [skripta, *nacin_zagona(argv)])
    return KODA_ZNOVA  # pragma: no cover - execv se ne vrne
