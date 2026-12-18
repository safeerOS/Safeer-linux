"""Daljinec Safeer Controla po Safeer Linku (sporocilo `control.command`) za linuxov brskalnik.

Seznanjena naprava (racunalnik s Safeer Controlom, telefon) sme brskalniku narocati samo
to, kar brskalnik sme narediti sam: tipke nazaj/domov/osvezi, drsenje, odpiranje strani,
predvajaj/pavza, glasnost racunalnika, ponovni zagon, ciscenje predpomnilnika, stanje in
posnetek odprtega zavihka. Enak nabor dejanj kot na televizorju in telefonu
(link/Daljinec.kt); kar na racunalniku ni smiselno (zagon aplikacij, D-pad), vrne
razumljivo napako.

Vse se izvaja na glavni niti GTK; klicatelj (core/safeer_link.py) poskrbi za GLib.idle_add.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from typing import Callable, Dict, Optional


def _izvedi_js(pogled, koda: str) -> None:
    """JavaScript v strani (WebKitGTK 6.0)."""
    pogled.evaluate_javascript(koda, -1, None, None, None, None, None)


def _gdk_webkit():
    """(Gdk, WebKit): GTK4 + WebKitGTK 6.0 (GTK3 je umaknjen 18. 10. 2026)."""
    import gi
    gi.require_version("Gdk", "4.0")
    gi.require_version("WebKit", "6.0")
    from gi.repository import Gdk, WebKit
    return Gdk, WebKit


ZMOZNOST = "remote"

DEJANJA = ["key", "scroll", "open_url", "volume", "restart", "clear_cache", "status", "screenshot"]

TIPKE = ["back", "home", "reload", "forward", "up", "down", "page_up", "page_down",
         "play_pause", "play", "pause", "stop", "mute", "unmute"]


def izid(ok: bool, sporocilo: str, podatki: Optional[dict] = None, koda: str = "") -> dict:
    d = {"ok": ok, "message": sporocilo}
    if koda:
        d["code"] = koda
    if podatki is not None:
        d["data"] = podatki
    return d


def _izid_napake(sporocilo: str, napaka: BaseException, koda: str = "napaka") -> dict:
    """Neuspeh za napravo, ki je poslala ukaz: kratko sporocilo in koda. Besedilo izjeme (poti, imena datotek,
    uporabnisko ime) gre samo v krajevni dnevnik - druga naprava ga ne potrebuje (pregled 19. 10. 2026)."""
    print("[Daljinec] %s: %s: %s" % (sporocilo, type(napaka).__name__, napaka), file=sys.stderr)
    return izid(False, sporocilo, koda=koda)


#: Odgovor ponovi oznako ukaza in ime dejanja. Oboje pride od posiljatelja ukaza: ponovimo samo toliko, kolikor sta
#: dolga v nasih programih (odgovor ne sme biti nacin, da kdo z dolgim ukazom dobi dolg odgovor in poln pomnilnik).
NAJVEC_PONOVLJENE_OZNAKE = 128
NAJVEC_PONOVLJENEGA_DEJANJA = 64


def sporocilo_izida(cilj: str, ref_id: str, dejanje: str, izid_: dict) -> dict:
    """`control.result`, ki gre prek sredisca nazaj posiljatelju ukaza."""
    telo = dict(izid_)
    telo["action"] = str(dejanje or "")[:NAJVEC_PONOVLJENEGA_DEJANJA]
    return {
        "id": str(uuid.uuid4()),
        "type": "control.result",
        "target": cilj,
        "ref_id": str(ref_id or "")[:NAJVEC_PONOVLJENE_OZNAKE],
        "payload": telo,
    }


def _razlicica() -> str:
    glavni = sys.modules.get("__main__")
    return str(getattr(glavni, "APP_VERSION", "") or "")


def _js_video(telo: str) -> str:
    return ("(function(){try{var m=document.querySelectorAll('video,audio');"
            "for(var i=0;i<m.length;i++){var v=m[i];" + telo + "}}catch(e){}})()")


def izvedi(app, dejanje: str, parametri: dict, odpri_naslov: Callable[[str], None],
           koncaj: Callable[[dict], None]) -> None:
    """Izvede ukaz in izid vrne prek `koncaj` (posnetek je asinhron, vse drugo takoj).

    `app` je glavno okno brskalnika (get_active_webview, load_homepage, new_tab).
    """
    d = (dejanje or "").strip().lower()
    parametri = parametri if isinstance(parametri, dict) else {}
    if d not in DEJANJA:
        koncaj(izid(False, f"Neznano dejanje: {d}" if d else "Manjka dejanje", koda="neznano_dejanje"))
        return
    try:
        if d == "key":
            koncaj(_tipka(app, str(parametri.get("key", "")).strip().lower()))
        elif d == "scroll":
            koncaj(_drsenje(app, str(parametri.get("direction", "down")).strip().lower()))
        elif d == "open_url":
            koncaj(_odpri(app, str(parametri.get("url", "")).strip(), odpri_naslov))
        elif d == "volume":
            koncaj(_glasnost(parametri))
        elif d == "restart":
            koncaj(_znova_zazeni(app))
        elif d == "clear_cache":
            koncaj(_pocisti(app))
        elif d == "status":
            koncaj(izid(True, "Stanje", stanje(app)))
        elif d == "screenshot":
            _posnetek(app, koncaj)
    except Exception as e:  # noqa: BLE001 - izid mora vedno priti nazaj
        koncaj(_izid_napake("Ukaz ni uspel", e))


#: files.open ne zazene programa, skripte ali zaganjalnika (core/link_datoteke.nevarna_za_odpiranje).
NEVARNA_DATOTEKA = "Programov in skript ni mogoče zagnati z druge naprave"


def _nevarna_za_odpiranje(pot: str) -> bool:
    from core import link_datoteke
    return link_datoteke.nevarna_za_odpiranje(pot)


DEJANJA_CONTROL = ["open_url", "volume", "status"]
DEJANJA_DATOTEKE = ["files.list", "files.open", "files.open_locen", "files.session"]
#: files.session (Teamwork) tece v svoji niti. Prej najvec 16 hkrati - podjetje z mnogo sodelavci, ki vsak javlja
#: vsakih 5 s, bi dobivalo `zasedeno` (lastnik, 18. 10. 2026: clanov ne omejuje stevilka). Zdaj odlocajo viri
#: (core/link_viri.py: nit, deskriptor, pomnilnik nad rezervo); ob pomanjkanju odgovor `ni_virov`, ne tiho.
DESKRIPTORJEV_NITI_TEAMWORK = 1
POMNILNIK_NITI_TEAMWORK = 1024 * 1024
DEJANJA_PROGRAMI = ["apps.list", "apps.launch", "apps.launch_locen", "apps.close", "apps.running"]
DEJANJA_HOST = ["host.info"]
#: screen.thumb: majhen posnetek namizja za preklopnik Prostori na drugi napravi (core/link_zaslon.Zaslon.slicica).
DEJANJA_ZASLON = ["screen.start", "screen.stop", "screen.status", "screen.thumb"]
#: Magnet povezava z druge naprave v krogu: odpre jo Safeer OS (Medijski center), ce je namescen.
DEJANJA_MAGNET = ["magnet.open"]
#: Telefon ali tablica kot mikrofon: kar uporabnik pove v daljinec, isce iskalna lupa Safeer OS na tem racunalniku.
DEJANJA_ISKANJE = ["search.query"]
#: »Prikazi na racunalniku« z druge naprave: naslov (film, serija, glasba) odpre Medijski center Safeer OS tukaj.
DEJANJA_MEDIJ = ["media.open"]
#: Torrent prenasa in pretaka ta racunalnik, naprava (televizor) samo predvaja tok - nic ne shranjuje.
DEJANJA_TOK_TORRENTA = ["magnet.stream", "magnet.list", "magnet.remove", "magnet.keep"]
#: Sprotno pretvarjanje za napravo, ki videa ne zna predvajati (core/link_sprotno.py, isto kot Pretok.kt na Androidu).
DEJANJA_PRETOK = ["video.stream", "video.stream_stop", "video.stream_status"]
#: »Nadaljuj z druge naprave«: racunalnik pove, kaj predvaja (core/link_predvajanje.py, isto kot Predaja.kt na Androidu).
DEJANJA_PREDAJA = ["play.state", "play.stop", "play.offer"]
#: Seznami predvajanja Medijskega centra so enaki na vseh napravah v Linku (core/link_seznami.py; samo branje).
DEJANJA_SEZNAMI = ["lists.get"]
#: Safeer Agent (core/agent/storitev.py): stavek z druge naprave -> naloge na napravah v Linku. Zahteva polno zaupanje.
DEJANJA_AGENT = ["agent.ask"]
#: Usklajevanje kljucev in dodatkov v ozjem krogu (core/uskladitev_kljucev.py); samo zasciteno in samo ozji krog.
DEJANJA_KLJUCI = ["secrets.sync"]


def _safeer_os() -> str:
    """Zaganjalnik Safeer OS na tem racunalniku ali "" (Control je lahko namescen tudi brez njega)."""
    import shutil
    return shutil.which("safeer-os") or next((p for p in (os.path.expanduser("~/.local/bin/safeer-os"), "/usr/bin/safeer-os")
                                               if os.path.isfile(p) and os.access(p, os.X_OK)), "")


def _dejanje_v_procesu(dejanje: str, vrednost: str) -> bool:
    """Control tece v procesu Safeer OS (core/en_proces.py): dejanje Safeer OS (magnet, isci, medij) neposredno, na
    glavni niti - prej je vsak ukaz zagnal cel proces safeer-os samo zato, da je klic predal naprej (pregled
    celovitosti 15. 10. 2026). False: Safeer OS v tem procesu ne tece, ostane zagon programa."""
    try:
        from core import en_proces
    except ImportError:          # program brez Safeer OS v tem procesu
        return False
    aplikacija = en_proces.os_app()
    if aplikacija is None:
        return False
    from gi.repository import GLib
    GLib.idle_add(lambda: (aplikacija.activate_action(dejanje, GLib.Variant("s", vrednost)), False)[1])
    return True


def odpri_magnet(uri: str) -> dict:
    """Magnet z naprave v krogu zaupanja odpre Safeer OS; ukazov ali poti od naprave ne izvajamo."""
    from core import os_torrent
    m = os_torrent.razcleni_magnet(uri)
    if m is None:
        return izid(False, "To ni veljavna magnet povezava", koda="ni_magnet")
    ime = "Odpiram v Safeer OS: " + (m["ime"] or m["hash"][:12])
    if _dejanje_v_procesu("magnet", "naprava:" + m["uri"]):     # kot --magnet-naprava (safeer_os.main)
        return izid(True, ime)
    program = _safeer_os()
    if not program:
        return izid(False, "Safeer OS na tem računalniku ni nameščen", koda="ni_safeer_os")
    import subprocess
    subprocess.Popen([program, "--magnet-naprava", m["uri"]], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    return izid(True, ime)


def isci_na_racunalniku(niz: str) -> dict:
    """Niz z naprave v krogu (glas na telefonu) pokaze iskalna lupa Safeer OS: samo iskanje, nic se ne odpre."""
    niz = " ".join(str(niz or "").split())[:200]
    if not niz:
        return izid(False, "Ni besedila za iskanje", koda="prazno")
    if _dejanje_v_procesu("isci", niz):
        return izid(True, "Iščem na računalniku")
    program = _safeer_os()
    if not program:
        return izid(False, "Safeer OS na tem računalniku ni nameščen", koda="ni_safeer_os")
    import subprocess
    subprocess.Popen([program, "--isci-naprava", niz], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    return izid(True, "Iščem na računalniku")


def medij_iz_parametrov(p: dict) -> Optional[dict]:
    """Vnos za media.open: naslov (obvezen), vrsta, leto, iskanje; vse omejeno, nic se ne izvaja."""
    naslov = " ".join(str(p.get("title", "") or "").split())[:200]
    if not naslov:
        return None
    vrsta = str(p.get("kind", "") or "")
    leto = p.get("year")
    return {"title": naslov, "kind": vrsta if vrsta in ("film", "serija", "glasba", "radio", "video", "") else "",
            "year": int(leto) if isinstance(leto, int) and 1800 < leto < 2200 else None}


def odpri_medij(p: dict) -> dict:
    """media.open: naslov z naprave v krogu pokaze Medijski center Safeer OS (iskanje tega naslova)."""
    m = medij_iz_parametrov(p if isinstance(p, dict) else {})
    if m is None:
        return izid(False, "Ni naslova", koda="prazno")
    import json as _json
    if _dejanje_v_procesu("medij", _json.dumps(m, ensure_ascii=False)):
        return izid(True, "Odpiram v Medijskem centru: " + m["title"])
    program = _safeer_os()
    if not program:
        return izid(False, "Safeer OS na tem računalniku ni nameščen", koda="ni_safeer_os")
    import subprocess
    subprocess.Popen([program, "--medij-naprava", _json.dumps(m, ensure_ascii=False)], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return izid(True, "Odpiram v Medijskem centru: " + m["title"])


def _lastni_naslovi(hub_url: str) -> list:
    """Naslovi tega racunalnika za odgovor na `screen.start` (docs/LINK-MESH.md, pravilo 8). Gledalec jih
    poskusi poleg naslova iz seznama naprav; brez njih seja dela kot prej."""
    try:
        from core.link_zvok import lastni_naslovi
        return [str(n) for n in lastni_naslovi(hub_url)][:4]
    except Exception:  # noqa: BLE001 - naslovi so dodatek, seja zaradi njih ne sme pasti
        return []


def _v_ozjem_krogu(posiljatelj: str) -> bool:
    """Ali je posiljatelj v ozjem krogu tega racunalnika (core/link_dostop); »ne vem« ni »da«."""
    try:
        from core import link_dostop
        return bool(posiljatelj) and link_dostop.v_ozjem_krogu(posiljatelj)
    except Exception:  # noqa: BLE001 - brez zapisa dovoljenj ni ozjega kroga
        return False


def izvedi_control(dejanje: str, parametri: dict, odpri_naslov: Callable[[str], None],
                   koncaj: Callable[[dict], None], datoteke=None, posiljatelj: str = "",
                   hub_url: str = "", programi=None, zaslon=None, predvajanje=None, zascita: str = "") -> None:
    """Safeer Control (namizna aplikacija brez brskalnika): kar zna racunalnik brez brskalnika --
    glasnost, odpiranje strani v sistemskem brskalniku, stanje in seznam deljenih map
    (`files.list`, core/link_datoteke.py, ce je `datoteke` podan). Vse drugo vrne razumljivo napako.
    `zascita`: jedro preverjenega kljuca posiljatelja (zasciten ukaz, core/link_e2e) ali "" - seja zaslona se veze nanj."""
    d = (dejanje or "").strip().lower()
    parametri = parametri if isinstance(parametri, dict) else {}
    try:
        if d == "files.list":
            if datoteke is None:
                koncaj(izid(False, "Deljenje datotek tu ni na voljo", koda="ni_na_racunalniku"))
                return
            try:
                podatki = datoteke.seznam(str(parametri.get("folder", "") or ""), posiljatelj, hub_url)
            except FileNotFoundError as e:
                # Besedilo izjeme iz os.* nosi pot na tem racunalniku: napravi samo kratko sporocilo.
                koncaj(_izid_napake("Te mape ni (več) med deljenimi", e, koda="ni_mape"))
                return
            if not podatki.get("shared"):
                koncaj(izid(True, "Na računalniku ni izbrane nobene mape", podatki))
            else:
                koncaj(izid(True, f"{len(podatki['items'])} vnosov", podatki))
        elif d == "files.session":
            # Teamwork: naprava ureja delovno kopijo datoteke tega racunalnika (core/link_teamwork). Odgovor pove
            # trenutno razlicico, kdo jo se ureja, in svez naslov streznika za popravke.
            tw = getattr(datoteke, "teamwork", None) if datoteke is not None else None
            if tw is None:
                koncaj(izid(False, "Teamwork tu ni na voljo", koda="neznano"))
                return
            if hasattr(datoteke, "sme_oznako") and not datoteke.sme_oznako(str(parametri.get("id") or ""), posiljatelj):
                koncaj(izid(False, "Te datoteke ni mogoče odpreti", koda="ni_datoteke"))
                return
            # V svoji niti: izvedi_control tece na glavni niti (core/safeer_link), prva prijava pa prebere in kopira
            # celo datoteko (do 1 GB), seznam oken pa caka na glavno nit - na njej bi Safeer zamrznil ob vsakem
            # javljanju (vsakih 5 s). Odgovor gre prek koncaj kot pri ostalih ukazih v nitih.
            from core import link_viri
            razlog = link_viri.preveri(DESKRIPTORJEV_NITI_TEAMWORK, POMNILNIK_NITI_TEAMWORK)
            if razlog:
                link_viri.zabelezi(razlog, "teamwork")
                koncaj(izid(False, "Teamwork", {"ok": False, "koda": link_viri.KODA}, koda=link_viri.KODA))
                return

            def prijava() -> None:
                try:
                    stanje = tw.prijava(posiljatelj, parametri)
                    if stanje.get("ok"):
                        try:
                            stanje["streznik"] = datoteke.streznik_za(posiljatelj, hub_url)
                        except Exception:  # noqa: BLE001 - brez streznika ostane obvestilo, popravek pride ob naslednjem
                            pass
                except Exception as e:  # noqa: BLE001 - naprava dobi odgovor, ne izteka casa
                    print("[Teamwork] prijava:", e, file=sys.stderr)
                    stanje = {"ok": False, "koda": "napaka"}
                koncaj(izid(bool(stanje.get("ok")), "Teamwork", stanje, koda=str(stanje.get("koda") or "")))
            if not link_viri.zazeni_nit(prijava, ime="safeer-teamwork-prijava", kje="teamwork"):
                koncaj(izid(False, "Teamwork", {"ok": False, "koda": link_viri.KODA}, koda=link_viri.KODA))
        elif d in ("files.open", "files.open_locen"):
            # Datoteko odpre racunalnik s svojim programom; televizor jo nato vidi prek zaslona.
            if datoteke is None:
                koncaj(izid(False, "Deljenje datotek tu ni na voljo", koda="ni_na_racunalniku"))
                return
            if hasattr(datoteke, "sme_oznako") and not datoteke.sme_oznako(str(parametri.get("id", "") or ""), posiljatelj):
                # Domaca mapa samo ozjemu krogu (link_datoteke.Datoteke.sme_oznako).
                koncaj(izid(False, "Te datoteke ni mogoče odpreti", koda="ni_datoteke"))
                return
            if d == "files.open_locen" or parametri.get("locen"):
                # Namizje druge naprave (oddaljeno namizje): datoteka se odpre na LOCENEM zaslonu, uporabnik za tem
                # racunalnikom tega ne opazi (lastnik, 13. 10. 2026). Brez locenega zaslona je ne odpremo.
                drugi = getattr(programi, "drugi", None) if programi is not None else None
                pot = datoteke.pot(str(parametri.get("id", "") or ""))
                # Odpiralnik se razresi v absolutno pot po PATH (v Flatpaku ovoj na gostitelju): gole ime bi
                # lupina v swaymsg exec iskala po svojem PATH (core/gostitelj.orodje()).
                from core import gostitelj as _gost
                # Flatpak: ukaz izvede sway NA GOSTITELJU, kjer /app/host-bin ne obstaja - tam golo ime.
                odpiralnik = "xdg-open" if _gost.v_flatpaku() else _gost.orodje("xdg-open")
                if not pot:
                    koncaj(izid(False, "Te datoteke ni mogoče odpreti", koda="ni_datoteke"))
                elif _nevarna_za_odpiranje(pot):
                    koncaj(izid(False, NEVARNA_DATOTEKA, koda="nevarna_datoteka"))
                elif drugi is None:
                    koncaj(izid(False, "Računalnik nima ločenega zaslona", koda="ni_locenega_zaslona"))
                elif odpiralnik and drugi.zazeni_program([odpiralnik, pot], opis={"oznaka": "datoteka", "ime": os.path.basename(pot)}):
                    koncaj(izid(True, "Datoteka se odpira na ločenem zaslonu"))
                else:
                    koncaj(izid(False, "Te datoteke ni mogoče odpreti", koda="ni_datoteke"))
                return
            oznaka = str(parametri.get("id", "") or "")
            pot = datoteke.pot(oznaka) if hasattr(datoteke, "pot") else ""
            if pot and _nevarna_za_odpiranje(pot):
                # Program, skripta ali zaganjalnik: naprava z dostopom do datotek ga ne sme zagnati tu (tudi
                # Datoteke.odpri ga zavrne - tu dobi naprava jasno kodo namesto »ni_datoteke«).
                koncaj(izid(False, NEVARNA_DATOTEKA, koda="nevarna_datoteka"))
            elif datoteke.odpri(oznaka):
                koncaj(izid(True, "Datoteka se odpira na računalniku"))
            else:
                koncaj(izid(False, "Te datoteke ni mogoče odpreti", koda="ni_datoteke"))
        elif d in DEJANJA_SEZNAMI:
            # Samo branje seznamov iz mape Medijskega centra Safeer OS; napravo je v krog sprejel uporabnik. Vire in tokove
            # z racunom ponudnika (Xtream z geslom) dobi samo naprava v ozjem krogu (core/viri_sink.za_ozji_krog).
            from core import link_seznami
            koncaj(izid(True, "Seznami predvajanja", link_seznami.izvoz(parametri, ozji=_v_ozjem_krogu(posiljatelj))))
        elif d in DEJANJA_MAGNET:
            koncaj(odpri_magnet(str(parametri.get("uri", "") or "")))
        elif d in DEJANJA_MEDIJ:
            koncaj(odpri_medij(parametri))
        elif d in DEJANJA_ISKANJE:
            koncaj(isci_na_racunalniku(str(parametri.get("q", "") or "")))
        elif d in DEJANJA_AGENT:
            from core import agent
            if not agent.v_izdaji():
                # Izlocen iz izdaje (core/agent.NA_VOLJO_V_IZDAJI): z druge naprave ga ni, kot da ga ne poznamo.
                koncaj(izid(False, "Neznano dejanje", koda="neznano_dejanje"))
                return
            from core.agent import storitev
            storitev.vprasaj(parametri, posiljatelj, koncaj, izid)
        elif d in DEJANJA_KLJUCI:
            # Lastnik 28. 10. 2026: kljuci, indeksator in dodatki s poverilnico med napravami ozjega kroga. Storitev
            # preveri zascito (jedro preverjenega kljuca) in ozji krog sama; prejeti kljuci se preverijo pri storitvi
            # (omrezje) - zato v svoji niti, odgovor prek koncaj kot pri drugih ukazih v nitih.
            import threading
            from core import uskladitev_kljucev
            usk = uskladitev_kljucev.storitev()
            if usk is None:
                koncaj(izid(False, "Usklajevanje ključev tu ni na voljo", koda="neznano_dejanje"))
                return

            def kljuci() -> None:
                try:
                    koncaj(izid(True, "Usklajevanje ključev", usk.prejmi(posiljatelj, "", parametri, zascita=zascita)))
                except Exception as e:  # noqa: BLE001 - naprava dobi odgovor, ne izteka casa
                    koncaj(_izid_napake("Usklajevanje ključev ni uspelo", e))
            threading.Thread(target=kljuci, name="safeer-kljuci-ukaz", daemon=True).start()
        elif d in DEJANJA_TOK_TORRENTA:
            if datoteke is None:
                koncaj(izid(False, "Pretakanje tu ni na voljo", koda="ni_na_racunalniku"))
                return
            import threading
            if d == "magnet.list":
                def seznam() -> None:
                    try:
                        podatki = datoteke.prenosi_za_naprave(id_naprave=posiljatelj)
                        koncaj(izid(True, f"{len(podatki['items'])} prenosov", podatki))
                    except Exception:  # noqa: BLE001
                        koncaj(izid(True, "Ni prenosov", {"items": []}))
                threading.Thread(target=seznam, name="safeer-magnet-seznam", daemon=True).start()
                return
            if d == "magnet.remove":
                tid = parametri.get("id")
                if not isinstance(tid, int) or isinstance(tid, bool):
                    koncaj(izid(False, "Manjka prenos", koda="ni_prenosa"))
                    return

                def odstrani() -> None:
                    try:
                        # Pregled TV 10. 11. 2026: samo narocnik, ki je prenos prosil.
                        ok = datoteke.odstrani_prenos(tid, id_naprave=posiljatelj)
                    except Exception:  # noqa: BLE001
                        ok = False
                    koncaj(izid(True, "Odstranjeno z računalnika") if ok
                           else izid(False, "Tega prenosa ni mogoče odstraniti", koda="ni_prenosa"))
                threading.Thread(target=odstrani, name="safeer-magnet-odstrani", daemon=True).start()
                return
            if d == "magnet.keep":
                # »Obdrži«: prenos ne potece po 48 urah (odstrani ga samo uporabnik).
                tid, drzi = parametri.get("id"), parametri.get("keep")
                if not isinstance(tid, int) or isinstance(tid, bool) or not isinstance(drzi, bool):
                    koncaj(izid(False, "Manjka prenos", koda="ni_prenosa"))
                    return

                def obdrzi() -> None:
                    try:
                        ok = datoteke.obdrzi_prenos(tid, drzi, id_naprave=posiljatelj)
                    except Exception:  # noqa: BLE001
                        ok = False
                    koncaj(izid(True, "Prenos ostane na računalniku" if drzi else "Prenos ni več obdržan", {"keep": drzi}) if ok
                           else izid(False, "Tega prenosa ni mogoče obdržati", koda="ni_prenosa"))
                threading.Thread(target=obdrzi, name="safeer-magnet-obdrzi", daemon=True).start()
                return
            uri = str(parametri.get("uri", "") or "")
            f = parametri.get("file")
            f = int(f) if isinstance(f, (int, float)) and not isinstance(f, bool) else None

            def delo() -> None:
                # Branje metapodatkov traja tudi minuto: ne v niti vmesnika.
                from core import os_torrent
                if os_torrent.razcleni_magnet(uri) is None:
                    koncaj(izid(False, "Torrenta ni mogoce pretakati", koda="ni_magnet"))
                    return
                # Pretakanje torrenta je delo omrezja in diska: obremenjen procesor (prevajanje, Safeer OS v
                # ozadju) ni razlog za zavrnitev - tablica je 1. 10. 2026 med gradnjo aplikacije ostala brez filma.
                from core import link_datoteke, os_stabilnost
                stanje_pomoci = pomoc(baterija(), zmogljivost=link_datoteke.zmogljivost_za_tok)
                if not stanje_pomoci["lahko"]:
                    os_stabilnost.zapisi("safeer-control", f"magnet.stream za {posiljatelj}: zavrnjeno ({stanje_pomoci['razlog']})")
                    koncaj(izid(False, "Racunalnik ta trenutek ne more pomagati", koda=str(stanje_pomoci["razlog"])))
                    return
                try:
                    podatki = datoteke.tok_torrenta(uri, posiljatelj, hub_url, f,
                                                    opis_naprave=link_datoteke.opis_iz_parametrov(parametri))
                    os_stabilnost.zapisi("safeer-control", f"magnet.stream za {posiljatelj}: pretakam {podatki['name']}")
                    koncaj(izid(True, "Racunalnik pretaka: " + podatki["name"], podatki))
                except Exception as e:  # noqa: BLE001 - napravi povemo kratko kodo
                    koda = str(e) if type(e).__name__ == "NapakaTorrenta" else "napaka"
                    os_stabilnost.zapisi("safeer-control", f"magnet.stream za {posiljatelj}: napaka {koda} ({e})")
                    koncaj(izid(False, "Torrenta ni mogoce pretakati", koda=koda))
            threading.Thread(target=delo, name="safeer-magnet-tok", daemon=True).start()
        elif d in DEJANJA_ZASLON:
            # Zaslon racunalnika na televizorju. Brez uporabnikovega dovoljenja v Controlu ne gre.
            if zaslon is None:
                koncaj(izid(False, "Deljenje zaslona tu ni na voljo", koda="ni_na_racunalniku"))
                return
            if d == "screen.status":
                koncaj(izid(True, "Stanje zaslona", {**zaslon.na_voljo(), **zaslon.stanje()}))
                return
            if d == "screen.thumb":
                # Zajem traja ~0,1-0,3 s (ffmpeg): ne v niti, ki sprejema ukaze Linka.
                import threading

                def slicica() -> None:
                    try:
                        sirina = parametri.get("width")
                        s = zaslon.slicica(sirina if isinstance(sirina, int) and not isinstance(sirina, bool) else 320)
                    except Exception as e:  # noqa: BLE001 - izid mora vedno priti nazaj
                        koncaj(_izid_napake("Posnetka ni bilo mogoce narediti", e))
                        return
                    if s.get("ok"):
                        koncaj(izid(True, "Slicica namizja", s.get("data")))
                    else:
                        koncaj(izid(False, "Slicice ni", koda=str(s.get("koda") or "napaka")))
                threading.Thread(target=slicica, name="safeer-slicica-zaslona", daemon=True).start()
                return
            if d == "screen.stop":
                # Sejo konca samo naprava, ki jo je zacela (ali ta racunalnik): druga naprava iz ozjega kroga ne sme
                # ustaviti tuje seje in zapreti njenih oken (sedmi pregled, 25. 10. 2026).
                from core import link_zaslon

                def njegova_seja() -> bool:
                    return not hasattr(zaslon, "sme_ustaviti") or bool(zaslon.sme_ustaviti(posiljatelj, zascita))
                if not njegova_seja() and not link_zaslon.zacetek_caka(posiljatelj):
                    koncaj(izid(False, "Deljenja zaslona ni zacela ta naprava", koda="ni_seje"))
                    return
                # Uporabnik je na televizorju koncal program: zapremo ga tudi na racunalniku
                # (samo okna na locenem zaslonu - kar je odprto na namizju, ostane).
                drugi = getattr(zaslon, "drugi", None)
                if (parametri.get("close_apps") and drugi is not None and hasattr(drugi, "zapri_okna")
                        and njegova_seja()):
                    drugi.zapri_okna()
                st_stop = link_zaslon.nova_zahteva(posiljatelj)      # vklop dodatnega zaslona, ki se tece, seje ne zacne
                with link_zaslon.zacetek_zaklep:
                    if njegova_seja():      # sicer caka samo njen start (preklicala ga je nova zahteva), tuje seje ne konca
                        zaslon.ustavi()

                def ugasni_podaljsek() -> None:
                    try:
                        link_zaslon.pospravi_podaljsek(posiljatelj, st_stop)
                    except Exception as e:  # noqa: BLE001 - seja je koncana
                        print("[Link] dodatnega zaslona ni bilo mogoce ugasniti:", e, flush=True)
                if link_zaslon.podaljsek_zaseden(posiljatelj):
                    # Izklop monitorja traja vec sekund (xrandr, konec evdi): ne v glavni niti.
                    import threading
                    threading.Thread(target=ugasni_podaljsek, name="safeer-zaslon-podaljsek", daemon=True).start()
                koncaj(izid(True, "Deljenje zaslona je koncano"))
                return
            na_voljo = zaslon.na_voljo()
            if not na_voljo.get("dovoljeno"):
                koncaj(izid(False, "Uporabnik deljenja zaslona ni vklopil", koda="ni_dovoljeno"))
                return
            if not na_voljo.get("ffmpeg", True):
                # Izmerjeno 10. 11. 2026 na testnem PC: brez ffmpeg je telefon dobil samo »ni mogoce zajeti« in
                # lastnik ni vedel, kaj manjka. Svoja koda, da druga naprava pove pravi razlog.
                koncaj(izid(False, "Na tem racunalniku manjka program ffmpeg (paket ffmpeg)", koda="ni_ffmpeg"))
                return
            if not na_voljo.get("mozno"):
                koncaj(izid(False, "Tega zaslona ni mogoce zajeti", koda="ni_zajema"))
                return
            kakovost = str(parametri.get("quality", "") or "srednja")
            cilj = str(parametri.get("screen", "") or "").strip().lower()
            dodatno = {}
            if cilj == "lina":
                # Linin zaslon (lastnik 17. 12. 2026): samo naprava iz ozjega kroga z zascitenim ukazom; zapis Line
                # preverimo ob vsaki zahtevi (oglas "screen.lina" v seznamu naprav je lahko zastarel).
                from core import link_dostop, linin_zaslon
                if not zascita or not link_dostop.v_ozjem_krogu(posiljatelj):
                    # Lastna koda: "ni_dovoljeno" TV razume kot izklopljen zaslon ali cakajoco prosnjo za dostop.
                    koncaj(izid(False, "Linin zaslon sme gledati samo naprava iz ožjega kroga", koda="ni_ozji_krog"))
                    return
                okolje_line = linin_zaslon.okolje()
                if not okolje_line:
                    koncaj(izid(False, "Lina nima vklopljenega zaslona", koda="ni_lininega_zaslona"))
                    return
                dodatno["lina"] = okolje_line
            if parametri.get("relay"):
                # Gledalec zna po sliko tudi do Huba (Global Link, zdoma). Ce res pride po tej poti, dobi kakovost,
                # umerjeno na obicajno povezavo 4G (link_zaslon.kakovost_za_pot); doma ostane najvisja.
                dodatno["prek_huba"] = True
            if isinstance(parametri.get("view"), dict):
                # Povrsina naprave, ki gleda: loceni zaslon dobi njeno obliko (pravi zaslon ostane, kot je).
                dodatno["pogled"] = parametri["view"]
            # Kodeki ("codecs") in najvecja velikost ("maxsize") iz screen.start, strogo preverjena (HEVC 4K).
            dodatno.update(_zmoznosti_zaslona(parametri))
            if isinstance(parametri.get("net"), str):
                # Omrezje naprave (wifi, ethernet, 5g, 4g ...): zdoma je po njem umerjena kakovost.
                dodatno["omrezje"] = parametri["net"][:16]
            if isinstance(parametri.get("caps"), list):
                # Kaj naprava zna (npr. "handoff": preklop na namizje, kadar je program odprt tam).
                dodatno["zmoznosti"] = [str(z)[:32] for z in parametri["caps"][:16] if isinstance(z, str)]
            if zascita:
                # Straza seje preverja dostop po jedru preverjenega kljuca, ne po oznaki posiljatelja.
                dodatno["jedro"] = str(zascita)
            from core import link_zaslon
            # Dodatni zaslon (lastnik 17. 12. 2026): samo izrecni true in samo za namizje; brez tihega zrcaljenja.
            podaljsaj = parametri.get("extend") is True and cilj in ("", "desktop")
            zahteva = link_zaslon.nova_zahteva(posiljatelj)

            odgovorjeno = []

            def koncaj_enkrat(r: dict) -> None:
                if not odgovorjeno:
                    odgovorjeno.append(True)
                    koncaj(r)

            def zacni_sejo() -> None:
                try:
                    zacni_sejo_zares()
                except Exception as e:  # noqa: BLE001 - odgovor mora priti, monitor seje ne sme ostati
                    if odgovorjeno:
                        print("[Link] napaka po odgovoru screen.start:", e, flush=True)
                        return
                    try:
                        link_zaslon.pospravi_podaljsek(posiljatelj, zahteva)
                    finally:
                        koncaj_enkrat(_izid_napake("Deljenja zaslona ni bilo mogoce zaceti", e))

            def zacni_sejo_zares() -> None:
                if podaljsaj:
                    r = link_zaslon.prizgi_podaljsek(posiljatelj, zahteva)
                    if not r.get("ok"):
                        koda, besedilo = r["koda"], "Dodatnega zaslona ni bilo mogoce prizgati"
                        if koda == "preklicano":
                            koda, besedilo = link_zaslon.preklic_zahteve(posiljatelj, zahteva)
                        koncaj_enkrat(izid(False, besedilo, koda=koda))
                        return
                else:
                    link_zaslon.pospravi_podaljsek(zahteva=zahteva)      # preklop iz dodatnega zaslona v drug nacin
                try:
                    with link_zaslon.zacetek_zaklep:
                        velja = link_zaslon.zahteva_velja(zahteva)      # med cakanjem je lahko prisel stop ali nov start
                        seja = zaslon.zacni(posiljatelj, kakovost, cilj, **dodatno) if velja else {}
                except RuntimeError as e:
                    if podaljsaj:
                        link_zaslon.pospravi_podaljsek(posiljatelj, zahteva)
                    if type(e).__name__ == "ZajemPada":
                        # Zajem je zapored padel takoj (link_zaslon.OdpovediZajema): gledalec ne sme ponavljati v zanki.
                        koncaj_enkrat(izid(False, str(e), {"konec": "zajem", "razlog": str(getattr(e, "razlog", ""))[:32]},
                                    koda="zajem_pada"))
                        return
                    # ProgramaNi: televizor je hotel program, ki ga ni vec - pove to in gre domov.
                    koncaj_enkrat(izid(False, str(e), koda="ni_programa" if type(e).__name__ == "ProgramaNi" else "ni_zajema"))
                    return
                if not velja:
                    if podaljsaj:
                        link_zaslon.pospravi_podaljsek(posiljatelj, zahteva)
                    koda, besedilo = link_zaslon.preklic_zahteve(posiljatelj, zahteva)
                    koncaj_enkrat(izid(False, besedilo, koda=koda))
                    return
                if parametri.get("handoff") and seja.get("screen") == "desktop":
                    # Naprava je preklopila na namizje, ker se je program odprl (ali je ze bil odprt) tam: njegovo okno
                    # postavimo v ospredje. wmctrl ni za nit vmesnika.
                    drugi = getattr(zaslon, "drugi", None)
                    if drugi is not None and hasattr(drugi, "pokazi_na_namizju"):
                        import threading
                        threading.Thread(target=drugi.pokazi_na_namizju, name="safeer-okno-namizje", daemon=True).start()
                koncaj_enkrat(izid(True, "Zaslon se deli", {**seja, "hosts": _lastni_naslovi(hub_url)}))

            if podaljsaj or link_zaslon.podaljsek_zaseden():
                # Vklop ali izklop navideznega monitorja traja do 8 s: ne v niti, ki sprejema ukaze Linka.
                import threading
                link_zaslon.zacetek_caka(posiljatelj, 1)

                def zacni_v_niti() -> None:
                    try:
                        zacni_sejo()
                    finally:
                        link_zaslon.zacetek_caka(posiljatelj, -1)
                threading.Thread(target=zacni_v_niti, name="safeer-zaslon-podaljsek", daemon=True).start()
            else:
                zacni_sejo()
        elif d in DEJANJA_PREDAJA:
            # Kaj racunalnik predvaja in kje (uporabnik je na telefonu izbral »Nadaljuj z druge naprave«).
            # D-Bus do Safeer OS in zagon streznika datotek nista za glavno nit.
            if predvajanje is None:
                koncaj(izid(False, "Predvajanje tu ni na voljo", koda="ni_na_racunalniku"))
                return
            import threading

            def delo_predaja() -> None:
                try:
                    if d == "play.stop":
                        koncaj(izid(True, "Premor", predvajanje.ustavi()))
                    elif d == "play.offer":
                        # "Poslji na napravo": ponudba caka na Sprejmi/Zavrni v tihem obvestilu (core/link_predvajanje.py).
                        koncaj(izid(True, "Ponudba", predvajanje.ponudba(posiljatelj, str(parametri.get("from") or ""), parametri)))
                    else:
                        koncaj(izid(True, "Predvajanje", predvajanje.stanje(posiljatelj, hub_url)))
                except Exception as e:  # noqa: BLE001
                    koncaj(_izid_napake("Ukaz ni uspel", e))
            threading.Thread(target=delo_predaja, name="safeer-predaja", daemon=True).start()
        elif d == "host.info":
            # Kaj ima ta racunalnik (host): procesor, pomnilnik, prostor. Samo stevilke o zmogljivosti,
            # nic o vsebini - televizor mora vedeti, koliko moci ima na voljo.
            podatki = podatki_hosta()
            # Lastnik 5. 11. 2026: Usenet za drugo napravo (core/link_usenet_pomoc) - samo ozjemu krogu: odtis pove, kateri
            # indeksator ima lastnik (gostitelj se da uganiti iz seznama znanih indeksatorjev).
            if _v_ozjem_krogu(posiljatelj):
                try:
                    from core import link_usenet_pomoc      # samo paket Safeer OS (Control sam nima Medijskega centra)
                except ImportError:
                    link_usenet_pomoc = None
                try:
                    u = link_usenet_pomoc.zmoznost() if link_usenet_pomoc is not None else None
                    if u:
                        podatki["usenet"] = u
                except Exception:  # noqa: BLE001 - brez Useneta host.info dela kot prej
                    pass
            koncaj(izid(True, "Podatki o računalniku", podatki))
        elif d in DEJANJA_PRETOK:
            if datoteke is None:
                koncaj(izid(False, "Pretakanje tu ni na voljo", koda="ni_na_racunalniku"))
                return
            from core import link_sprotno
            pr = link_sprotno.sprotno()
            if d == "video.stream_stop":
                koncaj(izid(pr.ustavi_ukaz(str(parametri.get("id") or "")), "Ustavljeno"))
                return
            if d == "video.stream_status":
                st = pr.stanje(str(parametri.get("id") or ""))
                koncaj(izid(st is not None, "Stanje toka", st or {}, koda="" if st is not None else "ni_opravila"))
                return
            # Lastnik 5. 11. 2026: izdajo z Useneta (polje usenet) racunalnik prebere sam s SVOJIM racunom - to sme samo
            # naprava v ozjem krogu tega racunalnika (link_dostop.v_ozjem_krogu; nic iz sporocila tega ne podeli).
            z_usenetom = parametri.get("usenet") is not None
            if z_usenetom and not _v_ozjem_krogu(posiljatelj):
                koncaj(izid(False, "Usenet samo za napravo v ozjem krogu", koda="ni_ozji_krog"))
                return
            # Pretvarjanje obremeni procesor ali grafiko: racunalnik pomaga, kadar sme (obremenitev, pomnilnik, baterija).
            stanje_pomoci = pomoc(baterija())
            if not stanje_pomoci["lahko"]:
                koncaj(izid(False, "Racunalnik ta trenutek ne more pomagati", koda=str(stanje_pomoci["razlog"])))
                return
            import threading

            def delo_pretok() -> None:
                from core import os_stabilnost
                try:
                    krajevni = None
                    if z_usenetom:
                        # CodeRabbit 6. 11. 2026: ffmpeg, zasedenost in prostor PRED vir() - ta prenese NZB (kvota
                        # indeksatorja) in odpre NNTP; zavrnjena zahteva ne sme porabiti nicesar.
                        pr.predpreverba(parametri)
                        try:
                            from core import link_usenet_pomoc  # samo paket Safeer OS
                        except ImportError:
                            raise link_sprotno.NapakaPretoka("ni_usenet") from None
                        try:
                            krajevni = link_usenet_pomoc.vir(parametri.get("usenet"))
                        except link_usenet_pomoc.NapakaPomoci as e:
                            raise link_sprotno.NapakaPretoka(str(e)) from None
                    podatki = pr.zacni(parametri, posiljatelj, datoteke.streznik, krajevni=krajevni)
                    os_stabilnost.zapisi("safeer-control", f"video.stream za {posiljatelj}: pretvarjam {parametri.get('name')}")
                    koncaj(izid(True, "Pretvarjam sproti", podatki))
                except Exception as e:  # noqa: BLE001 - napravi povemo kratko kodo
                    koda = str(e) if type(e).__name__ == "NapakaPretoka" else "napaka"
                    os_stabilnost.zapisi("safeer-control", f"video.stream za {posiljatelj}: napaka {koda} ({e})")
                    koncaj(izid(False, "Sprotno pretvarjanje ni mogoce", koda=koda))
            threading.Thread(target=delo_pretok, name="safeer-pretok-ukaz", daemon=True).start()
        elif d == "apps.list":
            # Programi racunalnika za televizor; brez dovoljenja uporabnika vrne prazen seznam.
            if programi is None:
                koncaj(izid(False, "Programi tu niso na voljo", koda="ni_na_racunalniku"))
                return
            # Po kosih: cel seznam z ikonami preseze omejitev sporocila (256 kB).
            koliko = parametri.get("limit")
            koliko = int(koliko) if isinstance(koliko, (int, float)) and koliko else 0
            od = parametri.get("offset")
            od = int(od) if isinstance(od, (int, float)) else 0
            z_ikonami = parametri.get("icons") is not False
            podatki = programi.seznam(z_ikonami=z_ikonami, od=od, koliko=max(0, min(koliko, 60)))
            if not podatki.get("enabled"):
                koncaj(izid(True, "Računalnik programov ne deli", podatki))
            else:
                koncaj(izid(True, f"{len(podatki['items'])} programov", podatki))
        elif d in ("apps.launch", "apps.launch_locen"):
            if d == "apps.launch_locen":
                parametri = dict(parametri, locen=True)
            if programi is None:
                koncaj(izid(False, "Programi tu niso na voljo", koda="ni_na_racunalniku"))
                return
            oznaka = str(parametri.get("app", "") or "")
            if parametri.get("locen") and getattr(programi, "drugi", None) is None:
                # Oddaljeno namizje z druge naprave: brez locenega zaslona programa ne odpremo na namizju uporabnika.
                koncaj(izid(False, "Računalnik nima ločenega zaslona", koda="ni_locenega_zaslona"))
                return
            drugi = getattr(programi, "drugi", None)
            if isinstance(parametri.get("view"), dict) and drugi is not None and hasattr(drugi, "pripravi_za_gledalca"):
                # Navidezno namizje v locljivosti in DPI gledalca ze pred zagonom programa (link_sway.razdeli_merilo).
                try:
                    drugi.pripravi_za_gledalca(parametri["view"])
                except Exception as e:  # noqa: BLE001 - program se odpre tudi brez tega (velikost dobi ob screen.start)
                    print("[daljinec] pogled pred zagonom:", e, flush=True)
            if programi.zazeni(oznaka):
                koncaj(izid(True, "Program se zaganja"))
            else:
                koncaj(izid(False, "Tega programa ni na seznamu", koda="ni_programa"))
        elif d == "apps.running":
            # Kateri od teh programov res tece: televizor krizec v vrstici Nadaljuj pokaze samo pri
            # odprtih (prej je bil tudi pri programih, ki jih je konec seje ze zaprl).
            if programi is None:
                koncaj(izid(False, "Programi tu niso na voljo", koda="ni_na_racunalniku"))
                return
            oznake = parametri.get("apps") if isinstance(parametri.get("apps"), list) else []
            tecejo = [str(o) for o in oznake[:50] if isinstance(o, str) and programi.tece(o)]
            koncaj(izid(True, "Odprti programi", {"running": tecejo}))
        elif d == "apps.close":
            # Program, zagnan s televizorja, je doslej ostal odprt in jemal pomnilnik;
            # zdaj ga je mogoce zapreti z istega mesta, kjer si ga zagnal.
            if programi is None:
                koncaj(izid(False, "Programi tu niso na voljo", koda="ni_na_racunalniku"))
                return
            koliko = programi.zapri(str(parametri.get("app", "") or ""))
            if koliko > 0:
                koncaj(izid(True, "Program se zapira", {"closed": koliko}))
            else:
                koncaj(izid(False, "Ta program ne teče", koda="ne_tece"))
        elif d == "open_url":
            url = str(parametri.get("url", "")).strip()
            if not (url.startswith("http://") or url.startswith("https://")):
                koncaj(izid(False, "Dovoljeni so samo naslovi http(s)"))
                return
            odpri_naslov(url)
            koncaj(izid(True, "Stran se odpira"))
        elif d == "volume":
            koncaj(_glasnost(parametri))
        elif d == "status":
            s = {"app": "safeer-control-linux", "version": _razlicica_control(), "foreground": True,
                 "actions": DEJANJA_CONTROL + DEJANJA_HOST + (DEJANJA_DATOTEKE + DEJANJA_TOK_TORRENTA + DEJANJA_PRETOK if datoteke is not None else [])
                            + (DEJANJA_MAGNET + DEJANJA_SEZNAMI + DEJANJA_ISKANJE + DEJANJA_MEDIJ if _safeer_os() else [])
                            + (DEJANJA_PREDAJA if predvajanje is not None else [])
                            + (DEJANJA_PROGRAMI if programi is not None and programi.vklopljeno else [])
                            + (DEJANJA_ZASLON if zaslon is not None and zaslon.na_voljo().get("dovoljeno") else []),
                 "keys": [], "title": "Safeer Control"}
            if datoteke is not None:
                s["shared_folders"] = len(datoteke.poti())
            try:
                s["hostname"] = os.uname().nodename
            except Exception:
                pass
            g = _glasnost({})
            if g.get("ok") and g.get("data"):
                s["volume"] = g["data"].get("level")
                s["muted"] = g["data"].get("muted")
            koncaj(izid(True, "Stanje", s))
        elif d in DEJANJA:
            koncaj(izid(False, "Na Safeer Controlu to ni na voljo (ni brskalnika)", koda="ni_v_ospredju"))
        else:
            koncaj(izid(False, f"Neznano dejanje: {d}" if d else "Manjka dejanje", koda="neznano_dejanje"))
    except Exception as e:  # noqa: BLE001
        koncaj(_izid_napake("Ukaz ni uspel", e))


#: Zmoznosti televizorja v screen.start: "codecs" najvec toliko nizov, vsak najvec toliko znakov.
KODEKI_NAJVEC, KODEK_NAJVEC_ZNAKOV = 8, 16


def _zmoznosti_zaslona(parametri: dict) -> dict:
    """Izrecne zmoznosti televizorja iz screen.start za Zaslon.zacni (kodeki=, najvecja=).

    "rob" (promili okvira) samo kot celo stevilo 1..80. "codecs" velja samo kot seznam (list) z najvec KODEKI_NAJVEC nizi (str) dolzine do
    KODEK_NAJVEC_ZNAKOV; "maxsize" samo kot slovar (dict). Kar ni tako, se prezre: klic zacni je
    takrat enak kot doslej (H.264 do 1080p). Vsebino "maxsize" preveri link_zaslon (_velikost_izjave).
    """
    dodatno: dict = {}
    kodeki = parametri.get("codecs")
    if (isinstance(kodeki, list) and len(kodeki) <= KODEKI_NAJVEC
            and all(isinstance(k, str) and len(k) <= KODEK_NAJVEC_ZNAKOV for k in kodeki)):
        dodatno["kodeki"] = list(kodeki)
    najvecja = parametri.get("maxsize")
    if isinstance(najvecja, dict):
        dodatno["najvecja"] = dict(najvecja)
    # "monitor": ime izhoda, ki ga gledalec hoce (iz "monitors" prejsnjega odgovora); preveri ga link_zaslon.
    monitor = parametri.get("monitor")
    if isinstance(monitor, str) and 0 < len(monitor) <= 32:
        dodatno["monitor"] = monitor
    # "rob": okvir slike v promilih (ZaslonRob na TV; lastnik 25. 11. 2026: TV obreze video ravnino). Samo celo
    # stevilo 1..80 (bool ne); sicer kljuca ni in klic zacni je enak kot doslej.
    rob = parametri.get("rob")
    if type(rob) is int and 0 < rob <= 80:
        dodatno["rob"] = rob
    return dodatno


def podatki_hosta() -> dict:
    """Procesor, pomnilnik in prostor tega racunalnika (Linux: /proc in os.statvfs)."""
    p: Dict[str, object] = {}
    try:
        p["hostname"] = os.uname().nodename
        p["sistem"] = _ime_sistema()
    except Exception:
        pass
    # Procesor: ime, stevilo jeder, povprecna obremenitev zadnje minute
    cpu: Dict[str, object] = {}
    try:
        cpu["jedra"] = os.cpu_count() or 0
        with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as f:
            for vrstica in f:
                if vrstica.lower().startswith("model name"):
                    cpu["model"] = vrstica.split(":", 1)[1].strip()
                    break
        cpu["obremenitev"] = round(os.getloadavg()[0], 2)
    except Exception:
        pass
    if cpu:
        p["cpu"] = cpu
    # Pomnilnik: skupaj in res na voljo (MemAvailable, ne le prosti)
    ram: Dict[str, object] = {}
    try:
        with open("/proc/meminfo", encoding="utf-8", errors="replace") as f:
            for vrstica in f:
                kljuc, _, vrednost = vrstica.partition(":")
                if kljuc == "MemTotal":
                    ram["skupaj"] = int(vrednost.split()[0]) * 1024
                elif kljuc == "MemAvailable":
                    ram["prosto"] = int(vrednost.split()[0]) * 1024
    except Exception:
        pass
    if ram:
        p["ram"] = ram
    # Prostor: disk, na katerem je domaca mapa uporabnika
    try:
        st = os.statvfs(os.path.expanduser("~"))
        p["disk"] = {"skupaj": st.f_blocks * st.f_frsize, "prosto": st.f_bavail * st.f_frsize}
    except Exception:
        pass
    # Graficna kartica: od nje je odvisno, kako tekoca je slika racunalnika na televizorju
    gpu = _graficna()
    # Kodirniki/dekodirniki za sprotno pretvarjanje (ffmpeg): naprave po tem izberejo pomocnika (SprotnaPomoc).
    try:
        from core import link_sprotno
        gpu.update(link_sprotno.sprotno().kodirniki())
    except Exception:
        pass
    if gpu:
        p["gpu"] = gpu
    p["vrsta"] = "racunalnik"
    bat = baterija()
    if bat:
        p["baterija"] = bat
    p["pomoc"] = pomoc(bat)
    # Delo v ozadju (storage.put, video.transcode) samo po 10 min brez uporabe racunalnika (lastnik 5. 11. 2026).
    from core import delo_v_ozadju
    p["pomoc"].update(delo_v_ozadju.za_host_info(p["pomoc"], delo_v_ozadju.nedejavnost_s()))
    return p


def baterija(koren: str = "/sys/class/power_supply") -> Dict[str, object]:
    """Baterija prenosnika: raven in ali je na omrezju ({} pri namiznem racunalniku)."""
    raven, polni, na_omrezju = -1, False, False
    try:
        for ime in sorted(os.listdir(koren)):
            pot = os.path.join(koren, ime)
            try:
                with open(os.path.join(pot, "type"), encoding="utf-8") as d:
                    vrsta = d.read().strip()
            except OSError:
                continue
            if vrsta == "Mains":
                try:
                    with open(os.path.join(pot, "online"), encoding="utf-8") as d:
                        na_omrezju = na_omrezju or d.read().strip() == "1"
                except OSError:
                    pass
            elif vrsta == "Battery" and raven < 0:
                try:
                    with open(os.path.join(pot, "capacity"), encoding="utf-8") as d:
                        raven = int(d.read().strip())
                    with open(os.path.join(pot, "status"), encoding="utf-8") as d:
                        polni = d.read().strip() in ("Charging", "Full")
                except (OSError, ValueError):
                    pass
    except OSError:
        return {}
    if raven < 0:
        return {}
    return {"raven": raven, "polni": polni or na_omrezju}


#: Zakon solidarnosti (enako kot na telefonu): na bateriji pomaga od 40 %, pod 30 % neha.
VKLOP_BATERIJA = 40
IZKLOP_BATERIJA = 30
_POMAGA = {"zadnje": True}


def pomoc(bat: Optional[Dict[str, object]] = None, zmogljivost=None) -> Dict[str, object]:
    """Ali ta racunalnik ta trenutek sme prevzeti delo drugih naprav: {lahko, razlog}.
    Razlogi: preobremenjen, malo_pomnilnika, ni_prostora (core/link_datoteke.py) ali baterija."""
    try:
        from core import link_datoteke
        razlog = (zmogljivost or link_datoteke.prosta_zmogljivost)(os.path.expanduser("~"), 0)
    except Exception:
        razlog = ""
    if razlog:
        return {"lahko": False, "razlog": razlog}
    if bat and not bat.get("polni"):
        raven = int(bat.get("raven", 100))
        if raven >= VKLOP_BATERIJA:
            _POMAGA["zadnje"] = True
        elif raven < IZKLOP_BATERIJA:
            _POMAGA["zadnje"] = False
        if not _POMAGA["zadnje"]:
            return {"lahko": False, "razlog": "baterija"}
    elif bat:
        _POMAGA["zadnje"] = True
    return {"lahko": True, "razlog": ""}


def _graficna() -> Dict[str, object]:
    """Ime graficne kartice, gonilnik jedra in ali zna strojno kodirati sliko (VA-API).

    Beremo samo tisto, kar je na Linuxu pri roki: `lspci` za ime in /sys/class/drm za gonilnik.
    Nicesar ne namescamo in nic ne gre v splet; ce cesa ni, tisti podatek preprosto izpustimo."""
    g: Dict[str, object] = {}
    lspci = shutil.which("lspci")
    if lspci:
        try:
            izpis = subprocess.run([lspci, "-mm"], capture_output=True, text=True, timeout=3).stdout
            for vrstica in izpis.splitlines():
                if not any(razred in vrstica for razred in
                           ('"VGA compatible controller"', '"3D controller"', '"Display controller"')):
                    continue
                deli = re.findall(r'"([^"]*)"', vrstica)
                if len(deli) >= 3:
                    ime = (deli[1] + " " + deli[2]).strip()
                    g["model"] = re.sub(r"\s*\((rev|prog-if)[^)]*\)", "", ime).strip()
                break
        except Exception:
            pass
    try:
        for kartica in sorted(os.listdir("/sys/class/drm")):
            if not re.fullmatch(r"card\d+", kartica):
                continue
            gonilnik = os.path.basename(os.path.realpath(
                os.path.join("/sys/class/drm", kartica, "device", "driver")))
            if gonilnik and gonilnik != "driver":
                g["gonilnik"] = gonilnik
                break
    except Exception:
        pass
    try:
        from . import link_zaslon
        g["strojno"] = bool(link_zaslon.vaapi_naprava())
    except Exception:
        pass
    return g


def _ime_sistema() -> str:
    try:
        with open("/etc/os-release", encoding="utf-8", errors="replace") as f:
            for vrstica in f:
                if vrstica.startswith("PRETTY_NAME="):
                    return vrstica.split("=", 1)[1].strip().strip('"')
    except Exception:
        pass
    return "Linux"


def _razlicica_control() -> str:
    try:
        tu = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(tu, "packaging", "VERSION_CONTROL"), encoding="utf-8") as d:
            return d.read().strip()
    except Exception:
        return ""


def _webview(app):
    try:
        return app.get_active_webview()
    except Exception:
        return None


def _tipka(app, ime: str) -> dict:
    wv = _webview(app)
    if ime == "home":
        app.load_homepage()
        return izid(True, "Domov")
    if wv is None:
        return izid(False, "Ni odprtega zavihka")
    if ime == "back":
        if wv.can_go_back():
            wv.go_back()
            return izid(True, "Nazaj")
        return izid(False, "Ni strani za nazaj")
    if ime == "forward":
        if wv.can_go_forward():
            wv.go_forward()
            return izid(True, "Naprej")
        return izid(False, "Ni strani za naprej")
    if ime == "reload":
        wv.reload()
        return izid(True, "Osvezeno")
    if ime in ("up", "page_up"):
        return _drsenje(app, "up")
    if ime in ("down", "page_down"):
        return _drsenje(app, "down")
    if ime in ("play_pause", "play", "pause", "stop", "mute", "unmute"):
        telo = {
            "play_pause": "if(v.paused){v.play();}else{v.pause();}",
            "play": "v.play();",
            "pause": "v.pause();",
            "stop": "v.pause();v.currentTime=0;",
            "mute": "v.muted=true;",
            "unmute": "v.muted=false;",
        }[ime]
        _izvedi_js(wv, _js_video(telo))
        return izid(True, f"Tipka {ime}")
    if ime in ("left", "right", "ok", "center", "menu"):
        return izid(False, "Tipke daljinca na racunalniku ni; uporabi misko ali tipkovnico", koda="ni_na_racunalniku")
    return izid(False, f"Neznana tipka: {ime}", koda="neznana_tipka")


def _drsenje(app, smer: str) -> dict:
    wv = _webview(app)
    if wv is None:
        return izid(False, "Ni odprtega zavihka")
    js = {
        "up": "window.scrollBy({top:-Math.round(window.innerHeight*0.8),behavior:'smooth'})",
        "down": "window.scrollBy({top:Math.round(window.innerHeight*0.8),behavior:'smooth'})",
        "top": "window.scrollTo({top:0,behavior:'smooth'})",
        "bottom": "window.scrollTo({top:document.documentElement.scrollHeight,behavior:'smooth'})",
    }.get(smer)
    if not js:
        return izid(False, f"Neznana smer: {smer}")
    _izvedi_js(wv, js)
    return izid(True, f"Drsenje {smer}")


def _odpri(app, url: str, odpri_naslov: Callable[[str], None]) -> dict:
    if url in ("home", "safeer://home"):
        app.load_homepage()
        return izid(True, "Domov")
    if not (url.startswith("http://") or url.startswith("https://")):
        return izid(False, "Dovoljeni so samo naslovi http(s)")
    odpri_naslov(url)
    return izid(True, "Stran se odpira")


def _pactl(*argumenti: str) -> subprocess.CompletedProcess:
    # Pot iz which, ne ime: izbire programa ne prepustimo PATH-u (Suricode 18. 12. 2026). Brez pactl FileNotFoundError kot doslej.
    return subprocess.run([shutil.which("pactl") or "pactl", *argumenti], capture_output=True, text=True, timeout=3)


def _glasnost(parametri: dict) -> dict:
    """Glasnost racunalnika prek PulseAudio/PipeWire (pactl); brez njega dejanja ni."""
    if not shutil.which("pactl"):
        return izid(False, "Glasnosti tu ni mogoce nastaviti (ni pactl)")
    smer = str(parametri.get("direction", "")).strip().lower()
    raven = parametri.get("level")
    try:
        if isinstance(raven, (int, float)) and 0 <= int(raven) <= 100:
            _pactl("set-sink-volume", "@DEFAULT_SINK@", f"{int(raven)}%")
        elif smer == "up":
            _pactl("set-sink-volume", "@DEFAULT_SINK@", "+5%")
        elif smer == "down":
            _pactl("set-sink-volume", "@DEFAULT_SINK@", "-5%")
        elif smer == "mute":
            _pactl("set-sink-mute", "@DEFAULT_SINK@", "1")
        elif smer == "unmute":
            _pactl("set-sink-mute", "@DEFAULT_SINK@", "0")
        elif smer == "toggle_mute":
            _pactl("set-sink-mute", "@DEFAULT_SINK@", "toggle")
        elif smer:
            return izid(False, f"Neznana smer glasnosti: {smer}")
        trenutno = _pactl("get-sink-volume", "@DEFAULT_SINK@").stdout
        utisano = "yes" in _pactl("get-sink-mute", "@DEFAULT_SINK@").stdout.lower()
    except Exception as e:  # noqa: BLE001
        return _izid_napake("Glasnosti ni bilo mogoce nastaviti", e)
    odstotki = None
    for kos in trenutno.replace("/", " ").split():
        if kos.endswith("%") and kos[:-1].isdigit():
            odstotki = int(kos[:-1])
            break
    podatki = {"level": odstotki, "muted": utisano}
    return izid(True, f"Glasnost {odstotki if odstotki is not None else '?'} %", podatki)


def _znova_zazeni(app) -> dict:
    """Zazene nov primerek istega programa in ta konca. Odprti zavihki se obnovijo iz seje."""
    from core import okolje_procesa
    ukaz = okolje_procesa.python_ukaz() + list(sys.argv)
    try:
        subprocess.Popen(ukaz, start_new_session=True, close_fds=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:  # noqa: BLE001
        return _izid_napake("Ponovnega zagona ni bilo mogoce zaceti", e)
    from gi.repository import GLib

    def koncaj():
        try:
            app.close()
        except Exception:
            pass
        try:
            from gi.repository import Gtk
            if hasattr(Gtk, "main_quit"):
                Gtk.main_quit()                     # GTK3
            elif app.get_application() is not None:
                app.get_application().quit()        # GTK4 nima glavne zanke Gtk.main
        except Exception:
            pass
        return False
    GLib.timeout_add(600, koncaj)
    return izid(True, "Safeer se znova zaganja")


def _pocisti(app) -> dict:
    """Pocisti predpomnilnik WebKita (ne piskotkov in ne gesel)."""
    try:
        _Gdk, WebKit2 = _gdk_webkit()
        wv = _webview(app)
        # WebKitGTK 6.0: podatki strani so na NetworkSession, ne na WebContext.
        seja = wv.get_network_session() if wv is not None else WebKit2.NetworkSession.get_default()
        upravitelj = seja.get_website_data_manager()
        vrste = WebKit2.WebsiteDataTypes.DISK_CACHE | WebKit2.WebsiteDataTypes.MEMORY_CACHE
        # Predpomnilnika aplikacij (AppCache) WebKitGTK 6.0 nima vec.
        if hasattr(WebKit2.WebsiteDataTypes, "OFFLINE_APPLICATION_CACHE"):
            vrste |= WebKit2.WebsiteDataTypes.OFFLINE_APPLICATION_CACHE
        upravitelj.clear(vrste, 0, None, None, None)
        return izid(True, "Predpomnilnik pociscen")
    except Exception as e:  # noqa: BLE001
        return _izid_napake("Predpomnilnika ni bilo mogoce pocistiti", e)


def stanje(app) -> dict:
    wv = _webview(app)
    s = {
        "app": "safeer-browser-linux",
        "version": _razlicica(),
        "foreground": True,
        "actions": DEJANJA,
        "keys": TIPKE,
        "url": (wv.get_uri() if wv is not None else "") or "",
        "title": (wv.get_title() if wv is not None else "") or "",
    }
    try:
        s["hostname"] = os.uname().nodename
    except Exception:
        pass
    return s


def _posnetek(app, koncaj: Callable[[dict], None]) -> None:
    """Posnetek vidnega dela dejavnega zavihka, pomanjsan na 640 px, kot JPEG (data URL)."""
    wv = _webview(app)
    if wv is None:
        koncaj(izid(False, "Ni odprtega zavihka"))
        return
    Gdk, WebKit2 = _gdk_webkit()
    from gi.repository import GdkPixbuf
    import base64

    def gotovo(pogled, rezultat, *_a):
        try:
            # WebKitGTK 6.0 vrne Gdk.Texture.
            povrsina = pogled.get_snapshot_finish(rezultat)
            sirina, visina = povrsina.get_width(), povrsina.get_height()
            if sirina <= 0 or visina <= 0:
                koncaj(izid(False, "Zaslon se ni pripravljen"))
                return
            slika = Gdk.pixbuf_get_from_texture(povrsina)
            merilo = min(1.0, 640.0 / sirina)
            if merilo < 1.0:
                slika = slika.scale_simple(max(1, int(sirina * merilo)), max(1, int(visina * merilo)),
                                           GdkPixbuf.InterpType.BILINEAR)
            ok, bajti = slika.save_to_bufferv("jpeg", ["quality"], ["55"])
            if not ok:
                koncaj(izid(False, "Posnetka ni bilo mogoce zakodirati"))
                return
            koncaj(izid(True, "Posnetek zaslona", {
                "image": "data:image/jpeg;base64," + base64.b64encode(bytes(bajti)).decode("ascii"),
                "width": slika.get_width(), "height": slika.get_height(),
            }))
        except Exception as e:  # noqa: BLE001
            koncaj(_izid_napake("Posnetka ni bilo mogoce narediti", e))

    try:
        wv.get_snapshot(WebKit2.SnapshotRegion.VISIBLE, WebKit2.SnapshotOptions.NONE, None, gotovo)
    except Exception as e:  # noqa: BLE001
        koncaj(_izid_napake("Posnetka ni bilo mogoce narediti", e))


__all__ = ["ZMOZNOST", "DEJANJA", "TIPKE", "izvedi", "izid", "sporocilo_izida", "stanje"]
