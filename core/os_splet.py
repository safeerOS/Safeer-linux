"""Vdelani Safeer Browser za razdelek Splet v Safeer OS.

Varnostna pravila niso podvojena: uporablja iste nastavitve, filtre, skripte,
BankGuard in podpisan vir grozenj kot Safeer Browser.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import pathlib
import secrets
import shutil
import subprocess
import threading
import time
import re
import urllib.parse
import weakref
from html import escape as _escape_html
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

from core import (adblock, dovoljenja_strani, drm, odlozisce_varuh, os_lupina, os_stabilnost, ozadje_strani,
                  pojavna_okna, safeer_drm, scit_pravila, splet_prenosi, splet_skripte, splet_spanje, splet_temno, zascita,
                  zasebni_webkit)
from core.config import ConfigManager, SEARCH_ENGINES, naslov_ali_iskanje, normalize_web_url, prikazni_naslov
from core import external_apps
from core import link_urejanje
from core.doh_proxy import (DOH_PROVIDERS, IZBIRE_DNS, IZBIRE_NAPREJ, PRIVZETI_DNS, PRIVZETI_NAPREJ, doh_iz_nastavitev,
                             naprej_iz, nastavitve_posrednika, preizkusi_dns, razcleni_po_meri, shrani_naprej,
                             ustavi_doh_proxy)
from core.os_scit import je_zanka_naprej
from core.filter_lists import FILTER_ID


#: Zeton mostu safeer v Spletu, ustvari se ob zagonu procesa.
ZETON_MOSTU = secrets.token_urlsafe(32)

MOST_JS = r"""
(function () {
  "use strict";
  var zeton = "__ZETON__";
  // Izvirnike vzamemo ob zacetku dokumenta, pred skriptami strani (napadalski pregled 5. 11. 2026): prej je most
  // ob vsakem klicu poklical JSON.stringify(m) in postMessage s predmetom z zetonom - stran, ki ju prepise (ali doda
  // Object.prototype.toJSON oziroma setter "t"), je zeton dobila. Zdaj zeton nikoli ni v predmetu: sporocilo
  // klicatelja pretvorimo v niz BREZ zetona, zeton dodamo z zdruzevanjem nizov in niz oddamo z izvirnim postMessage.
  // "use strict": funkcije strani, ki jih JSON klice (toJSON, getterji), ne vidijo nasih prek .caller/.arguments.
  var vNiz = JSON.stringify, uporabi = Reflect.apply, jeTabela = Array.isArray, odrezi = String.prototype.slice;
  var rokovalnik = null, oddaj = null;
  try { rokovalnik = window.webkit.messageHandlers.safeer; oddaj = rokovalnik.postMessage; } catch (e) {}
  var most = {
    poslji: function (sporocilo) {
      // Samo navaden predmet; drugo zavrnemo (prej bi niz ali stevilo slo naprej brez zetona).
      if (typeof sporocilo !== "object" || sporocilo === null || uporabi(jeTabela, null, [sporocilo])) {
        console.warn("SafeerSplet.poslji: sporocilo mora biti predmet");
        return false;
      }
      try {
        // Getterji in toJSON klicatelja tu se tecejo, a zetona takrat ni nikjer.
        var s = uporabi(vNiz, JSON, [sporocilo]);
        if (typeof s !== "string" || s.length < 2 || s[0] !== "{" || s[s.length - 1] !== "}" || !oddaj) {
          return false;
        }
        // Zeton zadnji: ce ima sporocilo svoj "t", velja nas (json.loads obdrzi zadnjega).
        var niz = (s === "{}") ? '{"t":"' + zeton + '"}' : uporabi(odrezi, s, [0, -1]) + ',"t":"' + zeton + '"}';
        uporabi(oddaj, rokovalnik, [niz]);
        return true;
      } catch (e) {
        return false;
      }
    }
  };
  // Most je zamrznjen in ga stran ne more zamenjati ali prepisati poslji.
  Object.freeze(most);
  Object.defineProperty(window, "SafeerSplet", { value: most, writable: false, configurable: false, enumerable: false });
})();
""".replace("__ZETON__", ZETON_MOSTU)



def koreni_vmesnika_uri(koren: str) -> list:
    """URI mape vmesnika (file://<koren>/ui/) s koncno posevnico, pravilno kodiran. Ce je koren simbolna povezava,
    vrne tudi razreseno pot (WebKit lahko porocal katerokoli)."""
    poti = []
    for pot in (os.path.abspath(os.path.join(koren, "ui")), os.path.realpath(os.path.join(koren, "ui"))):
        uri = pathlib.Path(pot).as_uri().rstrip("/") + "/"
        if uri not in poti:
            poti.append(uri)
    return poti


def vzorci_mostu(koren: str) -> list:
    """Seznam dovoljenih naslovov za skripto mostu z zetonom: samo mapa vmesnika, nikoli file:///*."""
    return [uri + "*" for uri in koreni_vmesnika_uri(koren)]


def je_uri_vmesnika(uri: str, koren: str) -> bool:
    """Ali je uri strani v mapi vmesnika (stroga predpona s koncno posevnico; brez poti z ..)."""
    uri = str(uri or "")
    if not koren or ".." in uri.split("?", 1)[0].split("#", 1)[0].split("/"):
        return False
    return any(uri.startswith(p) and len(uri) > len(p) for p in koreni_vmesnika_uri(koren))

JEZIKI = ("sl", "en", "de", "es", "fr", "it")
BESEDILA = {
    "sl": {"nov": "Nov zavihek", "naslov": "Išči ali vnesi spletni naslov …", "nazaj": "Nazaj",
           "naprej": "Naprej", "osvezi": "Osveži", "domov": "Domov", "povezan": "Povezano",
           "nepovezan": "Ni povezano", "scit": "Safeer Ščit", "meni": "Meni", "prenosi": "Prenosi",
           "najdi": "Najdi na strani", "povecaj": "Povečaj", "pomanjsaj": "Pomanjšaj",
           "nastavitve": "Nastavitve brskalnika", "zapisek": "V zapisek …", "dodaj": "Dodaj bližnjico",
           "ime": "Ime", "url": "Naslov", "preklici": "Prekliči", "shrani": "Shrani",
           "blokirano": "Blokiranih oglasov in groženj: {count}", "isci": "Najdi …",
           "inspektor": "Spletni inšpektor", "orodja_za_razvijalce": "Orodja za razvijalce",
           "avtomatizacija_pasica": "To okno upravlja program za samodejno preizkušanje (WebDriver)"},
    "en": {"nov": "New tab", "naslov": "Search or enter a web address …", "nazaj": "Back",
           "naprej": "Forward", "osvezi": "Reload", "domov": "Home", "povezan": "Connected",
           "nepovezan": "Not connected", "scit": "Safeer Shield", "meni": "Menu", "prenosi": "Downloads",
           "najdi": "Find on page", "povecaj": "Zoom in", "pomanjsaj": "Zoom out",
           "nastavitve": "Browser settings", "zapisek": "Add to note …", "dodaj": "Add shortcut",
           "ime": "Name", "url": "Address", "preklici": "Cancel", "shrani": "Save",
           "blokirano": "Blocked ads and threats: {count}", "isci": "Find …",
           "inspektor": "Web Inspector", "orodja_za_razvijalce": "Developer tools",
           "avtomatizacija_pasica": "This window is being controlled by automated test software (WebDriver)"},
    "de": {"nov": "Neuer Tab", "naslov": "Suchen oder Webadresse eingeben …", "nazaj": "Zurück",
           "naprej": "Vor", "osvezi": "Neu laden", "domov": "Startseite", "povezan": "Verbunden",
           "nepovezan": "Nicht verbunden", "scit": "Safeer-Schutz", "meni": "Menü", "prenosi": "Downloads",
           "najdi": "Auf Seite suchen", "povecaj": "Vergrößern", "pomanjsaj": "Verkleinern",
           "nastavitve": "Browser-Einstellungen", "zapisek": "Zu Notiz hinzufügen …", "dodaj": "Verknüpfung hinzufügen",
           "ime": "Name", "url": "Adresse", "preklici": "Abbrechen", "shrani": "Speichern",
           "blokirano": "Blockierte Werbung und Bedrohungen: {count}", "isci": "Suchen …",
           "inspektor": "Web-Inspektor", "orodja_za_razvijalce": "Entwicklertools",
           "avtomatizacija_pasica": "Dieses Fenster wird von einer automatisierten Testsoftware gesteuert (WebDriver)"},
    "es": {"nov": "Nueva pestaña", "naslov": "Busca o escribe una dirección web …", "nazaj": "Atrás",
           "naprej": "Adelante", "osvezi": "Recargar", "domov": "Inicio", "povezan": "Conectado",
           "nepovezan": "Sin conexión", "scit": "Escudo Safeer", "meni": "Menú", "prenosi": "Descargas",
           "najdi": "Buscar en la página", "povecaj": "Ampliar", "pomanjsaj": "Reducir",
           "nastavitve": "Ajustes del navegador", "zapisek": "Añadir a una nota …", "dodaj": "Añadir acceso",
           "ime": "Nombre", "url": "Dirección", "preklici": "Cancelar", "shrani": "Guardar",
           "blokirano": "Anuncios y amenazas bloqueados: {count}", "isci": "Buscar …",
           "inspektor": "Inspector web", "orodja_za_razvijalce": "Herramientas para desarrolladores",
           "avtomatizacija_pasica": "Esta ventana está siendo controlada por software de pruebas automatizadas (WebDriver)"},
    "fr": {"nov": "Nouvel onglet", "naslov": "Rechercher ou saisir une adresse web …", "nazaj": "Retour",
           "naprej": "Suivant", "osvezi": "Actualiser", "domov": "Accueil", "povezan": "Connecté",
           "nepovezan": "Non connecté", "scit": "Bouclier Safeer", "meni": "Menu", "prenosi": "Téléchargements",
           "najdi": "Rechercher dans la page", "povecaj": "Agrandir", "pomanjsaj": "Réduire",
           "nastavitve": "Paramètres du navigateur", "zapisek": "Ajouter à une note …", "dodaj": "Ajouter un raccourci",
           "ime": "Nom", "url": "Adresse", "preklici": "Annuler", "shrani": "Enregistrer",
           "blokirano": "Publicités et menaces bloquées : {count}", "isci": "Rechercher …",
           "inspektor": "Inspecteur web", "orodja_za_razvijalce": "Outils de développement",
           "avtomatizacija_pasica": "Cette fenêtre est contrôlée par un logiciel de test automatisé (WebDriver)"},
    "it": {"nov": "Nuova scheda", "naslov": "Cerca o inserisci un indirizzo web …", "nazaj": "Indietro",
           "naprej": "Avanti", "osvezi": "Ricarica", "domov": "Pagina iniziale", "povezan": "Connesso",
           "nepovezan": "Non connesso", "scit": "Scudo Safeer", "meni": "Menu", "prenosi": "Download",
           "najdi": "Trova nella pagina", "povecaj": "Ingrandisci", "pomanjsaj": "Riduci",
           "nastavitve": "Impostazioni del browser", "zapisek": "Aggiungi a una nota …", "dodaj": "Aggiungi scorciatoia",
           "ime": "Nome", "url": "Indirizzo", "preklici": "Annulla", "shrani": "Salva",
           "blokirano": "Annunci e minacce bloccati: {count}", "isci": "Trova …",
           "inspektor": "Ispettore web", "orodja_za_razvijalce": "Strumenti per sviluppatori",
           "avtomatizacija_pasica": "Questa finestra è controllata da un software di test automatizzato (WebDriver)"},
}

# Ko se proces strani sesuje ali preseze mejo pomnilnika (web-process-terminated).
_PROCES = {
    "sl": ("Stran se je zaprla", "Ta stran je porabila preveč pomnilnika ali se je sesula, zato jo je Safeer ustavil, da računalnik ostane odziven.", "Naloži znova"),
    "en": ("The page stopped", "This page used too much memory or crashed, so Safeer stopped it to keep your computer responsive.", "Reload"),
    "de": ("Die Seite wurde beendet", "Diese Seite hat zu viel Speicher verbraucht oder ist abgestürzt. Safeer hat sie beendet, damit der Computer reaktionsfähig bleibt.", "Neu laden"),
    "es": ("La página se detuvo", "Esta página usó demasiada memoria o falló, así que Safeer la detuvo para que el ordenador siga respondiendo.", "Recargar"),
    "fr": ("La page s'est arrêtée", "Cette page a utilisé trop de mémoire ou a planté ; Safeer l'a arrêtée pour que l'ordinateur reste réactif.", "Recharger"),
    "it": ("La pagina si è interrotta", "Questa pagina ha usato troppa memoria o si è bloccata, quindi Safeer l'ha fermata per mantenere reattivo il computer.", "Ricarica"),
}

# Skupna dodatna besedila so zapisana posebej, da zgornji slovar ostane berljiv.
_DODATNA = {
    "sl": ("Spletna stran zahteva posebno dovoljenje.", "Zavrni", "Dovoli", "Iskalnik", "Blokiraj oglase in sledilce", "DNS – iskanje imen strani"),
    "en": ("The website requests a special permission.", "Deny", "Allow", "Search engine", "Block ads and trackers", "DNS – looking up site names"),
    "de": ("Die Website fordert eine besondere Berechtigung an.", "Ablehnen", "Zulassen", "Suchmaschine", "Werbung und Tracker blockieren", "DNS – Namen von Seiten auflösen"),
    "es": ("El sitio web solicita un permiso especial.", "Denegar", "Permitir", "Buscador", "Bloquear anuncios y rastreadores", "DNS – búsqueda de nombres de sitios"),
    "fr": ("Le site demande une autorisation spéciale.", "Refuser", "Autoriser", "Moteur de recherche", "Bloquer les publicités et traqueurs", "DNS – résolution des noms de sites"),
    "it": ("Il sito richiede un'autorizzazione speciale.", "Nega", "Consenti", "Motore di ricerca", "Blocca annunci e tracker", "DNS – risoluzione dei nomi dei siti"),
}
for _jezik, _vrednosti in _DODATNA.items():
    BESEDILA[_jezik].update(dict(zip(("dovoljenje", "zavrni", "dovoli", "iskalnik", "adblock", "doh"), _vrednosti)))
for _jezik, _vrednosti in _PROCES.items():
    BESEDILA[_jezik].update(dict(zip(("proces_naslov", "proces_besedilo", "proces_znova"), _vrednosti)))


#: Ozadje pogleda pod našimi stranmi (pod spletnimi je belo, glej core/ozadje_strani.py).
TEMNO_OZADJE = "#0b1424"


def peskovnik_dela(zazeni=None, kje=None, obstaja=None, okolje=None) -> bool:
    """Ali se WebKitov peskovnik (bubblewrap) na tem sistemu lahko zažene?

    Kjer jedro ne dovoli uporabniških imenskih prostorov (zabojniki, nekatera utrjena jedra), WebKit ob prvem
    pogledu s peskovnikom ubije CEL proces (»Failed to fully launch dbus-proxy«) - v Safeer OS bi klik na Splet
    podrl lupino. Zato to preverimo prej, v ločenem procesu. V Flatpaku WebKit uporabi flatpak-spawn, z
    WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS=1 pa peskovnika sploh ne zažene: tam ni česa preverjati.
    """
    zazeni, kje = zazeni or subprocess.run, kje or shutil.which
    obstaja, okolje = obstaja or os.path.exists, os.environ if okolje is None else okolje
    if obstaja("/.flatpak-info") or okolje.get("WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS") == "1":
        return True
    bwrap = kje("bwrap")
    if not bwrap or not kje("xdg-dbus-proxy"):
        return False
    try:
        # WebKit v peskovniku priklopi tudi /proc in /dev (za xdg-dbus-proxy in spletni proces). Stresni preizkus
        # 12. 10. 2026: v zabojniku je goli --unshare-all uspel, »--proc /proc« pa ne (»Can't mount proc«) - WebKit je
        # nato ob vsakem odprtju Spleta podrl Safeer OS (SIGTRAP). Zato preverimo isto, kar potrebuje WebKit.
        return zazeni([bwrap, "--unshare-all", "--die-with-parent", "--ro-bind", "/", "/", "--proc", "/proc",
                       "--dev", "/dev", "true"], stdin=subprocess.DEVNULL,
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8).returncode == 0
    except Exception:
        return False


def _preklic(napaka) -> bool:
    """GLib.Error, ki pomeni, da je uporabnik izbiro zaprl (Gio CANCELLED ali Gtk.DialogError CANCELLED/DISMISSED)."""
    try:
        from gi.repository import Gio, Gtk
        if napaka.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
            return True
        kvark = getattr(Gtk, "dialog_error_quark", None)
        napake = getattr(Gtk, "DialogError", None)
        if kvark is not None and napake is not None:
            return any(napaka.matches(kvark(), getattr(napake, ime)) for ime in ("CANCELLED", "DISMISSED")
                       if hasattr(napake, ime))
    except Exception:  # noqa: BLE001 - ni GLib.Error
        pass
    return False


def omrezni_procesi(starsevski: int | None = None) -> set:
    """PID-i omreznih procesov WebKita, ki so neposredni otroci tega procesa."""
    starsevski = os.getpid() if starsevski is None else starsevski
    izid = set()
    try:
        imena = os.listdir("/proc")
    except OSError:
        return izid
    for ime in imena:
        if not ime.isdigit():
            continue
        try:
            with open("/proc/%s/stat" % ime, encoding="utf-8", errors="replace") as f:
                stat = f.read()
        except OSError:
            continue
        glava, _, rep_ = stat.rpartition(")")
        if "WebKitNetworkPr" not in glava:
            continue
        try:
            if int(rep_.split()[1]) == starsevski:
                izid.add(int(ime))
        except (IndexError, ValueError):
            continue
    return izid


def odprte_datoteke(pid: int) -> set:
    """Poti datotek, ki jih ima proces odprte (/proc/<pid>/fd); prazno, ce ni dostopa."""
    izid = set()
    mapa = "/proc/%d/fd" % pid
    try:
        imena = os.listdir(mapa)
    except OSError:
        return izid
    for ime in imena:
        try:
            izid.add(os.path.realpath(os.readlink(os.path.join(mapa, ime))))
        except OSError:
            continue
    return izid


def pss_mb(pid: int) -> float:
    """PSS procesa v MiB iz /proc/<pid>/smaps_rollup; 0, ce ni dostopa."""
    try:
        with open("/proc/%d/smaps_rollup" % pid, encoding="ascii", errors="replace") as f:
            for vrstica in f:
                if vrstica.startswith("Pss:"):
                    return int(vrstica.split()[1]) / 1024.0
    except (OSError, ValueError, IndexError):
        pass
    return 0.0


def libsoup_brez_puscanja(maps: str = "/proc/self/maps") -> bool:
    """Ali proces uporablja nas libsoup (popravek puscanja SoupConnection prek posrednika, packaging/libsoup,
    12. 10. 2026) - v paketih .deb (vgrajeni WebKit) in Flatpaku (/app). Sistemski libsoup (Ubuntu 3.4.4, tudi v
    AppImage) puscanje se ima."""
    try:
        with open(maps, encoding="utf-8", errors="replace") as f:
            poti = {v.split()[-1] for v in f if "libsoup-3.0.so" in v and len(v.split()) >= 6}
    except OSError:
        return False
    if not poti:
        return False
    from core import zasebni_webkit
    # AppImage NE: nosi WebKitGTK in libsoup sistema gradnje (Ubuntu 3.4.4, s puscanjem) - pomocnik, pregled
    # popravkov 2812b8b. Od 1.0.129 omreznega procesa ne konca nobena pot (tudi v AppImage ne); zaznavo uporablja samo
    # izklopljeno recikliranje (splet_spanje.RECIKLIRANJE_OMREZNEGA).
    nase = tuple(m.rstrip("/") + "/" for m in zasebni_webkit.PREDPONE_PAKETOV) + ("/app/",)
    return all(pot.startswith(nase) for pot in poti)


def omrezni_procesi_shrambe(piskotki: str, starsevski: int | None = None) -> list:
    """Omrezni procesi WebKita (otroci tega procesa), ki imajo odprto dano shrambo piskotkov.

    Tako locimo omrezni proces enega programa od drugih v istem procesu (namizje, Control)."""
    cilj = os.path.realpath(piskotki)
    return sorted(pid for pid in omrezni_procesi(starsevski) if cilj in odprte_datoteke(pid))


# Zaznamki, zgodovina in uvoz (12. 10. 2026: Splet naj bo enostavna zamenjava za drug brskalnik)
for _j, _b in {
    "sl": {"strojno": "Strojno pospeševanje (izklopi, če se strani prikazujejo napačno)", "zaznamki": "Zaznamki", "zgodovina": "Zgodovina", "uvozi": "Uvozi iz drugega brskalnika …",
           "uvoz_zaznamki": "Zaznamkov dodanih: {n} (iz: {od}).", "uvoz_brez": "Drugega brskalnika s podatki ni bilo mogoče najti.", "uvoz_izberi": "Izberite brskalnik. Odprla se bo njegova mapa – potrdite jo. Safeer iz nje prebere samo zaznamke in odprte zavihke.", "uvoz_mapa": "Mapa brskalnika {ime}",
           "uvoz_zavihki": "Odpri {n} zavihkov iz brskalnika {ime}", "zapri": "Zapri", "prazno": "Ni zadetkov."},
    "en": {"strojno": "Hardware acceleration (turn off if pages display incorrectly)", "zaznamki": "Bookmarks", "zgodovina": "History", "uvozi": "Import from another browser …",
           "uvoz_zaznamki": "Bookmarks added: {n} (from: {od}).", "uvoz_brez": "No other browser with data was found.", "uvoz_izberi": "Choose the browser. Its folder will open – confirm it. Safeer reads only bookmarks and open tabs from it.", "uvoz_mapa": "{ime} browser folder",
           "uvoz_zavihki": "Open {n} tabs from {ime}", "zapri": "Close", "prazno": "No results."},
    "de": {"strojno": "Hardwarebeschleunigung (ausschalten, wenn Seiten falsch angezeigt werden)", "zaznamki": "Lesezeichen", "zgodovina": "Verlauf", "uvozi": "Aus anderem Browser importieren …",
           "uvoz_zaznamki": "Lesezeichen hinzugefügt: {n} (aus: {od}).", "uvoz_brez": "Kein anderer Browser mit Daten gefunden.", "uvoz_izberi": "Wählen Sie den Browser. Sein Ordner wird geöffnet – bestätigen Sie ihn. Safeer liest daraus nur Lesezeichen und offene Tabs.", "uvoz_mapa": "Ordner des Browsers {ime}",
           "uvoz_zavihki": "{n} Tabs aus {ime} öffnen", "zapri": "Schließen", "prazno": "Keine Treffer."},
    "es": {"strojno": "Aceleración por hardware (desactívala si las páginas se ven mal)", "zaznamki": "Marcadores", "zgodovina": "Historial", "uvozi": "Importar de otro navegador …",
           "uvoz_zaznamki": "Marcadores añadidos: {n} (de: {od}).", "uvoz_brez": "No se encontró otro navegador con datos.", "uvoz_izberi": "Elija el navegador. Se abrirá su carpeta: confírmela. Safeer solo lee de ella los marcadores y las pestañas abiertas.", "uvoz_mapa": "Carpeta del navegador {ime}",
           "uvoz_zavihki": "Abrir {n} pestañas de {ime}", "zapri": "Cerrar", "prazno": "Sin resultados."},
    "fr": {"strojno": "Accélération matérielle (désactivez-la si les pages s'affichent mal)", "zaznamki": "Favoris", "zgodovina": "Historique", "uvozi": "Importer d'un autre navigateur …",
           "uvoz_zaznamki": "Favoris ajoutés : {n} (de : {od}).", "uvoz_brez": "Aucun autre navigateur avec des données.", "uvoz_izberi": "Choisissez le navigateur. Son dossier s'ouvrira : confirmez-le. Safeer n'y lit que les favoris et les onglets ouverts.", "uvoz_mapa": "Dossier du navigateur {ime}",
           "uvoz_zavihki": "Ouvrir {n} onglets de {ime}", "zapri": "Fermer", "prazno": "Aucun résultat."},
    "it": {"strojno": "Accelerazione hardware (disattivala se le pagine si vedono male)", "zaznamki": "Segnalibri", "zgodovina": "Cronologia", "uvozi": "Importa da un altro browser …",
           "uvoz_zaznamki": "Segnalibri aggiunti: {n} (da: {od}).", "uvoz_brez": "Nessun altro browser con dati trovato.", "uvoz_izberi": "Scegli il browser. Si aprirà la sua cartella: confermala. Safeer legge solo i segnalibri e le schede aperte.", "uvoz_mapa": "Cartella del browser {ime}",
           "uvoz_zavihki": "Apri {n} schede da {ime}", "zapri": "Chiudi", "prazno": "Nessun risultato."},
}.items():
    BESEDILA.setdefault(_j, {}).update(_b)


for _j, _b in {'sl': {'predpomnilnik': 'Upravitelj predpomnilnika', 'pp_disk': 'Predpomnilnik na disku: {mb} MB', 'pp_pocisti': 'Počisti predpomnilnik (prijave ostanejo)', 'pp_strani': 'Shranjeni podatki strani', 'pp_odstrani': 'Odstrani', 'pp_meja': 'Samodejno počisti predpomnilnik nad {mb} MB', 'pp_iskanje': 'Išči stran …', 'pp_vrste': 'piškotki, shramba, predpomnilnik'}, 'en': {'predpomnilnik': 'Cache manager', 'pp_disk': 'Disk cache: {mb} MB', 'pp_pocisti': 'Clear cache (keeps sign-ins)', 'pp_strani': 'Stored site data', 'pp_odstrani': 'Remove', 'pp_meja': 'Automatically clear cache above {mb} MB', 'pp_iskanje': 'Search site …', 'pp_vrste': 'cookies, storage, cache'}, 'de': {'predpomnilnik': 'Cache-Verwaltung', 'pp_disk': 'Festplatten-Cache: {mb} MB', 'pp_pocisti': 'Cache leeren (Anmeldungen bleiben)', 'pp_strani': 'Gespeicherte Website-Daten', 'pp_odstrani': 'Entfernen', 'pp_meja': 'Cache über {mb} MB automatisch leeren', 'pp_iskanje': 'Website suchen …', 'pp_vrste': 'Cookies, Speicher, Cache'}, 'es': {'predpomnilnik': 'Gestor de caché', 'pp_disk': 'Caché en disco: {mb} MB', 'pp_pocisti': 'Vaciar caché (se mantienen las sesiones)', 'pp_strani': 'Datos guardados de sitios', 'pp_odstrani': 'Eliminar', 'pp_meja': 'Vaciar la caché automáticamente por encima de {mb} MB', 'pp_iskanje': 'Buscar sitio …', 'pp_vrste': 'cookies, almacenamiento, caché'}, 'fr': {'predpomnilnik': 'Gestionnaire de cache', 'pp_disk': 'Cache disque : {mb} Mo', 'pp_pocisti': 'Vider le cache (les connexions restent)', 'pp_strani': 'Données de sites enregistrées', 'pp_odstrani': 'Supprimer', 'pp_meja': 'Vider automatiquement le cache au-delà de {mb} Mo', 'pp_iskanje': 'Rechercher un site …', 'pp_vrste': 'cookies, stockage, cache'}, 'it': {'predpomnilnik': 'Gestione cache', 'pp_disk': 'Cache su disco: {mb} MB', 'pp_pocisti': 'Svuota cache (gli accessi restano)', 'pp_strani': 'Dati dei siti salvati', 'pp_odstrani': 'Rimuovi', 'pp_meja': 'Svuota automaticamente la cache oltre {mb} MB', 'pp_iskanje': 'Cerca sito …', 'pp_vrste': 'cookie, archiviazione, cache'}}.items():
    BESEDILA.setdefault(_j, {}).update(_b)
for _j, _b in splet_skripte.MENI.items():      # uporabniske skripte (core/splet_skripte.py, 18. 10. 2026)
    BESEDILA.setdefault(_j, {}).update(_b)
# 14. 10. 2026: funkcije, ki jih je imel le Safeer Browser GTK3 (najdi naprej/nazaj, tiskanje, celozaslonsko, utisaj ...).
_BRSKALNIK = {
    "sl": {"natisni": "Natisni …", "utisaj": "Utišaj zavihek", "zvok": "Vklopi zvok zavihka", "zadetki": "{n} zadetkov",
           "ni_zadetkov": "Ni zadetkov", "celozaslonsko": "Celozaslonski način", "odstrani": "Odstrani",
           "zaznamek_odstrani": "Odstrani zaznamek", "povecava_vrni": "Vrni velikost na 100 %",
           "najdi_naprej": "Naslednji zadetek", "najdi_nazaj": "Prejšnji zadetek",
           "kon_povezava": "Odpri povezavo v novem zavihku", "kon_slika": "Odpri sliko v novem zavihku"},
    "en": {"natisni": "Print …", "utisaj": "Mute tab", "zvok": "Unmute tab", "zadetki": "{n} matches",
           "ni_zadetkov": "No matches", "celozaslonsko": "Full screen", "odstrani": "Remove",
           "zaznamek_odstrani": "Remove bookmark", "povecava_vrni": "Reset zoom to 100 %",
           "najdi_naprej": "Next match", "najdi_nazaj": "Previous match",
           "kon_povezava": "Open link in new tab", "kon_slika": "Open image in new tab"},
    "de": {"natisni": "Drucken …", "utisaj": "Tab stummschalten", "zvok": "Ton des Tabs einschalten",
           "zadetki": "{n} Treffer", "ni_zadetkov": "Keine Treffer", "celozaslonsko": "Vollbild",
           "odstrani": "Entfernen", "zaznamek_odstrani": "Lesezeichen entfernen",
           "povecava_vrni": "Zoom auf 100 % zurücksetzen", "najdi_naprej": "Nächster Treffer",
           "najdi_nazaj": "Vorheriger Treffer", "kon_povezava": "Link in neuem Tab öffnen",
           "kon_slika": "Bild in neuem Tab öffnen"},
    "es": {"natisni": "Imprimir …", "utisaj": "Silenciar pestaña", "zvok": "Activar sonido de la pestaña",
           "zadetki": "{n} coincidencias", "ni_zadetkov": "Sin coincidencias", "celozaslonsko": "Pantalla completa",
           "odstrani": "Quitar", "zaznamek_odstrani": "Quitar marcador", "povecava_vrni": "Restablecer zoom al 100 %",
           "najdi_naprej": "Siguiente coincidencia", "najdi_nazaj": "Coincidencia anterior",
           "kon_povezava": "Abrir enlace en una pestaña nueva", "kon_slika": "Abrir imagen en una pestaña nueva"},
    "fr": {"natisni": "Imprimer …", "utisaj": "Couper le son de l’onglet", "zvok": "Rétablir le son de l’onglet",
           "zadetki": "{n} résultats", "ni_zadetkov": "Aucun résultat", "celozaslonsko": "Plein écran",
           "odstrani": "Supprimer", "zaznamek_odstrani": "Supprimer le marque-page",
           "povecava_vrni": "Réinitialiser le zoom à 100 %", "najdi_naprej": "Résultat suivant",
           "najdi_nazaj": "Résultat précédent", "kon_povezava": "Ouvrir le lien dans un nouvel onglet",
           "kon_slika": "Ouvrir l’image dans un nouvel onglet"},
    "it": {"natisni": "Stampa …", "utisaj": "Silenzia scheda", "zvok": "Riattiva audio scheda",
           "zadetki": "{n} risultati", "ni_zadetkov": "Nessun risultato", "celozaslonsko": "Schermo intero",
           "odstrani": "Rimuovi", "zaznamek_odstrani": "Rimuovi segnalibro", "povecava_vrni": "Ripristina zoom al 100 %",
           "najdi_naprej": "Risultato successivo", "najdi_nazaj": "Risultato precedente",
           "kon_povezava": "Apri link in una nuova scheda", "kon_slika": "Apri immagine in una nuova scheda"},
}
_NASTAVITVE = {
    "sl": {"nas_splosno": "Splošno", "nas_zasebnost": "Zasebnost in varnost", "nas_dovoljenja": "Nastavitve spletnih mest …",
           "nas_brisi": "Izbriši podatke brskanja …", "nas_mapa": "Mapa za prenose: {mapa}",
           "nas_vprasaj_kam": "Vedno vprašaj, kam shraniti datoteko",
           "nas_programi": "Programi in namestitveni paketi se prenesejo šele po tvoji potrditvi.",
           "orodja_za_razvijalce": "Orodja za razvijalce"},
    "en": {"nas_splosno": "General", "nas_zasebnost": "Privacy & security", "nas_dovoljenja": "Site settings …",
           "nas_brisi": "Clear browsing data …", "nas_mapa": "Download folder: {mapa}",
           "nas_vprasaj_kam": "Always ask where to save files",
           "nas_programi": "Programs and installers are downloaded only after you confirm.",
           "orodja_za_razvijalce": "Developer tools"},
    "de": {"nas_splosno": "Allgemein", "nas_zasebnost": "Datenschutz & Sicherheit", "nas_dovoljenja": "Website-Einstellungen …",
           "nas_brisi": "Browserdaten löschen …", "nas_mapa": "Download-Ordner: {mapa}",
           "nas_vprasaj_kam": "Immer fragen, wo Dateien gespeichert werden",
           "nas_programi": "Programme und Installationspakete werden erst nach deiner Bestätigung heruntergeladen.",
           "orodja_za_razvijalce": "Entwicklertools"},
    "es": {"nas_splosno": "General", "nas_zasebnost": "Privacidad y seguridad", "nas_dovoljenja": "Ajustes de sitios …",
           "nas_brisi": "Borrar datos de navegación …", "nas_mapa": "Carpeta de descargas: {mapa}",
           "nas_vprasaj_kam": "Preguntar siempre dónde guardar los archivos",
           "nas_programi": "Los programas e instaladores solo se descargan tras tu confirmación.",
           "orodja_za_razvijalce": "Herramientas para desarrolladores"},
    "fr": {"nas_splosno": "Général", "nas_zasebnost": "Vie privée et sécurité", "nas_dovoljenja": "Paramètres des sites …",
           "nas_brisi": "Effacer les données de navigation …", "nas_mapa": "Dossier de téléchargement : {mapa}",
           "nas_vprasaj_kam": "Toujours demander où enregistrer les fichiers",
           "nas_programi": "Les programmes et installateurs ne sont téléchargés qu’après votre confirmation.",
           "orodja_za_razvijalce": "Outils de développement"},
    "it": {"nas_splosno": "Generale", "nas_zasebnost": "Privacy e sicurezza", "nas_dovoljenja": "Impostazioni dei siti …",
           "nas_brisi": "Cancella dati di navigazione …", "nas_mapa": "Cartella download: {mapa}",
           "nas_vprasaj_kam": "Chiedi sempre dove salvare i file",
           "nas_programi": "Programmi e pacchetti di installazione vengono scaricati solo dopo la tua conferma.",
           "orodja_za_razvijalce": "Strumenti per sviluppatori"},
}
_BRISANJE = {
    "sl": {"bp_naslov": "Izbriši podatke brskanja", "bp_obdobje": "Časovno obdobje", "bp_ura": "Zadnja ura",
           "bp_dan": "Zadnjih 24 ur", "bp_teden": "Zadnji teden", "bp_vse": "Vse", "bp_zgodovina": "Zgodovina brskanja",
           "bp_piskotki": "Piškotki in podatki strani (odjava s strani)", "bp_predpomnilnik": "Predpomnilnik (slike in datoteke)",
           "bp_prenosi": "Seznam prenosov (datoteke ostanejo)", "bp_dovoljenja": "Nastavitve spletnih mest",
           "bp_izbrisi": "Izbriši", "bp_ob_izhodu": "Izbranih podatkov ob zaprtju ne shranjuj (izbriši ob izhodu)",
           "bp_koncano": "Izbrisano.", "bp_kanali_ostanejo": "Prijave in sporočila kanalov Sporočil ostanejo (izbrišeš jih pri kanalu: Izbriši podatke kanala).",
           "bp_kanali_obdobje": "Pozor: izbrišejo se tudi podatki kanalov Sporočil, spremenjeni v tem obdobju – v kanalu se boš morda moral znova prijaviti."},
    "en": {"bp_naslov": "Clear browsing data", "bp_obdobje": "Time range", "bp_ura": "Last hour", "bp_dan": "Last 24 hours",
           "bp_teden": "Last week", "bp_vse": "Everything", "bp_zgodovina": "Browsing history",
           "bp_piskotki": "Cookies and site data (signs you out)", "bp_predpomnilnik": "Cache (images and files)",
           "bp_prenosi": "Download list (files stay)", "bp_dovoljenja": "Site settings", "bp_izbrisi": "Clear",
           "bp_ob_izhodu": "Delete the selected data when closing", "bp_koncano": "Cleared.",
           "bp_kanali_ostanejo": "Sign-ins and messages of Messages channels stay (delete them at the channel: Delete channel data).",
           "bp_kanali_obdobje": "Note: data of Messages channels changed in this period is deleted too – you may need to sign in to the channel again."},
    "de": {"bp_naslov": "Browserdaten löschen", "bp_obdobje": "Zeitraum", "bp_ura": "Letzte Stunde", "bp_dan": "Letzte 24 Stunden",
           "bp_teden": "Letzte Woche", "bp_vse": "Alles", "bp_zgodovina": "Verlauf",
           "bp_piskotki": "Cookies und Website-Daten (meldet dich ab)", "bp_predpomnilnik": "Cache (Bilder und Dateien)",
           "bp_prenosi": "Download-Liste (Dateien bleiben)", "bp_dovoljenja": "Website-Einstellungen", "bp_izbrisi": "Löschen",
           "bp_ob_izhodu": "Ausgewählte Daten beim Schließen löschen", "bp_koncano": "Gelöscht.",
           "bp_kanali_ostanejo": "Anmeldungen und Nachrichten der Nachrichten-Kanäle bleiben (löschen beim Kanal: Kanaldaten löschen).",
           "bp_kanali_obdobje": "Hinweis: Auch Daten der Nachrichten-Kanäle, die in diesem Zeitraum geändert wurden, werden gelöscht – eventuell musst du dich im Kanal erneut anmelden."},
    "es": {"bp_naslov": "Borrar datos de navegación", "bp_obdobje": "Intervalo", "bp_ura": "Última hora",
           "bp_dan": "Últimas 24 horas", "bp_teden": "Última semana", "bp_vse": "Todo", "bp_zgodovina": "Historial",
           "bp_piskotki": "Cookies y datos de sitios (cierra sesiones)", "bp_predpomnilnik": "Caché (imágenes y archivos)",
           "bp_prenosi": "Lista de descargas (los archivos se quedan)", "bp_dovoljenja": "Ajustes de sitios",
           "bp_izbrisi": "Borrar", "bp_ob_izhodu": "Borrar los datos seleccionados al cerrar", "bp_koncano": "Borrado.",
           "bp_kanali_ostanejo": "Las sesiones y mensajes de los canales de Mensajes se conservan (bórralos en el canal: Borrar datos del canal).",
           "bp_kanali_obdobje": "Atención: también se borran los datos de los canales de Mensajes modificados en este periodo; quizá debas volver a iniciar sesión en el canal."},
    "fr": {"bp_naslov": "Effacer les données de navigation", "bp_obdobje": "Période", "bp_ura": "Dernière heure",
           "bp_dan": "Dernières 24 heures", "bp_teden": "Dernière semaine", "bp_vse": "Tout", "bp_zgodovina": "Historique",
           "bp_piskotki": "Cookies et données de sites (vous déconnecte)", "bp_predpomnilnik": "Cache (images et fichiers)",
           "bp_prenosi": "Liste des téléchargements (les fichiers restent)", "bp_dovoljenja": "Paramètres des sites",
           "bp_izbrisi": "Effacer", "bp_ob_izhodu": "Effacer les données sélectionnées à la fermeture", "bp_koncano": "Effacé.",
           "bp_kanali_ostanejo": "Les connexions et messages des canaux de Messages sont conservés (à supprimer depuis le canal : Supprimer les données du canal).",
           "bp_kanali_obdobje": "Attention : les données des canaux de Messages modifiées pendant cette période sont aussi effacées – vous devrez peut-être vous reconnecter au canal."},
    "it": {"bp_naslov": "Cancella dati di navigazione", "bp_obdobje": "Intervallo", "bp_ura": "Ultima ora",
           "bp_dan": "Ultime 24 ore", "bp_teden": "Ultima settimana", "bp_vse": "Tutto", "bp_zgodovina": "Cronologia",
           "bp_piskotki": "Cookie e dati dei siti (esce dagli account)", "bp_predpomnilnik": "Cache (immagini e file)",
           "bp_prenosi": "Elenco download (i file restano)", "bp_dovoljenja": "Impostazioni dei siti", "bp_izbrisi": "Cancella",
           "bp_ob_izhodu": "Cancella i dati selezionati alla chiusura", "bp_koncano": "Cancellato.",
           "bp_kanali_ostanejo": "Accessi e messaggi dei canali di Messaggi restano (si eliminano dal canale: Elimina dati del canale).",
           "bp_kanali_obdobje": "Attenzione: vengono cancellati anche i dati dei canali di Messaggi modificati in questo periodo; potrebbe essere necessario accedere di nuovo al canale."},
}
for _j, _b in (list(_BRISANJE.items()) + list(splet_prenosi.BESEDILA.items()) + list(pojavna_okna.BESEDILA.items()) + list(_BRSKALNIK.items())
               + list(zascita.BESEDILA.items()) + list(_NASTAVITVE.items()) + list(dovoljenja_strani.BESEDILA.items()) + list(drm.BESEDILA.items())):   # skupaj s Safeer Browserjem
    BESEDILA.setdefault(_j, {}).update(_b)
# Mikrofon v naslovni vrstici (core/glas_vnos.py, lastnik 17. 12. 2026): izidi kot Android GlasPravila.
_GLAS = {
    "sl": {"glas": "Iskanje z glasom", "glas_poslusam": "Poslušam …", "glas_prepoznavam": "Prepoznavam …",
           "glas_namescam": "Prenašam prepoznavo govora …", "glas_prenos_naslov": "Prenesem prepoznavo govora?",
           "glas_prenos_opis": "Govor se prepozna na tem računalniku, nič ne gre na splet. Prenos: {mb} MB.",
           "glas_prenesi": "Prenesi", "glas_ni_razumel": "Nisem razumel, poskusi znova",
           "glas_omrezje": "Prenos prepoznave govora ni uspel", "glas_mikrofon": "Mikrofona ni mogoče uporabiti",
           "glas_napaka": "Prepoznava govora ni uspela"},
    "en": {"glas": "Search by voice", "glas_poslusam": "Listening …", "glas_prepoznavam": "Recognising …",
           "glas_namescam": "Downloading speech recognition …", "glas_prenos_naslov": "Download speech recognition?",
           "glas_prenos_opis": "Speech is recognised on this computer, nothing goes online. Download: {mb} MB.",
           "glas_prenesi": "Download", "glas_ni_razumel": "Didn't catch that, try again",
           "glas_omrezje": "Speech recognition download failed", "glas_mikrofon": "The microphone can't be used",
           "glas_napaka": "Speech recognition failed"},
    "de": {"glas": "Sprachsuche", "glas_poslusam": "Ich höre zu …", "glas_prepoznavam": "Wird erkannt …",
           "glas_namescam": "Spracherkennung wird geladen …", "glas_prenos_naslov": "Spracherkennung herunterladen?",
           "glas_prenos_opis": "Sprache wird auf diesem Computer erkannt, nichts geht ins Internet. Download: {mb} MB.",
           "glas_prenesi": "Herunterladen", "glas_ni_razumel": "Nicht verstanden, bitte erneut versuchen",
           "glas_omrezje": "Download der Spracherkennung fehlgeschlagen",
           "glas_mikrofon": "Das Mikrofon kann nicht verwendet werden", "glas_napaka": "Spracherkennung fehlgeschlagen"},
    "es": {"glas": "Buscar por voz", "glas_poslusam": "Escuchando …", "glas_prepoznavam": "Reconociendo …",
           "glas_namescam": "Descargando el reconocimiento de voz …",
           "glas_prenos_naslov": "¿Descargar el reconocimiento de voz?",
           "glas_prenos_opis": "La voz se reconoce en este ordenador, nada sale a internet. Descarga: {mb} MB.",
           "glas_prenesi": "Descargar", "glas_ni_razumel": "No te he entendido, inténtalo de nuevo",
           "glas_omrezje": "No se pudo descargar el reconocimiento de voz",
           "glas_mikrofon": "No se puede usar el micrófono", "glas_napaka": "El reconocimiento de voz ha fallado"},
    "fr": {"glas": "Recherche vocale", "glas_poslusam": "J'écoute …", "glas_prepoznavam": "Reconnaissance …",
           "glas_namescam": "Téléchargement de la reconnaissance vocale …",
           "glas_prenos_naslov": "Télécharger la reconnaissance vocale ?",
           "glas_prenos_opis": "La voix est reconnue sur cet ordinateur, rien ne part sur Internet. Téléchargement : {mb} Mo.",
           "glas_prenesi": "Télécharger", "glas_ni_razumel": "Je n'ai pas compris, réessayez",
           "glas_omrezje": "Échec du téléchargement de la reconnaissance vocale",
           "glas_mikrofon": "Le micro ne peut pas être utilisé", "glas_napaka": "La reconnaissance vocale a échoué"},
    "it": {"glas": "Cerca con la voce", "glas_poslusam": "Ascolto …", "glas_prepoznavam": "Riconoscimento …",
           "glas_namescam": "Scaricamento del riconoscimento vocale …",
           "glas_prenos_naslov": "Scaricare il riconoscimento vocale?",
           "glas_prenos_opis": "La voce viene riconosciuta su questo computer, nulla va online. Download: {mb} MB.",
           "glas_prenesi": "Scarica", "glas_ni_razumel": "Non ho capito, riprova",
           "glas_omrezje": "Download del riconoscimento vocale non riuscito",
           "glas_mikrofon": "Il microfono non può essere usato", "glas_napaka": "Riconoscimento vocale non riuscito"},
}
for _j, _b in _GLAS.items():
    BESEDILA.setdefault(_j, {}).update(_b)



def velikost_mape_mb(pot: str) -> int:
    """Velikost mape v MiB (datoteke, brez sledenja povezavam)."""
    skupaj = 0
    for koren, _mape, datoteke in os.walk(pot):
        for ime in datoteke:
            try:
                skupaj += os.lstat(os.path.join(koren, ime)).st_size
            except OSError:
                pass
    return skupaj // (1024 * 1024)


#: Strani, ki jih Skia kompozitor WebKita 2.54 ne zmore (24ur.com: 28 elementov z backdrop-filter -> 2^n izrisov,
#: ~100 MB/s in 100 % CPU, meritev 13. 10. 2026). Velja SAMO, ce je Skia kompozitor vklopljen (glej nastavi_kompozitor);
#: s TextureMapperjem (privzeto v Spletu) te strani tecejo normalno, s pospesevanjem. Uceni seznam (VdelaniSplet.
#: _proces_pomnilnik) velja vedno.
BREZ_POSPESEVANJA = ("24ur.com",)

#: Konfiguracijski kljuc razlicice izrisa: ob prehodu na TextureMapper (2) se pozabi uceni seznam iz casa Skie.
KOMPOZITOR_RAZLICICA = 2


def nastavi_kompozitor(WebKit2, nastavitve, skia: bool = False) -> bool:
    """Izbere kompozitor WebKita 2.54: Skia (UseSkiaForComposition) ali TextureMapper.

    Skia kompozitor naredi za n elementov z backdrop-filter 2^n izrisov podrevesa (WebKit SkiaCompositingLayer::
    paintBackdrop; poroceno gorvodno 13. 10. 2026): stran z 20+ takimi elementi ustavi izris, porabi 100 % jedra in
    pomnilnik raste do OOM. TextureMapper na 10 straneh ni pocasnejsi (hladno LCP -16 %, toplo load -11 %, FCP enak;
    zameglitev ozadja, filtri in 3D enaki na 1,6/255). Vrne True, ce WebKit to stikalo pozna (2.54+).

    Ponovna meritev 18. 10. 2026 z nasim popravkom 2^n (testni PC, Safeer Browser 1.0.127~pred13, 3 ponovitve, mediana):
    Skia proti TextureMapperju MotionMark 1.3 1091 proti 1127 (-3 %), 24ur.com 1,12 proti 0,37 jedra CPU in 47 proti
    62 slicic/s, Speedometer 3.1 11,2 proti 11,4, PSS 10 zavihkov 2837 proti 2928 MiB, LCP ponovnega obiska 1212 proti
    1336 ms; 24 plasti backdrop-filter pri obeh 60 slicic/s brez rasti pomnilnika. TextureMapper ostane privzet (bolj
    gladko in manj CPU na straneh z backdrop-filter)."""
    try:
        seznam = WebKit2.Settings.get_all_features()
        for i in range(seznam.get_length()):
            f = seznam.get(i)
            if f.get_identifier() == "UseSkiaForComposition":
                nastavitve.set_feature_enabled(f, bool(skia))
                return True
    except Exception:  # noqa: BLE001 - starejsi WebKit brez API funkcij
        pass
    return False


#: Barve Spleta, ce tokens.css ni (enake kot v tokens.css): videz brez datoteke ostane, kot je bil.
_BARVE_SPLETA = {
    "ozadje": (11, 20, 36, 1.0), "besedilo": (234, 242, 255, 1.0), "kartica": (16, 26, 43, .80),
    "rob": (211, 229, 255, .23), "zelena": (138, 199, 255, 1.0), "fokus": (157, 206, 255, 1.0),
    "izbrano": (104, 168, 229, .20), "opozorilo": (255, 207, 138, 1.0),
    "splet-zavihek-aktiven": (22, 35, 58, 1.0), "splet-zavihek-besedilo": (195, 212, 234, 1.0),
    "splet-ikona": (226, 234, 246, 1.0), "splet-izbor": (43, 91, 140, 1.0), "splet-stevec": (176, 189, 196, 1.0),
}


def css_spleta(tokeni: dict) -> str:
    """CSS vgrajenega Spleta iz barv tokens.css ({ime: (r, g, b, a)}, core/os_lupina.tokeni). Barve namizja Safeer OS -
    Splet je del celotne teme (lastnik, 11. 10. 2026), ne zelen kot samostojni Safeer Browser. Manjkajoca barva:
    _BARVE_SPLETA. Prosojnost robov in poudarkov je del videza Spleta, barva pride iz zetona."""
    def b(ime: str, a: float | None = None) -> str:
        v = tokeni.get(ime) if isinstance(tokeni, dict) else None
        if not (isinstance(v, tuple) and len(v) == 4):
            v = _BARVE_SPLETA[ime]
        return "rgba(%d,%d,%d,%.3g)" % (v[0], v[1], v[2], v[3] if a is None else a)
    ozadje, besedilo, polna = b("ozadje"), b("besedilo"), b("kartica", 1)
    aktiven, ikona, poudarek = b("splet-zavihek-aktiven"), b("splet-ikona"), b("zelena")
    return """
        #safeer-splet { background: %(ozadje)s; color: %(besedilo)s; }
        #splet-zavihki { background: %(ozadje)s; min-height: 38px; }
        .splet-tab { background: %(polna)s; color: %(tab)s; border: 1px solid %(rob14)s;
          border-bottom: 0; border-radius: 10px 10px 0 0; padding: 3px 8px; margin-top: 5px; min-width: 76px; }
        #safeer-stranska-pas { border-left: 1px solid %(rob12)s; padding-left: 2px; }
        .splet-tab-aktiven { background: %(aktiven)s; color: %(besedilo)s; border-color: %(poud55)s;
          border-top: 2px solid %(poudarek)s; }
        .splet-tab button, .new-tab, .nav, .address-action, #splet-meni > button { background: transparent; color: %(besedilo)s;
          border: 0; box-shadow: none; text-shadow: none; }
        .new-tab { font-size: 18px; padding: 2px 8px; }
        .splet-tab button.tab-close { min-height: 20px; min-width: 20px; padding: 0 2px; }
        #splet-povezava { color: %(ikona)s; border: 1px solid %(poud55)s; border-radius: 14px;
          padding: 5px 14px; margin-top: 8px; margin-bottom: 8px; background: %(poud08)s; }
        #splet-orodja { background: %(ozadje)s; padding: 6px 14px 8px; }
        .nav { font-size: 20px; padding: 6px 9px; border-radius: 10px; color: %(ikona)s; }
        .nav image, .address-action image, #splet-meni image { color: %(ikona)s; -gtk-icon-size: 20px; }
        .nav:hover, .address-action:hover, #splet-meni > button:hover { background: %(izbrano)s; }
        .address-action.poslusam { background: %(poud08)s; border-radius: 10px; }
        .address-action.poslusam image { color: %(poudarek)s; }
        #splet-naslov { background: %(polna)s; border: 2px solid %(poud55)s; border-radius: 20px; padding: 2px 6px; }
        #splet-naslov:focus-within { border-color: %(fokus)s; }
        #splet-vnos { background: transparent; color: %(besedilo)s; border: 0; box-shadow: none; outline: none;
          font-size: 16px; padding: 10px 4px; }
        #splet-vnos selection { background: %(izbor)s; color: %(besedilo)s; }
        popover.menu contents { background: %(polna)s; color: %(besedilo)s; border: 1px solid %(rob)s; }
        popover.menu modelbutton:hover { background: %(izbrano)s; }
        #safeer-splet searchbar > revealer > box { background: %(ozadje)s; border-bottom: 1px solid %(rob14)s; }
        #safeer-splet searchbar entry { background: %(polna)s; color: %(besedilo)s; border: 1px solid %(poud45)s; }
        #safeer-splet searchbar entry:focus-within { border-color: %(fokus)s; }
        #safeer-splet searchbar button { background: transparent; color: %(ikona)s; border: 0; box-shadow: none; }
        #splet-najdi-stevec { color: %(stevec)s; margin-left: 6px; }
        #safeer-brskalnik { background: %(ozadje)s; }
        #splet-avtomatizacija-pasica { background: %(opoz18)s; color: %(opozorilo)s;
          border-bottom: 1px solid %(opoz40)s; padding: 4px 12px; font-weight: 600; }
        #splet-avtomatizacija-pasica image { color: %(opozorilo)s; }
        #splet-pojavna { background: %(aktiven)s; color: %(besedilo)s; border-bottom: 1px solid %(poud35)s; }
        #splet-pojavna button { background: %(poud12)s; color: %(besedilo)s; border: 1px solid %(poud35)s;
          box-shadow: none; }
        """ % {"ozadje": ozadje, "besedilo": besedilo, "polna": polna, "tab": b("splet-zavihek-besedilo"),
               "rob": b("rob"), "rob14": b("rob", .14), "rob12": b("rob", .12), "aktiven": aktiven,
               "poudarek": poudarek, "poud55": b("zelena", .55), "poud45": b("zelena", .45), "poud35": b("zelena", .35),
               "poud12": b("zelena", .12), "poud08": b("zelena", .08), "ikona": ikona, "izbrano": b("izbrano"),
               "fokus": b("fokus"), "izbor": b("splet-izbor"), "stevec": b("splet-stevec"),
               "opozorilo": b("opozorilo"), "opoz18": b("opozorilo", .18), "opoz40": b("opozorilo", .40)}


def gostitelj_strani(naslov: str) -> str:
    try:
        return (urllib.parse.urlsplit(naslov).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def brez_pospesevanja(naslov: str, ucene=(), skia: bool = True) -> bool:
    """Ali naj se ta stran izrise brez strojnega pospesevanja (domena ali njena poddomena na seznamu).
    Staticni seznam velja le pri Skia kompozitorju (skia=True), uceni seznam vedno."""
    g = gostitelj_strani(naslov)
    if not g:
        return False
    domene = (tuple(BREZ_POSPESEVANJA) if skia else ()) + tuple(ucene or ())
    return any(g == d or g.endswith("." + d) for d in domene)


def ucene_brez_pospesevanja(config) -> list:
    """Uceni seznam domen brez strojnega izrisa (skupen Spletu in brskalniku Safeer: isti ConfigManager). Ob novi
    razlicici kompozitorja se seznam pozabi (domene iz casa Skie TextureMapperju ne skodijo)."""
    try:
        if config.get("splet_kompozitor_v", 0) != KOMPOZITOR_RAZLICICA:
            config.set("splet_brez_pospesevanja", [])
            config.set("splet_kompozitor_v", KOMPOZITOR_RAZLICICA)
        v = config.get("splet_brez_pospesevanja", [])
    except Exception:  # noqa: BLE001
        return []
    return [str(x) for x in v] if isinstance(v, list) else []


def nauci_po_padcu(WebKit2, razlog, naslov: str, ucene, skia: bool, varuh_pred_s: float):
    """Proces strani je presegel mejo pomnilnika (WebKit) ali ga je pred manj kot 5 s ustavil varuh (splet_varuh):
    vrne nov uceni seznam z domeno te strani (zadnjih 50) ali None, ce se nimamo cesa nauciti."""
    R = getattr(WebKit2, "WebProcessTerminationReason", None)
    pomn = razlog == getattr(R, "EXCEEDED_MEMORY_LIMIT", object())
    varuh = razlog == getattr(R, "CRASHED", object()) and varuh_pred_s < 5
    if not (pomn or varuh):
        return None
    g = gostitelj_strani(naslov or "")
    if not g or brez_pospesevanja("https://" + g, ucene, skia):
        return None
    return (list(ucene) + [g])[-50:]


def politika_pospesevanja(WebKit2, nastavitev):
    """Strojno pospesevanje je privzeto vklopljeno (ALWAYS); uporabnik ga lahko izklopi ("never").
    "on_demand" je v WebKitGTK 2.4x opuscen - obravnavamo ga kot vklopljeno."""
    return WebKit2.HardwareAccelerationPolicy.NEVER if nastavitev == "never" else WebKit2.HardwareAccelerationPolicy.ALWAYS


def blizjica(tipka: str, ctrl: bool = False, shift: bool = False, alt: bool = False) -> str | None:
    """Bliznjice kot v obicajnih brskalnikih (Chrome, Firefox, Opera): ime dejanja ali None."""
    t = (tipka or "").lower()
    if ctrl and not alt:
        if t == "t":
            return "obnovi-zaprt" if shift else "nov"
        if t == "w" or t == "f4":
            return "zapri"
        if t in ("tab", "iso_left_tab"):
            return "prejsnji" if shift or t == "iso_left_tab" else "naslednji"
        if t in ("page_down", "next"):
            return "naslednji"
        if t in ("page_up", "prior"):
            return "prejsnji"
        if t in ("l", "k", "e") and not shift:
            return "naslov"
        if t == "r" or t == "f5":
            return "osvezi-brez" if shift or t == "f5" else "osvezi"
        if t == "f" and not shift:
            return "najdi"
        if t == "g":
            return "najdi-nazaj" if shift else "najdi-naprej"
        if t == "p" and not shift:
            return "natisni"
        if t == "delete" and shift:
            return "izbrisi"
        if t == "i" and shift:
            return "inspektor"
        if t == "m" and not shift:
            return "utisaj"
        if t == "d" and not shift:
            return "zaznamek"
        if t == "h" and not shift:
            return "zgodovina"
        if t == "o" and shift:
            return "zaznamki"
        if t in ("plus", "equal", "kp_add"):
            return "povecaj"
        if t in ("minus", "kp_subtract"):
            return "pomanjsaj"
        if t in ("0", "kp_0"):
            return "povecava-0"
        if t in ("1", "2", "3", "4", "5", "6", "7", "8") and not shift:
            return "zavihek-" + t
        if t == "9" and not shift:
            return "zavihek-zadnji"
        return None
    if alt and not ctrl:
        if t == "left":
            return "nazaj"
        if t == "right":
            return "naprej"
        if t == "home":
            return "domov"
        if t == "d":
            return "naslov"
        return None
    if not ctrl and not alt:
        if t == "f12":
            return "inspektor"
        if t == "f5":
            return "osvezi"
        if t == "f6":
            return "naslov"
        if t == "f3":
            return "najdi-nazaj" if shift else "najdi-naprej"
        if t == "f11":
            return "celozaslonsko"
    return None


def stevilo_zadetkov(n: int, jezik: str) -> str:
    """»1 zadetek, 2 zadetka, 3 zadetki, 5 zadetkov« (slovenska dvojina in mnozina; preizkus 14. 10.: »2 zadetkov«)."""
    j = (jezik or "en")[:2]
    if j == "sl":
        o = n % 100
        oblika = "zadetek" if o == 1 else "zadetka" if o == 2 else "zadetki" if o in (3, 4) else "zadetkov"
        return "%d %s" % (n, oblika)
    edn = {"en": "match", "de": "Treffer", "es": "coincidencia", "fr": "résultat", "it": "risultato"}
    mn = {"en": "matches", "de": "Treffer", "es": "coincidencias", "fr": "résultats", "it": "risultati"}
    return "%d %s" % (n, (edn if n == 1 else mn).get(j, "matches" if n != 1 else "match"))


def stran_procesa_koncana(naslov: str, besedilo: str, gumb: str, uri: str) -> str:
    """Preprosta stran (brez skript strani): razlaga in gumb, ki stran nalozi znova."""
    e = _escape_html
    return ("<!doctype html><meta charset=utf-8><meta name=color-scheme content='light dark'>"
            "<body style='font:16px system-ui,sans-serif;max-width:36em;margin:15vh auto;padding:0 1em;line-height:1.5'>"
            f"<h1 style='font-size:1.4em'>{e(naslov)}</h1><p>{e(besedilo)}</p>"
            f"<p><a href=\"{e(uri, quote=True)}\" style='display:inline-block;padding:.5em 1.2em;border-radius:6px;"
            f"background:#2a6df4;color:#fff;text-decoration:none'>{e(gumb)}</a></p></body>")


def besedila(jezik: str) -> dict:
    """Besedila razdelka Splet; neznani jezik varno pade na anglescino."""
    return BESEDILA.get(str(jezik or "")[:2].lower(), BESEDILA["en"])


def razcleni_sporocilo(vrednost) -> dict | None:
    """Sprejme samo dejanji zacetne strani in njune pricakovane argumente."""
    # Sprejme dict ali niz JSON (SafeerSplet.poslji poslje niz); bajti se dekodirajo kot UTF-8.
    if isinstance(vrednost, (bytes, bytearray)):
        try:
            vrednost = bytes(vrednost).decode("utf-8")
        except UnicodeDecodeError:
            return None
    if isinstance(vrednost, str):
        try:
            vrednost = json.loads(vrednost)
        except (TypeError, ValueError, RecursionError):
            return None
    if not isinstance(vrednost, dict):
        return None
    dejanje = vrednost.get("action")
    if dejanje == "navigate":
        naslov = normalize_web_url(str(vrednost.get("url") or ""))
        return {"action": dejanje, "url": naslov} if naslov else None
    if dejanje == "open_sidebar" and vrednost.get("service") == "add_portal":
        return {"action": dejanje, "service": "add_portal"}
    # Odstranitev bliznjice z zacetne strani (tudi vgrajene) in obnova privzetih: nic ni vsiljeno.
    if dejanje == "remove_portal":
        naslov = normalize_web_url(str(vrednost.get("url") or ""))
        return {"action": dejanje, "url": naslov} if naslov else None
    if dejanje == "reset_portals":
        return {"action": dejanje}
    # increment_ads/increment_threats ne gresta vec skozi glavni rokovalnik (stran bi napihnila stevec):
    # steje jih samo most v locenem svetu prek adblock.preveri_stevec (glej _stevec, namesti_stevec).
    return None


def kljuc_bliznjice(naslov: str) -> str:
    """Kljuc bliznjice (enak kot v ui/splet.js): naslov brez sheme, www. in koncne posevnice, z malimi crkami."""
    import re
    return re.sub(r"^https?://(www\.)?", "", str(naslov or "").strip(), flags=re.I).rstrip("/").lower()


def je_domaca_stran(naslov: str, koren: str) -> bool:
    """Ali je naslov nasa zacetna stran (file://<koren>/ui/splet.html). Preveri tudi shemo in gostitelja: prej je
    stela samo pot, zato je bila https://<katerikoli streznik>/usr/lib/safeer-os/ui/splet.html tudi »domaca« - taka
    stran je prek mostu »safeer« dobila bliznjice in zaznamke in jih lahko brisala (neodvisni pregled, 19. 10. 2026)."""
    try:
        deli = urllib.parse.urlsplit(naslov)
        if deli.scheme.lower() != "file" or deli.netloc.lower() not in ("", "localhost"):
            return False
        return os.path.realpath(urllib.parse.unquote(deli.path)) == \
            os.path.realpath(os.path.join(koren, "ui", "splet.html"))
    except Exception:
        return False


def naslov_zavihka(uri: str, naslov_strani: Optional[str] = None, privzeto: str = "Nov zavihek", koren: str = "") -> str:
    """Naslov zavihka iz title strani ali naslova (URL).

    Kot Safari in Chrome (lastnik, 21. 10. 2026):
    - Zacetna/domaca stran -> privzeto (»Nov zavihek«).
    - Stran z naslovom (title) -> title strani.
    - file: brez naslova strani -> zadnji del poti (URL-dekodiran, npr. »os-release«).
    - Vse ostalo brez naslova strani -> privzeto (»Nov zavihek«)."""
    if koren and je_domaca_stran(uri or "", koren):
        return privzeto
    t = (naslov_strani or "").strip()
    if t:
        return t
    u = (uri or "").strip()
    if u.startswith("file:"):
        pot = urllib.parse.unquote(urllib.parse.urlsplit(u).path).rstrip("/")
        zadnji = os.path.basename(pot)
        if zadnji:
            return zadnji
    return privzeto


def _gostitelj(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _izvor(url: str) -> str:
    """shema://gostitelj[:vrata] (izvor strani) ali ''."""
    try:
        d = urllib.parse.urlsplit(url or "")
    except ValueError:
        return ""
    return (d.scheme + "://" + d.netloc).lower() if d.scheme and d.netloc else ""


def pocisti_vse_ob_izhodu(spleti, GLib, cas: float = 5.0) -> bool:
    """Konec Safeer OS: za vsak Splet (okno in namizje) konca Safeer DRM in izvede »Izbrisi ob izhodu«, nato caka na
    WebKit (asinhrono brisanje) najvec `cas` sekund, kot Safeer Browser ob zaprtju okna. Prej je Safeer OS ob izhodu
    klical le koncaj() - nastavitev ni brisala nicesar, proces safeer-drm je ostal (pregled 14. 10. 2026).
    Vrne True, ce se je brisanje koncalo pravocasno."""
    spleti = [s for s in spleti if s is not None]
    for s in spleti:
        try:
            s.koncaj_drm()
        except Exception as e:  # noqa: BLE001 - izhod mora uspeti
            print("[Splet] DRM ob izhodu:", e, flush=True)
    ostane = {"n": len(spleti)}

    def konec():
        ostane["n"] -= 1
    for s in spleti:
        try:
            s.pocisti_ob_izhodu(konec)
        except Exception as e:  # noqa: BLE001
            print("[Splet] brisanje ob izhodu:", e, flush=True)
            konec()
    kontekst = GLib.MainContext.default()
    rok = time.monotonic() + cas
    while ostane["n"] > 0 and time.monotonic() < rok:
        if not kontekst.iteration(False):
            time.sleep(0.01)
    return ostane["n"] <= 0


def lokalni_naslov(naslov: str) -> str:
    """file:// na obstojeco navadno datoteko (HTML, PDF, slika ... iz »Odpri z«, ukazne vrstice, privzetega brskalnika
    ali naslovne vrstice) ali ''. normalize_web_url pozna le http(s), zato lokalna datoteka prej ni odprla nicesar
    (pregled 14. 10. 2026). Mapo ali neobstojeco pot zavrnemo."""
    n = (naslov or "").strip()
    if not n.lower().startswith("file://"):
        return ""
    try:
        d = urllib.parse.urlsplit(n)
        if d.netloc not in ("", "localhost"):
            return ""
        pot = urllib.parse.unquote(d.path)
    except ValueError:
        return ""
    return n if pot and os.path.isfile(pot) else ""


def je_vdelana_vsebina(naslov: str, stran: str) -> bool:
    """Navigacija, ki je del strani in ne pomeni nove strani: about:srcdoc (okvir s srcdoc), data: (okvir; glavni okvir
    WebKit zavrne sam, preverjeno 14. 10. 2026 v WebKitGTK 6.0) in blob: istega izvora kot stran (prenos z atributom
    download, izvoz) ali vgrajenega pdf.js (»Shrani«). Prej je Splet vse to prezrl (pregled 14. 10. 2026)."""
    n = (naslov or "").strip()
    nl = n.lower()
    if nl == "about:srcdoc" or nl.startswith("data:"):
        return True
    if nl.startswith("blob:"):
        if nl.startswith("blob:webkit-pdfjs-viewer://"):
            return True
        izvor = _izvor(n[5:])
        return izvor.startswith(("https://", "http://")) and izvor == _izvor(stran)
    return False


def _js_vrednost(rezultat):
    """Vrednost sporocila skripte (WebKitGTK 6.0 da JSC.Value)."""
    return rezultat


def registriraj_most(upravitelj, ime: str, svet=None) -> None:
    """register_script_message_handler za WebKit 6.0 (ime, svet) in 4.1 (ime / _in_world)."""
    try:
        upravitelj.register_script_message_handler(ime, svet)
        return
    except TypeError:
        pass
    if svet:
        upravitelj.register_script_message_handler_in_world(ime, svet)
    else:
        upravitelj.register_script_message_handler(ime)


def namesti_stevec(W, upravitelj, ob_stevcu, izloceni=None) -> None:
    """Stevec Scita: most samo v locenem svetu (stran v glavnem svetu ga ne doseze) in rele, ki stetje skript
    glavnega sveta (YouTube, AdGuard) prebere iz dogodka DOM - njun neposredni klic mostu se je izgubil (19. 10. 2026)."""
    registriraj_most(upravitelj, adblock.STEVEC_MOST, adblock.STEVEC_SVET)
    upravitelj.connect("script-message-received::" + adblock.STEVEC_MOST, ob_stevcu)
    upravitelj.add_script(W.UserScript.new_for_world(
        adblock.STEVEC_RELE_SCRIPT, W.UserContentInjectedFrames.ALL_FRAMES, W.UserScriptInjectionTime.START,
        adblock.STEVEC_SVET, None, izloceni))


def _unici_pogled(pogled) -> None:
    """Zaprt zavihek: GTK4 nima destroy(), try_close() strani ne ustavi (preizkus 14. 10.: stran je po zaprtju
    zavihka se posiljala sporocila, zvok bi tekel naprej). run_dispose() pogled sprosti takoj, kot destroy() v GTK3."""
    os_stabilnost.oznaci_zaprt(pogled)
    try:
        pogled.stop_loading()
        pogled.run_dispose()
    except Exception:  # noqa: BLE001
        pass
    # Kroge Python/GObject zaprtega pogleda razbije glavna nit (ne nakljucna delovna nit ob samodejnem gc).
    try:
        from gi.repository import GLib
        from core import runtime_safety
        GLib.idle_add(runtime_safety.collect_closed_views)
    except Exception:  # noqa: BLE001
        pass


def _pogled_prenosa(prenos):
    try:
        return prenos.get_web_view()
    except Exception:  # noqa: BLE001
        return None


def _ocisti(skatla) -> None:
    """GTK4: odstrani vse otroke gradnika (ListBox, Box)."""
    otrok = skatla.get_first_child()
    while otrok is not None:
        naslednji = otrok.get_next_sibling()
        skatla.remove(otrok)
        otrok = naslednji


def _kratka_pot(pot: str) -> str:
    """Pot za uporabnika: domaca mapa kot ~ (krajse in brez uporabniskega imena na posnetkih zaslona)."""
    dom = os.path.expanduser("~")
    return "~" + pot[len(dom):] if pot == dom or pot.startswith(dom + os.sep) else pot


def _robovi(gradnik, rob: int):
    for stran in ("set_margin_start", "set_margin_end", "set_margin_top", "set_margin_bottom"):
        getattr(gradnik, stran)(rob)
    return gradnik


def google_z_izbiro_racuna(naslov: str) -> str:
    """Zahteva OAuth »Prijava z Googlom« brez parametra prompt: isti naslov s prompt=select_account (Google pokaze
    izbiro racuna in »Uporabi drug racun«). Sicer prazen niz. Tihe prijave (prompt=none) in okvirji niso prizadeti."""
    try:
        deli = urllib.parse.urlsplit(naslov)
    except ValueError:
        return ""
    if deli.scheme != "https" or (deli.hostname or "").lower() != "accounts.google.com":
        return ""
    if not re.fullmatch(r"/o/oauth2(?:/v2)?/auth|/signin/oauth(?:/v2)?", deli.path or ""):
        return ""
    poizvedba = urllib.parse.parse_qsl(deli.query, keep_blank_values=True)
    if not any(k == "client_id" for k, _ in poizvedba) or any(k == "prompt" for k, _ in poizvedba):
        return ""
    poizvedba.append(("prompt", "select_account"))
    return urllib.parse.urlunsplit(deli._replace(query=urllib.parse.urlencode(poizvedba)))

class _Tipka:
    """Tipka iz GTK4 EventControllerKey z enakima poljema kot Gdk.EventKey v GTK3 (keyval, state)."""
    __slots__ = ("keyval", "state")

    def __init__(self, keyval, state):
        self.keyval, self.state = keyval, state

    def get_keyval(self):
        return True, self.keyval

    def get_state(self):
        return True, self.state


class _Klik:
    """Klik iz GTK4 GestureClick z enakimi polji kot Gdk.EventButton v GTK3 (button, x, y)."""
    __slots__ = ("button", "x", "y")

    def __init__(self, button, x, y):
        self.button, self.x, self.y = button, x, y


#: Funkcije WebKita, ki pogled v ozadju dusijo (izmerjeno 15. 10. 2026, WebKitGTK 2.52, Xvfb: stran s setInterval 1 s je
#: v pogledu, ki ni prikazan - skrit sklad, skrito okno ali brez okna -, v 60 s naredila 33 tikov, z izklopljenimi temi
#: funkcijami 60). Vdelani klepeti morajo delovati v realnem casu (lastnik, 15. 10. 2026); zavihki Spleta dusenje
#: ohranijo (varcuje procesor in baterijo).
DUSENJE_V_OZADJU = ("HiddenPageDOMTimerThrottling", "PageVisibilityBasedProcessSuppression")


def izklopi_dusenje(WebKit, nastavitve) -> list:
    """Na nastavitvah pogleda izklopi dusenje skritih strani; vrne imena izklopljenih funkcij."""
    izklopljene = []
    try:
        funkcije = WebKit.Settings.get_all_features()
    except Exception:  # noqa: BLE001 - WebKit brez API funkcij (pred 2.42)
        return izklopljene
    for i in range(funkcije.get_length()):
        f = funkcije.get(i)
        if f.get_identifier() in DUSENJE_V_OZADJU:
            try:
                nastavitve.set_feature_enabled(f, False)
                izklopljene.append(f.get_identifier())
            except Exception:  # noqa: BLE001
                pass
    return izklopljene


class SpletnaAplikacija:
    """Vdelana spletna aplikacija (kanal v Sporocilih, stranska plosca brskalnika): en pogled Spleta z isto sejo,
    zascito in dovoljenji kot zavihki, a brez zavihka. Pojavna okna (prijava z Googlom, Microsoftom, Apple) se odprejo v
    lastnem oknu in se po prijavi zaprejo nazaj v aplikacijo; navadne povezave (target=_blank, srednji klik) gredo v
    Splet. Nad stranjo je vrstica za blokirano pojavno okno (kot v Spletu).

    Klici gostitelja: ob_naslovu(naslov strani), ob_obvestilu(naslov, besedilo, klik) - klik() pove strani, da je
    uporabnik kliknil obvestilo."""

    def __init__(self, splet, naslov: str, ob_naslovu=None, ob_obvestilu=None) -> None:
        Gtk = splet.Gtk
        self.splet, self.naslov = splet, naslov
        self.ob_naslovu, self.ob_obvestilu = ob_naslovu, ob_obvestilu
        self.unicena = False
        self.pojavna_okna: list = []
        self.gradnik = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.gradnik.add_css_class("safeer-aplikacija")
        self.vrstica = Gtk.Revealer()
        vrsta = _robovi(Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8), 4)
        vrsta.set_name("splet-pojavna")
        self._napis = Gtk.Label(xalign=0, hexpand=True)
        self._napis.set_ellipsize(splet.Pango.EllipsizeMode.MIDDLE)
        self._odpri = Gtk.Button(label=splet._t("po_odpri"))
        self._vedno = Gtk.Button()
        skrij = Gtk.Button.new_from_icon_name("window-close-symbolic")
        skrij.set_has_frame(False)
        # Gumb samo z ikono: bralnik zaslona brez imena prebere le »gumb« (pregled dostopnosti 18. 10. 2026).
        skrij.set_tooltip_text(splet._t("zapri"))
        skrij.update_property([Gtk.AccessibleProperty.LABEL], [splet._t("zapri")])
        skrij.connect("clicked", lambda *_: self.vrstica.set_reveal_child(False))
        for g in (self._napis, self._odpri, self._vedno, skrij):
            vrsta.append(g)
        self._odpri.connect("clicked", lambda *_: self._blokirano_odpri(False))
        self._vedno.connect("clicked", lambda *_: self._blokirano_odpri(True))
        self.vrstica.set_child(vrsta)
        self.gradnik.append(self.vrstica)
        self._blokirano = None
        self.pogled = splet._pogled_aplikacije(self)
        self.pogled.set_vexpand(True)
        self.pogled.set_hexpand(True)
        self.gradnik.append(self.pogled)
        splet._nalozi_zasciteno(self.pogled, naslov)   # kanal ob zagonu: tudi pocaka na zascito zagona

    # -- dejanja gostitelja
    def domov(self) -> None:
        self.pogled.load_uri(self.naslov)

    def nazaj(self) -> None:
        if self.pogled.can_go_back():
            self.pogled.go_back()

    def osvezi(self) -> None:
        self.pogled.reload()

    def uri(self) -> str:
        return self.pogled.get_uri() or ""

    def unici(self) -> None:
        """Pogled se sprosti (ne le skrije): spletni proces se konca in vrne pomnilnik (izklop kanala)."""
        if self.unicena:
            return
        self.unicena = True
        for okno in list(self.pojavna_okna):
            try:
                okno.destroy()
            except Exception:  # noqa: BLE001
                pass
        self.splet._pozabi_aplikacijo(self)
        stars = self.gradnik.get_parent()
        if stars is not None:
            try:
                stars.remove(self.gradnik)
            except Exception:  # noqa: BLE001 - stars brez remove (npr. Gtk.Window)
                self.gradnik.unparent()
        self.gradnik.remove(self.pogled)      # GTK: pogled brez starsa, preden ga sprostimo (run_dispose)
        _unici_pogled(self.pogled)

    # -- pojavna okna, ki jih pravila blokirajo
    def pokazi_blokirano(self, pogled, cilj: str) -> None:
        s = self.splet
        self._blokirano = (pogled.get_uri() or "", cilj)
        stran = pojavna_okna.osnova(pojavna_okna.gostitelj(self._blokirano[0]))
        self._napis.set_text(s._t("po_blokirano").format(cilj=pojavna_okna.gostitelj(cilj) or cilj))
        self._vedno.set_label(s._t("po_vedno").format(stran=stran))
        self._vedno.set_visible(bool(stran))
        self.vrstica.set_reveal_child(True)

    def _blokirano_odpri(self, vedno: bool) -> None:
        if not self._blokirano:
            return
        izvor, cilj = self._blokirano
        self._blokirano = None
        self.vrstica.set_reveal_child(False)
        if vedno:
            self.splet.config.set("popup_dovoljeni",
                                  pojavna_okna.zapomni(self.splet.config.get("popup_dovoljeni", []), izvor))
        self.splet.odpri_zunaj(cilj)


def _metoda_odpiralca(nov, dejanje) -> None:
    """Metodo prve zahteve novega pogleda (target=_blank, window.open) pove dejanje odpiralca: POST obrazca se ob
    napaki ne sme ponoviti kot GET, GET pa ohrani samodejno ponovitev (OpenAI pregled 1.0.129). Brez podatka
    NetworkErrorHandler ne ponavlja."""
    try:
        zahteva = dejanje.get_request()
        naslov = zahteva.get_uri() or ""
        if naslov and getattr(nov, "_safeer_napake", None) is not None:
            nov._safeer_napake.requests[naslov] = zahteva.get_http_method() or "GET"
    except Exception:  # noqa: BLE001
        pass


def _pid_ziv(pid: int) -> bool:
    """Preveri, ali proces s podanim PID se obstaja."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError as e:
        import errno
        return e.errno == errno.EPERM


def _zacasna_baza_avtomatizacije(okolje=None) -> str:
    """Izbere $XDG_RUNTIME_DIR, ce obstaja in je pisljiv, sicer sistemsko zacasno mapo."""
    import tempfile
    env = os.environ if okolje is None else okolje
    xdg = env.get("XDG_RUNTIME_DIR")
    if xdg and os.path.isdir(xdg) and os.access(xdg, os.W_OK):
        return xdg
    return tempfile.gettempdir()


def _je_zacasna_mapa_avtomatizacije(pot: Optional[str], okolje=None) -> bool:
    """S1: Preveri, ali je pot veljavna zacasna mapa avtomatizacije (safeer-avtomatizacija-* pod bazo)."""
    if not pot or not isinstance(pot, str):
        return False
    try:
        norm_pot = os.path.abspath(os.path.realpath(pot))
        ime = os.path.basename(norm_pot)
        if not ime.startswith("safeer-avtomatizacija-"):
            return False
        from core.config import CONFIG_DIR
        if norm_pot == os.path.abspath(os.path.realpath(CONFIG_DIR)):
            return False
        import tempfile
        veljavne_baze = {
            os.path.abspath(os.path.realpath(_zacasna_baza_avtomatizacije(okolje))),
            os.path.abspath(os.path.realpath(tempfile.gettempdir())),
        }
        env = os.environ if okolje is None else okolje
        xdg = env.get("XDG_RUNTIME_DIR")
        if xdg and os.path.isdir(xdg):
            veljavne_baze.add(os.path.abspath(os.path.realpath(xdg)))
        starsek = os.path.dirname(norm_pot)
        return starsek in veljavne_baze
    except Exception:
        return False


def pocisti_stare_zacasne_avtomatizacije(okolje=None) -> None:
    """Pobrise zacasne mape safeer-avtomatizacija-*, ki nimajo zivega procesa (PID)."""
    import shutil
    import tempfile
    env = os.environ if okolje is None else okolje
    baze = []
    xdg = env.get("XDG_RUNTIME_DIR")
    if xdg and os.path.isdir(xdg):
        baze.append(xdg)
    tmp = tempfile.gettempdir()
    if tmp not in baze and os.path.isdir(tmp):
        baze.append(tmp)

    moj_uid = os.getuid() if hasattr(os, "getuid") else None
    for baza in baze:
        try:
            imena = os.listdir(baza)
        except OSError:
            continue
        for ime in imena:
            if not ime.startswith("safeer-avtomatizacija-"):
                continue
            pot = os.path.join(baza, ime)
            try:
                st = os.lstat(pot)
            except OSError:
                continue
            # N3: Preveri, da je mapa nasega uporabnika in ni simlink
            if os.path.islink(pot) or not os.path.isdir(pot):
                continue
            if moj_uid is not None and st.st_uid != moj_uid:
                continue
            pid = None
            pid_dat = os.path.join(pot, ".pid")
            if os.path.isfile(pid_dat):
                try:
                    with open(pid_dat, "r", encoding="utf-8") as f:
                        pid = int(f.read().strip())
                except (ValueError, OSError):
                    pass
            if pid is None:
                delcki = ime.split("-")
                if len(delcki) >= 3 and delcki[2].isdigit():
                    pid = int(delcki[2])
            if pid is not None and _pid_ziv(pid):
                continue
            try:
                shutil.rmtree(pot, ignore_errors=True)
            except Exception as e:
                print(f"[Safeer Splet] ciscenje zacasne mape {pot}:", e)


def ustvari_zacasno_mapo_avtomatizacije(okolje=None) -> str:
    """Ustvari novo zacasno mapo v $XDG_RUNTIME_DIR (ali /tmp) z zascitnim zapisom PID."""
    import tempfile
    baza = _zacasna_baza_avtomatizacije(okolje)
    pid = os.getpid()
    pot = tempfile.mkdtemp(prefix=f"safeer-avtomatizacija-{pid}-", dir=baza)
    try:
        with open(os.path.join(pot, ".pid"), "w", encoding="utf-8") as f:
            f.write(str(pid))
    except OSError:
        pass
    return pot


def _prost(splet, pogled) -> bool:
    """Zavihek z naso zacetno stranjo, ki ga sme zamenjati naslednja stran."""
    zascita_zagona = getattr(splet, "_zascita_zagona", None)
    # Ob hladnem zagonu je zavihek, ki se caka na zascito, se prazen - a ni prost (sicer ostane samo zadnji naslov).
    caka = zascita_zagona is not None and any(p is pogled for p, _u in zascita_zagona.cakajoci())
    if pogled is None or caka:                              # uspan zavihek ima prazen get_uri, a ni prost
        return False
    naslov = splet_spanje.naslov_pogleda(pogled)
    # about:blank je lahko okno za prijavo, ki ga je odprla stran: ni prost.
    return naslov != "about:blank" and ozadje_strani.nasa_stran(naslov, os.path.join(splet.koren, "ui"))


class VdelaniSplet:
    """GTK4 gradnik z zavihki (WebKitGTK 6.0); namenoma ni okno in zato ne more zapustiti Safeer OS.

    Prehod na GTK4 (lastnik, 14. 10. 2026): na X11 GTK3 nima EGL, zato je WebKit vsak okvir kopiral prek procesorja
    v vmesnik in Xorg (24ur ~40 % jedra); GTK4 sliko pokaze z EGL brez kopije. Lupina Safeer OS je v QML (kot na
    Windows), Splet in vsebine ostanejo na nasem WebKitGTK - v istem procesu (Qt vrti zanko GLib)."""

    #: Vdelane aplikacije (glej __init__); na razredu prazno in nespremenljivo za predmete brez __init__ (preizkusi).
    aplikacije = MappingProxyType({})

    def odpri_zunaj(self, naslov: str):
        """Navadna povezava iz vdelane aplikacije (target=_blank, srednji klik): gostitelj jo odpre v svojem Spletu
        (Safeer OS: okno Splet) - nastavi jo kot atribut predmeta. Privzeto nov zavihek tega Spleta."""
        return self.odpri_povezavo(naslov)

    @staticmethod
    def zasciteni_podatki() -> set:
        """Registrirane domene, katerih podatkov (piskotki, shramba strani, predpomnilnik) brisanje Spleta ne izbrise:
        dodani kanali Sporocil (lastnik, 15. 10. 2026 - prijava in sporocila ostanejo med zagoni). Gostitelj jo
        nastavi kot atribut predmeta."""
        return set()

    def __init__(self, Gtk, Gdk, Gio, GLib, WebKit2, koren: str, jezik, stanje_povezave,
                 odpri_zapisek=None, stars=None, stremio_dodatek=None, prvi_zavihek: bool = True, config=None,
                 avtomatizacija: bool = False, govor=None):
        # WebKit2 je tu modul WebKit (API 6.0); ime parametra ostane zaradi skupnih pomoznih funkcij.
        self.Gtk, self.Gdk, self.Gio, self.GLib, self.WebKit2 = Gtk, Gdk, Gio, GLib, WebKit2
        self.avtomatizacija = bool(avtomatizacija)
        import gi
        gi.require_version("Pango", "1.0")
        from gi.repository import Pango
        self.Pango = Pango
        self.koren, self.jezik = koren, jezik
        self.stanje_povezave, self.odpri_zapisek = stanje_povezave, odpri_zapisek
        self.stars = stars
        #: Gumb »Install« dodatka Stremio (povezava stremio://...): Safeer Player pokaze dodatek in vprasa (kot Android).
        self.stremio_dodatek = stremio_dodatek
        self._zacasna_mapa = None
        self._ustvaril_zacasno = False
        if self.avtomatizacija and config is None:
            pocisti_stare_zacasne_avtomatizacije()
            self._zacasna_mapa = ustvari_zacasno_mapo_avtomatizacije()
            self._ustvaril_zacasno = True
            self.config = ConfigManager(config_dir=self._zacasna_mapa)
        else:
            self.config = config if config is not None else ConfigManager()
        ucene_brez_pospesevanja(self.config)   # ob novi razlicici kompozitorja pozabi stari uceni seznam
        #: »Vsili temno« (core/splet_temno.py): skripta Dark Reader vsakega pogleda, da jo ob spremembi zamenjamo.
        self._temno_skripte = weakref.WeakKeyDictionary()
        try:
            Gtk.Settings.get_default().connect("notify::gtk-application-prefer-dark-theme", lambda *_: self._temno_osvezi())
        except Exception:
            pass
        # Stevec zavihkov za imena v skladu. NE self._stevec: to je metoda (stevec Scita iz kozmeticne skripte) - celo
        # stevilo z istim imenom jo je zakrilo in vsako sporocilo stevca je padlo s TypeError (od 1.0.109, najdeno
        # 18. 10. 2026 v dnevniku meritev na testnem PC).
        self.zavihki, self.aktivni, self._st_zavihkov = [], None, 0
        self.filter, self.filter_store, self.filter_agent = None, None, None
        self.prenosi = []
        #: Vdelane spletne aplikacije (pogled -> SpletnaAplikacija; tudi pojavna okna aplikacije): glej aplikacija().
        self.aplikacije = {}
        self._threat_service = None
        self._ustvari_kontekst()
        # Spanje zavihkov v ozadju in safeer://procesi (core/splet_spanje.py, iz GTK3); obnova omreznega procesa je v
        # 1.0.129 izklopljena (RECIKLIRANJE_OMREZNEGA).
        self.spanje = splet_spanje.SpanjeZavihkov(self)
        self._govor = govor
        self._zgradi()
        self._zazeni_zascito()
        if prvi_zavihek:
            # Brez prvega zavihka (jedro vgrajenih kanalov Sporocil): zavihek nastane ob prvem odpri() - kot po
            # sprosti_zavihke(); do takrat Splet nima spletnega procesa za zacetno stran.
            self.nov_zavihek()
        self.GLib.timeout_add_seconds(5, self.osvezi_povezavo)
        # Tiha izguba sifriranega DNS (pregled 18. 10. 2026) mora biti vidna - mirno, ob scitu v vrstici, brez okna.
        self._dns_nesifriran = False
        self.GLib.timeout_add_seconds(10, self._osvezi_dns_stanje)


    def _okno_za_dialog(self, pogled=None):
        """Okno, nad katerim se odpre dialog: tisto, v katerem je Splet ZDAJ (na delovni povrsini je to svoje okno
        »Splet«, ne okno delovne povrsine, ki je bilo podano ob ustvarjanju). Modalni dialog nad napacnim oknom je ostal
        skrit ZA celozaslonskim Spletom in zaklenil vnos vanj - Splet je bil videti zamrznjen (lastnik, 12. 10. 2026).
        pogled: zahteva vdelane aplikacije (Sporocila) - dialog je nad njenim oknom, ne nad (morda skritim) Spletom."""
        if pogled is not None:
            try:
                vrh = pogled.get_root()
                if isinstance(vrh, self.Gtk.Window) and vrh.get_visible():
                    return vrh
            except Exception:  # noqa: BLE001
                pass
        try:
            vrh = self.gradnik.get_root()
            if isinstance(vrh, self.Gtk.Window) and vrh.get_visible():
                return vrh
        except Exception:
            pass
        return self.stars
    def _t(self, kljuc: str, **vrednosti) -> str:
        j = self.jezik() if callable(self.jezik) else self.jezik
        niz = besedila(j).get(kljuc, kljuc)
        return niz.format(**vrednosti) if vrednosti else niz

    def _ustvari_kontekst(self) -> None:
        WebKit2 = self.WebKit2
        from core import pomnilnik, profil_naprave
        # Profil naprave (core/profil_naprave.py): meje pomnilnika in GLOBALNI model predpomnilnika - ta mora biti
        # nastavljen PRED nastankom konteksta, ker WebProcessCache prebere model ob nastanku (WebProcessCache.cpp).
        self.profil = profil_naprave.trenutni()
        profil_naprave.nastavi_model(WebKit2, profil=self.profil)
        if self.avtomatizacija:
            # K1/S3: Nacin avtomatizacije tece v cisti efemerni seji brez piskotkov ali podatkov uporabnika.
            # Ce ustvarjanje efemerne seje ne uspe, se avtomatizacija zavrne (brez stalne seje).
            try:
                self.seja = WebKit2.NetworkSession.new_ephemeral()
            except Exception as napaka:
                print("[Safeer OS Splet] efemerna seja ni uspela:", napaka)
                raise RuntimeError(f"Ustvarjanje efemerne seje za avtomatizacijo ni uspelo: {napaka}") from napaka
        else:
            mapa = os.path.join(self.config.config_dir, "web-data")
            os.makedirs(mapa, exist_ok=True)
            # WebKitGTK 6.0: podatki, piskotki, posrednik in prenosi so na NetworkSession (ista mapa kot prej: obstojece
            # prijave, zgodovina shrambe in piskotki ostanejo). Peskovnik je v 6.0 vedno vklopljen (ni vec izklopa).
            try:
                self.seja = WebKit2.NetworkSession.new(mapa, os.path.join(mapa, "cache"))
                piskotki = self.seja.get_cookie_manager()
                piskotki.set_persistent_storage(os.path.join(self.config.config_dir, "cookies.sqlite"),
                                                WebKit2.CookiePersistentStorage.SQLITE)
                piskotki.set_accept_policy(WebKit2.CookieAcceptPolicy.NO_THIRD_PARTY)
                if self.config.get("zascita_itp", False):
                    self.seja.set_itp_enabled(True)      # stroga zascita (core/zascita.py)
            except Exception as napaka:
                print("[Safeer OS Splet] shramba:", napaka)
                self.seja = WebKit2.NetworkSession.get_default()
        try:
            # Ikone strani v zavihkih (lastnik 17. 10. 2026: vsi zavihki so imeli isti globus - strani se ni dalo locit).
            self.seja.get_website_data_manager().set_favicons_enabled(True)
        except Exception:
            pass
        try:
            self.kontekst = pomnilnik.kontekst(WebKit2, self.profil.meja_sprostitve_mb, ubij_mb=self.profil.meja_strani_mb)
        except Exception as napaka:
            print("[Safeer OS Splet] kontekst:", napaka)
            self.kontekst = WebKit2.WebContext.get_default()
        if self.avtomatizacija:
            try:
                self.kontekst.set_automation_allowed(True)
                self.kontekst.connect("automation-started", self._ob_zacetku_avtomatizacije)
            except Exception as napaka:
                print("[Safeer OS Splet] avtomatizacija:", napaka)
        # Varuh: proces strani, ki ga WebKitova meja ne ujame (puscanje DMA-BUF), ustavimo sami (core/splet_varuh.py).
        self._varuh_ubil = -1e9
        self.GLib.timeout_add_seconds(5, self._varuh_tik)
        from core import jeziki_strani
        jeziki_strani.nastavi(self.kontekst)     # navigator.language ni vec »C« (core/jeziki_strani.py)
        self._nastavi_omrezje()
        try:
            # Zapomnjena dovoljenja za obvestila (dovoljenja_strani) veljajo ze ob nalaganju strani: Notification.permission
            # je »granted« brez ponovnega vprasanja (vdelani klepeti v Sporocilih jih preverijo ob zagonu).
            self.kontekst.connect("initialize-notification-permissions", self._dovoljenja_obvestil)
        except TypeError:   # WebKit brez signala
            pass
        self.seja.connect("download-started", self._prenos_zacet)
        self._omeji_predpomnilnik()

    def _ob_zacetku_avtomatizacije(self, _kontekst, seja) -> None:
        """Zahteva WebKitWebDriver: seja avtomatizacije ustvari pogled, ki ga nadzoruje."""
        seja.connect("create-web-view", lambda _s: self._avtomatizacija_ustvari_pogled())

    def _avtomatizacija_ustvari_pogled(self):
        """Ustvari nov pogled z is_controlled_by_automation=True (kot Epiphany / Safari)."""
        pogled = self.nov_zavihek(nadzorovan_avtomatizacija=True)
        if self.stars is not None:
            try:
                self.stars.present()
            except Exception as e:
                print("[Safeer Splet] avtomatizacija stars.present:", e)
        return pogled

    def _ustvari_pasico_avtomatizacije(self):
        """V1: Trajna pasica za nacin avtomatizacije (WebDriver) v vseh 6 jezikih."""
        pasica = self.Gtk.Box(orientation=self.Gtk.Orientation.HORIZONTAL, spacing=8)
        pasica.set_name("splet-avtomatizacija-pasica")
        for stran in ("set_margin_start", "set_margin_end", "set_margin_top", "set_margin_bottom"):
            getattr(pasica, stran)(4)
        ikona = self.Gtk.Image.new_from_icon_name("dialog-information-symbolic")
        napis = self.Gtk.Label(label=self._t("avtomatizacija_pasica"), xalign=0, hexpand=True)
        pasica.append(ikona)
        pasica.append(napis)
        return pasica

    def _odpri_inspektor(self) -> bool:
        """Odpre Web Inspector za trenutni pogled, ce so orodja za razvijalce vklopljena."""
        if not self.config.get("developer_extras_enabled", False):
            return False
        p = self.trenutni()
        if p is not None:
            try:
                insp = p.get_inspector()
                if insp is not None:
                    insp.show()
                    return True
            except Exception as e:
                print("[Splet] inspektor:", e)
        return False

    def _nastavi_orodja_za_razvijalce(self, vklopljeno: bool) -> None:
        """Nastavi orodja za razvijalce (set_enable_developer_extras) na vseh pogledih."""
        self.config.set("developer_extras_enabled", bool(vklopljeno))
        for z in getattr(self, "zavihki", []):
            try:
                z["pogled"].get_settings().set_enable_developer_extras(bool(vklopljeno))
            except Exception as e:
                print("[Safeer Splet] developer_extras zavihek:", e)
        for p in getattr(self, "aplikacije", {}):
            try:
                p.get_settings().set_enable_developer_extras(bool(vklopljeno))
            except Exception as e:
                print("[Safeer Splet] developer_extras aplikacija:", e)

    def mapa_prenosov(self) -> str:
        """Sistemska mapa za prenose ali <zacasna mapa>/prenosi v nacinu avtomatizacije."""
        if getattr(self, "avtomatizacija", False):
            zacasna = getattr(self, "_zacasna_mapa", None)
            if not zacasna and hasattr(self, "config"):
                cdir = getattr(self.config, "config_dir", None)
                if cdir and _je_zacasna_mapa_avtomatizacije(cdir):
                    zacasna = cdir
            if zacasna:
                cilj = os.path.join(zacasna, "prenosi")
                os.makedirs(cilj, exist_ok=True)
                return cilj
        return splet_prenosi.mapa_prenosov(self.GLib)

    def pospravi(self) -> None:
        """Pospravi zacasne datoteke ob izhodu (nacin avtomatizacije).

        S1: Brise samo mapo, ki jo je ustvaril sam (self._ustvaril_zacasno) in
        ki ustreza zacasni mapi avtomatizacije (safeer-avtomatizacija-* pod bazo).
        NIKOLI config_dir, ki ga je dobil od zunaj."""
        if (
            getattr(self, "_ustvaril_zacasno", False)
            and getattr(self, "_zacasna_mapa", None)
            and os.path.isdir(self._zacasna_mapa)
            and _je_zacasna_mapa_avtomatizacije(self._zacasna_mapa)
        ):
            import shutil
            try:
                shutil.rmtree(self._zacasna_mapa, ignore_errors=True)
            except Exception as e:
                print("[Safeer Splet] pospravi zacasno:", e)
        self._zacasna_mapa = None

    def _dovoljenja_obvestil(self, kontekst, *_a) -> None:
        dovoljeni, zavrnjeni = dovoljenja_strani.izvori_obvestil(self.config)
        try:
            Izvor = self.WebKit2.SecurityOrigin
            kontekst.initialize_notification_permissions([Izvor.new_for_uri(u) for u in dovoljeni],
                                                         [Izvor.new_for_uri(u) for u in zavrnjeni])
        except Exception as napaka:  # noqa: BLE001
            print("[Splet] dovoljenja obvestil:", napaka, flush=True)

    def podatki(self):
        """WebsiteDataManager Spleta (6.0: na seji)."""
        return self.seja.get_website_data_manager()

    def _lasten_posrednik(self) -> str:
        """Naslov lastnega posrednika, ce ga seja uporablja (stran napake ga omeni); sicer ""."""
        if self.config.get("secure_proxy_mode", "disabled") == "custom":
            return str(self.config.get("secure_proxy_url", "") or "").strip()
        return ""

    def _nastavi_omrezje(self) -> None:
        W = self.WebKit2
        izjeme = ["localhost", "127.0.0.0/8", "::1", "10.0.0.0/8", "192.168.0.0/16", "172.16.0.0/12", ".local"]
        try:
            nacin = self.config.get("secure_proxy_mode", "disabled")
            if nacin == "custom" and self.config.get("secure_proxy_url", "").strip():
                p = W.NetworkProxySettings.new(self.config.get("secure_proxy_url").strip(), izjeme)
                self.seja.set_proxy_settings(W.NetworkProxyMode.CUSTOM, p)
                return
            doh = doh_iz_nastavitev(self.config)
            if doh and doh.actual_port > 0:
                p = nastavitve_posrednika(W, doh.actual_port, izjeme)
                self.seja.set_proxy_settings(W.NetworkProxyMode.CUSTOM, p)
                return
            self.seja.set_proxy_settings(W.NetworkProxyMode.DEFAULT, None)
        except Exception as napaka:
            print("[Safeer OS Splet] DoH/proxy:", napaka)

    def _zgradi(self) -> None:
        Gtk, Gdk = self.Gtk, self.Gdk
        self.gradnik = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.gradnik.set_name("safeer-splet")
        self.vrstica_zavihkov = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.vrstica_zavihkov.set_name("splet-zavihki")
        self.skatla_zavihkov = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.skatla_zavihkov.set_margin_start(10)
        # Zavihki v drsniku: veliko zavihkov ne razsiri okna cez zaslon (preizkus 14. 10.: okno ni slo vec na zaslon);
        # ko jih je prevec, se vrstica drsi (kolesce, Ctrl+Tab), kot v Firefoxu.
        self.drsnik_zavihkov = Gtk.ScrolledWindow()
        self.drsnik_zavihkov.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.NEVER)
        self.drsnik_zavihkov.set_propagate_natural_width(True)
        self.drsnik_zavihkov.set_child(self.skatla_zavihkov)
        self.vrstica_zavihkov.append(self.drsnik_zavihkov)
        self.nov_gumb = self._gumb("+", lambda *_: self.nov_zavihek(), "new-tab")
        self._poimenuj(self.nov_gumb, "nov")
        self.vrstica_zavihkov.append(self.nov_gumb)
        presledek = Gtk.Box(); presledek.set_hexpand(True)
        self.vrstica_zavihkov.append(presledek)
        self.povezava = Gtk.Label(label="")
        self.povezava.set_name("splet-povezava")
        self.povezava.set_margin_end(18)
        self.vrstica_zavihkov.append(self.povezava)
        self.gradnik.append(self.vrstica_zavihkov)

        orodja = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        orodja.set_name("splet-orodja")
        self.nazaj = self._poimenuj(self._gumb("←", lambda *_: self.trenutni() and self.trenutni().go_back(), "nav"), "nazaj")
        self.naprej = self._poimenuj(self._gumb("→", lambda *_: self.trenutni() and self.trenutni().go_forward(), "nav"),
                                     "naprej")
        self.osvezi = self._poimenuj(self._gumb("↻", lambda *_: self._osvezi_trenutni(), "nav"), "osvezi")
        self.domov = self._poimenuj(self._gumb("⌂", lambda *_: self.odpri_domov(), "nav"), "domov")
        for g in (self.nazaj, self.naprej, self.osvezi, self.domov):
            orodja.append(g)
        naslov = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        naslov.set_name("splet-naslov")
        naslov.set_hexpand(True)
        naslov.set_margin_start(4); naslov.set_margin_end(4)
        self.kljucavnica = (Gtk.Image.new_from_icon_name("channel-secure-symbolic")
                            if self._ima_ikono("channel-secure-symbolic") else Gtk.Label(label="🔒"))
        self.kljucavnica.set_margin_start(8); self.kljucavnica.set_margin_end(8)
        self.vnos = Gtk.Entry()
        self.vnos.set_name("splet-vnos")
        self.vnos.set_hexpand(True)
        self.vnos.set_placeholder_text(self._t("naslov"))
        self.vnos.connect("activate", self._vnesi_naslov)
        self._tipke(self.vnos, lambda e: self.tipka(e))
        self.zvezdica = self._poimenuj(self._gumb("☆", lambda *_: self.dodaj_trenutno(), "address-action"), "dodaj")
        self.zvezdica.set_margin_end(5)
        self.gumb_povecave = Gtk.Button(label="100 %")
        self.gumb_povecave.set_has_frame(False)
        self.gumb_povecave.add_css_class("address-action")
        self.gumb_povecave.set_tooltip_text(self._t("povecava_vrni"))
        self.gumb_povecave.connect("clicked", lambda *_: self.izvedi("povecava-0"))
        self.gumb_povecave.set_visible(False)
        naslov.append(self.kljucavnica)
        naslov.append(self.vnos)
        self.skripte = splet_skripte.SpletSkripte(self)     # uporabniske skripte: oznaka, ko tecejo na strani
        naslov.append(self.skripte.znak)
        naslov.append(self.gumb_povecave)
        # Mikrofon (core/glas_vnos.py nad core/os_govor.py, prepoznava na tem racunalniku): samo, kjer govor dela.
        self.mikrofon, self._glas = None, None
        if self._govor is not None and self._govor.stanje().get("podprto"):
            from core import glas_vnos, os_govor
            self.mikrofon = (Gtk.Button.new_from_icon_name("audio-input-microphone-symbolic")
                             if self._ima_ikono("audio-input-microphone-symbolic") else Gtk.Button(label="🎤"))
            self.mikrofon.set_has_frame(False)
            self.mikrofon.add_css_class("address-action")
            self._poimenuj(self.mikrofon, "glas")
            self.mikrofon.connect("clicked", lambda *_: self._glas_klik())
            self._tipke(self.mikrofon, lambda e: self.tipka(e))     # po kliku je fokus na gumbu: Esc mora priti do preklica
            # Naslovna vrstica ni vec vidna (drug razdelek, zaprto okno): mikrofon ne sme poslusati naprej.
            self.mikrofon.connect("unmap", lambda *_: self._glas.skrij())
            jezik_vmesnika = self.jezik
            self._glas = glas_vnos.GlasVnos(
                self._govor, lambda: os_govor.jezik_govora(jezik_vmesnika() if callable(jezik_vmesnika) else jezik_vmesnika),
                lambda izid: self.GLib.idle_add(self._glas_izid, izid),
                lambda s: self.GLib.idle_add(self._glas_stanje, s))
            naslov.append(self.mikrofon)
        naslov.append(self.zvezdica)
        orodja.append(naslov)
        self.gumb_prenosov = self._gumb("⬇", self._pokazi_prenose, "nav")
        self._poimenuj(self.gumb_prenosov, "prenosi")
        self.gumb_prenosov.set_visible(False)
        orodja.append(self.gumb_prenosov)
        self.scit = self._gumb("♢", lambda *_: self._pokazi_scit(), "nav")
        self.scit.set_tooltip_text(self._t("scit"))
        orodja.append(self.scit)
        meni = Gtk.MenuButton()
        meni.set_icon_name("open-menu-symbolic")
        meni.set_name("splet-meni")
        meni.set_tooltip_text(self._t("meni"))
        self._meni_gumb = meni
        self._namesti_dejanja()
        # Meni se zgradi ob odprtju (vnos »Vsili temno na tej strani« je odvisen od trenutne strani).
        meni.set_create_popup_func(lambda g, *_: g.set_menu_model(self._meni()))
        orodja.append(meni)
        self.gradnik.append(orodja)
        self.orodja = orodja

        self.najdi_vrstica = Gtk.SearchBar()
        self.najdi_vnos = Gtk.SearchEntry()
        self.najdi_vnos.set_placeholder_text(self._t("isci"))
        self.najdi_vnos.connect("search-changed", self._najdi)
        # Enter: naslednji, Shift+Enter: prejsnji, Esc: zapri (kot v Firefoxu); stevec zadetkov.
        self.najdi_vnos.connect("activate", lambda *_: self.izvedi("najdi-naprej"))
        k = Gtk.EventControllerKey()
        k.connect("key-pressed", lambda _k, kv, _c, st: bool(
            Gdk.keyval_name(kv) in ("Return", "KP_Enter") and st & Gdk.ModifierType.SHIFT_MASK
            and self.izvedi("najdi-nazaj")))
        self.najdi_vnos.add_controller(k)
        self.najdi_vnos.connect("previous-match", lambda *_: self.izvedi("najdi-nazaj"))
        self.najdi_vnos.connect("next-match", lambda *_: self.izvedi("najdi-naprej"))
        self.najdi_vnos.connect("stop-search", lambda *_: (self.najdi_vrstica.set_search_mode(False),
                                                          self.trenutni() and self.trenutni().get_find_controller().search_finish()))
        najdi_vrsta = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        najdi_vrsta.append(self.najdi_vnos)
        for ikona, dejanje, namig in (("go-up-symbolic", "najdi-nazaj", "najdi_nazaj"),
                                      ("go-down-symbolic", "najdi-naprej", "najdi_naprej")):
            g = Gtk.Button.new_from_icon_name(ikona); g.set_has_frame(False); g.set_tooltip_text(self._t(namig))
            g.connect("clicked", lambda _g, d=dejanje: self.izvedi(d))
            najdi_vrsta.append(g)
        self.najdi_stevec = Gtk.Label(label="")
        self.najdi_stevec.set_name("splet-najdi-stevec")   # svetlo na temni vrstici (preizkus 14. 10.: neviden)
        najdi_vrsta.append(self.najdi_stevec)
        self.najdi_vrstica.set_child(najdi_vrsta)
        self.najdi_vrstica.connect_entry(self.najdi_vnos)
        self.gradnik.append(self.najdi_vrstica)
        # Blokirano pojavno okno: vrstica nad stranjo (kot v drugih brskalnikih), nic se ne izgubi brez vednosti.
        self.pojavna = Gtk.Revealer()
        vrsta = _robovi(Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8), 4)
        vrsta.set_name("splet-pojavna")
        self.pojavna_napis = Gtk.Label(xalign=0, hexpand=True)
        self.pojavna_napis.set_ellipsize(self.Pango.EllipsizeMode.MIDDLE)
        self.pojavna_odpri = Gtk.Button(label=self._t("po_odpri"))
        self.pojavna_vedno = Gtk.Button()
        skrij = Gtk.Button.new_from_icon_name("window-close-symbolic")
        skrij.set_has_frame(False)
        skrij.set_tooltip_text(self._t("zapri"))
        skrij.update_property([Gtk.AccessibleProperty.LABEL], [self._t("zapri")])
        skrij.connect("clicked", lambda *_: self._vrstica_skrij())
        for g in (self.pojavna_napis, self.pojavna_odpri, self.pojavna_vedno, skrij):
            vrsta.append(g)
        self.pojavna_odpri.connect("clicked", lambda *_: self._vrstica_klik(False))
        self.pojavna_vedno.connect("clicked", lambda *_: self._vrstica_klik(True))
        self.pojavna.set_child(vrsta)
        self._pojavno = None
        self._drm_ponudba = None      # (pogled, url): vrstica ponuja Safeer DRM (isto mesto kot pojavna okna)
        self.gradnik.append(self.pojavna)
        # Vprasanje strani (lokacija, kamera, mikrofon, obvestila ...): vrstica nad stranjo kot v Firefoxu, ne modalno
        # okno. Modalni dialog je zaklenil celo okno Splet - ✕ in Esc nista delovala, ker je vnos dobil le dialog
        # (lastnik, 15. 10. 2026: speedtest.net je zahteval lokacijo, Spleta ni mogel zapreti). Stran ne sme zakleniti
        # brskalnika; odgovor velja za zavihek, kjer je nastal.
        self.vprasanje = Gtk.Revealer()
        vrsta = _robovi(Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8), 4)
        vrsta.set_name("splet-pojavna")
        self.vprasanje_napis = Gtk.Label(xalign=0, hexpand=True)
        self.vprasanje_napis.set_ellipsize(self.Pango.EllipsizeMode.END)
        vrsta.append(self.vprasanje_napis)
        for oznaka, i in (("zavrni", 0), ("dovoli", 1)):
            g = Gtk.Button(label=self._t(oznaka))
            g.connect("clicked", lambda _g, i=i: self._vprasanje_odgovor(i))
            vrsta.append(g)
        skrij = Gtk.Button.new_from_icon_name("window-close-symbolic")
        skrij.set_has_frame(False)
        skrij.set_tooltip_text(self._t("zapri"))
        skrij.update_property([Gtk.AccessibleProperty.LABEL], [self._t("zapri")])
        skrij.connect("clicked", lambda *_: self._vprasanje_odgovor(-1))    # »ne zdaj«: zavrne, ne zapomni
        vrsta.append(skrij)
        self.vprasanje.set_child(vrsta)
        self.gradnik.append(self.vprasanje)
        self._dialogi = []            # odprti dialogi (Gio.Cancellable): zapri_dialoge() jih zapre skupaj s Spletom
        if self.avtomatizacija:
            self.pasica_avtomatizacija = self._ustvari_pasico_avtomatizacije()
            self.gradnik.append(self.pasica_avtomatizacija)
        self.sklad = Gtk.Stack()
        self.sklad.set_transition_type(Gtk.StackTransitionType.NONE)
        self.sklad.set_vexpand(True); self.sklad.set_hexpand(True)
        self.gradnik.append(self.sklad)
        self._css()
        self.osvezi_povezavo()

    # ---------------------------------------------------------------- GTK4 pomocniki
    def _ima_ikono(self, ime: str) -> bool:
        try:
            return self.Gtk.IconTheme.get_for_display(self.Gdk.Display.get_default()).has_icon(ime)
        except Exception:
            return False

    def _tipke(self, gradnik, obdelaj) -> None:
        """GTK4 nadomestek za key-press-event: obdelaj(e) dobi predmet z .keyval in .state (kot Gdk.EventKey)."""
        k = self.Gtk.EventControllerKey()
        k.set_propagation_phase(self.Gtk.PropagationPhase.CAPTURE)
        k.connect("key-pressed", lambda _k, keyval, _koda, stanje:
                  bool(obdelaj(_Tipka(keyval, stanje))))
        gradnik.add_controller(k)

    def _klik(self, gradnik, obdelaj, gumb: int = 0) -> None:
        """GTK4 nadomestek za button-press-event: obdelaj(gumb, x, y, gradnik). Gradnik pride iz krmilnika, zato ga
        obdelaj ne sme hraniti v zaprtju (krmilnik je last gradnika - krog bi gradnik ohranil zivega)."""
        k = self.Gtk.GestureClick()
        k.set_button(gumb)
        k.connect("pressed", lambda g, _n, x, y: obdelaj(g.get_current_button(), x, y, g.get_widget()))
        gradnik.add_controller(k)

    def _namesti_dejanja(self) -> None:
        """Dejanja menija Spleta (Gio.SimpleActionGroup »splet«) za Gio.Menu v PopoverMenu."""
        skupina = self.Gio.SimpleActionGroup()
        dejanja = {
            "nov": lambda: self.nov_zavihek(), "zaznamki": lambda: self._seznam("zaznamki"),
            "zgodovina": lambda: self._seznam("zgodovina"), "uvozi": lambda: self._uvozi(),
            "predpomnilnik": lambda: self._predpomnilnik(), "prenosi": lambda: self._pokazi_prenose(),
            "najdi": lambda: self._pokazi_najdi(), "povecaj": lambda: self._povecava(.1),
            "pomanjsaj": lambda: self._povecava(-.1), "nastavitve": lambda: self._nastavitve(),
            "zapisek": lambda: self._v_zapisek(), "temno": lambda: self._temno_preklopi_stran(),
            "natisni": lambda: self.izvedi("natisni"), "celozaslonsko": lambda: self.izvedi("celozaslonsko"),
            "izbrisi": lambda: self._izbrisi_podatke(), "dovoljenja": lambda: self._dovoljenja_strani(),
            "procesi": lambda: self.spanje.odpri_procese(nov=True),
            "skripte": lambda: self.skripte.pokazi(),
            "inspektor": lambda: self._odpri_inspektor(),
        }
        for ime, dejanje in dejanja.items():
            d = self.Gio.SimpleAction.new(ime, None)
            d.connect("activate", lambda *_a, f=dejanje: f())
            skupina.add_action(d)
        self.gradnik.insert_action_group("splet", skupina)

    def _css(self) -> None:
        # Barve iz assets/os/tokens.css (L8, 5. 11. 2026) - isti vir kot namizje, Medijski center in strani WebKit.
        css = css_spleta(os_lupina.tokeni())
        ponudnik = self.Gtk.CssProvider()
        try:
            ponudnik.load_from_string(css)
        except AttributeError:  # GTK < 4.12
            ponudnik.load_from_data(css, -1)
        self.Gtk.StyleContext.add_provider_for_display(self.Gdk.Display.get_default(), ponudnik,
                                                        self.Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self._css_ponudnik = ponudnik

    def _gumb(self, napis, dejanje, razred):
        # Sistemske simbolne ikone (enake oblike kot na Windows), sicer besedilo.
        ikone = {"←": "go-previous-symbolic", "→": "go-next-symbolic", "↻": "view-refresh-symbolic",
                 "⌂": "go-home-symbolic", "☆": "non-starred-symbolic", "♢": "security-high-symbolic",
                 "+": "list-add-symbolic"}
        if napis in ikone and self._ima_ikono(ikone[napis]):
            g = self.Gtk.Button.new_from_icon_name(ikone[napis])  # dostopnost: ime da klicatelj (_poimenuj)
        else:
            g = self.Gtk.Button(label=napis)
        g.set_has_frame(False)
        g.add_css_class(razred)
        g.connect("clicked", dejanje)
        return g
    def _poimenuj(self, gumb, kljuc):
        """Ime za bralnik zaslona in namig: gumbi z ikono ali znakom (+, ⬇, ×, zvok) so bili brez imena
        (webmaster pregled 20. 10. 2026) - Orca je prebrala samo »gumb«."""
        besedilo = self._t(kljuc)
        gumb.set_tooltip_text(besedilo)
        gumb.update_property([self.Gtk.AccessibleProperty.LABEL], [besedilo])
        return gumb

    # ---------------------------------------------------------------- vsili temno
    def _temno_nacin(self) -> str:
        n = str(self.config.get("temno_nacin", splet_temno.PRIVZETO) or splet_temno.PRIVZETO)
        return n if n in splet_temno.NACINI else splet_temno.PRIVZETO

    def _namizje_temno(self) -> bool:
        """Privzeti prikaz strani sledi nastavitvi sistema (lastnik 17. 10. 2026): GTK ali portal/namizje."""
        try:
            if bool(self.Gtk.Settings.get_default().props.gtk_application_prefer_dark_theme):
                return True
        except Exception:
            pass
        if not hasattr(self, "_portal_temno"):
            self._portal_temno = splet_temno.sistem_temen_portal(self.Gio)
            try:
                bus = self.Gio.bus_get_sync(self.Gio.BusType.SESSION, None)

                def ob_spremembi(*a):
                    self._portal_temno = splet_temno.sistem_temen_portal(self.Gio)
                    self._temno_osvezi()
                bus.signal_subscribe("org.freedesktop.portal.Desktop", "org.freedesktop.portal.Settings",
                                     "SettingChanged", "/org/freedesktop/portal/desktop", "org.freedesktop.appearance",
                                     self.Gio.DBusSignalFlags.NONE, ob_spremembi)
            except Exception:
                pass
        return bool(self._portal_temno)

    def _temno_izjeme(self) -> list:
        izjeme = self.config.get("temno_izjeme", []) or []
        return [str(x) for x in izjeme] if isinstance(izjeme, list) else []

    def _temno_namesti(self, upravitelj):
        try:
            # Prijave, Cloudflare in banke brez Dark Readerja (kot slog CSS v brskalniku; pregled 14. 10. 2026).
            return splet_temno.namesti(self.WebKit2, upravitelj, os.path.join(self.koren, "core"), self._temno_nacin(),
                                       self._namizje_temno(), self._temno_izjeme(), adblock.AUTH_SCRIPT_EXCLUSIONS)
        except Exception as napaka:
            print("[Safeer OS Splet] vsili temno:", napaka)
            return None

    def _temno_osvezi(self, znova_nalozi=None) -> None:
        """Skripto zamenja v vseh zavihkih; znova_nalozi: pogled, ki ga naj takoj osvezi (sprememba se vidi)."""
        for z in list(getattr(self, "zavihki", []) or []):
            pogled = z.get("pogled")
            if pogled is None:
                continue
            upravitelj = pogled.get_user_content_manager()
            splet_temno.odstrani(upravitelj, self._temno_skripte.get(pogled))
            self._temno_skripte[pogled] = self._temno_namesti(upravitelj)
        if znova_nalozi is not None:
            try:
                znova_nalozi.reload()
            except Exception:
                pass

    def _temno_preklopi_stran(self, *_):
        p = self.trenutni()
        g = splet_temno.gostitelj(p.get_uri() if p else "")
        if not g:
            return
        izjeme = self._temno_izjeme()
        izjeme = [x for x in izjeme if x != g] if g in izjeme else izjeme + [g]
        self.config.set("temno_izjeme", izjeme)
        self._temno_osvezi(znova_nalozi=p)

    def _meni(self):
        meni = self.Gio.Menu()
        vnosi = [("nov", "nov"), ("zaznamki", "zaznamki"), ("zgodovina", "zgodovina"), ("uvozi", "uvozi"),
                 ("predpomnilnik", "predpomnilnik"), ("prenosi", "prenosi"), ("najdi", "najdi"),
                 ("povecaj", "povecaj"), ("pomanjsaj", "pomanjsaj"), ("natisni", "natisni"),
                 ("celozaslonsko", "celozaslonsko"), ("nas_brisi", "izbrisi"), ("nas_dovoljenja", "dovoljenja"),
                 ("skripte", "skripte"), ("nastavitve", "nastavitve"), ("zapisek", "zapisek")]
        if not self.odpri_zapisek:
            vnosi = [v for v in vnosi if v[1] != "zapisek"]   # samostojni brskalnik nima zapiskov: brez praznega vnosa
        vnosi = [(self._t(k), d) for k, d in vnosi]
        p = self.trenutni()
        g = splet_temno.gostitelj(p.get_uri() if p else "")
        if g and splet_temno.dejaven(self._temno_nacin(), self._namizje_temno()):
            jezik = str(self.jezik() if callable(self.jezik) else self.jezik or "sl")
            kljuc = "na_strani_vklopi" if g in self._temno_izjeme() else "na_strani_izklopi"
            vnosi.insert(-2, (splet_temno.besedilo(jezik, kljuc), "temno"))
        # Procesi (safeer://procesi, core/splet_spanje.py) pred nastavitvami; besedilo je naslov strani procesov.
        i = next((k for k, v in enumerate(vnosi) if v[1] == "nastavitve"), len(vnosi))
        vnosi.insert(i, (splet_spanje.naslov_menija(self.jezik), "procesi"))
        if self.config.get("developer_extras_enabled", False):
            i_insp = next((k for k, v in enumerate(vnosi) if v[1] == "nastavitve"), len(vnosi))
            vnosi.insert(i_insp, (self._t("inspektor"), "inspektor"))
        for napis, dejanje in vnosi:
            meni.append(napis, "splet." + dejanje)
        return meni

    def _zazeni_zascito(self) -> None:
        # Hladni zagon (pregled 4. 11. 2026): zunanji naslov pocaka na EasyList, vir grozenj in sledilce, najvec
        # zascita.ROK_ZAGONA_S (core/zascita.ZascitaZagona); casovnik ne blokira glavne zanke.
        self._zascita_zagona = zascita.ZascitaZagona(nasa_mapa=os.path.join(self.koren, "ui"))
        self.GLib.timeout_add(50, self._preveri_zascito_zagona)
        try:
            from core.threat_intel import default_data_dir, skupna
            self._threat_service = skupna(default_data_dir("safeer-mint"))   # ista kot v Scitu
            adblock.register_threat_matcher(self._threat_service.match)
        except Exception as napaka:
            print("[Safeer OS Splet] vir grozenj:", napaka)
        # Sledilci in telemetrija (core/scit_pravila.py, podpisan seznam): na vseh zavihkih in kanalih Sporocil, tudi ce
        # je EasyList izklopljen - ob novem seznamu se zamenja povsod.
        self.sledilci = scit_pravila.filter_sledilcev(self.WebKit2, self.GLib)
        if self.sledilci is not None:
            self.sledilci.ob_novem(lambda _f: [self._uporabi_filter(p) for p in self._vsi_pogledi()])
        if not self.config.get("easylist_enabled", True):
            self._zascita_zagona.pripravljena("filter")
            return
        try:
            from core.filter_lists import FilterListAgent
            from core.threat_intel import default_data_dir
            mapa = default_data_dir("safeer-mint").parent / "filter-lists"
            self._filter_mapa = mapa / "compiled"
            # Seznam, ki je ze preveden (oznaka list.sha256 = sha shranjenega seznama), WebKit nalozi iz shrambe; Python
            # ga ne bere in ne pretvarja (meritev 11. 10. 2026: pretvorba je procesu pustila ~170 MiB).
            oznaka = self._filter_mapa / "list.sha256"
            preveden = ""
            try:
                preveden = oznaka.read_text("utf-8").strip()
            except OSError:
                pass
            self.filter_agent = FilterListAgent(mapa, on_rules=lambda p, v: self.GLib.idle_add(self._namesti_filter, p, v),
                                                 never_block_domains=adblock.real_bank_domains())
            from core.webkit_filters import VERZIJA_PRETVORNIKA
            if preveden and preveden == "%s:%s" % (self.filter_agent.saved_sha256(), VERZIJA_PRETVORNIKA):
                self.filter_agent.skip_saved = True
                self._nalozi_preveden_filter()
            # Sicer seznam se ni preveden (prvi zagon, nov seznam): pretvorba traja dlje od roka zagona - do
            # _filter_koncan stran caka najvec zascita.ROK_ZAGONA_S.
            self.filter_agent.start()
        except Exception as napaka:
            print("[Safeer OS Splet] EasyList:", napaka)
            self._zascita_zagona.pripravljena("filter")

    def _preveri_zascito_zagona(self) -> bool:
        """Casovnik GLib (50 ms) do odprtja zascite zagona: vir grozenj (nit) in sledilci (asinhrono) se preverijo
        tu; EasyList javi _nalozi_preveden_filter/_filter_koncan. Vrne False, ko so cakajoci nalozeni."""
        z = getattr(self, "_zascita_zagona", None)
        if z is None:
            return False
        ti = getattr(self, "_threat_service", None)
        if ti is None or not getattr(ti, "enabled", False) or ti.loaded.is_set():
            z.pripravljena("grozenj")
        if getattr(self, "sledilci", None) is None or self.sledilci.filter is not None:
            z.pripravljena("sledilci")
        return not z.preveri()

    def _nalozi_zasciteno(self, pogled, uri: str) -> None:
        """Vsako nalaganje iz odpri/odpri_povezavo/odpri_domov: ob hladnem zagonu zunanji naslov pocaka na zascito."""
        z = getattr(self, "_zascita_zagona", None)
        if z is None:
            pogled.load_uri(uri)
            return
        z.zahtevaj(pogled, uri, lambda p, u: p.load_uri(u))

    def _nalozi_preveden_filter(self) -> None:
        def nalozen(shramba, rezultat, *_a):
            try:
                self.filter = shramba.load_finish(rezultat)
                for p in self._vsi_pogledi():
                    self._uporabi_filter(p)
            except Exception as napaka:
                # Shramba je pokvarjena ali je ni: naslednjic seznam pretvorimo znova.
                print("[Safeer OS Splet] preveden filter:", napaka)
                try:
                    (self._filter_mapa / "list.sha256").unlink()
                except OSError:
                    pass
            finally:
                self._zascita_zagona.pripravljena("filter")   # tudi ob napaki: ne cakamo do roka zaman
        try:
            self._filter_mapa.mkdir(parents=True, exist_ok=True)
            if self.filter_store is None:
                self.filter_store = self.WebKit2.UserContentFilterStore.new(str(self._filter_mapa))
            self.filter_store.load(FILTER_ID, None, nalozen)
        except Exception as napaka:
            print("[Safeer OS Splet] preveden filter:", napaka)
            self._zascita_zagona.pripravljena("filter")

    def _namesti_filter(self, pravila, _vir):
        try:
            self._filter_mapa.mkdir(parents=True, exist_ok=True)
            if self.filter_store is None:
                self.filter_store = self.WebKit2.UserContentFilterStore.new(str(self._filter_mapa))
            sha = hashlib.sha256(pravila.encode("utf-8")).hexdigest()
            podatki = self.GLib.Bytes.new(pravila.encode("utf-8"))
            self.filter_store.save(FILTER_ID, podatki, None, self._filter_koncan, sha)
        except Exception as napaka:
            print("[Safeer OS Splet] filter:", napaka)
        return False

    def _filter_koncan(self, shramba, rezultat, sha):
        try:
            self.filter = shramba.save_finish(rezultat)
            (self._filter_mapa / "compiled.sha256").write_text(sha, "utf-8")
            from core.filter_lists import pocisti_zacasne_filtre
            pocisti_zacasne_filtre(str(self._filter_mapa))
            if self.filter_agent is not None and self.filter_agent.list_sha256:
                from core.webkit_filters import VERZIJA_PRETVORNIKA
                (self._filter_mapa / "list.sha256").write_text("%s:%s" % (self.filter_agent.list_sha256, VERZIJA_PRETVORNIKA), "utf-8")
            for p in self._vsi_pogledi():
                self._uporabi_filter(p)
        except Exception as napaka:
            print("[Safeer OS Splet] prevajanje filtra:", napaka)
        finally:
            z = getattr(self, "_zascita_zagona", None)
            if z is not None:
                z.pripravljena("filter")

    def _vsi_pogledi(self) -> list:
        """Zavihki, vdelane aplikacije (z njihovimi pojavnimi okni) in skriti pogledi (sprotni zadetki lupe)."""
        return [z["pogled"] for z in self.zavihki] + list(self.aplikacije) + list(self._skriti())

    def _skriti(self):
        s = getattr(self, "_skriti_pogledi", None)
        if s is None:
            s = self._skriti_pogledi = weakref.WeakSet()
        return s

    def pripravi_skriti_pogled(self, pogled) -> None:
        """Skrit pogled v seji Spleta (sprotni zadetki lupe, core/spletni_zadetki.py) dobi iste zascite kot zavihek
        (EasyList, sledilci, GPC/DNT, nastavitve proti prstnim odtisom) in je med pogledi Spleta (_vsi_pogledi).
        OpenAI pregled 1.0.129 (20. 10. 2026): surov WebView je stran rezultatov nalagal brez filtrov. (Takrat je
        sprostitev Spleta s sistemskim libsoup se koncala omrezni proces; od 1.0.129 ga ne konca nobena pot.)"""
        W = self.WebKit2
        nastavitve = pogled.get_settings()
        scit_pravila.zasebnost_pogleda(W, nastavitve)
        scit_pravila.funkcije_spleta(W, nastavitve)
        for ime in ("enable_hyperlink_auditing", "enable_dns_prefetching"):
            nastavi = getattr(nastavitve, "set_" + ime, None)
            if nastavi is not None:
                try:
                    nastavi(False)
                except Exception:  # noqa: BLE001
                    pass
        if self.config.get("gpc_dnt_enabled", True):
            self._skripta(pogled.get_user_content_manager(), adblock.GPC_AND_DNT_SCRIPT,
                          izloceni=adblock.AUTH_SCRIPT_EXCLUSIONS)
        self._skriti().add(pogled)
        self._uporabi_filter(pogled)

    def pozabi_skriti_pogled(self, pogled) -> None:
        self._skriti().discard(pogled)

    def _uporabi_filter(self, pogled):
        self._filter_za(pogled, pogled.get_uri() or "")

    def _filter_za(self, pogled, naslov: str) -> None:
        """Seznam EasyList na zavihku: vklopljen, razen ce ga je uporabnik izklopil (stopnja po meri) ali stran izvzel
        (»Zascita na tej strani: izklopljena«). Upravitelj vsebine je za vsak zavihek svoj, zato velja le zanj."""
        upravitelj = pogled.get_user_content_manager()
        izjema = zascita.je_izjema(self.config, naslov)
        try:
            upravitelj.remove_filter_by_id(FILTER_ID)
            if self.filter is not None and self.config.get("easylist_enabled", True) and not izjema:
                upravitelj.add_filter(self.filter)
        except Exception:  # noqa: BLE001
            pass
        sledilci = getattr(self, "sledilci", None)
        if sledilci is not None:
            try:
                # »Oglasi in sledilci« (stopnja zascite) in izjema strani veljata tudi za sledilce.
                sledilci.uporabi(pogled, self.config.get("adblock_enabled", True) and not izjema)
            except Exception:  # noqa: BLE001
                pass

    def _skripta(self, upravitelj, koda, cas=None, dovoljeni=None, izloceni=None):
        if not koda:
            return
        upravitelj.add_script(self.WebKit2.UserScript(
            koda, self.WebKit2.UserContentInjectedFrames.ALL_FRAMES,
            cas or self.WebKit2.UserScriptInjectionTime.START, dovoljeni, izloceni))

    def _nov_pogled(self, povezan=None, aplikacija: bool = False, nadzorovan_avtomatizacija: bool = False):
        W = self.WebKit2
        # WebKitGTK 6.0: kontekst (procesi strani, meja pomnilnika) in omrezna seja (podatki, piskotki) sta locena.
        # povezan: okno, ki ga odpre stran (window.open, prijava z Googlom/Microsoftom): WebKit zahteva »related-view«,
        # ki deli proces in sejo z izvorom; upravitelj vsebine in nastavitve sta svoja (preverjeno 14. 10. 2026), zato
        # spodaj dobi iste skripte in nastavitve kot vsak zavihek.
        avto = bool(nadzorovan_avtomatizacija or getattr(self, "avtomatizacija", False))
        dodatno = {"is_controlled_by_automation": True} if (avto and povezan is None) else {}
        pogled = (W.WebView(related_view=povezan, **dodatno) if povezan is not None
                  else W.WebView(web_context=self.kontekst, network_session=self.seja,
                                 website_policies=self._pravila_strani(), **dodatno))
        if avto and hasattr(self, "pasica_avtomatizacija"):
            pogled.pasica = self.pasica_avtomatizacija
        # Padec spletnega procesa (sesutje strani, pomanjkanje pomnilnika): zavihek se nalozi znova, kot v brskalniku.
        pogled.connect("web-process-terminated", self._proces_pomnilnik)   # pred obnovo (ta caka 400 ms)
        os_stabilnost.obnovi_ob_padcu(W, self.GLib, pogled, "safeer-os", "splet", ob_odpovedi=self._proces_koncan)
        upravitelj = pogled.get_user_content_manager()
        registriraj_most(upravitelj, "safeer")
        # Most z zetonom samo v zaprtju glavnega okvirja in samo za strani iz mape vmesnika (ne file:///*: sicer bi
        # zeton dobila vsaka lokalna datoteka, ki jo uporabnik odpre).
        upravitelj.add_script(W.UserScript.new(
            MOST_JS, W.UserContentInjectedFrames.TOP_FRAME,
            W.UserScriptInjectionTime.START, vzorci_mostu(self.koren), None))
        # Sibka referenca (glej drm.prikljuci): sicer zaprt zavihek nikoli ne sprosti svojega WebView.
        ref = weakref.ref(pogled)
        upravitelj.connect("script-message-received::safeer",
                           lambda _u, r: ref() is not None and self._sporocilo(ref(), r))
        odlozisce_varuh.dodaj(W, upravitelj)   # tudi na prijavnih straneh: nicesar ne spreminja, le varuje odlozisce
        # Widevine (Netflix, Disney+ ...): stran se odpre v namescenem brskalniku z Widevine (core/drm.py).
        if getattr(self, "_drm", None) is None:
            self._drm = drm.Preusmeritev()
        # Safeer DRM sele po kliku v vrstici (_drm_ponudi) in ne, ce je stran v nastavitvah zavrnjena.
        drm.prikljuci(W, pogled, self._drm, lambda: str(self.jezik() if callable(self.jezik) else self.jezik or "sl"),
                      vdelaj=self._drm_vdelaj, ponudi=self._drm_ponudi,
                      dovoljeno=lambda url: dovoljenja_strani.odlocitev(self.config, url, ["drm"]))
        izvzemi = adblock.AUTH_SCRIPT_EXCLUSIONS
        # Strani, kjer je uporabnik izklopil zascito: brez skript za oglase (ostanejo varnostne in GPC).
        izvzemi_oglase = izvzemi + zascita.vzorci_izjem(self.config)
        # Stevec Scita v locenem svetu, z relejem za skripte glavnega sveta (iste izjeme kot skripte za oglase).
        namesti_stevec(W, upravitelj, lambda _u, r: self._stevec(r), izvzemi_oglase)
        if self.config.get("gpc_dnt_enabled", True): self._skripta(upravitelj, adblock.GPC_AND_DNT_SCRIPT, izloceni=izvzemi)
        if self.config.get("adblock_enabled", True):
            self._skripta(upravitelj, adblock.YOUTUBE_ADBLOCK_SCRIPT, dovoljeni=["*://*.youtube.com/*", "*://youtube.com/*"], izloceni=izvzemi_oglase)
        self._skripta(upravitelj, adblock.YOUTUBE_KEEP_WATCHING_SCRIPT, dovoljeni=["*://*.youtube.com/*", "*://youtube.com/*"], izloceni=izvzemi)
        if self.config.get("adguard_protection_enabled", True): self._skripta(upravitelj, adblock.ADGUARD_PROTECTION_SCRIPT, izloceni=izvzemi_oglase)
        # Kozmeticna skripta (cist DOM) v locenem svetu: lahko skrije oglase in posilja stevec, stran je ne vidi.
        upravitelj.add_script(W.UserScript.new_for_world(
            adblock.GENERIC_COSMETIC_SCRIPT, W.UserContentInjectedFrames.ALL_FRAMES,
            W.UserScriptInjectionTime.END, adblock.STEVEC_SVET, None, izvzemi_oglase))
        self._skripta(upravitelj, adblock.ANTI_CLICKJACKING_SCRIPT, W.UserScriptInjectionTime.END, izloceni=izvzemi + ["file://*"])
        if not aplikacija:
            # Vdelana aplikacija (klepet) mora v ozadju teci v realnem casu: brez uspavanja zavihka.
            self._skripta(upravitelj, adblock.TAB_THROTTLER_SCRIPT, izloceni=izvzemi)
        self._temno_skripte[pogled] = self._temno_namesti(upravitelj)
        if not aplikacija and getattr(self, "skripte", None) is not None:
            self.skripte.namesti(pogled)          # uporabniske skripte v svojem svetu (core/splet_skripte.py)
        nastavitve = pogled.get_settings()
        if hasattr(nastavitve, "set_enable_developer_extras"):
            nastavitve.set_enable_developer_extras(bool(self.config.get("developer_extras_enabled", False)))
        scit_pravila.zasebnost_pogleda(W, nastavitve)     # proti prstnim odtisom (WebRTC, userAgentData, ping)
        scit_pravila.funkcije_spleta(W, nastavitve)       # navigator.storage (webmaster pregled 20. 10. 2026)
        if getattr(self, "profil", None) is not None and self.profil.polni and self.config.get("splet_gpu_dom", False):
            # GPU proces WebKita za izris DOM (»stable«, privzeto izklopljen v 2.54; izmerjeno 21. 10. 2026): samo polni
            # profil in samo z zastavico - vklop po A/B meritvi (MotionMark, Speedometer, PSS) na testnem PC.
            scit_pravila.nastavi_funkcije(W, nastavitve, (("UseGPUProcessForDOMRendering", True),))
        if aplikacija:
            izklopi_dusenje(W, nastavitve)
        nastavi_kompozitor(W, nastavitve, self._skia())
        nastavitve.set_hardware_acceleration_policy(getattr(self, "_naslednja_politika", None)
                                                    or politika_pospesevanja(W, self.config.get("hardware_acceleration", "on_demand")))
        # Vsaka nastavitev posebej: WebKitGTK 6.0 je nekatere odstranil (npr. html5_database, dns_prefetching).
        # Predpomnilnik strani (bfcache): "Nazaj" brez ponovnega nalaganja. Meritev 13. 10. 2026 (testni PC, 4 strani):
        # nazaj ~0,3-0,4 s namesto ~1,2 s, RAM spletnih procesov +50 MB (~7 %); ob pomanjkanju ga WebKit sprosti sam.
        for ime, vrednost in (("enable_javascript", True), ("enable_javascript_markup", True),
                              ("javascript_can_open_windows_automatically", False), ("enable_html5_local_storage", True),
                              ("enable_html5_database", False),
                              ("enable_dns_prefetching", False), ("enable_hyperlink_auditing", False),
                              ("enable_page_cache", True),
                              ("enable_encrypted_media", True),
                              # Stroga zascita: stran ne izve lokalnega naslova IP prek WebRTC.
                              ("enable_webrtc", not self.config.get("zascita_brez_webrtc", False))):
            nastavi = getattr(nastavitve, "set_" + ime, None)
            if nastavi is not None:
                try:
                    nastavi(vrednost)
                except Exception:  # noqa: BLE001
                    pass
        # Temno pod našo začetno stranjo, belo pod spletom - belo mora biti nastavljeno, preden dokument strani nastane.
        ozadje_strani.prikljuci(self.Gdk, W, pogled, os.path.join(self.koren, "ui"), TEMNO_OZADJE,
                                nasa=splet_spanje.je_notranja)
        # Napaka omrezja ali potrdila: nasa stran v jeziku vmesnika (prej WebKitova v anglescini; kot Safeer Browser).
        # PRED _politika: ta odlocitve obravnava sama (vrne True) in ustavi signal, NetworkErrorHandler pa mora videti
        # metodo vsake glavne navigacije (POST obrazca se nikoli ne ponovi samodejno).
        # Samodejni https s povratkom (lastnik 21. 10. 2026, kot Safari): PRED NetworkErrorHandler, da neuspel poskus
        # https ne pokaze strani napake, ampak odpre prvotni http (core/https_nadgradnja.py).
        from core import https_nadgradnja
        pogled._safeer_https = https_nadgradnja.Pogled(
            pogled, self._https_seja(), W, self.GLib,
            lambda uri, p=pogled: p._safeer_napake._metoda(uri) if getattr(p, "_safeer_napake", None) else None)
        from core.network_errors import NetworkErrorHandler
        pogled._safeer_napake = NetworkErrorHandler(pogled, lambda: str(self.jezik() if callable(self.jezik) else self.jezik or "sl"),
                                                    posrednik=self._lasten_posrednik)
        pogled.connect("decide-policy", self._politika)
        fc = pogled.get_find_controller()
        fc.connect("counted-matches", lambda f, n: pogled is self.trenutni() and self._najdi_stevec(f, n))
        fc.connect("failed-to-find-text", lambda f: pogled is self.trenutni() and self._najdi_stevec(f, 0))
        if not aplikacija:
            # Bliznjice Spleta (Ctrl+W, Ctrl+T ...) veljajo za zavihke; v vdelani aplikaciji jih ima stran sama.
            self._tipke(pogled, lambda e: self.tipka(e))
        self._klik(pogled, lambda gumb, x, y, p: self._miska(p, _Klik(gumb, x, y)))
        pogled.connect("create", lambda p, a: self._novo_okno(p, a))
        pogled.connect("context-menu", self._kontekstni_meni)
        pogled.connect("load-changed", self._nalozen)
        pogled.connect("notify::title", self._naslov_spremenjen)
        pogled.connect("notify::uri", self._uri_spremenjen)
        pogled.connect("permission-request", self._dovoljenje)
        self._uporabi_filter(pogled)
        return pogled

    # ---------------------------------------------------------------- vdelane spletne aplikacije
    def aplikacija(self, naslov: str, ob_naslovu=None, ob_obvestilu=None) -> SpletnaAplikacija:
        """Vdelana spletna aplikacija z isto sejo (prijave), zascito in dovoljenji kot Splet (glej SpletnaAplikacija)."""
        return SpletnaAplikacija(self, naslov, ob_naslovu, ob_obvestilu)

    def _pogled_aplikacije(self, aplikacija, povezan=None):
        pogled = self._nov_pogled(povezan, aplikacija=True)
        self.aplikacije[pogled] = aplikacija
        ref = weakref.ref(aplikacija)
        pogled.connect("notify::title", lambda p, _l: self._naslov_aplikacije(ref(), p))
        pogled.connect("show-notification", lambda p, o: self._obvestilo_aplikacije(ref(), p, o))
        return pogled

    def _pozabi_aplikacijo(self, aplikacija) -> None:
        for p in [p for p, a in self.aplikacije.items() if a is aplikacija]:
            self.aplikacije.pop(p, None)

    @staticmethod
    def _naslov_aplikacije(aplikacija, pogled) -> None:
        if aplikacija is None or aplikacija.unicena or pogled is not aplikacija.pogled or aplikacija.ob_naslovu is None:
            return
        try:
            aplikacija.ob_naslovu(pogled.get_title() or "")
        except Exception as napaka:  # noqa: BLE001 - gostitelj ne sme podreti pogleda
            print("[Splet] naslov aplikacije:", napaka, flush=True)

    @staticmethod
    def _obvestilo_aplikacije(aplikacija, _pogled, obvestilo) -> bool:
        """Spletno obvestilo (Notification API) gre skozi obvestila gostitelja (Safeer OS), ne mimo njih."""
        if aplikacija is None or aplikacija.unicena or aplikacija.ob_obvestilu is None:
            return False
        try:
            aplikacija.ob_obvestilu(obvestilo.get_title() or "", obvestilo.get_body() or "", obvestilo.clicked)
        except Exception as napaka:  # noqa: BLE001
            print("[Splet] obvestilo aplikacije:", napaka, flush=True)
        return True

    def _okno_aplikacije(self, odpiralec, aplikacija, dejanje=None):
        """Pojavno okno vdelane aplikacije (prijava z Googlom, Microsoftom, Apple ...): svoje okno nad aplikacijo s
        povezanim pogledom (opener ostane, prijava vrne rezultat strani), stran ga zapre z window.close()."""
        Gtk = self.Gtk
        nov = self._pogled_aplikacije(aplikacija, povezan=odpiralec)
        _metoda_odpiralca(nov, dejanje)
        okno = Gtk.Window()
        vrh = odpiralec.get_root()
        if isinstance(vrh, Gtk.Window):
            okno.set_transient_for(vrh)
        okno.set_default_size(520, 680)
        okno.set_child(nov)
        aplikacija.pojavna_okna.append(okno)
        nov.connect("notify::title", lambda p, _l: okno.set_title(p.get_title() or ""))

        def pokazi(p):
            try:
                g = p.get_window_properties().get_geometry()
                if g is not None and g.width >= 240 and g.height >= 240:
                    okno.set_default_size(min(g.width, 1200), min(g.height, 900))
            except Exception:  # noqa: BLE001
                pass
            okno.present()
        nov.connect("ready-to-show", pokazi)

        def zapri(*_):
            def zdaj():
                if okno in aplikacija.pojavna_okna:
                    aplikacija.pojavna_okna.remove(okno)
                self.aplikacije.pop(nov, None)
                okno.set_child(None)
                _unici_pogled(nov)
                okno.destroy()
                return False
            self.GLib.idle_add(zdaj)
        nov.connect("close", zapri)
        okno.connect("close-request", lambda *_: (zapri(), True)[1])
        return nov

    def _proces_koncan(self, pogled, _razlog: str = "") -> None:
        """os_stabilnost strani ne nalozi vec znova (ponovno prekoracen pomnilnik, prevec padcev): namesto bele
        strani razlaga z gumbom za ponovno nalaganje."""
        uri = pogled.get_uri() or ""
        if not uri.startswith(("http://", "https://")):
            return
        if pogled in self.aplikacije:
            # Kanal (lastnik, 15. 10. 2026): po padcu se tiho nalozi znova - tudi ko ga os_stabilnost po vec padcih
            # ne bi vec; cez minuto, da proces, ki pada ob zagonu, ne zasede procesorja.
            ref = weakref.ref(pogled)

            def znova():
                p = ref()
                if p is not None and p in self.aplikacije and not getattr(p, "_safeer_zaprt", False):
                    p.reload()
                return False
            self.GLib.timeout_add_seconds(60, znova)
            return
        pogled.load_alternate_html(stran_procesa_koncana(self._t("proces_naslov"), self._t("proces_besedilo"),
                                                         self._t("proces_znova"), uri), uri, None)

    def nov_zavihek(self, naslov: str = "", povezan=None, lokalno: bool = False, nadzorovan_avtomatizacija: bool = False):
        self._st_zavihkov += 1
        # Varcni profil nad mehko mejo procesov: nov zavihek iste registrirane domene deli proces z odprtim (related-view,
        # core/profil_naprave.deli_proces). Deljen proces = »povezan« za spanje: noben od njiju ne zaspi sam.
        deli_z = self._deli_proces_z(naslov) if povezan is None else None
        pogled = self._nov_pogled(povezan if povezan is not None else deli_z, nadzorovan_avtomatizacija=nadzorovan_avtomatizacija)
        vrstica = self.Gtk.Box(orientation=self.Gtk.Orientation.HORIZONTAL, spacing=6)
        vrstica.add_css_class("splet-tab")
        ikona = self.Gtk.Image.new_from_icon_name("web-browser-symbolic")
        ikona.set_pixel_size(16)
        naslov_lbl = self.Gtk.Label(label=naslov_zavihka(naslov, None, self._t("nov"), self.koren))
        naslov_lbl.set_ellipsize(self.Pango.EllipsizeMode.END)
        # Zavihki se ob vecjem stevilu najprej skrcijo (kot v Chromu), sele nato drsijo - prej je imel vsak najmanj
        # 180 px in prvi zavihek je bil pri 7 zavihkih odrezan (testni PC 17. 10. 2026).
        naslov_lbl.set_width_chars(3); naslov_lbl.set_max_width_chars(22)
        naslov_lbl.set_xalign(0); naslov_lbl.set_hexpand(True)
        zapri = self._poimenuj(self._gumb("×", lambda *_: self.zapri_zavihek(pogled), "tab-close"), "zapri")
        zvok = self.Gtk.Button.new_from_icon_name("audio-volume-high-symbolic")
        zvok.set_has_frame(False); zvok.add_css_class("tab-close"); zvok.set_visible(False)
        self._poimenuj(zvok, "utisaj")
        zvok.connect("clicked", lambda *_: (pogled.set_is_muted(not pogled.get_is_muted()), self._osvezi_zvok(pogled)))
        vrstica.append(ikona); vrstica.append(naslov_lbl); vrstica.append(zvok); vrstica.append(zapri)
        # GTK4: ni EventBox; klik na zavihek ujame GestureClick na sami vrstici (gumb × ostane svoj).
        dogodek = vrstica
        self._klik(vrstica, lambda *_: self.izberi(pogled), 1)
        self.skatla_zavihkov.append(vrstica)
        pogled.set_vexpand(True); pogled.set_hexpand(True)
        self.sklad.add_named(pogled, "splet-%d" % self._st_zavihkov)
        zavihek = {"pogled": pogled, "dogodek": dogodek, "vrstica": vrstica, "naslov": naslov_lbl, "ikona": ikona,
                   "zvok": zvok}
        if nadzorovan_avtomatizacija or getattr(self, "avtomatizacija", False):
            if not hasattr(self, "pasica_avtomatizacija") and hasattr(self, "_ustvari_pasico_avtomatizacije"):
                self.pasica_avtomatizacija = self._ustvari_pasico_avtomatizacije()
                if hasattr(self, "gradnik") and hasattr(self.pasica_avtomatizacija, "get_parent") and self.pasica_avtomatizacija.get_parent() is None:
                    if hasattr(self, "vprasanje"):
                        self.gradnik.insert_child_after(self.pasica_avtomatizacija, self.vprasanje)
                    else:
                        self.gradnik.prepend(self.pasica_avtomatizacija)
            pas = getattr(self, "pasica_avtomatizacija", None)
            if pas is not None:
                pogled.pasica = pas
                zavihek["pasica"] = pas
        pogled.connect("notify::favicon", lambda p, _l: self._osvezi_ikono(p))
        pogled.connect("notify::is-playing-audio", lambda p, _l: self._osvezi_zvok(p))
        pogled.connect("notify::is-muted", lambda p, _l: self._osvezi_zvok(p))
        pogled.connect("notify::zoom-level", lambda p, _l: p is self.trenutni() and self._osvezi_povecavo())
        self.zavihki.append(zavihek)
        self.spanje.nov(zavihek, povezan if povezan is not None else deli_z)
        self.izberi(pogled)
        if povezan is None:
            if not (nadzorovan_avtomatizacija or getattr(self, "avtomatizacija", False)) or naslov:
                self.odpri(naslov, pogled, lokalno)      # okno strani nalozi WebKit sam (zahteva iz window.open)
        return pogled

    def _deli_proces_z(self, naslov: str):
        """Pogled odprtega zavihka, s katerim nov zavihek deli spletni proces, ali None (glej profil_naprave.deli_proces)."""
        profil = getattr(self, "profil", None)
        if profil is None or profil.meja_procesov is None or not (naslov or "").startswith(("http://", "https://")):
            return None
        from core import profil_naprave
        gost = (urllib.parse.urlsplit(naslov).hostname or "").lower()
        budni, kandidati = 0, []
        for z in self.zavihki:
            st = z.get("spanje") or {}
            if st.get("spi"):
                continue
            budni += 1
            p = z["pogled"]
            # Zavihek z oddanim obrazcem (POST) ne gosti novega: padec skupnega procesa (zaradi druge strani) bi ga
            # izgubil, ponovno nalaganje pa ne sme poslati obrazca znova (enako pravilo kot splet_spanje: razlog »post«).
            kandidati.append((p, (urllib.parse.urlsplit(p.get_uri() or "").hostname or "").lower(), not st.get("post")))
        return profil_naprave.deli_proces(profil, budni, gost, kandidati, adblock.real_bank_domains())

    def zapri_zavihek(self, pogled):
        z = getattr(self, "_zascita_zagona", None)
        if z is not None:
            z.pozabi(pogled)          # zaprt zavihek, ki je cakal na zascito zagona, se ne nalozi vec
        if len(self.zavihki) == 1:
            self.odpri_domov(); return
        z = next((x for x in self.zavihki if x["pogled"] is pogled), None)
        if z is None: return
        self._zapomni_zaprt(pogled)
        indeks = self.zavihki.index(z); self.zavihki.remove(z)
        self._opusti_vprasanja(z)
        self._drm_konec(z)
        self.skatla_zavihkov.remove(z["dogodek"]); self.sklad.remove(pogled)
        try:
            _unici_pogled(pogled)
        except Exception:  # noqa: BLE001
            pass
        self.izberi(self.zavihki[max(0, indeks - 1)]["pogled"])

    def _zapomni_zaprt(self, pogled) -> None:
        """Naslov zaprtega zavihka za Ctrl+Shift+T (najvec 20)."""
        try:
            naslov = splet_spanje.naslov_pogleda(pogled)      # uspan zavihek nima vec get_uri()
        except Exception:  # noqa: BLE001
            naslov = ""
        if naslov.startswith(("http://", "https://")):
            zaprti = getattr(self, "_zaprti", [])
            zaprti.append(prikazni_naslov(naslov))
            self._zaprti = zaprti[-20:]

    def tipka(self, dogodek) -> bool:
        """Bliznjice brskalnika; vrne True, ce je tipka porabljena."""
        Gdk = self.Gdk
        if self._glas_preklici_ob(Gdk.keyval_name(dogodek.keyval) or ""):
            return True
        stanje = dogodek.state
        dejanje = blizjica(Gdk.keyval_name(dogodek.keyval) or "", bool(stanje & Gdk.ModifierType.CONTROL_MASK),
                           bool(stanje & Gdk.ModifierType.SHIFT_MASK), bool(stanje & Gdk.ModifierType.ALT_MASK))
        return self.izvedi(dejanje) if dejanje else False

    def izvedi(self, dejanje: str) -> bool:
        p = self.trenutni()
        if dejanje == "nov":
            self.nov_zavihek(); self.vnos.grab_focus()
        elif dejanje == "zapri":
            if p is not None:
                self.zapri_zavihek(p)
        elif dejanje == "obnovi-zaprt":
            zaprti = getattr(self, "_zaprti", [])
            if not zaprti:
                return True
            self.nov_zavihek(zaprti.pop())
        elif dejanje in ("naslednji", "prejsnji") or dejanje.startswith("zavihek-"):
            if not self.zavihki:
                return True
            if dejanje == "zavihek-zadnji":
                i = len(self.zavihki) - 1
            elif dejanje.startswith("zavihek-"):
                i = int(dejanje.rsplit("-", 1)[1]) - 1
                if i >= len(self.zavihki):
                    return True
            else:
                tren = next((k for k, z in enumerate(self.zavihki) if z["pogled"] is p), 0)
                i = (tren + (1 if dejanje == "naslednji" else -1)) % len(self.zavihki)
            self.izberi(self.zavihki[i]["pogled"])
        elif dejanje == "naslov":
            self.vnos.grab_focus(); self.vnos.select_region(0, -1)
        elif dejanje == "osvezi" and p is not None:
            p.reload()
        elif dejanje == "osvezi-brez" and p is not None:
            p.reload_bypass_cache()
        elif dejanje == "najdi":
            self._pokazi_najdi()
        elif dejanje == "zaznamek":
            self.dodaj_trenutno()
        elif dejanje in ("zgodovina", "zaznamki"):
            self._seznam(dejanje)
        elif dejanje == "povecaj":
            self._povecava(.1)
        elif dejanje == "pomanjsaj":
            self._povecava(-.1)
        elif dejanje == "povecava-0" and p is not None:
            p.set_zoom_level(1.0); self._osvezi_povecavo()
        elif dejanje in ("najdi-naprej", "najdi-nazaj"):
            if not self.najdi_vrstica.get_search_mode() or not self.najdi_vnos.get_text():
                self._pokazi_najdi()
            elif p is not None:
                fc = p.get_find_controller()
                fc.search_next() if dejanje == "najdi-naprej" else fc.search_previous()
        elif dejanje == "natisni" and p is not None:
            try:
                self.WebKit2.PrintOperation.new(p).run_dialog(self._okno_za_dialog())
            except Exception as napaka:  # noqa: BLE001
                print("[Splet] tiskanje:", napaka, flush=True)
        elif dejanje == "celozaslonsko":
            okno = self._okno_za_dialog()
            if okno is not None:
                okno.unfullscreen() if okno.is_fullscreen() else okno.fullscreen()
        elif dejanje == "izbrisi":
            self._izbrisi_podatke()
        elif dejanje == "utisaj" and p is not None:
            p.set_is_muted(not p.get_is_muted()); self._osvezi_zvok(p)
        elif dejanje == "nazaj" and p is not None:
            p.go_back()
        elif dejanje == "naprej" and p is not None:
            p.go_forward()
        elif dejanje == "domov":
            self.odpri_domov()
        elif dejanje == "inspektor":
            return self._odpri_inspektor()
        else:
            return False
        return True

    def _seznam(self, kaj: str = "zaznamki") -> None:
        """Zaznamki (Ctrl+Shift+O) in zgodovina (Ctrl+H) z iskanjem; klik odpre stran v novem zavihku."""
        from core import zgodovina
        Gtk = self.Gtk
        d, obmocje = self._dialog(self._t(kaj), 720, 560)
        iskanje = Gtk.SearchEntry(); iskanje.set_margin_start(12); iskanje.set_margin_end(12)
        zvezki = Gtk.Notebook(); zvezki.set_vexpand(True)
        seznami = {}
        for kljuc in ("zaznamki", "zgodovina"):
            okvir = Gtk.ScrolledWindow(); okvir.set_vexpand(True)
            sez = Gtk.ListBox(); sez.set_activate_on_single_click(True)
            sez.connect("row-activated", lambda _s, vrstica: (self.nov_zavihek(vrstica.naslov), d.destroy()))
            okvir.set_child(sez); zvezki.append_page(okvir, Gtk.Label(label=self._t(kljuc))); seznami[kljuc] = sez
        def napolni(*_):
            niz = iskanje.get_text()
            viri = {"zaznamki": [{"title": p.get("title", ""), "url": p.get("url", ""), "id": p.get("id", "")}
                                 for p in self.config.get_portals()],
                    "zgodovina": zgodovina.nalozi(os.path.join(self.config.config_dir, "history.json"))}
            for kljuc, sez in seznami.items():
                _ocisti(sez)
                zadetki = [z for z in zgodovina.isci(viri[kljuc], niz) if z.get("url")][:300]
                for z in zadetki:
                    vrstica = Gtk.ListBoxRow(); vrstica.naslov = z["url"]
                    skatla = _robovi(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2), 8)
                    a = Gtk.Label(label=z.get("title") or z["url"], xalign=0); a.set_ellipsize(self.Pango.EllipsizeMode.END)
                    b = Gtk.Label(label=(z.get("time", "") + "  " + z["url"]).strip(), xalign=0)
                    b.set_ellipsize(self.Pango.EllipsizeMode.END)
                    b.add_css_class("dim-label")
                    skatla.append(a); skatla.append(b)
                    vrsta = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
                    skatla.set_hexpand(True); vrsta.append(skatla)
                    # × odstrani zaznamek ali stran iz zgodovine (prej ni bilo mogoce; 14. 10. 2026).
                    proc = Gtk.Button.new_from_icon_name("window-close-symbolic")
                    proc.set_has_frame(False); proc.set_valign(Gtk.Align.CENTER)
                    proc.set_tooltip_text(self._t("odstrani"))
                    proc.connect("clicked", lambda _g, k=kljuc, zz=z: (self._odstrani_iz(k, zz), napolni()))
                    vrsta.append(proc)
                    vrstica.set_child(vrsta); sez.append(vrstica)
                if not zadetki:
                    sez.append(_robovi(Gtk.Label(label=self._t("prazno")), 16))
        iskanje.connect("search-changed", napolni)
        iskanje.set_margin_top(6); iskanje.set_margin_bottom(6)
        obmocje.append(iskanje); obmocje.append(zvezki)
        napolni()
        d.present()
        zvezki.set_current_page(0 if kaj == "zaznamki" else 1)
        iskanje.grab_focus()

    def _odstrani_iz(self, kaj: str, zapis: dict) -> None:
        from core import zgodovina
        if kaj == "zaznamki":
            if zapis.get("id"):
                self.config.delete_portal(zapis["id"])
        else:
            zgodovina.odstrani(os.path.join(self.config.config_dir, "history.json"), zapis.get("url", ""))
        self._osvezi_zvezdico()

    def _dialog(self, naslov: str, sirina: int = 480, visina: int = -1, gumbi=None):
        """GTK4 dialog (Gtk.Dialog je opuscen): okno nad Spletom z obmocjem in vrstico gumbov.

        gumbi: [(napis, odgovor)]; ob kliku se poklice d.odgovor(odgovor) (privzeto zapre okno). Vrne (okno, obmocje)."""
        Gtk = self.Gtk
        d = Gtk.Window(title=naslov, modal=True)
        stars = self._okno_za_dialog()
        if stars is not None:
            try:
                d.set_transient_for(stars)
            except Exception:  # noqa: BLE001
                pass
        d.set_default_size(sirina, visina)
        d.set_destroy_with_parent(True)
        glavna = _robovi(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8), 12)
        obmocje = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        obmocje.set_vexpand(True)
        glavna.append(obmocje)
        vrstica = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        vrstica.set_halign(Gtk.Align.END)
        glavna.append(vrstica)
        d.odgovor = lambda _o: d.destroy()
        for napis, odgovor in (gumbi or [(self._t("zapri"), Gtk.ResponseType.CLOSE)]):
            g = Gtk.Button(label=napis)
            g.connect("clicked", lambda _g, o=odgovor: d.odgovor(o))
            vrstica.append(g)
        d.set_child(glavna)
        k = Gtk.EventControllerKey()
        k.connect("key-pressed", lambda _k, keyval, *_: (keyval == self.Gdk.KEY_Escape and (d.destroy() or True)))
        d.add_controller(k)
        return d, obmocje

    # Privzete mape brskalnikov (od doma; v Flatpaku je HOME isti kot na gostitelju) za izbirnik mape v Flatpaku. Snap:
    # Firefox in Chromium sta na Ubuntu 24.04 privzeto paketa Snap (isti mapi je imel manifest do 18. 10. 2026).
    MAPE_BRSKALNIKOV = (("Firefox", ".mozilla/firefox"), ("Firefox (Snap)", "snap/firefox/common/.mozilla/firefox"),
                        ("Chrome", ".config/google-chrome"), ("Chromium", ".config/chromium"),
                        ("Chromium (Snap)", "snap/chromium/common/chromium"),
                        ("Brave", ".config/BraveSoftware/Brave-Browser"), ("Edge", ".config/microsoft-edge"),
                        ("Vivaldi", ".config/vivaldi"), ("Opera", ".config/opera"))

    def _uvozi(self, *_):
        """Zaznamki in odprti zavihki iz drugih brskalnikov na tem racunalniku (samo branje njihovih datotek)."""
        from core import gostitelj
        if gostitelj.v_peskovniku():
            self._uvozi_prek_portala()
            return
        from core import uvoz_zavihkov
        try:
            from core.bookmarks_importer import auto_import_all_profiles
            zaznamki, viri = auto_import_all_profiles()
            dodanih, _ = self.config.import_bookmarks_items(zaznamki)
        except Exception as napaka:  # noqa: BLE001
            print("[Safeer OS Splet] uvoz zaznamkov:", napaka)
            dodanih, viri = 0, {}
        self._pokazi_uvoz(dodanih, viri, uvoz_zavihkov.odprti_zavihki())

    def _uvozi_prek_portala(self) -> None:
        """Flatpak brskalnika (pregled 18. 10. 2026): brez stalnega dostopa do profilov drugih brskalnikov (tam so tudi
        nesifrirani piskotki Firefoxa). Uporabnik izbere brskalnik, izbirnik (portal) se odpre v njegovi mapi; dostop
        dobimo samo do mape, ki jo uporabnik potrdi, in iz nje beremo samo zaznamke in odprte zavihke."""
        Gtk = self.Gtk
        d, obmocje = self._dialog(self._t("uvozi").rstrip(" …"))
        obmocje.append(Gtk.Label(label=self._t("uvoz_izberi"), xalign=0, wrap=True, max_width_chars=56))
        for ime, mapa in self.MAPE_BRSKALNIKOV:
            gumb = Gtk.Button(label=ime)
            gumb.connect("clicked", lambda _g, i=ime, m=mapa: (d.destroy(), self._izberi_mapo_brskalnika(i, m)))
            obmocje.append(gumb)
        d.present()

    def _izberi_mapo_brskalnika(self, ime: str, mapa: str) -> None:
        try:
            dialog = self.Gtk.FileDialog()
            dialog.set_title(self._t("uvoz_mapa", ime=ime))
            dialog.set_initial_folder(self.Gio.File.new_for_path(os.path.join(os.path.expanduser("~"), mapa)))

            def koncano(dlg, rezultat, *_):
                try:
                    izbrana = dlg.select_folder_finish(rezultat)
                except Exception:  # noqa: BLE001 - preklicano
                    return
                pot = izbrana.get_path() if izbrana is not None else None
                if pot:
                    self._uvozi_iz_mape(pot, ime)
            dialog.select_folder(self._okno_za_dialog(), None, koncano, None)
        except Exception as napaka:  # noqa: BLE001
            print("[Safeer OS Splet] izbira mape brskalnika:", napaka, flush=True)

    def _uvozi_iz_mape(self, pot: str, ime: str) -> None:
        from core import uvoz_zavihkov
        try:
            from core.bookmarks_importer import uvozi_iz_mape
            zaznamki, viri = uvozi_iz_mape(pot)
            dodanih, _ = self.config.import_bookmarks_items(zaznamki)
        except Exception as napaka:  # noqa: BLE001
            print("[Safeer OS Splet] uvoz zaznamkov:", napaka)
            dodanih, viri = 0, {}
        self._pokazi_uvoz(dodanih, viri, uvoz_zavihkov.odprti_zavihki_v_mapi(pot, ime))

    def _pokazi_uvoz(self, dodanih: int, viri, zavihki) -> None:
        Gtk = self.Gtk
        d, obmocje = self._dialog(self._t("uvozi").rstrip(" …"))
        if viri or zavihki:
            obmocje.append(Gtk.Label(label=self._t("uvoz_zaznamki", n=dodanih, od=", ".join(viri) or "-"),
                                     xalign=0, margin_top=12))
        else:
            obmocje.append(_robovi(Gtk.Label(label=self._t("uvoz_brez")), 16))
        for ime, naslovi in zavihki.items():
            gumb = Gtk.Button(label=self._t("uvoz_zavihki", n=len(naslovi), ime=ime))
            gumb.connect("clicked", lambda _g, n=naslovi: ([self.nov_zavihek(x) for x in n], d.destroy()))
            obmocje.append(gumb)
        d.present()
        for z in self.zavihki:          # zacetna stran pokaze nove bliznjice
            if je_domaca_stran(z["pogled"].get_uri() or "", self.koren):
                self._poslji_stanje(z["pogled"], prenesi=False)

    def _mapa_predpomnilnika(self) -> str:
        return os.path.join(self.config.config_dir, "web-data", "cache")

    def _omeji_predpomnilnik(self) -> None:
        """Ob zagonu: predpomnilnik na disku nad mejo (privzeto 500 MB) se pocisti; prijave in shramba strani ostanejo."""
        meja = int(self.config.get("splet_predpomnilnik_meja_mb", 500) or 0)
        if meja <= 0:
            return
        def preveri():
            if velikost_mape_mb(self._mapa_predpomnilnika()) > meja:
                self.GLib.idle_add(lambda: (self._pocisti_predpomnilnik(), False)[1])
        import threading
        threading.Thread(target=preveri, daemon=True, name="splet-predpomnilnik").start()

    def _pocisti_predpomnilnik(self, ob_koncu=None) -> None:
        W = self.WebKit2
        try:
            self.podatki().clear(
                W.WebsiteDataTypes.DISK_CACHE | W.WebsiteDataTypes.MEMORY_CACHE, 0, None,
                (lambda *_: ob_koncu()) if ob_koncu else None, None)
        except Exception as napaka:  # noqa: BLE001
            print("[Safeer OS Splet] predpomnilnik:", napaka)

    def _predpomnilnik(self) -> None:
        """Upravitelj predpomnilnika: velikost, ciscenje predpomnilnika (prijave ostanejo), podatki po straneh, meja."""
        Gtk, W = self.Gtk, self.WebKit2
        upr = self.podatki()
        d, obmocje = self._dialog(self._t("predpomnilnik"), 640, 560)
        napis = Gtk.Label(xalign=0)
        def osvezi_napis():
            napis.set_text(self._t("pp_disk", mb=velikost_mape_mb(self._mapa_predpomnilnika())))
        osvezi_napis()
        pocisti = Gtk.Button(label=self._t("pp_pocisti"))
        pocisti.connect("clicked", lambda *_: self._pocisti_predpomnilnik(lambda: self.GLib.timeout_add(500, lambda: (osvezi_napis(), False)[1])))
        meja_mb = int(self.config.get("splet_predpomnilnik_meja_mb", 500) or 500)
        samodejno = Gtk.CheckButton(label=self._t("pp_meja", mb=meja_mb))
        samodejno.set_active(int(self.config.get("splet_predpomnilnik_meja_mb", 500) or 0) > 0)
        samodejno.connect("toggled", lambda g: self.config.set("splet_predpomnilnik_meja_mb", meja_mb if g.get_active() else 0))
        obmocje.append(napis); obmocje.append(pocisti)
        obmocje.append(samodejno)
        obmocje.append(Gtk.Label(label=self._t("pp_strani"), xalign=0, margin_top=8))
        iskanje = Gtk.SearchEntry(); iskanje.set_placeholder_text(self._t("pp_iskanje"))
        obmocje.append(iskanje)
        okvir = Gtk.ScrolledWindow(); okvir.set_vexpand(True)
        seznam = Gtk.ListBox(); okvir.set_child(seznam); obmocje.append(okvir)
        vrste = W.WebsiteDataTypes.ALL if hasattr(W.WebsiteDataTypes, "ALL") else (
            W.WebsiteDataTypes.COOKIES | W.WebsiteDataTypes.LOCAL_STORAGE | W.WebsiteDataTypes.INDEXEDDB_DATABASES
            | W.WebsiteDataTypes.DISK_CACHE)
        podatki = []
        def izrisi(*_):
            _ocisti(seznam)
            niz = iskanje.get_text().strip().lower()
            for wd in sorted(podatki, key=lambda x: x.get_name() or ""):
                ime = wd.get_name() or ""
                if niz and niz not in ime.lower():
                    continue
                vrstica = _robovi(Gtk.Box(spacing=8), 6)
                oznaka = Gtk.Label(label=ime, xalign=0); oznaka.set_hexpand(True)
                vrstica.append(oznaka)
                gumb = Gtk.Button(label=self._t("pp_odstrani"))
                def odstrani(_g, wd=wd):
                    upr.remove(vrste, [wd], None, lambda *_: (podatki.remove(wd), izrisi(), osvezi_napis()), None)
                gumb.connect("clicked", odstrani)
                vrstica.append(gumb)
                seznam.append(vrstica)
        def prejeto(m, rezultat, *_):
            try:
                podatki[:] = list(m.fetch_finish(rezultat) or [])
            except Exception as napaka:  # noqa: BLE001
                print("[Safeer OS Splet] podatki strani:", napaka)
            izrisi()
        upr.fetch(vrste, None, prejeto, None)
        iskanje.connect("search-changed", izrisi)
        d.present()

    def _miska(self, pogled, dogodek) -> bool:
        """Stranska gumba miske (nazaj/naprej), kot v drugih brskalnikih."""
        if dogodek.button == 8:
            pogled.go_back(); return True
        if dogodek.button == 9:
            pogled.go_forward(); return True
        return False

    def sprosti_zavihke(self) -> None:
        """Zapre vse zavihke (spletni proces se konca in vrne pomnilnik); naslednji odpri() naredi nov zavihek.
        Objekt in kontekst ostaneta - ponovno ustvarjanje celega Spleta bi pustilo staro (casovnik, kontekst)."""
        for z in list(self.zavihki):
            self._opusti_vprasanja(z)
            try:
                self.skatla_zavihkov.remove(z["dogodek"]); self.sklad.remove(z["pogled"])
                # Zaprt Splet mora vrniti pomnilnik (lastnik 21. 10. 2026: 18 procesov po zaprtju): proces koncamo,
                # da ga WebKit ne shrani v predpomnilnik procesov (WebProcessCache, do 5 min).
                os_stabilnost.oznaci_zaprt(z["pogled"])        # obnova po padcu ga ne nalozi znova
                if hasattr(z["pogled"], "terminate_web_process"):
                    z["pogled"].terminate_web_process()
                _unici_pogled(z["pogled"])
            except Exception:  # noqa: BLE001
                pass
        self.zavihki = []
        self.aktivni = None
        self._pokazi_vprasanje()
        # Omreznega procesa tu ne koncamo vec (webmaster pregled pomocnika 1.0.129): WebKit po zaprtju zavihkov hrani
        # spletne procese s povezavo nanj in prvo nalaganje bi odpovedalo (napaka lupe 20. 10. 2026), izgubili bi se
        # piskotki seje (odjava iz banke, poste). V 1.0.129 ga ne konca nobena pot (neodvisni pregled OpenAI: tudi ne
        # zaklep ne varuh mirovanja); z nasim libsoup ne raste, s sistemskim (AppImage) pomnilnik raste do 1.0.130, ko
        # bo tudi AppImage nosil nas libsoup.

    def ob_zaklepu(self, meja_mb: float = 300.0) -> bool:
        """Zaslon zaklenjen: zavihki ostanejo, sprostimo predpomnilnik. Omreznega procesa od 1.0.129 ne koncamo
        (glej spodaj); vrne vedno False (klicatelj safeer_os._ob_zaklepu to zapise v dnevnik)."""
        self.sprazni_predpomnilnik()
        if self.aplikacije or len(self._skriti()):
            return False      # ponovni zagon omreznega procesa bi prekinil povezave vdelanih klepetov / lupe
        # Ponovni pregled OpenAI 1.0.129 (B2, E): ob zaklepu omreznega procesa ne koncamo vec - zavihki ostanejo zivi,
        # konec bi pokvaril prvo nalaganje (WebKitErrorDomain 300, napaka lupe 20. 10. 2026) in izgubil piskotke seje
        # (odjava). Tudi varuh mirovanja (splet_spanje._omrezni) je v 1.0.129 izklopljen (RECIKLIRANJE_OMREZNEGA):
        # s sistemskim libsoup (AppImage) omrezni proces raste do 1.0.130. meja_mb ostane zaradi klicateljev.
        del meja_mb
        return False

    def sprazni_predpomnilnik(self) -> bool:
        """Ob skritju Spleta: spletni procesi izpraznejo pomnilniski predpomnilnik (dekodirane slike, skripte, CSS).
        Zavihki in strani ostanejo - ob ponovnem odprtju so tam, kjer jih je uporabnik pustil; strani se le
        ponovno izrisejo iz predpomnilnika na disku (stresni preizkus 12. 10. 2026: pri pogosti rabi se Splet nikoli
        ni bil 60 s skrit, zato se njegov proces ni nikoli zmanjsal)."""
        try:
            upr = self.podatki()
            upr.clear(self.WebKit2.WebsiteDataTypes.MEMORY_CACHE, 0, None, None, None)
            return True
        except Exception:  # noqa: BLE001 - starejsi WebKit brez tega: ostane sprostitev po minuti
            return False

    def izberi(self, pogled):
        self.aktivni = pogled; self.sklad.set_visible_child(pogled)
        if getattr(self, "_pojavno", None) and self._pojavno[2] is not pogled:
            self._pojavno = None; self.pojavna.set_reveal_child(False)   # vrstica velja za zavihek, kjer je nastala
        if getattr(self, "_drm_ponudba", None) and self._drm_ponudba[0] is not pogled:
            self._drm_ponudba = None; self.pojavna.set_reveal_child(False)
        self._pokazi_vprasanje()
        z = self._zavihek(pogled)
        if z is not None and z.get("drm") is not None:
            self.sklad.set_visible_child(z["drm"].gradnik)
        elif z is not None and z.get("drm_ponudba") and getattr(self, "pojavna", None) is not None:
            self._drm_ponudi(pogled, *z["drm_ponudba"])     # ponudba, ki je nastala v ozadju
        for z in self.zavihki:
            if z["pogled"] is pogled:
                z["vrstica"].add_css_class("splet-tab-aktiven")
            else:
                z["vrstica"].remove_css_class("splet-tab-aktiven")
        z = self._zavihek(pogled)
        if z is not None and getattr(self, "drsnik_zavihkov", None) is not None:
            self.GLib.idle_add(lambda v=z["vrstica"]: self._v_vidno(v) or False)
        if getattr(self, "spanje", None) is not None:
            self.spanje.izbran(pogled)      # uspan zavihek se zbudi, prejsnji postane neaktiven
        self._osvezi_orodja()

    def _v_vidno(self, vrstica) -> None:
        """Izbrani zavihek v vidnem delu drsne vrstice zavihkov."""
        try:
            ok, meje = vrstica.compute_bounds(self.skatla_zavihkov)
            if not ok:
                return
            prilagodi = self.drsnik_zavihkov.get_hadjustment()
            x, sirina = meje.get_x(), meje.get_width()
            if x < prilagodi.get_value():
                prilagodi.set_value(x)
            elif x + sirina > prilagodi.get_value() + prilagodi.get_page_size():
                prilagodi.set_value(x + sirina - prilagodi.get_page_size())
        except Exception:  # noqa: BLE001
            pass

    def trenutni(self):
        return self.aktivni

    def domaci_uri(self) -> str:
        return self.GLib.filename_to_uri(os.path.join(self.koren, "ui", "splet.html"), None)

    def odpri_domov(self):
        if self.trenutni(): self._nalozi_zasciteno(self.trenutni(), self.domaci_uri())

    def _https_seja(self):
        """Gostitelji, kjer https ni uspel - trajno na disku in za cas seje (core/https_nadgradnja.Seja)."""
        seja = getattr(self, "_seja_https", None)
        if seja is None:
            from core import https_nadgradnja
            mapa = getattr(self.config, "config_dir", None)
            seja = self._seja_https = https_nadgradnja.seja_za(mapa)     # ena na mapo v procesu (S4)
        return seja

    @staticmethod
    def _https_pred(pogled, naslov: str) -> str:
        """Naslov od uporabnika (vrstica, zaznamek, povezava od drugod): https poskus ze pred zahtevo, ne sele ob zacetku
        nalaganja - zahteva na http tako sploh ne odide (core/https_nadgradnja.Pogled.pred_nalaganjem)."""
        https = getattr(pogled, "_safeer_https", None)
        return https.pred_nalaganjem(naslov) if https is not None else naslov

    def odpri(self, naslov: str = "", pogled=None, lokalno: bool = False):
        """lokalno=True: tudi datoteka z diska (file://) - samo za naslove od uporabnika (naslovna vrstica, »Odpri z«,
        ukazna vrstica), nikoli iz sporocil strani ali drugih naprav."""
        pogled = pogled or self.trenutni()
        if pogled is None:
            if self.zavihki:
                return False
            if lokalno and lokalni_naslov(naslov):
                self.nov_zavihek(naslov, lokalno=True); return True
            self.nov_zavihek(naslov)        # po sprosti_zavihke(): prvi zavihek na novo
            return True
        if not naslov: self._nalozi_zasciteno(pogled, self.domaci_uri()); return True
        normalen = (lokalni_naslov(naslov) if lokalno else "") or normalize_web_url(naslov)
        if not normalen: return False
        self._nalozi_zasciteno(pogled, VdelaniSplet._https_pred(pogled, normalen)); return True

    def odpri_aplikacijo(self, naslov: str) -> bool:
        """Ploscica spletne aplikacije na zacetni strani Safeer OS (B1, pregled 5. 11. 2026): ce je aplikacija (isti
        izvor) ze odprta v zavihku, preklopi nanj; sicer kot povezava od drugod (odpri_povezavo) - prej je ploscica
        naslov nalozila v trenutni zavihek in prepisala stran, ki jo je imel uporabnik odprto."""
        normalen = normalize_web_url(naslov)
        if not normalen:
            return False
        izvor = _izvor(normalen)
        tren = self.trenutni()
        zavihki = sorted(self.zavihki, key=lambda z: z["pogled"] is not tren)     # najprej trenutni
        for z in zavihki:
            if izvor and _izvor(splet_spanje.naslov_pogleda(z["pogled"])) == izvor:
                if z["pogled"] is not tren:
                    self.izberi(z["pogled"])
                return True
        return self.odpri_povezavo(normalen)

    def odpri_zacetno(self) -> None:
        """Zacetna stran s ploscice ali iz iskanja brez niza: odprte strani ne zamenja."""
        pogled = self.trenutni()
        # Strozje kot _prost: prazen naslov se ni nasa zacetna stran.
        if _prost(self, pogled) and je_domaca_stran(splet_spanje.naslov_pogleda(pogled), self.koren):
            self._nalozi_zasciteno(pogled, self.domaci_uri())
        else:
            self.nov_zavihek()

    def odpri_povezavo(self, naslov: str, lokalno: bool = False) -> bool:
        """Povezava od drugod (sporočilo): strani, ki jo ima uporabnik odprto, ne zamenja. V zavihku z našo začetno
        stranjo se odpre tam, sicer v novem zavihku. lokalno=True (samo Safeer Browser: datoteka iz »Odpri z« ali
        privzetega brskalnika): tudi file:// na obstojeco datoteko."""
        normalen = (lokalni_naslov(naslov) if lokalno else "") or normalize_web_url(naslov)
        if not normalen: return False
        pogled = self.trenutni()
        if _prost(self, pogled):
            self._nalozi_zasciteno(pogled, VdelaniSplet._https_pred(pogled, normalen)); return True
        if lokalno:
            self.nov_zavihek(normalen, lokalno=True); return True
        self.nov_zavihek(normalen); return True

    # ------------------------------------------------------------------ glas v naslovni vrstici (core/glas_vnos.py)
    def _glas_klik(self) -> None:
        r = self._glas.zacni()
        if r == "namescam_drugje":
            self._glas_prenos_drugje()
            return
        if r != "potrebna_namestitev":
            return
        mb = max(1, round(self._glas.velikost_prenosa() / 1e6))
        self._vprasaj(self._t("glas_prenos_naslov"), self._t("glas_prenos_opis", mb=mb),
                      [self._t("preklici"), self._t("glas_prenesi")],
                      lambda i: self._glas_prenesi() if i == 1 else None)

    def _glas_prenos_drugje(self) -> None:
        """Prenos je zacelo namizje: pokazemo, da tece, ne tisina."""
        self.vnos.set_placeholder_text(self._t("glas_namescam"))
        self.GLib.timeout_add_seconds(4, self._glas_vrni_namig)

    def _glas_prenesi(self) -> None:
        if self._glas.namesti() == "namescam_drugje":
            self._glas_prenos_drugje()

    def _glas_preklici_ob(self, tipka: str) -> bool:
        """Esc med poslusanjem ali prepoznavo preklice govor (kot na namizju); nic se ne vpise."""
        glas = getattr(self, "_glas", None)
        if tipka != "Escape" or glas is None or glas.stanje not in ("poslusam", "prepoznavam"):
            return False
        glas.preklici()
        return True

    def _glas_stanje(self, stanje: str) -> bool:
        if self.mikrofon is not None:
            (self.mikrofon.add_css_class if stanje == "poslusam" else self.mikrofon.remove_css_class)("poslusam")
        kljuc = {"poslusam": "glas_poslusam", "prepoznavam": "glas_prepoznavam", "namescam": "glas_namescam"}
        self.vnos.set_placeholder_text(self._t(kljuc.get(stanje, "naslov")))
        if stanje == "poslusam":
            self.vnos.set_text("")
        return False

    def _glas_izid(self, izid: dict) -> bool:
        """Izgovorjeno se vpise v polje in izbere; odpre ga sele uporabnikov Enter (kot na namizju: glas iz okolice ne
        sme sam odpreti naslova). Napaka je vidna v polju."""
        from core import glas_vnos
        if izid.get("izid") == "besedilo":
            self.vnos.set_text(izid["besedilo"])
            self.vnos.grab_focus()
            self.vnos.select_region(0, -1)
            return False
        kljuc = glas_vnos.sporocilo(izid.get("izid", ""))
        if kljuc:
            self.vnos.set_text("")
            self.vnos.set_placeholder_text(self._t(kljuc))
            self.GLib.timeout_add_seconds(4, self._glas_vrni_namig)
        elif not self.vnos.get_text():
            self._osvezi_orodja()           # preklic: poslusanje je polje izpraznilo, naslov strani se vrne
        return False

    def _glas_vrni_namig(self) -> bool:
        """Po 4 s vrne namig polja, razen ce medtem ze tece novo poslusanje (njegov namig ostane)."""
        if not getattr(getattr(self, "_glas", None), "stanje", ""):
            self.vnos.set_placeholder_text(self._t("naslov"))
            if not self.vnos.get_text() and not self.vnos.get_delegate().has_focus():   # fokus ima notranji Gtk.Text
                self._osvezi_orodja()
        return False

    def _vnesi_naslov(self, vnos):
        besedilo = vnos.get_text().strip()
        spanje = getattr(self, "spanje", None)
        if spanje is not None and spanje.odpri_procese(besedilo):
            return                          # »procesi« ali safeer://procesi
        # Naslovna vrstica je tudi iskalno polje (lastnik 21. 10. 2026): »test« ali »vreme ljubljana« gre iskalniku,
        # »safeer.si« ali »localhost:8080« se odpre (core/config.je_spletni_naslov).
        motor = self.config.get("search_engine", "duckduckgo")
        iskalnik = SEARCH_ENGINES.get(motor, SEARCH_ENGINES["duckduckgo"])["url"]
        naslov = lokalni_naslov(besedilo) or naslov_ali_iskanje(besedilo, iskalnik)
        if not naslov:
            return
        self.odpri(naslov, lokalno=True)        # uporabnik je naslov vpisal sam

    def _politika(self, pogled, odlocitev, vrsta):
        W = self.WebKit2
        spanje = getattr(self, "spanje", None)
        if spanje is not None and spanje.politika(pogled, odlocitev, vrsta):
            return True             # safeer://procesi (samo uporabnik in nasa stran) - core/splet_spanje.py
        if vrsta == W.PolicyDecisionType.RESPONSE:
            return self._odziv(pogled, odlocitev)
        if vrsta not in (W.PolicyDecisionType.NAVIGATION_ACTION, W.PolicyDecisionType.NEW_WINDOW_ACTION): return False
        try:
            dejanje = odlocitev.get_navigation_action(); zahteva = dejanje.get_request(); naslov = zahteva.get_uri() or ""
            if naslov.lower().startswith("stremio://"):
                # Stran sama ne doda nicesar: dodatek se doda sele, ko uporabnik v Safeer Playerju pritisne Poveži.
                odlocitev.ignore()
                if self.stremio_dodatek is not None:
                    self.GLib.idle_add(lambda: self.stremio_dodatek(naslov) and False)
                return True
            nov_okno = vrsta == W.PolicyDecisionType.NEW_WINDOW_ACTION
            shema = external_apps.external_scheme(naslov)
            if shema:
                # mailto:, tel:, magnet:, zoommtg:, claude:// po prijavi ...: program na racunalniku, po potrditvi
                # (prej tiho prezrto; 14. 10. 2026).
                odlocitev.ignore()
                try:
                    kretnja = bool(dejanje.is_user_gesture())
                except Exception:  # noqa: BLE001
                    kretnja = dejanje.get_navigation_type() == W.NavigationType.LINK_CLICKED
                self.GLib.idle_add(lambda: self._zunanji_program(naslov, shema, pogled.get_uri() or "", kretnja) and False)
                return True
            # Vdelana aplikacija: navadna povezava v novo okno (target=_blank, srednji ali Ctrl+klik) gre v Splet;
            # okna, ki jih odpre skripta (prijava), ostanejo pri aplikaciji (_novo_okno).
            if (pogled in self.aplikacije and naslov.startswith(("http://", "https://"))
                    and not pojavna_okna.je_prijava(naslov, pogled.get_uri() or "")
                    and dejanje.get_navigation_type() == W.NavigationType.LINK_CLICKED
                    and (nov_okno or dejanje.get_mouse_button() == 2
                         or dejanje.get_modifiers() & int(self.Gdk.ModifierType.CONTROL_MASK))):
                odlocitev.ignore()
                self.GLib.idle_add(lambda: self.odpri_zunaj(naslov) and False)
                return True
            # Srednji klik ali Ctrl+klik na povezavo: nov zavihek (kot v drugih brskalnikih).
            if (dejanje.get_navigation_type() == W.NavigationType.LINK_CLICKED and naslov.startswith(("http://", "https://"))
                    and (dejanje.get_mouse_button() == 2 or dejanje.get_modifiers() & int(self.Gdk.ModifierType.CONTROL_MASK))):
                odlocitev.ignore(); self.nov_zavihek(naslov); return True
            if naslov.startswith(("file://", "about:blank")):
                odlocitev.use(); return True     # about:blank: okno za prijavo se pogosto odpre prazno
            if je_vdelana_vsebina(naslov, pogled.get_uri() or ""):
                # NAVIGATION_ACTION velja tudi za okvirje (iframe): srcdoc, data: in blob: istega izvora (prenos z
                # atributom download, »Shrani« v pdf.js) so del strani. Glavni okvir na data: WebKit zavrne sam.
                odlocitev.use(); return True
            if not naslov.startswith(("http://", "https://")):
                odlocitev.ignore(); return True
            z_izbiro = google_z_izbiro_racuna(naslov)
            if z_izbiro and zahteva.get_http_method() == "GET":
                # »Prijava z Googlom« na drugi strani (Spotify ...): Google pokaze izbiro racuna, ne izbere sam prvega
                # (lastnik, 17. 10. 2026: Spotify je imel na drugem Google racunu).
                odlocitev.ignore()
                self.GLib.idle_add(lambda: pogled.load_uri(z_izbiro) and False)
                return True
            grozi = adblock.is_threat_domain(naslov)      # enkrat na navigacijo (prej dvakrat)
            izjema = zascita.je_izjema(self.config, naslov)
            if not grozi and not izjema and self.config.get("adblock_enabled", True) and adblock.is_ad_domain(naslov):
                self.config.increment_ads_blocked(); odlocitev.ignore(); self._osvezi_scit(); return True
            if grozi:
                self.config.increment_threats_blocked(); odlocitev.ignore(); self._opozorilo("Safeer Shield", naslov); self._osvezi_scit(); return True
            sodba = adblock.fake_bank_verdict(naslov)
            if sodba is not None:
                odlocitev.ignore(); self._opozorilo_bank(pogled, naslov, sodba); return True
            if nov_okno:
                prava = dejanje.get_navigation_type() == W.NavigationType.LINK_CLICKED
                if self.config.get("popup_blokiraj", True) and not pojavna_okna.dovoli(
                        pogled.get_uri() or "", naslov, prava, self.config.get("popup_dovoljeni", []) or []):
                    odlocitev.ignore(); self._pojavno_blokirano(pogled, naslov); return True
                odlocitev.use(); return True     # zavihek naredi signal "create" (_novo_okno)
            # Prazno okno (window.open("") in nato location = ...): prvi pravi naslov gre skozi pravila pojavnih oken
            # z odpiralcem kot izvorom (pregled 14. 10. 2026: tako se je odprl oglas mimo blokade).
            z = self._zavihek(pogled)
            if z is not None and z.get("pojavno_prazno") is not None:
                izvor, prava, odpiralec = z.pop("pojavno_prazno")
                if self.config.get("popup_blokiraj", True) and not pojavna_okna.dovoli(
                        izvor, naslov, prava, self.config.get("popup_dovoljeni", []) or []):
                    odlocitev.ignore()
                    self.GLib.idle_add(lambda: self._pojavno_prazno_blokirano(pogled, odpiralec(), naslov) and False)
                    return True
            # Samo klik na povezavo: decide-policy velja tudi za okvirje, load_uri pa bi z naslovom
            # okvirja (vdelan predvajalnik z utm_) zamenjal ves zavihek; preusmeritev in obrazec (POST) ostaneta.
            if (not izjema and self.config.get("tracking_protection_enabled", True)
                    and dejanje.get_navigation_type() == W.NavigationType.LINK_CLICKED and not dejanje.is_redirect()
                    and zahteva.get_http_method() == "GET"):
                cist = adblock.strip_tracking_parameters(naslov)
                if cist != naslov:
                    odlocitev.ignore()
                    self.GLib.idle_add(lambda: pogled.load_uri(cist) and False)
                    return True
            # Zamenjava pogleda za strojni izris (seznam puscanja) je v _odziv: tam WebKit pove, ali gre za glavni okvir.
            odlocitev.use(); return True
        except Exception:
            odlocitev.ignore(); return True

    def _novo_okno(self, pogled, dejanje):
        """Okno, ki ga odpre stran (target=_blank, window.open): zavihek s povezanim pogledom. Prej je bil zavihek brez
        opener, zato prijava v oknu (Google, Microsoft, Apple, placila) ni mogla vrniti rezultata strani, ki jo je
        odprla (14. 10. 2026). Stran okno zapre z window.close()."""
        # window.open ne gre skozi decide-policy NEW_WINDOW_ACTION (to je le za target=_blank; preizkus 14. 10.: okno na
        # tujo stran se je odprlo), zato ista pravila tudi tu.
        try:
            naslov = dejanje.get_request().get_uri() or ""
            prava = dejanje.get_navigation_type() == self.WebKit2.NavigationType.LINK_CLICKED
        except Exception:  # noqa: BLE001
            naslov, prava = "", False
        if naslov.lower().startswith(("http://", "https://")):
            if adblock.is_threat_domain(naslov):
                self.config.increment_threats_blocked(); self._osvezi_scit(); return None
            if self.config.get("adblock_enabled", True) and adblock.is_ad_domain(naslov):
                self.config.increment_ads_blocked(); self._osvezi_scit(); return None
            if self.config.get("popup_blokiraj", True) and not pojavna_okna.dovoli(
                    pogled.get_uri() or "", naslov, prava, self.config.get("popup_dovoljeni", []) or []):
                self._pojavno_blokirano(pogled, naslov); return None
        aplikacija = self.aplikacije.get(pogled)
        if aplikacija is not None:
            return self._okno_aplikacije(pogled, aplikacija, dejanje)
        nov = self.nov_zavihek(povezan=pogled)
        _metoda_odpiralca(nov, dejanje)
        ref = weakref.ref(nov)
        izvor = weakref.ref(pogled)
        if not naslov.lower().startswith(("http://", "https://")):
            # Prazno okno: pravila pojavnih oken veljajo za prvo pravo stran, ki jo vanj nalozi odpiralec (_politika).
            z = self._zavihek(nov)
            if z is not None:
                z["pojavno_prazno"] = (pogled.get_uri() or "", prava, izvor)

        def zapri(*_):
            # Okno za prijavo se zapre samo: uporabnik se vrne na stran, ki ga je odprla (preizkus 14. 10.: izbran je
            # bil sosednji zavihek). Zapremo izven signala "close": pogleda ne unicujemo v njegovem rokovalniku.
            def zdaj():
                if ref() is not None:
                    self.zapri_zavihek(ref())
                if izvor() is not None and any(z["pogled"] is izvor() for z in self.zavihki):
                    self.izberi(izvor())
                return False
            self.GLib.idle_add(zdaj)
        nov.connect("close", zapri)
        return nov

    def _pojavno_prazno_blokirano(self, pogled, odpiralec, naslov: str) -> None:
        """Prazno okno je hotelo na stran, ki je pravila pojavnih oken ne dovolijo: zavihek zapremo, odpiralec dobi
        vrstico »Blokirano pojavno okno · Odpri · Vedno dovoli« kot pri vsakem drugem."""
        if any(z["pogled"] is pogled for z in self.zavihki) and len(self.zavihki) > 1:
            self.zapri_zavihek(pogled)
        if odpiralec is not None and any(z["pogled"] is odpiralec for z in self.zavihki):
            self.izberi(odpiralec)
            self._pojavno_blokirano(odpiralec, naslov)

    def _ucene_brez_pospesevanja(self) -> list:
        return ucene_brez_pospesevanja(self.config)

    def _skia(self) -> bool:
        """Skia kompozitor samo, ce ga uporabnik izrecno vklopi (splet_skia_kompozitor); privzeto TextureMapper."""
        return bool(self.config.get("splet_skia_kompozitor", False))

    def _zelena_politika(self, naslov: str):
        W = self.WebKit2
        if brez_pospesevanja(naslov, self._ucene_brez_pospesevanja(), self._skia()):
            return W.HardwareAccelerationPolicy.NEVER
        return politika_pospesevanja(W, self.config.get("hardware_acceleration", "on_demand"))

    def _odziv(self, pogled, odlocitev) -> bool:
        """Odgovor strezenika (RESPONSE): samo tu WebKit pove, ali je to glavni okvir. Stran s seznama puscanja dobi
        nov pogled z drugim izrisom - samo glavni okvir in GET (prej je okvir zamenjal ves zavihek, POST je postal GET).
        Zamenjava gre izven rokovalnika (pogleda ne unicujemo med njegovim signalom)."""
        if pogled in self.aplikacije:
            return False      # izris aplikacije je dolocen ob nastanku; pogleda kanala ne menjamo
        try:
            if not odlocitev.is_main_frame_main_resource():
                return False
            zahteva = odlocitev.get_request()
            if (zahteva.get_http_method() or "GET").upper() != "GET":
                return False
            odgovor = odlocitev.get_response()
            naslov = (odgovor.get_uri() if odgovor is not None else "") or zahteva.get_uri() or ""
            if not naslov.startswith(("http://", "https://")) or not self._potrebuje_zamenjavo(pogled, naslov):
                return False
        except Exception:  # noqa: BLE001 - privzeto ravnanje WebKita
            return False
        odlocitev.ignore()
        self.GLib.idle_add(lambda: self._zamenjaj_za_pospesevanje(pogled, naslov) and False)
        return True

    def _potrebuje_zamenjavo(self, pogled, naslov: str) -> bool:
        try:
            return pogled.get_settings().get_hardware_acceleration_policy() != self._zelena_politika(naslov)
        except Exception:  # noqa: BLE001
            return False

    def _zamenjaj_za_pospesevanje(self, pogled, naslov: str) -> bool:
        """Stran potrebuje drugacen strojni izris kot ta zavihek (seznam puscanja): WebKit 2.54 pogleda, ki mu izris
        zamenjamo med zivljenjem, ne izrise vec (crno okno, preverjeno 13. 10. 2026), zato zavihek na istem mestu
        zamenjamo z novim pogledom, ki ima pravi izris ze ob nastanku, in vanj nalozimo stran. True = zamenjano."""
        try:
            zelena = self._zelena_politika(naslov)
            if pogled.get_settings().get_hardware_acceleration_policy() == zelena:
                return False
        except Exception:  # noqa: BLE001
            return False
        return self._zamenjaj_pogled(pogled, naslov, zelena)

    def _zamenjaj_pogled(self, pogled, naslov: str, politika=None) -> bool:
        """Zavihek na istem mestu dobi nov pogled (nove skripte, izris, izjeme zascite) z isto stranjo."""
        star = next((x for x in self.zavihki if x["pogled"] is pogled), None)
        if star is None:
            return False
        indeks = self.zavihki.index(star)
        self._naslednja_politika = politika
        try:
            nov = self.nov_zavihek(naslov)
        finally:
            self._naslednja_politika = None
        z = next((x for x in self.zavihki if x["pogled"] is nov), None)
        if z is not None:
            self.zavihki.remove(z); self.zavihki.insert(indeks, z)
            try:
                prej = self.zavihki[indeks - 1]["dogodek"] if indeks > 0 else None
                self.skatla_zavihkov.reorder_child_after(z["dogodek"], prej)
            except Exception:  # noqa: BLE001
                pass
        if star in self.zavihki:
            self.zavihki.remove(star)
            self._opusti_vprasanja(star)
            try:
                self.skatla_zavihkov.remove(star["dogodek"]); self.sklad.remove(pogled); _unici_pogled(pogled)
            except Exception:  # noqa: BLE001
                pass
        self.izberi(nov)
        return True

    def _varuh_tik(self) -> bool:
        try:
            from core import pomnilnik, splet_varuh
            # 3/4 meje WebKita: pri puscanju DMA-BUF WebKit proces sprazni in spet napolni (meritev: 0,4 -> 2,8 GB v
            # krogih po ~30 s, brez ustavitve), zato varuh ukrepa nizje, ko je to ze zanesljivo puscanje.
            pid = splet_varuh.preglej(pomnilnik.meja_strani_mb() * 3 // 4, os.getpid(), bool(os.environ.get("FLATPAK_ID")),
                                     zgodovina=self.__dict__.setdefault("_varuh_zgodovina", {}))
            if pid is not None:
                self._varuh_ubil = time.monotonic()
                os_stabilnost.zapisi("safeer-os", "spletni proces nad mejo pomnilnika ustavljen (varuh)")
        except Exception as napaka:  # noqa: BLE001 - varuh ne sme podreti Spleta
            print("[Safeer OS Splet] varuh:", napaka)
        return True

    def _proces_pomnilnik(self, pogled, razlog) -> None:
        """Stran je presegla mejo pomnilnika (ustavil jo je WebKit ali nas varuh): njeno domeno si zapomnimo (brez
        strojnega izrisa), da jo os_stabilnost nalozi znova ze brez puscanja."""
        ucene = nauci_po_padcu(self.WebKit2, razlog, pogled.get_uri() or "", self._ucene_brez_pospesevanja(),
                               self._skia(), time.monotonic() - getattr(self, "_varuh_ubil", -1e9))
        if ucene is None:
            return
        try:
            self.config.set("splet_brez_pospesevanja", ucene)
        except Exception:  # noqa: BLE001
            pass
        uri = pogled.get_uri() or ""
        # Namesto ponovnega nalaganja istega pogleda (os_stabilnost) nov zavihek z izrisom brez pospesevanja.
        self.GLib.idle_add(lambda: (self._zamenjaj_za_pospesevanje(pogled, uri), False)[1])

    def _nalozen(self, pogled, dogodek):
        if dogodek == self.WebKit2.LoadEvent.STARTED:
            self._filter_za(pogled, pogled.get_uri() or "")    # izjema zascite velja ze za prvo zahtevo strani
            return
        if dogodek != self.WebKit2.LoadEvent.FINISHED: return
        self._naslov_spremenjen(pogled)
        naslov = pogled.get_uri() or ""
        if je_domaca_stran(naslov, self.koren):
            self._poslji_stanje(pogled)
        elif pogled in self.aplikacije:
            self._preveri_bank_stran(pogled, naslov)   # vdelan kanal ni brskanje: ne gre v zgodovino Spleta
        else:
            self._preveri_bank_stran(pogled, naslov)
            if not getattr(self, "avtomatizacija", False):
                from core import zgodovina
                zgodovina.dodaj(os.path.join(self.config.config_dir, "history.json"), prikazni_naslov(naslov), pogled.get_title() or "")
        self._osvezi_orodja()

    def _poslji_stanje(self, pogled, prenesi=True):
        """Zacetna stran Splet: jezik, iskalnik in bliznjice z ikonami (manjkajoce se prenesejo v ozadju)."""
        from core import ikone_strani
        portali, manjkajo = ikone_strani.z_ikonami(self.config.get_home_portals())
        # Kdor je kdaj imel lastne bliznjice, mu vgrajenih ne vracamo, ko svoje odstrani (nic ni vsiljeno).
        if portali and not self.config.get("splet_brez_privzetih", False): self.config.set("splet_brez_privzetih", True)
        stanje = {"language": self.jezik(), "engine": self.config.get("search_engine", "duckduckgo"), "portals": portali,
                  "hidden": list(self.config.get("splet_skrite_bliznjice", []) or []),
                  "no_defaults": bool(self.config.get("splet_brez_privzetih", False))}
        pogled.evaluate_javascript("window.safeerSpletInit(%s);" % json.dumps(stanje, ensure_ascii=True), -1,
                                   None, None, None, None, None)
        if prenesi and manjkajo and not getattr(self, "_ikone_tecejo", False):
            self._ikone_tecejo = True
            import threading

            def delo():
                for url in manjkajo[:40]:
                    ikona = ikone_strani.ikona_strani(url)
                    if ikona:
                        ikone_strani.shrani(url, ikona)
                self.GLib.idle_add(konec)

            def konec():
                self._ikone_tecejo = False
                for z in list(self.zavihki):
                    if je_domaca_stran(z["pogled"].get_uri() or "", self.koren):
                        self._poslji_stanje(z["pogled"], prenesi=False)
                return False

            threading.Thread(target=delo, name="safeer-ikone", daemon=True).start()

    def _osvezi_ikono(self, pogled) -> None:
        z = self._zavihek(pogled)
        if z is None:
            return
        try:
            tekstura = pogled.get_favicon()
        except Exception:
            tekstura = None
        if tekstura is not None:
            z["ikona"].set_from_paintable(tekstura)
        else:
            z["ikona"].set_from_icon_name("web-browser-symbolic")

    def _naslov_spremenjen(self, pogled, _lastnost=None):
        z = next((x for x in self.zavihki if x.get("pogled") is pogled), None)
        if z and "naslov" in z:
            title = pogled.get_title() if hasattr(pogled, "get_title") else None
            uri = (pogled.get_uri() if hasattr(pogled, "get_uri") else "") or ""
            naslov = naslov_zavihka(uri, title, self._t("nov") if hasattr(self, "_t") else "Nov zavihek",
                                    getattr(self, "koren", ""))
            z["naslov"].set_text(naslov)
            if "vrstica" in z and hasattr(z["vrstica"], "set_tooltip_text"):
                z["vrstica"].set_tooltip_text(naslov)      # cel naslov, ko je zavihek ozek

    def _uri_spremenjen(self, pogled, _lastnost=None):
        self._naslov_spremenjen(pogled)
        z = self._zavihek(pogled)
        if z is not None and z.get("drm") is not None:
            # Uporabnik je sel drugam (Nazaj, nov naslov, Domov): zasciten video se konca, zavihek spet kaze Splet.
            if _gostitelj(pogled.get_uri() or "") != _gostitelj(z["drm"].url):
                self._drm_konec(z)
        if z is not None and z.get("drm_ponudba") and _gostitelj(pogled.get_uri() or "") != _gostitelj(z["drm_ponudba"][0]):
            z.pop("drm_ponudba", None)         # ponudba velja za stran, kjer je nastala
            if getattr(self, "_drm_ponudba", None) and self._drm_ponudba[0] is pogled:
                self._drm_ponudba = None; self.pojavna.set_reveal_child(False)
                self.pojavna_odpri.set_label(self._t("po_odpri"))
        if z is not None and z.get("vprasanja"):
            # Vprasanje velja za stran, ki ga je postavila: na drugi strani se zavrne (brez spomina) in vrstica izgine.
            gost = _gostitelj(pogled.get_uri() or "")
            stara = [v for v in z["vprasanja"] if v[2] != gost]
            if stara:
                z["vprasanja"] = [v for v in z["vprasanja"] if v[2] == gost]
                self._opusti_vprasanja({"vprasanja": stara})
                if pogled is self.trenutni(): self._pokazi_vprasanje()
        if pogled is self.trenutni(): self._osvezi_orodja()

    # ------------------------------------------------------------------ Safeer DRM (Widevine) v zavihku
    def _zavihek(self, pogled):
        return next((x for x in self.zavihki if x["pogled"] is pogled), None)

    def _osvezi_trenutni(self) -> None:
        z = self._zavihek(self.trenutni())
        if z is not None and z.get("drm") is not None:
            z["drm"].ukaz("reload")
        elif self.trenutni():
            self.trenutni().reload()

    def _drm_vdelaj(self, pogled, url: str) -> bool:
        """Stran je zaprosila za Widevine: ista stran v Safeer DRM, vstavljenem v ta zavihek."""
        if getattr(self, "avtomatizacija", False):
            return False
        z = self._zavihek(pogled)
        if z is None or not url.startswith("https://"):
            return False
        if z.get("drm") is not None and _gostitelj(z["drm"].url) == _gostitelj(url):
            return True                           # stran vprasa veckrat zapored
        if not safeer_drm.Gostitelj.na_voljo():
            # Safeer DRM je del paketa (od 1.0.127 nic ne prenasamo); brez njega (namestitev iz izvorne kode) klicatelj
            # stran odpre v namescenem brskalniku z Widevine (_drm_klik).
            return False
        gost = safeer_drm.Gostitelj(self.Gtk, self.Gdk, self.GLib, ob_celozaslonu=self._drm_celozaslonsko,
                                    ob_koncu=lambda z=z: self._drm_konec(z))
        self._tipke(gost.gradnik, lambda e, gost=gost: self.tipka(e) or gost.tipka(e))
        self.sklad.add_named(gost.gradnik, "drm-%d" % id(gost))
        z["drm"] = gost
        if pogled is self.trenutni():
            self.sklad.set_visible_child(gost.gradnik)
        if not gost.zacni(url, storitev=safeer_drm.je_storitev(url)):
            self._drm_konec(z)
            return False
        try:
            pogled.set_is_muted(True)            # stran v Spletu (brez Widevine) naj ne igra zraven
        except Exception:  # noqa: BLE001 - starejsi WebKitGTK
            pass
        return True

    def _drm_ponudi(self, pogled, url: str, sum_: bool = False) -> None:
        """Stran ima (morda) zasciten video: vrstica nad stranjo z gumbom »Predvajaj v Safeer DRM«. Brez klika se nic
        ne prenese in ne zazene (pregled 14. 10. 2026: prej je zastoj videa, napaka zapisa ali oglas v okvirju sam
        prenesel ~120 MB in zagnal Chromium na gostitelju)."""
        if getattr(self, "avtomatizacija", False):
            return
        z = self._zavihek(pogled)
        if z is None or not url.startswith("https://") or z.get("drm") is not None:
            return
        prej = z.get("drm_ponudba")
        if prej and _gostitelj(prej[0]) == _gostitelj(url) and not prej[1]:
            sum_ = False                       # prava zahteva strani ima prednost pred sumom
        z["drm_ponudba"] = (url, sum_)
        if pogled is not self.trenutni():
            return                             # pokaze se, ko uporabnik izbere zavihek (izberi)
        self._pojavno = None
        self._drm_ponudba = (pogled, url)
        self.pojavna_napis.set_text(self._t("drm_sum" if sum_ else "drm_zahteva").format(
            stran=dovoljenja_strani.gostitelj(url) or url))
        self.pojavna_odpri.set_label(self._t("drm_predvajaj"))
        self.pojavna_vedno.set_visible(False)
        self.pojavna.set_reveal_child(True)

    def _drm_klik(self) -> None:
        """Uporabnik je kliknil »Predvajaj v Safeer DRM«: nastavitev strani »zavrni« velja, »vprasaj« vprasa."""
        if getattr(self, "avtomatizacija", False):
            if getattr(self, "_drm_ponudba", None):
                self._drm_ponudba = None
            self.pojavna.set_reveal_child(False)
            return
        if not getattr(self, "_drm_ponudba", None):
            return
        pogled, url = self._drm_ponudba
        self._drm_ponudba = None
        self.pojavna.set_reveal_child(False)
        self.pojavna_odpri.set_label(self._t("po_odpri"))
        z = self._zavihek(pogled)
        if z is None:
            return
        z.pop("drm_ponudba", None)
        zdaj = pogled.get_uri() or ""
        if _gostitelj(zdaj) != _gostitelj(url):
            return                             # zavihek je medtem na drugi strani
        odl = dovoljenja_strani.odlocitev(self.config, zdaj, ["drm"])
        if odl == "zavrni":
            return

        def zazeni():
            if z in self.zavihki and _gostitelj(pogled.get_uri() or "") == _gostitelj(zdaj):
                if not self._drm_vdelaj(pogled, pogled.get_uri() or zdaj):
                    self._drm.odpri(pogled.get_uri() or zdaj)      # rezerva: namesceni brskalnik z Widevine
        if odl == "dovoli":
            zazeni(); return

        def odgovor(i):
            if i in (0, 1):
                dovoljenja_strani.zapomni(self.config, zdaj, ["drm"], "dovoli" if i == 1 else "zavrni")
            if i == 1:
                zazeni()
        self._vprasaj(self._t("dv_zahteva").format(stran=dovoljenja_strani.gostitelj(zdaj), kaj=self._t("dv_drm").lower()),
                      "", [self._t("zavrni"), self._t("dovoli")], odgovor)

    def koncaj_drm(self) -> None:
        """Zaprtje okna (Safeer Browser): konca Safeer DRM v vseh zavihkih. Preizkus 14. 10. na testnem PC: brez tega
        je okno izginilo, proces safeer-drm na gostitelju (flatpak-spawn --watch-bus) pa je ostal in drzal Flatpak."""
        for z in list(self.zavihki):
            try:
                self._drm_konec(z)
            except Exception as e:  # noqa: BLE001 - zaprtje mora uspeti
                print("[Splet] DRM konec:", e, flush=True)

    def _drm_konec(self, z) -> None:
        gost = z.get("drm") if z else None
        if gost is None:
            return
        z["drm"] = None
        self._drm_celozaslonsko(False)
        gost.unici()
        try:
            self.sklad.remove(gost.gradnik)
        except Exception:  # noqa: BLE001
            pass
        try:
            z["pogled"].set_is_muted(False)
        except Exception:  # noqa: BLE001
            pass
        if z["pogled"] is self.trenutni():
            self.sklad.set_visible_child(z["pogled"])

    def _drm_celozaslonsko(self, vklopi: bool) -> None:
        okno = self.gradnik.get_root()
        for g in (self.vrstica_zavihkov, getattr(self, "orodja", None)):
            if g is not None:
                g.set_visible(not vklopi)
        if okno is not None and hasattr(okno, "fullscreen"):
            (okno.fullscreen if vklopi else okno.unfullscreen)()

    def _osvezi_orodja(self):
        pogled = self.trenutni()
        if not pogled: return
        uri = pogled.get_uri() or ""
        domaca = je_domaca_stran(uri, self.koren)
        self.vnos.set_text("" if domaca else prikazni_naslov(uri))   # brez uporabnika:gesla@ (Gemini 1.0.131)
        self.nazaj.set_sensitive(pogled.can_go_back()); self.naprej.set_sensitive(pogled.can_go_forward())
        self.kljucavnica.set_opacity(1.0 if uri.startswith("https://") else 0.0)
        self._osvezi_scit()
        self._osvezi_zvezdico()
        self._osvezi_povecavo()
        if getattr(self, "skripte", None) is not None:
            self.skripte.osvezi_znak(pogled)

    def _sporocilo(self, pogled, rezultat):
        # Sporocila sprejmemo samo od strani iz mape vmesnika (isti koren kot seznam dovoljenih za MOST_JS).
        try:
            if not je_uri_vmesnika(pogled.get_uri() or "", self.koren):
                return
        except (AttributeError, TypeError, ValueError):
            # Brez znanega izvora sporocila ne obdelamo (zaprto ob napaki).
            return
        try:
            vrednost = json.loads(_js_vrednost(rezultat).to_json(0))
            # SafeerSplet.poslji poslje JSON kot niz (JSON.stringify): odpakiramo ga se enkrat.
            if isinstance(vrednost, str):
                vrednost = json.loads(vrednost)
            if not isinstance(vrednost, dict) or not hmac.compare_digest(str(vrednost.get("t") or ""), ZETON_MOSTU):
                return
            # Zeton po preverjanju odstranimo, da ne gre naprej.
            vrednost = dict(vrednost)
            vrednost.pop("t", None)
            sporocilo = razcleni_sporocilo(vrednost)
        except Exception: sporocilo = None
        if not sporocilo:
            return
        # Stevca Scita ta most (glavni svet, vsi okvirji, brez zetona) nikoli ne spreminja - samo _stevec iz locenega
        # sveta z mejami releja (namesti_stevec). Prej je tu ostala veja za increment_ads/increment_threats, ki jo je
        # zapiral le razcleni_sporocilo (koncni neodvisni pregled, 19. 10. 2026).
        # Navigacija in odpiranje dialoga sta zaupni dejanji in veljata le za naso zacetno stran.
        if not je_domaca_stran(pogled.get_uri() or "", self.koren):
            return
        if sporocilo["action"] == "navigate": self.odpri(sporocilo["url"], pogled)
        elif sporocilo["action"] == "open_sidebar": self._dodaj_portal()
        elif sporocilo["action"] == "remove_portal":
            # Lastno bliznjico izbrisemo, vgrajeno si zapomnimo kot odstranjeno (stran je ne pokaze vec).
            self.config.delete_portal(sporocilo["url"])
            for p in list(self.config.get_portals()):
                if kljuc_bliznjice(p.get("url")) == kljuc_bliznjice(sporocilo["url"]): self.config.delete_portal(p.get("id"))
            skrite = [k for k in (self.config.get("splet_skrite_bliznjice", []) or []) if k != kljuc_bliznjice(sporocilo["url"])]
            self.config.set("splet_skrite_bliznjice", skrite + [kljuc_bliznjice(sporocilo["url"])])
        elif sporocilo["action"] == "reset_portals":
            self.config.set("splet_skrite_bliznjice", []); self.config.set("splet_brez_privzetih", False)
            self._poslji_stanje(pogled, prenesi=False)

    def _stevec(self, rezultat):
        """Stevec scita iz locenega sveta (kozmeticna skripta, rele za skripte glavnega sveta). Samo increment; stevilo
        omejeno."""
        try:
            s = adblock.preveri_stevec(json.loads(_js_vrednost(rezultat).to_json(0)))
        except Exception:
            s = None
        if not s:
            return
        if s["action"] == "increment_ads":
            self.config.increment_ads_blocked(s["count"])
        else:
            self.config.increment_threats_blocked(s["count"])
        self._osvezi_scit()

    def _dodaj_portal(self, *_):
        Gtk = self.Gtk
        R = Gtk.ResponseType
        d, obmocje = self._dialog(self._t("dodaj"), gumbi=[(self._t("preklici"), R.CANCEL), (self._t("shrani"), R.OK)])
        mreza = _robovi(Gtk.Grid(column_spacing=10, row_spacing=8), 4)
        ime, url = Gtk.Entry(), Gtk.Entry(); url.set_text("https://"); url.set_hexpand(True)
        mreza.attach(Gtk.Label(label=self._t("ime"), xalign=0), 0, 0, 1, 1); mreza.attach(ime, 1, 0, 1, 1)
        mreza.attach(Gtk.Label(label=self._t("url"), xalign=0), 0, 1, 1, 1); mreza.attach(url, 1, 1, 1, 1)
        obmocje.append(mreza)

        def odgovor(o):
            if o == R.OK:
                naslov = normalize_web_url(url.get_text())
                if naslov:
                    self.config.add_portal(ime.get_text().strip() or urllib.parse.urlparse(naslov).hostname, naslov)
                    # Znova dodana bliznjica ni vec med odstranjenimi.
                    self.config.set("splet_skrite_bliznjice", [k for k in (self.config.get("splet_skrite_bliznjice", []) or [])
                                                               if k != kljuc_bliznjice(naslov)])
            d.destroy()
            p = self.trenutni()
            if p and je_domaca_stran(p.get_uri() or "", self.koren): p.reload()
        d.odgovor = odgovor
        d.present()

    def _zaznamek_za(self, uri: str):
        return next((p for p in self.config.get_portals() if p.get("url") == uri), None) if uri else None

    def dodaj_trenutno(self):
        """Zvezdica: doda zaznamek, ce ga stran se nima, sicer ga odstrani (kot Firefox; prej se je dodal vsakic znova)."""
        p = self.trenutni(); uri = p.get_uri() if p else ""
        if not uri or je_domaca_stran(uri, self.koren): return
        cist_uri = prikazni_naslov(uri)
        obstojeci = self._zaznamek_za(cist_uri)
        if obstojeci is not None and obstojeci.get("id"):
            self.config.delete_portal(obstojeci["id"])
        else:
            self.config.add_portal(p.get_title() or urllib.parse.urlparse(cist_uri).hostname or cist_uri, cist_uri)
        self._osvezi_zvezdico()

    def _osvezi_zvezdico(self):
        p = self.trenutni(); uri = p.get_uri() if p else ""
        ima = self._zaznamek_za(uri) is not None
        ikona = "starred-symbolic" if ima else "non-starred-symbolic"
        if self._ima_ikono(ikona):
            self.zvezdica.set_icon_name(ikona)
        else:
            self.zvezdica.set_label("★" if ima else "☆")
        self._poimenuj(self.zvezdica, "zaznamek_odstrani" if ima else "dodaj")

    def osvezi_povezavo(self):
        if self.stanje_povezave is None:   # samostojni Safeer Browser (safeer_brskalnik.py): brez oznake Linka
            self.povezava.set_visible(False)
            return False
        try: ok = (self.stanje_povezave() or {}).get("stanje") == "povezan"
        except Exception: ok = False
        self.povezava.set_text(("● " if ok else "○ ") + self._t("povezan" if ok else "nepovezan"))
        return True

    def _osvezi_dns_stanje(self) -> bool:
        """Na nekaj sekund: ali so imena nazadnje sla nesifrirano (DoH ni odgovoril). Ob spremembi osvezi scit."""
        if getattr(self, "_koncan", False):
            return False
        try:
            from core.doh_proxy import dns_nesifriran
            zdaj = (bool(self.config.get("doh_enabled", True)) and self.config.get("doh_provider", "scit") != "disabled"
                    and self.config.get("secure_proxy_mode", "disabled") != "custom" and dns_nesifriran())
        except Exception:  # noqa: BLE001
            zdaj = False
        if zdaj != self._dns_nesifriran:
            self._dns_nesifriran = zdaj
            self._osvezi_scit()
        return True

    def _osvezi_scit(self):
        """Scit v orodni vrstici: izklopljena zascita na tej strani je vidna (kot Firefox), prav tako - mirno, z
        ikono srednje zascite in namigom - da DNS trenutno ni sifriran."""
        p = self.trenutni()
        izjema = p is not None and zascita.je_izjema(self.config, p.get_uri() or "")
        nesifriran = bool(getattr(self, "_dns_nesifriran", False))
        ikona = "security-low-symbolic" if izjema else ("security-medium-symbolic" if nesifriran else "security-high-symbolic")
        try:
            if self._ima_ikono(ikona):
                self.scit.set_icon_name(ikona)
            self.scit.set_tooltip_text(self._t("zas_dns_nesifrirano") if nesifriran else self._t("scit"))
        except Exception:  # noqa: BLE001
            pass

    def _pokazi_scit(self):
        """Klik na scit: zascita na tej strani (vklop/izklop), stevec blokiranega, nastavitve zascite."""
        Gtk = self.Gtk
        p = self.trenutni()
        uri = p.get_uri() if p is not None else ""
        gost = zascita.gostitelj(uri) if (uri or "").startswith(("http://", "https://")) else ""
        pop = Gtk.Popover()
        pop.set_parent(self.scit)
        skatla = _robovi(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10), 12)
        skatla.set_size_request(320, -1)
        if gost:
            vrsta = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            napis = Gtk.Label(label=self._t("zas_na_strani").format(stran=gost), xalign=0, hexpand=True, wrap=True)
            stikalo = Gtk.Switch(active=not zascita.je_izjema(self.config, uri), valign=Gtk.Align.CENTER)
            vrsta.append(napis); vrsta.append(stikalo)
            skatla.append(vrsta)
            stanje = Gtk.Label(xalign=0); stanje.add_css_class("dim-label")
            stanje.set_text(self._t("zas_vklopljena") if stikalo.get_active() else self._t("zas_izklopljena"))
            skatla.append(stanje)

            def ob_stikalu(s, _l):
                if s.get_active() == (not zascita.je_izjema(self.config, uri)):
                    return
                vklop = zascita.preklopi_izjemo(self.config, uri)
                stanje.set_text(self._t("zas_vklopljena") if vklop else self._t("zas_izklopljena"))
                pop.popdown()
                self._zamenjaj_pogled(p, uri)       # skripte in seznam strani na novo, brez/z zascito
                self._osvezi_scit()
            stikalo.connect("notify::active", ob_stikalu)
        skatla.append(Gtk.Label(label=self._t("zas_blokirano").format(
            n=int(self.config.get("total_ads_blocked", 0) or 0) + int(self.config.get("total_threats_blocked", 0) or 0)),
            xalign=0))
        if getattr(self, "_dns_nesifriran", False):
            dns = Gtk.Label(label=self._t("zas_dns_nesifrirano"), xalign=0, wrap=True)
            dns.add_css_class("dim-label")
            dns.set_max_width_chars(40)
            skatla.append(dns)
        g = Gtk.Button(label=self._t("zas_nastavitve"))
        g.connect("clicked", lambda *_: (pop.popdown(), self._nastavitve()))
        skatla.append(g)
        opis = Gtk.Label(label=self._t("zas_ni_podatkov"), xalign=0, wrap=True); opis.add_css_class("dim-label")
        opis.set_max_width_chars(40)
        skatla.append(opis)
        pop.set_child(skatla)
        pop.connect("closed", lambda *_: self.GLib.idle_add(lambda: pop.unparent() or False))
        pop.popup()

    def _preveri_bank_stran(self, pogled, uri):
        if not uri.startswith(("http://", "https://")) or adblock.is_real_bank_host(uri): return
        skripta = adblock.bank_guard_page_script()
        if not skripta: return
        pogled.evaluate_javascript(skripta, -1, "safeer-bankguard", None, None, self._bank_signali, (pogled, uri))

    def _bank_signali(self, pogled, rezultat, podatki):
        pogled0, uri = podatki
        try: signali = json.loads(_js_vrednost(pogled.evaluate_javascript_finish(rezultat)).to_json(0) or "null")
        except Exception: return
        if pogled0.get_uri() != uri: return
        sodba = adblock.fake_bank_page_verdict(uri, signali)
        if sodba is not None: self._opozorilo_bank(pogled0, uri, sodba, True)

    def _vprasaj(self, naslov: str, opis: str, gumbi, ob_odgovoru=None, pogled=None) -> None:
        """GTK4 Gtk.AlertDialog (asinhrono; GTK3 MessageDialog.run je odstranjen). ob_odgovoru(indeks gumba ali -1)."""
        d = self.Gtk.AlertDialog()
        d.set_message(naslov)
        if opis:
            d.set_detail(opis)
        d.set_buttons(list(gumbi))
        # Ne modalno: modalen dialog zaklene vnos v okno Splet (tudi ✕ in Esc na plosci Splet) - lastnik, 15. 10. 2026.
        # Dialog ostane nad Spletom (transient), ob zaprtju Spleta ga zapre zapri_dialoge().
        d.set_modal(False)
        d.set_cancel_button(0)
        preklic = self.Gio.Cancellable()
        dialogi = getattr(self, "_dialogi", None)
        if dialogi is not None:
            dialogi.append(preklic)

        def koncano(dialog, rezultat, *_):
            if dialogi is not None and preklic in dialogi:
                dialogi.remove(preklic)
            try:
                i = dialog.choose_finish(rezultat)
            except Exception:  # noqa: BLE001 - zaprto brez izbire (tudi preklic ob zaprtju Spleta)
                i = -1
            if ob_odgovoru is not None:
                ob_odgovoru(i)
        d.choose(self._okno_za_dialog(pogled), preklic, koncano, None)

    #: Pavza vseh predvajalnikov na strani (video, zvok): ob zaprtju okna Splet glasba ne sme teci naprej (lastnik 17. 11. 2026).
    JS_USTAVI_PREDVAJANJE = "document.querySelectorAll('video,audio').forEach(function(m){try{m.pause();}catch(e){}});"

    def ustavi_predvajanje(self) -> int:
        """Takoj ustavi predvajanje v vseh zavihkih (pavza, stran ostane nalozena: ponovno odprtje je takojsnje).
        Vrne stevilo zavihkov, ki jim je bila pavza poslana."""
        poslano = 0
        for z in list(self.zavihki):
            try:
                z["pogled"].evaluate_javascript(self.JS_USTAVI_PREDVAJANJE, -1, None, None, None, None, None)
                poslano += 1
            except Exception:  # noqa: BLE001, S110 - zavihek v zapiranju ne sme prekiniti zaprtja okna
                pass
        return poslano

    def zapri_dialoge(self) -> None:
        """Zaprtje Spleta (✕, Esc, »Odpri v brskalniku«) zapre tudi njegove odprte dialoge - brez tega bi dialog ostal
        sam na namizju nad skritim Spletom. Odgovor je -1 (kot zaprtje dialoga brez izbire)."""
        for preklic in list(getattr(self, "_dialogi", None) or []):
            try:
                preklic.cancel()
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------ vprasanja strani v vrstici
    def _vprasaj_v_vrstici(self, pogled, besedilo: str, ob_odgovoru) -> bool:
        """Vprasanje strani v vrstici nad stranjo (zavihek pogleda). False: pogled ni zavihek tega Spleta (vdelana
        aplikacija v svojem oknu) - takrat dialog. ob_odgovoru(0 zavrni, 1 dovoli, -1 opusceno brez odlocitve)."""
        z = self._zavihek(pogled)
        if z is None or getattr(self, "vprasanje", None) is None:
            return False
        z.setdefault("vprasanja", []).append((besedilo, ob_odgovoru, _gostitelj(pogled.get_uri() or "")))
        if pogled is self.trenutni():
            self._pokazi_vprasanje()
        return True

    def _pokazi_vprasanje(self) -> None:
        if getattr(self, "vprasanje", None) is None:
            return
        p = self.trenutni()
        z = self._zavihek(p) if p is not None else None
        cakajo = z.get("vprasanja") if z is not None else None
        if cakajo:
            self.vprasanje_napis.set_text(cakajo[0][0])
            self.vprasanje_napis.set_tooltip_text(cakajo[0][0])
        self.vprasanje.set_reveal_child(bool(cakajo))

    def _vprasanje_odgovor(self, i: int) -> None:
        p = self.trenutni()
        z = self._zavihek(p) if p is not None else None
        if z is None or not z.get("vprasanja"):
            self._pokazi_vprasanje()
            return
        _besedilo, ob_odgovoru, _gost = z["vprasanja"].pop(0)
        self._pokazi_vprasanje()
        try:
            ob_odgovoru(i)
        except Exception as e:  # noqa: BLE001 - napaka odgovora ne sme pustiti vrstice
            print("[Splet] vprasanje:", e, flush=True)

    @staticmethod
    def _opusti_vprasanja(z) -> None:
        """Zaprt zavihek ali druga stran: odprta vprasanja se zavrnejo brez spomina (WebKit zahteva ne visi)."""
        for _besedilo, ob_odgovoru, _gost in z.pop("vprasanja", None) or []:
            try:
                ob_odgovoru(-1)
            except Exception as e:  # noqa: BLE001
                print("[Splet] vprasanje:", e, flush=True)

    def _opozorilo_bank(self, pogled, uri, sodba, nalozen=False):
        gumbi = [self._t("nazaj")] + ([sodba.official_domain] if sodba.official_domain else [])

        def odgovor(i):
            if i == 1 and sodba.official_domain: pogled.load_uri("https://" + sodba.official_domain + "/")
            elif nalozen: pogled.go_back() if pogled.can_go_back() else pogled.load_uri(self.domaci_uri())
        self._vprasaj("Safeer Shield · BankGuard", adblock.fake_bank_warning_text(sodba, self.jezik()), gumbi, odgovor)

    def _opozorilo(self, naslov, opis):
        self._vprasaj(naslov, opis, [self._t("zapri")])

    def _pravila_strani(self):
        """Samodejno predvajanje (nastavitve spletnih mest): WebKit ga sprejme le ob nastanku pogleda."""
        W = self.WebKit2
        try:
            nacin = {"dovoli": W.AutoplayPolicy.ALLOW, "brez_zvoka": W.AutoplayPolicy.ALLOW_WITHOUT_SOUND,
                     "blokiraj": W.AutoplayPolicy.DENY}[dovoljenja_strani.samodejno_predvajanje(self.config)]
            return W.WebsitePolicies(autoplay=nacin)
        except Exception:  # noqa: BLE001
            return None

    def _dovoljenje(self, pogled, zahteva):
        """Dovoljenja po straneh (core/dovoljenja_strani.py): zapomnjena odlocitev ali privzeto za vrsto, sicer vprasanje,
        ki se zapomni (kot Firefox). Prej ena nastavitev za vse strani in brez spomina."""
        uri = pogled.get_uri() or ""
        vrste = dovoljenja_strani.vrste_zahteve(zahteva, self.WebKit2)
        odl = dovoljenja_strani.odlocitev(self.config, uri, vrste)
        if odl == "dovoli":
            zahteva.allow(); return True
        if odl == "zavrni":
            zahteva.deny(); return True
        kaj = ", ".join(self._t("dv_" + v).lower() for v in vrste) or self._t("dovoljenje")
        stran = dovoljenja_strani.gostitelj(uri) or self._t("dovoljenje")

        def odgovor(i):
            if i == 1:
                zahteva.allow()
            else:
                zahteva.deny()
            if i in (0, 1):
                dovoljenja_strani.zapomni(self.config, uri, vrste, "dovoli" if i == 1 else "zavrni")
        # Zahteva ostane odprta, dokler uporabnik ne odgovori (WebKit to dovoli, ce signal vrne True). V zavihku:
        # vrstica nad stranjo (ne modalno okno, ki je zaklenilo ✕ Spleta); vdelana aplikacija v svojem oknu: dialog.
        besedilo = self._t("dv_zahteva").format(stran=stran, kaj=kaj)
        if not self._vprasaj_v_vrstici(pogled, besedilo, odgovor):
            self._vprasaj(besedilo, "", [self._t("zavrni"), self._t("dovoli")], odgovor, pogled=pogled)
        return True

    OBDOBJA = (("ura", 3600), ("dan", 86400), ("teden", 7 * 86400), ("vse", 0))
    VRSTE_BRISANJA = ("zgodovina", "piskotki", "predpomnilnik", "prenosi", "dovoljenja")

    def izbrisi(self, vrste, sekund: int = 0, ob_koncu=None) -> None:
        """Izbrise izbrane podatke brskanja za zadnjih `sekund` (0 = vse). Piskotki in predpomnilnik: WebKit asinhrono."""
        import datetime
        from core import zgodovina
        vrste = set(vrste)
        if "zgodovina" in vrste:
            od = datetime.datetime.now() - datetime.timedelta(seconds=sekund) if sekund else None
            zgodovina.pocisti(os.path.join(self.config.config_dir, "history.json"), od)
        if vrste & {"zgodovina", "piskotki"}:
            # Gostitelji brez https (core/https_nadgradnja) so sled obiskanih strani, kot HSTS - izbrisejo se z njimi.
            from core import https_nadgradnja
            https_nadgradnja.seja_za(self.config.config_dir).pocisti()     # skupna vsem Spletom procesa (S4)
        if "prenosi" in vrste:
            self.prenosi[:] = [z for z in self.prenosi if z.get("stanje") == "tece"]
            self._osvezi_prenose()
        if "dovoljenja" in vrste:
            for k in ("dovoljenja_strani", "popup_dovoljeni", "external_app_permissions"):
                self.config.set(k, {} if k != "popup_dovoljeni" else [])
        W = self.WebKit2
        tipi = 0
        if "piskotki" in vrste:
            for ime in ("COOKIES", "LOCAL_STORAGE", "SESSION_STORAGE", "INDEXEDDB_DATABASES", "OFFLINE_APPLICATION_CACHE",
                        "SERVICE_WORKER_REGISTRATIONS", "DOM_CACHE", "HSTS_CACHE", "ITP"):
                tipi |= int(getattr(W.WebsiteDataTypes, ime, 0) or 0)
        if "predpomnilnik" in vrste:
            for ime in ("DISK_CACHE", "MEMORY_CACHE"):
                tipi |= int(getattr(W.WebsiteDataTypes, ime, 0) or 0)
        if not tipi:
            ob_koncu and ob_koncu()
            return
        zasciteni = set()
        try:
            zasciteni = {str(d).lower() for d in (self.zasciteni_podatki() or ()) if d}
        except Exception as napaka:  # noqa: BLE001
            print("[Splet] zasciteni podatki:", napaka, flush=True)
        if zasciteni and not sekund:
            # Vse ali »ob izhodu«: podatki dodanih kanalov Sporocil ostanejo (izbrise jih samo »Izbrisi podatke kanala«).
            self.izbrisi_strani(tipi, lambda ime: ime not in zasciteni, ob_koncu)
            return
        try:
            upravitelj = self.seja.get_website_data_manager()
            upravitelj.clear(W.WebsiteDataTypes(tipi), sekund * 1_000_000, None,
                             lambda m, r, *_: (m.clear_finish(r), ob_koncu and ob_koncu()), None)
        except Exception as napaka:  # noqa: BLE001
            print("[Splet] brisanje podatkov:", napaka, flush=True)
            ob_koncu and ob_koncu()

    #: Vrste podatkov strani, ki jih ima kanal (prijava, sporocila v IndexedDB, predpomnilnik).
    PODATKI_STRANI = ("COOKIES", "LOCAL_STORAGE", "SESSION_STORAGE", "INDEXEDDB_DATABASES", "OFFLINE_APPLICATION_CACHE",
                      "SERVICE_WORKER_REGISTRATIONS", "DOM_CACHE", "HSTS_CACHE", "ITP", "DISK_CACHE", "MEMORY_CACHE")

    def izbrisi_strani(self, tipi, izberi, ob_koncu=None) -> None:
        """Izbrise podatke strani, katerih ime (registrirana domena, kot jo vodi WebKit) izbere izberi(ime). tipi=0:
        vse vrste PODATKI_STRANI. Za »Izbrisi podatke kanala« in brisanje Spleta brez kanalov Sporocil."""
        W = self.WebKit2
        if not tipi:
            for ime in self.PODATKI_STRANI:
                tipi |= int(getattr(W.WebsiteDataTypes, ime, 0) or 0)
        upravitelj = self.seja.get_website_data_manager()
        vrste = W.WebsiteDataTypes(tipi)

        def odstranjeno(m, r, *_):
            try:
                m.remove_finish(r)
            except Exception as napaka:  # noqa: BLE001
                print("[Splet] brisanje strani:", napaka, flush=True)
            ob_koncu and ob_koncu()

        def prebrano(m, r, *_):
            try:
                zapisi = [z for z in m.fetch_finish(r) if izberi(str(z.get_name() or "").lower())]
            except Exception as napaka:  # noqa: BLE001
                print("[Splet] branje podatkov strani:", napaka, flush=True)
                zapisi = []
            if not zapisi:
                ob_koncu and ob_koncu()
                return
            m.remove(vrste, zapisi, None, odstranjeno, None)
        try:
            upravitelj.fetch(vrste, None, prebrano, None)
        except Exception as napaka:  # noqa: BLE001
            print("[Splet] brisanje strani:", napaka, flush=True)
            ob_koncu and ob_koncu()

    def pocisti_ob_izhodu(self, ob_koncu=None) -> None:
        """Brisanje ob izhodu (kot Firefox): brskalnik ob zaprtju okna, Splet ob koncu Safeer OS."""
        vrste = [v for v in (self.config.get("brisi_ob_izhodu", []) or []) if v in self.VRSTE_BRISANJA]
        if vrste:
            self.izbrisi(vrste, 0, ob_koncu)
        elif ob_koncu:
            ob_koncu()

    def _izbrisi_podatke(self, *_):
        Gtk = self.Gtk
        R = Gtk.ResponseType
        d, obmocje = self._dialog(self._t("bp_naslov"), 520, -1,
                                  gumbi=[(self._t("preklici"), R.CANCEL), (self._t("bp_izbrisi"), R.OK)])
        vsebina = _robovi(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8), 6)
        vrsta = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        vrsta.append(Gtk.Label(label=self._t("bp_obdobje"), xalign=0, hexpand=True))
        obdobje = Gtk.ComboBoxText()
        for k, _s in self.OBDOBJA:
            obdobje.append(k, self._t("bp_" + k))
        obdobje.set_active_id(str(self.config.get("brisi_obdobje", "ura")) if self.config.get("brisi_obdobje", "ura") in
                              [k for k, _ in self.OBDOBJA] else "ura")
        vrsta.append(obdobje); vsebina.append(vrsta)
        izbrane = set(self.config.get("brisi_vrste", ["zgodovina", "predpomnilnik"]) or [])
        stikala = {}
        for v in self.VRSTE_BRISANJA:
            c = Gtk.CheckButton(label=self._t("bp_" + v)); c.set_active(v in izbrane)
            stikala[v] = c; vsebina.append(c)
        ob_izhodu = Gtk.CheckButton(label=self._t("bp_ob_izhodu"))
        ob_izhodu.set_active(bool(self.config.get("brisi_ob_izhodu", [])))
        ob_izhodu.set_margin_top(8)
        vsebina.append(ob_izhodu)
        # Kanali Sporocil (zasciteni_podatki): pri »Vse« in ob izhodu ostanejo; casovno obdobje WebKit brise brez izbire
        # strani (WebsiteDataManager.clear), zato vmesnik posteno pove, da se izbrisejo tudi kanali (pregled 15. 10. 2026).
        opomba = Gtk.Label(xalign=0, wrap=True)
        opomba.set_max_width_chars(60)
        opomba.add_css_class("dim-label")
        vsebina.append(opomba)

        def uskladi_opombo(*_):
            try:
                kanali = bool(self.zasciteni_podatki())
            except Exception:  # noqa: BLE001
                kanali = False
            podatki_strani = stikala["piskotki"].get_active() or stikala["predpomnilnik"].get_active()
            opomba.set_visible(kanali and podatki_strani)
            opomba.set_text(self._t("bp_kanali_ostanejo" if (obdobje.get_active_id() or "ura") == "vse" else "bp_kanali_obdobje"))
        obdobje.connect("changed", uskladi_opombo)
        for c in stikala.values():
            c.connect("toggled", uskladi_opombo)
        uskladi_opombo()
        d._opomba_kanalov = opomba
        obmocje.append(vsebina)

        def odgovor(o):
            izbrane = [v for v, c in stikala.items() if c.get_active()]
            if o == R.OK:
                self.config.set("brisi_vrste", izbrane)
                self.config.set("brisi_obdobje", obdobje.get_active_id() or "ura")
                self.config.set("brisi_ob_izhodu", izbrane if ob_izhodu.get_active() else [])
                sekund = dict(self.OBDOBJA).get(obdobje.get_active_id() or "ura", 3600)
                self.izbrisi(izbrane, sekund, lambda: self._opozorilo(self._t("bp_naslov"), self._t("bp_koncano")))
            d.destroy()
        d.odgovor = odgovor
        d.present()
        return d

    def _dovoljenja_strani(self, *_):
        """Nastavitve spletnih mest: privzeto za vsako vrsto, strani z lastno nastavitvijo, samodejno predvajanje,
        pojavna okna, zunanji programi in strani brez zascite - vse na enem mestu, vse se da preklicati."""
        Gtk = self.Gtk
        d, obmocje = self._dialog(self._t("dv_naslov"), 640, 640)
        okvir = Gtk.ScrolledWindow(vexpand=True); okvir.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        vsebina = _robovi(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10), 12)
        okvir.set_child(vsebina); obmocje.append(okvir)

        def naslov(t):
            l = Gtk.Label(label=t, xalign=0); l.add_css_class("heading"); l.set_margin_top(8); vsebina.append(l)

        def izbira(moznosti, trenutna, ob):
            c = Gtk.ComboBoxText()
            for k, besedilo in moznosti:
                c.append(k, besedilo)
            c.set_active_id(trenutna)
            c.connect("changed", lambda c: ob(c.get_active_id()))
            return c

        odl = [(o, self._t("dv_" + o)) for o in dovoljenja_strani.ODLOCITVE]
        naslov(self._t("dv_privzeto"))
        mreza = Gtk.Grid(column_spacing=12, row_spacing=6)
        for i, v in enumerate(dovoljenja_strani.VRSTE):
            mreza.attach(Gtk.Label(label=self._t("dv_" + v), xalign=0, hexpand=True), 0, i, 1, 1)
            mreza.attach(izbira(odl, dovoljenja_strani.privzeto(self.config, v),
                                lambda o, v=v: dovoljenja_strani.nastavi_privzeto(self.config, v, o)), 1, i, 1, 1)
        vsebina.append(mreza)
        naslov(self._t("dv_samodejno"))
        vsebina.append(izbira([(o, self._t("dv_sp_" + o)) for o in dovoljenja_strani.SAMODEJNO],
                              dovoljenja_strani.samodejno_predvajanje(self.config),
                              lambda o: self.config.set("samodejno_predvajanje", o)))
        opis = Gtk.Label(label=self._t("dv_novi"), xalign=0); opis.add_css_class("dim-label"); vsebina.append(opis)

        naslov(self._t("dv_strani"))
        strani = dovoljenja_strani.seznam(self.config)
        if not strani:
            l = Gtk.Label(label=self._t("dv_ni_strani"), xalign=0); l.add_css_class("dim-label"); vsebina.append(l)
        for gost, dov in strani:
            vrsta = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            besedilo = gost + " — " + ", ".join("%s: %s" % (self._t("dv_" + k), self._t("dv_" + o)) for k, o in dov.items())
            l = Gtk.Label(label=besedilo, xalign=0, hexpand=True, wrap=True); vrsta.append(l)
            g = Gtk.Button(label=self._t("dv_pozabi"))
            g.connect("clicked", lambda _g, gost=gost, vrsta=vrsta: (dovoljenja_strani.pozabi_stran(self.config, gost),
                                                                    vsebina.remove(vrsta)))
            vrsta.append(g); vsebina.append(vrsta)

        def seznam_kljuca(naslov_k, kljuc, ob_odstrani):
            vrednost = self.config.get(kljuc, []) or []
            elementi = list(vrednost.keys()) if isinstance(vrednost, dict) else [str(x) for x in vrednost]
            if not elementi:
                return
            naslov(self._t(naslov_k))
            for el in elementi:
                vrsta = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                vrsta.append(Gtk.Label(label=el, xalign=0, hexpand=True))
                g = Gtk.Button(label=self._t("dv_odstrani"))
                g.connect("clicked", lambda _g, el=el, vrsta=vrsta: (ob_odstrani(el), vsebina.remove(vrsta)))
                vrsta.append(g); vsebina.append(vrsta)

        def odstrani_iz(kljuc):
            def f(el):
                v = self.config.get(kljuc, []) or []
                if isinstance(v, dict):
                    v = {k: x for k, x in v.items() if k != el}
                else:
                    v = [x for x in v if x != el]
                self.config.set(kljuc, v)
            return f
        seznam_kljuca("dv_pojavna", "popup_dovoljeni", odstrani_iz("popup_dovoljeni"))
        seznam_kljuca("dv_programi", "external_app_permissions", odstrani_iz("external_app_permissions"))
        seznam_kljuca("dv_zascita", "zascita_izjeme", odstrani_iz("zascita_izjeme"))
        d.present()

    # ---------------------------------------------------------------- prenosi (core/splet_prenosi.py)
    def _prenos_zacet(self, _kontekst, prenos):
        """14. 10. 2026: prej ~/Downloads (na slovenskem namizju je »Prejemi«), ime iz naslova, prepis obstojece
        datoteke in programi brez potrditve. Zdaj kot Safeer Browser: mapa XDG, ime iz glave, (1), potrditev programa."""
        prenos.connect("decide-destination", self._prenos_cilj)

    def _prenos_cilj(self, prenos, predlagano):
        uri = ""
        try:
            uri = prenos.get_request().get_uri() or ""
        except Exception:  # noqa: BLE001
            pass
        ime = splet_prenosi.ime_prenosa(predlagano, uri)
        mapa = self.mapa_prenosov()
        self._pospravi_zavihek_prenosa(prenos)
        vprasaj_kam = bool(self.config.get("always_ask_download_dir", False))
        if not splet_prenosi.je_izvrsljiv_prenos(ime):
            if vprasaj_kam:
                self._prenos_kam(prenos, mapa, ime)
            else:
                self._prenos_v(prenos, splet_prenosi.edinstvena_pot(mapa, ime))
            return True
        # Program ali namestitveni paket: stran ga ne sme podtakniti ob obisku. Prenos caka na odgovor (WebKit:
        # cilj se lahko nastavi kasneje, ce signal vrne True).
        def odgovor(i):
            if i == 1 and vprasaj_kam:
                self._prenos_kam(prenos, mapa, ime)
            elif i == 1:
                self._prenos_v(prenos, splet_prenosi.edinstvena_pot(mapa, ime))
            else:
                prenos.cancel()
        self._vprasaj(self._t("pr_program"), self._t("pr_program_opis").format(ime=ime, mapa=_kratka_pot(mapa)),
                      [self._t("pr_preklici"), self._t("pr_prenesi")], odgovor, pogled=_pogled_prenosa(prenos))
        return True

    def _ti(self, kljuc: str) -> str:
        """Besedila, ki so ze prevedena za Safeer Browser (core/i18n.py), v jeziku Spleta."""
        from core.i18n import TRANSLATIONS
        j = str(self.jezik() if callable(self.jezik) else self.jezik or "en")[:2]
        return TRANSLATIONS.get(j, {}).get(kljuc) or TRANSLATIONS.get("en", {}).get(kljuc) or kljuc

    def _zunanji_program(self, uri: str, shema: str, stran: str, kretnja: bool = True) -> None:
        """Povezava, ki pripada programu na racunalniku: vprasanje (stran ne sme odpirati programov brez vednosti),
        zapomni si »vedno« za stran in program, nato Gtk.UriLauncher (v Flatpaku portal, zunaj privzeti program).

        Najprej vrata vprasanj (eno hkrati, tiho po »Ne«), sele nato iskanje programa - v niti in z zapomnjenim
        izidom: gio mime / flatpak-spawn traja do 6 s in je prej tekel v niti GTK ob vsakem klicu, zato je stran, ki
        v zanki odpira mailto:, zamrznila vmesnik (pregled 14. 10. 2026)."""
        gostitelj = external_apps.site_of(stran)
        dovoljen = external_apps.is_allowed(self.config.get("external_app_permissions", {}), gostitelj, shema)
        if not hasattr(self, "_vrata_programov"):
            self._vrata_programov = external_apps.ExternalLinkGate()
        if not dovoljen and not self._vrata_programov.may_ask(gostitelj, shema):
            return
        if not hasattr(self, "_programi_shem"):
            self._programi_shem, self._iscem_sheme = {}, set()
        zapis = self._programi_shem.get(shema)
        # Najden program velja 10 min, »ni programa« 30 s (uporabnik ga medtem lahko namesti).
        if zapis is not None and time.monotonic() - zapis[0] < (600 if zapis[1] else 30):
            self._zunanji_program_nadaljuj(uri, shema, gostitelj, kretnja, zapis[1])
            return
        if shema in self._iscem_sheme:
            return                       # iskanje ze tece: nove zahteve iste sheme ne cakajo v vrsti
        from core import gostitelj as _gost
        if _gost.v_peskovniku():
            # Safeer Browser v Flatpaku (od 1.0.127 brez dostopa do gostitelja): programov racunalnika ne vidimo, zato
            # ga ne iscemo - vprasanje ostane, program izbere portal (Gtk.UriLauncher -> OpenURI), »ni programa« pa
            # pove odgovor portala (_zunanji_program_nadaljuj).
            self._zunanji_program_nadaljuj(uri, shema, gostitelj, kretnja, {"oznaka": "", "ime": "", "portal": True})
            return
        self._iscem_sheme.add(shema)
        import threading

        def isci():
            try:
                from core import os_odpri_z
                program = os_odpri_z.program_za_shemo(shema)      # tudi v Flatpaku: program gostitelja
            except Exception as napaka:  # noqa: BLE001
                print("[Splet] program za", shema, napaka, flush=True)
                program = None

            def v_gui():
                self._iscem_sheme.discard(shema)
                self._programi_shem[shema] = (time.monotonic(), program)
                self._zunanji_program_nadaljuj(uri, shema, gostitelj, kretnja, program)
                return False
            self.GLib.idle_add(v_gui)
        threading.Thread(target=isci, name="safeer-program-sheme", daemon=True).start()

    def _zunanji_program_nadaljuj(self, uri: str, shema: str, gostitelj: str, kretnja: bool, program) -> None:
        if program is None:
            if kretnja:   # strani, ki le preverjajo, ali je program namescen (brez klika), ne dobijo obvestila
                self._ni_programa(gostitelj, shema)
            return
        if program["oznaka"].lower().startswith(("safeer", "io.github.memelandfaner")):
            return        # povezava bi vodila nazaj v Safeer
        portal = bool(program.get("portal"))
        ime = program["ime"] or self._ti("external_app_generic")

        def odpri():
            try:
                from core import gostitelj as _gost, root_ukaz
                if os.environ.get("FLATPAK_ID") and _gost.sme_na_gostitelja():
                    # Safeer OS v Flatpaku: program racunalnika neposredno (portal bi vprasal se enkrat, katerega).
                    # Odpiralnik je ovoj na gostitelju (/app/host-bin/gio), ki sam poklice flatpak-spawn --host;
                    # brez ovoja kot doslej prek flatpak-spawn --host (gostitelj `gio` razresi po svojem PATH).
                    odpiralnik = _gost.orodje("gio")
                    if odpiralnik and odpiralnik.startswith(root_ukaz.OVOJI_FLATPAK + "/"):
                        subprocess.Popen([odpiralnik, "open", "--", uri], stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         start_new_session=True)
                    else:
                        from core import os_dock
                        subprocess.Popen(os_dock._gostitelj(["gio", "open", "--", uri]), stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                elif os.environ.get("FLATPAK_ID"):
                    # Safeer Browser v Flatpaku gre prek portala OpenURI (izbiro programa pokaze sistem). Napaka
                    # portala (ni programa) se pokaze kot »program ni najden«.
                    self.Gtk.UriLauncher.new(uri).launch(
                        self._okno_za_dialog(), None,
                        lambda vir, izid: self._zunanji_program_izid(vir, izid, gostitelj, shema, portal), None)
                else:
                    # .deb in AppImage: najprej prek varuha za oom_score_adj=0. Odpiralnik se razresi v
                    # absolutno pot po PATH (v Flatpaku ovoj na gostitelju): gole ime bi varuh iskal po
                    # svojem PATH. `gio open` dobi locilo `--` (podpira ga), xdg-open ne.
                    from core import varuh_procesov, zasebni_webkit
                    ukazi = []
                    odpiralnik = _gost.orodje("gio")
                    if odpiralnik:
                        ukazi.append([odpiralnik, "open", "--", uri])
                    odpiralnik = _gost.orodje("xdg-open")
                    if odpiralnik:
                        ukazi.append([odpiralnik, uri])
                    for cmd in ukazi:
                        try:
                            if varuh_procesov.zazeni_program(cmd, zasebni_webkit.okolje_za_zunanje()):
                                return
                        except Exception:  # noqa: BLE001, S110 - poskusimo naslednji odpiralnik
                            pass
                    # Privzeti program kot Gtk.UriLauncher, a brez nasih zasebnih poti v okolju
                    # (GI_TYPELIB_PATH, GST_PLUGIN_PATH, LD_LIBRARY_PATH - core/zasebni_webkit.py).
                    vir = SimpleNamespace(launch_finish=self.Gio.AppInfo.launch_default_for_uri_finish)
                    self.Gio.AppInfo.launch_default_for_uri_async(
                        uri, self._kontekst_zunanjega(), None,
                        lambda _v, izid: self._zunanji_program_izid(vir, izid, gostitelj, shema, portal), None)
            except Exception as napaka:  # noqa: BLE001
                print("[Splet] zunanji program:", napaka, flush=True)
                self._ni_programa(gostitelj, shema, portal)

        dovoljenja = self.config.get("external_app_permissions", {})
        if external_apps.is_allowed(dovoljenja, gostitelj, shema):
            odpri(); return
        if not hasattr(self, "_vrata_programov"):
            self._vrata_programov = external_apps.ExternalLinkGate()
        vrata = self._vrata_programov
        if not vrata.may_ask(gostitelj, shema):
            return
        vrata.asking()
        gumbi = [self._t("preklici"), self._ti("external_app_open")]
        if gostitelj:
            gumbi.append(self._ti("external_app_remember").format(site=gostitelj))

        def odgovor(i):
            vrata.answered(gostitelj, shema, i in (1, 2))
            if i == 2:
                self.config.set("external_app_permissions", external_apps.remember(
                    self.config.get("external_app_permissions", {}), gostitelj, shema))
            if i in (1, 2):
                odpri()
        stran = gostitelj or self._ti("external_app_this_page")
        if portal:
            self._vprasaj(self._ti("external_app_portal_title").format(scheme=shema),
                          self._ti("external_app_portal_body").format(site=stran, scheme=shema), gumbi, odgovor)
            return
        self._vprasaj(self._ti("external_app_title").format(app=ime),
                      self._ti("external_app_body").format(site=stran, app=ime, scheme=shema), gumbi, odgovor)

    def _zunanji_program_izid(self, vir, izid, gostitelj: str, shema: str, portal: bool) -> None:
        """Odgovor Gtk.UriLauncher (v Flatpaku portala OpenURI): preklic izbire programa ni napaka, drugo pa pomeni,
        da programa za to povezavo ni (ali ga sistem ni mogel odpreti)."""
        try:
            vir.launch_finish(izid)
        except Exception as napaka:  # noqa: BLE001 - GLib.Error
            if _preklic(napaka):
                return
            print("[Splet] zunanji program:", napaka, flush=True)
            self._ni_programa(gostitelj, shema, portal)

    def _ni_programa(self, gostitelj: str, shema: str, portal: bool = False) -> None:
        kljuc = (gostitelj, shema)
        if not hasattr(self, "_ni_programa_pokazano"):
            self._ni_programa_pokazano = set()
        if kljuc in self._ni_programa_pokazano:
            return
        self._ni_programa_pokazano.add(kljuc)
        self._opozorilo(self._ti("external_app_missing_title"),
                        self._ti("external_app_portal_missing_body" if portal else "external_app_missing_body")
                        .format(scheme=shema))

    def _kontekstni_meni(self, _pogled, meni, zadetek, *_):
        """Meni desnega klika kot v Firefoxu (lastnik 14. 10. 2026: »Kopiraj« na povezavi ni kopiral nicesar - prav je
        »Kopiraj povezavo«): na povezavi brez izbranega besedila ni praznega »Kopiraj«, »Odpri v novem oknu« odpre
        nov zavihek (Splet nima oken), brez »Preglej element«."""
        W = self.WebKit2
        A = W.ContextMenuAction
        if getattr(self, "_dejanje_zavihek", None) is None:
            self._dejanje_zavihek = self.Gio.SimpleAction.new("splet-nov-zavihek", self.GLib.VariantType.new("s"))
            self._dejanje_zavihek.connect("activate", lambda _a, v: self.nov_zavihek(v.get_string()))
        povezava = zadetek.context_is_link()
        izbor = zadetek.context_is_selection()
        for postavka in list(meni.get_items()):
            dejanje = postavka.get_stock_action()
            if dejanje == A.COPY and povezava and not izbor:
                meni.remove(postavka)
            elif dejanje == A.INSPECT_ELEMENT:
                config = getattr(self, "config", {})
                developer_extras = config.get("developer_extras_enabled", False) if hasattr(config, "get") else False
                if not developer_extras:
                    meni.remove(postavka)
            elif dejanje in (A.OPEN_LINK_IN_NEW_WINDOW, A.OPEN_IMAGE_IN_NEW_WINDOW, A.OPEN_VIDEO_IN_NEW_WINDOW,
                             A.OPEN_AUDIO_IN_NEW_WINDOW, A.OPEN_FRAME_IN_NEW_WINDOW):
                naslov = (zadetek.get_link_uri() if dejanje == A.OPEN_LINK_IN_NEW_WINDOW else
                          zadetek.get_image_uri() if dejanje == A.OPEN_IMAGE_IN_NEW_WINDOW else
                          zadetek.get_media_uri()) or ""
                if not naslov.startswith(("http://", "https://")):
                    continue
                kljuc = "kon_slika" if dejanje == A.OPEN_IMAGE_IN_NEW_WINDOW else "kon_povezava"
                nova = W.ContextMenuItem.new_from_gaction(self._dejanje_zavihek, self._t(kljuc),
                                                          self.GLib.Variant.new_string(naslov))
                i = list(meni.get_items()).index(postavka)
                meni.remove(postavka)
                meni.insert(nova, i)
        return False

    def _vrstica_skrij(self) -> None:
        """× v vrstici: ponudba Safeer DRM za to stran se ne vrne vec (dokler stran znova ne zaprosi)."""
        if getattr(self, "_drm_ponudba", None):
            z = self._zavihek(self._drm_ponudba[0])
            if z is not None:
                z.pop("drm_ponudba", None)
            self._drm_ponudba = None
        self.pojavna.set_reveal_child(False)

    def _vrstica_klik(self, vedno: bool) -> None:
        if getattr(self, "_drm_ponudba", None):
            self._drm_klik()
        else:
            self._pojavno_odpri(vedno)

    def _pojavno_blokirano(self, pogled, naslov: str) -> None:
        aplikacija = self.aplikacije.get(pogled)
        if aplikacija is not None:
            aplikacija.pokazi_blokirano(pogled, naslov)
            return
        self._drm_ponudba = None
        self.pojavna_odpri.set_label(self._t("po_odpri"))
        self._pojavno = (pogled.get_uri() or "", naslov, pogled)
        stran = pojavna_okna.osnova(pojavna_okna.gostitelj(self._pojavno[0]))
        self.pojavna_napis.set_text(self._t("po_blokirano").format(cilj=pojavna_okna.gostitelj(naslov) or naslov))
        self.pojavna_vedno.set_label(self._t("po_vedno").format(stran=stran))
        self.pojavna_vedno.set_visible(bool(stran))
        self.pojavna.set_reveal_child(True)

    def _pojavno_odpri(self, vedno: bool) -> None:
        if not self._pojavno:
            return
        izvor, naslov, _p = self._pojavno
        self._pojavno = None
        self.pojavna.set_reveal_child(False)
        if vedno:
            self.config.set("popup_dovoljeni", pojavna_okna.zapomni(self.config.get("popup_dovoljeni", []), izvor))
        self.nov_zavihek(naslov)

    def _pospravi_zavihek_prenosa(self, prenos):
        """Povezava na datoteko iz drugega programa ali target=_blank odpre zavihek, ki ostane prazen (preizkus
        14. 10.: »Nov zavihek« za namesti.sh). Zavihek brez lastne strani zapremo."""
        try:
            pogled = prenos.get_web_view()
        except Exception:  # noqa: BLE001
            pogled = None
        if pogled is None or len(self.zavihki) < 2:
            return
        if not any(z["pogled"] is pogled for z in self.zavihki):
            return
        try:
            prazen = pogled.get_back_forward_list().get_current_item() is None
        except Exception:  # noqa: BLE001
            prazen = False
        if prazen:
            self.GLib.idle_add(lambda: self.zapri_zavihek(pogled) and False)

    def _prenos_kam(self, prenos, mapa: str, ime: str) -> None:
        """Nastavitev »Vedno vprasaj, kam shraniti«: Gtk.FileDialog (v Flatpaku prek portala); preklic = brez prenosa."""
        try:
            dialog = self.Gtk.FileDialog()
            dialog.set_initial_folder(self.Gio.File.new_for_path(mapa))
            dialog.set_initial_name(ime)

            def koncano(dlg, rezultat, *_):
                try:
                    datoteka = dlg.save_finish(rezultat)
                except Exception:  # noqa: BLE001 - preklicano
                    datoteka = None
                pot = datoteka.get_path() if datoteka is not None else None
                if pot:
                    self._prenos_v(prenos, pot, prepisi=True)
                else:
                    prenos.cancel()
            dialog.save(self._okno_za_dialog(_pogled_prenosa(prenos)), None, koncano, None)
        except Exception as napaka:  # noqa: BLE001 - brez FileDialog: v mapo Prenosi
            print("[Splet] izbira mape prenosa:", napaka, flush=True)
            self._prenos_v(prenos, splet_prenosi.edinstvena_pot(mapa, ime))

    def _prenos_v(self, prenos, pot, prepisi: bool = False):
        je6 = hasattr(self.WebKit2, "NetworkSession")   # WebKitGTK 6.0: cilj je pot (4.1: URI)
        if prepisi:      # uporabnik je v izbirniku sam potrdil prepis obstojece datoteke
            prenos.set_allow_overwrite(True)
        prenos.set_destination(pot if je6 else self.GLib.filename_to_uri(pot, None))
        zapis = splet_prenosi.nov_zapis(pot)
        zapis["prenos"] = prenos
        self.prenosi.insert(0, zapis)
        del self.prenosi[50:]

        def napredek(*_):
            zapis["napredek"] = prenos.get_estimated_progress()
            self._osvezi_prenose()

        @link_urejanje._javi_spremembo
        def konec(*_):
            if zapis["stanje"] == "tece":
                zapis["stanje"], zapis["napredek"] = "koncan", 1.0
            zapis.pop("prenos", None)
            self._osvezi_prenose()

        def napaka(_p, err):
            preklic = getattr(self.WebKit2, "DownloadError", None)
            zapis["stanje"] = ("preklican" if preklic is not None and getattr(err, "code", None)
                               == int(preklic.CANCELLED_BY_USER) else "napaka")
            self._osvezi_prenose()
        prenos.connect("notify::estimated-progress", napredek)
        prenos.connect("failed", napaka)
        prenos.connect("finished", konec)
        self._osvezi_prenose()

    def _osvezi_prenose(self):
        """Gumb prenosov v orodni vrstici: viden samo, ko so prenosi; med prenosom kaze odstotek."""
        g = getattr(self, "gumb_prenosov", None)
        if g is None:
            return
        tecejo = [z for z in self.prenosi if z["stanje"] == "tece"]
        g.set_visible(bool(self.prenosi))
        if tecejo:
            pct = int(min(float(z.get("napredek") or 0) for z in tecejo) * 100)
            g.set_label("⬇ %d %%" % pct)
        else:
            g.set_label("⬇")
        g.set_tooltip_text(self._t("prenosi"))
        okno = getattr(self, "_okno_prenosov", None)
        if okno is not None:
            self._napolni_prenose()

    def _pokazi_prenose(self, *_):
        if getattr(self, "_okno_prenosov", None) is not None:
            self._okno_prenosov.present(); return
        Gtk = self.Gtk
        d, obmocje = self._dialog(self._t("prenosi"), 560, 420, gumbi=[(self._t("pr_zapri"), Gtk.ResponseType.CLOSE)])
        glava = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        mapa = Gtk.Button(label=self._t("pr_mapa"))
        mapa.connect("clicked", lambda *_: self._odpri_datoteko(self.mapa_prenosov()))
        glava.append(mapa)
        obmocje.append(glava)
        drsnik = Gtk.ScrolledWindow(vexpand=True)
        self._seznam_prenosov = Gtk.ListBox()
        self._seznam_prenosov.set_selection_mode(Gtk.SelectionMode.NONE)
        drsnik.set_child(self._seznam_prenosov)
        obmocje.append(drsnik)
        self._okno_prenosov = d
        d.connect("destroy", lambda *_: setattr(self, "_okno_prenosov", None))
        self._napolni_prenose()
        d.present()

    def _napolni_prenose(self):
        Gtk, sez = self.Gtk, getattr(self, "_seznam_prenosov", None)
        if sez is None:
            return
        while sez.get_first_child() is not None:
            sez.remove(sez.get_first_child())
        if not self.prenosi:
            sez.append(Gtk.Label(label=self._t("pr_ni"), margin_top=20))
            return
        for z in self.prenosi:
            vrstica = _robovi(Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10), 6)
            opis = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            ime = Gtk.Label(label=z["ime"], xalign=0)
            ime.set_ellipsize(3)  # Pango.EllipsizeMode.END
            opis.append(ime)
            stanje = Gtk.Label(label=z["cas"] + " · " + splet_prenosi.opis_stanja(z, self._t), xalign=0)
            stanje.add_css_class("dim-label")
            opis.append(stanje)
            vrstica.append(opis)
            if z["stanje"] == "tece" and z.get("prenos") is not None:
                g = Gtk.Button(label=self._t("pr_preklici"))
                g.connect("clicked", lambda _g, p=z["prenos"]: p.cancel())
                vrstica.append(g)
            elif z["stanje"] == "koncan" and os.path.exists(z["pot"]):
                g = Gtk.Button(label=self._t("pr_odpri"))
                g.connect("clicked", lambda _g, p=z["pot"]: self._odpri_datoteko(p))
                vrstica.append(g)
            sez.append(vrstica)

    def _odpri_datoteko(self, pot):
        """Gtk.FileLauncher (GTK 4.10+) v Flatpaku (portal); zunaj privzeti program brez nasih zasebnih poti."""
        try:
            if os.environ.get("FLATPAK_ID"):
                self.Gtk.FileLauncher.new(self.Gio.File.new_for_path(pot)).launch(self._okno_za_dialog(), None, None, None)
            else:
                from core import gostitelj as _gost, varuh_procesov, zasebni_webkit
                # Odpiralnik se razresi v absolutno pot po PATH (v Flatpaku ovoj na gostitelju): gole
                # ime bi varuh iskal po svojem PATH. `gio open` dobi locilo `--` (podpira ga), xdg-open ne.
                ukazi = []
                odpiralnik = _gost.orodje("gio")
                if odpiralnik:
                    ukazi.append([odpiralnik, "open", "--", pot])
                odpiralnik = _gost.orodje("xdg-open")
                if odpiralnik:
                    ukazi.append([odpiralnik, pot])
                for cmd in ukazi:
                    try:
                        if varuh_procesov.zazeni_program(cmd, zasebni_webkit.okolje_za_zunanje()):
                            return
                    except Exception:  # noqa: BLE001, S110 - poskusimo naslednji odpiralnik
                        pass
                self.Gio.AppInfo.launch_default_for_uri_async(self.Gio.File.new_for_path(pot).get_uri(),
                                                              self._kontekst_zunanjega(), None, None, None)
        except Exception as napaka:  # noqa: BLE001
            print("[Splet] odpri prenos:", napaka, flush=True)

    def _kontekst_zunanjega(self):
        """Kontekst zagona zaslona (ospredje novega okna), z okoljem brez nasih zasebnih poti."""
        try:
            kontekst = self.Gdk.Display.get_default().get_app_launch_context()
        except Exception:  # noqa: BLE001 - brez zaslona (preizkusi)
            kontekst = None
        return zasebni_webkit.kontekst_za_zunanje(self.Gio, kontekst)

    def _pokazi_najdi(self): self.najdi_vrstica.set_search_mode(True); self.najdi_vnos.grab_focus()
    def _najdi(self, vnos):
        p = self.trenutni()
        if not p:
            return
        fc = p.get_find_controller()
        niz = vnos.get_text()
        if not niz:
            fc.search_finish(); self.najdi_stevec.set_text(""); return
        W = self.WebKit2
        moznosti = int(W.FindOptions.CASE_INSENSITIVE) | int(W.FindOptions.WRAP_AROUND)
        fc.search(niz, moznosti, 1000)
        fc.count_matches(niz, moznosti, 1000)

    def _najdi_stevec(self, _fc, n):
        self.najdi_stevec.set_text(stevilo_zadetkov(n, str(self.jezik() if callable(self.jezik) else self.jezik or "en"))
                                   if n else self._t("ni_zadetkov"))
    def _povecava(self, korak):
        if self.trenutni(): self.trenutni().set_zoom_level(max(.5, min(3.0, self.trenutni().get_zoom_level() + korak)))
        self._osvezi_povecavo()

    def _osvezi_povecavo(self):
        """Gumb »110 %« v naslovni vrstici, ko stran ni v izvirni velikosti (kot Firefox); klik vrne na 100 %."""
        p = self.trenutni()
        raven = p.get_zoom_level() if p is not None else 1.0
        g = getattr(self, "gumb_povecave", None)
        if g is not None:
            g.set_label("%d %%" % round(raven * 100))
            g.set_visible(abs(raven - 1.0) > 0.01)

    def _osvezi_zvok(self, pogled):
        """Zavihek, ki predvaja zvok, ima zvocnik; klik nanj utisa ali vrne zvok (kot Firefox)."""
        z = self._zavihek(pogled)
        if z is None or z.get("zvok") is None:
            return
        igra = bool(pogled.get_property("is-playing-audio"))
        utisan = bool(pogled.get_is_muted())
        z["zvok"].set_visible(igra or utisan)
        z["zvok"].set_icon_name("audio-volume-muted-symbolic" if utisan else "audio-volume-high-symbolic")
        self._poimenuj(z["zvok"], "zvok" if utisan else "utisaj")
    def _nastavitve(self, *_):
        """Nastavitve brskalnika po skupinah kot Firefox (lastnik 14. 10. 2026): Splosno, Zasebnost in varnost, Prenosi."""
        Gtk = self.Gtk
        R = Gtk.ResponseType
        d, obmocje = self._dialog(self._t("nastavitve"), 640, 620, gumbi=[(self._t("preklici"), R.CANCEL), (self._t("shrani"), R.OK)])
        zvezki = Gtk.Notebook(); zvezki.set_vexpand(True)

        def stran(naslov):
            okvir = Gtk.ScrolledWindow(); okvir.set_vexpand(True)
            okvir.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            m = _robovi(Gtk.Grid(column_spacing=12, row_spacing=10), 12)
            okvir.set_child(m)
            zvezki.append_page(okvir, Gtk.Label(label=naslov))
            return m

        def napis(besedilo, krepko=False, opis=False):
            l = Gtk.Label(label=besedilo, xalign=0, wrap=True)
            l.set_max_width_chars(60)
            if krepko:
                l.add_css_class("heading")
            if opis:
                l.add_css_class("dim-label")
            return l

        # ---- Splosno
        splosno = stran(self._t("nas_splosno"))
        motor = Gtk.ComboBoxText()
        for kljuc, podatki in SEARCH_ENGINES.items(): motor.append(kljuc, podatki["name"])
        motor.set_active_id(self.config.get("search_engine", "duckduckgo"))
        jezik = str(self.jezik() if callable(self.jezik) else self.jezik or "sl")
        temno = Gtk.ComboBoxText()
        for n in splet_temno.NACINI: temno.append(n, splet_temno.besedilo(jezik, n))
        temno.set_active_id(self._temno_nacin())
        strojno = Gtk.CheckButton(label=self._t("strojno"))
        strojno.set_active(self.config.get("hardware_acceleration", "on_demand") != "never")
        razvijalec = Gtk.CheckButton(label=self._t("orodja_za_razvijalce"))
        razvijalec.set_active(bool(self.config.get("developer_extras_enabled", False)))
        splosno.attach(napis(self._t("iskalnik")), 0, 0, 1, 1); splosno.attach(motor, 1, 0, 1, 1)
        splosno.attach(napis(splet_temno.besedilo(jezik, "nastavitev")), 0, 1, 1, 1); splosno.attach(temno, 1, 1, 1, 1)
        splosno.attach(strojno, 0, 2, 2, 1)
        splosno.attach(razvijalec, 0, 3, 2, 1)
        privzeti = getattr(self, "privzeti", None)     # samo samostojni Safeer Browser (safeer_brskalnik.py)
        if privzeti is not None and not privzeti[0]():
            gumb_privzeti = Gtk.Button(label=privzeti[2]()[4])

            navodila_privzetega = napis("", opis=True)
            navodila_privzetega.set_wrap(True)
            navodila_privzetega.set_visible(False)

            def ob_privzeti(g):
                ok, napake = privzeti[1]()
                if ok:
                    g.set_label(privzeti[2]()[3]); g.set_sensitive(False)
                else:
                    # Flatpak: portala za privzeti brskalnik ni - navodila za nastavitve namizja v celoti, ne v gumbu.
                    navodila_privzetega.set_text("; ".join(napake)[:400]); navodila_privzetega.set_visible(True)
            gumb_privzeti.connect("clicked", ob_privzeti)
            splosno.attach(gumb_privzeti, 0, 4, 2, 1)
            splosno.attach(navodila_privzetega, 0, 5, 2, 1)

        # ---- Zasebnost in varnost
        zas = stran(self._t("nas_zasebnost"))
        vrsta = 0
        zas.attach(napis(self._t("zas_naslov"), krepko=True), 0, vrsta, 2, 1); vrsta += 1
        zdaj = zascita.raven(self.config)
        gumbi_ravni = {}
        skupina = None
        for ime, opis in (("obicajna", "zas_obicajna_opis"), ("stroga", "zas_stroga_opis"), ("po_meri", "")):
            g = Gtk.CheckButton(label=self._t("zas_" + ime))
            if skupina is not None:
                g.set_group(skupina)
            skupina = skupina or g
            g.set_active(ime == zdaj)
            gumbi_ravni[ime] = g
            zas.attach(g, 0, vrsta, 2, 1); vrsta += 1
            if opis:
                o = napis(self._t(opis), opis=True); o.set_margin_start(28)
                zas.attach(o, 0, vrsta, 2, 1); vrsta += 1
        po_meri = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6); po_meri.set_margin_start(28)
        stikala = {}
        for kljuc, besedilo in (("adblock_enabled", "zas_oglasi"), ("easylist_enabled", "zas_easylist"),
                                ("adguard_protection_enabled", "zas_adguard"), ("tracking_protection_enabled", "zas_parametri"),
                                ("gpc_dnt_enabled", "zas_gpc"), ("zascita_itp", "zas_itp"), ("zascita_brez_webrtc", "zas_webrtc")):
            c = Gtk.CheckButton(label=self._t(besedilo)); c.set_active(zascita.nastavitve(self.config)[kljuc])
            stikala[kljuc] = c; po_meri.append(c)
        po_meri.set_visible(zdaj == "po_meri")
        gumbi_ravni["po_meri"].connect("toggled", lambda g: po_meri.set_visible(g.get_active()))
        zas.attach(po_meri, 0, vrsta, 2, 1); vrsta += 1
        pojavna = Gtk.CheckButton(label=self._t("po_nastavitev")); pojavna.set_active(self.config.get("popup_blokiraj", True))
        zas.attach(pojavna, 0, vrsta, 2, 1); vrsta += 1
        # Izbira DNS (lastnik 16. 10. 2026: »DNS naj bo prevzeto od Safeer Scita; top 5 izbir«; »uporabnika ne omejujemo«:
        # po meri je lahko katerikoli DoH ali IP, tudi Pi-hole). Pod izbiro je vedno napisano, kdo vidi imena strani.
        doh = Gtk.ComboBoxText()
        for kljuc in IZBIRE_DNS:
            doh.append(kljuc, self._ti("doh_" + kljuc))
        izbran_dns = self.config.get("doh_provider", PRIVZETI_DNS) if self.config.get("doh_enabled", True) else "disabled"
        doh.set_active_id(izbran_dns if izbran_dns in IZBIRE_DNS else PRIVZETI_DNS)
        naprej = Gtk.ComboBoxText()
        for kljuc in IZBIRE_NAPREJ:
            naprej.append(kljuc, self._ti("doh_" + ("naprej_router" if kljuc == "router" else kljuc)))
        # Streznik naprej ima en vir (doh_proxy.naprej_iz): v Safeer OS je to Scit, ki ga ima tudi okno Safeer Scit.
        zdaj_naprej, zdaj_po_meri = naprej_iz(self.config)
        naprej.set_active_id(zdaj_naprej)
        napis_naprej = napis(self._ti("doh_naprej_lbl"))

        def polje_po_meri(besedilo):
            vnos = Gtk.Entry(placeholder_text=self._ti("doh_po_meri_namig"))
            vnos.set_hexpand(True)
            vnos.set_text(besedilo or "")
            gumb = Gtk.Button(label=self._ti("doh_preizkusi"))
            izid = napis("", opis=True)
            vrstica = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            vrstica.append(vnos); vrstica.append(gumb)
            okvir = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            okvir.append(vrstica); okvir.append(izid)

            def preizkusi(*_):
                besedilo = vnos.get_text().strip()
                vrsta, kljuc = razcleni_po_meri(besedilo)
                if not vrsta:
                    izid.set_text(self._ti(kljuc))
                    return
                izid.set_text(self._ti("doh_po_meri_preverjam"))
                gumb.set_sensitive(False)

                def v_ozadju():
                    ok, kljuc = preizkusi_dns(besedilo)
                    def pokazi():
                        izid.set_text(self._ti(kljuc)); gumb.set_sensitive(True)
                        return False
                    self.GLib.idle_add(pokazi)
                threading.Thread(target=v_ozadju, name="safeer-dns-preizkus", daemon=True).start()
            gumb.connect("clicked", preizkusi)
            vnos.connect("activate", preizkusi)
            return okvir, vnos, izid

        okvir_lasten, lasten, izid_lasten = polje_po_meri(self.config.get("custom_doh_url", "") or "")
        okvir_naprej, naprej_lasten, izid_naprej = polje_po_meri(zdaj_po_meri)
        rezerva = Gtk.CheckButton(label=self._ti("doh_rezerva_lbl"))
        rezerva.set_active(bool(self.config.get("dns_rezerva", False)))
        # »DNS v lokalnem omrezju« (GTK3 brskalnik, doh_lokalno_omrezje): ime, ki ga DNS prevede v domaci naslov
        # (Pi-hole, usmerjevalnik, NAS), se odpre; privzeto izklopljeno (doh_proxy.je_dovoljen_cilj - DNS rebinding).
        lokalno = Gtk.CheckButton(label=self._ti("doh_lokalno_lbl"))
        lokalno.set_active(bool(self.config.get("doh_lokalno_omrezje", False)))
        kdo_vidi = napis("", opis=True)

        def osvezi_dns(*_):
            izbira = doh.get_active_id() or PRIVZETI_DNS
            n = naprej.get_active_id() or PRIVZETI_NAPREJ
            scit = izbira == "scit"
            for g in (napis_naprej, naprej):
                g.set_visible(scit)
            okvir_naprej.set_visible(scit and n == "custom")
            okvir_lasten.set_visible(izbira == "custom")
            rezerva.set_visible(izbira not in ("custom", "disabled") and not (scit and n in ("router", "custom")))
            lokalno.set_visible(izbira != "disabled")        # brez sifriranega DNS ni posrednika, ki bi to preverjal
            # Kdo vidi imena strani - povedano po resnici za vsako izbiro.
            koncni = n if scit else izbira
            deli = [self._ti("doh_kdo_scit")] if scit else []
            if koncni in DOH_PROVIDERS:
                deli.append(self._ti("doh_kdo_ponudnik").format(ime=DOH_PROVIDERS[koncni]["name"].split(" (")[0]))
            elif koncni in ("router", "disabled", "custom"):
                deli.append(self._ti("doh_kdo_" + koncni))
            kdo_vidi.set_text(" ".join(deli))
        doh.connect("changed", osvezi_dns)
        naprej.connect("changed", osvezi_dns)
        for g in (napis(self._t("doh"), krepko=True), doh, okvir_lasten, napis_naprej, naprej, okvir_naprej, kdo_vidi, rezerva,
                  lokalno):
            zas.attach(g, 0, vrsta, 2, 1); vrsta += 1
        osvezi_dns()
        for kljuc, dejanje in (("nas_dovoljenja", lambda *_: (d.destroy(), self._dovoljenja_strani())),
                               ("nas_brisi", lambda *_: (d.destroy(), self._izbrisi_podatke()))):
            g = Gtk.Button(label=self._t(kljuc)); g.set_halign(Gtk.Align.START); g.connect("clicked", dejanje)
            zas.attach(g, 0, vrsta, 2, 1); vrsta += 1
        zas.attach(napis(self._t("zas_ni_podatkov"), opis=True), 0, vrsta, 2, 1); vrsta += 1

        # ---- Prenosi
        pren = stran(self._t("prenosi"))
        pren.attach(napis(self._t("nas_mapa").format(mapa=_kratka_pot(self.mapa_prenosov()))), 0, 0, 2, 1)
        vprasaj = Gtk.CheckButton(label=self._t("nas_vprasaj_kam"))
        vprasaj.set_active(bool(self.config.get("always_ask_download_dir", False)))
        pren.attach(vprasaj, 0, 1, 2, 1)
        pren.attach(napis(self._t("nas_programi"), opis=True), 0, 2, 2, 1)

        obmocje.append(zvezki)

        def odgovor(o):
            if o == R.OK:
                # DNS po meri se preveri po obliki; z napacno obliko okno ostane odprto in pove, kaj ni prav.
                dns = doh.get_active_id() or PRIVZETI_DNS
                n = naprej.get_active_id() or PRIVZETI_NAPREJ
                for vklop, vnos, izid in ((dns == "custom", lasten, izid_lasten),
                                          (dns == "scit" and n == "custom", naprej_lasten, izid_naprej)):
                    vrsta_vnosa, kljuc = razcleni_po_meri(vnos.get_text())
                    if vklop and vnos is naprej_lasten and vrsta_vnosa == "ip" and je_zanka_naprej(kljuc):
                        vrsta_vnosa, kljuc = "", "doh_po_meri_zanka"       # Scit ne sme posredovati sam sebi
                    if vklop and not vrsta_vnosa:
                        izid.set_text(self._ti(kljuc))
                        vnos.grab_focus()
                        return
                self.config.set("search_engine", motor.get_active_id() or "duckduckgo")
                izbrana = next((ime for ime, g in gumbi_ravni.items() if g.get_active()), "obicajna")
                if izbrana == "po_meri":
                    for kljuc, c in stikala.items():
                        self.config.set(kljuc, c.get_active())
                else:
                    zascita.nastavi_raven(self.config, izbrana)
                prej = (self.config.get("doh_provider", PRIVZETI_DNS) if self.config.get("doh_enabled", True) else "disabled",
                        naprej_iz(self.config)[0])
                if (dns, n) != prej or "custom" in (dns, n):
                    self.config.set("dns_izbira_uporabnika", True)    # izrecna izbira: prihodnje selitve je ne povozijo
                if dns == "custom":
                    self.config.set("custom_doh_url", lasten.get_text().strip())
                if dns == "scit":
                    shrani_naprej(self.config, n, naprej_lasten.get_text().strip())
                self.config.set("doh_enabled", dns != "disabled")
                self.config.set("doh_provider", dns)
                self.config.set("dns_rezerva", rezerva.get_active())
                self.config.set("doh_lokalno_omrezje", lokalno.get_active())
                self.config.set("popup_blokiraj", pojavna.get_active())
                self.config.set("always_ask_download_dir", vprasaj.get_active())
                self.config.set("hardware_acceleration", "on_demand" if strojno.get_active() else "never")
                nov_razv = razvijalec.get_active()
                if nov_razv != bool(self.config.get("developer_extras_enabled", False)):
                    self._nastavi_orodja_za_razvijalce(nov_razv)
                if (temno.get_active_id() or splet_temno.PRIVZETO) != self._temno_nacin():
                    self.config.set("temno_nacin", temno.get_active_id() or splet_temno.PRIVZETO)
                    self._temno_osvezi(znova_nalozi=self.trenutni())
                politika = politika_pospesevanja(self.WebKit2, self.config.get("hardware_acceleration"))
                for z in self.zavihki:
                    if not brez_pospesevanja(z["pogled"].get_uri() or "", self._ucene_brez_pospesevanja(), self._skia()):
                        z["pogled"].get_settings().set_hardware_acceleration_policy(politika)
                self._uporabi_zascito()
                self._nastavi_omrezje()
            d.destroy()
        d.odgovor = odgovor
        d.present()

    def _uporabi_zascito(self) -> None:
        """Stopnja zascite takoj: ITP na seji, WebRTC in seznam EasyList na vseh zavihkih; skripte (AdGuard, GPC) dobijo
        nove strani - trenutni zavihek se zato nalozi znova."""
        try:
            self.seja.set_itp_enabled(bool(self.config.get("zascita_itp", False)))
        except Exception:  # noqa: BLE001
            pass
        brez = bool(self.config.get("zascita_brez_webrtc", False))
        for z in self.zavihki:
            nast = z["pogled"].get_settings()
            if hasattr(nast, "set_enable_webrtc"):
                nast.set_enable_webrtc(not brez)
            self._filter_za(z["pogled"], z["pogled"].get_uri() or "")
        p = self.trenutni()
        if p is not None and (p.get_uri() or "").startswith(("http://", "https://")):
            self._zamenjaj_pogled(p, p.get_uri())

    def _v_zapisek(self, *_):
        p = self.trenutni()
        if self.odpri_zapisek and p:
            self.odpri_zapisek(naslov_zavihka(p.get_uri() or "", p.get_title(), self._t("nov"), self.koren),
                               p.get_uri() or "")

    def koncaj(self):
        self._koncan = True
        if self.filter_agent: self.filter_agent.stop()
        # Vir groženj je skupen za ves proces (threat_intel.skupna: tudi Scit) - ne ustavljamo ga tu.
        # Skupni posrednik DoH ustavimo samo tu: koncaj() klice Safeer OS / brskalnik ob izhodu procesa.
        try:
            ustavi_doh_proxy()
        except Exception:
            pass
