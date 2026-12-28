"""Safeer Link v linuxovem brskalniku.

Ista stran kot na telefonu in televizorju (assets/link/), zato je vedenje povsod
enako. Stran je del programa in ne pride z omrezja; z aplikacijo se pogovarja samo
prek mostu, ki je pripet izkljucno njenemu pogledu -- nobena spletna stran ga ne vidi.

Zeton naprave ostane v ~/.config/safeer-browser/link.json (0600). Stran ga nikoli ne
dobi: vsak klic proti Hubu opravi ta modul.

WebKitGTK ne pozna sinhronicnih klicev iz strani v program, zato most sestavimo iz
dveh delov: stanje program vstavi v stran vnaprej (sinhroni bralci berejo to), dejanja
pa gredo v program prek postMessage in se vrnejo kot odziv.
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse
from typing import Callable, Dict, List, Optional, Tuple

import gi


def _nalozi_gtk():
    """Gtk 4 in WebKitGTK 6.0 (vsi programi Safeer; GTK3 je umaknjen 18. 10. 2026)."""
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    gi.require_version("WebKit", "6.0")
    from gi.repository import Gdk, Gtk, WebKit
    return Gdk, Gtk, WebKit


# Ime WebKit2 ostaja v kodi Linka; modul je WebKit (API 6.0).
Gdk, Gtk, WebKit2 = _nalozi_gtk()
from gi.repository import GLib  # noqa: E402

from core import link_deljenje, link_dostop, link_e2e, link_hub, link_hub_streznik, link_iskanje, link_krog, link_mesh, link_seja, link_tls  # noqa: E402
from core import odlozisce_varuh  # noqa: E402


def _izvedi_js(pogled, koda: str) -> None:
    """JavaScript v strani (WebKitGTK 6.0)."""
    pogled.evaluate_javascript(koda, -1, None, None, None, None, None)


def _js_vrednost(rezultat):
    """Vrednost sporocila skripte (WebKitGTK 6.0 da JSC.Value)."""
    return rezultat


def _obmocje_zaslona(okno=None):
    """Delovna povrsina (brez pulta) zaslona, na katerem je okno, sicer glavnega zaslona; ali None. GTK4 nima glavnega
    zaslona ne get_workarea (ta je samo na X11 v GdkX11)."""
    zaslon = Gdk.Display.get_default()
    if zaslon is None:
        return None
    povrsina = okno.get_surface() if okno is not None else None
    monitor = zaslon.get_monitor_at_surface(povrsina) if povrsina is not None else None
    if monitor is None:
        monitorji = zaslon.get_monitors()
        monitor = monitorji.get_item(0) if monitorji.get_n_items() else None
    if monitor is None:
        return None
    try:
        gi.require_version("GdkX11", "4.0")
        from gi.repository import GdkX11
        if isinstance(monitor, GdkX11.X11Monitor):
            return monitor.get_workarea()
    except Exception:  # noqa: BLE001 - Wayland ali brez GdkX11
        pass
    return monitor.get_geometry()


#: Ena vrsta posiljanja na proces (SafeerLink.posiljanje_datotek).
_POSILJANJE_ZAKLEP = threading.Lock()
#: Link, ki pokaze obvestilo, ko nas druga naprava v krogu zaradi svojih virov ne sprejme (core/link_viri.py) - en na
#: proces (Safeer OS in Control tecejo v istem procesu; obvestilo naj bo eno).
_OBVESCA_O_VIRIH: list = []


def _vprasaj(stars, naslov: str, besedilo: str, gumbi, ob_odgovoru=None, preklic: int = -1, privzeto: int = -1) -> None:
    """Nemodalno obvestilo z gumbi; ob_odgovoru(indeks gumba ali -1). preklic: gumb, ki velja ob Esc (privzeto
    zadnji). privzeto: gumb s fokusom (in Enter) - privzeto isti kot preklic, torej varna izbira. Gtk.AlertDialog (GTK4).

    Pregled 18. 10. 2026 (daljinec na televizorju): brez privzetega gumba je GTK fokus dal PRVEMU gumbu - v sporocilu s
    povezavo »Kopiraj«, en pritisk na V redu je izbral tisto, cesar uporabnik ni zelel. Izmerjeno v Xvfb (GTK 4.14)."""
    d = Gtk.AlertDialog()
    d.set_message(naslov)
    if besedilo:
        d.set_detail(besedilo)
    d.set_buttons(list(gumbi))
    d.set_modal(False)
    varen = preklic if preklic >= 0 else len(gumbi) - 1
    d.set_cancel_button(varen)
    d.set_default_button(privzeto if 0 <= privzeto < len(gumbi) else varen)

    def koncano(dialog, rezultat, *_a):
        try:
            i = dialog.choose_finish(rezultat)
        except Exception:  # noqa: BLE001 - zaprto brez izbire
            i = -1
        if ob_odgovoru is not None:
            ob_odgovoru(i)
    d.choose(stars, None, koncano)


def _v_odlozisce(besedilo: str) -> None:
    Gdk.Display.get_default().get_clipboard().set(besedilo)


def _izberi_poti(stars, naslov: str, gumb: str, mape: bool, ob_izbiri, vec: bool = False) -> None:
    """Izbira datoteke (ena; z `vec` lahko vec) ali map (lahko vec); ob_izbiri(seznam poti) samo, ce je uporabnik kaj
    izbral. Gtk.FileDialog (GTK4, asinhrono)."""
    d = Gtk.FileDialog(title=naslov, accept_label=gumb, modal=True)

    def koncano(dialog, rezultat, *_a):
        try:
            if mape or vec:
                seznam = (dialog.select_multiple_folders_finish(rezultat) if mape
                          else dialog.open_multiple_finish(rezultat))
                poti = [seznam.get_item(i).get_path() for i in range(seznam.get_n_items())] if seznam else []
            else:
                datoteka = dialog.open_finish(rezultat)
                poti = [datoteka.get_path()] if datoteka is not None else []
        except Exception:  # noqa: BLE001 - preklicano
            return
        poti = [p for p in poti if p]
        if poti:
            ob_izbiri(poti)
    if mape:
        d.select_multiple_folders(stars, None, koncano)
    elif vec:
        d.open_multiple(stars, None, koncano)
    else:
        d.open(stars, None, koncano)


def _agent_na_voljo() -> bool:
    try:
        from core.agent.razumevanje import naslov_modela
        return bool(naslov_modela())
    except Exception:  # noqa: BLE001
        return False


def _lina_namescena() -> bool:
    try:
        from core import linin_zaslon
        return linin_zaslon.namescena()
    except Exception:  # noqa: BLE001 - brez Line zmoznosti ni
        return False


def _podaljsek_mozen() -> bool:
    try:
        from core import link_zaslon
        return link_zaslon.podaljsek_mozen()
    except Exception:  # noqa: BLE001 - brez Safeer OS ali evdi zmoznosti ni
        return False


def _magnet_na_voljo() -> bool:
    """Ali ta racunalnik zna odpreti magnet povezavo z druge naprave (Safeer OS je namescen)."""
    from core import link_daljinec
    return bool(link_daljinec._safeer_os())


def _kljuci_na_voljo() -> bool:
    """Ali ta Control usklajuje kljuce in dodatke v ozjem krogu (storitev je nastavljena, Safeer OS je namescen)."""
    from core import uskladitev_kljucev
    return uskladitev_kljucev.storitev() is not None


def secrets_token() -> str:
    import secrets
    return secrets.token_urlsafe(9)


def _kdo_ne_izve(naslov: str, povezava, naprave: List[dict]) -> bool:
    """Ali kateri drug clan kroga za odhod te naprave ne bo izvedel. Tuje sredisce odhod hrani in ga pove pozneje; lastno
    (127.0.0.1, ob odjavi ga ustavimo) ali nobeno ga pove samo temu, kdor je ta hip povezan."""
    if naslov and not naslov.startswith("wss://127.0.0.1:"):
        return False
    try:
        k = link_krog.krog()
        povezane = naprave if naslov and povezava is not None and povezava.aktivna else []
        znani = {(k.clan_za_id(str(n.get("id") or "")) or {}).get("kljuc") for n in povezane}
        znani.add(link_krog.javni_kljuc_b64())
        return any(k.clan(i) is not None and c.get("kljuc") not in znani for i, c in list(k.clani.items()))
    except Exception:  # noqa: BLE001 - dvom: povemo, da morda niso izvedeli
        return True


def _zdruzi_sorodne_naprave(naprave: List[dict]) -> List[dict]:
    """Zdruzi vnose iste fizicne naprave v seznamu Linka.

    Naprava z vec vlogami na istem kljucu (npr. tablica ima svoj Safeer OS in svoj
    zaslon, racunalnik ima brskalnik in Safeer Control) dobi vec id-jev, hub pa jih
    oznaci z istim poljem "naprava" (device_id iz kljuca, HubStreznik.naprava_iz_kljuca).
    Brez zdruzevanja tu bi uporabnik v seznamu videl dve "napravi", ceprav je fizicno
    ena - enak popravek, kot ga ima Android (LinkOdjemalec.drugeZaPrikaz, docs/LINK-CORE.md
    poglavje 10). Naprava brez kljuca v krogu (staro ali nezaupano) polja nima in ostane
    v seznamu, kot je bila; med vec sorodniki ostane tisti z vec zmoznostmi.
    """
    najboljsi: Dict[str, dict] = {}
    for n in naprave:
        kljuc = n.get("naprava") or ""
        if kljuc and (kljuc not in najboljsi
                      or len(n.get("zmoznosti") or []) > len(najboljsi[kljuc].get("zmoznosti") or [])):
            najboljsi[kljuc] = n
    koncni: List[dict] = []
    videno = set()
    for n in naprave:
        kljuc = n.get("naprava") or ""
        if not kljuc:
            koncni.append(n)
            continue
        if kljuc in videno:
            continue
        videno.add(kljuc)
        koncni.append(najboljsi[kljuc])
    return koncni


def _dostop_naprave(id_naprave: str) -> dict:
    """{"dostop": crke, "jaz": ali je to ta racunalnik, "dom": ali sme do domace mape} za seznam naprav; napaka ne sme
    podreti seznama. »dom« false pri d+z: zapis iz prejsnje razlicice - okno ponudi »Dovoli domaco mapo«."""
    try:
        return {"dostop": link_dostop.v_niz(link_dostop.zmoznosti(id_naprave)),
                "jaz": bool(link_dostop.je_ta_naprava(id_naprave)),
                "dom": bool(link_dostop.sme_domaco_mapo(id_naprave))}
    except Exception:  # noqa: BLE001
        return {"dostop": "", "jaz": False, "dom": False}


def _ime_v_krogu(id_naprave: str) -> str:
    """Ime, pod katerim napravo pozna NAS krog (ne tisto, ki ga oglasi sosed): z njim se potrdi »Odstrani«."""
    try:
        return str((link_krog.krog().clan_za_id(id_naprave) or {}).get("ime") or "")
    except Exception:  # noqa: BLE001 - brez imena pokaze potrditev id
        return ""


def _prosnja_iz_odgovora(telo: dict) -> dict:
    """Stanje prosnje za dostop iz odgovora druge naprave (core/link_dostop: access_request, capability) - samo znane
    vrednosti, da vmesnik ne pokaze karkoli, kar napravi pride na misel."""
    if not isinstance(telo, dict):
        return {}
    stanje = telo.get("access_request")
    if not isinstance(stanje, str) and isinstance(telo.get("data"), dict):
        stanje = telo["data"].get("access_request")
    if stanje not in ("pending", "declined", "none"):
        return {}
    zmoznost = telo.get("capability")
    if not isinstance(zmoznost, str) and isinstance(telo.get("data"), dict):
        zmoznost = telo["data"].get("capability")
    return {"access_request": stanje, "capability": zmoznost if zmoznost in ("d", "p", "v", "z", "*") else ""}


#: Ukazi samo za branje: ce naprava do polovice roka ne odgovori (ali sredisce javi "ni_poti"), jih ukaz_pocakaj
#: enkrat poslje znova - pot se je medtem morda obnovila (tablica, 17. 10. 2026). Drugih ukazov ne ponavljamo.
PONOVLJIVI_UKAZI = frozenset({"apps.list", "files.list", "play.state", "host.info"})
#: Po "ni_poti" toliko pocakamo, da Mesh soseda poklice znova (zbudi se po 2 s), preden ukaz ponovimo.
PONOVI_PO_NI_POTI_S = 4.0

KATEGORIJA_ZAZNAMKI = "bookmarks"

#: Zeton mostu safeerLink (drugi neodvisni pregled, 19. 10. 2026). WebKit da window.webkit.messageHandlers VSEM okvirjem
#: strani, sporocilu pa ne doda okvirja - okvir drugega izvora na strani Linka bi lahko seznanil napravo, odobril kodo,
#: delil mapo ali zaslon. Zeton je samo v zaprtju MOST_JS, ki ga dobi le glavni okvir (TOP_FRAME); _na_sporocilo zavrne
#: vsako sporocilo brez njega. Okvir ISTEGA izvora (in XSS v glavnem okvirju) bi lahko klical window.SafeerLink
#: neposredno - stran Linka je lokalna (assets/link, politika navigacije) in okvirjev nima. Preizkus v pravem WebKitu:
#: tests/test_link_most_zivo.py. Zeton je nov ob vsakem zagonu procesa, nikoli na disku ali v dnevniku.
def naslov_v_korenu(naslov: str, koren_pot: str) -> bool:
    """Obrambno varovalo navigacije Link pogleda: True samo za file:// naslov ZNOTRAJ imenika
    koren_pot (kanonicno). Gol startswith spusti sosednje ime (assets/link-xxx) in .. izhod
    (assets/link/../../...), zato normaliziramo pot in zahtevamo mejo imenika - sicer bi
    napadalcev lokalni dokument dobil window.SafeerLink z veljavnim zetonom."""
    import os
    from urllib.parse import urlsplit, unquote
    if not isinstance(naslov, str) or not naslov.startswith("file://"):
        return False
    try:
        pot = unquote(urlsplit(naslov).path)
    except Exception:
        return False
    if not pot:
        return False
    koren = os.path.normpath(koren_pot)
    realna = os.path.normpath(pot)
    return realna == koren or realna.startswith(koren + os.sep)


ZETON_MOSTU = secrets.token_urlsafe(32)

# Skripta, ki v strani naredi window.SafeerLink. Sinhroni bralci berejo stanje, ki
# ga program vstavi vnaprej; dejanja gredo v program.
MOST_JS = """
(function () {
  "use strict";
  if (window.SafeerLink) return;
  var zeton = "__ZETON__";
  // Izvirnike vzamemo ob zacetku dokumenta, pred skriptami strani, in zeton nikoli ne damo v predmet (napadalski
  // pregled 5. 11. 2026): JSON.stringify({... t: zeton}) ob klicu je zeton dal vsakomur, ki prepise JSON.stringify
  // ali doda Object.prototype.toJSON. Sporocilo je niz, sestavljen iz nizov; "use strict" zapre .caller/.arguments.
  var vNiz = JSON.stringify, uporabi = Reflect.apply;
  var rokovalnik = null, oddaj = null;
  try { rokovalnik = window.webkit.messageHandlers.safeerLink; oddaj = rokovalnik.postMessage; } catch (e) {}
  function json(v) { var s = uporabi(vNiz, JSON, [v]); return typeof s === "string" ? s : "null"; }
  window.__safeerLink = window.__safeerLink || {
    stanje: {"znan": false, "seznanjen": false},
    naprave: [],
    stran: {"url": "", "naslov": "", "posljiva": false},
    sinhronizacija: {"zaznamki": {"vklopljena": false, "stevilo": 0}},
    konzola: "",
    jezik: "",
    deljenje: {"tece": false, "cilj": "", "ime": "", "napaka": ""}
  };
  function poslji(metoda, argumenti) {
    try {
      if (oddaj) {
        uporabi(oddaj, rokovalnik, ['{"m":' + json(metoda) + ',"a":' + json(argumenti || []) + ',"t":"' + zeton + '"}']);
      }
    } catch (e) {}
  }
  window.SafeerLink = {
    jeTelevizor: function () { return false; },
    stanje: function () { return JSON.stringify(window.__safeerLink.stanje); },
    naprave: function () { return JSON.stringify(window.__safeerLink.naprave); },
    trenutnaStranJson: function () { return JSON.stringify(window.__safeerLink.stran); },
    sinhronizacijaStanje: function () { return JSON.stringify(window.__safeerLink.sinhronizacija); },
    naslovKonzole: function () { return window.__safeerLink.konzola; },
    jezik: function () { return (window.__safeerLink && window.__safeerLink.jezik) || window.__safeerLinkJezik || ""; },
    potrdiNovNaslov: function () { poslji("potrdiNovNaslov"); },
    pozabiNapravo: function () { poslji("pozabiNapravo"); },
    poisciHub: function () { poslji("poisciHub"); },
    seznani: function () { poslji("seznani"); },
    potrdiKodo: function (koda) { poslji("potrdiKodo", [String(koda || "")]); },
    odobriKodo: function (koda) { poslji("odobriKodo", [String(koda || "")]); },
    prekiniSeznanitev: function () { poslji("prekiniSeznanitev"); },
    zacniQr: function () { poslji("zacniQr"); },
    prekiniQr: function () { poslji("prekiniQr"); },
    nadaljujBrezPovezave: function () { poslji("nadaljujBrezPovezave"); },
    nastaviZaupanje: function (vklop) { poslji("nastaviZaupanje", [!!vklop]); },
    zacniVabilo: function () { poslji("zacniVabilo"); },
    prekiniVabilo: function () { poslji("prekiniVabilo"); },
    poveziNaprave: function () { poslji("poveziNaprave"); },
    poveziSe: function () { poslji("poveziSe"); },
    posljiTrenutno: function (id) { poslji("posljiTrenutno", [id]); },
    poslji: function (id, url, naslov) { poslji("poslji", [id, url, naslov]); },
    nadzor: function (id, ukaz, vrednost) { poslji("nadzor", [id, ukaz, vrednost]); },
    ukaz: function (id, dejanje, parametri, ref) { poslji("ukaz", [id, dejanje, String(parametri || "{}"), String(ref || "")]); },
    dodajDeljenoMapo: function () { poslji("dodajDeljenoMapo", []); },
    odstraniDeljenoMapo: function (i) { poslji("odstraniDeljenoMapo", [i]); },
    deliStandardneMape: function () { poslji("deliStandardneMape", []); },
    znaGovor: function () { return false; },
    lahkoVOspredje: function () { return true; },
    dovoliOspredje: function () {},
    poslusaj: function (jezik) {},
    nehajPoslusati: function () {},
    posljiBesedilo: function (id, besedilo) { poslji("posljiBesedilo", [id, String(besedilo || "")]); },
    izberiDatoteko: function (id) { poslji("izberiDatoteko", [id]); },
    // Datoteke, spuscene na napravo v seznamu (poti pove GTK ob vstopu vlecenja, ne stran): samo GTK4.
    znaSpust: function () { return !!window.__safeerLinkSpust; },
    posljiSpuscene: function (id) { poslji("posljiSpuscene", [id]); },
    zacniDeljenjeZaslona: function (id, ime) { poslji("zacniDeljenjeZaslona", [id, String(ime || "")]); },
    upravljajRacunalnik: function (id) { poslji("upravljajRacunalnik", [id]); },
    koncajDeljenjeZaslona: function () { poslji("koncajDeljenjeZaslona"); },
    deljenjeZaslonaStanje: function () { return JSON.stringify(window.__safeerLink.deljenje || {tece: false}); },
    globalLinkStanje: function () { return JSON.stringify(window.__safeerLink.globalLink || null); },
    // Viri racunalnika (core/link_viri.py): kdaj ta naprava ali druga v krogu clana ni sprejela zaradi virov.
    viriStanje: function () { return JSON.stringify(window.__safeerLink.viri || null); },
    nastaviNeposredno: function (vklop) { poslji("nastaviNeposredno", [!!vklop]); },
    // »Pomagaj drugim napravam v Linku pri povezavi« (core/link_mesh.pomaga_pri_povezavi).
    pomocStanje: function () { return JSON.stringify(window.__safeerLink.pomoc || null); },
    nastaviPomoc: function (vklop) { poslji("nastaviPomoc", [!!vklop]); },
    preimenujNapravo: function (id, ime) { poslji("preimenujNapravo", [id, String(ime || "")]); },
    odstraniNapravo: function (id) { poslji("odstraniNapravo", [id]); },
    // Clani kroga, ki zdaj niso povezani: odstraniti mora biti mogoce tudi ugasnjeno (izgubljeno) napravo.
    krogNedosegljive: function () { return JSON.stringify(window.__safeerLink.nedosegljive || []); },
    // Dejanje stikala (zmoznost, vklop) - nabor `crke` je samo za starejse mostove (pregled 38, O1).
    nastaviDostop: function (id, crke, zmoznost, vklop) {
      poslji("nastaviDostop", [id, String(crke || ""), String(zmoznost || ""), vklop === true]);
    },
    dovoliDomacoMapo: function (id) { poslji("dovoliDomacoMapo", [id]); },
    vzdevki: function () { return JSON.stringify(window.__safeerLink.vzdevki || {}); },
    shraniVzdevek: function (id, ime) {
      var v = window.__safeerLink.vzdevki || {};
      if (ime) v[id] = String(ime); else delete v[id];
      window.__safeerLink.vzdevki = v;
      poslji("shraniVzdevek", [id, String(ime || "")]);
    },
    nastaviSinhronizacijo: function (vklop) { poslji("nastaviSinhronizacijo", [!!vklop]); },
    odpri: function (url) { poslji("odpri", [url]); },
    zapri: function () { poslji("zapri"); }
  };
})();
""".replace("__ZETON__", ZETON_MOSTU)


#: Sredisce ne seznani naprave, ki je ze v krogu (link_hub.ID_ZASEDEN); besedilo za dnevnik - stran prevede po kodi.
BESEDILO_ID_ZASEDEN = ("Naprava je že v Safeer Linku. Povezala se bo sama s svojim ključem; če jo želiš seznaniti "
                       "znova, jo najprej odstrani iz Linka na drugi napravi.")


def _kljuc_clana_kroga(kljuc: str) -> bool:
    """Ali je javni kljuc (iz potrdila sredisca) kljuc veljavnega clana nasega kroga zaupanja."""
    try:
        k = link_krog.krog()
        with k._zaklep:
            return any(k._veljaven(c) and link_tls.isti(kljuc, c.get("kljuc") or "") for c in k.clani.values())
    except Exception:  # noqa: BLE001
        return False


def _velikost_tovora(telo: dict) -> int:
    """Velikost iz share.file (-1, ce je ni ali ni stevilo): prejem jo preveri proti prostemu prostoru pred prevzemom."""
    try:
        v = int(telo.get("size", -1))
    except (TypeError, ValueError):
        return -1
    return v if v >= 0 else -1


def zeton_velja(sporocilo) -> bool:
    """Sporocilo mostu safeerLink je iz glavnega okvirja strani Linka (MOST_JS), ne iz vgrajenega okvirja.
    Primerjamo bajte: compare_digest(str, str) za niz z ne-ASCII znakom vrze TypeError (okvir strani ga lahko poslje)."""
    if not isinstance(sporocilo, dict):
        return False
    return hmac.compare_digest(str(sporocilo.get("t") or "").encode("utf-8", "surrogatepass"),
                               ZETON_MOSTU.encode("utf-8"))


class SafeerLink:
    """Okno Safeer Linka in ves pogovor s Hubom."""

    _odjav = 0
    _gosti_vpisan = -1
    _zaklep_gostitelja = threading.Lock()     # en sam HubGostitelj tudi ob socasnih klicih

    def __init__(self, starsevsko: Optional[Gtk.Window], config,
                 trenutna_stran: Callable[[], Dict[str, str]],
                 odpri_naslov: Callable[[str], None],
                 koren_programa: str,
                 dovoli_potrdilo: Optional[Callable[[str, str], None]] = None,
                 nastavitve: Optional[link_hub.Nastavitve] = None,
                 identiteta: Optional[Tuple[str, str]] = None,
                 control: bool = False,
                 ob_zaprtju: Optional[Callable[[], None]] = None,
                 zapri_deljeni_zaslon: Optional[Callable[[], None]] = None,
                 odpri_oddaljeni_zaslon: Optional[Callable[[str], dict]] = None,
                 odpri_zaslon: Optional[Callable[[str], None]] = None) -> None:
        self.starsevsko = starsevsko
        # Safeer Control: ista stran in isti Link, a brez brskalnika (svoja identiteta in shramba,
        # okno je glavno okno programa, prejete strani odpre sistemski brskalnik).
        self.control = control
        self.ob_zaprtju = ob_zaprtju
        self.zapri_deljeni_zaslon = zapri_deljeni_zaslon
        self.odpri_oddaljeni_zaslon = odpri_oddaljeni_zaslon
        # Kdo odpre stran gledalca deljenega zaslona (Safeer Control: svoje okno). Brez tega jo odpre odpri_naslov.
        self.odpri_zaslon = odpri_zaslon
        self._identiteta = identiteta
        self.config = config
        self.trenutna_stran = trenutna_stran
        self.odpri_naslov = odpri_naslov
        self.koren = koren_programa
        # Brskalnik naj Hubovo samopodpisano potrdilo sprejme za stran gledalca zaslona
        # (pem, gostitelj). Brez tega WebKit stran s Huba zavrne.
        self.dovoli_potrdilo = dovoli_potrdilo
        self._prijavi_obvestila_virov()
        self.deljenje_zaslona: Optional[link_deljenje.DeljenjeZaslona] = None
        # Naprava, katere zaslon trenutno gledamo (share.screen start): kam gredo dotik in tipke
        # iz okna gledalca (Safeer Vnos na tablici). Prazno, ko ne gledamo nicesar.
        self.gledani_zaslon: str = ""
        self.gledani_zaslon_id: str = ""
        self.ob_odzivu_vnosa: Optional[Callable[[dict], None]] = None
        # Safeer Control: deljene mape za televizor (core/link_datoteke.Datoteke); brskalnik jih nima.
        self.datoteke = None
        self.programi = None
        self.zaslon = None
        # Odvzem dostopa (okno, umik iz kroga, odjava) takoj konca, kar za napravo tece (_ob_odvzemu_dostopa).
        link_dostop.ob_odvzemu(self._ob_odvzemu_dostopa)
        # Safeer Control: kaj racunalnik predvaja, za »Nadaljuj z druge naprave« (core/link_predvajanje.Predvajanje).
        self.predvajanje = None
        # Safeer Control: zvok racunalnika na napravi v Linku (core/link_zvok.ZvokNaNapravo).
        self.zvok = None
        # Ukazi drugim napravam, na katere kdo caka (Safeer OS prek D-Bus): ref -> (Event, odgovor).
        self._cakajoci: Dict[str, list] = {}
        #: Safeer Chat: potrditve sredisca po id-ju sporocila in naprave, ki znajo klepet.
        self._klepet_cakajoci: Dict[str, list] = {}
        self.naprave_klepeta: List[dict] = []
        self._sporocila = None
        # Posiljanje datotek (core/link_posiljanje) in prejem (core/link_prejem): ena vrsta za stran, Datoteke in Nemo.
        self._posiljanje = None
        self._prejem = None
        # Poti datotek, ki jih uporabnik vlece v okno Linka (Gdk.Drop ob vstopu vlecenja): spust na napravo jih poslje.
        self._vleceno_kontekst = None
        self._vlecene_poti: List[str] = []

        self.nastavitve = nastavitve if nastavitve is not None else link_hub.Nastavitve()
        self.povezava: Optional[link_hub.Povezava] = None
        self.naprave: List[dict] = []
        # Vsi vnosi sredisca pred zdruzevanjem sorodnih: Safeer Internet Gateway cilja tocno tisti id, ki deli internet.
        self.naprave_vse: List[dict] = []
        # Safeer Control: internet prek telefona (core/link_internet.py, core/link_internet_posrednik.py).
        self.internet = None
        self.internet_upravitelj = None
        self.okno: Optional[Gtk.Window] = None
        self.pogled: Optional[WebKit2.WebView] = None
        self._seznanjanje = False
        # Odprta prijava na Hubu (pair_id, hub_id, odtis); caka na vnos kode.
        self._prijava: Optional[dict] = None
        self._odjav = 0                 # prijava, ki je tekla ob odjavi, svojega izida ne sme shraniti
        self._gosti_vpisan = -1         # za katero stevilko odjave je _gosti_po_vpisu ze zagnal svoj Hub
        # Prijava s QR kodo (prijavno okno Safeer Control / Safeer OS): odprta koda in rod - nova koda
        # ali zaprto okno povecata rod, da nit, ki caka na potrditev, sama odneha.
        self._qr: Optional[dict] = None
        #: Ista prijava pri drugih Hubih (koda naprave, glej _prijave_kode_drugje): [(naslov, prijava)].
        self._qr_dodatne: list = []
        self._qr_rod = 0
        # »Nadaljuj brez povezave naprav« v prijavnem oknu (Safeer Control odpre Safeer OS na tem racunalniku).
        self.ob_brez_povezave: Optional[Callable[[], None]] = None
        # Naslov, ki se je javil namesto potrjenega; caka na en uporabnikov dotik.
        self._predlagani_naslov = ""
        # Da iskanje po neuspeli povezavi ne tece v krogu.
        self._po_neuspehu = False
        # Povezovanje sprozi vec poti (nalozena stran, iskanje, seznanitev,
        # vklop sinhronizacije). Brez kljucavnice nastaneta dve povezavi hkrati
        # in Hub vidi napravo dvakrat.
        self._zaklep_povezave = threading.Lock()
        self._dovoljeni_koren = ""
        # Kdor Link gosti brez okna (Safeer Control v pladnju), zeli vedeti, ali je povezan.
        self.ob_povezavi: Optional[Callable[[bool], None]] = None
        # »Zaupaj temu racunalniku« v prijavnem oknu (core/link_seja.py): privzeto ne - racunalnik lahko
        # uporablja vec ljudi, zato povezava brez zaupanja velja samo do konca te prijave.
        self._zaupaj_ob_prijavi = False
        # »Poveži novo napravo«: odprto vabilo in rod (nova koda ali preklic ga povecata).
        self._vabilo: Optional[dict] = None
        self._vabilo_rod = 0
        # Klic ob uspesni prijavi (Safeer Control: prijavno okno iz Safeer OS se zapre in vrne v Safeer OS).
        self.ob_seznanitvi: Optional[Callable[[], None]] = None
        # Koda za stran, ko se nalozi (npr. Safeer OS odpre »Poveži novo napravo«).
        self.ob_nalozitvi_js = ""
        # Nova prijava v racunalnik: kar je veljalo samo za prejsnjo (nezaupana povezava, »brez
        # povezave«), odpade - prijavno okno se pokaze znova. Nezaupan racunalnik ob tem zapusti tudi
        # sredisce, da njegov zeton ne ostane veljaven.
        try:
            prej = dict(self.nastavitve.podatki)
            if link_seja.pocisti(self.nastavitve.podatki):
                self.nastavitve.shrani()
                if prej.get("control_token") and not self.nastavitve.get("control_token") and prej.get("hub_url"):
                    self._v_ozadju(lambda: link_hub.odidi(str(prej["hub_url"]), str(prej["control_token"]),
                                                          str(prej.get("hub_fp") or "")))
        except Exception as e:  # noqa: BLE001
            print(f"[SafeerLink] Seje ni bilo mogoče preveriti: {e}")

    # ------------------------------------------------------------------
    # Stanje
    # ------------------------------------------------------------------

    def _hub(self) -> str:
        return str(self.nastavitve.get("hub_url", "") or "")

    def _id(self) -> str:
        return self._identiteta[0] if self._identiteta else link_hub.id_naprave()

    def _ime(self) -> str:
        if self._identiteta:
            return self._identiteta[1]
        return "Safeer (" + link_hub._ime_naprave().split(".")[0] + ")"

    def _zeton(self) -> Optional[str]:
        z = self.nastavitve.get("control_token")
        return z if isinstance(z, str) and z else None

    def _odtis(self) -> Optional[str]:
        """Odtis Hubovega potrdila, pripet ob seznanitvi. Brez njega se ne povezemo."""
        o = self.nastavitve.get("hub_fp")
        return o if isinstance(o, str) and o else None

    def _stanje(self) -> dict:
        return {
            "hub": self._hub(),
            "znan": bool(self._hub()),
            # Seznanjena je naprava z zetonom IN odtisom Hubovega potrdila; stara
            # seznanitev brez odtisa (pred TLS) ne velja vec - stran ponudi novo.
            "seznanjen": self._zeton() is not None and self._odtis() is not None,
            "naprava": self._ime(),
            "id": self._id(),
            "control": self.control,
            # V krogu zaupanja (prijava s podpisom, brez zetona): prijavnega okna ne potrebuje.
            "vKrogu": self._v_krogu(),
            # Clan kroga, ki sredisce se isce: stran pokaze »Povezujem«, ne prijavnega okna.
            "clanKroga": self._clan_kroga(),
            "brezPovezave": self.ob_brez_povezave is not None,
            # Uporabnik je v prijavnem oknu izbral »Nadaljuj brez povezave naprav«: okno se ne vsiljuje vec,
            # naprave pa lahko poveze kadarkoli (»Poveži naprave«).
            "brezPovezaveIzbrano": link_seja.brez_v_seji(self.nastavitve.podatki),
            # Zaupan racunalnik ostane povezan tudi po odjavi; nezaupan le do konca te prijave.
            "zaupana": self._zaupana(),
            "zaupajOkno": self._zaupaj_ob_prijavi,
            "deljeneMape": self._deljene_mape(),
            "standardneDeljene": self._standardne_deljene(),
        }

    def _zaupana(self) -> bool:
        return link_seja.zaupana(self.nastavitve.podatki)

    def _clan_kroga(self) -> bool:
        """Kljuc te naprave je v krogu zaupanja (ne glede na to, ali trenutno sredisce poznamo)."""
        try:
            return self._zaupana() and bool(link_krog.lahko_s_podpisom(self._id()))
        except Exception:
            return False

    def _v_krogu(self) -> bool:
        try:
            return self._zaupana() and bool(self._odtis()) and link_krog.lahko_s_podpisom(self._id())
        except Exception:
            return False

    def _deljene_mape(self) -> list:
        """Deljene mape za stran: ime in pot (stran pot le izpise, nikamor je ne poslje)."""
        if self.datoteke is None:
            return []
        dom = os.path.expanduser("~")
        return [{"ime": os.path.basename(p) or p, "pot": ("~" + p[len(dom):]) if p.startswith(dom + os.sep) else p}
                for p in self.datoteke.poti()]

    @staticmethod
    def _standardne_mape() -> List[str]:
        """Videi, Glasba, Slike tega uporabnika (XDG), kolikor jih obstaja."""
        mape = []
        for vrsta in (GLib.UserDirectory.DIRECTORY_VIDEOS, GLib.UserDirectory.DIRECTORY_MUSIC,
                      GLib.UserDirectory.DIRECTORY_PICTURES):
            try:
                p = GLib.get_user_special_dir(vrsta)
            except Exception:
                p = None
            if p and os.path.isdir(p) and os.path.realpath(p) != os.path.realpath(os.path.expanduser("~")):
                mape.append(p)
        return mape

    def _standardne_deljene(self) -> bool:
        if self.datoteke is None:
            return True
        std = [os.path.realpath(p) for p in self._standardne_mape()]
        return not std or all(p in self.datoteke.poti() for p in std)

    def _odziv_mape(self) -> None:
        self._odziv("deljeneMape", {"mape": self._deljene_mape(), "standardne": self._standardne_deljene()})

    def _deli_standardne_mape(self) -> None:
        if self.datoteke is None:
            return
        self.datoteke.nastavi(self.datoteke.poti() + self._standardne_mape())
        self._odziv_mape()

    def _sinhronizacija(self) -> dict:
        try:
            portali = self.config.get_portals() or []
        except Exception:
            portali = []
        return {
            "zaznamki": {
                "vklopljena": bool(self.nastavitve.get("sync_bookmarks", False)),
                "stevilo": len(portali),
            }
        }

    def _stran(self) -> dict:
        try:
            podatki = self.trenutna_stran() or {}
        except Exception:
            podatki = {}
        url = str(podatki.get("url", "") or "")
        posljiva = url.startswith("http://") or url.startswith("https://")
        return {"url": url, "naslov": str(podatki.get("naslov", "") or ""), "posljiva": posljiva}

    def _jezik(self) -> str:
        """Jezik, ki ga ima uporabnik v brskalniku -- stran govori v njem.

        Najprej vprasamo brskalnikovo nastavitev, sicer okolje (LANG). Vrnemo samo
        dvocrkovno oznako; stran zna slovensko in anglesko, drugo pade na anglesko.
        """
        oznaka = ""
        try:
            oznaka = str(self.config.get("ui_language", "") or "")
        except Exception:
            oznaka = ""
        if not oznaka:
            for kljuc in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
                vrednost = os.environ.get(kljuc, "")
                if vrednost:
                    oznaka = vrednost
                    break
        oznaka = oznaka.replace("-", "_").split(".")[0].split("_")[0].strip().lower()
        return oznaka[:2]

    def _konzola(self) -> str:
        hub = self._hub()
        if not hub:
            return ""
        return link_hub._osnova(hub) + "/console"

    # ------------------------------------------------------------------
    # Okno
    # ------------------------------------------------------------------

    def pokazi(self) -> None:
        if self.okno is not None:
            self.okno.present()
            return

        upravitelj = WebKit2.UserContentManager()
        upravitelj.register_script_message_handler("safeerLink", None)
        upravitelj.connect("script-message-received::safeerLink", self._na_sporocilo)
        # Jezik mora biti znan ze ob nalaganju strani: link.js ga prebere enkrat, stanje
        # (window.__safeerLink) pa pride sele po nalaganju - prej je stran padla na navigator.language
        # (WebKit: en-US) in Control je govoril anglesko tudi v slovenski seji.
        upravitelj.add_script(WebKit2.UserScript(
            "window.__safeerLinkJezik = " + json.dumps(self._jezik()) + ";\n"
            + "window.__safeerLinkSpust = true;\n" + MOST_JS,
            WebKit2.UserContentInjectedFrames.TOP_FRAME,
            WebKit2.UserScriptInjectionTime.START,
            None, None,
        ))
        odlozisce_varuh.dodaj(WebKit2, upravitelj)

        pogled = WebKit2.WebView(user_content_manager=upravitelj)
        nastavitve = pogled.get_settings()
        nastavitve.set_property("enable-javascript", True)
        nastavitve.set_property("enable-developer-extras", False)
        # Stran je nasa in ne potrebuje omrezja; vse gre skozi most.
        nastavitve.set_property("enable-webgl", False)
        # Pisava je nasa: privzeta velikost in najmanjsa velikost iz sistema oz. brskalnika ne
        # smeta spremeniti postavitve (stran ima vse velikosti dolocene v link.css).
        try:
            nastavitve.set_property("default-font-size", 16)
            nastavitve.set_property("default-monospace-font-size", 13)
            nastavitve.set_property("minimum-font-size", 0)
        except Exception:
            pass
        pogled.set_background_color(_barva(0x0b, 0x10, 0x17))
        pogled.set_zoom_level(1.0)
        # Datoteke iz Nema, spuscene na napravo: WebKitGTK strani poti ne pove, GTK jih pove ob vstopu vlecenja
        # (isti nacin kot Datoteke v Safeer OS, safeer_os._na_vlecene_podatke). Spust ostane WebKitu.
        vlecenje = Gtk.DropControllerMotion()
        vlecenje.connect("enter", lambda k, *_a: self._na_vlecene_datoteke(k.get_drop()))
        pogled.add_controller(vlecenje)

        okno = Gtk.Window(title="Safeer Control" if self.control else "Safeer Link")
        # Samostojna aplikacija (Control) ima levi meni z razdelki, zato sirse okno.
        if self.control:
            # Samostojna aplikacija: veliko okno (prijavno okno Safeer OS ima prostor za QR in kodo),
            # a nikoli vecje od zaslona.
            sirina, visina = 1440, 960
            try:
                obmocje = _obmocje_zaslona()
                sirina = min(sirina, int(obmocje.width * 0.92))
                visina = min(visina, int(obmocje.height * 0.92))
            except Exception:
                pass
            okno.set_default_size(sirina, visina)    # polozaj doloci upravljalnik oken (Muffin: na sredino)
        else:
            okno.set_default_size(560, 760)
        if self.control:
            # GTK4 nima set_wmclass: WM_CLASS zapisemo sami (core/x11.py) - tudi v procesu Safeer OS ima Control
            # svojo skupino in ikono v pultu (StartupWMClass=safeer-control).
            from core import x11
            x11.nastavi_razred(okno, "safeer-control", "Safeer Control")
            okno.set_icon_name("safeer-control")
        if self.starsevsko is not None:
            okno.set_transient_for(self.starsevsko)
        okno.set_child(pogled)
        # GTK4 sporoci »destroy« sele, ko okna nihce vec ne drzi (self.okno ga drzi): zaprtje ujamemo ob
        # close-request (krizec ali okno.close()), privzeto dejanje okno nato unici.
        okno.connect("close-request", lambda *_a: (self._na_zaprtje(), False)[1])

        self.okno = okno
        self.pogled = pogled

        pot = os.path.join(self.koren, "assets", "link", "index.html")
        self._dovoljeni_koren = os.path.join(self.koren, "assets", "link")
        pogled.connect("decide-policy", self._na_politiko)
        pogled.load_uri("file://" + pot)
        pogled.connect("load-changed", self._na_nalozeno)

        okno.present()

    def _zapri_okno(self) -> None:
        """Zapre okno Linka: close() sprozi close-request in s tem _na_zaprtje."""
        if self.okno is None:
            return
        self.okno.close()

    def _na_politiko(self, pogled, odlocitev, vrsta) -> bool:
        """Ta pogled sme prikazati samo stran Safeer Linka.

        Most je pripet pogledu, ne dokumentu: ce bi pogled kdaj odplul na spletno
        stran, bi `window.SafeerLink` dobila tudi ona. Danes stran nikamor ne vodi,
        a varovalo mora biti tu, preden ga bo kdo potreboval -- Android ga ze ima.
        """
        try:
            if vrsta not in (WebKit2.PolicyDecisionType.NAVIGATION_ACTION,
                             WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION):
                return False
            naslov = odlocitev.get_navigation_action().get_request().get_uri() or ""
            if self._dovoljeni_koren and naslov_v_korenu(naslov, self._dovoljeni_koren):
                return False
            odlocitev.ignore()
            return True
        except Exception:
            try:
                odlocitev.ignore()
            except Exception:
                pass
            return True

    def _na_zaprtje(self, *_args) -> None:
        # Okno se zapre, povezava s Hubom pa ostane: racunalnik sprejema besedila, datoteke
        # in zaslon tudi, ko Safeer Link ni odprt - kot telefon s storitvijo.
        self.okno = None
        self.pogled = None
        self._prekini_qr()
        # Koda »Poveži naprave« velja samo, dokler jo uporabnik vidi: zaprto okno je ne sme drzati odprte,
        # sicer bi naprava, kamor vtipkas kodo z drugega zaslona (npr. TV), izbrala ta racunalnik.
        self._prekini_vabilo()
        if self.ob_zaprtju is not None:
            try:
                self.ob_zaprtju()
            except Exception:
                pass

    def povezi_v_ozadju(self) -> None:
        """Ob zagonu brskalnika: ce je racunalnik seznanjen, se poveze brez okna."""
        if link_hub_streznik.mesh_vklopljen() and self._clan_kroga():
            self._v_ozadju(self._povezi)       # Link Mesh: lastni Hub in povezava nanj
        elif self._hub() and self._zeton() and self._odtis():
            self._v_ozadju(self._povezi)
        elif self._clan_kroga():
            self._v_ozadju(self._poisci_hub)

    def _na_nalozeno(self, pogled, dogodek) -> None:
        if dogodek != WebKit2.LoadEvent.FINISHED:
            return
        # Stran je svoje prvo stanje prebrala ze ob DOMContentLoaded (pred tem vstavkom): povemo ji,
        # naj ga prebere znova, sicer do prvega dogodka kaze »ni nastavljeno«.
        self._odziv("stanje", None)
        if self.ob_nalozitvi_js:
            koda, self.ob_nalozitvi_js = self.ob_nalozitvi_js, ""
            GLib.timeout_add(300, lambda: (self._js(koda), False)[1])
        # Ce Huba se ne poznamo, ga poiscemo sami -- uporabniku ni treba nicesar vedeti.
        if not self._hub():
            self._v_ozadju(self._poisci_hub)
        elif self._zeton() or self._v_krogu():
            self._v_ozadju(self._povezi)
        elif self._clan_kroga():
            # Clan kroga zaupanja s staro shranjenim srediscem (npr. tablica, ki zdaj ni vec sredisce):
            # poiscemo pravo in se povezemo s podpisom - brez prijavnega okna.
            self._v_ozadju(self._poisci_hub)

    # ------------------------------------------------------------------
    # Most
    # ------------------------------------------------------------------

    def _js(self, koda: str) -> None:
        pogled = self.pogled
        if pogled is None:
            return
        try:
            _izvedi_js(pogled, koda)
        except Exception:
            pass

    def _osvezi_stanje_v_strani(self) -> None:
        stanje = {
            "stanje": self._stanje(),
            "naprave": self.naprave,
            "stran": self._stran(),
            "sinhronizacija": self._sinhronizacija(),
            "konzola": self._konzola(),
            "jezik": self._jezik(),
            "deljenje": self._deljenje_stanje(),
            "vzdevki": self._vzdevki(),
            "globalLink": self._global_link_stanje(),
            "pomoc": self._pomoc_stanje(),
            "viri": self._viri_stanje(),
            "nedosegljive": self._nedosegljive(),
        }
        # ensure_ascii=True: imena naprav pridejo z omrezja, U+2028/U+2029 pa sta
        # v JavaScriptu ločilnika vrstic. Ubezimo vsemu, kar ni ASCII.
        self._js("window.__safeerLink = " + json.dumps(stanje, ensure_ascii=True) + ";")

    def _nedosegljive(self) -> List[dict]:
        """Naprave kroga, ki niso med povezanimi (ena na kljuc), brez te naprave."""
        try:
            krog = link_krog.krog()
            jedra = {link_krog.id_iz_kljuca(link_krog.javni_kljuc_b64())}
            for n in getattr(self, "naprave_vse", None) or []:
                c = krog.clan_za_id(str(n.get("id") or ""))
                if c:
                    jedra.add(link_krog.id_iz_kljuca(c["kljuc"]))
            izid = []
            for i in krog.json()["clani"]:
                c = krog.clan(i)
                jedro = link_krog.id_iz_kljuca(c["kljuc"]) if c else ""
                if jedro and jedro not in jedra:
                    jedra.add(jedro)
                    # Z dostopom, sicer bi plosca ugasnjene naprave kazala prazna stikala.
                    izid.append(dict({"id": i, "ime": c.get("ime") or i, "platforma": c.get("platforma") or "",
                                      "imeKrog": c.get("ime") or ""}, **_dostop_naprave(i)))
            return izid
        except Exception:  # noqa: BLE001 - stran brez tega seznama
            return []

    def _odstrani_napravo(self, id_naprave: str = "") -> None:
        """»Odstrani« na strani (kot HubUsmerjevalnik.odstraniNapravo): vsi id-ji z istim kljucem gredo iz kroga, umik
        podpise ta racunalnik; drugje velja, kjer ima ta racunalnik poln dostop. Naprave, ki jih je povabila, ostanejo."""
        ok = naprej = False
        try:
            krog = link_krog.krog()
            nas = link_krog.id_iz_kljuca(link_krog.javni_kljuc_b64())
            ok = link_krog.odstrani_napravo(krog, str(id_naprave or ""), nas)
            if ok:
                g = getattr(self, "_hub_gostitelj", None)
                hub = getattr(getattr(g, "streznik", None), "hub", None)
                if hub is not None:
                    hub.uveljavi_krog()
                    hub.objavi_naprave()
                # Drugim gre krog samo iz sredisca na tem racunalniku (tu ali v drugem programu). Kot odjemalec tujega
                # sredisca in v rezervi ga nimamo komu poslati.
                naprej = (g.gostimo() and not g.v_rezervi()) if g is not None else \
                    urlparse(self._hub() or "").hostname == "127.0.0.1"
        except Exception as e:  # noqa: BLE001 - stran na odgovor caka
            logging.getLogger(__name__).warning("odstranitev naprave: %s", type(e).__name__)
        self._odziv("odstranjeno", {"id": id_naprave, "ok": ok, **({"tukaj": True} if ok and not naprej else {})})
        povezava = getattr(self, "povezava", None)
        if ok and not naprej and povezava is not None:
            # Link vodi druga naprava: prosimo jo (trust.remove). Izvede le, ce ima ta racunalnik pri njej poln dostop.
            ref = "odstrani-%d" % int(time.time() * 1000)
            self._odstranitve = {ref: id_naprave}
            povezava.poslji({"id": ref, "type": "trust.remove", "payload": {"device_id": id_naprave}})

    def _odziv(self, vrsta: str, podatki) -> None:
        """Odziv strani. Vedno na glavni niti in vedno po osvezitvi stanja."""
        def naredi():
            self._osvezi_stanje_v_strani()
            self._js("window.safeerLinkOdziv && window.safeerLinkOdziv("
                     + json.dumps(vrsta) + ", " + json.dumps(podatki, ensure_ascii=True) + ");")
            return False
        GLib.idle_add(naredi)

    def _na_sporocilo(self, upravitelj, rezultat) -> None:
        try:
            besedilo = _js_vrednost(rezultat).to_string()
            sporocilo = json.loads(besedilo)
        except Exception:
            return
        if not zeton_velja(sporocilo):
            return
        metoda = sporocilo.get("m")
        argumenti = sporocilo.get("a") or []
        obravnava = {
            "poisciHub": lambda: self._v_ozadju(self._poisci_hub),
            "seznani": lambda: self._v_ozadju(self._seznani),
            "potrdiKodo": lambda: self._v_ozadju(
                lambda: self._potrdi_kodo(str(argumenti[0]) if argumenti else "")),
            "prekiniSeznanitev": lambda: self._prekini_seznanitev(),
            "zacniQr": lambda: self._v_ozadju(self._zacni_qr),
            "prekiniQr": lambda: self._prekini_qr(),
            "nadaljujBrezPovezave": lambda: self._nadaljuj_brez_povezave(),
            "nastaviZaupanje": lambda: self.nastavi_zaupanje(bool(argumenti[0]) if argumenti else False),
            "zacniVabilo": lambda: self._v_ozadju(self._zacni_vabilo),
            "odobriKodo": lambda: self._v_ozadju(lambda: self._odobri_kodo(str(argumenti[0]) if argumenti else "")),
            "prekiniVabilo": lambda: self._prekini_vabilo(),
            "poveziNaprave": lambda: self._povezi_naprave(),
            "poveziSe": lambda: self._v_ozadju(self._povezi),
            "posljiTrenutno": lambda: self._poslji_trenutno(*argumenti[:1]),
            "poslji": lambda: self._poslji(*argumenti[:3]),
            "nadzor": lambda: self._nadzor(*argumenti[:3]),
            "ukaz": lambda: self._ukaz(*argumenti[:4]),
            "nastaviSinhronizacijo": lambda: self._v_ozadju(
                lambda: self._nastavi_sinhronizacijo(bool(argumenti[0]) if argumenti else False)),
            "odpri": lambda: self._odpri(*argumenti[:1]),
            "posljiBesedilo": lambda: self._v_ozadju(lambda: self._poslji_besedilo(*argumenti[:2])),
            "izberiDatoteko": lambda: self._izberi_datoteko(*argumenti[:1]),
            "posljiSpuscene": lambda: self._poslji_spuscene(*argumenti[:1]),
            "zacniDeljenjeZaslona": lambda: self._v_ozadju(lambda: self._zacni_deljenje_zaslona(*argumenti[:2])),
            "upravljajRacunalnik": lambda: self._v_ozadju(lambda: self._upravljaj_racunalnik(*argumenti[:1])),
            "koncajDeljenjeZaslona": lambda: self._koncaj_deljenje_zaslona(),
            "preimenujNapravo": lambda: self._v_ozadju(lambda: self._preimenuj_napravo(*argumenti[:2])),
            "nastaviDostop": lambda: self._nastavi_dostop(*argumenti[:4]),
            "odstraniNapravo": lambda: self._v_ozadju(lambda: self._odstrani_napravo(*argumenti[:1])),
            # V ozadju: zapis (zaklep datoteke, fsync) ne sme zamrzniti okna (pregled 29, G12). Ponovljen klik je
            # enak prvemu, vrstni red zato ni pomemben - pri nastaviDostop je (zadnje stanje stikal mora zmagati).
            "dovoliDomacoMapo": lambda: self._v_ozadju(lambda: self._dovoli_domaco_mapo(*argumenti[:1])),
            "shraniVzdevek": lambda: self._shrani_vzdevek(*argumenti[:2]),
            "pozabiNapravo": lambda: self._v_ozadju(self._pozabi_napravo),
            "potrdiNovNaslov": lambda: self._v_ozadju(self._potrdi_nov_naslov),
            "dodajDeljenoMapo": lambda: self._dodaj_deljeno_mapo(),
            "odstraniDeljenoMapo": lambda: self._odstrani_deljeno_mapo(argumenti[0] if argumenti else -1),
            "deliStandardneMape": lambda: self._deli_standardne_mape(),
            "nastaviNeposredno": lambda: self._v_ozadju(
                lambda: self._nastavi_neposredno(bool(argumenti[0]) if argumenti else False)),
            "nastaviPomoc": lambda: self._v_ozadju(
                lambda: self._nastavi_pomoc(bool(argumenti[0]) if argumenti else True)),
            "zapri": lambda: self._zapri_okno(),
        }.get(metoda)
        if obravnava is not None:
            try:
                obravnava()
            except Exception as e:  # noqa: BLE001 - stran ne sme podreti brskalnika
                self._odziv("napaka", str(e))

    # Global Link: po kateri poti so naprave povezane (Lokalno, Neposredno (internet), Prek releja) z izmerjenim
    # zamikom, in neobvezna neposredna povezava od zunaj (core/link_neposredno.py). Brez naslovov IP.
    def _global_link_stanje(self) -> Optional[dict]:
        try:
            from core import link_krog, link_neposredno
            st = link_neposredno.stanje_za_vmesnik()
        except Exception:  # noqa: BLE001 - stran brez tega razdelka
            return None
        poti: Dict[str, dict] = {}
        g = getattr(self, "_hub_gostitelj", None)
        hub = getattr(getattr(g, "streznik", None), "hub", None) if g is not None else None
        try:
            for hid, m in (hub.poti_sosedov() if hub is not None else {}).items():
                poti[hid] = {"pot": m.get("pot") or "", "ms": m.get("rtt_ms")}
        except Exception:  # noqa: BLE001
            pass
        # Ko lokalno sredisce (hub) tece, je hub.poti_sosedov() popoln seznam dejansko povezanih sosedov
        # (LAN, neposredno ali rele). Ne dodajamo nepovezanih/starih zapisov iz link_neposredno._registri_poti,
        # ki bi v vmesniku kazali stare ali odklopljene naprave kot »Prek releja« ob zivi lokalni povezavi.
        if hub is None:
            try:
                for jedro, m in link_neposredno.poti_od_zunaj(samo_zive=True).items():
                    if m.get("pot") and not any(h.startswith(jedro) for h in poti):
                        poti[jedro] = {"pot": m.get("pot"), "ms": m.get("ms"), "napaka": m.get("napaka") or ""}
            except Exception as exc:  # noqa: BLE001
                logging.getLogger(__name__).debug("poti_od_zunaj: %s", exc)
        seznam = []
        for hid, m in sorted(poti.items()):
            ime = ""
            try:
                c = link_krog.krog().clan_za_id(hid)
                ime = str((c or {}).get("ime") or "")
            except Exception:  # noqa: BLE001
                pass
            seznam.append({"id": hid, "ime": ime, "pot": m["pot"], "ms": m["ms"], "napaka": m.get("napaka") or ""})
        return {"vhod": st.get("vhod") or {}, "poti": seznam}

    # Viri racunalnika (core/link_viri.py): clan kroga ni bil sprejet, ker je zmanjkalo deskriptorjev, pomnilnika ali
    # niti - na tej napravi (tu) ali na drugi, ki nas ni sprejela (drugi). Stran to pove v jeziku uporabnika.
    @staticmethod
    def _viri_stanje() -> Optional[dict]:
        try:
            from core import link_viri
            tu, drugi = link_viri.stanje(), link_viri.zavrnile_druge()
        except Exception:  # noqa: BLE001 - stran brez tega opozorila
            return None
        return {"tu": tu, "drugi": drugi} if (tu or drugi) else None

    def _prijavi_obvestila_virov(self) -> None:
        """Obvestilo namizja, ko nas druga naprava v krogu zaradi svojih virov ne sprejme (enkrat na proces)."""
        try:
            from core import link_viri
        except Exception:  # noqa: BLE001
            return
        if not _OBVESCA_O_VIRIH:
            _OBVESCA_O_VIRIH.append(self)
            link_viri.POSLUSALCI_DRUGIH.append(self._obvesti_zavrnitev_druge)

    def _obvesti_zavrnitev_druge(self, ime: str) -> None:
        from core import link_viri, obvestila
        naslov, telo = link_viri.besedilo(link_viri.KODA, self._jezik(), ime=ime)
        try:
            obvestila.poslji(naslov, telo, "safeer-link-viri", app=self._aplikacija())
        except Exception as e:  # noqa: BLE001 - obvestilo ne sme ustaviti Linka
            print("[SafeerLink] obvestilo o virih:", e, flush=True)
        self._odziv("viri", {})

    def _nastavi_neposredno(self, vklop: bool) -> None:
        """Uporabnik je vklopil/izklopil neposredno povezavo od zunaj; ce sredisce tece tu, velja takoj."""
        try:
            from core import link_neposredno
            link_neposredno.shrani_nastavitve(bool(vklop))
            s = link_neposredno.sredisce()
            if s is not None:
                s.korak()
        except Exception as e:  # noqa: BLE001
            self._odziv("napaka", str(e))
            return
        self._odziv("globalLink", {})

    # »Pomagaj drugim napravam v Linku pri povezavi« (core/link_mesh.pomaga_pri_povezavi): privzeto vklopljeno, brez
    # vprasanja ob seznanitvi (lastnik 5. 11. 2026); stikalo za izklop je v razdelku »Povezava zdoma«.
    def _pomoc_stanje(self) -> Optional[dict]:
        try:
            from core import link_mesh
            return link_mesh.nastavitve_pomoci()
        except Exception:  # noqa: BLE001 - stran brez tega stikala
            return None

    def _nastavi_pomoc(self, vklop: bool) -> None:
        """Uporabnikova izbira velja takoj: Hub sosedom poslje nov seznam (z ali brez naprav drugih sosedov)."""
        try:
            from core import link_mesh
            link_mesh.shrani_pomoc(bool(vklop))
            g = getattr(self, "_hub_gostitelj", None)
            hub = getattr(getattr(g, "streznik", None), "hub", None) if g is not None else None
            if hub is not None and hasattr(hub, "osvezi_pomoc"):
                hub.osvezi_pomoc()
        except Exception as e:  # noqa: BLE001
            self._odziv("napaka", str(e))
            return
        self._odziv("pomoc", {})

    def _upravljaj_racunalnik(self, id_naprave: str = "") -> None:
        """Odpre domaci gledalec; odziv strani vsebuje tudi zavrnitev ciljne naprave."""
        if self.odpri_oddaljeni_zaslon is None:
            self._odziv("oddaljeniZaslon", {"ok": False, "message": "Gledalec ni na voljo."})
            return
        try:
            izid = self.odpri_oddaljeni_zaslon(str(id_naprave or ""))
        except Exception as e:  # noqa: BLE001
            izid = {"ok": False, "message": str(e)}
        self._odziv("oddaljeniZaslon", izid)

    # Krajevna imena naprav: uporabnik tega racunalnika poimenuje druge naprave po svoje;
    # imena ostanejo tu (nastavitve), ne na Safeer Linku, zato prezivijo zamenjavo gostitelja.
    def _vzdevki(self) -> dict:
        try:
            v = self.config.get("link_vzdevki", {}) or {}
            return v if isinstance(v, dict) else {}
        except Exception:
            return {}

    def _shrani_vzdevek(self, id_naprave: str = "", ime: str = "") -> None:
        if not id_naprave:
            return
        v = dict(self._vzdevki())
        cisto = str(ime or "").strip()[:64]
        if cisto:
            v[str(id_naprave)] = cisto
        else:
            v.pop(str(id_naprave), None)
        try:
            self.config.set("link_vzdevki", v)
        except Exception as e:  # noqa: BLE001
            print(f"[SafeerLink] Vzdevka ni bilo mogoče shraniti: {e}")

    @staticmethod
    def _v_ozadju(funkcija: Callable[[], None]) -> None:
        threading.Thread(target=funkcija, daemon=True).start()

    # ------------------------------------------------------------------
    # Dejanja
    # ------------------------------------------------------------------

    def _potrdi_nov_naslov(self) -> None:
        """Uporabnik je potrdil, da je Safeer Link na novem naslovu res njegov."""
        naslov = self._predlagani_naslov
        self._predlagani_naslov = ""
        if not naslov:
            return
        self.nastavitve.set("hub_url", naslov)
        self._odziv("hub", {"najden": True, "naslov": naslov})
        if self._zeton():
            self._povezi()

    def _pozabi_napravo(self) -> None:
        """Odklopi TO napravo od Huba: pozabi zeton in naslov.

        Namenoma ne posegamo v druge naprave -- to je uporabnikova odlocitev za
        napravo, ki jo drzi v roki. Ostale se odstrani v Safeer Controlu.
        """
        self._preklici_prijave()        # pred omrezjem: izid, ki pride med cakanjem, ne velja vec
        if self.povezava is not None:
            # Seznam ali krog po stari povezavi med odjavo ne sme znova zagnati gostovanja.
            self.povezava.ob_sporocilu = self.povezava.ob_krogu = None
        # Najprej sredisce: pozabi zeton te naprave in jo umakne iz kroga zaupanja (starejse sredisce
        # tega ne zna - potem ostane samo krajevno pozabljanje, kot doslej).
        naslov, odtis = self._hub(), self._odtis() or ""
        zeton = self._zeton_http() if naslov else None
        # Ali so druge naprave za odhod izvedele (kot Android, HubPairing.odidi): brez znanega sredisca ni koga obvestiti.
        brez = _kdo_ne_izve(naslov, self.povezava, self.naprave_vse)
        obvesceni = not naslov and not brez
        if naslov and zeton:
            try:
                obvesceni = link_hub.odidi(naslov, zeton, odtis) and not brez
            except Exception:  # noqa: BLE001, S110 - odjava tu gre naprej, stran pove, da drugi niso izvedeli
                pass
        povezava = self.povezava
        self.povezava = None
        if povezava is not None:
            try:
                povezava.zapri()
            except Exception:
                pass
        # Tudi krajevno: nas kljuc ni vec v krogu, sicer bi se naprava prijavila s podpisom.
        try:
            k = link_krog.krog()
            kljuc = link_krog.javni_kljuc_b64()
            for i, c in list(k.clani.items()):
                if c.get("kljuc") == kljuc:
                    k.umakni(i, self._id(), time.time() + 0.001)
        except Exception:
            pass
        self._preklici_prijave()        # tudi zacete med cakanjem; pred brisanjem naslova (preklic QR ga potrebuje)
        for kljuc in ("control_token", "hub_url", "hub_fp", "seznanitve", "sync_bookmarks",
                      "sync_bookmarks_version", "zaupana", "seja_prijave"):
            try:
                self.nastavitve.podatki.pop(kljuc, None)
            except Exception:
                pass
        self.nastavitve.shrani()
        # Odjavljena naprava ne vidi vec naprav, s katerimi je bila povezana (lastnik, 12. 10. 2026): racunalnik neha
        # gostiti Safeer Link (njegov Hub je drzal seznam naprav), seznam naprav in krajevni krog zaupanja gresta stran.
        g = getattr(self, "_hub_gostitelj", None)
        if g is not None:
            try:
                g.koncaj()
            except Exception as e:  # noqa: BLE001
                print("[SafeerLink] gostovanja ob odjavi ni bilo mogoce ustaviti:", e)
            # Ustavljen gostitelj nima vec nadzora: naslednja prijava naredi novega.
            self._hub_gostitelj = None
        try:
            link_krog.pozabi_krog()
        except Exception as e:  # noqa: BLE001
            print("[SafeerLink] kroga zaupanja ob odjavi ni bilo mogoce pozabiti:", e)
        self.naprave = []
        self._odziv("naprave", [])
        self._odziv("pozabljeno", obvesceni)

    def _preklici_prijave(self) -> None:
        """Prijava v teku bi napravo po odjavi povezala nazaj."""
        self._odjav += 1
        self._prijava = None
        self._prekini_qr()

    def _seznanitve(self) -> dict:
        """Seznanitve po Hubih: odtis potrdila -> {token, hub_url}. V hisi je lahko vec sredisc
        (televizor, telefon, racunalnik); ko eno ugasne, se povezemo na drugo brez nove kode."""
        s = self.nastavitve.get("seznanitve")
        return s if isinstance(s, dict) else {}

    def _zapomni_seznanitev(self) -> None:
        if self._zeton() and self._odtis():
            s = self._seznanitve()
            s[self._odtis()] = {"token": self._zeton(), "hub_url": self._hub()}
            self.nastavitve.podatki["seznanitve"] = s

    def _gostitelj(self):
        """Hub na tem racunalniku (lenobno): da televizor ni pogoj, da se naprave vidijo."""
        with self._zaklep_gostitelja:
            return self._gostitelj_pod_zaklepom()

    def _gostitelj_pod_zaklepom(self):
        g = getattr(self, "_hub_gostitelj", None)
        if g is None:
            ime = "Safeer Control (" + link_hub._ime_naprave().split(".")[0] + ")"
            # Izvolitev in samodejna rezerva (neodvisni pregled OpenAI 1.0.129): oglasi Hubov iz mDNS (samo clani kroga,
            # katerih potrdilo nosi kljuc iz kroga), clanstvo in nas id. Brez njih je tuj Hub v istem omrezju (drug krog)
            # po 60 s sprozil rezervo in racunalnik bi nehal gostiti.
            preverjeni = link_hub_streznik.PreverjeniHubi(self._kljuc_clana_kroga)
            g = link_hub_streznik.HubGostitelj(poisci=self._poisci_tuj_hub, ime=ime,
                                               hubi=lambda: preverjeni.filtriraj(link_hub.poisci_hube_mdns(1.5)),
                                               clan=lambda hid: bool(self._kljuc_clana_kroga(hid)),
                                               nas_id=link_hub_streznik.id_za_oglas)
            # Deljene mape tudi prek Huba (/cast/d/): po Global Linku pride samo povezava do vrat Huba.
            g.streznik.datoteke = lambda: getattr(self.datoteke, "streznik", None)
            # Slika zaslona tudi prek Huba (/cast/desktop), za gledalca, ki je zdoma.
            g.streznik.zaslon = lambda: self.zaslon
            self._hub_gostitelj = g
            if getattr(self, "control", False) and link_hub_streznik.SAMODEJNA_REZERVA:
                # Samodejna rezerva in vrnitev iz nje potrebujeta reden pregled (prej ga ni bilo).
                g.zacni_nadzor(ob_spremembi=self._ob_spremembi_gostovanja)
        return g

    @staticmethod
    def _kljuc_clana_kroga(hid: str) -> str:
        """Javni kljuc clana kroga zaupanja s tem id-jem ("" = ni clan ali je umaknjen)."""
        try:
            if not hid or link_krog.je_umaknjen(hid):
                return ""
            c = link_krog.krog().clan_za_id(hid)
            return str((c or {}).get("kljuc") or "")
        except Exception:  # noqa: BLE001 - krog ni berljiv: oglas ne steje
            return ""

    def _ob_spremembi_gostovanja(self, prej: tuple, zdaj: tuple) -> None:
        """Nadzor gostovanja (HubGostitelj.zacni_nadzor): nacin ali gostovanje se je spremenilo."""
        nacin, gostimo = zdaj
        print("[SafeerLink] gostovanje: %s/%s -> %s/%s" % (prej[0], "gosti" if prej[1] else "ne gosti",
                                                           nacin, "gosti" if gostimo else "ne gosti"), flush=True)
        if nacin == "mesh":
            # Vrnitev iz rezerve: spet na svoj Hub, do drugih naprav nas peljejo sosedje.
            self._v_ozadju(self._na_lastni_hub)
        elif not gostimo:
            # Rezerva, izvoljen je drug Hub: povezava na nasega se je zaprla - povezemo se na izvoljenega.
            self._v_ozadju(lambda: self._poisci_hub(tiho=True))

    def _na_lastni_hub(self) -> None:
        self._mesh_lastni_hub()
        p = self.povezava
        if p is not None and getattr(p, "aktivna", False) and getattr(p, "ws_naslov", "") == self._hub():
            return
        self._povezi()

    def _prevzemi_gostovanje(self, odjav: Optional[int] = None) -> bool:
        """Ce Huba ni nikjer, ga zazenemo sami in se nanj povezemo.

        Tako ugasnjen televizor ne pomeni vec, da telefon in tablica izgubita racunalnik. Ko se
        televizor vrne, se nas Hub umakne (HubGostitelj.preveri) in naprave gredo nazaj k njemu.
        """
        odjav = self._odjav if odjav is None else odjav      # klicatelj poda svoj posnetek
        if self._odjav != odjav:
            return False
        try:
            g = self._gostitelj()
            if not g.preveri():
                return False
        except Exception as e:  # noqa: BLE001
            print("[SafeerLink] gostovanja ni bilo mogoce zagnati:", e)
            return False
        if self._odjav != odjav:
            g.koncaj()      # odjava med zagonom: gostovanja ne pustimo in naslova ne zapisemo
            self._hub_gostitelj = None
            return False
        naslov = "wss://127.0.0.1:%d%s" % (g.streznik.vrata, link_hub_streznik.POT_WS)
        self.nastavitve.podatki["hub_url"] = naslov
        self.nastavitve.podatki["hub_fp"] = g.streznik.odtis
        self.nastavitve.podatki.pop("control_token", None)
        self.nastavitve.shrani()
        self._odziv("hub", {"najden": True, "naslov": naslov, "gostimo": True})
        return self._povezi() or True

    def _poisci_tuj_hub(self):
        """Poisci Hub, ki ni nas.

        Kadar gostimo sami, je shranjeni naslov nas lasten Hub. Ce bi z njim iskali, bi iskanje
        obstalo pri nas in televizorja, ki se je vrnil, ne bi nikoli nasli - racunalnik bi ostal
        ujet na samem sebi. Zato takrat iscemo od zacetka, brez znanega naslova.
        """
        g = getattr(self, "_hub_gostitelj", None)
        znani = "" if (g is not None and g.gostimo()) else self._hub()
        seznanjeni = tuple(fp for fp, s in self._seznanitve().items() if isinstance(s, dict) and s.get("token"))
        return link_hub.poisci_hub_z_odtisom(znani, self._odtis(), seznanjeni)

    def _poisci_hub(self, tiho: bool = False) -> bool:
        """En poskus: najprej znani naslov, sele nato odkrivanje. Vrne True, ce je Hub najden.

        `tiho` pomeni, da neuspeha ne javimo strani - med hitrim iskanjem bi uporabnik v treh
        sekundah dobil stiri sporocila »ni naprav«, ceprav iskanje se tece.
        """
        odjav = self._odjav
        g = getattr(self, "_hub_gostitelj", None)
        if link_hub_streznik.mesh_vklopljen() and not (g is not None and g.v_rezervi()) and self._clan_kroga():
            # Link Mesh: povezemo se na SVOJ Hub; do drugih naprav nas pelje on (sosednje povezave).
            p = self.povezava
            if g is not None and g.gostimo() and p is not None and p.aktivna \
                    and p.ws_naslov.startswith("wss://127.0.0.1:"):
                # Stran caka na odziv (gumb »Poveži«): brez njega bi ostala na »Iščem …«.
                self._odziv("hub", {"najden": True, "naslov": p.ws_naslov, "gostimo": True})
                return True
            if self._prevzemi_gostovanje(odjav):
                return True
        najden = self._poisci_tuj_hub()
        if self._odjav != odjav:
            return False        # odjava med iskanjem: izid ne velja vec
        if not najden:
            # Huba ni nikjer: ce smo v krogu zaupanja, ga zazenemo sami.
            if self._v_krogu() and self._prevzemi_gostovanje(odjav):
                return True
            if not tiho:
                self._odziv("hub", {"najden": False, "naslov": ""})
            return False
        gostitelj = getattr(self, "_hub_gostitelj", None)
        if gostitelj is not None and gostitelj.gostimo() and not najden.get("gostimo"):
            # Drug Hub je spet tu: nas se umakne, da hisa nima dveh sredisc.
            try:
                gostitelj.preveri()
            except Exception:
                pass
        if self._odjav != odjav:
            return False
        naslov, fp = najden["naslov"], najden.get("fp") or ""
        if najden.get("isti"):
            # Isti Hub (isti naslov ali isti odtis na novem naslovu): naslov posodobimo, zeton velja.
            self.nastavitve.set("hub_url", naslov)
            self._odziv("hub", {"najden": True, "naslov": naslov})
            p = self.povezava
            if p is not None and p.aktivna and p.ws_naslov == naslov:
                # Obstojeca povezava se na isti naslov vraca sama; druga hkrati bi hub zmedla
                # (dve prijavi iste naprave, ena bi ostala osirotela).
                return True
            if self._zeton() or (najden.get("krog") and self._v_krogu()):
                self._povezi()
            return True
        # Drug Hub. Trenutno seznanitev shranimo, morebitno prejsnjo s tem Hubom pa vrnemo -
        # sicer se uporabnik seznani s tem Hubom s kodo, kot vedno.
        self._zapomni_seznanitev()
        znana = self._seznanitve().get(fp) if fp else None
        self.nastavitve.podatki["hub_url"] = naslov
        if znana and znana.get("token"):
            self.nastavitve.podatki["control_token"] = znana["token"]
            self.nastavitve.podatki["hub_fp"] = fp
        elif najden.get("krog"):
            # Izvoljeni hub iz kroga zaupanja: zetona ni, prijava gre s podpisom kljuca te naprave.
            self.nastavitve.podatki.pop("control_token", None)
            self.nastavitve.podatki["hub_fp"] = fp
        else:
            self.nastavitve.podatki.pop("control_token", None)
            self.nastavitve.podatki.pop("hub_fp", None)
        self.nastavitve.shrani()
        self._odziv("hub", {"najden": True, "naslov": naslov})
        # Z zetonom ali, v krogu zaupanja, s podpisom kljuca: ta naprava prijave ne potrebuje.
        if self._zeton() or (najden.get("krog") and self._v_krogu()):
            self._povezi()
        return True

    def _seznani(self) -> None:
        if self._seznanjanje:
            return
        naslov = self._hub()
        if not naslov:
            self._odziv("napaka", "Hub ni znan. Najprej ga poišči.")
            return
        self._seznanjanje = True
        # Prazen slovar = ni prijave (kot None); po istovetnosti vidimo, ali je med cakanjem prisel preklic.
        self._prijava = caka = {}
        try:
            zacetek = link_hub.zacni_seznanitev(
                naslov, self._id(), self._ime())
            if self._prijava is not caka:
                return                       # preklic ali »brez povezave« med cakanjem: izid ne velja vec
            if not zacetek:
                self._odziv("napaka", {"koda": "seznanitev_ni_stekla",
                                       "sporocilo": "Seznanitve ni bilo mogoče začeti."})
                return
            if zacetek.get("napaka") == "seznanitev_zaprta":
                self._odziv("napaka", {"koda": "seznanitev_zaprta",
                                       "sporocilo": "Povezovanje s kodo je na tisti napravi začasno zaprto, ker je "
                                                    "nekdo ugibal kodo. Na njej odpri »Poveži naprave« ali uporabi "
                                                    "kodo QR."})
                return
            if zacetek.get("napaka") == link_hub.ID_ZASEDEN:
                if not self._prijava_ob_zasedenem(naslov):
                    self._odziv("napaka", {"koda": link_hub.ID_ZASEDEN, "sporocilo": BESEDILO_ID_ZASEDEN})
                return
            if zacetek.get("napaka"):
                # Hub brez TLS ali s starim postopkom bi kodo prejel po omrezju.
                self._odziv("napaka", {"koda": "hub_star",
                                       "sporocilo": "Safeer na gostitelju je prestar za varno "
                                                    "seznanitev. Posodobi ga."})
                return
            # Kodo pokaze gostitelj; stran ponudi vnos, ki pride v _potrdi_kodo.
            self._prijava = zacetek
            self._odziv("nacin", {"nacin": "koda_na_gostitelju", "koda": ""})
        finally:
            self._seznanjanje = False

    def _prijava_ob_zasedenem(self, naslov: str) -> bool:
        """Sredisce je seznanitev zavrnilo, ker je ta naprava ze v krogu (409 id_zaseden). Ce je nas kljuc v NASEM krogu
        in ima sredisce v potrdilu kljuc clana kroga (kot izvoljeni hub, link_hub.poisci_hub_z_odtisom), se prijavimo s
        podpisom - nova seznanitev ni potrebna. Sredisca, ki ga krog ne pozna, ne vprasamo: njegov krog (`ring`) bi
        zdruzili brez preverbe. Vrne True, ce se povezujemo; sicer uporabnik dobi pojasnilo (brez ponavljanja)."""
        odjav = self._odjav
        try:
            oznaka = link_krog.oznaka_odjave()
            if not naslov or not self._clan_kroga():
                return False
            videni, kljuc = link_tls.potrdilo_huba(naslov)
            if not videni or not kljuc or not _kljuc_clana_kroga(kljuc):
                return False
            vstopnica, _koda = link_hub.vzemi_vstopnico_s_podpisom(naslov, self._id(), videni, self._ime(), oznaka)
        except Exception as e:  # noqa: BLE001
            print(f"[SafeerLink] prijava s podpisom ni uspela: {e}")
            return False
        if self._odjav != odjav:
            return True         # odjavljena naprava: nic ne zapisemo in strani ne kazemo napake
        if not vstopnica:
            return False
        self._prijava = None
        self.nastavitve.podatki["hub_url"] = naslov
        self.nastavitve.podatki["hub_fp"] = videni
        self.nastavitve.shrani()
        self._odziv("seznanitev", True)
        if self.ob_seznanitvi is not None:
            GLib.idle_add(lambda: (self.ob_seznanitvi(), False)[1])
        self._povezi()
        return True

    def _potrdi_kodo(self, koda: str) -> None:
        """Uporabnik je vtipkal kodo z gostiteljevega zaslona. Koda ne gre po omrezju:
        Hubu jo dokazemo s SPAKE2, ob uspehu si zapomnimo zeton in odtis potrdila."""
        prijava = self._prijava
        naslov = self._hub()
        if not prijava or not naslov:
            self._odziv("kodaNiSprejeta", {"razlog": "prijava_ne_obstaja"})
            return
        zeton, razlog = link_hub.potrdi_kodo(naslov, prijava, self._id(), koda)
        if self._prijava is not prijava:
            return                           # preklic ali »brez povezave« med cakanjem: zetona ne shranimo
        if not zeton:
            if razlog in ("prevec_poskusov", "prijava_ne_obstaja", link_hub.ID_ZASEDEN, link_hub.RABI_POROKA):
                self._prijava = None
            if razlog == link_hub.ID_ZASEDEN and self._prijava_ob_zasedenem(naslov):
                return
            self._odziv("kodaNiSprejeta", {"razlog": razlog or "napacna_koda"})
            return
        self._prijava = None
        self.nastavitve.podatki["control_token"] = zeton
        self.nastavitve.podatki["hub_fp"] = str(prijava.get("odtis", ""))
        link_seja.po_prijavi(self.nastavitve.podatki, self._zaupaj_ob_prijavi)
        self._zapomni_seznanitev()
        self.nastavitve.shrani()
        self._odziv("seznanitev", True)
        if self.ob_seznanitvi is not None:
            GLib.idle_add(lambda: (self.ob_seznanitvi(), False)[1])
        self._povezi()

    def _prekini_seznanitev(self) -> None:
        self._prijava = None

    # ---------- prijava s QR kodo (prijavno okno) ----------

    def _zacni_qr(self) -> None:
        try:
            self._zacni_qr_notranje()
        except Exception as e:  # noqa: BLE001 - stran mora vedno dobiti odgovor
            print(f"[SafeerLink] QR kode ni bilo mogoče pripraviti: {e}")
            self._odziv("qr", {"napaka": "ni_huba"})

    def _zacni_qr_notranje(self) -> None:
        """QR koda za prijavo s telefonom ali tablico, ki sta ze v Safeer Linku. Koda se obnavlja
        sama, dokler je prijavno okno odprto; ko jo clan Linka dovoli, se ta naprava poveze."""
        self._qr_rod += 1
        rod = self._qr_rod
        self._preklici_qr()
        if not self._hub():
            self._poisci_hub()
        naslov = self._hub()
        prijava = link_hub.zacni_qr(naslov, self._id(), self._ime()) if naslov else None
        if prijava is None and naslov:
            # Znani naslov se ne oglasi - morda je sredisce dobilo nov naslov ali ga zdaj gosti druga naprava.
            self._poisci_hub()
            naslov = self._hub()
            prijava = link_hub.zacni_qr(naslov, self._id(), self._ime()) if naslov else None
        if rod != self._qr_rod:
            if prijava and not prijava.get("napaka"):
                link_hub.preklici_qr(naslov, prijava, self._id())
            return
        if prijava and prijava.get("napaka") == link_hub.ID_ZASEDEN and self._prijava_ob_zasedenem(naslov):
            return
        if not prijava or prijava.get("napaka"):
            self._odziv("qr", {"napaka": (prijava or {}).get("napaka") or "ni_huba"})
            return
        svg = link_hub.qr_svg(prijava["povezava"])
        self._qr = prijava
        # Ista prijava ima tudi 6-mestno kodo: kdor nima kamere, jo vpise na napravi v Linku.
        self._odziv("qr", {"svg": svg, "velja": prijava["velja"], "koda": prijava.get("koda", "")})
        # Z Link Mesh ima Hub vsaka naprava in clan Linka kodo vpise na SVOJEM: isto kodo prijavimo pri vseh
        # Hubih v domacem omrezju (najvec 6), da jo najde ne glede na to, s katere naprave jo dovoli.
        dodatne = self._prijave_kode_drugje(naslov, prijava.get("koda", ""))
        if rod != self._qr_rod:
            for n2, p2 in dodatne:
                link_hub.preklici_qr(n2, p2, self._id())
            return
        self._qr_dodatne = dodatne
        glavna = (naslov, prijava)
        konec = time.time() + max(30, int(prijava["velja"]) - 20)
        while rod == self._qr_rod:
            time.sleep(1.5)
            if rod != self._qr_rod:
                return
            if time.time() > konec:
                # Nova koda, preden stara potece - uporabnik nikoli ne skenira mrtve kode.
                self._v_ozadju(self._zacni_qr)
                return
            # Vsa sredisca hkrati: vpis kode caka na dokaz le nekaj sekund, nedosegljivo ga ne sme zamuditi.
            vse = [(naslov, prijava)] + list(dodatne)
            with ThreadPoolExecutor(max_workers=len(vse)) as bazen:
                izidi = list(bazen.map(lambda x: link_hub.stanje_qr(x[0], x[1], self._id()), vse))
            if rod != self._qr_rod:          # medtem nova prijava ali preklic: ta odgovor ne velja vec
                return
            zeton, razlog = izidi[0]
            if not zeton:
                for (n2, p2), (z2, r2) in zip(vse[1:], izidi[1:]):
                    # Brez dokaza kode velja le sredisce, na katero kaze QR (tja gre skrivnost iz QR).
                    if z2 and p2["izziv"].preverjeno:
                        # Dovoljeno pri drugem Hubu: ta postane nas (zeton in odtis sta njegova).
                        naslov, prijava, zeton, razlog = n2, p2, z2, ""
                        break
                    if r2 == "qr_ne_obstaja":
                        dodatne.remove((n2, p2))
            if zeton:
                # Vse druge prijave iste kode (tudi prva, ce je dovolil drug Hub) preklicemo.
                for n2, p2 in [glavna] + dodatne:
                    if p2 is not prijava:
                        self._v_ozadju(lambda n=n2, p=p2: link_hub.preklici_qr(n, p, self._id()))
                self._qr_dodatne = []
                self._qr = None
                self._qr_rod += 1
                self.nastavitve.podatki["hub_url"] = naslov
                self.nastavitve.podatki["control_token"] = zeton
                self.nastavitve.podatki["hub_fp"] = prijava["odtis"]
                link_seja.po_prijavi(self.nastavitve.podatki, self._zaupaj_ob_prijavi)
                self._zapomni_seznanitev()
                self.nastavitve.shrani()
                self._odziv("seznanitev", True)
                if self.ob_seznanitvi is not None:
                    GLib.idle_add(lambda: (self.ob_seznanitvi(), False)[1])
                self._povezi()
                return
            if razlog == "hub_star":
                self._qr_rod += 1
                self._preklici_qr()     # tudi prijave iste kode pri drugih Hubih
                self._odziv("qr", {"napaka": "hub_star"})
                return
            if razlog == "qr_ne_obstaja":
                # Potekla ali preklicana (npr. preveč poskusov): takoj nova.
                self._qr = None
                self._v_ozadju(self._zacni_qr)
                return

    def _preklici_qr(self) -> None:
        stara, self._qr = self._qr, None
        naslov = self._hub()
        if stara and naslov:
            self._v_ozadju(lambda: link_hub.preklici_qr(naslov, stara, self._id()))
        dodatne, self._qr_dodatne = list(getattr(self, "_qr_dodatne", []) or []), []
        for n2, p2 in dodatne:
            self._v_ozadju(lambda n=n2, p=p2: link_hub.preklici_qr(n, p, self._id()))

    def _prijave_kode_drugje(self, glavni: str, koda: str) -> list:
        """Ista prijava (ista 6-mestna koda) pri drugih Hubih v domacem omrezju: [(naslov, prijava)]."""
        from urllib.parse import urlparse
        if not koda:
            return []
        try:
            hubi = link_hub.poisci_hube_mdns(1.5)
        except Exception:  # noqa: BLE001
            return []
        glavni_kraj = urlparse(glavni)
        izid = []
        for h in hubi:
            n = str(h.get("naslov") or "")
            u = urlparse(n)
            if not h.get("tls") or (u.hostname, u.port) == (glavni_kraj.hostname, glavni_kraj.port):
                continue
            try:
                p = link_hub.zacni_qr(n, self._id(), self._ime(), koda=koda)
            except Exception:  # noqa: BLE001
                p = None
            if p and not p.get("napaka"):
                izid.append((n, p))
            if len(izid) >= 6:
                break
        return izid

    def _zeton_http(self) -> Optional[str]:
        """Zeton za HTTP klice sredisca: zeton seznanitve ali sejni zeton s podpisom (krog zaupanja)."""
        if self._zeton():
            return self._zeton()
        if self._v_krogu():
            return link_hub.seja_s_podpisom(self._hub(), self._id(), self._odtis() or "", self._ime())
        return None

    def _zeton_vabitelja(self) -> Optional[str]:
        """Za vabilo in odobritev najprej prijava s kljucem: podpis v krogu da sredisce le vabitelju z dokazanim kljucem,
        zeton seznanitve iz starejse razlicice ali od clana brez polnega dostopa pa tega ne dokazuje."""
        if self._v_krogu():
            seja = link_hub.seja_s_podpisom(self._hub(), self._id(), self._odtis() or "", self._ime())
            if seja:
                return seja
        return self._zeton_http()

    def _odobri_kodo(self, koda: str) -> None:
        """»Vpiši kodo z druge naprave«: ta naprava je v Linku in dovoli napravo, ki kaze svojo 6-mestno kodo
        (prijavno okno Safeer Controla, Safeer OS na telefonu ali TV). Izid gre na stran kot »kodaOdobrena«."""
        naslov, odtis = self._hub(), self._odtis() or ""
        zeton = self._zeton_vabitelja() if naslov else None
        if not naslov or not zeton:
            self._odziv("kodaOdobrena", {"ok": False, "razlog": "ni_seznanjena"})
            return
        try:
            izid = link_hub.odobri_kodo(naslov, zeton, odtis, koda)
            if not izid.get("ok") and izid.get("razlog") == "qr_ne_obstaja":
                # Ni koda naprave, ki se prijavlja: morda je koda povabila druge naprave (njeno sredisce kaze
                # »Poveži naprave«). Kot na Androidu se ji pridruzimo s to kodo (SPAKE2).
                izid = self._pridruzi_s_kodo_povabila(koda) or izid
        except Exception as e:  # noqa: BLE001 - stran mora vedno dobiti odgovor
            print(f"[SafeerLink] kode ni bilo mogoce potrditi: {e}")
            izid = {"ok": False, "razlog": "ni_huba"}
        self._odziv("kodaOdobrena", izid)

    def _pridruzi_s_kodo_povabila(self, koda: str) -> Optional[dict]:
        """Sredisce v domacem omrezju, ki kaze kodo povabila: pridruzimo se mu z vpisano kodo. None, ce takega
        sredisca ni (koda potem ni veljavna nikjer)."""
        from urllib.parse import urlparse
        lastni = urlparse(self._hub() or "")
        odjav = self._odjav
        for h in link_hub.poisci_hube_mdns(1.5):
            n = str(h.get("naslov") or "")
            u = urlparse(n)
            if not h.get("tls") or (u.hostname, u.port) == (lastni.hostname, lastni.port):
                continue
            if link_hub.ima_odprto_kodo(n) is not True:
                continue
            prijava = link_hub.zacni_seznanitev(n, self._id(), self._ime())
            if prijava and prijava.get("napaka") == link_hub.ID_ZASEDEN:
                return {"ok": False, "razlog": link_hub.ID_ZASEDEN}
            if not prijava or prijava.get("napaka"):
                continue
            zeton, razlog = link_hub.potrdi_kodo(n, prijava, self._id(), koda)
            if not zeton:
                return {"ok": False, "razlog": razlog if razlog in ("prevec_poskusov", link_hub.ID_ZASEDEN, link_hub.RABI_POROKA)
                        else "qr_ne_obstaja"}
            if self._odjav != odjav:
                return {"ok": False, "razlog": "ni_seznanjena"}      # naprava je medtem odjavljena
            self.nastavitve.podatki["hub_url"] = n
            self.nastavitve.podatki["control_token"] = zeton
            self.nastavitve.podatki["hub_fp"] = str(prijava.get("odtis", ""))
            link_seja.po_prijavi(self.nastavitve.podatki, self._zaupaj_ob_prijavi)
            self._zapomni_seznanitev()
            self.nastavitve.shrani()
            self._povezi()
            return {"ok": True, "ime": str(h.get("ime") or "")}
        return None

    def _zacni_vabilo(self) -> None:
        """QR koda, s katero se nov telefon ali tablica pridruzi Safeer Linku (kot na televizorju).
        Koda se obnovi pred potekom; ko se kdo pridruzi, stran pokaze »povezan«."""
        self._vabilo_rod += 1
        rod = self._vabilo_rod
        naslov, odtis = self._hub(), self._odtis() or ""
        zeton = self._zeton_vabitelja() if naslov else None
        if not naslov or not zeton:
            self._odziv("vabilo", {"napaka": "ni_seznanjena"})
            return
        stara = self._vabilo
        vabilo = link_hub.povabi(naslov, zeton, odtis, (stara or {}).get("qr_id", ""))
        if rod != self._vabilo_rod:
            if vabilo.get("qr_id"):
                link_hub.preklici_vabilo(naslov, zeton, odtis, vabilo["qr_id"])
            return
        if vabilo.get("napaka"):
            self._odziv("vabilo", vabilo)
            return
        self._vabilo = vabilo
        self._odziv("vabilo", {"svg": link_hub.qr_svg(vabilo["povezava"]),
                                "velja": vabilo["velja"], "pin": vabilo.get("pin", "")})
        konec = time.time() + max(30, int(vabilo["velja"]) - 20)
        while rod == self._vabilo_rod:
            time.sleep(2.0)
            if rod != self._vabilo_rod:
                return
            if time.time() > konec:
                self._v_ozadju(self._zacni_vabilo)
                return
            st = link_hub.stanje_vabila(naslov, zeton, odtis, vabilo["qr_id"])
            if st.get("pridruzen"):
                self._vabilo = None
                self._odziv("vabilo", {"pridruzen": st["pridruzen"]})
                # Potrdilo ostane kratko vidno, nato pripravimo novo vabilo za naslednjo napravo.
                time.sleep(1.5)
                if rod == self._vabilo_rod:
                    self._v_ozadju(self._zacni_vabilo)
                return
            if not st.get("caka") and not st.get("napaka"):
                self._v_ozadju(self._zacni_vabilo)       # preklicana ali potekla: takoj nova
                return

    def _prekini_vabilo(self) -> None:
        self._vabilo_rod += 1
        stara, self._vabilo = self._vabilo, None
        if stara and self._hub():
            naslov, odtis = self._hub(), self._odtis() or ""
            self._v_ozadju(lambda: link_hub.preklici_vabilo(naslov, self._zeton_http() or "", odtis, stara["qr_id"]))

    def _povezi_naprave(self) -> None:
        """»Poveži naprave« po izbiri »brez povezave«: spet prijavno okno (QR, koda)."""
        self.nastavitve.podatki.pop("brez_povezave", None)
        self.nastavitve.shrani()
        self._odziv("stanje", None)

    def _prekini_qr(self) -> None:
        self._qr_rod += 1
        self._preklici_qr()

    def _nadaljuj_brez_povezave(self) -> None:
        self._prekini_qr()
        self._prijava = None
        self.nastavitve.podatki["brez_povezave"] = link_seja.trenutna_seja()
        self.nastavitve.shrani()
        self._odziv("stanje", None)
        if self.ob_brez_povezave is not None:
            GLib.idle_add(lambda: (self.ob_brez_povezave(), False)[1])

    def nastavi_zaupanje(self, zaupaj: bool) -> None:
        """Kljukica »Zaupaj temu racunalniku« (prijavno okno) ali stikalo v Safeer OS.

        Pred prijavo si odlocitev le zapomnimo. Povezan racunalnik jo dobi takoj: zaupan se ob
        naslednji povezavi vpise v krog zaupanja (povezava ostane po odjavi), nezaupan velja samo do
        konca te prijave in ne uporablja vec prijave s podpisom."""
        self._zaupaj_ob_prijavi = bool(zaupaj)
        if link_seja.seznanjena(self.nastavitve.podatki) or "zaupana" in self.nastavitve.podatki:
            self.nastavitve.podatki["zaupana"] = bool(zaupaj)
            self.nastavitve.podatki["seja_prijave"] = link_seja.trenutna_seja()
            self.nastavitve.shrani()
            if zaupaj and self._zeton():
                self._v_ozadju(self._povezi)   # vpis v krog gre ob povezavi z zetonom
        self._odziv("stanje", None)

    def _gosti_po_vpisu(self) -> None:
        """Po prijavi s kodo krog zaupanja pride sele po povezavi: ko smo v njem, zazenemo svoj Hub (prej sele po
        ponovni povezavi ali ponovnem zagonu)."""
        if self._gosti_vpisan == self._odjav or getattr(self, "_hub_gostitelj", None) is not None:
            return
        if link_hub_streznik.mesh_vklopljen() and self._clan_kroga():
            self._gosti_vpisan = self._odjav
            self._v_ozadju(self._na_lastni_hub)

    def _povezi(self) -> None:
        self._mesh_lastni_hub()
        with self._zaklep_povezave:
            uspelo = self._povezi_zaklenjeno()
        if uspelo or self._po_neuspehu:
            return
        # Znani naslov se ne oglasi. Preden uporabniku karkoli recemo, poglejmo, ali
        # se Safeer Link javlja kje drugje -- najpogosteje je dobil nov naslov od
        # usmerjevalnika. Sele ce ga ni nikjer, je to zares napaka.
        self._po_neuspehu = True
        try:
            self._poisci_hub()
        finally:
            self._po_neuspehu = False

    def _mesh_lastni_hub(self) -> None:
        """Link Mesh: racunalnik gosti SVOJ Hub in se nanj poveze - tudi ce je shranjen naslov televizorja.
        Do drugih naprav nas pelje nas Hub (sosednje povezave), zato izpad televizorja ne podre nicesar."""
        odjav = self._odjav
        if not link_hub_streznik.mesh_vklopljen() or not self._clan_kroga():
            return
        g = getattr(self, "_hub_gostitelj", None)
        if g is not None and g.v_rezervi():
            # Rezerva: preveri() vodi preizkus Mesha v ozadju in vrnitev (prej se tu ni klical - iz rezerve ni bilo poti).
            try:
                g.preveri()
            except Exception as e:  # noqa: BLE001
                print("[SafeerLink] rezerva: pregled ni uspel:", type(e).__name__)
            if g.v_rezervi():
                return
        if self._odjav != odjav:
            return
        try:
            g = self._gostitelj()
            if not g.gostimo():
                g.preveri()
            if self._odjav != odjav:
                g.koncaj()
                self._hub_gostitelj = None
                return
            if not g.gostimo():
                return
        except Exception as e:  # noqa: BLE001
            print("[SafeerLink] mesh: lastnega Huba ni bilo mogoce zagnati:", e)
            return
        lokalni = "wss://127.0.0.1:%d%s" % (g.streznik.vrata, link_hub_streznik.POT_WS)
        if self._hub() != lokalni or self._odtis() != g.streznik.odtis:
            self.nastavitve.podatki["hub_url"] = lokalni
            self.nastavitve.podatki["hub_fp"] = g.streznik.odtis
            self.nastavitve.podatki.pop("control_token", None)
            self.nastavitve.shrani()

    def _povezi_zaklenjeno(self) -> bool:
        oznaka = link_krog.oznaka_odjave()          # pred zetonom
        if oznaka == link_krog.NEZNANA_OZNAKA:
            # Ob poznejsem branju bi bila povezava videti odjavljena in bi se ustavila za vedno.
            znova = threading.Timer(5.0, lambda: self.povezava is None and self._povezi())
            znova.daemon = True
            znova.start()
            return True
        naslov = self._hub()
        zeton = self._zeton() or ""
        # Brez zetona gre samo, ce je ta naprava v krogu zaupanja (prijava s podpisom, izvoljeni hub).
        if not naslov or not self._odtis() or (not zeton and not self._v_krogu()):
            return True  # ni kaj povezati; to ni neuspeh, ki bi ga bilo treba iskati
        if self.povezava is not None:
            self.povezava.zapri()
            self.povezava = None

        povezava = link_hub.Povezava(
            naslov, zeton, self._id(), self._ime(),
            sinhronizira=bool(self.nastavitve.get("sync_bookmarks", False)),
            odtis=self._odtis(),
            dodatne_zmoznosti=(["files"] if self.datoteke is not None else [])
            + (["apps"] if self.programi is not None and self.programi.vklopljeno else [])
            + (["desktop"] if self.zaslon is not None and self.zaslon.na_voljo().get("dovoljeno") else [])
            # Kazalec kot podatek s povratkom v sliko (link_zaslon.PRVI_KAZALEC_S): samo takemu racunalniku TV poslje
            # caps "kazalec"; starejsi Linux ob napaki niti kazalca ostane brez kazalca (pregled 17. 12. 2026).
            + (["screen.cursor"] if self.zaslon is not None else [])
            # Linin zaslon (cilj "lina"): racunalnik ga zna pokazati, ce ima Lino; prizganost preveri screen.start.
            + (["screen.lina"] if self.zaslon is not None and _lina_namescena() else [])
            # Dodatni zaslon (screen.start "extend"): Safeer OS tece in evdi je nalozen.
            + (["screen.extend"] if self.zaslon is not None and _podaljsek_mozen() else [])
            # Safeer Chat: sporocila sprejema Control (in jih vpise v Sporocila Safeer OS). chat.delete: zna zahtevo za
            # izbris (payload.delete) - Android sicer »Izbrisi na vseh« zadrzi (pregled D5, core/sporocila/izbris_linka.py).
            + (["chat", "chat.delete"] if self.control else [])
            # Magnet povezave z drugih naprav odpre Safeer OS na tem racunalniku.
            + (["magnet"] if self.control and _magnet_na_voljo() else [])
            # Seznami predvajanja Medijskega centra (Safeer OS): Control jih drugim napravam da v branje (lists.get).
            + (["lists"] if self.control and _magnet_na_voljo() else [])
            # Safeer Agent (agent.ask): racunalnik razume stavek z druge naprave, ce je nastavljen jezikovni model.
            + (["agent"] if self.control and _agent_na_voljo() else [])
            # secrets.sync: kljuci in dodatki s poverilnico v ozjem krogu (core/uskladitev_kljucev.py).
            + (["secrets"] if self.control and _kljuci_na_voljo() else []),
            # Kataloga programov v prijavi ni vec: seznam naprav dobi VSAKA naprava v Linku, imena programov pa sme
            # videti samo naprava, ki ji je uporabnik tu odprl programe (apps.list, core/link_dostop).
            katalog=None,
            # Nezaupan racunalnik (link_seja): samo zeton te prijave, brez kroga zaupanja.
            v_krog=self._zaupana(),
            oznaka=oznaka,
        )
        povezava.ob_sporocilu = self._na_sporocilo_huba
        povezava.ob_stanju = self._na_stanje_povezave
        povezava.ob_krogu = self._gosti_po_vpisu
        if povezava.povezi():
            self.povezava = povezava
            return True
        if povezava.zavrnjena:
            # Sredisce te naprave ne pozna vec (ponastavitev, odstranitev): stara seznanitev
            # ne velja, stran ponudi novo s kodo - namesto vecnega »Povezujem …«.
            self._pozabi_zeton()
            self._odziv("stanje", None)
            self._odziv("napaka", {"koda": "naprava_ni_znana",
                                   "sporocilo": "Safeer Link te naprave ne pozna več. Poveži jo znova."})
            return True  # iskanje drugih sredisc tu ne pomaga
        return False

    def _pozabi_zeton(self) -> None:
        """Zeton in odtis odpadeta, naslov sredisca ostane - nova seznanitev gre tja."""
        s = self._seznanitve()
        s.pop(self._odtis() or "", None)
        self.nastavitve.podatki["seznanitve"] = s
        for kljuc in ("control_token", "hub_fp"):
            self.nastavitve.podatki.pop(kljuc, None)
        self.nastavitve.shrani()

    def _na_stanje_povezave(self, povezan: bool) -> None:
        self._odziv("povezava", povezan)
        self.zapisi_stanje_za_os()
        if not povezan and self.internet is not None:
            # Brez Linka tokovi skozi telefon nimajo kam.
            self.internet.povezava_izgubljena()
        if self.ob_povezavi is not None:
            try:
                self.ob_povezavi(povezan)
            except Exception:
                pass
        if povezan:
            return
        # Sredisce je ugasnilo ali dobilo nov naslov. Poiscemo drugega - npr. telefon prevzame,
        # ko televizor ugasne. Ce je bila ta naprava z njim ze seznanjena, se poveze brez kode.
        self._v_ozadju(self._isci_hub_dokler_ni)

    def _povezave_ni(self) -> bool:
        """True, dokler povezave ni: samo takrat ima iskanje smisel."""
        p = self.povezava
        return not (p is not None and p.tece)

    def _isci_hub_dokler_ni(self) -> None:
        """Hitro iskanje drugega Huba (0-3 s, konec ob najdbi), nato pocasno v ozadju.

        Politika zamikov je v core/link_iskanje.py; tu povemo samo, kaj je poskus, kdaj iskanje
        se ima smisel in kaj naj vidi uporabnik, ko hitro iskanje mine brez uspeha.
        """
        if getattr(self, "_iskanje_tece", False):
            return      # eno iskanje naenkrat; drugo bi samo podvajalo zahteve v omrezju
        self._iskanje_tece = True
        try:
            link_iskanje.isci_hub(
                poskus=lambda: self._poisci_hub(tiho=True),
                povezave_ni=self._povezave_ni,
                ob_neuspehu=lambda: self._odziv("hub", {"najden": False, "naslov": "", "isce_naprej": True}),
            )
        finally:
            self._iskanje_tece = False

    def _na_sporocilo_huba(self, sporocilo: dict) -> None:
        vrsta = sporocilo.get("type")
        cakajo = getattr(self, "_odstranitve", None)
        if cakajo and sporocilo.get("ref_id") in cakajo and (vrsta == "error" or str(vrsta).endswith(".ack")) and not sporocilo.get("sender"):
            izid = {"id": cakajo.pop(sporocilo["ref_id"]), "ok": True}
            sprejeto = vrsta == "trust.ack" and sporocilo.get("status") == "accepted"
            if not (sprejeto and sporocilo.get("removed") == izid["id"]):
                izid["tukaj"] = True
                # Zavrnitev (trust.ack rejected) pride od novega sredisca; vse drugo od sredisca, ki ukaza ne pozna -
                # tudi »accepted« brez dokaza izvedbe.
                if sprejeto or vrsta != "trust.ack":
                    izid["posodobi"] = True
            self._odziv("odstranjeno", izid)
            return
        if isinstance(vrsta, str) and vrsta in link_e2e.ZASCITENI_TIPI and not sporocilo.get("_zascita"):
            # Naprava, ki zascito od naprave do naprave zna (ali ta racunalnik sam), teh sporocil ne posilja
            # nezascitenih. Kar pride tako v njenem imenu, ni od nje - ali pa ga je na poti kdo razgalil.
            posiljatelj = str(sporocilo.get("sender") or "")
            if posiljatelj and link_dostop.zahteva_zascito(posiljatelj):
                link_dostop.zabelezi(posiljatelj, f"{vrsta} brez zascite")
                if vrsta == "control.command":
                    self._zavrni_nezasciten_ukaz(sporocilo, posiljatelj)
                return
        if isinstance(vrsta, str) and vrsta.startswith("internet."):
            # Tokovi Safeer Internet Gatewaya: veliko sporocil, obdelajo se takoj na tej (bralni) niti.
            if self.internet is not None:
                self.internet.obdelaj(sporocilo)
            return
        if vrsta == "cast.devices":
            self._gosti_po_vpisu()
            naprave = []
            for d in sporocilo.get("devices") or []:
                naprave.append({
                    "id": d.get("id", ""),
                    "ime": d.get("name", ""),
                    "vloga": d.get("role", "receiver"),
                    "zmoznosti": d.get("capabilities") or [],
                    # Zanka od Huba, ki tece drugje, je naslov TISTEGA Huba (link_hub_streznik.naslov_za_povezavo).
                    "naslov": link_hub_streznik.naslov_za_povezavo(d.get("ip"), self._hub()),
                    # Protocol v1 (prazno pri napravah 0.2): platforma, vrsta in katalog aplikacij.
                    "platforma": d.get("platform") or "",
                    "vrsta": d.get("kind") or "",
                    "aplikacije": d.get("apps") if isinstance(d.get("apps"), dict) else {},
                    # Fizicna naprava (isti kljuc = ista naprava); hub jo poda samo, ko pozna
                    # kljuc v krogu zaupanja. Zdruzevanje spodaj prepreci podvojene vrstice za
                    # eno napravo z vec id-ji (npr. tablica: Safeer OS + zaslon).
                    "naprava": d.get("device") or "",
                    # Kaj je tej napravi odprto na TEM racunalniku (crke d p v z; prazno = samo pomaga pri povezavi).
                    **_dostop_naprave(str(d.get("id") or "")),
                    "imeKrog": _ime_v_krogu(str(d.get("id") or "")),
                })
            self.naprave = _zdruzi_sorodne_naprave(naprave)
            self.naprave_vse = naprave
            if getattr(self, "_posiljanje", None) is not None:
                # Naprava, ki ji posiljka caka, je morda spet tu: nadaljuje takoj (core/link_posiljanje).
                self._posiljanje.zbudi()
            self._osvezi_nemo()
            self.naprave_klepeta = self._naprave_za_klepet(naprave)
            if self.control:
                # Izbrisi, ki cakajo na napravo (bila je brez povezave ali izbrisa se ni javila): morda je zdaj tu.
                self._v_ozadju(self._poslji_cakajoca_brisanja)
            self._odziv("naprave", self.naprave)
            zvok = self.zvok
            if zvok is not None and zvok.naprava and not any(n["id"] == zvok.naprava for n in naprave):
                # Naprava, ki je predvajala zvok racunalnika, je izginila iz Linka: zvok nazaj.
                self._v_ozadju(zvok.ustavi)
            self.zapisi_stanje_za_os()
            if self.internet_upravitelj is not None:
                # Telefon, ki deli internet, je prisel ali odsel.
                self._v_ozadju(self.internet_upravitelj.osvezi)
        elif vrsta == "cast.status":
            telo = sporocilo.get("payload") or {}
            self._odziv("predvajanje", {
                "naprava": sporocilo.get("device_id", ""),
                "stanje": telo.get("state", "idle"),
                "naslov": telo.get("title", ""),
                "url": telo.get("current_url", ""),
                "polozaj": telo.get("position", 0.0),
                "trajanje": telo.get("duration", 0.0),
            })
        elif vrsta == "sync.data":
            # Usklajevanje (zaznamki) sprejmemo samo od naprave iz ozjega kroga tega racunalnika.
            if link_dostop.sme_sporocilo(str(sporocilo.get("sender") or ""), "sync.data",
                                         zascita=sporocilo.get("_zascita")):
                self._prejmi_zaznamke(sporocilo.get("payload") or {})
            else:
                link_dostop.zabelezi(str(sporocilo.get("sender") or ""), "sync.data")
        elif vrsta == "pair.code":
            # Nova naprava caka na kodo. Pokazemo jo v Controlu in z istim sistemskim
            # obvestilom kot lokalno sredisce; neveljavne kode nikoli ne prikazemo.
            telo = sporocilo.get("payload") if isinstance(sporocilo.get("payload"), dict) else {}
            koda = str(telo.get("code") or "")
            if len(koda) == 6 and koda.isdigit():
                ime = str(telo.get("name") or "")[:64]
                try:
                    velja = max(1, int(telo.get("expires_in_seconds") or 300))
                except (TypeError, ValueError):
                    velja = 300
                self._odziv("kodaPrijave", {
                    "id": str(telo.get("pair_id") or ""),
                    "ime": ime,
                    "koda": koda,
                    "velja": velja,
                })
                link_hub_streznik._obvestilo_kode(ime, koda)
        elif vrsta == "pair.done":
            telo = sporocilo.get("payload") if isinstance(sporocilo.get("payload"), dict) else {}
            self._odziv("kodaPrijave", {"id": str(telo.get("pair_id") or ""), "koncano": True})
        elif vrsta in ("share.text", "share.file", "share.screen"):
            self._prejmi_deljenje(vrsta, sporocilo)
        elif vrsta == "cast.url":
            # Stran s televizorja ali druge naprave: odpremo jo v novem zavihku.
            self._prejmi_stran(sporocilo)
        elif vrsta == "control.command":
            # Daljinec Safeer Controla: ukaz izvede brskalnik, odgovor gre nazaj posiljatelju.
            self._prejmi_ukaz(sporocilo)
        elif vrsta == "chat.send":
            try:
                from core.sporocila.safeer_chat import preveri_tovor
                telo = preveri_tovor(sporocilo.get("payload") or {})
            except ValueError:
                return
            if self.control:
                self._v_ozadju(lambda: self._prejmi_klepet(sporocilo, telo))
            elif not telo.get("delete"):
                self._odziv("chat", {"vrsta": "sporocilo", "id": str(sporocilo.get("id") or ""),
                    "od": str(sporocilo.get("sender") or ""), **telo})
        elif vrsta == "chat.ack":
            vnos = self._klepet_cakajoci.get(str(sporocilo.get("ref_id") or ""))
            if vnos is not None:
                stanje = str(sporocilo.get("status") or "")
                vnos[1] = stanje if stanje in ("accepted", "queued") else str(sporocilo.get("error_code") or stanje or "zavrnjeno")
                vnos[0].set()
        elif vrsta == "chat.list":
            # Zgodovina je lokalna pri adapterju; starejsi odjemalec varno odgovori s
            # praznim seznamom, namesto da bi uvedel novo hrambo kljucev na Hubu.
            if self.povezava is not None and sporocilo.get("sender"):
                self.povezava.poslji({"id": str(int(time.time() * 1000)), "type": "chat.list.result",
                    "target": str(sporocilo.get("sender")), "ref_id": str(sporocilo.get("id") or ""),
                    "payload": {"messages": []}})
        elif vrsta == "chat.list.result":
            self._odziv("chat", {"vrsta": "seznam", "ref": str(sporocilo.get("ref_id") or ""),
                                  "sporocila": (sporocilo.get("payload") or {}).get("messages") or []})
        elif vrsta in ("control.result", "control.ack"):
            self._ukaz_odziv(sporocilo)

    def _zavrni_nezasciten_ukaz(self, sporocilo: dict, posiljatelj: str) -> None:
        """Odgovor na ukaz, ki je prisel brez zascite v imenu naprave, ki zascito zna. Gre NEZASCITEN tistemu, ki je
        ukaz poslal (oznaka sredisca): starejsi program iste naprave (isti kljuc, se brez zascite) tako dobi sporocilo
        »posodobi Safeer« namesto izteka casa. Zavrnitev ne nosi nobene vsebine; ponarejevalec iz nje izve le to, kar
        naprava ze prijavlja srediscu - da zascito zahteva."""
        from core import link_daljinec
        povezava = self.povezava
        if povezava is None:
            return
        telo = sporocilo.get("payload") or {}
        dejanje = str(telo.get("action", "") or "") if isinstance(telo, dict) else ""
        try:
            povezava.poslji_nezasciteno(link_daljinec.sporocilo_izida(
                posiljatelj, str(sporocilo.get("id", "") or ""), dejanje,
                {"ok": False, "message": "Ukaz ni prišel zaščiten. Posodobi Safeer na napravi, ki ga pošilja.",
                 "code": "zascita"}))
        except Exception:  # noqa: BLE001
            pass

    def _prejmi_ukaz(self, sporocilo: dict) -> None:
        from core import link_daljinec
        posiljatelj = str(sporocilo.get("sender", "") or "")
        ref_id = str(sporocilo.get("id", "") or "")
        telo = sporocilo.get("payload") or {}
        dejanje = str(telo.get("action", "") or "")
        parametri = telo.get("params") if isinstance(telo.get("params"), dict) else telo

        def koncaj(izid: dict) -> None:
            povezava = self.povezava
            if povezava is not None and posiljatelj:
                try:
                    povezava.poslji(link_daljinec.sporocilo_izida(posiljatelj, ref_id, dejanje, izid))
                except Exception as e:  # noqa: BLE001
                    print(f"[SafeerLink] Odgovora na ukaz ni bilo mogoče poslati: {e}")

        zascita = str(sporocilo.get("_zascita") or "")
        if zascita and not link_dostop.ujema_zascito(posiljatelj, zascita):
            # Oznako zascitenega ukaza vpise preverjena seja; ce ne pripada kljucu, ukaz ni od naprave, za katero se
            # izdaja (sedmi pregled, 25. 10. 2026). Seja zaslona bi sicer veljala za drugo oznako kot dovoljenje.
            link_dostop.zabelezi(posiljatelj, f"{dejanje} (oznaka ne pripada kljucu)")
            koncaj(link_dostop.zavrnitev(dejanje))
            return
        if not link_dostop.sme_dejanje(posiljatelj, dejanje, zascita=zascita or None):
            # Naprava je v Safeer Linku (pomaga pri povezavi), a ji uporabnik tega na TEM racunalniku ni odprl:
            # zavrne racunalnik sam, ne glede na to, kaj druga naprava kaze ali skriva.
            link_dostop.zabelezi(posiljatelj, dejanje)
            # Zasciten ukaz, manjka ena zmoznost in naprava je v krogu: uporabnik TEGA racunalnika dobi obvestilo z
            # Dovoli / Zavrni (nezasciten ukaz dobi "none" - posiljatelja vpise sredisce).
            # Naprava izve le, da prosnja caka (ali da je zavrnjena) - stara oblika zavrnitve ostane nespremenjena.
            # "background": true - naprava je vprasala v ozadju (predpomnjenje), ne na uporabnikov ukaz: brez obvestila.
            v_ozadju = isinstance(parametri, dict) and parametri.get("background") is True
            stanje, zmoznost = link_dostop.prosnja_ob_zavrnitvi(
                posiljatelj, link_dostop.zahteva_dejanja(dejanje), zascita=sporocilo.get("_zascita"), v_ozadju=v_ozadju)
            koncaj(link_dostop.z_prosnjo(link_dostop.zavrnitev(dejanje), stanje, zmoznost))
            return

        def izvedi() -> bool:
            # Dovoljenje je bilo preverjeno na bralni niti; do izvedbe na glavni niti ga je uporabnik morda vzel (umik
            # iz ozjega kroga) - preverimo znova tik pred izvedbo (sedmi pregled, 25. 10. 2026: TOCTOU).
            if not link_dostop.sme_dejanje(posiljatelj, dejanje, zascita=zascita or None):
                link_dostop.zabelezi(posiljatelj, dejanje)
                koncaj(link_dostop.zavrnitev(dejanje))
                return False
            if self.control:
                link_daljinec.izvedi_control(dejanje, parametri, self.odpri_naslov, koncaj,
                                             datoteke=self.datoteke, posiljatelj=posiljatelj, hub_url=self._hub(),
                                             programi=self.programi, zaslon=self.zaslon, predvajanje=self.predvajanje,
                                             zascita=zascita)
                return False
            if self.starsevsko is None:
                koncaj(link_daljinec.izid(False, "Brskalnik ni odprt"))
                return False
            link_daljinec.izvedi(self.starsevsko, dejanje, parametri, self.odpri_naslov, koncaj)
            return False
        GLib.idle_add(izvedi)

    # ------------------------------------------------------------------
    # Deljenje: sprejem
    # ------------------------------------------------------------------

    def _prejmi_stran(self, sporocilo: dict) -> None:
        od = str(sporocilo.get("sender_name") or sporocilo.get("sender") or "naprava")
        telo = sporocilo.get("payload") or {}
        url = str(telo.get("url", "") or "").strip()
        sprejeto = url.startswith("http://") or url.startswith("https://")
        prosnja = None
        if sprejeto and not link_dostop.sme_sporocilo(str(sporocilo.get("sender") or ""), "cast.url",
                                                      zascita=sporocilo.get("_zascita")):
            # Stran se tu odpre sama, zato samo od naprave, ki ji je uporabnik odprl predvajalnik.
            link_dostop.zabelezi(str(sporocilo.get("sender") or ""), "cast.url")
            sprejeto = False
            prosnja = link_dostop.prosnja_ob_zavrnitvi_sporocila(str(sporocilo.get("sender") or ""), "cast.url",
                                                                 zascita=sporocilo.get("_zascita"))
        povezava = self.povezava
        if povezava is not None:
            potrditev = {
                "id": str(int(time.time() * 1000)),
                "type": "cast.ack",
                "ref_id": str(sporocilo.get("id", "") or ""),
                "status": "accepted" if sprejeto else "rejected",
            }
            if prosnja is not None:
                potrditev["access_request"], potrditev["capability"] = prosnja
            try:
                povezava.poslji(potrditev)
            except Exception:
                pass
        if not sprejeto:
            return
        self._odziv("prejeto", {"vrsta": "stran", "od": od, "url": url, "naslov": str(telo.get("title", "") or "")})

        def odpri():
            try:
                self.odpri_naslov(url)
            except Exception as e:  # noqa: BLE001
                print(f"[SafeerLink] Strani ni bilo mogoče odpreti: {e}")
            return False
        GLib.idle_add(odpri)

    def _prejmi_deljenje(self, vrsta: str, sporocilo: dict) -> None:
        od = str(sporocilo.get("sender_name") or sporocilo.get("sender") or "naprava")
        telo = sporocilo.get("payload") or {}
        if vrsta == "share.text":
            besedilo = str(telo.get("text", "") or "")
            self._odziv("prejeto", {"vrsta": "besedilo", "od": od, "besedilo": besedilo})
            GLib.idle_add(self._pokazi_besedilo, od, besedilo)
        elif vrsta == "share.screen":
            dejanje = str(telo.get("action", "") or "")
            if dejanje == "start" and not link_dostop.sme_sporocilo(str(sporocilo.get("sender", "") or ""), "share.screen", "start"):
                # Zaslon druge naprave se tu odpre sam (z moznostjo upravljanja), zato samo od naprave, ki ji je
                # uporabnik odprl zaslon in upravljanje.
                # Prosnje za dostop tu ni: share.screen nikoli ne pride zasciten (ni v link_e2e.ZASCITENI_TIPI), prosnja
                # pa velja samo za zasciteno sporocilo (core/link_dostop). Zaslon naprava zaprosi z ukazom screen.start.
                link_dostop.zabelezi(str(sporocilo.get("sender", "") or ""), "share.screen")
                return
            if dejanje == "start":
                posiljatelj = str(sporocilo.get("sender", "") or "")
                id_deljenja = str(telo.get("id", "") or "")
                self.gledani_zaslon = posiljatelj
                self.gledani_zaslon_id = id_deljenja
                pot = str(telo.get("path", "") or "")
                # Novejse naprave posljejo odtis izrecno; pri starejsih je sporocilo prislo po
                # ze pripeti povezavi z istim Hubom, zato uporabimo njen pripeti odtis.
                odtis = str(telo.get("fp") or telo.get("fingerprint") or telo.get("odtis")
                            or sporocilo.get("fp") or sporocilo.get("fingerprint") or self._odtis() or "")
                if pot.startswith("/"):
                    self._v_ozadju(lambda: self._odpri_deljeni_zaslon(posiljatelj, id_deljenja, pot, odtis))
                else:
                    url = str(telo.get("url", "") or "")
                    if url.startswith("https://") and odtis:
                        self._v_ozadju(lambda: self._odpri_zaslon_s_huba(url, odtis))
            elif dejanje == "stop":
                id_deljenja = str(telo.get("id", "") or "")
                if not self.gledani_zaslon_id or not id_deljenja or id_deljenja == self.gledani_zaslon_id:
                    self.gledani_zaslon = ""
                    self.gledani_zaslon_id = ""
                    if self.zapri_deljeni_zaslon is not None:
                        GLib.idle_add(lambda: (self.zapri_deljeni_zaslon(), False)[1])
            self._odziv("prejeto", {"vrsta": "zaslon", "od": od, "dejanje": dejanje})
        elif vrsta == "share.file":
            if not str(telo.get("path", "") or ""):
                return
            posiljatelj = str(sporocilo.get("sender", "") or "")
            # Ozji krog brez vprasanja v mapo prenosov, sirsi krog z vprasanjem (core/link_prejem, 18. 10. 2026).
            tovor = dict(telo, _posiljatelj=posiljatelj)
            self._v_ozadju(lambda: self.prejem_datotek().prispela(posiljatelj, od, tovor,
                                                                   sporocilo.get("_zascita") or None))

    def _prevzemi_datoteko(self, posiljatelj: str, telo: dict) -> tuple:
        """Datoteko iz share.file prenese v mapo prenosov. Pot v sporocilu je relativna na sredisce, ki je datoteko
        sprejelo: nase (racunalnik jo odda nam) ali posiljateljevo (oddal jo je svojemu, sporocilo je prislo cez
        sosede). Vprasamo po vrsti. Caka na omrezje - vedno iz delovne niti."""
        sredisca = [(self._hub(), self._odtis() or "")]
        sredisce, _koda = self._sredisce_naprave(posiljatelj)
        if sredisce is not None:
            sredisca.append(sredisce)
        return link_deljenje.prevzemi_pri_srediscih(sredisca, str(telo.get("path", "") or ""),
                                                    str(telo.get("name", "") or "datoteka"),
                                                    str(telo.get("sha256", "") or ""),
                                                    podmapa=str(telo.get("dir", "") or ""),
                                                    velikost=_velikost_tovora(telo))

    def prejem_datotek(self):
        """Ena instanca core/link_prejem.Prejem za ta Link (prvic ob prvi prejeti datoteki)."""
        if getattr(self, "_prejem", None) is None:
            from core import link_prejem, obvestila, os_datoteke

            def obvesti(ident, naslov, besedilo, gumbi=None, privzeto=None, prioriteta="normal"):
                obvestila.poslji(naslov, besedilo, ident, gumbi=gumbi, privzeto=privzeto, prioriteta=prioriteta,
                                 app=self._aplikacija())

            def pokazi(pot: str) -> None:
                # Nemo z oznaceno datoteko; brez Nema mapa s privzetim programom.
                if not os_datoteke.pokazi_v_mapi(pot):
                    os_datoteke.odpri(os.path.dirname(pot) if os.path.isfile(pot) else pot)

            def ob_prejemu(od: str, pot: str) -> None:
                self._odziv("prejeto", {"vrsta": "datoteka", "od": od, "ime": os.path.basename(pot),
                                        "mapa": os.path.dirname(pot)})

            # Tovor nosi id posiljatelja (_posiljatelj): po njem _prevzemi_datoteko najde njegovo sredisce.
            self._prejem = link_prejem.Prejem(
                prevzemi=lambda t: self._prevzemi_datoteko(str(t.get("_posiljatelj") or ""), t),
                obvesti=obvesti,
                brez_vprasanja=link_dostop.prejem_brez_vprasanja,
                odpri=os_datoteke.odpri, pokazi=pokazi, jezik=self._jezik,
                umakni=lambda ident: obvestila.umakni(ident, self._aplikacija()),
                v_ozadju=self._v_ozadju, ob_prejemu=ob_prejemu)
        return self._prejem

    def _aplikacija(self):
        """Gio.Application, ki gosti ta Link (Safeer Control ali brskalnik), za gumbe obvestil; None = D-Bus."""
        try:
            okno = self.okno or self.starsevsko
            app = okno.get_application() if okno is not None else None
            if app is None:
                from gi.repository import Gio
                app = Gio.Application.get_default()
            return app
        except Exception:  # noqa: BLE001
            return None

    def _odpri_deljeni_zaslon(self, posiljatelj: str, id_deljenja: str, pot: str, odtis: str) -> None:
        """Stran gledalca je pri sredisci, ki je deljenje sprejelo: nasem (racunalnik ga zacne pri nas -
        docs/LINK-MESH.md, pravilo 9) ali posiljateljevem (telefon ga zacne pri svojem, sporocilo je prislo cez
        sosede). Vprasamo po vrsti, kot pri prejeti datoteki. Caka na omrezje - vedno v ozadju."""
        sredisca = [(self._hub(), odtis)]
        sredisce, _koda = self._sredisce_naprave(posiljatelj)
        if sredisce is not None:
            sredisca.append(sredisce)
        url, odtis_sredisca = link_deljenje.gledalec_pri_srediscih(sredisca, pot)
        if not url:
            print("[SafeerLink] Deljeni zaslon: strani gledalca ni pri nobenem sredisci (deljenje je morda ze koncano).")
            return
        if self.gledani_zaslon_id != id_deljenja:
            return          # deljenje se je med iskanjem koncalo (ali se je zacelo drugo): okna ne odpiramo
        self._odpri_zaslon_s_huba(url, odtis_sredisca)

    def _odpri_zaslon_s_huba(self, url: str, odtis: str) -> None:
        """Stran gledalca prihaja s Huba (https, samopodpisano): brskalniku najprej povemo, da
        temu potrdilu - in samo temu - zaupa, potem odpremo zavihek."""
        try:
            from urllib.parse import urlparse
            gostitelj = urlparse(url).hostname or ""
            if self.dovoli_potrdilo is not None:
                pem = link_tls.potrdilo_pem(url, odtis)
                if pem:
                    GLib.idle_add(lambda: (self.dovoli_potrdilo(pem, gostitelj), False)[1])
        except Exception as e:  # noqa: BLE001
            print(f"[SafeerLink] Potrdila Huba ni bilo mogoče dovoliti: {e}")
        def odpri():
            try:
                (getattr(self, "odpri_zaslon", None) or self.odpri_naslov)(url)
            except Exception as e:  # noqa: BLE001
                print(f"[SafeerLink] Zaslona ni bilo mogoče odpreti: {e}")
            return False
        GLib.idle_add(odpri)

    def _pokazi_besedilo(self, od: str, besedilo: str) -> bool:
        try:
            cisto = besedilo.strip()
            je_povezava = (cisto.startswith("http://") or cisto.startswith("https://")) and " " not in cisto
            gumbi = ["Kopiraj"] + (["Odpri"] if je_povezava else []) + ["V redu"]

            def odgovor(i):
                if i == 0:
                    try:
                        _v_odlozisce(besedilo)
                    except Exception:
                        pass
                elif i == 1 and je_povezava:
                    try:
                        self.odpri_naslov(cisto)
                    except Exception:
                        pass
            _vprasaj(self.starsevsko, "💬 " + od, besedilo[:4000], gumbi, odgovor)
        except Exception as e:  # noqa: BLE001
            print(f"[SafeerLink] Besedila ni bilo mogoče pokazati: {e}")
        return False

    # ------------------------------------------------------------------
    # Deljenje: posiljanje
    # ------------------------------------------------------------------

    def _deljenje_stanje(self) -> dict:
        d = self.deljenje_zaslona
        if d is None:
            return {"tece": False, "cilj": "", "ime": "", "napaka": ""}
        return d.stanje()

    def _deljenje(self, vrsta: str, stanje: str, cilj: str, ime: str = "", sporocilo: str = "",
                  odstotek: int = -1, koda: str = "", zasedena_od: str = "") -> None:
        podatki = {"vrsta": vrsta, "stanje": stanje, "cilj": cilj, "ime": ime, "sporocilo": sporocilo,
                   "koda": koda, "zasedenaOd": zasedena_od}
        if odstotek >= 0:
            podatki["odstotek"] = odstotek
        self._odziv("deljenje", podatki)

    def _poslji_besedilo(self, id_naprave: str = "", besedilo: str = "") -> None:
        cisto = (besedilo or "").strip()
        if not cisto:
            return
        if not (self._hub() and self._odtis()):
            self._odziv("napaka", {"koda": "hub_ni_znan", "sporocilo": "Hub ni znan."})
            return
        self._deljenje("besedilo", "posiljam", id_naprave)
        ok, n = self.poslji_besedilo_napravi(id_naprave, cisto)
        if ok:
            self._deljenje("besedilo", "poslano", id_naprave)
        else:
            self._deljenje("besedilo", "napaka", id_naprave, sporocilo=n["sporocilo"], koda=n["koda"], zasedena_od=n["zasedenaOd"])

    def poslji_besedilo_napravi(self, id_naprave: str, besedilo: str) -> Tuple[bool, Dict[str, str]]:
        """Besedilo ali povezava napravi prek sredisca (POST /cast/share/text; cez sosednja sredisca gre kot
        sporocilo). Vrne (uspeh, napaka). Klic caka na odgovor sredisca - vedno iz delovne niti."""
        cisto = (besedilo or "").strip()
        if not cisto:
            return False, {"sporocilo": "Besedilo je prazno.", "koda": "prazno_besedilo", "zasedenaOd": ""}
        # Zeton za HTTP: zeton seznanitve ali sejni zeton s podpisom (racunalnik, ki je sam sredisce, zetona
        # seznanitve nima - do 2.1.44 je tu takoj odgovoril »Hub ni znan«).
        zeton = self._zeton_http() if (self._hub() and self._odtis()) else None
        if not zeton:
            return False, {"sporocilo": "Hub ni znan.", "koda": "hub_ni_znan", "zasedenaOd": ""}
        return link_deljenje.poslji_besedilo(self._hub(), zeton, self._odtis() or "", self._id(), id_naprave, cisto)

    def _izberi_datoteko(self, id_naprave: str = "") -> None:
        if not (self._hub() and self._odtis() and (self._zeton() or self._v_krogu())):
            self._odziv("napaka", {"koda": "hub_ni_znan", "sporocilo": "Hub ni znan."})
            return
        # Vec datotek naenkrat (lastnik, 18. 10. 2026); prej je sla samo prva izbrana.
        _izberi_poti(self.okno or self.starsevsko, "Pošlji datoteko — Safeer Link", "Pošlji", False,
                     lambda poti: self.poslji_datoteke(id_naprave, poti), vec=True)

    # ------------------------------------------------------------------ vlecenje datotek na napravo (GTK4)
    def _na_vlecene_datoteke(self, kontekst) -> None:
        """Ob vstopu vlecenja v okno preberemo seznam datotek iz Gdk.Drop (stran ga ne vidi). Novo vlecenje prejsnje
        pozabi - tudi ce ne prinasa datotek. Datoteke iz drugih programov (Nemo, XWayland, Electron) in iz portala
        dokumentov v Flatpaku (/run/user/<uid>/doc/...) bere os_datoteke.preberi_vlecene."""
        def prebrano(spust, poti) -> None:
            if poti and spust is self._vleceno_kontekst:
                self._vlecene_poti = poti
        try:
            if kontekst is None:
                return
            if kontekst is not self._vleceno_kontekst:
                self._vleceno_kontekst, self._vlecene_poti = kontekst, []
            from core import os_datoteke
            os_datoteke.preberi_vlecene(kontekst, prebrano)
        except Exception as e:  # noqa: BLE001
            print("[SafeerLink] vlecenje:", e, flush=True)

    def _poslji_spuscene(self, id_naprave: str = "") -> None:
        """Stran: uporabnik je datoteke spustil na napravo. Poti vzamemo enkrat (po prevzemu jih pozabimo)."""
        poti, self._vlecene_poti = list(getattr(self, "_vlecene_poti", None) or []), []
        if poti and id_naprave:
            self.poslji_datoteke(str(id_naprave), poti)
        else:
            print("[SafeerLink] spust brez datotek tega racunalnika (ali brez naprave) - nic za poslati", flush=True)

    # ------------------------------------------------------------------ posiljanje datotek (ena vrsta)
    def posiljanje_datotek(self):
        """Ena vrsta posiljanja (core/link_posiljanje) za stran Linka, Datoteke Safeer OS (D-Bus) in Nemo (safeerctl):
        posiljka pocaka na napravo, ki je ni, in nadaljuje, ko se vrne; zadnja naprava je prva v menijih."""
        if getattr(self, "_posiljanje", None) is not None:
            return self._posiljanje
        # Klicejo jo glavna nit (zagon Controla, stran) in niti D-Bus (Safeer OS, safeerctl): vrsta mora biti ena, sicer
        # bi se shranjene posiljke obnovile dvakrat.
        with _POSILJANJE_ZAKLEP:
            return self._ustvari_posiljanje()

    def _ustvari_posiljanje(self):
        if getattr(self, "_posiljanje", None) is None:
            from core import link_posiljanje
            # Safeer Control: nekoncane posiljke prezivijo ponovni zagon (vrsta ob nastavitvah Controla, samo poti).
            shramba = None
            if getattr(self, "control", False):
                try:
                    shramba = os.path.join(os.path.dirname(self.nastavitve.pot), "posiljanje-vrsta.json")
                except Exception:  # noqa: BLE001 - brez poti nastavitev vrsta ostane v pomnilniku
                    shramba = None
            self._posiljanje = link_posiljanje.Posiljanje(
                self.poslji_datoteko_napravi,
                lambda i: next((str(n.get("ime") or "") for n in self.naprave if n.get("id") == i), "")
                or self._ime_znane(i),
                dosegljiva=lambda i: any(n.get("id") == i for n in self.naprave),
                ob_spremembi=self._ob_posiljanju,
                zabelezi=self._zabelezi_zadnjo,
                shramba=shramba)
            if shramba:
                self._posiljanje.obnovi()
        return self._posiljanje

    def poslji_datoteke(self, id_naprave: str, poti: List[str], obvesti: bool = False) -> dict:
        izid = self.posiljanje_datotek().zacni(str(id_naprave or ""), [str(p) for p in poti or []], obvesti=obvesti)
        if not izid.get("ok"):
            self._deljenje("datoteka", "napaka", str(id_naprave or ""), "", koda=str(izid.get("koda") or ""))
        return izid

    def _zabelezi_zadnjo(self, id_naprave: str) -> None:
        from core import link_posiljanje
        link_posiljanje.zabelezi_zadnjo(self.nastavitve, id_naprave)
        self._osvezi_nemo()

    def naprave_za_posiljanje(self) -> List[dict]:
        """Druge naprave, ki sprejmejo datoteko (zmoznost "file"), zadnja uporabljena prva."""
        from core import link_posiljanje
        nas = self._id()
        naprave = [dict(n, zadnjic=link_posiljanje.zadnjic(self.nastavitve, n.get("id", ""))) for n in self.naprave
                   if n.get("id") and n.get("id") != nas and not n.get("jaz") and "file" in (n.get("zmoznosti") or [])]
        return link_posiljanje.razvrsti(naprave)

    def _ime_znane(self, id_naprave: str) -> str:
        """Ime naprave, ki je zdaj ni v Linku, a je ze sprejemala datoteke (posiljka nanjo caka)."""
        try:
            from core import link_posiljanje
            return link_posiljanje.ime_znane(self.nastavitve, id_naprave)
        except Exception:  # noqa: BLE001
            return ""

    def sme_posiljati(self, id_naprave: str) -> bool:
        """Ali sme Control zaceti posiljanje tej napravi: je v Linku ali je znana naprava iz kroga zaupanja, ki je zdaj
        ni (posiljka pocaka nanjo)."""
        i = str(id_naprave or "")
        if not i:
            return False
        if any(n.get("id") == i for n in list(self.naprave) + list(getattr(self, "naprave_vse", None) or [])):
            return True
        try:
            return any(n.get("id") == i for n in self.naprave_za_nemo())
        except Exception as e:  # noqa: BLE001
            print("[SafeerLink] posiljanje:", e, flush=True)
            return False

    def naprave_za_nemo(self) -> List[dict]:
        """Naprave za »Poslji na …« v Nemu: zdaj v Linku in znane, ki jih zdaj ni (posiljka pocaka nanje), dokler so v
        krogu zaupanja tega racunalnika."""
        from core import link_krog, link_posiljanje
        zdaj = self.naprave_za_posiljanje()

        def je_clan(i: str) -> bool:
            return link_krog.krog().clan_za_id(i) is not None
        try:
            link_posiljanje.zabelezi_znane(self.nastavitve, zdaj, je_clan=je_clan)
        except Exception as e:  # noqa: BLE001 - brez zapisa ostanejo v meniju samo dosegljive
            print("[SafeerLink] znane naprave:", e, flush=True)
        return link_posiljanje.za_meni(zdaj, self.nastavitve, je_clan)

    def _osvezi_nemo(self) -> None:
        """Safeer Control: dejanja »Poslji na …« v Nemu (core/link_nemo) za naprave, ki zdaj sprejmejo datoteke, in
        znane naprave, ki jih zdaj ni (posiljka pocaka, da se vrnejo)."""
        if not getattr(self, "control", False):
            return
        try:
            from core import link_nemo
            link_nemo.zapisi(self.naprave_za_nemo())
        except Exception as e:  # noqa: BLE001
            print("[SafeerLink] Nemo:", e, flush=True)

    def _ob_posiljanju(self, s: dict) -> None:
        """Sprememba posiljke: stran Linka dobi napredek, posiljanje iz Nema (obvesti) se namizno obvestilo."""
        stanje = str(s.get("stanje") or "")
        cilj = str(s.get("idNaprave") or "")
        if stanje == "napaka":
            # Brez okna z napako (lastnik, 18. 10. 2026): stran pove kodo, dnevnik razlog.
            print("[SafeerLink] posiljanje napravi %s ni uspelo: %s %s" % (cilj, s.get("koda"), s.get("sporocilo") or ""),
                  flush=True)
        self._deljenje("datoteka", stanje, cilj, str(s.get("ime") or ""), str(s.get("sporocilo") or ""),
                       odstotek=int(s.get("odstotek") or 0), koda=str(s.get("koda") or ""),
                       zasedena_od=str(s.get("zasedenaOd") or ""))
        if s.get("obvesti"):
            self._obvestilo_posiljanja(s)

    def _obvestilo_posiljanja(self, s: dict) -> None:
        from core import link_posiljanje, obvestila
        stanje = str(s.get("stanje") or "")
        ident = "safeer-posiljanje-" + str(s.get("id") or "")
        app = self._aplikacija()
        if stanje == "napaka":
            obvestila.umakni(ident, app)
            return
        # Napredek v obvestilu samo ob spremembi stanja (ne ob vsakem odstotku).
        prej = getattr(self, "_obvestila_posiljanja", {})
        self._obvestila_posiljanja = prej
        if prej.get(ident) == stanje:
            return
        prej[ident] = stanje
        if stanje == "poslano":
            prej.pop(ident, None)
        if len(prej) > 64:
            prej.pop(next(iter(prej)), None)
        naslov, telo = link_posiljanje.obvestilo(self._jezik(), s)
        gumbi = []
        if stanje == "caka":
            pid = str(s.get("id") or "")
            gumbi = [("preklici", link_posiljanje.besedilo_obvestila(self._jezik(), "preklici"),
                      lambda: self.posiljanje_datotek().preklici(pid))]
        obvestila.poslji(naslov, telo, ident, gumbi=gumbi, app=app)

    # Deljene mape (Safeer Control): stran pokaze seznam, uporabnik doda ali odstrani mapo.
    def dodaj_deljeno_mapo(self, starsevsko: Optional[Gtk.Window] = None) -> None:
        """Izbira map (lahko vec hkrati), ki jih sme televizor videti. Klice stran ali pladenj."""
        if self.datoteke is None:
            return

        def izbrane(poti):
            self.datoteke.nastavi(self.datoteke.poti() + poti)
            self._odziv_mape()
        _izberi_poti(starsevsko or self.okno or self.starsevsko, "Mape za televizor — Safeer Control", "Deli", True, izbrane)

    def _dodaj_deljeno_mapo(self) -> None:
        self.dodaj_deljeno_mapo()

    def _odstrani_deljeno_mapo(self, i) -> None:
        if self.datoteke is None:
            return
        try:
            self.datoteke.odstrani(int(i))
        except (TypeError, ValueError):
            return
        self._odziv_mape()

    def poslji_datoteko_napravi(self, id_naprave: str, pot: str,
                                napredek: Optional[Callable[[int], None]] = None,
                                mapa: str = "") -> Tuple[bool, Dict[str, str]]:
        """Datoteko odda sredisci za napravo (PUT /cast/file); sredisce pove cilju, ta jo prevzame in preveri.
        Vrne (uspeh, napaka). Klic caka do konca oddaje - vedno iz delovne niti."""
        if not (self._hub() and self._odtis()):
            return False, {"sporocilo": "Hub ni znan.", "koda": "hub_ni_znan", "zasedenaOd": ""}
        # Link Mesh: naprava ima svoje sredisce in datoteko prevzame pri NJEM - zato jo oddamo tja (prijava s
        # podpisom, kot sosednja povezava). Pri nasem sredisci ostane samo naprava, ki je prijavljena neposredno nanj.
        sredisce, koda = self._sredisce_naprave(id_naprave)
        if koda:
            return False, {"sporocilo": link_deljenje.SPOROCILA_SREDISCA.get(koda, koda), "koda": koda, "zasedenaOd": ""}
        if sredisce is not None:
            naslov, odtis = sredisce
            nas_id = getattr(getattr(self, "_hub_gostitelj", None), "nas_id", "") or self._id()
            seja = link_hub.seja_s_podpisom(naslov, nas_id, odtis, self._ime())
            if not seja:
                koda = "sredisce_naprave_ni_dosegljivo"
                return False, {"sporocilo": link_deljenje.SPOROCILA_SREDISCA[koda], "koda": koda, "zasedenaOd": ""}
            return link_deljenje.poslji_datoteko(naslov, seja, odtis, nas_id, id_naprave, pot, napredek=napredek, mapa=mapa)
        zeton = self._zeton_http()
        if not zeton:
            return False, {"sporocilo": "Hub ni znan.", "koda": "hub_ni_znan", "zasedenaOd": ""}
        return link_deljenje.poslji_datoteko(self._hub(), zeton, self._odtis() or "", self._id(), id_naprave, pot,
                                             napredek=napredek, mapa=mapa)

    def _sredisce_naprave(self, id_naprave: str) -> tuple:
        """Sredisce druge naprave, kadar to ni nase: ((naslov, odtis), "") | (None, "") | (None, koda)."""
        g = getattr(self, "_hub_gostitelj", None)
        hub = getattr(getattr(g, "streznik", None), "hub", None) if g is not None else None
        try:
            return link_mesh.sredisce_naprave(hub, getattr(g, "mesh", None), id_naprave)
        except Exception as e:  # noqa: BLE001 - brez tega podatka ravnamo kot doslej (lastno sredisce)
            print("[SafeerLink] sredisce naprave:", e)
            return None, ""

    def _sredisce_za_zaslon(self, id_naprave: str) -> tuple:
        """Sredisce, ki napravi pokaze nas zaslon (link_deljenje.sredisce_za_zaslon). Caka na omrezje."""
        g = getattr(self, "_hub_gostitelj", None)
        nas_id = getattr(g, "nas_id", "") or self._id()

        def seja(naslov: str, odtis: str) -> tuple:
            return link_hub.seja_s_podpisom(naslov, nas_id, odtis, self._ime()), nas_id

        def lastno() -> tuple:
            # Naprava brez svojega sredisca: pokaze ji ga sredisce, na katero smo prijavljeni - tudi nase (od
            # kroga 109 zaslon posreduje tudi sredisce racunalnika).
            zeton = self._zeton_http()
            if not zeton:
                return None, "hub_ni_znan"
            return (self._hub(), zeton, self._odtis() or "", self._id()), ""

        return link_deljenje.sredisce_za_zaslon(self._sredisce_naprave, seja, lastno, id_naprave)

    def _zacni_deljenje_zaslona(self, id_naprave: str = "", ime_naprave: str = "") -> None:
        # Zetona seznanitve tu ne zahtevamo: Control z lastnim srediscem ga nima, sejo dobi v delovni niti.
        if not (self._hub() and self._odtis()):
            self._deljenje("zaslon", "napaka", id_naprave, ime_naprave,
                           link_deljenje.SPOROCILA_ZASLONA["hub_ni_znan"], koda="hub_ni_znan")
            return
        na_voljo, razlog = link_deljenje.DeljenjeZaslona.zajem_na_voljo()
        if not na_voljo:
            self._deljenje("zaslon", "napaka", id_naprave, ime_naprave, razlog, koda="ni_zajema")
            return
        if self.deljenje_zaslona is not None and self.deljenje_zaslona.tece:
            self.deljenje_zaslona.ustavi()
        d = link_deljenje.DeljenjeZaslona(self._hub(), self._zeton() or "", self._odtis() or "",
                                          self._id(), id_naprave, ime_naprave,
                                          ob_spremembi=self._na_spremembo_zaslona,
                                          sredisce=lambda: self._sredisce_za_zaslon(id_naprave))
        self.deljenje_zaslona = d
        d.zacni()

    def _na_spremembo_zaslona(self, s: dict) -> None:
        self._deljenje("zaslon", "tece" if s.get("tece") else "koncano", s.get("cilj", ""), s.get("ime", ""),
                       s.get("napaka", ""), koda=s.get("koda", ""), zasedena_od=s.get("zasedenaOd", ""))

    def _koncaj_deljenje_zaslona(self) -> None:
        if self.deljenje_zaslona is not None:
            self.deljenje_zaslona.ustavi()

    def _nastavi_dostop(self, id_naprave: str = "", crke: str = "", zmoznost: str = "", vklop: object = None) -> None:
        """Uporabnik je v oknu Safeer Link napravi vklopil ali izklopil eno stikalo (core/link_dostop). Racunalnik uporabi
        samo DEJANJE (`zmoznost`, `vklop`), ne nabora `crke`, ki ga okno kaze: iz nabora je ponovljen dogodek ali okno s
        starim stanjem (po umiku iz kroga) dal ozji krog in domaco mapo (pregled 38, O1). Brez veljavnega dejanja se nic
        ne spremeni - okno pokaze dejansko stanje in napako."""
        id_naprave = str(id_naprave or "")
        try:
            # Stikala okna so izrecna privolitev: vklop da ozji krog, izklop samo vzame (link_dostop.preklopi_ozji_krog).
            ok = (isinstance(zmoznost, str) and zmoznost in link_dostop.VSE_ZMOZNOSTI and isinstance(vklop, bool)
                  and link_dostop.preklopi_ozji_krog(id_naprave, zmoznost, vklop))
        except Exception as e:  # noqa: BLE001
            print(f"[SafeerLink] Dostopa ni bilo mogoče shraniti: {e}")
            ok = False
        self._po_spremembi_dostopa(id_naprave, ok)

    def _dovoli_domaco_mapo(self, id_naprave: str = "") -> None:
        """»Dovoli domaco mapo« v oknu Safeer Link: naprava v ozjem krogu iz prejsnje razlicice dobi domaco mapo
        (core/link_dostop.dovoli_domaco_mapo); ostala dovoljenja ostanejo."""
        id_naprave = str(id_naprave or "")
        try:
            ok = link_dostop.dovoli_domaco_mapo(id_naprave)
        except Exception as e:  # noqa: BLE001
            print(f"[SafeerLink] Domace mape ni bilo mogoce dovoliti: {e}")
            ok = False
        if threading.current_thread() is threading.main_thread():
            self._po_spremembi_dostopa(id_naprave, ok)
        else:
            # Seznam naprav in okno samo na glavni niti (kot ob odvzemu iz druge niti).
            GLib.idle_add(lambda: (self._po_spremembi_dostopa(id_naprave, ok), False)[1])

    def _po_spremembi_dostopa(self, id_naprave: str, ok: bool) -> None:
        """Seznam naprav in okno dobita nov dostop naprave (po stikalih v oknu ali po »Dovoli« v obvestilu)."""
        idji = [id_naprave]
        try:
            jedro = link_dostop.jedro(id_naprave)
            for seznam in (self.naprave, getattr(self, "naprave_vse", None)):
                for n in seznam or []:
                    if jedro and link_dostop.jedro(str(n.get("id") or "")) == jedro:
                        n.update(_dostop_naprave(str(n.get("id") or "")))
                        if str(n.get("id") or "") not in idji:
                            idji.append(str(n.get("id") or ""))
        except Exception as e:  # noqa: BLE001
            print(f"[SafeerLink] Dostop v seznamu naprav: {e}")
        self._odziv("naprave", self.naprave)
        # Za vsako oznako iste naprave (odobritev iz obvestila pozna samo jedro, okno pa oznako programa).
        for i in idji:
            self._odziv("dostop", {"id": i, "ok": bool(ok), **_dostop_naprave(i)})
        # Umik iz ozjega kroga (izklop stikala »Ozji krog« vzame ves dostop - upravljanja ni mogoce vzeti posebej)
        # velja TAKOJ tudi za tekoco sejo zaslona (AGENTS.md: umik preklice zetone in seje). Odvzem sam konca se
        # zetone in Teamwork (_ob_odvzemu_dostopa, ki ga poklice core/link_dostop). Ne na glavni niti: konec seje
        # caka na zajem (do 3 s) in na gledalca (link_zaslon.OBVESTILO_ROK_S).
        zaslon = getattr(self, "zaslon", None)
        if zaslon is not None and hasattr(zaslon, "preveri_dostop"):
            self._v_ozadju(lambda: self._preveri_sejo_zaslona(zaslon))

    @staticmethod
    def _preveri_sejo_zaslona(zaslon) -> None:
        try:
            zaslon.preveri_dostop()
        except Exception as e:  # noqa: BLE001 - seja ostane pod strazo (vsako sekundo)
            print(f"[SafeerLink] Preverba seje zaslona: {e}")

    def _ob_odvzemu_dostopa(self, jedro: str) -> None:
        """core/link_dostop.ob_odvzemu: napravi je bilo kaj vzeto (okno Link, umik iz Safeer Linka, odjava - katerakoli
        nit). Kar zanjo tece in nima vec dovoljenja, se konca takoj: seja zaslona z vnosom, zetoni streznika datotek
        (tudi tekoci prenosi in tokovi, ki zeton preverijo med posiljanjem) in Teamwork (AGENTS.md, sedmi pregled)."""
        def delo() -> None:
            zaslon = getattr(self, "zaslon", None)
            if zaslon is not None and hasattr(zaslon, "preveri_dostop"):
                self._preveri_sejo_zaslona(zaslon)
            datoteke = getattr(self, "datoteke", None)
            # Zetone in Teamwork vzamemo samo napravi, ki datotek nima vec: odvzem programov ali predvajalnika ne sme
            # prekiniti prenosa naprave, ki datoteke se sme (pregled 11, N2). Domaco mapo in tokove predvajalnika
            # zapre preverba med posiljanjem (link_datoteke._Straza) sama.
            if datoteke is not None and hasattr(datoteke, "preklici_napravo") and \
                    not link_dostop.sme(jedro, link_dostop.DATOTEKE):
                try:
                    datoteke.preklici_napravo(jedro)
                except Exception as e:  # noqa: BLE001
                    print(f"[SafeerLink] Zetoni naprave ob odvzemu: {e}")
        self._v_ozadju(delo)
        if threading.current_thread() is not threading.main_thread():
            # Umik iz kroga ali drug program: seznam naprav in okno dobita novo stanje (stikala in odobritve osvezijo
            # seznam same, na glavni niti).
            GLib.idle_add(lambda: (self._po_spremembi_dostopa(jedro, True), False)[1])

    def odobri_prosnjo_dostopa(self, jedro: str, zmoznost: str) -> bool:
        """»Dovoli« v obvestilu na tem racunalniku (klik uporabnika - glej safeer_control): napravi doda samo zaprošene
        zmoznosti, nastete v obvestilu (ena ali vec crk). Odobrijo se samo prosnje, ki res cakajo
        (core/link_dostop.odobri_prosnjo)."""
        ok = link_dostop.odobri_prosnjo(str(jedro or ""), str(zmoznost or ""))
        if ok:
            self._po_spremembi_dostopa(str(jedro), True)
        return ok

    def _preimenuj_napravo(self, id_naprave: str = "", ime: str = "") -> None:
        zeton = self._zeton_http() if (self._hub() and self._odtis()) else None
        if not zeton:
            self._odziv("napaka", {"koda": "preimenovanje_ni_uspelo", "razlog": "hub_ni_znan", "id": id_naprave,
                                   "sporocilo": "Hub ni znan."})
            return
        try:
            ok, novo, n = link_deljenje.preimenuj_napravo(self._hub(), zeton, self._odtis() or "", id_naprave, ime)
        except Exception as e:  # noqa: BLE001 - stran na odgovor caka, zato mora priti vedno
            logging.getLogger(__name__).warning("preimenovanje naprave: %s", type(e).__name__)
            ok, novo, n = False, "", {"koda": "ime_ni_shranjeno", "sporocilo": "Imena ni bilo mogoče shraniti."}
        if ok:
            self._odziv("preimenovano", {"id": id_naprave, "ime": novo})
        else:
            self._odziv("napaka", {"koda": "preimenovanje_ni_uspelo", "razlog": str(n.get("koda") or ""), "id": id_naprave,
                                   "sporocilo": n["sporocilo"]})

    def _ukaz(self, id_naprave: str = "", dejanje: str = "", parametri_json: str = "{}", ref: str = "") -> None:
        """Ukaz daljinca drugi napravi (control.command); odgovor pride kot odziv "ukaz" z istim ref."""
        if dejanje == "host.info" and id_naprave and id_naprave == self._id():
            # Moc tega racunalnika za seznam naprav: sredisce ukaza ne vrne posiljatelju, zato odgovorimo sami.
            from core import link_daljinec
            self._odziv("ukaz", {"ref": ref, "ok": True, "naprava": id_naprave, "data": link_daljinec.podatki_hosta()})
            return
        povezava = self.povezava
        if povezava is None or not povezava.tece:
            self._odziv("ukaz", {"ref": ref, "ok": False, "message": "Ni povezave s Safeer Linkom."})
            return
        try:
            parametri = json.loads(parametri_json or "{}")
            if not isinstance(parametri, dict):
                parametri = {}
        except Exception:
            parametri = {}
        poslano = povezava.poslji({
            "id": ref or "%d-%s" % (int(time.time() * 1000), secrets_token()[:6]),
            "type": "control.command",
            "target": id_naprave,
            "payload": {"action": dejanje, "params": parametri},
        })
        if not poslano:
            self._odziv("ukaz", {"ref": ref, "ok": False, "message": "Ukaza ni bilo mogoče poslati."})

    def poslji_vnos(self, dejanje: str, parametri: dict) -> bool:
        """Dotik, poteg, tipka ali besedilo iz okna gledalca na napravo, katere zaslon gledamo
        (ukazi input.* - Safeer Vnos na tablici). Odgovor pride v ob_odzivu_vnosa."""
        cilj = self.gledani_zaslon
        povezava = self.povezava
        if not cilj or povezava is None or not povezava.tece or not dejanje.startswith("input."):
            return False
        return povezava.poslji({
            "id": "vnos-%d-%s" % (int(time.time() * 1000), secrets_token()[:6]),
            "type": "control.command",
            "target": cilj,
            "payload": {"action": dejanje, "params": parametri if isinstance(parametri, dict) else {}},
        })

    # ------------------------------------------------------------------
    # Zvok racunalnika na napravi v Linku (Safeer OS: stran Zvok)
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------ Safeer Chat
    def _naprave_za_klepet(self, naprave: List[dict]) -> List[dict]:
        """Naprave, ki znajo klepet, brez te fizicne naprave; ena vrstica na napravo."""
        jaz = self._id()
        moja = next((n.get("naprava") for n in naprave if n.get("id") == jaz), "") or ""
        izhod, videno = [], set()
        for n in naprave:
            if "chat" not in (n.get("zmoznosti") or []) or n.get("id") == jaz:
                continue
            kljuc = n.get("naprava") or ("id:" + str(n.get("id")))
            if (moja and kljuc == moja) or kljuc in videno:
                continue
            videno.add(kljuc)
            # Naslov je fizicna naprava (kljuc), ce jo hub pozna: sporocilo dobi tista aplikacija na njej,
            # ki je takrat povezana, pogovor pa ostane en sam.
            izhod.append({"id": n.get("naprava") or n.get("id", ""), "ime": n.get("ime", ""), "platforma": n.get("platforma", "")})
        return izhod

    def poslji_klepet(self, id_naprave: str, besedilo: str, cas: str, cakaj: float = 10.0, ident: str = "",
                      izbrisi: str = "") -> str:
        """chat.send napravi v Linku; vrne "accepted", "queued" ali kodo napake. [ident] je id sporocila (UUID), pod
        katerim ga hrani prejemnik - skupni id za izbris na vseh napravah. [izbrisi]: zahteva, naj prejemnik izbrise
        nase sporocilo s tem skupnim id-jem (payload.delete, kot Android)."""
        povezava = self.povezava
        if povezava is None or not povezava.tece:
            return "ni_povezave"
        ref = str(ident) if ident else "klepet-" + secrets_token()
        vnos = [threading.Event(), "potek"]
        self._klepet_cakajoci[ref] = vnos
        tovor = {"text": str(besedilo), "created_at": str(cas)}
        if izbrisi:
            tovor["delete"] = str(izbrisi)
        try:
            if not povezava.poslji({"id": ref, "type": "chat.send", "target": str(id_naprave), "payload": tovor}):
                return "ni_povezave"
            vnos[0].wait(cakaj)
            return vnos[1]
        finally:
            self._klepet_cakajoci.pop(ref, None)

    def poslji_izbris(self, id_naprave: str, skupni: str, cakaj: float = 10.0) -> str:
        """»Izbrisi na vseh mojih napravah«: zahteva za izbris sporocila [skupni] napravi, ki ga je prejela. Naprava je v
        seznamu, a zmoznosti chat.delete ne javi (starejsa razlicica bi zahtevo pokazala kot sporocilo) - ne posljemo,
        vrnemo "ne_zna" (zahteva pocaka v vrsti Sporocil). Brez naprave v seznamu jo poslje sredisce, ce napravo pozna."""
        from core.sporocila import izbris_linka
        prijave = [n.get("zmoznosti") or [] for n in getattr(self, "naprave_vse", None) or self.naprave
                   if id_naprave and (n.get("naprava") == id_naprave or n.get("id") == id_naprave)]
        if izbris_linka.izbris_na_drugi(prijave) == izbris_linka.NA_DRUGI_NE:
            return "ne_zna"
        from datetime import datetime, timezone
        cas = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        import uuid
        return self.poslji_klepet(id_naprave, izbris_linka.BESEDILO_IZBRISA, cas, cakaj=cakaj, ident=str(uuid.uuid4()),
                                  izbrisi=skupni)

    def _sporocila_os(self):
        if self._sporocila is None:
            from core.os_sporocila import SporocilaOS
            self._sporocila = SporocilaOS(zazeni=False)
            self._sporocila.izbrisi_klepet = self.poslji_izbris
        return self._sporocila

    def _poslji_cakajoca_brisanja(self) -> None:
        """Cakajoci izbrisi na drugih napravah (Sporocila): poskusimo, ko se seznam naprav spremeni - najvec na 30 s."""
        zdaj = time.monotonic()
        if zdaj - getattr(self, "_brisanja_poskus", -1e9) < 30.0:
            return
        self._brisanja_poskus = zdaj
        try:
            from core import os_sporocila
            if os_sporocila.cakajo_brisanja():
                self._sporocila_os().poslji_cakajoca_brisanja()
        except Exception as e:  # noqa: BLE001 - izbris ostane v vrsti, poskusimo ob naslednji spremembi seznama
            print(f"[SafeerLink] Cakajocih izbrisov ni bilo mogoce poslati: {type(e).__name__}")

    def _prejmi_klepet(self, sporocilo: dict, telo: dict) -> None:
        od = str(sporocilo.get("sender_device") or sporocilo.get("sender") or "")
        posiljatelj = str(sporocilo.get("sender") or "")
        # Ime iz seznama naprav (kot ga vidi uporabnik), sicer ime, ki ga je dal hub.
        ime = next((n.get("ime", "") for n in self.naprave
                    if n.get("id") == posiljatelj or (n.get("naprava") and n.get("naprava") == od)), "") \
            or str(sporocilo.get("sender_name") or "") or od
        try:
            if telo.get("delete"):
                # Zahteva za izbris (Android naloga 116): izbrise se samo sporocilo, ki ga je poslala ta naprava.
                if self._sporocila_os().prejmi_izbris(od, str(telo["delete"])):
                    from core import en_proces, obvestila
                    # Obvestilo o izbrisanem sporocilu izgine (na glavni niti - GApplication).
                    GLib.idle_add(lambda: (obvestila.umakni("safeer-klepet-" + od, app=en_proces.control_app()), False)[1])
                return
            novo = self._sporocila_os().prejmi_klepet(od, ime, telo["text"], telo.get("created_at", ""),
                                                       str(sporocilo.get("id") or ""))
        except Exception as e:  # noqa: BLE001
            print(f"[SafeerLink] Klepeta ni bilo mogoče shraniti: {e}")
            return
        if novo:
            # Ena pot obvestil (core/obvestila.py); novo sporocilo iste naprave zamenja prejsnje obvestilo, klik nanj
            # odpre plosco Sporocil v Safeer OS (ce tece v tem procesu).
            from core import en_proces, obvestila
            obvestila.poslji(ime, telo["text"][:300], "safeer-klepet-" + od,
                             privzeto=getattr(en_proces.os_app(), "pokazi_sporocila", None),
                             app=en_proces.control_app())

    def zapisi_stanje_za_os(self) -> None:
        """Safeer OS (locen proces) bere naprave in stanje zvoka iz datoteke v XDG_RUNTIME_DIR.
        Samo imena, zmoznosti in platforma - nic, kar bi bilo skrivno."""
        if not self.control:
            return
        try:
            mapa = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid(), "safeer-link")
            os.makedirs(mapa, mode=0o700, exist_ok=True)
            p = self.povezava
            stanje = {
                "povezan": bool(p is not None and p.tece),
                "naprave": [{"id": n.get("id", ""), "ime": n.get("ime", ""), "zmoznosti": n.get("zmoznosti") or [],
                             "platforma": n.get("platforma", ""), "vrsta": n.get("vrsta", "")}
                            for n in self.naprave],
                "zvok": self.zvok.opis() if self.zvok is not None else {},
                "klepet": list(self.naprave_klepeta),
                "cas": time.time(),
            }
            # Vec niti hkrati (povezava, zvok, klepet): vsaka pise svojo zacasno datoteko, sicer ena
            # druge zamenja in druga pade (ENOENT).
            zacasna = os.path.join(mapa, ".stanje-%d.json" % threading.get_ident())
            with open(zacasna, "w", encoding="utf-8") as f:
                json.dump(stanje, f, ensure_ascii=False)
            os.replace(zacasna, os.path.join(mapa, "stanje.json"))
        except Exception as e:  # noqa: BLE001
            print(f"[SafeerLink] Stanja za Safeer OS ni bilo mogoče zapisati: {e}")

    def zvok_na_napravo(self, id_naprave: str) -> bool:
        """Zvok racunalnika na napravo v Linku (klic iz ozadja). Naprava mora imeti zmoznost `audio`."""
        from core import link_zvok
        zvok, povezava = self.zvok, self.povezava
        naprava = next((n for n in self.naprave if n.get("id") == id_naprave), None)
        if zvok is None or povezava is None or not povezava.tece or naprava is None:
            return False
        if link_zvok.ZMOZNOST not in (naprava.get("zmoznosti") or []):
            return False
        try:
            parametri = zvok.zacni(id_naprave, str(naprava.get("ime") or ""), self._hub())
        except Exception as e:  # noqa: BLE001
            print(f"[SafeerLink] Zvoka ni bilo mogoče pripraviti: {e}")
            zvok.ustavi()
            return False
        poslano = povezava.poslji({
            "id": "zvok-%d-%s" % (int(time.time() * 1000), secrets_token()[:6]),
            "type": "control.command",
            "target": id_naprave,
            "payload": {"action": "audio.play", "params": parametri},
        })
        if not poslano:
            zvok.ustavi()
        return bool(poslano)

    def zvok_ustavi(self) -> bool:
        """Zvok nazaj na racunalnik; napravi povemo, naj neha (povezavo sicer zapre ze racunalnik)."""
        zvok, povezava = self.zvok, self.povezava
        if zvok is None:
            return False
        naprava = zvok.naprava
        imel = zvok.ustavi()
        if naprava and povezava is not None and povezava.tece:
            povezava.poslji({"id": "zvok-stop-%d-%s" % (int(time.time() * 1000), secrets_token()[:6]), "type": "control.command",
                             "target": naprava, "payload": {"action": "audio.stop", "params": {}}})
        return imel

    def _zvok_odziv(self, sporocilo: dict, telo: dict) -> None:
        if sporocilo.get("type") == "control.ack" and sporocilo.get("status") == "accepted":
            return
        if str(sporocilo.get("ref_id", "")).startswith("zvok-stop-"):
            return
        ok = sporocilo.get("type") != "control.ack" and bool(telo.get("ok"))
        if not ok and self.zvok is not None:
            print("[SafeerLink] Naprava zvoka ne sprejme: %s" % (telo.get("message") or sporocilo.get("error") or "?"))
            self._v_ozadju(self.zvok.ustavi)

    def ukaz_pocakaj(self, id_naprave: str, dejanje: str, parametri: Optional[dict] = None,
                     cas: float = 15.0) -> dict:
        """Ukaz napravi in pocakan odgovor (za klice iz ozadja, npr. Safeer OS prek D-Bus).
        Vrne {"ok", "message", "data", "koda"}; ce naprava ne odgovori, ok=False (koda "cas").

        Sredisce, ki do naprave nima zive poti, ukaz takoj zavrne s kodo "ni_poti". Ukaz samo za branje
        (PONOVLJIVI_UKAZI) gre v tem primeru - ali ce do polovice roka ni odgovora - se enkrat; velja prvi odgovor."""
        povezava = self.povezava
        if povezava is None or not povezava.tece:
            return {"ok": False, "message": "Ni povezave s Safeer Linkom.", "koda": "ni_povezave"}
        konec = time.monotonic() + cas
        vnos: list = [threading.Event(), None]
        refi: List[str] = []

        def poslji() -> bool:
            p = self.povezava
            if p is None or not p.tece:
                return False
            ref = "cakaj-" + secrets_token()
            self._cakajoci[ref] = vnos           # odgovor na katerikoli poskus izpolni isti vnos
            refi.append(ref)
            return p.poslji({"id": ref, "type": "control.command", "target": id_naprave,
                             "payload": {"action": dejanje, "params": parametri or {}}})
        try:
            if not poslji():
                return {"ok": False, "message": "Ukaza ni bilo mogoče poslati.", "koda": "ni_poslano"}
            if dejanje in PONOVLJIVI_UKAZI:
                vnos[0].wait(cas / 2)
                izid = vnos[1]
                if izid is None:
                    if konec > time.monotonic():
                        poslji()
                elif izid.get("koda") == "ni_poti" and konec - time.monotonic() > PONOVI_PO_NI_POTI_S:
                    # ponovi samo, ce po premoru ostane cas; sicer (ali ce ponovitev ne gre) ostane izid ni_poti, ne "cas"
                    time.sleep(PONOVI_PO_NI_POTI_S)
                    vnos[1] = None
                    vnos[0].clear()
                    if not poslji():
                        vnos[1] = izid
                        vnos[0].set()
            vnos[0].wait(max(0.0, konec - time.monotonic()))
        finally:
            for ref in refi:
                self._cakajoci.pop(ref, None)
        if vnos[1] is None:
            return {"ok": False, "message": "Naprava ni odgovorila.", "koda": "cas"}
        return vnos[1]

    def _ukaz_odziv(self, sporocilo: dict) -> None:
        """Odgovor naprave (control.result) ali zavrnitev sredisca (control.ack) -> stran."""
        telo = sporocilo.get("payload") or {}
        ref = str(sporocilo.get("ref_id", "") or "")
        if ref.startswith("zvok-"):
            self._zvok_odziv(sporocilo, telo)
            return
        if ref.startswith("cakaj-"):
            vnos = self._cakajoci.get(ref)
            if vnos is None or vnos[0].is_set():
                return                       # velja prvi odgovor: poznejsi (drug poskus istega ukaza) ga ne prepise
            if sporocilo.get("type") == "control.ack":
                if sporocilo.get("status") == "accepted":
                    return
                vnos[1] = {"ok": False, "message": str(sporocilo.get("error") or "Središče je ukaz zavrnilo."),
                           "koda": str(sporocilo.get("error_code") or ""), "data": {}}
            else:
                vnos[1] = {"ok": bool(telo.get("ok")), "message": str(telo.get("message") or ""),
                           "koda": str(telo.get("code") or ""),
                           "data": telo.get("data") if isinstance(telo.get("data"), dict) else {}}
                vnos[1].update(_prosnja_iz_odgovora(telo))
            vnos[0].set()
            return
        if str(sporocilo.get("ref_id", "") or "").startswith("vnos-"):
            # Odgovor na vnos iz okna gledalca: stran Linka ga ne potrebuje.
            if self.ob_odzivu_vnosa is not None:
                o = {"ok": bool(telo.get("ok")), "koda": str(telo.get("code") or sporocilo.get("error_code") or ""),
                     "sporocilo": str(telo.get("message") or sporocilo.get("error") or "")}
                if sporocilo.get("type") == "control.ack" and sporocilo.get("status") == "accepted":
                    return
                GLib.idle_add(lambda: (self.ob_odzivu_vnosa(o), False)[1])
            return
        o = {"ref": str(sporocilo.get("ref_id", "") or ""), "naprava": str(sporocilo.get("sender", "") or "")}
        if sporocilo.get("type") == "control.ack":
            if sporocilo.get("status") == "accepted":
                return
            o["ok"] = False
            o["message"] = str(sporocilo.get("error") or "Središče je ukaz zavrnilo.")
            o["koda"] = str(sporocilo.get("error_code") or "")
        else:
            o["ok"] = bool(telo.get("ok"))
            o["message"] = str(telo.get("message") or "")
            o["action"] = str(telo.get("action") or "")
            o["koda"] = str(telo.get("code") or "")
            if isinstance(telo.get("data"), dict):
                o["data"] = telo["data"]
            o.update(_prosnja_iz_odgovora(telo))
        self._odziv("ukaz", o)

    def _poslji_trenutno(self, id_naprave: str = "") -> None:
        stran = self._stran()
        if not stran["posljiva"]:
            self._odziv("napaka", "Ta stran ni primerna za pošiljanje.")
            return
        self._poslji(id_naprave, stran["url"], stran["naslov"])

    def _poslji(self, id_naprave: str = "", url: str = "", naslov: str = "") -> None:
        if self.povezava is None:
            self._odziv("napaka", "Povezave s Hubom ni.")
            return
        cist = (url or "").strip()
        if not (cist.startswith("http://") or cist.startswith("https://")):
            self._odziv("napaka", "Poslati je mogoče samo naslove http in https.")
            return
        if self.povezava.poslji_url(id_naprave, cist, naslov or None):
            self._odziv("poslano", {"naprava": id_naprave, "url": cist})
        else:
            self._odziv("napaka", "Pošiljanje ni uspelo.")

    def _nadzor(self, id_naprave: str = "", ukaz: str = "", vrednost: float = 0.0) -> None:
        if self.povezava is None:
            return
        if ukaz == "seek":
            self.povezava.nadzor(id_naprave, "seek", polozaj=float(vrednost or 0))
        elif ukaz == "volume":
            self.povezava.nadzor(id_naprave, "volume", glasnost=float(vrednost or 0))
        else:
            self.povezava.nadzor(id_naprave, ukaz)

    def _odpri(self, url: str = "") -> None:
        cist = (url or "").strip()
        if not (cist.startswith("http://") or cist.startswith("https://")):
            return
        def naredi():
            if self.okno is not None and not self.control:
                self._zapri_okno()
            try:
                self.odpri_naslov(cist)
            except Exception:
                pass
            return False
        GLib.idle_add(naredi)

    # ------------------------------------------------------------------
    # Sinhronizacija zaznamkov
    # ------------------------------------------------------------------

    def _izvozi_zaznamke(self) -> dict:
        try:
            portali = self.config.get_portals() or []
        except Exception:
            portali = []
        elementi = []
        for p in portali:
            url = str(p.get("url", "") or "").strip()
            if url.startswith("http://") or url.startswith("https://"):
                elementi.append({
                    "title": str(p.get("title", "") or ""),
                    "url": url,
                    "icon": str(p.get("mark", "") or "⭐"),
                })
        return {"items": elementi}

    def _prejmi_zaznamke(self, telo: dict) -> None:
        if telo.get("category") != KATEGORIJA_ZAZNAMKI:
            return
        if not self.nastavitve.get("sync_bookmarks", False):
            return
        vsebina = telo.get("data") or {}
        elementi = vsebina.get("items") or []
        pripravljeni = []
        for e in elementi:
            url = str(e.get("url", "") or "").strip()
            if url.startswith("http://") or url.startswith("https://"):
                pripravljeni.append({
                    "title": str(e.get("title", "") or url),
                    "url": url,
                    "mark": str(e.get("icon", "") or "⭐"),
                })
        if not pripravljeni:
            return

        # Ta klic pride z niti vticnika, zapis zaznamkov pa je uporabnikova baza,
        # ki jo bere tudi vmesnik. Zato ga opravimo na glavni niti.
        def zdruzi():
            try:
                dodanih, _ = self.config.import_bookmarks_items(pripravljeni)
            except Exception as e:  # noqa: BLE001
                self._odziv("napaka",
                            f"Združevanja zaznamkov ni bilo mogoče končati: {e}")
                return False
            razlicica = telo.get("version")
            if isinstance(razlicica, int) and razlicica > int(
                    self.nastavitve.get("sync_bookmarks_version", 0) or 0):
                self.nastavitve.set("sync_bookmarks_version", razlicica)
            self._odziv("sinhronizacija", {
                "kategorija": KATEGORIJA_ZAZNAMKI,
                "vklopljena": True,
                "dodanih": dodanih,
            })
            return False

        GLib.idle_add(zdruzi)

    def _nastavi_sinhronizacijo(self, vklopljena: bool) -> None:
        self.nastavitve.set("sync_bookmarks", bool(vklopljena))
        if self.povezava is not None:
            self.povezava.zapri()
            self.povezava = None
        if not vklopljena:
            self._odziv("sinhronizacija", {"kategorija": KATEGORIJA_ZAZNAMKI,
                                           "vklopljena": False, "dodanih": 0})
            self._povezi()
            return
        self._povezi()
        if self.povezava is None:
            self._odziv("napaka", "Povezave s Hubom ni.")
            return
        self.povezava.zahtevaj_sync(KATEGORIJA_ZAZNAMKI)
        razlicica = int(self.nastavitve.get("sync_bookmarks_version", 0) or 0) + 1
        self.nastavitve.set("sync_bookmarks_version", razlicica)
        self.povezava.poslji_sync(KATEGORIJA_ZAZNAMKI, razlicica, self._izvozi_zaznamke())
        self._odziv("sinhronizacija", {"kategorija": KATEGORIJA_ZAZNAMKI,
                                       "vklopljena": True, "dodanih": 0})


def _barva(r: int, g: int, b: int):
    from gi.repository import Gdk
    barva = Gdk.RGBA()
    barva.red = r / 255.0
    barva.green = g / 255.0
    barva.blue = b / 255.0
    barva.alpha = 1.0
    return barva
