"""Odjemalec oddaljenega namizja Safeer Link.

Modul nima odvisnosti od GTK ali GStreamerja. Skrbi samo za protokol, pripenjanje
TLS potrdila in preslikavo vhodnih dogodkov; zato ga je mogoce preveriti brez zaslona.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import socket
import ssl
import struct
import threading
from collections import deque
from dataclasses import dataclass
from typing import Callable, Iterator, Optional, Tuple

from core import link_vticnik


#: Zakaj se je ogled zaslona druge naprave koncal (obvestilo {"konec": ...}), v jezikih vmesnika. Uporabnik vidi stavek,
#: ne oznake: prej je gledalec ob »zajem« (core/link_zaslon.ZajemPada) pokazal samo to besedo (10. 11. 2026).
BESEDILA_KONCA = {
    # Racunalnik je napravo umaknil iz ozjega kroga (core/link_zaslon.preveri_dostop).
    "dostop": {
        "sl": "Ta računalnik ti je odvzel upravljanje (ni več v ožjem krogu).",
        "en": "This computer has taken away your control (no longer in its inner circle).",
        "de": "Dieser Computer hat dir die Steuerung entzogen (nicht mehr im engen Kreis).",
        "es": "Este ordenador te ha retirado el control (ya no estás en su círculo de confianza).",
        "fr": "Cet ordinateur t'a retiré le contrôle (plus dans son cercle de confiance).",
        "it": "Questo computer ti ha tolto il controllo (non sei più nella sua cerchia ristretta).",
    },
    # Druga naprava je zacela svoj ogled istega racunalnika (core/link_zaslon.zacni).
    "prevzeto": {
        "sl": "Zaslon tega računalnika zdaj gleda druga naprava.",
        "en": "Another device is now viewing this computer’s screen.",
        "de": "Ein anderes Gerät sieht jetzt den Bildschirm dieses Computers.",
        "es": "Ahora otro dispositivo está viendo la pantalla de este ordenador.",
        "fr": "Un autre appareil regarde maintenant l’écran de cet ordinateur.",
        "it": "Ora un altro dispositivo sta guardando lo schermo di questo computer.",
    },
    "zaslon_spremenjen": {
        "sl": "Zaslon na tistem računalniku se je spremenil.",
        "en": "The screen on that computer has changed.",
        "de": "Der Bildschirm auf jenem Computer hat sich geändert.",
        "es": "La pantalla de ese ordenador ha cambiado.",
        "fr": "L’écran de cet ordinateur a changé.",
        "it": "Lo schermo di quel computer è cambiato.",
    },
    # Zajem slike na tistem racunalniku zapored pade (zaklenjen ali ugasnjen zaslon, odjava): kaj lahko naredi.
    "zajem": {
        "sl": "Zaslona računalnika, ki ga gledaš, trenutno ni mogoče prikazati. Na tistem računalniku prižgi in odkleni zaslon, nato poskusi znova čez minuto.",
        "en": "The screen of the computer you are viewing can't be shown right now. On that computer, turn on and unlock the screen, then try again in a minute.",
        "de": "Der Bildschirm des Computers, den du ansiehst, kann gerade nicht angezeigt werden. Schalte dort den Bildschirm ein und entsperre ihn, dann versuche es in einer Minute erneut.",
        "es": "Ahora no se puede mostrar la pantalla del ordenador que estás viendo. En ese ordenador, enciende y desbloquea la pantalla y vuelve a intentarlo dentro de un minuto.",
        "fr": "L'écran de l'ordinateur que tu regardes ne peut pas être affiché pour le moment. Sur cet ordinateur, allume et déverrouille l'écran, puis réessaie dans une minute.",
        "it": "Al momento non è possibile mostrare lo schermo del computer che stai guardando. Su quel computer accendi e sblocca lo schermo, poi riprova tra un minuto.",
    },
    # Ogled zdoma (core/link_neposredno): do naprave brez domacega naslova se pride samo prek Global Linka.
    "ni_naslova": {
        "sl": "{ime} zdaj ni dosegljiv neposredno. Za ogled zdoma mora biti Global Link vklopljen, naprava pa v krogu zaupanja.",
        "en": "{ime} can't be reached directly right now. To view it away from home, Global Link must be on and the device must be in your circle of trust.",
        "de": "{ime} ist gerade nicht direkt erreichbar. Für den Zugriff von unterwegs muss Global Link eingeschaltet und das Gerät in deinem Vertrauenskreis sein.",
        "es": "{ime} no está accesible directamente ahora. Para verlo fuera de casa, Global Link debe estar activado y el dispositivo en tu círculo de confianza.",
        "fr": "{ime} n'est pas joignable directement pour le moment. Pour le voir hors de chez toi, Global Link doit être activé et l'appareil dans ton cercle de confiance.",
        "it": "{ime} ora non è raggiungibile direttamente. Per vederlo fuori casa, Global Link dev'essere attivo e il dispositivo nella tua cerchia di fiducia.",
    },
    "posodobi_zdoma": {
        "sl": "Za ogled zdoma posodobi Safeer na napravi {ime}.",
        "en": "To view it away from home, update Safeer on {ime}.",
        "de": "Für den Zugriff von unterwegs aktualisiere Safeer auf {ime}.",
        "es": "Para verlo fuera de casa, actualiza Safeer en {ime}.",
        "fr": "Pour le voir hors de chez toi, mets à jour Safeer sur {ime}.",
        "it": "Per vederlo fuori casa, aggiorna Safeer su {ime}.",
    },
    # Linin zaslon (screen.start "lina", core/link_daljinec): odgovor racunalnika brez besedila v jeziku uporabnika.
    "ni_lininega_zaslona": {
        "sl": "Lina na tem računalniku zdaj nima vklopljenega zaslona.",
        "en": "Lina’s screen is not turned on on that computer right now.",
        "de": "Linas Bildschirm ist auf diesem Computer gerade nicht eingeschaltet.",
        "es": "La pantalla de Lina no está activada ahora en ese ordenador.",
        "fr": "L’écran de Lina n’est pas activé sur cet ordinateur pour le moment.",
        "it": "Lo schermo di Lina non è attivo su quel computer in questo momento.",
    },
    "ni_ozji_krog": {
        "sl": "Linin zaslon sme gledati samo naprava iz ožjega kroga tistega računalnika.",
        "en": "Only a device in that computer’s inner circle may view Lina’s screen.",
        "de": "Linas Bildschirm darf nur ein Gerät aus dem engen Kreis dieses Computers ansehen.",
        "es": "Solo un dispositivo del círculo de confianza de ese ordenador puede ver la pantalla de Lina.",
        "fr": "Seul un appareil du cercle de confiance de cet ordinateur peut voir l’écran de Lina.",
        "it": "Solo un dispositivo della cerchia ristretta di quel computer può vedere lo schermo di Lina.",
    },
    "ni_poti": {
        "sl": "Naprave ni bilo mogoče doseči ne neposredno ne prek Global Linka.",
        "en": "The device could not be reached, neither directly nor through Global Link.",
        "de": "Das Gerät war weder direkt noch über Global Link erreichbar.",
        "es": "No se pudo acceder al dispositivo, ni directamente ni a través de Global Link.",
        "fr": "Impossible de joindre l'appareil, ni directement ni par Global Link.",
        "it": "Impossibile raggiungere il dispositivo, né direttamente né tramite Global Link.",
    },
}


def sporocilo_konca(jezik, konec, sporocilo=None) -> str:
    """Besedilo za uporabnika ob koncu ogleda. Stavek, ki ga poslje racunalnik sam (npr. »prevzeto«), ima prednost;
    znana oznaka dobi besedilo v jeziku `jezik` (sicer anglesko), neznana ostane, kot je."""
    if sporocilo:
        return str(sporocilo)
    konec = str(konec or "")
    besedila = BESEDILA_KONCA.get(konec)
    if besedila is None:
        return konec
    return besedila.get(str(jezik or "en")[:2], besedila["en"])


OKVIR_SLIKA = 1
OKVIR_ZVOK = 2
OKVIR_OBVESTILO = 3
NAJVECJI_OKVIR = 8 * 1024 * 1024
#: Najdlje sme posiljanje enega dogodka vnosa cakati. Vnos posilja glavna zanka okna: ce naprava ne bere vec, okno
#: ne sme obstati do omejitve branja. Dogodek ima nekaj deset bajtov; kdor ga v tem casu ne vzame, ga ni vec.
ROK_VNOSA_S = 3.0
#: Najvec naslovov, ki jih gledalec poskusi za eno sejo, in cas za vsakega, kadar jih je vec. Naprava po
#: `screen.start` caka 30 s; stirje poskusi po 4 s se izidejo z rezervo.
NAJVEC_KANDIDATOV = 4
CAS_KANDIDATA_S = 4.0
#: Kadar obstaja tudi pot prek Huba naprave (Global Link), neposredni naslovi dobijo manj (stirje se izidejo v 10 s),
#: pot prek Huba pa 12 s (kot Android TV) - skupaj pod 30 s, kolikor racunalnik caka gledalca.
CAS_NEPOSREDNE_Z_REZERVO_S = 2.5
CAS_HUBA_S = 12.0


#: Video ponori po vrsti: gtk4paintablesink (paket gstreamer1.0-gtk4) slike rise v oknu GTK4, appsink (vedno ob appsrc)
#: jih da programu kot teksture, glimagesink odpre svoje okno. gtksink je GTK3 in ga v procesu GTK4 ne smemo naloziti.
PONORI = ("gtk4paintablesink", "appsink", "glimagesink")


def izberi_ponor(je_na_voljo: Callable[[str], bool]) -> str:
    """Izbere video ponor, ne da bi moral test uvoziti GStreamer."""
    for ponor in PONORI:
        if je_na_voljo(ponor):
            return ponor
    raise NapakaGledalca("Manjkajo video ponori gtk4paintablesink, appsink in glimagesink.")


def niz_cevovoda(ponor: str) -> str:
    """Vrne cevovod H.264 za izbrani podprti video ponor."""
    if ponor not in PONORI:
        raise NapakaGledalca("Nepodprt video ponor.")
    if ponor == "appsink":
        # BGRA: Gdk.MemoryFormat.B8G8R8A8; zadrzimo samo zadnjo sliko (sproti, brez zaostanka).
        izhod = ("video/x-raw,format=BGRA ! appsink name=ponor sync=false max-buffers=1 drop=true "
                 "emit-signals=true")
    else:
        izhod = f"{ponor} name=ponor sync=false"
    return (
        "appsrc name=vir is-live=true format=time do-timestamp=true block=false "
        # Brez alignment=au: vir poslje tok v kosih do 32 KB, ne po enotah (link_zaslon._crpaj). Z »au« je h264parse
        # vsak kos vzel kot celo sliko - vecja slika (kljucna, brezizgubna) je bila spodaj crna do naslednje kljucne
        # (izmerjeno 25. 10. 2026, zaslon-ostrina/zakasnitev_zanka.py). Razclenjevalnik zdaj sam sestavi enote.
        'caps="video/x-h264,stream-format=(string)byte-stream" '
        "! h264parse ! avdec_h264 ! videoconvert "
        f"! {izhod}"
    )


def preslikaj_tocko(x: float, y: float, sirina: float, visina: float,
                    sirina_slike: int, visina_slike: int, povecaj: bool = True) -> Optional[Tuple[float, float]]:
    """Tocko widgeta preslika v sliko z razmerjem stranic; crni rob vrne None.

    `povecaj=False`: slika se nikoli ne poveca (prikaz 1:1, ce je prostora dovolj - Gtk.ContentFit.SCALE_DOWN)."""
    if min(sirina, visina, sirina_slike, visina_slike) <= 0:
        return None
    merilo = min(sirina / sirina_slike, visina / visina_slike)
    if not povecaj:
        merilo = min(1.0, merilo)
    prikaz_sirina = sirina_slike * merilo
    prikaz_visina = visina_slike * merilo
    odmik_x = (sirina - prikaz_sirina) / 2.0
    odmik_y = (visina - prikaz_visina) / 2.0
    slika_x = (x - odmik_x) / merilo
    slika_y = (y - odmik_y) / merilo
    if slika_x < 0 or slika_y < 0 or slika_x > sirina_slike or slika_y > visina_slike:
        return None
    return slika_x, slika_y


class NapakaGledalca(RuntimeError):
    """Napaka protokola ali varnostnega preverjanja."""


def normalen_odtis(odtis: str) -> str:
    """Odtis SHA-256 pretvori v 64 malih sestnajstiskih znakov."""
    cist = "".join(z for z in str(odtis or "").lower() if z in "0123456789abcdef")
    if len(cist) != 64:
        raise NapakaGledalca("Neveljaven odtis potrdila.")
    return cist


def _naslov_naprave(naslov: str) -> bool:
    """Ali je `naslov` iz odgovora naprave naslov IPv4, na katerem jo ima smisel iskati: stiri desetiska stevila
    brez vodilnih nicel; zanka (127.x), 0.x ter skupinski in rezervirani naslovi (224 in vec) odpadejo. Ime
    gostitelja ni naslov - gledalec zaradi odgovora naprave ne sprasuje DNS."""
    deli = naslov.split(".")
    if len(deli) != 4:
        return False
    for d in deli:
        if not (d.isascii() and d.isdigit()) or len(d) > 3 or (len(d) > 1 and d[0] == "0"):
            return False
    stevila = [int(d) for d in deli]
    return max(stevila) <= 255 and stevila[0] not in (0, 127) and stevila[0] < 224


def kandidati_naslovov(naslov: str, hosts=None) -> list:
    """Naslovi, na katerih gledalec isce napravo: najprej naslov iz seznama naprav Safeer Linka, nato tisti, ki
    jih je naprava sama nastela v odgovoru na `screen.start` (`hosts`). Vsak samo enkrat, najvec
    NAJVEC_KANDIDATOV (docs/LINK-MESH.md, pravilo 8)."""
    izid = []
    prvi = str(naslov or "").strip()
    if prvi:
        izid.append(prvi)
    for h in hosts if isinstance(hosts, (list, tuple)) else ():
        if len(izid) >= NAJVEC_KANDIDATOV:
            break
        h = h.strip() if isinstance(h, str) else ""
        if h and h not in izid and _naslov_naprave(h):
            izid.append(h)
    return izid[:NAJVEC_KANDIDATOV]


def razcleni_odgovor(odgovor: dict) -> dict:
    """Preveri odgovor ukaza screen.start in vrne podatke seje."""
    if not isinstance(odgovor, dict):
        raise NapakaGledalca("Naprava je vrnila neveljaven odgovor.")
    if odgovor.get("ok") is False:
        raise NapakaGledalca(str(odgovor.get("message") or "Naprava je zahtevo zavrnila."))
    podatki = odgovor.get("data") if isinstance(odgovor.get("data"), dict) else odgovor
    try:
        vrata = int(podatki.get("port"))
    except (TypeError, ValueError):
        vrata = 0
    zeton = str(podatki.get("token") or "")
    if not 1 <= vrata <= 65535 or not zeton or len(zeton) > 512:
        raise NapakaGledalca("Odgovor naprave nima veljavne seje zaslona.")
    return {
        **podatki,
        "port": vrata,
        "fp": normalen_odtis(str(podatki.get("fp") or "")),
        "token": zeton,
    }


class RazclenjevalnikOkvirjev:
    """Sprotno razclenjevanje okvirjev vrste + dolzine + telesa."""

    def __init__(self, najvec: int = NAJVECJI_OKVIR) -> None:
        self._podatki = bytearray()
        self.najvec = najvec

    def dodaj(self, kos: bytes) -> list[Tuple[int, bytes]]:
        if kos:
            self._podatki.extend(kos)
        izid = []
        while len(self._podatki) >= 5:
            vrsta = self._podatki[0]
            dolzina = int.from_bytes(self._podatki[1:5], "big")
            if dolzina <= 0 or dolzina > self.najvec:
                raise NapakaGledalca("Neveljavna dolzina okvirja.")
            if len(self._podatki) < 5 + dolzina:
                break
            telo = bytes(self._podatki[5:5 + dolzina])
            del self._podatki[:5 + dolzina]
            izid.append((vrsta, telo))
        return izid


TIPKE = {
    "Return": "vnasalka", "KP_Enter": "vnasalka", "Escape": "ubezna",
    "BackSpace": "vracalka", "Delete": "brisalka", "Tab": "tabulator",
    "space": "presledek", "Left": "levo", "Right": "desno", "Up": "gor", "Down": "dol",
    "Page_Up": "stran_gor", "Page_Down": "stran_dol", "Home": "zacetek", "End": "konec",
    "Control_L": "ctrl", "Control_R": "ctrl", "Alt_L": "alt", "Alt_R": "alt",
    "Shift_L": "shift", "Shift_R": "shift", "Super_L": "super", "Super_R": "super",
}
for _st in range(1, 13):
    TIPKE["F%d" % _st] = "f%d" % _st


def preslikaj_tipko(ime: str, besedilo: str = "", dol: Optional[bool] = None) -> Optional[dict]:
    """GTK-jevo ime tipke spremeni v dogodek protokola.

    Znaki se posljejo kot besedilo UTF-8, zato ostanejo sumniki in drugi znaki celi.
    Krmilke ter posebne tipke se posljejo kot pritisnjena/spuscena tipka.
    """
    oznaka = TIPKE.get(str(ime or ""))
    if oznaka:
        if dol is None:
            return {"vrsta": "tipka", "tipka": oznaka}
        return {"vrsta": "tipka_dol" if dol else "tipka_gor", "tipka": oznaka}
    if dol is not False and besedilo and all(ord(z) >= 32 for z in besedilo):
        return {"vrsta": "besedilo", "besedilo": besedilo}
    return None


def bliznjicna_tipka(znak: str, dol: bool, ctrl_alt_super: bool, drzane: set) -> Optional[dict]:
    """Crka ali stevka ob drzani krmilki (Ctrl, Alt, Super) gre kot pritisk in spust TIPKE, ne kot besedilo: krmilke so
    ze poslane, zato racunalnik dobi celo bliznjico (tudi Ctrl+Shift+T, Alt+F). `drzane`: crke, ki so tako sle dol -
    njihov spust velja tudi, ce je krmilka spuscena prej. None: ni bliznjica, tipka gre po obicajni poti."""
    crka = str(znak or "").lower()
    if len(crka) != 1 or not (crka.isascii() and crka.isalnum()):
        return None
    if dol and ctrl_alt_super:
        drzane.add(crka)
        return {"vrsta": "tipka_dol", "tipka": crka}
    if not dol and crka in drzane:
        drzane.discard(crka)
        return {"vrsta": "tipka_gor", "tipka": crka}
    return None


def niz_zvoka(glava_zvok) -> Optional[str]:
    """Cevovod GStreamer za zvok racunalnika iz glave toka ({"hz", "kanali", "oblika": "s16le"}); None, ce ga ni.
    Vrsta z iztekanjem starega drzi zamik pod 0,2 s."""
    if not isinstance(glava_zvok, dict) or glava_zvok.get("oblika") != "s16le":
        return None
    hz, kanali = glava_zvok.get("hz"), glava_zvok.get("kanali")
    if type(hz) is not int or type(kanali) is not int or not 8000 <= hz <= 192000 or kanali not in (1, 2):
        return None
    return ("appsrc name=zvok is-live=true format=time do-timestamp=true block=false "
            f'caps="audio/x-raw,format=S16LE,rate={hz},channels={kanali},layout=interleaved" '
            "! queue leaky=downstream max-size-time=200000000 max-size-buffers=0 max-size-bytes=0 "
            "! audioconvert ! audioresample ! autoaudiosink sync=false")


#: Po pretrgani povezavi gledalec sam poskusi znova s temi zamiki (s); seja, ki je zdrzala STABILNA_SEJA_S, poskuse povrne.
ZAMIKI_OBNOVE_S = (1.0, 3.0, 8.0)
STABILNA_SEJA_S = 30.0


class Obnova:
    """Kdaj naj gledalec po izgubljeni povezavi poskusi znova. Brez ene uspele povezave nikoli."""

    def __init__(self) -> None:
        self.ponastavi()
        self._bila = False

    def ponastavi(self) -> None:
        self.poskusov = 0
        self._od = None

    def povezano(self, zdaj: float) -> None:
        self._bila, self._od = True, zdaj

    def naslednji(self, zdaj: float) -> Optional[float]:
        if self._od is not None and zdaj - self._od >= STABILNA_SEJA_S:
            self.poskusov = 0
        self._od = None
        if not self._bila or self.poskusov >= len(ZAMIKI_OBNOVE_S):
            return None
        self.poskusov += 1
        return ZAMIKI_OBNOVE_S[self.poskusov - 1]


class Zaostanek:
    """Starost najstarejse slike, ki se caka dekoder. Vrsta pred njim (appsrc) nima meje: naprava, ki dekodiranja ne
    dohaja, bi kazala vse starejso sliko, omrezje pa tega ne pokaze, ker so podatki ze prevzeti."""

    #: Slika je prestara, ko caka toliko casa; ukrepamo, ko to traja in se vrsta ne krajsa (po premoru omrezja pridejo
    #: slike naenkrat in jih dekoder dohiti sam).
    NAJVEC_S, TRAJA_S = 0.5, 1.5

    def __init__(self) -> None:
        self._vstavljeno = 0
        self._cakajo: deque = deque()     # (cas, koliko bajtov je bilo vstavljenih s to sliko vred)
        self._od: Optional[float] = None
        self._ob_zacetku = 0

    def vstavljeno(self, bajtov: int, v_vrsti: int, zdaj: float) -> bool:
        """Po vsaki vstavljeni sliki; `v_vrsti` = bajti, ki jih dekoder se ni vzel. True: trajno ne dohaja."""
        self._vstavljeno += bajtov
        self._cakajo.append((zdaj, self._vstavljeno))
        while self._cakajo and self._cakajo[0][1] <= self._vstavljeno - v_vrsti:
            self._cakajo.popleft()
        if not self._cakajo or zdaj - self._cakajo[0][0] < self.NAJVEC_S:
            self._od = None
            return False
        if self._od is not None and zdaj - self._od < self.TRAJA_S:
            return False
        ne_dohaja = self._od is not None and v_vrsti > 0.95 * self._ob_zacetku
        self._od, self._ob_zacetku = zdaj, v_vrsti
        return ne_dohaja


@dataclass
class Glava:
    sirina: int
    visina: int
    fps: int
    podatki: dict


class Gledalec:
    """Ena TLS seja oddaljenega zaslona."""

    def __init__(self, naslov: str, seja: dict, cas_povezave: float = 8.0,
                 vrata_huba: Optional[Callable[[], int]] = None, jezik: str = "sl") -> None:
        """`vrata_huba`: krajevna vrata (127.0.0.1) do Huba te naprave prek Global Linka; None = te poti ni."""
        self.vrata_huba = vrata_huba
        self.jezik = jezik
        #: Naslov iz seznama naprav je pravi domaci naslov: potem gre neposredna pot pred Hubom.
        self.neposredni_prvi = bool(str(naslov or "").strip()) and not str(naslov).strip().startswith("127.")
        self.seja = razcleni_odgovor(seja)
        #: Naslovi, ki jih povezi() poskusi po vrsti; `naslov` je po povezavi tisti, ki je uspel.
        self.kandidati = kandidati_naslovov(naslov, self.seja.get("hosts"))
        self.naslov = self.kandidati[0] if self.kandidati else ""
        self.cas_povezave = cas_povezave
        #: Povezava TLS, ovita za dve niti (core/link_vticnik.py); None, dokler seja ne tece.
        self.vticnica = None
        self._pisanje = threading.Lock()

    @staticmethod
    def _vrstica(vhod, najvec: int = 4096) -> bytes:
        zbrano = bytearray()
        while len(zbrano) < najvec:
            znak = vhod.recv(1)
            if not znak or znak == b"\n":
                break
            zbrano.extend(znak)
        if not zbrano or len(zbrano) >= najvec:
            raise NapakaGledalca("Streznik ni vrnil veljavne glave.")
        return bytes(zbrano)

    def _odpri(self, naslov: str, cas: float, vrata: Optional[int] = None):
        """TCP in TLS do enega naslova; vrne povezavo samo, ce se odtis potrdila ujema z odtisom seje. Zeton
        gre na pot sele po tem - naprava na napacnem naslovu ga ne vidi."""
        surova = socket.create_connection((naslov, self.seja["port"] if vrata is None else vrata), cas)
        varna = None
        try:
            surova.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            kontekst = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            kontekst.check_hostname = False
            kontekst.verify_mode = ssl.CERT_NONE
            varna = kontekst.wrap_socket(surova, server_hostname=naslov)
            # Brez potrdila (getpeercert vrne None) je to napaka gledalca, ne TypeError (neodvisni pregled 19. 10. 2026).
            der = varna.getpeercert(binary_form=True) or b""
            if not der:
                raise NapakaGledalca("Strežnik ni poslal potrdila.")
            dejanski = hashlib.sha256(der).hexdigest()
            if not hmac.compare_digest(dejanski.encode(), str(self.seja.get("fp") or "").encode()):
                raise NapakaGledalca("Odtis potrdila se ne ujema.")
            # Rokovanje je mimo: od tu velja cas cele seje, ne krajsi cas enega poskusa.
            varna.settimeout(self.cas_povezave)
            return surova, varna
        except Exception:
            # Po wrap_socket je surova odklopljena (detach): zapreti je treba ovito vticnico, sicer ostane deskriptor
            # odprt do pobiranja smeti - prej ob vsakem napacnem odtisu (naloga 45).
            try:
                (varna if varna is not None else surova).close()
            except OSError as e:
                print("[Gledalec] zapiranje povezave:", type(e).__name__, flush=True)
            raise

    def _odpri_prek_huba(self, vrata_huba: Callable[[], int]):
        """Pot zdoma: Hub naprave povezavo preda seji zaslona (core/link_hub_streznik._namizje; isto kot Android TV).
        Hub ima isto potrdilo kot seja, zato velja isti pripet odtis; zeton gre na pot sele po njem."""
        zeton = self.seja["token"]
        if not all("!" <= z <= "~" for z in zeton):          # presledek ali nova vrstica bi bila druga glava
            raise NapakaGledalca("Odgovor naprave nima veljavne seje zaslona.")
        vrata = int(vrata_huba())
        if not 1 <= vrata <= 65535:                         # zaprt rele ima vrata 0: ne na vrata seje
            raise NapakaGledalca(sporocilo_konca(self.jezik, "ni_poti"))
        surova, varna = self._odpri("127.0.0.1", CAS_HUBA_S, vrata)
        try:
            varna.settimeout(CAS_HUBA_S)
            varna.sendall(("GET /cast/desktop HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nUpgrade: safeer-desktop\r\n"
                           "Connection: Upgrade\r\nX-Safeer-Desktop: %s\r\n\r\n" % (vrata, zeton)).encode("ascii"))
            stanje = self._vrstica(varna)
            # Glavo odgovora preberemo do prazne vrstice in niti bajta vec: za njo je ze pretok seje.
            for _ in range(32):
                if self._vrstica(varna) == b"\r":
                    break
            else:
                raise NapakaGledalca(sporocilo_konca(self.jezik, "ni_poti"))
            if not stanje.startswith(b"HTTP/1.1 101 "):
                raise NapakaGledalca(sporocilo_konca(self.jezik, "ni_poti"))
            varna.settimeout(self.cas_povezave)
        except Exception:
            varna.close()
            raise
        return surova, varna

    def povezi(self) -> Glava:
        # Pot prek Huba samo, ce jo racunalnik potrdi v odgovoru na screen.start (starejsi Safeer polja nima).
        hub = self.vrata_huba if self.seja.get("relay") is True else None
        if not self.kandidati and hub is None:
            raise NapakaGledalca("Naprava nima omreznega naslova.")
        # En naslov dobi ves cas; vec naslovov si ga razdeli, da napacen prvi ne porabi cakanja naprave.
        cas = self.cas_povezave if len(self.kandidati) == 1 else min(self.cas_povezave, CAS_KANDIDATA_S)
        poti: list = list(self.kandidati)
        if hub is not None:
            cas = CAS_NEPOSREDNE_Z_REZERVO_S
            poti.insert(len(poti) if self.neposredni_prvi else 0, None)          # None = prek Huba
        surova = varna = None
        zadnja: Optional[Exception] = None
        prek_huba = False
        for naslov in poti:
            try:
                surova, varna = self._odpri_prek_huba(hub) if naslov is None else self._odpri(naslov, cas)
            except NapakaGledalca as e:
                zadnja = e                  # na tem naslovu je druga naprava (drug odtis): naslednji
                continue
            except (OSError, ValueError):
                # Uporabnik naj vidi razumljiv stavek, ne sistemske napake ("timed out", "[Errno 113] ...").
                zadnja = NapakaGledalca(
                    "Naprave ni bilo mogoče doseči. Preveri, ali sta obe napravi v istem omrežju."
                    if hub is None else sporocilo_konca(self.jezik, "ni_poti"))
                continue
            prek_huba = naslov is None
            self.naslov = "127.0.0.1" if prek_huba else naslov
            break
        if varna is None:
            raise zadnja or NapakaGledalca("Naprava nima omreznega naslova.")
        try:
            if not prek_huba:                       # Hubu smo zeton ze dali v zahtevi
                varna.sendall(("SAFEER-ZASLON " + self.seja["token"] + "\n").encode("utf-8"))
            podatki = json.loads(self._vrstica(varna).decode("utf-8"))
            if not isinstance(podatki, dict):
                raise ValueError
            # Okvirje bere ena nit, vnos (miska, tipke) posilja druga - glavna zanka okna. Vticnica TLS s
            # casovno omejitvijo tega sama ne prenese: bralni niti lazno javi konec povezave. Izmerjeno v krogu
            # 106 pri 125 dogodkih vnosa na sekundo: prava seja (zajem zaslona, 60 kosov/s) se je prekinila po
            # 212 s, seja z napravo iz preizkusa (60 okvirjev po 20 KB/s) po 6 do 91 s.
            vticnica = link_vticnik.zavaruj(varna)
            if isinstance(vticnica, link_vticnik.VarnaTls):
                vticnica.nastavi_rok_pisanja(ROK_VNOSA_S)
            glava = Glava(max(1, int(podatki.get("w", 1920))), max(1, int(podatki.get("h", 1080))),
                          max(1, int(podatki.get("fps", 30))), podatki)
            self.vticnica = vticnica          # sele po veljavni glavi
            return glava
        except Exception:
            try:
                varna.close()                      # surova je po wrap_socket odklopljena
            except OSError:
                pass
            raise

    def okvirji(self) -> Iterator[Tuple[int, bytes]]:
        vticnica = self.vticnica
        if vticnica is None:
            raise NapakaGledalca("Gledalec ni povezan.")
        while True:
            glava = self._preberi_natanko(vticnica, 5)
            vrsta, dolzina = glava[0], struct.unpack(">I", glava[1:])[0]
            if dolzina <= 0 or dolzina > NAJVECJI_OKVIR:
                raise NapakaGledalca("Neveljavna dolzina okvirja.")
            yield vrsta, self._preberi_natanko(vticnica, dolzina)

    @staticmethod
    def _preberi_natanko(vticnica, koliko: int) -> bytes:
        deli = bytearray()
        while len(deli) < koliko:
            try:
                kos = vticnica.recv(koliko - len(deli))
            except socket.timeout:
                # Slika tece ves cas (tudi mirno namizje); tisina, daljsa od omejitve, pomeni, da naprave ni vec.
                raise NapakaGledalca("Naprava se ne odziva.") from None
            except OSError:
                # Uporabnik naj vidi razumljiv stavek, ne sistemske napake ("[Errno 104] Connection reset by peer").
                raise NapakaGledalca("Povezava z napravo je bila prekinjena.") from None
            if not kos:
                raise NapakaGledalca("Povezava z napravo je bila prekinjena.")
            deli.extend(kos)
        return bytes(deli)

    def poslji(self, dogodek: dict) -> None:
        vticnica = self.vticnica             # zapri() iz druge niti jo lahko medtem odstrani
        if vticnica is None:
            return
        vrstica = json.dumps(dogodek, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
        with self._pisanje:
            vticnica.sendall(vrstica)

    def zapri(self) -> None:
        vticnica, self.vticnica = self.vticnica, None
        if vticnica is not None:
            try:
                vticnica.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                vticnica.close()
            except OSError:
                pass


__all__ = ["Gledalec", "Glava", "NapakaGledalca", "RazclenjevalnikOkvirjev", "razcleni_odgovor",
           "izberi_ponor", "niz_cevovoda", "niz_zvoka", "bliznjicna_tipka", "Obnova", "Zaostanek", "preslikaj_tocko", "preslikaj_tipko", "normalen_odtis",
           "OKVIR_SLIKA", "OKVIR_ZVOK", "OKVIR_OBVESTILO"]
