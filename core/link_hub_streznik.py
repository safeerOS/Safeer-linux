"""Safeer Hub na racunalniku: da televizor ni vec pogoj, da se naprave vidijo.

Doslej je bil racunalnik v Safeer Linku samo odjemalec - `cast.register` je znal poslati, nikoli
obravnavati. Zato je ugasnjen televizor pomenil, da telefon in tablica izgubita racunalnik, ceprav
je ta ves cas prizgan. Tu je druga stran: isti protokol, kot ga govori HubUsmerjevalnik na
televizorju, da odjemalcev ni treba spreminjati.

Kaj ta Hub zna in cesa namenoma ne:

  * **zna** prijavo naprav iz kroga zaupanja (podpis kljuca, brez kode), seznam naprav,
    posredovanje sporocil (cast., share., control., sync.) in stanje;
  * **zna** seznanitev nove naprave s 6-mestno kodo (SPAKE2, isti postopek in iste napake kot
    HubUsmerjevalnik). Kodo pokazejo televizor in druge naprave z zaslonom v Linku (sporocilo
    `pair.code`) ter obvestilo na racunalniku. Koda po omrezju do nove naprave ne potuje nikoli;
    po NAJVEC_POSKUSOV napakah prijava pade. Nova naprava z zetonom vpise svoj kljuc v krog
    (`/cast/trust/enroll`), od tedaj se prijavlja s podpisom kot vse druge.

Zaupanje: Hub ima isto potrdilo TLS kot Controlov streznik datotek, torej **isti kljuc**, ki je
v krogu zaupanja. Naprava zato ta Hub prepozna po kljucu v potrdilu in se prijavi s podpisom,
brez nove kode - tocno tako, kot bi se na drugem televizorju.

Meje so v zasnovi, ne v zaupanju v naprave: najvec naprav, najvecje sporocilo, izhodna vrsta na
povezavo in izmet naprave, ki ne bere (glej core/link_ws.py).
"""

from __future__ import annotations

import base64
import collections
import http.server
import io
import json
import os
import logging
import hashlib
import math
import re
import secrets
import socket
import ssl
import sys
import threading
import time
from typing import Callable, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

from collections import OrderedDict

from core import link_dostop, link_hub_deljenje, link_krog, link_obramba, link_spremembe, link_tls, link_varovalka, link_viri, link_ws, os_deskriptorji

#: Vrata Huba. Najprej privzeta (naprave jih poznajo tudi brez mDNS), sicer katerakoli prosta.
PRIVZETA_VRATA = 8990
POT_WS = "/cast/ws"
#: Deljene datoteke prek Huba (tok in prenos tudi prek Global Linka).
POT_DATOTEKE = "/cast/d/"
POT_SLICICE = "/cast/thumb/"
#: Mreza slicic z zastarelim zetonom naredi desetine zahtev hkrati: za /cast/thumb/ steje en dogodek obrambe na vir na
#: ROK_SLICIC_S, sicer bi vir (in z njim ves Link) zaprli za 10 minut (pregled 25. 10. 2026, S3; prej samo Windows).
ROK_SLICIC_S = 10.0
_zavrnjene_slicice: Dict[str, float] = {}
_zavrnjene_slicice_kljuc = threading.Lock()


def _steje_zavrnjeno_slicico(vir: str, zdaj: Optional[float] = None) -> bool:
    """Ali zavrnjena zahteva /cast/thumb/ tega vira steje za obrambo (prva v ROK_SLICIC_S da, ostale ne)."""
    zdaj = time.monotonic() if zdaj is None else zdaj
    with _zavrnjene_slicice_kljuc:
        if zdaj - _zavrnjene_slicice.get(vir, -1e9) < ROK_SLICIC_S:
            return False
        _zavrnjene_slicice[vir] = zdaj
        if len(_zavrnjene_slicice) > 1024:
            for k in sorted(_zavrnjene_slicice, key=_zavrnjene_slicice.get)[:512]:
                _zavrnjene_slicice.pop(k, None)
        return True

#: Deljenje med napravami (core/link_hub_deljenje.py): besedilo, oddaja datoteke in njen prevzem.
POT_BESEDILO = "/cast/share/text"
#: Ime, ki ga napravi da uporabnik (zivi v krogu zaupanja, vidijo ga vse naprave).
POT_PREIMENUJ = "/cast/devices/rename"
POT_ODDAJA = "/cast/file"
POT_PREVZEM = "/cast/file/"
#: Deljenje zaslona (link_hub_deljenje.Zasloni): zacetek in konec, pod POT_ZASLON tok okvirjev in gledalec.
POT_ZASLON_START = "/cast/share/screen/start"
POT_ZASLON_STOP = "/cast/share/screen/stop"
POT_ZASLON = "/cast/screen/"
#: Slika zaslona TEGA racunalnika za gledalca, ki je zdoma (Global Link pripelje samo do vrat Huba).
POT_NAMIZJE = "/cast/desktop"
#: Toliko neprebranega telesa se preberemo in zavrzemo, da odjemalec dobi odgovor z napako; pri vecjem zapremo.
NAJVEC_ZAVRZENEGA = 64 * 1024 * 1024

#: Naprav, sosedov, vstopnic, sej in zetonov clanov ne omejuje skupna stevilka (lastnik, 18. 10. 2026: prej 32 naprav,
#: 16 sosednjih Hubov, 64 sej, 64 vstopnic in 32 zetonov - v podjetju bi naprave druga drugi izrinjale seje ali
#: ostale zunaj). Nova naprava ali sosed se sprejme, ce ima racunalnik nad rezervo deskriptor in pomnilnik za njeno
#: povezavo (core/link_viri.py; izhodna vrsta WebSocket je do link_ws.NAJVEC_BAJTOV_V_VRSTI = 512 KiB, zato 1 MiB);
#: sicer odgovor ni_virov in obvestilo na tem racunalniku - ne tiha zavrnitev.
DESKRIPTORJEV_NAPRAVE = 1
POMNILNIK_NAPRAVE = 1024 * 1024
NAJVEC_IMENA = 64
#: Izziv za podpis velja kratko in samo enkrat. Izziv dobi kdorkoli (se nepreverjen): zato fiksna meja, a polna
#: tabela ne zavrne novega izziva - izpade najstarejsi (clan svojega porabi v nekaj milisekundah; prej je poplava
#: izzivov za 60 s zaprla prijavo vsem clanom).
IZZIV_VELJA_S = 60.0
NAJVEC_IZZIVOV = 1024
#: Vstopnica je enkratna in kratkoziva: iz nje nastane ena povezava WebSocket. Dobi jo samo clan (podpis ali zeton).
VSTOPNICA_VELJA_S = 60.0
#: Na NAPRAVO (id) obdrzimo najvec toliko najnovejsih vstopnic, sej in zetonov: nova prijava naprave nadomesti njene
#: stare (odjemalec hrani samo zadnjo) - nikoli ne izrine zapisov drugih naprav. Skupne meje ni.
NAJVEC_NA_NAPRAVO = 16
#: Protokol, ki ga govorimo (isto kot HubUsmerjevalnik).
RAZLICICA_PROTOKOLA = "1"
IDENTITETA_HUBA = "safeer-link-hub"
#: Seznanitev s kodo (kot HubUsmerjevalnik): koda velja 5 minut, najvec 5 napak, najvec 8 cakajocih.
PIN_VELJA_S = 300.0
#: Odgovor napravi, ki zeli zaceti prijavo s kodo, ko jo je varovalka zaprla.
BESEDILO_KODA_ZAPRTA = ("Povezovanje s kodo je začasno zaprto, ker je nekdo ugibal kodo. Na napravi v Safeer Linku "
                        "odpri »Poveži naprave« ali uporabi kodo QR.")
NAJVEC_POSKUSOV = 5
#: Najvec neuspelih vnosov kode naprave na minuto (vse naprave skupaj): 10/min pri 10^6 moznostih in 5 minutah
#: veljavnosti pomeni manj kot 1 : 20 000 moznosti za ugibanje.
NAJVEC_KODA_NAPAK = 10
NAJVEC_CAKAJOCIH = 8
#: Zeton iz seznanitve je samo za prvo prijavo in vpis kljuca v krog; potem naprava pride s podpisom.
ZETON_VELJA_S = 86400.0
NACIN_SPAKE2 = "spake2"
#: Naprava iz kroga dobi po prijavi s podpisom kratkoziv HTTP zeton (enako kot TV Hub).
SEJA_VELJA_S = 12 * 60 * 60.0

#: Seznanitev (koda, QR) ne izda zetona za id, ki ze pripada napravi v krogu (glej Hub._id_ze_v_krogu).
#: Naprave brez dokaza kljuca clan brez polnega dostopa ne more dodati (Hub._porok_ali_dokaz).
BESEDILO_RABI_POROKA = ("Napravo lahko doda samo naprava s polnim dostopom. Začnite znova na novi napravi: kodo bo pokazal "
                        "računalnik, ki gosti Safeer Link.")
BESEDILO_ID_ZASEDEN = "Ta naprava je že v krogu zaupanja. Poveže se s svojim ključem; za novo seznanitev jo najprej odstranite iz Linka."

#: Vrstica zahteve in glave morajo priti v toliko sekundah od prvega bajta zahteve. Prej je rok (10 s) veljal za vsak
#: recv posebej: odjemalec, ki je poslal bajt vsakih 9 s, je nit in deskriptor drzal za vedno (slowloris, 19. 10. 2026).
ROK_GLAV_S = 15.0
#: Hkratne povezave z naslova, ki se se ni izkazal kot clan kroga (link_obramba.zaupa), in vseh takih skupaj. Fiksna
#: meja velja samo za nepreverjene (core/link_viri.py); clani in ta racunalnik (zanka) je nimajo. Seznanitev odpre
#: eno ali dve povezavi, WebKit najvec 6 na streznik - 16 je dovolj; 256 niti ne ogrozi procesa.
NAJVEC_NEPREVERJENIH_NA_VIR = 16
NAJVEC_NEPREVERJENIH = 256


#: Link Mesh (docs/LINK-MESH.md): vsaka naprava gosti svoj Hub, Hubi so sosedje vsak z vsakim.
MESH = "mesh1"
#: Najvecje sporocilo, ki ga sosed sme poslati za eno napravo (tehnicna meja okvirja, link_ws.NAJVECJE_SPOROCILO).
#: Stevila sosedov ne omejuje stevilka (glej DESKRIPTORJEV_NAPRAVE).
NAJVEC_MESH_SPOROCILO = 1024 * 1024 + 128 * 1024   # skladno z link_ws.NAJVECJE_SPOROCILO
#: Sosed sam utripa vsakih 10 s (Linux UTRIP_S, Android pingInterval). Sosednja povezava, ki je v tem roku nekaj
#: prejela, je ziva: ponovni klic istega soseda (isti Hub pod drugim id-jem, npr. `n-x` in `n-x-control`) je ne
#: zamenja - sicer povezava niha in odgovori gredo v zaprto vticnico (tablica, 17. 10. 2026).
ZIVA_SOSEDNJA_S = 15.0
#: Brez vsakega prejetega bajta toliko casa (trije zamujeni utripi in nas ping po 25 s tisine) je dohodna sosednja
#: povezava polodprta: zapremo jo, da gre ukaz v "ni_poti" in Mesh soseda poklice znova (prej sele po ~100 s).
#: 30 s je pongu na nas ping (po 25 s) pustilo samo 5 s. Meritev 18. 10. 2026 (pravi link_ws.Povezava, rele kot
#: skupno ozko grlo z oddajo datoteke): pong pride v 2,4 s (1 Mbit/s, medpomnilnik 256 KiB), 4,5 s (0,5 Mbit/s),
#: 8,8 s (0,25 Mbit/s ali 1 Mbit/s z 1 MiB) - zdrava povezava bi se zaprla. 40 s: 15 s za pong, 6 s rezerve nad 8,8 s.
TIHI_SOSED_S = 40.0

#: Safeer Chat: najvec cakajocih sporocil na napravo in koliko casa pocakajo.
KLEPET_NA_NAPRAVO = 100
KLEPET_ZIVLJENJE_S = 7 * 24 * 3600.0


#: Oddaje brez cilja, ki nosijo zasebno stanje naprave, in kaj mora imeti prejemnik odprto pri izvoru: kaj naprava
#: predvaja (cast.status) in usklajevanje (sync.*).
OMEJENE_ODDAJE = {"cast.status": link_dostop.PREDVAJALNIK, "sync.data": link_dostop.VSE, "sync.request": link_dostop.VSE}


def _jedro_naprave(device_id: str) -> str:
    """Jedro naprave za sezname prejemnikov (link_dostop.kljuc_shrambe). Oznaka, pod katero je v krogu drug kljuc,
    dobi kljuc, ki ni enak nobenemu jedru - v nobenem seznamu prejemnikov je ni."""
    try:
        return link_dostop.kljuc_shrambe(device_id)
    except Exception:  # noqa: BLE001
        return "brez-jedra:" + str(device_id or "")


def _zdaj() -> float:
    return time.time()


def _json(telo: dict) -> bytes:
    return json.dumps(telo, ensure_ascii=False).encode("utf-8", "replace")


def _gostitelj_naslova(naslov) -> str:
    """Gostitelj iz naslova povezave: goli IP (dohodna povezava) ali wss://gostitelj:vrata/pot (odhodna).
    IPv4 v zapisu IPv6 (::ffff:a.b.c.d) vrne kot IPv4, obmocje vmesnika (%eth0) odreze."""
    naslov = str(naslov or "").strip()
    if "://" in naslov:
        try:
            naslov = urlparse(naslov).hostname or ""
        except Exception:
            return ""
    naslov = naslov.strip("[]").split("%", 1)[0]
    if naslov.lower().startswith("::ffff:") and "." in naslov:
        naslov = naslov[7:]
    return naslov


def _samo_tukaj(naslov) -> bool:
    """Naslov, ki velja samo na racunalniku, kjer je nastal: zanka (127.x, ::1, localhost), IPv6 naslov povezave
    (fe80::/10 - brez vmesnika ga drug racunalnik ne more uporabiti) ali nic."""
    g = _gostitelj_naslova(naslov).lower()
    return not g or g in ("localhost", "::1") or g.startswith("127.") or g[:3] in ("fe8", "fe9", "fea", "feb")


def _naslov_za_druge(naslov, gostitelj: str) -> str:
    """Naslov naprave, kot velja ZUNAJ racunalnika, na katerem tece njen Hub.

    Hub programu, ki se nanj poveze z istega racunalnika (svoj Safeer Control, svoj Safeer OS), pripise 127.0.0.1.
    Ta naslov velja samo tam: kdor ga dobi na drugi napravi, se z njim poveze sam nase (telefon je tako namesto
    zaslona racunalnika klical svoja vrata). Cez mejo Huba zato namesto zanke potuje naslov racunalnika, na katerem
    naprava je (`gostitelj`). Ce ga ne poznamo (sosed prek Global Linka), naslova ni: "" pove resnico,
    127.0.0.1 pa bi kazal na napacno napravo.
    """
    if not _samo_tukaj(naslov):
        return str(naslov)
    return "" if _samo_tukaj(gostitelj) else _gostitelj_naslova(gostitelj)


def _konec_povezave(povezava, kateri: str) -> str:
    """IP enega konca sosednje povezave iz njene vticnice: "getsockname" = nas, "getpeername" = sosedov.
    Dohodna povezava (link_ws.Povezava) ima vticnico sama, odhodna (link_mesh.OdhodnaSosednja) v `ws`."""
    for nosilec in (povezava, getattr(povezava, "ws", None)):
        vticnica = getattr(nosilec, "vticnik", None)
        if vticnica is None:
            continue
        try:
            ime = getattr(vticnica, kateri)()[0]
        except Exception:
            continue
        if isinstance(ime, str):
            return _gostitelj_naslova(ime)
    return ""


def _nas_naslov_proti(povezava) -> str:
    """Nas naslov na poti do soseda (krajevni konec sosednje povezave). "" prek releja - tam je nas konec
    127.0.0.1 - in kadar ga ni mogoce prebrati."""
    nas = _konec_povezave(povezava, "getsockname")
    return "" if _samo_tukaj(nas) else nas


def _gostitelj_soseda(povezava) -> str:
    """Naslov racunalnika, na katerem tece sosednji Hub, kot ga vidimo mi: drugi konec povezave, sicer naslov, ki si
    ga je povezava zapomnila (IP dohodne ali wss://... odhodne). "" prek releja (drugi konec je 127.0.0.1)."""
    sosed = _konec_povezave(povezava, "getpeername") or _gostitelj_naslova(getattr(povezava, "naslov", ""))
    return "" if _samo_tukaj(sosed) else sosed


def _nas_naslov_za_odjemalca(povezava) -> Optional[str]:
    """Za seznam naprav, ki gre enemu odjemalcu: None, ce je odjemalec na TEM racunalniku (ali ga ne poznamo) -
    takemu naslovov ne spreminjamo. Sicer nas naslov na poti do njega; "" pomeni, da ga ni bilo mogoce prebrati."""
    if povezava is None or _samo_tukaj(getattr(povezava, "naslov", "")):
        return None
    return _nas_naslov_proti(povezava)


def naslov_za_povezavo(ip, hub_url) -> str:
    """Odjemalceva stran istega pravila: naslov naprave iz seznama Huba, kot velja pri odjemalcu.

    Hub programu na svojem racunalniku pripise 127.0.0.1. Ce nas Hub tece drugje (`hub_url` ne kaze na ta
    racunalnik), je naprava z zanko na NJEGOVEM racunalniku - starejsi Hubi zanko posljejo tudi odjemalcem od
    drugod. Kadar je Hub tukaj, je zanka res ta racunalnik in ostane."""
    ip = str(ip or "").strip()
    if not ip or not _samo_tukaj(ip):
        return ip
    gostitelj = _gostitelj_naslova(hub_url)
    return ip if _samo_tukaj(gostitelj) else gostitelj


#: Porok v zetonu, vabilu in prijavi: id naprave, ki je povabila ali odobrila (link_dostop.je_porok), ali ZASLON, ce je
#: uporabnik prepisal kodo z zaslona tega racunalnika; prazno = povabil je clan, ki ni porok. Samo naprava s porokom, ki
#: to se je, dobi podpis sredisca v krogu (in z njim poln dostop na napravah, ki temu racunalniku zaupajo).
ZASLON = "*"


def _velja_porok(porok: str) -> bool:
    """Klicati BREZ kljucavnice sredisca: link_dostop in krog imata svojo."""
    return porok == ZASLON or bool(porok) and link_dostop.je_porok(porok)


class Naprava:
    """Ena povezana naprava, kakor jo vidi Hub."""

    def __init__(self, id_naprave: str, ime: str, vloga: str, zmoznosti: List[str], naslov: str) -> None:
        self.id = id_naprave
        self.ime = ime
        self.vloga = vloga
        self.zmoznosti = zmoznosti
        self.naslov = naslov
        self.zadnjic = _zdaj()
        self.povezava: Optional[link_ws.Povezava] = None
        # Protocol v1
        self.protokol = ""
        self.platforma = ""
        self.vrsta = ""
        self.razlicica = ""
        self.prioriteta = 0
        self.aplikacije: dict = {}
        #: Id sosednjega Huba, pri katerem je naprava prijavljena (prazno = pri nas).
        self.sosed = ""
        #: Naprava je pri sosedu nasega soseda: pot gre prek enega vmesnega Huba (relay).
        self.posredno = False

    def json(self) -> dict:
        zapis = {
            "id": self.id,
            "name": self.ime,
            "role": self.vloga,
            "capabilities": list(self.zmoznosti),
            "ip": self.naslov,
            "port": None,
            "last_seen": self.zadnjic,
        }
        if self.protokol:
            zapis["protocol"] = self.protokol
        if self.platforma:
            zapis["platform"] = self.platforma
        if self.vrsta:
            zapis["kind"] = self.vrsta
        if self.razlicica:
            zapis["version"] = self.razlicica
        if self.prioriteta:
            zapis["priority"] = self.prioriteta
        # Seznam naprav dobi VSAKA naprava v Linku, zato gre iz kataloga naprej samo, ali ima naprava Safeer OS ali
        # Safeer brskalnik (po tem se odloca »Odpri na zaslonu«). Imena drugih programov da naprava sama - tistim,
        # ki jim jih je njen uporabnik odprl (apps.list).
        safeer = {k: v for k, v in self.aplikacije.items() if str(k).startswith("si.safeer.")} if self.aplikacije else {}
        if safeer:
            zapis["apps"] = safeer
        return zapis


class _Namestnik:
    """Povezava do naprave, ki je prijavljena pri sosednjem Hubu.

    Kar Hub poslje tej napravi, se ovije v `mesh.route` in gre sosedu; ta ga nespremenjenega preda
    svoji lokalni napravi. Tako vse obstojece usmerjanje (cilj, oddaja, klepet) dela brez sprememb.
    """

    def __init__(self, sosed_id: str, povezava, cilj: str, naslov: str = "", posredno: bool = False,
                 izvor_fn: Optional[Callable[[str, str], Optional[dict]]] = None) -> None:
        self.izvor_fn = izvor_fn          # podpis izvora (raziskave/2026-12-16-spec-mesh-izvor-podpis.md)
        self.sosed_id = sosed_id
        self.povezava = povezava
        self.cilj = cilj
        self.naslov = naslov
        self.posredno = posredno
        self.podatki: dict = {"sosed": sosed_id}

    def poslji(self, besedilo: str, izvor: Optional[dict] = None) -> bool:
        """`izvor`: podpis izvornega sredisca pri posredovanju (vmesni skok ga prenese nespremenjenega); brez njega
        sporocilo naprave pri nas podpisemo sami."""
        tovor = {"to": self.cilj, "msg": besedilo}
        if izvor is None and self.izvor_fn is not None:
            izvor = self.izvor_fn(self.cilj, besedilo)
        if izvor:
            tovor["izvor"] = izvor
        if self.posredno:
            tovor["relay"] = True       # sosed naj preda svojemu sosedu (en sam vmesni skok)
        ovoj = {"id": link_ws.nakljucni(8), "type": "mesh.route", "payload": tovor}
        izpis = json.dumps(ovoj, ensure_ascii=False)
        # Sporocilo se v `msg` ubeži drugic (vsak narekovaj in poševnica dobita znak vec): ~1,1 MB sync.data z veliko narekovaji
        # bi postal ~2,2 MB, sosed bi ga zavrnil, nasa vrsta pa zaprla skupno povezavo, tudi ko je prazna (CodeRabbit Linux).
        # Takega sporocila ne posljemo; povezava ostane, klicatelj dobi False.
        if len(izpis) > NAJVEC_MESH_SPOROCILO // 4 and len(izpis.encode("utf-8")) > NAJVEC_MESH_SPOROCILO:
            print("[SafeerHub] mesh.route: sporocilo presega okvir Huba, ni poslano", flush=True)
            return False
        return bool(self.povezava.poslji(izpis))

    def zapri(self, *_a, **_k) -> None:
        # Zapreti se da samo sosednjo povezavo, ne posamezne oddaljene naprave.
        return None



def _pomaga_pri_povezavi() -> bool:
    from core import link_mesh   # pozno: link_mesh uvaza ta modul
    return link_mesh.pomaga_pri_povezavi()


def _ziva(povezava, ura: Callable[[], float] = time.monotonic) -> bool:
    """Ali je z druge strani v zadnjih ZIVA_SOSEDNJA_S nekaj prislo. Povezava brez casa prejema (odhodna) velja za zivo."""
    zadnji = getattr(povezava, "zadnji_prejem", None)
    return not isinstance(zadnji, (int, float)) or ura() - zadnji <= ZIVA_SOSEDNJA_S


def _tiha(povezava, ura: Callable[[], float] = time.monotonic) -> bool:
    """Polodprta sosednja povezava: dlje kot TIHI_SOSED_S ni prislo nic (tudi ne pong na nas ping)."""
    zadnji = getattr(povezava, "zadnji_prejem", None)
    return isinstance(zadnji, (int, float)) and ura() - zadnji > TIHI_SOSED_S


def _pot_povezave(povezava) -> str:
    """'lan', 'neposredno' (neposredna pot od zunaj, core/link_neposredno) ali 'rele' (krajevni konec Global Linka)
    za sosednjo povezavo: po izmerjeni poti, sicer po naslovu in vratih zanke."""
    from core import link_pot
    pot = str(getattr(getattr(povezava, "meritev", None), "pot", "") or "")
    if pot in link_pot.RANG_POTI:
        return pot
    return link_pot.pot_vticnika(str(getattr(povezava, "naslov", "") or ""), getattr(povezava, "vticnik", None))


def _omeji_na_napravo(zapisi: dict, device_id: str, najvec: Optional[int] = None) -> None:
    """Pod zaklepom, pred novim zapisom naprave `device_id`: izpadejo njeni najstarejsi nad NAJVEC_NA_NAPRAVO (zapisi so
    v vrstnem redu nastanka, vrednost[0] je id naprave). Zapisov drugih naprav se ne dotakne - skupne meje ni."""
    najvec = NAJVEC_NA_NAPRAVO if najvec is None else najvec
    njeni = [k for k, v in zapisi.items() if v and v[0] == device_id]
    for k in njeni[:max(0, len(njeni) - najvec + 1)]:
        zapisi.pop(k, None)

def _qr_dokaz(skrivnost: str, odtis: str) -> str:
    """HMAC-SHA256(skrivnost iz QR, odtis potrdila) v hex - enako kot TV in Mobile."""
    import hashlib
    import hmac
    return hmac.new(skrivnost.encode("utf-8"), odtis.encode("utf-8"), hashlib.sha256).hexdigest()


# Podpis izvora sporocila v mesh (raziskave/2026-12-16-spec-mesh-izvor-podpis.md, v1, usklajeno z Androidom).
IZVOR_PREDPONA = "safeer-mesh-izvor-v1"
IZVOR_OKNO_S = 300.0
IZVOR_NONCE_S = 600.0
IZVOR_NONCE_NAJVEC = 4096          # na izvorno sredisce: poplava enega ne izrine nonce drugega
_NONCE = re.compile(r"[0-9a-f]{16}")


def podatki_izvora(hub: str, posiljatelj: str, cilj: str, ts: float, nonce: str, msg: str) -> bytes:
    """Kar podpise izvorno sredisce: vezano na sredisce, posiljatelja, cilj, cas, nonce in tocne bajte `msg`."""
    return ("%s\n%s\n%s\n%s\n%.3f\n%s\n%s" % (IZVOR_PREDPONA, hub, posiljatelj, cilj, ts, nonce,
                                             hashlib.sha256(msg.encode("utf-8")).hexdigest())).encode("utf-8")


# Sistemska sporocila posilja samo sredisce svojim napravam: ne od naprave in ne od soseda prek mesh.route.
SISTEMSKI_TIPI = frozenset(("cast.devices", "cast.devices.delta", "trust.update", "trust.proposal", "pair.code", "pair.invite.ok",
                            "pair.done", "cast.pong"))


def _brez_podvojenih(pari):
    """json object_pairs_hook: podvojen kljuc zavrne (prejemnik mora prebrati isto vrednost kot mi)."""
    d = {}
    for k, v in pari:
        if k in d:
            raise ValueError("podvojen kljuc")
        d[k] = v
    return d


class Hub:
    """Register naprav in usmerjanje sporocil. Brez omrezja - to je HubStreznik.

    Loceno zato, ker je prav tu vsa logika, ki mora biti pravilna: kdo sme noter, kam gre
    sporocilo in kaj dobi posiljatelj nazaj. Tako je preizkusljiva brez vticnikov in TLS.
    """

    def __init__(self, odtis: str = "", nas_id: str = "", ura: Callable[[], float] = _zdaj,
                 pot_zetonov: str = "", pot_varovalke: str = "", okno_s: float = 0.0) -> None:
        self.odtis = (odtis or "").lower()
        self.nas_id = nas_id
        self.ura = ura
        self._zaklep = threading.RLock()
        #: Preverba in vpis kljuca v krog (vpisi_v_krog) kot eno dejanje: dva hkratna vpisa istega id-ja ne prehitita preverbe.
        self._zaklep_vpisa = threading.Lock()
        self._naprave: Dict[str, Naprava] = {}
        #: Seznam naprav (core/link_spremembe.py): kar je bilo objavljeno vsaki skupini prejemnikov (odjemalci po naslovu
        #: na poti do njih, sosedje po istem), objave ena za drugo (spremembe morajo priti v vrstnem redu verzij) in
        #: zdruzevanje sprememb v oknu `okno_s` (HubStreznik: link_spremembe.OKNO_S; 0 = takoj, za preizkuse).
        self._pogledi: Dict[tuple, link_spremembe.Pogled] = {}
        self._zaklep_objave = threading.Lock()
        self._dusilec = link_spremembe.Dusilec(self._objavi_zdaj, okno_s)
        #: Bajti seznamov naprav, ki jih je to sredisce poslalo (odjemalcem in sosedom) - za meritve.
        self.poslano_seznamov = 0
        #: Safeer Chat za nepovezane naprave: cilj -> [(cas, surovo sporocilo)]
        self._klepet_cakajoci: Dict[str, list] = {}
        self._klepet_zaklep = threading.Lock()
        self._izzivi: Dict[str, tuple] = {}        # nonce -> (device_id, cas, vir)
        self._vstopnice: Dict[str, tuple] = {}     # vstopnica -> glej _nova_vstopnica
        self._prijave: Dict[str, dict] = {}        # pair_id -> seznanitev s kodo
        self._pridruzitve: Dict[str, dict] = {}    # qr_id -> pridruzitev s QR kodo
        self._pridruzeni: Dict[str, str] = {}      # porabljeni qr_id -> ime nove naprave
        self._qr_prijave: Dict[str, dict] = {}     # qr_id -> prijava s QR kodo na napravi
        #: Casi neuspelih vnosov kode naprave (»Vpiši kodo z druge naprave«): omejitev ugibanja 6 stevk.
        self._qr_koda_napake: list = []
        #: Koliko casa vpis kode caka, da jo naprava dokaze (naprava vprasa za stanje vsaki 1,5-2 s).
        self.cakanje_kode_s = 5.0
        #: "ip:vrata", kot ga naprava potrebuje v QR kodi (nastavi HubStreznik).
        self.naslov_za_qr = ""
        self._zetoni: Dict[str, tuple] = {}        # zeton -> (device_id, ime, cas)
        self._seje: Dict[str, tuple] = {}           # sejni zeton -> (device_id, potece, kljuc)
        #: Zetoni seznanitve prezivijo ponovni zagon (naprava, ki kljuca se ni vpisala, ne ostane zunaj).
        self._pot_zetonov = pot_zetonov
        self._oznaka_odjave = link_krog.oznaka_odjave()
        self._nalozi_zetone()
        #: Naslovi, s katerih je koda z vabila clana brez polnega dostopa spodletela (naslov -> (id naprave, cas)); glej zacni_seznanitev.
        self._rabi_poroka: Dict[str, Dict[str, float]] = {}
        #: Varovalka kode: skupna (ne po viru) omejitev ugibanja 6-mestne kode; stanje prezivi ponovni zagon.
        self._pot_varovalke = pot_varovalke
        self.varovalka = link_varovalka.VarovalkaKode(ura=ura, stanje=self._nalozi_varovalko(),
                                                      shrani=self._shrani_varovalko, ob_zapori=self._zapora_kode)
        #: Povezovanje s kodo se je zaprlo (dogodek varovalke): racunalnik pokaze obvestilo.
        self.ob_zapori_kode: Optional[Callable[[dict], None]] = None
        self.ob_spremembi: Optional[Callable[[], None]] = None
        #: Nova naprava caka na kodo: (ime naprave, koda) - racunalnik pokaze obvestilo.
        self.ob_kodi: Optional[Callable[[str, str], None]] = None
        #: Link Mesh: sosednji Hubi (id -> povezava), naprave vsakega soseda in zadnji poslani seznam.
        self._sosedje: Dict[str, object] = {}
        self._sosed_naprave: Dict[str, set] = {}
        #: Zadnji relay zemljevid vsakega soseda (naprave njegovih sosedov): id -> zapis.
        self._zadnji_relay: Dict[str, dict] = {}
        self._izvor_nonce: Dict[tuple, float] = {}       # (sredisce, nonce) -> cas prejema: zascita pred ponovitvijo
        #: Klice se, ko sosed pride ali odide (id, naslov ali ""): MeshPovezovalec si zapomni naslov
        #: in ob izgubi takoj poskusi znova.
        self.ob_sosedu: Optional[Callable[[str, str], None]] = None
        #: »Pomagaj drugim napravam v Linku pri povezavi« (link_mesh.pomaga_pri_povezavi): sosedom predstavimo naprave
        #: drugih sosedov (relay) in jim sporocila predamo naprej. Izklopljeno: ne eno ne drugo.
        self.pomaga: Callable[[], bool] = _pomaga_pri_povezavi
        #: Datoteke na poti od posiljatelja do cilja (PUT /cast/file -> share.file -> GET /cast/file/<id>).
        self.deljenje = link_hub_deljenje.Deljenje(ura=ura)
        #: Deljeni zasloni, ki tecejo prek tega sredisca (start -> tok okvirjev posiljatelja -> gledalec pri cilju).
        self.zasloni = link_hub_deljenje.Zasloni(ura=ura)
        self.zasloni.ob_koncu = self._zaslon_koncan
        #: Stevec kroga (link_krog.razlicica), ki ga je sredisce ze uveljavilo (glej uveljavi_krog).
        self._krog_videno = link_krog.razlicica()
        link_krog.nastavi_zaseden(self._ima_drug_zeton)

    def _ime_tega(self) -> str:
        """Ime te naprave iz kroga (za sporocilo ni_virov napravi, ki je nismo mogli sprejeti)."""
        try:
            c = link_krog.krog().clan_za_id(self.nas_id) if self.nas_id else None
            return str((c or {}).get("ime") or "")
        except Exception:
            return ""

    # ------------------------------------------------------------------ prijava s podpisom

    def izziv(self, device_id: str, vir: str = "") -> Optional[dict]:
        """Enkratni izziv za napravo, ki se hoce prijaviti s podpisom kljuca."""
        device_id = (device_id or "").strip()[:NAJVEC_IMENA]
        if not device_id:
            return None
        nonce = link_ws.nakljucni(18)
        with self._zaklep:
            self._pocisti_izzive()
            while len(self._izzivi) >= NAJVEC_IZZIVOV:
                # Najstarejsi izziv vira, ki jih ima najvec: poplava enega vira ne izrine tujih.
                najvec = collections.Counter(v[2] for v in self._izzivi.values()).most_common(1)[0][0]
                self._izzivi.pop(next(n for n, v in self._izzivi.items() if v[2] == najvec))
            self._izzivi[nonce] = (device_id, self.ura(), vir)
        return {"nonce": nonce, "fp": self.odtis, "hub_id": IDENTITETA_HUBA}

    def _pocisti_izzive(self) -> None:
        meja = self.ura() - IZZIV_VELJA_S
        for n in [n for n, v in self._izzivi.items() if v[1] < meja]:
            self._izzivi.pop(n, None)

    def odobritelj_s_podpisom(self, device_id: str, nonce: str, podpis: str, dejanje: str, qr_id: str) -> Optional[tuple]:
        """(device_id, porok) clana kroga, ki brez zetona potrdi QR prijavo; None = zavrni. Izziv je enkraten."""
        device_id = (device_id or "").strip()[:NAJVEC_IMENA]
        nonce = (nonce or "").strip()
        with self._zaklep:
            self._pocisti_izzive()
            vnos = self._izzivi.pop(nonce, None)
        # 6-mestna koda (brez qr_id) ostane samo z zetonom.
        if not vnos or not device_id or vnos[0] != device_id or "\n" in device_id or not qr_id or not qr_id.isprintable():
            return None
        try:
            krog = link_krog.krog()
            clan = None if krog.je_umaknjen(device_id) else krog.clan_za_id(device_id)
        except Exception:  # noqa: BLE001 - dvom ni »da«
            clan = None
        kljuc = str((clan or {}).get("kljuc") or "")
        podatki = link_krog.podatki_za_qr(self.odtis, nonce, device_id, dejanje, qr_id)
        if not kljuc or not link_krog.preveri_podpis(kljuc, podatki, podpis or ""):
            return None
        return str(clan.get("id") or device_id), self._jedro_poroka(kljuc)

    def vstopnica_s_podpisom(self, device_id: str, nonce: str, podpis: str,
                             ime: str = "", platforma: str = "") -> Optional[dict]:
        """Preveri podpis proti kljucu iz kroga zaupanja in izda enkratno vstopnico.

        Izziv je enkraten: porabimo ga, ne glede na izid. Sicer bi lahko kdo na istem izzivu
        poskusal podpise, dokler eden ne bi ustrezal.
        """
        device_id = (device_id or "").strip()[:NAJVEC_IMENA]
        with self._zaklep:
            self._pocisti_izzive()
            vnos = self._izzivi.pop((nonce or "").strip(), None)
        if not vnos or not device_id or vnos[0] != device_id:
            return None
        clan = None
        try:
            clan = link_krog.krog().clan_za_id(device_id)
        except Exception:
            clan = None
        if not clan or not clan.get("kljuc"):
            return None
        podatki = link_krog.podatki_za_podpis(self.odtis, nonce, device_id)
        if not link_krog.preveri_podpis(str(clan["kljuc"]), podatki, podpis or ""):
            return None
        kljuc = str(clan["kljuc"])          # kljuc, s katerim je naprava res podpisala
        odgovor = {"ticket": self._nova_vstopnica(device_id, podpis=True, kljuc=kljuc),
                   "session_token": self._nova_seja(device_id, kljuc),
                   "hub_id": IDENTITETA_HUBA, "fp": self.odtis,
                   "expires_in_seconds": int(VSTOPNICA_VELJA_S)}
        try:
            odgovor["ring"] = link_krog.krog().json()
        except Exception:
            pass
        return odgovor

    def _pocisti_vstopnice(self) -> None:
        self._po_odjavi()
        meja = self.ura() - VSTOPNICA_VELJA_S
        for v in [v for v, vnos in self._vstopnice.items() if vnos[1] < meja]:
            self._vstopnice.pop(v, None)

    def porabi_vstopnico(self, vstopnica: str) -> Optional[str]:
        """Id naprave, ki ji vstopnica pripada. Velja natanko enkrat."""
        return self.porabi_vstopnico_s_podpisom(vstopnica)[0]

    def porabi_vstopnico_s_podpisom(self, vstopnica: str) -> tuple:
        """(id naprave ali None, ali je bila vstopnica izdana s podpisom kljuca iz kroga)."""
        zapis = self.porabi_vstopnico_zapis(vstopnica)
        return (zapis[0], zapis[1]) if zapis else (None, False)

    def porabi_vstopnico_zapis(self, vstopnica: str) -> Optional[tuple]:
        """(id naprave, s podpisom, izdano, stars, kljuc) ali None. `izdano` je cas dokaza (podpis, zeton), `stars` naprava,
        ki je izdala zeton sorodnika, `kljuc` kljuc naprave ob dokazu: po njih sredisce povezavo zapre, ko je naprava pozneje
        umaknjena iz kroga ali je pod njenim id-jem drug kljuc."""
        with self._zaklep:
            self._pocisti_vstopnice()
            vnos = self._vstopnice.pop((vstopnica or "").strip(), None)
        if not vnos:
            return None
        return (vnos[0], bool(vnos[2]) if len(vnos) > 2 else False,
                float(vnos[3]) if len(vnos) > 3 else float(vnos[1]), str(vnos[4]) if len(vnos) > 4 else "",
                str(vnos[5]) if len(vnos) > 5 else "")

    def _nova_vstopnica(self, device_id: str, kljuc: str, podpis: bool = False, izdano: Optional[float] = None,
                        stars: str = "") -> str:
        vstopnica = link_ws.nakljucni(24)
        with self._zaklep:
            self._pocisti_vstopnice()
            _omeji_na_napravo(self._vstopnice, device_id)
            zdaj = self.ura()
            self._vstopnice[vstopnica] = (device_id, zdaj, podpis, zdaj if izdano is None else float(izdano), stars, kljuc)
        return vstopnica

    # ------------------------------------------------------------------ seznanitev s kodo

    def _nalozi_zetone(self) -> None:
        if not self._pot_zetonov:
            return
        try:
            with open(self._pot_zetonov, encoding="utf-8") as d:
                for z, v in (json.load(d) or {}).items():
                    # (id, ime, izdano) ali s cetrtim poljem: naprava, ki je izdala zeton sorodnika (sorodni_zeton).
                    # Peto polje: porok, sesto: DOKAZAN kljuc naprave (glej _isti_kljuc). Zapis starejse razlicice ju
                    # nima: velja brez poroka in brez kljuca (clan kroga se prijavi s podpisom).
                    # Star zapis sorodnika ne pove, s katerim kljucem je bil izdan: program zaprosi zanj znova.
                    if isinstance(v, list) and 3 <= len(v) <= 6 and not (len(v) < 6 and len(v) > 3 and v[3]):
                        self._zetoni[str(z)] = (str(v[0]), str(v[1]), float(v[2]), str(v[3] or "") if len(v) > 3 else "",
                                                v[4] if len(v) > 4 and isinstance(v[4], str) else "",
                                                v[5] if len(v) > 5 and isinstance(v[5], str) else "")
        except Exception:
            pass

    def _po_odjavi(self) -> None:
        """Klice se pod kljucavnico. Ta racunalnik je bil odjavljen (link_krog.pozabi_krog): dokazi prejsnjih naprav ne veljajo
        vec, sicer bi se z njimi vpisale v nov krog brez nove privolitve."""
        oznaka = link_krog.oznaka_odjave()
        if oznaka != self._oznaka_odjave:
            prej, self._oznaka_odjave = self._oznaka_odjave, oznaka
            for dokazi in (self._zetoni, self._seje, self._vstopnice, self._pridruzitve, self._prijave, self._qr_prijave):
                dokazi.clear()
            if prej == link_krog.NEZNANA_OZNAKA:
                self._nalozi_zetone()       # morda ni bilo odjave: odloci datoteka, ki jo odjava izbrise
            self._shrani_zetone()

    def _shrani_zetone(self) -> None:
        """Klice se pod kljucavnico. Datoteka je samo za uporabnika (0600)."""
        self._po_odjavi()
        if not self._pot_zetonov:
            return
        import os
        try:
            os.makedirs(os.path.dirname(self._pot_zetonov), exist_ok=True)
            from core import shramba_json
            with shramba_json.atomsko_odpri(self._pot_zetonov) as d:
                json.dump({z: list(v) for z, v in self._zetoni.items()}, d)
        except Exception:
            pass

    def _nalozi_varovalko(self) -> Optional[dict]:
        if not self._pot_varovalke:
            return None
        try:
            with open(self._pot_varovalke, encoding="utf-8") as d:
                stanje = json.load(d)
            return stanje if isinstance(stanje, dict) else None
        except Exception:
            return None

    def _shrani_varovalko(self, stanje: dict) -> None:
        """Datoteka je samo za uporabnika (0600), kot zetoni."""
        if not self._pot_varovalke:
            return
        import os
        os.makedirs(os.path.dirname(self._pot_varovalke), exist_ok=True)
        from core import shramba_json
        with shramba_json.atomsko_odpri(self._pot_varovalke) as d:
            json.dump(stanje, d)

    def _odprte_kode(self) -> set:
        """Klice se pod kljucavnico: kode vabil, ki jih je odprla naprava v Linku (»Poveži naprave«)."""
        self._pocisti_pridruzitve()
        return {v.get("pin") for v in self._pridruzitve.values() if v.get("pin")}

    def _zapora_kode(self, dogodek: dict) -> None:
        """Varovalka je zaprla povezovanje s kodo: cakajoce prijave brez vabila padejo, kode na zaslonih ugasnejo."""
        with self._zaklep:
            odprte = self._odprte_kode()
            for pair_id in [k for k, p in self._prijave.items() if p.get("pin") not in odprte]:
                self._koncaj_prijavo(pair_id)
        if self.ob_zapori_kode is not None:
            try:
                self.ob_zapori_kode(dogodek)
            except Exception:
                pass

    def _pocisti_prijave(self) -> None:
        self._po_odjavi()
        meja = self.ura() - PIN_VELJA_S
        for k in [k for k, p in self._prijave.items() if p["nastala"] < meja]:
            self._prijave.pop(k, None)
        # Kodo prijave vidijo porocne naprave, zacetnik /cast/pair/start pa ni znan (zahteva je brez zetona): po umiku
        # padejo vse prijave, zacete pred njim, sicer bi jo umaknjeni dokoncal s porokom zaslona ali drugega clana.
        for k in [k for k, p in self._prijave.items() if self._umik_od(p["nastala"])]:
            self._koncaj_prijavo(k)
        meja = self.ura() - ZETON_VELJA_S
        potekli = [z for z, v in self._zetoni.items() if float(v[2]) < meja]
        for z in potekli:
            self._zetoni.pop(z, None)
        if potekli:
            self._shrani_zetone()

    def _nov_zeton(self, device_id: str, ime: str, izdano: Optional[float] = None, stars: str = "",
                   porok: str = "", kljuc: str = "") -> str:
        """Doda trajni zeton seznanitve z enotno omejitvijo in varnim zapisom. Zeton sorodnika (`stars`) dobi cas
        izdaje zetona, iz katerega je nastal - velja do takrat kot on, ne novih 24 ur.
        `kljuc`: DOKAZAN kljuc naprave; nova seznanitev ga nima (dobi ga ob vpisu, _vezi_na_kljuc). Iz kroga ga ne beremo:
        clan bi med preverbo id-ja in izdajo tja vpisal tujega."""
        self._pocisti_prijave()
        _omeji_na_napravo(self._zetoni, device_id)
        zeton = "saf_pc_" + link_ws.nakljucni(24)
        self._zetoni[zeton] = (device_id, ime, self.ura() if izdano is None else float(izdano), stars, porok, kljuc)
        self._shrani_zetone()
        return zeton

    @staticmethod
    def _kljuc_naprave(device_id: str) -> str:
        """Kljuc, ki je ta hip v krogu pod tem id-jem, ali "" (ni v krogu, kroga ni mogoce prebrati)."""
        try:
            return str((link_krog.krog().clan_za_id(device_id) or {}).get("kljuc") or "")
        except Exception:  # noqa: BLE001
            return ""

    def _ima_drug_zeton(self, device_id: str, kljuc: str) -> bool:
        """Ali ima `device_id` nas veljaven zeton, ki ni vezan na `kljuc` (link_krog.nastavi_zaseden)."""
        with self._zaklep:
            self._pocisti_prijave()
            return any(v[0] == device_id and (v[5] if len(v) > 5 else "") != kljuc for v in self._zetoni.values())

    @staticmethod
    def _isti_kljuc(device_id: str, kljuc: str) -> Optional[bool]:
        """Ali je pod id-jem naprave se kljuc, ki je veljal ob dokazu (zeton, seja, vstopnica, povezava). Kljuc pod svojim
        starim id-jem lahko v krogu zamenja vsak clan (Krog.zdruzi): dostop se racuna iz kljuca, zato bi dokaz od prej
        sicer postal dokaz naprave, katere javni kljuc je vpisal. None: kroga ni mogoce prebrati."""
        try:
            zdaj = str((link_krog.krog().clan_za_id(device_id) or {}).get("kljuc") or "")
            if not zdaj or link_hub_deljenje.varno_enako(zdaj, kljuc):
                return True
            # Dokaz je starejsi od vpisa v krog: id iz kljuca je na kljuc vezan sam, star id pa ne.
            return not kljuc and link_krog.je_id_iz_kljuca(device_id) \
                and link_krog.id_iz_kljuca(zdaj) == device_id[:link_krog.DOLZINA_ID_IZ_KLJUCA]
        except Exception:  # noqa: BLE001
            return None

    def _vezi_na_kljuc(self, zeton: str, device_id: str, kljuc: str, prej: str) -> None:
        """Naprava z zetonom vpisuje kljuc: dokazi izpred vpisa (zeton s kljucem `prej`, njeni sorodniki brez kljuca,
        vstopnica, povezava) veljajo odslej zanj."""
        with self._zaklep:
            novi = {z: (*v[:3], v[3] if len(v) > 3 else "", v[4] if len(v) > 4 else "", kljuc)
                    for z, v in self._zetoni.items() if z == zeton or len(v) > 5 and v[3] == device_id and not v[5]}
            if any(self._zetoni[z] != v for z, v in novi.items()):
                self._zetoni.update(novi)
                self._shrani_zetone()
            for z, v in list(self._vstopnice.items()):
                if v[0] == device_id and v[5] in ("", prej):
                    self._vstopnice[z] = (*v[:5], kljuc)
            n = self._naprave.get(device_id)
            podatki = getattr(n.povezava, "podatki", None) if n is not None and not n.sosed else None
            if isinstance(podatki, dict) and podatki.get("kljuc") in ("", prej):
                podatki["kljuc"] = kljuc

    @staticmethod
    def _umik_od(od: float) -> bool:
        """Ali je ta racunalnik po casu `od` izvedel za kak umik iz kroga. Samo zabelezen `videno` (nasa ura): cas umika
        postavi tuja ura in umik z datumom v prihodnosti bi sicer zapiral vsako seznanitev.

        Po napravah (jedro kljuca): kdor je se clan, umika le svoja odvecna imena (naprave ne odstrani), to pa sme brez
        dostopa vedno znova, zato ne steje. Kdor ni vec clan, je odstranjen: steje zadnji umik."""
        try:
            k = link_krog.krog()
            clani = {link_krog.id_iz_kljuca(c["kljuc"]) for j, c in list(k.clani.items()) if k.clan(j)}
            for umiki in (k.umiki, k.umiki_prej):
                for i, u in list(umiki.items()):
                    c = k.clani.get(i)
                    jedro = link_krog.id_iz_kljuca(c["kljuc"]) if c else \
                        i[:link_krog.DOLZINA_ID_IZ_KLJUCA] if link_krog.je_id_iz_kljuca(i) else i
                    if jedro not in clani and float(u.get("videno") or 0.0) >= od:
                        return True
            return False
        except Exception:  # noqa: BLE001 - neberljiv krog ni izmerjen umik (kot _umik)
            return False

    def _nova_seja(self, device_id: str, kljuc: str) -> str:
        with self._zaklep:
            self._po_odjavi()
            zdaj = self.ura()
            for z in [z for z, v in self._seje.items() if v[1] < zdaj]:
                self._seje.pop(z, None)
            _omeji_na_napravo(self._seje, device_id)
            zeton = "saf_seja_" + link_ws.nakljucni(24)
            self._seje[zeton] = (device_id, zdaj + SEJA_VELJA_S, kljuc)
            return zeton

    def _objavi_kodo(self, tip: str, tovor: dict) -> None:
        """Kodo pokazejo naprave, ki smejo porociti novo (link_dostop.je_porok), ne nova naprava. Drug clan bi z njo sam
        dokoncal svojo prijavo in dobil podpis sredisca brez uporabnika."""
        besedilo = json.dumps({"id": str(int(self.ura() * 1000)), "type": tip, "payload": tovor}, ensure_ascii=False)
        for n in self.povezane():
            # Id naprave pri sosedu pove sosed sam: zadosca samo, ce je porok tudi on in je naprava neposredno pri njem.
            if n.povezava is not None and self._porok_povezave(n.povezava) \
                    and (not n.sosed or not n.posredno and link_dostop.je_porok(n.id)):
                try:
                    n.povezava.poslji(besedilo)
                except Exception:
                    pass

    @staticmethod
    def _id_ze_v_krogu(device_id: str) -> bool:
        """Ali id ze pripada napravi v krogu: clan s tem id-jem ali - za id iz kljuca (n-<16 hex>-...) - clan s kljucem
        tega jedra. Seznanitev s kodo ali QR takemu id-ju zetona ne da: id si naprava izbere sama, krog in
        link_dostop.jedro pa bi jo obravnavala kot to napravo (tudi kot ta racunalnik, npr. n-<racunalnik>-x), ne da bi
        dokazala njen kljuc (pregled 19. 10. 2026). Clan se prijavi s podpisom svojega kljuca (/cast/auth/challenge),
        umaknjena naprava pa se sme seznaniti znova. Kroga, ki ga ni mogoce prebrati, stejemo kot zasedenega."""
        try:
            return link_krog.krog().clan_za_id(device_id) is not None
        except Exception:  # noqa: BLE001
            return True

    def zacni_seznanitev(self, device_id: str, ime: str, naslov: str = "") -> Optional[dict]:
        """Nova naprava se zeli pridruziti. Kode ne vrnemo njej - pokazejo jo naprave v Linku.

        None = prevec cakajocih prijav; {"napaka": "seznanitev_zaprta"} = varovalka je povezovanje s kodo zaprla."""
        device_id = (device_id or "").strip()[:NAJVEC_IMENA]
        ime = (ime or "").strip()[:NAJVEC_IMENA] or device_id
        if not device_id:
            return None
        if self._id_ze_v_krogu(device_id):
            return {"napaka": "id_zaseden"}
        import secrets
        with self._zaklep:
            self._pocisti_prijave()
            for k in [k for k, p in self._prijave.items() if p["device_id"] == device_id]:
                self._prijave.pop(k, None)
            if len(self._prijave) >= NAJVEC_CAKAJOCIH:
                return None
            pair_id = link_ws.nakljucni(8)
            # Ce je katera naprava v Linku ravno odprla »Poveži naprave«, ze kaze 6-mestno kodo: nova
            # naprava se seznani prav z njo (enako kot sredisce na televizorju), uporabnik jo samo prepise.
            self._pocisti_pridruzitve()
            # Vabilo poroka ima prednost: poznejse vabilo drugega clana mu kode ne zamenja. Naprava, ki ji koda drugega
            # clana ne zadosca (brez dokaza kljuca), dobi v novem poskusu kodo z zaslona tega racunalnika.
            kdaj = self._rabi_poroka.get(naslov, {}).get(device_id)
            samo_porok = kdaj is not None and self.ura() - kdaj < PIN_VELJA_S * 2
            odprta = sorted((k for k, v in self._pridruzitve.items() if v.get("pin") and (v["porok"] or not samo_porok)),
                            key=lambda k: bool(self._pridruzitve[k]["porok"]))
            vabilo = self._pridruzitve[odprta[-1]] if odprta else None
            if not self.varovalka.zacetek(naslov, bool(odprta)):
                return {"napaka": "seznanitev_zaprta"}
            if vabilo:
                vabilo.setdefault("objavljeno", self.ura())
            koda = vabilo["pin"] if vabilo else str(100000 + secrets.randbelow(900000))
            # Koda z vabila umre z vabilom (_vabilo_odprto), ne ob koncu te prijave.
            rok = int(max(1, PIN_VELJA_S - (self.ura() - vabilo["nastala"]))) if vabilo else int(PIN_VELJA_S)
            self._prijave[pair_id] = {"device_id": device_id, "ime": ime, "pin": koda, "naslov": naslov,
                                      "nastala": self.ura(), "krogov": 0, "poskusov": 0, "spake": None,
                                      "porok": vabilo["porok"] if vabilo else ZASLON,
                                      "vabilo": odprta[-1] if odprta else ""}
        self._objavi_kodo("pair.code", {"pair_id": pair_id, "name": ime, "code": koda,
                                        "expires_in_seconds": rok})
        # Koda se pokaze na DRUGIH napravah, nikoli na tisti, ki jo mora vpisati. Racunalnik, ki gosti ta Hub in se
        # prijavlja sam, je kode ne sme pokazati (lastnik, 11. 10. 2026: na racunalniku je pisala ista koda, kot jo je
        # bilo treba vpisati vanj).
        lastna = bool(self.nas_id) and (device_id == self.nas_id or device_id.startswith(self.nas_id + "-"))
        if self.ob_kodi is not None and not lastna:
            try:
                self.ob_kodi(ime, koda)
            except Exception:
                pass
        return {"pair_id": pair_id, "nacin": NACIN_SPAKE2, "hub_id": IDENTITETA_HUBA, "fp": self.odtis,
                "expires_in_seconds": rok}

    def _koncaj_prijavo(self, pair_id: str) -> None:
        """Klice se pod kljucavnico; kodo skrijejo vse naprave."""
        if self._prijave.pop(pair_id, None) is not None:
            threading.Thread(target=self._objavi_kodo, args=("pair.done", {"pair_id": pair_id}), daemon=True).start()

    def preklici_seznanitev(self, pair_id: str, device_id: str) -> bool:
        with self._zaklep:
            p = self._prijave.get(pair_id)
            if not p or p["device_id"] != device_id:
                return False
            self._koncaj_prijavo(pair_id)
        return True

    def zavrni_seznanitev(self, pair_id: str) -> bool:
        """Uporabnik je na napravi v Linku pritisnil Zavrni."""
        with self._zaklep:
            if pair_id not in self._prijave:
                return False
            self._koncaj_prijavo(pair_id)
        return True

    def _zabelezi_rabi_poroka(self, naslov: str, device_id: str) -> None:
        """Klice se pod kljucavnico. En zapis na naslov z najvec 4 napravami (NAT, rele): kdor se namenoma ponavlja, drugih
        naslovov ne izrine."""
        naprave = self._rabi_poroka.pop(naslov, {})
        naprave.pop(device_id, None)
        while len(naprave) >= 4:
            naprave.pop(next(iter(naprave)))
        while len(self._rabi_poroka) >= NAJVEC_CAKAJOCIH:
            self._rabi_poroka.pop(next(iter(self._rabi_poroka)))
        naprave[device_id] = self.ura()
        self._rabi_poroka[naslov] = naprave

    def _pozabi_rabi_poroka(self, naslov: str, device_id: str) -> None:
        """Klice se pod kljucavnico: naprava se je uspesno seznanila."""
        naprave = self._rabi_poroka.get(naslov, {})
        naprave.pop(device_id, None)
        if not naprave:
            self._rabi_poroka.pop(naslov, None)

    def _vabilo_odprto(self, pair_id: str, p: dict) -> bool:
        """Klice se pod kljucavnico. Koda vabila velja, dokler je vabilo odprto: porabljeno, preklicano ali poteklo konca
        tudi prijave, ki so se s to kodo ze zacele (prej je ista koda sprejela vec naprav)."""
        self._pocisti_pridruzitve()
        if not p["vabilo"] or p["vabilo"] in self._pridruzitve:
            return True
        self._koncaj_prijavo(pair_id)
        return False

    def spake_korak1(self, pair_id: str, device_id: str, pb: bytes) -> tuple:
        """(pa, ca, napaka). Kot HubUsmerjevalnik.spakeKorak1: sol je pair_id, AAD odtis potrdila."""
        from core.spake2 import Spake2
        with self._zaklep:
            self._pocisti_prijave()
            p = self._prijave.get(pair_id)
            if not p or p["device_id"] != device_id:
                return None, None, "prijava_ne_obstaja"
            if not self._vabilo_odprto(pair_id, p):
                return None, None, "prijava_ne_obstaja"
            p["krogov"] += 1
            if p["krogov"] > NAJVEC_POSKUSOV:
                self._koncaj_prijavo(pair_id)
                return None, None, "prevec_poskusov"
            # En krog naprave pove, ali je njena koda prava: to JE poskus kode in steje v skupno mejo.
            if not self.varovalka.poskus(str(p.get("naslov") or ""), p["pin"] in self._odprte_kode()):
                self._koncaj_prijavo(pair_id)
                return None, None, "seznanitev_zaprta"
            try:
                s = Spake2.streznik(p["pin"], IDENTITETA_HUBA, device_id, self.odtis.encode("utf-8"),
                                    pair_id.encode("utf-8"))
                _, ca = s.zakljuci(pb)
            except Exception:
                p["spake"] = None
                return None, None, "neveljavna_tocka"
            p["spake"] = s
            return s.sporocilo(), ca, None

    def _porok_ali_dokaz(self, zbirka: dict, kljuc_zbirke: str, dokazan: bool) -> bool:
        """Naprava brez veljavnega poroka mora dokazati kljuc, iz katerega je njen id: sicer bi si clan vnaprej vzel id
        naprave, ki jo uporabnik doda sele pozneje. Klicati BREZ kljucavnice (glej _velja_porok)."""
        with self._zaklep:
            porok = str((zbirka.get(kljuc_zbirke) or {}).get("porok") or "")
        return dokazan or _velja_porok(porok)

    def spake_korak2(self, pair_id: str, device_id: str, cb: bytes, kljuc: str = "", dokaz: str = "") -> tuple:
        """(zeton, napaka). Ujemanje potrditve pomeni isto kodo in isto potrdilo TLS."""
        sme = self._porok_ali_dokaz(self._prijave, pair_id, link_krog.dokazan_kljuc(self.odtis, pair_id, device_id, kljuc, dokaz))
        with self._zaklep:
            self._pocisti_prijave()
            p = self._prijave.get(pair_id)
            if not p or p["device_id"] != device_id:
                return None, "prijava_ne_obstaja"
            if not self._vabilo_odprto(pair_id, p):
                return None, "prijava_ne_obstaja"
            s, p["spake"] = p["spake"], None
            if s is None:
                return None, "manjka_korak"
            if not s.preveri(cb):
                p["poskusov"] += 1
                if p["poskusov"] >= NAJVEC_POSKUSOV:
                    self._koncaj_prijavo(pair_id)
                    return None, "prevec_poskusov"
                return None, "napacna_koda"
            if self._id_ze_v_krogu(device_id):      # med zacetkom in koncem seznanitve je id lahko dobil clan
                self._koncaj_prijavo(pair_id)
                return None, "id_zaseden"
            if not sme:
                self._zabelezi_rabi_poroka(str(p.get("naslov") or ""), device_id)
                self._koncaj_prijavo(pair_id)
                return None, "rabi_poroka"
            zeton = self._nov_zeton(device_id, p["ime"], porok=p["porok"])
            self.varovalka.uspeh(str(p.get("naslov") or ""))
            self._pozabi_rabi_poroka(str(p.get("naslov") or ""), device_id)
            # Koda z vabila je enkratna: po uspesni seznanitvi ne velja vec.
            for k in [k for k, v in self._pridruzitve.items() if v.get("pin") == p["pin"]]:
                self._pridruzitve.pop(k, None)
            self._koncaj_prijavo(pair_id)
            return zeton, None

    # ------------------------------------------------------------------ pridruzitev s QR kodo

    def ustvari_pridruzitev(self, porok: str = "", vabi: tuple = ("", "", "", 0.0)) -> tuple:
        """(qr_id, skrivnost). `porok`: jedro naprave, ki vabi in sme porociti (glej porok_zetona). `vabi`: (id, stars, kljuc, izdano dokaza) clana, ki vabi (z umikom po
        `izdano` se vabilo zapre), prazno = zaslon sredisca. Hub hrani samo SHA-256 skrivnosti - iz njega je ne more izdati."""
        import hashlib
        with self._zaklep:
            self._pocisti_pridruzitve()
            while len(self._pridruzitve) >= NAJVEC_CAKAJOCIH:
                # Najstarejse; vabila clanov, ki niso poroki, pred porokovimi (sicer bi jih izrinili).
                self._pridruzitve.pop(min(self._pridruzitve, key=lambda k: bool(self._pridruzitve[k]["porok"])), None)
            qr_id = secrets.token_hex(12)   # hex: Safeer na Androidu sprejme samo [0-9a-f]{8,64} (QrPrijavaActivity)
            skrivnost = link_ws.nakljucni(16)
            self._pridruzitve[qr_id] = {"odtis": hashlib.sha256(skrivnost.encode()).hexdigest(),
                                        "nastala": self.ura(), "poskusov": 0, "porok": porok, "vabi": vabi,
                                        "pin": str(100000 + secrets.randbelow(900000))}
        return qr_id, skrivnost

    def ima_odprto_kodo(self) -> bool:
        with self._zaklep:
            self._pocisti_pridruzitve()
            return any(v.get("pin") for v in self._pridruzitve.values())

    def pin_pridruzitve(self, qr_id: str) -> str:
        """6-mestna koda vabila (pokaze jo naprava, ki vabi; nova naprava jo vtipka)."""
        with self._zaklep:
            p = self._pridruzitve.get((qr_id or "").strip())
            return str(p.get("pin") or "") if p else ""

    def _pocisti_pridruzitve(self) -> None:
        self._po_odjavi()
        meja = self.ura() - PIN_VELJA_S
        # Vabilo umre tudi z umikom clana, ki vabi: sicer bi odstranjeni z njim vpisal novo napravo. Tu, ker gre
        # vsaka raba vabila (QR, koda, ze zacet SPAKE2) skozi to pospravljanje. Samo izmerjen umik (True). Meja je cas
        # dokaza vabitelja, ne nastanka vabila: umik med preverbo zetona in izdajo sicer vabila ne bi nikoli zaprl.
        # `objavljeno`: kodo so videli porocni (pair.code), zato pade z vsakim poznejsim umikom.
        for k in [k for k, p in self._pridruzitve.items()
                  if p["nastala"] < meja or self._umik(p["vabi"][0], p["vabi"][1], p["vabi"][3], p["vabi"][2]) is True
                  or "objavljeno" in p and self._umik_od(p["objavljeno"])]:
            self._pridruzitve.pop(k, None)

    def preklici_pridruzitev(self, qr_id: str) -> bool:
        with self._zaklep:
            return self._pridruzitve.pop((qr_id or "").strip(), None) is not None

    def pridruzi(self, qr_id: str, skrivnost: str, device_id: str, ime: str, kljuc: str = "", dokaz: str = "",
                 naslov: str = "") -> tuple:
        """Naprava s skrivnostjo iz QR: (zeton, napaka). Skrivnost velja enkrat, ugibanje je omejeno."""
        import hashlib
        import hmac
        device_id = (device_id or "").strip()[:NAJVEC_IMENA]
        if not device_id:
            return None, "manjka_device_id"
        qr_id = (qr_id or "").strip()
        sme = self._porok_ali_dokaz(self._pridruzitve, qr_id,
                                    link_krog.dokazan_kljuc(self.odtis, qr_id, device_id, kljuc, dokaz))
        with self._zaklep:
            self._pocisti_pridruzitve()
            p = self._pridruzitve.get(qr_id)
            if not p:
                return None, "qr_ne_obstaja"
            if not hmac.compare_digest(hashlib.sha256((skrivnost or "").encode()).hexdigest(), p["odtis"]):
                p["poskusov"] += 1
                if p["poskusov"] >= NAJVEC_POSKUSOV:
                    self._pridruzitve.pop(qr_id, None)
                    return None, "prevec_poskusov"
                return None, "qr_ne_obstaja"
            if self._id_ze_v_krogu(device_id):
                return None, "id_zaseden"
            if not sme:
                self._zabelezi_rabi_poroka(naslov, device_id)
                return None, "rabi_poroka"
            self._pridruzitve.pop(qr_id, None)
            self._pozabi_rabi_poroka(naslov, device_id)
            pravo_ime = (ime or device_id).strip()[:NAJVEC_IMENA]
            zeton = self._nov_zeton(device_id, pravo_ime, porok=p["porok"])
            while len(self._pridruzeni) >= NAJVEC_CAKAJOCIH:
                self._pridruzeni.pop(next(iter(self._pridruzeni)), None)
            self._pridruzeni[qr_id] = pravo_ime
        return zeton, None

    # ------------------------------------------------------------------ prijava s QR kodo (naprava pokaže QR)
    def zacni_qr(self, device_id: str, ime: str, platform: str, secret_sha256: str, poll_secret: str,
                 pake_pb: str = "", kljuc: str = "", dokaz: str = "") -> tuple:
        import re
        from core import spake2
        if not re.match(r"^[0-9a-f]{64}$", (secret_sha256 or "").lower()) or len(poll_secret or "") < 16:
            return None, "neveljavno"
        if self._id_ze_v_krogu(device_id):
            return None, "id_zaseden"
        # Neobvezno: prvo sporocilo SPAKE2 za 6-mestno kodo, ki jo naprava pokaze poleg QR (glej _qr_po_kodi).
        pb = None
        if pake_pb:
            try:
                pb = bytes.fromhex(pake_pb[:200])
                spake2.dekodiraj(pb)
            except ValueError:
                return None, "neveljavno"
        dokazan = link_krog.dokazan_kljuc(self.odtis, secret_sha256.lower(), device_id, kljuc, dokaz)
        with self._zaklep:
            self._pocisti_qr()
            for k in [k for k, p in self._qr_prijave.items() if p["device_id"] == device_id]:
                self._qr_prijave.pop(k, None)
            if len(self._qr_prijave) >= NAJVEC_CAKAJOCIH:
                return None, "prevec_prijav"
            qr_id = secrets.token_hex(12)   # hex: Safeer na Androidu sprejme samo [0-9a-f]{8,64} (QrPrijavaActivity)
            self._qr_prijave[qr_id] = {
                "device_id": device_id,
                "name": (ime or device_id).strip()[:NAJVEC_IMENA],
                "platform": (platform or "windows").strip()[:16],
                "secret_sha256": secret_sha256.lower(),
                "dokazan": dokazan,
                "pb": pb,
                "spake": None,
                "ca": b"",
                "cakanje": None,
                "dokazal": False,
                "qr_dokaz": "",
                "poll_secret": poll_secret,
                "nastala": self.ura(),
                "token": None,
                "approved": False,
                "poskusov": 0
            }
        return qr_id, None

    def _qr_po_kodi(self, koda: str) -> tuple:
        """Clan Linka je vpisal 6-mestno kodo naprave, ki se prijavlja. Koda ne gre po omrezju, niti zgoscena
        (iz zgostitve 6 stevk se izracuna): vsaka cakajoca prijava s kodo dobi izziv SPAKE2 (pa, ca; vezan na odtis
        nasega potrdila), ki ga prevzame z /cast/pair/qr/status. Prava je tista, ki v `cakanje_kode_s` vrne veljaven
        cB. Kot TV (HubUsmerjevalnik.qrPoKodi). Neuspeli vpisi so omejeni na NAJVEC_KODA_NAPAK na minuto.
        Vrne (qr_id, prijava, napaka). Klice se BREZ kljucavnice: sicer naprava med cakanjem ne bi mogla odgovoriti."""
        from core.spake2 import Spake2
        koda = (koda or "").strip()
        cakanje = threading.Event()
        with self._zaklep:
            self._pocisti_qr()
            # En vpis naenkrat: drugi bi prepisal izziv prvemu in obsel mejo ugibanja.
            if any(p["cakanje"] for p in self._qr_prijave.values()):
                return "", None, "prevec_poskusov"
            if not re.fullmatch(r"[0-9]{6}", koda):
                return "", None, "qr_ne_obstaja"
            zdaj = self.ura()
            self._qr_koda_napake = [c for c in self._qr_koda_napake if c > zdaj - 60]
            if len(self._qr_koda_napake) >= NAJVEC_KODA_NAPAK:
                return "", None, "prevec_poskusov"
            izzvane = [(k, p) for k, p in self._qr_prijave.items() if p["pb"] and not p["token"]]
            if not izzvane:
                self._qr_koda_napake.append(zdaj)
                return "", None, "qr_ne_obstaja"
            for _k, p in izzvane:     # rezervacija: do konca tega vpisa drugega ni
                p.update(spake=None, ca=b"", cakanje=cakanje, dokazal=False)
        najdena = None
        try:
            # PBKDF2 in tocke P-256 brez kljucavnice, da sredisce med tem ne stoji.
            for _k, p in izzvane:
                s = Spake2.streznik(koda, IDENTITETA_HUBA, p["device_id"], self.odtis.encode("utf-8"),
                                    p["device_id"].encode("utf-8"))
                try:
                    ca = s.zakljuci(p["pb"])[1]
                except ValueError:
                    # pB = w*N za ravno to kodo (sonda): izziv mora biti videti kot vsak drug, sicer izda kodo.
                    ca = secrets.token_bytes(32)
                with self._zaklep:
                    p.update(spake=s, ca=ca)
            cakanje.wait(self.cakanje_kode_s)
        finally:
            with self._zaklep:
                for k, p in izzvane:
                    if p["dokazal"] and self._qr_prijave.get(k) is p:
                        najdena = (k, p)
                    p.update(spake=None, ca=b"", cakanje=None, dokazal=False)
                if najdena is None:
                    self._qr_koda_napake.append(self.ura())
        if najdena is None:
            return "", None, "qr_ne_obstaja"
        return najdena[0], najdena[1], None

    def qr_izziv(self, qr_id: str, device_id: str, poll_secret: str, cb: str) -> Optional[tuple]:
        """Naprava s kodo: `cb` (hex, ce ga poslje) potrdi tekoci izziv; sicer vrne (pa, ca), dokler izziv caka."""
        with self._zaklep:
            p = self._qr_prijave.get((qr_id or "").strip())
            if not p or p["device_id"] != device_id or not link_hub_deljenje.varno_enako(p["poll_secret"], poll_secret):
                return None
            s = p["spake"]
            if s is None:
                return None
            if cb:
                p["spake"] = None       # en cB na izziv
                try:
                    p["dokazal"] = s.preveri(bytes.fromhex(cb))
                except ValueError:
                    pass
                if p["dokazal"]:
                    p["cakanje"].set()
                return None
            return s.sporocilo(), p["ca"]

    def _qr_po_skrivnosti(self, qr_id: str, skrivnost: str) -> tuple:
        """(qr_id, prijava, napaka) za skrivnost iz QR. Klice se pod kljucavnico."""
        import hashlib
        import hmac
        qr_id = (qr_id or "").strip()
        p = self._qr_prijave.get(qr_id)
        if not p:
            return qr_id, None, "qr_ne_obstaja"
        if not hmac.compare_digest(hashlib.sha256((skrivnost or "").encode("utf-8")).hexdigest(), p["secret_sha256"]):
            p["poskusov"] += 1
            if p["poskusov"] >= NAJVEC_POSKUSOV:
                self._qr_prijave.pop(qr_id, None)
                return qr_id, None, "prevec_poskusov"
            return qr_id, None, "qr_ne_obstaja"
        return qr_id, p, None

    def qr_podatki(self, qr_id: str, skrivnost: str) -> tuple:
        # Brez qr_id je skrivnost 6-mestna koda.
        po_kodi = None if (qr_id or "").strip() else self._qr_po_kodi(skrivnost)
        with self._zaklep:
            self._pocisti_qr()
            qr_id, p, napaka = po_kodi or self._qr_po_skrivnosti(qr_id, skrivnost)
            # Med iskanjem po kodi brez kljucavnice je prijava lahko potekla ali bila preklicana.
            if not p or self._qr_prijave.get(qr_id) is not p:
                return None, napaka or "qr_ne_obstaja"
            return {"device_id": p["device_id"], "name": p["name"], "platform": p["platform"]}, None

    def odobri_qr(self, qr_id: str, skrivnost: str, odobril_device_id: str, porok: str = "",
                  samo_porok: bool = False) -> tuple:
        po_kodi = None if (qr_id or "").strip() else self._qr_po_kodi(skrivnost)
        with self._zaklep:
            self._pocisti_qr()
            qr_id, p, napaka = po_kodi or self._qr_po_skrivnosti(qr_id, skrivnost)
            if not p or self._qr_prijave.get(qr_id) is not p:
                return None, napaka or "qr_ne_obstaja"
            if p["device_id"] == odobril_device_id:
                return None, "ista_naprava"
            # Pot s kodo ima dokaz ze v SPAKE2; po poti QR ga damo iz skrivnosti, ki jo zdaj prvic vidimo (hranimo
            # le njen SHA-256, zato ga lazno sredisce ne more narediti).
            if po_kodi is None and not p["qr_dokaz"]:
                p["qr_dokaz"] = _qr_dokaz(skrivnost, self.odtis)
            if not p["token"] and self._id_ze_v_krogu(p["device_id"]):
                self._qr_prijave.pop(qr_id, None)
                return None, "id_zaseden"
            if not p["token"] and not porok and (samo_porok or not p["dokazan"]):
                return None, "rabi_poroka"      # prijava ostane: odobri jo lahko porok (glej _porok_ali_dokaz)
            if not p["token"]:
                zeton = self._nov_zeton(p["device_id"], p["name"], porok=porok)
                p["token"] = zeton
                p["approved"] = True
                p["odobril"] = odobril_device_id
            return {"device_id": p["device_id"], "name": p["name"], "platform": p["platform"]}, None

    def prevzemi_qr(self, qr_id: str, device_id: str, poll_secret: str) -> tuple:
        return self.prevzemi_qr_z_dokazom(qr_id, device_id, poll_secret)[:2]

    def prevzemi_qr_z_dokazom(self, qr_id: str, device_id: str, poll_secret: str) -> tuple:
        with self._zaklep:
            self._pocisti_qr()
            qr_id = (qr_id or "").strip()
            p = self._qr_prijave.get(qr_id)
            # Bajti, ne nizi: compare_digest(str, str) z ne-ASCII skrivnostjo vrze TypeError (pregled 19. 10. 2026).
            if not p or p["device_id"] != device_id or not link_hub_deljenje.varno_enako(p["poll_secret"], poll_secret):
                return "qr_ne_obstaja", None, ""
            if not p["token"]:
                return "caka", None, ""
            zeton = p["token"]
            self._qr_prijave.pop(qr_id, None)
            return "odobreno", zeton, p["qr_dokaz"]   # pod isto kljucavnico kot zeton

    def preklici_qr(self, qr_id: str, device_id: str, poll_secret: str) -> bool:
        with self._zaklep:
            qr_id = (qr_id or "").strip()
            p = self._qr_prijave.get(qr_id)
            if not p or p["device_id"] != device_id or not link_hub_deljenje.varno_enako(p["poll_secret"], poll_secret):
                return False
            self._qr_prijave.pop(qr_id, None)
            return True

    def _pocisti_qr(self) -> None:
        self._po_odjavi()
        meja = self.ura() - PIN_VELJA_S
        for k in [k for k, p in self._qr_prijave.items() if p["nastala"] < meja]:
            self._qr_prijave.pop(k, None)

    def zeton_lastne_naprave(self, device_id: str, ime: str = "") -> Optional[str]:
        """Zeton za napravo, ki to sredisce gosti v ISTEM procesu (Safeer OS za Windows in njegovo sredisce).

        Ni pot HTTP: kdor lahko poklice to metodo, ze tece v nasem procesu. Seznanitev s kodo (SPAKE2) med dvema
        koncema istega procesa zato ne varuje nicesar, traja pa (izmerjeno 5. 10. 2026 na testnem Windows)
        2,6-4,8 s ob vsakem zagonu. Prejsnje zetone iste naprave zamenja: zagon za zagonom bi jih sicer kopicil v
        shrambi (do NAJVEC_NA_NAPRAVO).
        """
        device_id = (device_id or "").strip()[:NAJVEC_IMENA]
        if not device_id:
            return None
        with self._zaklep:
            for z in [z for z, vnos in self._zetoni.items() if vnos[0] == device_id]:
                self._zetoni.pop(z, None)
            return self._nov_zeton(device_id, (ime or device_id).strip()[:NAJVEC_IMENA], porok=ZASLON,
                                   kljuc=self._kljuc_naprave(device_id))

    @staticmethod
    def _umik(device_id: str, stars: str, izdano, kljuc: str = "") -> Optional[bool]:
        """Ali je bila naprava (ali naprava `stars`, ki je izdala njen zeton sorodnika) umaknjena iz kroga ob izdaji
        dokaza (zetona, podpisa) ali pozneje. `kljuc`: star id ne pove, cigav je, umik pa velja za ves kljuc. Zeton nove seznanitve PO umiku velja: naprava se sme vrniti v krog.
        None: kroga ni bilo mogoce prebrati - zahteva se zavrne, zetoni in povezave pa ostanejo (napaka branja ne sme
        izbrisati seznanitve vseh naprav).

        Cas izdaje je po uri sredisca, zato ga primerjamo s casom, ko je ta proces umik videl (po isti uri,
        link_krog.Krog.umaknjen_videno), ne s casom na uri naprave, ki je umikala (pregled 19. 10. 2026)."""
        try:
            izdano = float(izdano or 0.0)
        except (TypeError, ValueError):
            izdano = 0.0
        try:
            k = link_krog.krog()
            for i in (device_id, stars, link_krog.id_iz_kljuca(kljuc) if kljuc else ""):
                if not i:
                    continue
                # Tudi umik, po katerem je bila naprava ze vrnjena: vrnitev starih zetonov ne obudi.
                for ob in (k.umaknjen_videno(i), k.pretekli_umik(i)):
                    if isinstance(ob, (int, float)) and not isinstance(ob, bool) and ob >= izdano:
                        return True
        except Exception:  # noqa: BLE001
            return None
        return False

    @classmethod
    def _preklican(cls, device_id: str, stars: str, izdano, kljuc: str = "") -> bool:
        """Za odlocitev o zahtevi: umik ali neznano stanje kroga (varna stran)."""
        return cls._umik(device_id, stars, izdano, kljuc) is not False

    def _zapis_zetona(self, zeton: str, vpis: bool = False) -> Optional[tuple]:
        """(device_id, ime, izdano, stars, potece, kljuc) za veljaven zeton seznanitve, sorodnika ali sejo; sicer None.
        Velja, dokler je pod id-jem isti kljuc (_isti_kljuc); `vpis`: to presodi klicatelj (vpisi_v_krog).

        Zeton naprave, ki je bila po njegovi izdaji umaknjena iz kroga, ne velja vec in gre iz shrambe. Prej je veljal se
        do ZETON_VELJA_S (24 h): vstopnica, ponoven vpis kljuca (umik razveljavljen), novi sorodniki, vabila in
        odobritve novih naprav (pregled 19. 10. 2026)."""
        zeton = (zeton or "").strip()
        if not zeton:
            return None
        with self._zaklep:
            self._pocisti_prijave()
            for z, vnos in self._zetoni.items():
                if not link_hub_deljenje.varno_enako(z, zeton):
                    continue
                izdano, stars = float(vnos[2]), (vnos[3] if len(vnos) > 3 else "")
                kljuc = vnos[5] if len(vnos) > 5 else ""
                umik = self._umik(vnos[0], stars, izdano, kljuc)
                if umik is not False:
                    if umik:                    # samo res umaknjen gre iz shrambe, ne ob napaki branja kroga
                        self._zetoni.pop(z, None)
                        self._shrani_zetone()
                    return None
                if not vpis and not self._isti_kljuc(vnos[0], kljuc):
                    return None
                return vnos[0], vnos[1], izdano, stars, izdano + ZETON_VELJA_S, kljuc
            zdaj = self.ura()
            for z in [z for z, v in self._seje.items() if v[1] < zdaj]:
                self._seje.pop(z, None)
            for z, (device_id, potece, kljuc) in self._seje.items():
                if link_hub_deljenje.varno_enako(z, zeton):
                    try:
                        clan = link_krog.krog().clan_za_id(device_id)
                    except Exception:
                        clan = None
                    if clan and self._isti_kljuc(device_id, kljuc) and self._umik(device_id, "", potece - SEJA_VELJA_S, kljuc) is False:
                        return device_id, str(clan.get("ime") or device_id), potece - SEJA_VELJA_S, "", potece, kljuc
        return None

    def naprava_zetona(self, zeton: str) -> Optional[tuple]:
        """(device_id, ime) za zeton iz seznanitve ali sejo, ali None (glej _zapis_zetona)."""
        zapis = self._zapis_zetona(zeton)
        return (zapis[0], zapis[1]) if zapis else None

    def _porok_naprave(self, zeton: str) -> str:
        """Porok naprave z zetonom, ki ga je _zapis_zetona ze sprejel. Porok je jedro DOKAZANEGA kljuca, ne id (kljuc pod id-jem
        lahko clan zamenja med preverbama). Seja je dokaz kljuca: porok sam sebi je samo porok.
        Klicati BREZ kljucavnice sredisca (glej _velja_porok)."""
        zeton = (zeton or "").strip()
        with self._zaklep:
            vnos = self._zetoni.get(zeton)
            seja = self._seje.get(zeton)
        if vnos is not None:
            return str(vnos[4]) if len(vnos) > 4 else ""
        return self._jedro_poroka(seja[2]) if seja is not None else ""

    def porok_zetona(self, zeton: str) -> str:
        """Jedro imetnika zetona, ce sme povabiti ali odobriti napravo s podpisom sredisca, sicer prazno."""
        zapis = self._zapis_zetona(zeton)
        return self._jedro_poroka(zapis[5]) if zapis and _velja_porok(self._porok_naprave(zeton)) else ""

    @staticmethod
    def _jedro_poroka(kljuc: str) -> str:
        """Jedro naprave s tem dokazanim kljucem, ce je porok (link_dostop.je_porok), sicer prazno."""
        try:
            jedro = link_krog.id_iz_kljuca(kljuc) if kljuc else ""
        except Exception:  # noqa: BLE001
            return ""
        return jedro if jedro and link_dostop.je_porok(jedro) else ""

    @classmethod
    def _porok_povezave(cls, povezava) -> str:
        """Isto za povezavo WebSocket; pri napravi soseda odloca povezava soseda (_Namestnik.povezava)."""
        podatki = getattr(getattr(povezava, "povezava", povezava), "podatki", None)
        return cls._jedro_poroka(str(podatki.get("kljuc") or "")) if isinstance(podatki, dict) else ""

    def sorodni_zeton(self, zeton: str, device_id: str, ime: str) -> tuple:
        """Zeton za drugi Safeerjev program iste fizicne naprave (npr. Browser -> Control).

        Ena raven in brez podaljsanja: zeton sorodnika potece z zetonom ali sejo, iz katere je nastal, in sam ne izda
        novega sorodnika. Podeduje tudi kljuc, s katerim se je izkazala naprava `lastnik` (_isti_kljuc): sicer bi pod id-jem
        brez svojega vnosa veljal za napravo, na katero kaze id, ne za tisto, ki je zanj prosila. Prej je veriga tablica-1, tablica-1-2 ... dajala nove 24-urne zetone brez konca, tudi
        umaknjeni napravi (pregled 19. 10. 2026)."""
        zapis = self._zapis_zetona(zeton)
        device_id = (device_id or "").strip()[:NAJVEC_IMENA]
        if zapis is None:
            return None, "naprava_ni_seznanjena"
        if not device_id:
            return None, "manjka_device_id"
        lastnik, _ime, _izdano, stars, potece, kljuc = zapis
        if stars or device_id == lastnik or not device_id.startswith(lastnik + "-"):
            return None, "ni_sorodnik"
        porok = self._porok_naprave(zeton)
        if not self._sme_sorodnika(lastnik, device_id):
            return None, "ni_sorodnik"
        with self._zaklep:
            # Najvec NAJVEC_NA_NAPRAVO sorodnikov ene naprave (najstarejsi izpade): poplava id-jev ne napolni shrambe.
            njegovi = [z for z, v in self._zetoni.items() if len(v) > 3 and v[3] == lastnik]
            for z in njegovi[:max(0, len(njegovi) - NAJVEC_NA_NAPRAVO + 1)]:
                self._zetoni.pop(z, None)
            return self._nov_zeton(device_id, (ime or device_id).strip()[:NAJVEC_IMENA],
                                   izdano=potece - ZETON_VELJA_S, stars=lastnik, porok=porok, kljuc=kljuc), None

    def _sme_sorodnika(self, lastnik: str, device_id: str) -> bool:
        """Sorodnik ne sme dobiti identitete druge naprave (pregled 19. 10. 2026): naprava `n` je zahtevala
        `n-<jedro tega racunalnika>-os` (predpona `n-` drzi) in link_dostop.jedro jo je imel za ta racunalnik.

        Id iz kljuca (n-<16 hex>...) dobi samo lastnik, ki je sam id iz kljuca s tem jedrom. Kljuc v krogu ne zadosca:
        naprava `n` bi vpisala JAVNI kljuc druge naprave in dobila njen id. Drug id, ki je v krogu clan z drugim kljucem kot lastnik, ni sorodnik."""
        jedro_dolzina = link_krog.DOLZINA_ID_IZ_KLJUCA
        if link_krog.je_id_iz_kljuca(device_id):
            return link_krog.je_id_iz_kljuca(lastnik) and lastnik[:jedro_dolzina] == device_id[:jedro_dolzina]
        try:
            k = link_krog.krog()
            clan = k.clan(device_id)
            if clan is None:
                return True
            kljuc_lastnika = str((k.clan_za_id(lastnik) or {}).get("kljuc") or "")
        except Exception:  # noqa: BLE001 - ob neznanem stanju kroga ne
            return False
        return bool(kljuc_lastnika) and link_hub_deljenje.varno_enako(str(clan.get("kljuc") or ""), kljuc_lastnika)

    def stanje_pridruzitve(self, qr_id: str) -> dict:
        with self._zaklep:
            self._pocisti_pridruzitve()
            ime = self._pridruzeni.get((qr_id or "").strip(), "")
            return {"pending": (qr_id or "").strip() in self._pridruzitve,
                    "joined": bool(ime), "name": ime}

    def odidi(self, zeton: str, umiki: object = None) -> Optional[List[str]]:
        """Naprava sama zapusti Link; odstranijo se tudi njeni aliasi z istim javnim kljucem. `umiki`: njeni podpisani umiki
        (Krog.umiki_odhoda); brez njih umik podpise to sredisce, drugje pa velja samo, ce je tam porok."""
        lastnik = self.naprava_zetona(zeton)
        if lastnik is None:
            return None
        device_id = lastnik[0]
        krog = link_krog.krog()
        clan = krog.clan_za_id(device_id)
        kljuc = str((clan or {}).get("kljuc") or "")
        idji = {device_id}
        if kljuc:
            for i, c in (krog.json().get("clani") or {}).items():
                if c.get("kljuc") == kljuc and i != self.nas_id:
                    idji.add(i)
        povezave = []
        with self._zaklep:
            # Tudi zetoni sorodnikov, ki jih je izdala ta naprava (stars v idji).
            for z in [z for z, v in self._zetoni.items() if v[0] in idji or (len(v) > 3 and v[3] in idji)]:
                self._zetoni.pop(z, None)
            for z in [z for z, v in self._seje.items() if v[0] in idji]:
                self._seje.pop(z, None)
            for k in [k for k, p in self._pridruzitve.items()
                      if p["vabi"][0] in idji or p["vabi"][1] in idji or (kljuc and p["vabi"][2] == kljuc)]:
                self._pridruzitve.pop(k, None)
            self._shrani_zetone()
            for i in idji:
                n = self._naprave.get(i)
                if n is not None and n.povezava is not None:
                    povezave.append(n.povezava)
                    n.povezava = None
        if isinstance(umiki, dict):
            # Cesar krog ne sprejme (podpis, cas dalec v prihodnosti), spodaj podpise sredisce.
            krog.zdruzi({"umiki": {i: u for i, u in umiki.items() if i in idji and i != self.nas_id}})
        ostali = set()
        for i in idji:
            if i == self.nas_id:
                continue
            # Krog.umakni sam poskrbi, da je umik novejsi od vpisa (potrjen vpis) ali vpis spusti pod umik (nepotrjen). Umik
            # dobi vsak id naprave, tudi ce ga je ze zajel umik sorodnega.
            if not krog.umakni(i, self.nas_id or device_id, self.ura(), odjava=True) and krog.clan(i) is not None:
                ostali.add(i)                     # se vedno clan: ne javimo kot odsel
        if ostali:
            logging.getLogger("safeer.link").warning("Odhod: %d naprav ostaja v krogu (umik zavrnjen).", len(ostali))
        for p in povezave:
            try:
                p.zapri(1000, "naprava je zapustila Safeer Link")
            except Exception:
                pass
        self._po_spremembi_kroga()      # trust.update lokalnim, mesh.trust sosednjim srediscem
        if device_id in ostali or (ostali and krog.clan(device_id) is None):   # drugo: krog jo pozna pod starejsim id-jem
            # Naprava z zetonom ostaja v krogu: odhod zavrnjen (kot Android). Zetoni, seje in povezave so ze odvzeti,
            # zato se mora naprava seznaniti znova (enako kot doslej pri popolnoma zavrnjenem umiku).
            return []
        return sorted(idji - ostali)

    def vstopnica_z_zetonom(self, zeton: str) -> Optional[dict]:
        n = self._zapis_zetona(zeton)
        if n is None:
            return None
        return {"ticket": self._nova_vstopnica(n[0], izdano=n[2], stars=n[3], kljuc=n[5]), "hub_id": IDENTITETA_HUBA, "fp": self.odtis}

    def vpisi_v_krog(self, zeton: str, kljuc: str, ime: str, platforma: str, dokaz: str = "",
                     dokaz_id: str = "") -> tuple:
        """(odgovor, napaka). Naprava z zetonom vpise svoj javni kljuc; krog dobijo vse naprave.

        Id izbere naprava sama ob seznanitvi, zato vpis ne sme zamenjati kljuca clana, ki pod tem id-jem ze je (prej je
        nova naprava pod id-jem televizorja prevzela njegovo mesto v krogu), id iz kljuca (n-<16 hex>) pa sme dobiti samo
        kljuc, iz katerega je izpeljan - po njem ga prepoznajo clan_za_id in link_dostop.jedro (pregled 19. 10. 2026).

        Vnos podpisemo samo POROCENI napravi. Clan z istim kljucem dobi krog brez novega vpisa. `dokaz`: podpis s tem
        kljucem, vezan na zeton (`dokaz_id`: id v podpisu, ce ga drug program iste naprave podpise s svojim); brez njega (starejsi odjemalec) vpise nov kljuc samo porocena naprava."""
        zeton = (zeton or "").strip()
        n = self._zapis_zetona(zeton, vpis=True)
        if n is None:
            return None, "naprava_ni_seznanjena"
        device_id, ime_prijave, stars = n[0], n[1], n[3]
        ime = ((ime or "").strip() or ime_prijave)[:NAJVEC_IMENA]
        kljuc = (kljuc or "").strip()
        try:
            # Samo obicajni zapis: isti kljuc v drugem zapisu base64 bi obsel primerjave nizov.
            if not kljuc or base64.b64encode(base64.b64decode(kljuc, validate=True)).decode("ascii") != kljuc:
                return None, "neveljaven_kljuc"
        except ValueError:
            return None, "neveljaven_kljuc"
        if link_krog.je_id_iz_kljuca(device_id):
            try:
                ujema = link_krog.id_iz_kljuca(kljuc) == device_id[:link_krog.DOLZINA_ID_IZ_KLJUCA]
            except Exception:  # noqa: BLE001 - kljuc, ki ni base64
                ujema = False
            if not ujema:
                return None, "neveljaven_kljuc"
        dokazan = link_krog.preveri_podpis(kljuc, link_krog.podatki_dokaza(self.odtis, zeton, dokaz_id or device_id), dokaz)
        k = link_krog.krog()
        with self._zaklep_vpisa:
            # Stanje kroga PRED preverbo zetona: umik do tu zavrne zeton, poznejsega pa zapis na koncu (pod zaklepom kroga).
            obstojeci = str((k.clan(device_id) or {}).get("kljuc") or "")
            umiki = k.znani_umiki(device_id, kljuc)
            po_umiku = k.vpis_po_umiku(device_id, kljuc)
            osnova = k.clan_za_id(link_krog.id_iz_kljuca(kljuc))
            n = self._zapis_zetona(zeton, vpis=True)       # znova: hkraten vpis z istim zetonom ga je lahko ze vezal na kljuc
            if n is None:
                return None, "naprava_ni_seznanjena"
            porocena = _velja_porok(self._porok_naprave(zeton))      # znova: porok je medtem lahko izgubil dostop
            if obstojeci and not link_hub_deljenje.varno_enako(obstojeci, kljuc):
                return None, "id_zaseden"
            if not self._isti_kljuc(device_id, n[5]) and (n[5] or not dokazan):
                # Zeton je bil izdan za drug kljuc, ali pa je kljuc pod ta id vpisal nekdo drug.
                return None, "kljuc_ni_dokazan"
            jedro = link_krog.id_iz_kljuca(kljuc)
            if self._preklican(jedro, "", n[2]):
                return None, "umaknjen"         # zeton za star id, izdan pred umikom kljuca, ki ga vpisuje
            isti_kljuc = bool(stars) and n[5] == kljuc      # podedovan dokazan kljuc, ne tisti, ki je zdaj v krogu
            if stars and not isti_kljuc and not link_krog.je_id_iz_kljuca(device_id):
                porocena = False                # sorodnik je druga aplikacija ISTE naprave: drugega kljuca ne porocuje
            if not dokazan and not isti_kljuc and k.clan_za_id(device_id) is None and (
                    not porocena or not link_krog.je_id_iz_kljuca(device_id)
                    and (k.clan_za_id(jedro) is not None or link_dostop.je_ta_naprava(jedro))):
                # Javni kljuc ni dokaz: pod izmisljenim id-jem bi veljala za napravo, katere kljuc je vpisala - tudi za
                # tako, ki jo uporabnik doda sele pozneje.
                return None, "kljuc_ni_dokazan"
            clan = str((k.clan_za_id(device_id) or {}).get("kljuc") or "") == kljuc
            if not porocena and not clan and (k.je_umaknjen(device_id) or k.je_umaknjen(jedro)):
                return None, "umaknjen"         # umaknjeno napravo vrne samo porok
            # Pred vpisom v krog: ta zapre povezave z drugim kljucem.
            self._vezi_na_kljuc(zeton, device_id, kljuc, n[5])
            if not porocena and clan:
                return {"device_id": device_id, "ring": k.json()}, None
            if obstojeci:
                # Clana ni mogoce znova seznaniti (_id_ze_v_krogu), zato to ni nova seznanitev: spremeni se le ime. Tudi milisekunda
                # vec bi lahko razveljavila odstranitev, za katero tu ne vemo; casa nepotrjenega vnosa, ki ga je lahko
                # izbrala naprava sama, pa ne podpisemo.
                if not k.posodobi_ime(device_id, kljuc, ime):
                    return None, "id_zaseden" if k.je_clan(device_id) else "umaknjen"      # umik je prisel med tem vpisom
            else:
                # Zeton je iz seznanitve PO umiku (sicer ga _zapis_zetona ne bi sprejel): vnos mora biti novejsi od umika,
                # tudi ce ga je postavila ura, ki prehiteva - sicer bi umik veljal naprej in naprava ne bi bila v krogu.
                nas, dodano = self.nas_id or IDENTITETA_HUBA, max(time.time(), po_umiku or 0.0)
                if osnova is not None and (stars or osnova["dodano"] >= n[2]):
                    # Se en id clana ni nova seznanitev: cas ostane, podpis dobi samo, ce smo napravo dodali mi. Sicer bi
                    # preglasil odstranitev, za katero tu se ne vemo.
                    dodano, porocena = osnova["dodano"], porocena and osnova["dodal"] == nas
                if not k.dodaj(device_id, kljuc, ime, (platforma or "")[:16], nas if porocena else "", dodano=dodano,
                               pogoj=lambda: k.znani_umiki(device_id, kljuc) == umiki):
                    if k.znani_umiki(device_id, kljuc) != umiki or k.je_umaknjen(device_id):
                        return None, "umaknjen"         # umik je prisel med tem vpisom
                    vpisan = str((k.clan(device_id) or {}).get("kljuc") or "")
                    if not vpisan or not link_hub_deljenje.varno_enako(vpisan, kljuc):
                        return None, "neveljaven_kljuc"
        krog = k.json()
        besedilo = json.dumps({"type": "trust.update", "payload": krog}, ensure_ascii=False)
        for c in self.povezane():
            if c.povezava is not None:
                try:
                    c.povezava.poslji(besedilo)
                except Exception:
                    pass
        return {"device_id": device_id, "ring": krog}, None

    # ------------------------------------------------------------------ register

    def povezane(self) -> List[Naprava]:
        with self._zaklep:
            return [n for n in self._naprave.values() if n.povezava is not None]

    def stevilo(self) -> int:
        return len(self.povezane())

    def najdi(self, device_id: str) -> Optional[Naprava]:
        with self._zaklep:
            return self._naprave.get(device_id)

    def id_povezave(self, povezava) -> Optional[str]:
        with self._zaklep:
            for i, n in self._naprave.items():
                if n.povezava is povezava:
                    return i
        return None

    def ima_povezavo_z(self, naslov: str) -> bool:
        """Ali ima naprava ali sosednje sredisce s tega naslova pri nas odprto povezavo (prijava z vstopnico je uspela).
        Tak vir je za obrambo zaupan, dokler je povezan."""
        if not naslov:
            return False
        with self._zaklep:
            if any(n.povezava is not None and not n.sosed and n.naslov == naslov for n in self._naprave.values()):
                return True
            return bool(self._sosed_na_naslovu(naslov))

    def _sosed_na_naslovu(self, naslov: str) -> str:
        """Klice se pod kljucavnico: id sosednjega sredisca (Link Mesh), ki je povezano s tega naslova, ali ''."""
        for sosed_id, p in self._sosedje.items():
            n = str(getattr(p, "naslov", "") or "")
            if n == naslov:
                return sosed_id
            if "://" in n:        # odhodna sosednja povezava nosi naslov sredisca (wss://ip:vrata/cast/ws)
                try:
                    if urlparse(n).hostname == naslov:
                        return sosed_id
                except Exception:
                    pass
        return ""

    def ime_po_naslovu(self, naslov: str) -> str:
        """Ime naprave ali sosednjega sredisca, ki ga sredisce pozna s tega naslova, ali ''. Za obvestilo obrambe."""
        if not naslov:
            return ""
        with self._zaklep:
            znane = [n for n in self._naprave.values() if n.naslov == naslov and not n.sosed]
            sosed = "" if znane else self._sosed_na_naslovu(naslov)
        if znane:
            n = max(znane, key=lambda x: x.zadnjic)
            return self.ime_v_krogu(n.id) or n.ime or ""
        # Sosednje sredisce ni v registru naprav: ime ima krog zaupanja.
        return (self.ime_v_krogu(sosed) or "") if sosed else ""

    def _podpisi_izvor(self, podatki: bytes) -> str:
        return link_krog.podpisi(podatki)

    def _izvor_za(self, cilj: str, msg: str) -> Optional[dict]:
        """Podpis izvora za sporocilo naprave, ki je prijavljena pri nas (`sender` je postavilo to sredisce)."""
        try:
            posiljatelj = str((json.loads(msg) or {}).get("sender") or "")
        except (ValueError, TypeError, AttributeError):
            return None
        if not posiljatelj or not self.nas_id or "\n" in posiljatelj + cilj + self.nas_id:
            return None
        ts, nonce = round(time.time(), 3), secrets.token_hex(8)
        try:
            podpis = self._podpisi_izvor(podatki_izvora(self.nas_id, posiljatelj, cilj, ts, nonce, msg))
        except Exception:  # noqa: BLE001 - kljuc/openssl/cryptography: vsaka napaka pomeni nepodpisano
            return None                           # brez kljuca: nepodpisano (sosed sprejme samo nase neposredne naprave)
        return {"hub": self.nas_id, "ts": ts, "nonce": nonce, "podpis": podpis} if podpis else None

    def _izvor_velja(self, izvor, posiljatelj: str, cilj: str, msg: str, porabi: bool = True) -> bool:
        """Podpis izvora velja (kljuc sredisca iz kroga), cas je v oknu in nonce se ni bil viden. Klici ga sele
        po vseh ostalih preverbah: veljaven podpis porabi nonce. `porabi=False` (vmesni skok, izvor = sosed sam):
        brez stetja - gost promet soseda bi napolnil kvoto; ponovitev ustavi koncno sredisce (enako Android)."""
        if not isinstance(izvor, dict) or not posiljatelj or "\n" in posiljatelj + cilj:
            return False
        hub, nonce, podpis = str(izvor.get("hub") or ""), str(izvor.get("nonce") or ""), str(izvor.get("podpis") or "")
        try:
            ts = float(izvor.get("ts"))
        except (TypeError, ValueError):
            return False
        if not hub or "\n" in hub or not podpis or not _NONCE.fullmatch(nonce) or not math.isfinite(ts):
            return False
        zdaj = time.time()
        if abs(ts - zdaj) > IZVOR_OKNO_S:
            return False
        try:
            clan = link_krog.krog().clan_za_id(hub)
            kljuc = str(clan.get("kljuc") or "") if isinstance(clan, dict) else ""
        except Exception:  # noqa: BLE001 - nedosegljiv krog pomeni zavrnitev, ne izjeme v obdelavi soseda
            kljuc = ""
        if not kljuc or not link_krog.preveri_podpis(kljuc, podatki_izvora(hub, posiljatelj, cilj, ts, nonce, msg), podpis):
            return False
        if not porabi:
            return True
        with self._zaklep:
            for k in [k for k, t in self._izvor_nonce.items() if zdaj - t > IZVOR_NONCE_S]:
                del self._izvor_nonce[k]
            if (hub, nonce) in self._izvor_nonce:
                return False                      # ponovitev
            if sum(1 for h, _n in self._izvor_nonce if h == hub) >= IZVOR_NONCE_NAJVEC:
                return False                      # kvota sredisca polna: zavrni novo (izrinjenje bi dovolilo ponovitev)
            self._izvor_nonce[(hub, nonce)] = zdaj
        return True

    @staticmethod
    def naprava_iz_kljuca(device_id: str) -> Optional[str]:
        """Fizicna naprava za id: id iz kljuca (n-<16 hex>) njenega clana v krogu (HubUsmerjevalnik.napravaIzKljuca).

        Brskalnik in Safeer Control na istem racunalniku imata isti kljuc, torej isto napravo; vmesnik ju
        zdruzi. Naprava brez kljuca v krogu je nima.
        """
        try:
            clan = link_krog.krog().clan_za_id(device_id)
            return link_krog.id_iz_kljuca(str(clan["kljuc"])) if clan and clan.get("kljuc") else None
        except Exception:
            return None

    @staticmethod
    def ime_v_krogu(device_id: str) -> Optional[str]:
        """Ime naprave iz kroga zaupanja (skupno vsem hubom), ali None."""
        try:
            k = link_krog.krog()
            clan = k.clan(device_id) or k.clan_za_id(device_id)
            ime = str((clan or {}).get("ime") or "")
            return ime if ime and ime != device_id else None
        except Exception:
            return None

    def _seznam(self, nas: Optional[str]) -> List[dict]:
        """Seznam naprav za odjemalce, za katere je `nas` nas naslov na poti do njih (None: odjemalec s TEGA racunalnika).

        Program, ki je s Hubom povezan z ISTEGA racunalnika, ima pri nas 127.0.0.1 in dobi polje `here`. Odjemalcu z
        istega racunalnika naslov ostane (po njem prepozna programe svoje naprave). Odjemalec od DRUGOD bi se z njim
        povezal sam nase, zato dobi nas naslov na poti do njega - krajevni konec njegove povezave."""
        naprave = []
        for n in self.povezane():
            zapis = n.json()
            if not n.sosed and n.naslov and _samo_tukaj(n.naslov):
                zapis["here"] = True
                if nas is not None:
                    zapis["ip"] = nas
            naprava = self.naprava_iz_kljuca(n.id)
            if naprava:
                zapis["device"] = naprava
                # Ime naprave s kljucem zivi v krogu (dal ga je uporabnik na katerem koli hubu).
                ime = self.ime_v_krogu(n.id)
                if ime:
                    zapis["own_name"] = n.ime
                    zapis["name"] = ime
            naprave.append(zapis)
        return naprave

    def seznam_json(self, za: Optional[object] = None) -> str:
        """Cel seznam naprav za enega odjemalca (`za` = njegova povezava; brez nje surov seznam), v vrstnem redu, kot ga
        imajo odjemalci: kar je ze objavljeno, na svojem mestu, nove naprave na koncu (link_spremembe.razlika)."""
        nas = _nas_naslov_za_odjemalca(za)
        naprave = self._seznam(nas)
        pogled = self._pogledi.get(("c", nas))
        if pogled is not None:
            mesto = {i: k for k, i in enumerate(pogled.deli["devices"])}
            naprave.sort(key=lambda z: mesto.get(z["id"], len(mesto)))
        return json.dumps({"type": "cast.devices", "devices": naprave}, ensure_ascii=False)

    def objavi_naprave(self) -> None:
        """Seznam naprav se je (morda) spremenil: objava odjemalcem in sosedom - takoj ali ob koncu okna zdruzevanja."""
        self._dusilec.sprozi()

    def ustavi_objave(self) -> None:
        """Sredisce se ustavlja: cakajoca objava ne gre vec nikamor."""
        self._dusilec.ustavi()

    def _objavi_zdaj(self) -> None:
        """Ena objava (core/link_spremembe.py): vsaka skupina prejemnikov dobi svoj seznam, kdor zna, samo spremembe.

        Skupine so iste kot pri celem seznamu (odjemalci z istega racunalnika surov seznam, odjemalci od drugod svojega,
        sosedje po nasem naslovu na poti do njih), zato sprememba nikoli ne nosi naprave, ki je cel seznam ne bi."""
        with self._zaklep_objave:
            pogledi: Dict[tuple, link_spremembe.Pogled] = {}
            poslano = 0
            skupine: Dict[tuple, list] = {}
            for n in self.povezane():
                p = n.povezava
                if p is not None and not n.sosed:
                    skupine.setdefault(("c", _nas_naslov_za_odjemalca(p)), []).append(p)
            for kljuc, povezave in skupine.items():
                pogled = self._pogledi.get(kljuc) or link_spremembe.Pogled({"devices": True})
                pogledi[kljuc] = pogled
                pogled.posodobi({"devices": OrderedDict((z["id"], z) for z in self._seznam(kljuc[1]))})
                poslano += link_spremembe.razposlji(
                    pogled, povezave,
                    lambda pg=pogled: json.dumps({"type": link_spremembe.POSNETEK, "devices": pg.posnetek(),
                                                  "epoch": pg.epoha, "ver": pg.ver}, ensure_ascii=False),
                    lambda pg=pogled: json.dumps(dict({"type": link_spremembe.SPREMEMBE, "epoch": pg.epoha,
                                                       "base": pg.ver - 1, "ver": pg.ver}, **pg.zadnja), ensure_ascii=False))
            with self._zaklep:
                sosedje = list(self._sosedje.values())
            if sosedje:
                posredne = self._posredne_json()
                skupine = {}
                for p in sosedje:
                    skupine.setdefault(("m", _nas_naslov_proti(p)), []).append(p)
                for kljuc, povezave in skupine.items():
                    pogled = self._pogledi.get(kljuc) or link_spremembe.Pogled({"devices": False, "relay": False})
                    pogledi[kljuc] = pogled
                    pogled.posodobi({"devices": self._lokalne_json(kljuc[1]), "relay": posredne})
                    poslano += link_spremembe.razposlji(pogled, povezave,
                                                         lambda pg=pogled: self._mesh_posnetek(pg),
                                                         lambda pg=pogled: self._mesh_spremembe(pg))
            # Skupina brez prejemnikov ne hrani nicesar: kdor pride pozneje, dobi posnetek z novo oznako.
            self._pogledi = pogledi
            self.poslano_seznamov += poslano
        if self.ob_spremembi is not None:
            try:
                self.ob_spremembi()
            except Exception:
                pass

    def _ime_naprave(self, device_id: str) -> str:
        n = self.najdi(device_id)
        return n.ime if n is not None and n.ime else device_id

    # ------------------------------------------------------------------ deljenje (besedilo, datoteka)

    def cilj_deljenja(self, cilj: str, posiljatelj: str, datoteka: bool = False, zaslon: bool = False) -> Optional[tuple]:
        """None, ce cilj lahko dobi deljenje; sicer (koda HTTP, sporocilo, oznaka)."""
        if not cilj:
            return 400, "Manjka target.", "manjka_target"
        if cilj == posiljatelj:
            return 400, "Naprava ne more deliti sama s sabo.", "isti_naprava"
        naprava = self.najdi(cilj)
        if naprava is None or naprava.povezava is None:
            return 404, "Ciljna naprava ni povezana.", "naprava_ni_povezana"
        if datoteka and naprava.sosed:
            # Cilj datoteko prevzame pri SVOJEM sredisci (pot v share.file je relativna), ta pa je pri nas.
            return 409, "Ciljna naprava je povezana prek drugega središča; datoteke ji od tu ni mogoče poslati.", \
                "naprava_pri_drugem_srediscu"
        if zaslon and naprava.sosed:
            # Enako velja za zaslon: stran gledalca iz share.screen cilj isce pri svojem in pri posiljateljevem
            # sredisci (docs/LINK-MESH.md, pravilo 9), ne pri tretjem.
            return 409, "Ciljna naprava je povezana prek drugega središča; zaslona ji od tu ni mogoče pokazati.", \
                "naprava_pri_drugem_srediscu"
        return None

    def posreduj_deljenje(self, tip: str, posiljatelj: str, cilj: str, tovor: dict, ime_posiljatelja: str = "") -> bool:
        """Sporocilo deljenja ciljni napravi - enako, kot ga poslje Hub na Androidu (posredujDeljenje)."""
        naprava = self.najdi(cilj)
        if naprava is None or naprava.povezava is None:
            return False
        ime = self._ime_naprave(posiljatelj)
        sporocilo = {"id": "hub-" + link_ws.nakljucni(8), "type": tip, "target": cilj, "sender": posiljatelj,
                     "sender_name": ime if ime != posiljatelj or not ime_posiljatelja else ime_posiljatelja,
                     "timestamp": self.ura(), "payload": tovor}
        try:
            return naprava.povezava.poslji(json.dumps(sporocilo, ensure_ascii=False)) is not False
        except Exception:
            return False

    def preimenuj_napravo(self, zeton: str, device_id: str, ime: str) -> tuple:
        """POST /cast/devices/rename: ime, ki ga je napravi dal uporabnik. Zivi v krogu zaupanja in ga vidijo vse
        naprave (kot HubUsmerjevalnik.preimenuj na Androidu); prazno ime vrne tisto, ki ga naprava pove o sebi.
        Preimenujemo vse clane z istim kljucem (brskalnik in Safeer Control na isti napravi). Vrne (koda, odgovor)."""
        lastnik = self.naprava_zetona(zeton)
        if not lastnik:
            return 401, link_hub_deljenje.napaka("Naprava ni seznanjena.", "naprava_ni_seznanjena")
        device_id = str(device_id or "").strip()[:NAJVEC_IMENA]
        if not device_id:
            return 400, link_hub_deljenje.napaka("Manjka device_id.", "manjka_device_id")
        fizicna = self.naprava_iz_kljuca(device_id)
        if not fizicna:
            return 404, link_hub_deljenje.napaka("Naprava ni v krogu zaupanja.", "naprava_ni_v_krogu")
        if not self._sme_imenovati(self.naprava_iz_kljuca(lastnik[0]), fizicna):
            return 403, link_hub_deljenje.napaka("Ime lahko spremeni samo naprava v krogu zaupanja.", "tuja_naprava")
        cisto = re.sub(r"[\x00-\x1f<>]", "", str(ime or "")).strip()[:NAJVEC_IMENA].strip()
        krog = link_krog.krog()
        spremenjeno = znano = False
        for cid, c in krog.json().get("clani", {}).items():
            try:
                if link_krog.id_iz_kljuca(str(c.get("kljuc") or "")) != fizicna:
                    continue
            except Exception:
                continue
            naprava = self.najdi(cid)
            znano = znano or bool(naprava is not None and naprava.ime)
            novo = cisto or (naprava.ime if naprava is not None and naprava.ime else "") or str(c.get("ime") or "")
            if novo and novo != c.get("ime"):
                # Novejse ime zmaga pri zdruzevanju krogov na vseh napravah (tudi ob zamaknjeni uri).
                spremenjeno = krog.preimenuj(cid, novo, max(time.time(), float(c.get("imenovano") or 0.0) + 0.001)) or spremenjeno
        if spremenjeno:
            self._po_spremembi_kroga()
        elif not cisto and not znano:           # svoje ime pove samo povezana naprava: ostalo je dosedanje
            return 409, link_hub_deljenje.napaka("Naprava ni povezana, njeno ime ni znano.", "naprava_ni_povezana")
        elif cisto and (krog.clan(device_id) or krog.clan_za_id(device_id) or {}).get("ime") != cisto:
            return 409, link_hub_deljenje.napaka("Imena ni bilo mogoče shraniti.", "ime_ni_shranjeno")
        return 200, {"id": device_id, "name": self.ime_v_krogu(device_id) or self._ime_naprave(device_id)}

    def _sme_imenovati(self, kdo: Optional[str], fizicna: Optional[str]) -> bool:
        """Ali sme fizicna naprava `kdo` (id iz kljuca, Hub.naprava_iz_kljuca) dati ime fizicni napravi `fizicna`:
        vsak veljaven clan kroga s kljucem - Safeer OS na televizorju poimenuje naprave za vse v hisi in ob povezavi
        poslje imena iz svojega kroga (trust.names). Naprava brez kljuca v krogu (samo zeton seznanitve ali umaknjena)
        ne preimenuje nicesar (pregled 19. 10. 2026; lastnik: preimenovanje drugih naprav je zakonita raba)."""
        return bool(kdo) and bool(fizicna)

    def deli_besedilo(self, zeton: str, cilj: str, besedilo: str) -> tuple:
        """POST /cast/share/text. Vrne (koda HTTP, odgovor)."""
        lastnik = self.naprava_zetona(zeton)
        if not lastnik:
            return 401, link_hub_deljenje.napaka("Naprava ni seznanjena.", "naprava_ni_seznanjena")
        posiljatelj, ime = lastnik
        cilj = str(cilj or "").strip()[:NAJVEC_IMENA]
        besedilo = str(besedilo or "")[:link_hub_deljenje.NAJVEC_BESEDILA]
        if cilj and not besedilo.strip():
            return 400, link_hub_deljenje.napaka("Besedilo je prazno.", "prazno_besedilo")
        zavrnjeno = self.cilj_deljenja(cilj, posiljatelj)
        if zavrnjeno is not None:
            return zavrnjeno[0], link_hub_deljenje.napaka(zavrnjeno[1], zavrnjeno[2])
        if not self.posreduj_deljenje("share.text", posiljatelj, cilj, {"text": besedilo}, ime):
            return 404, link_hub_deljenje.napaka("Ciljna naprava ni povezana.", "naprava_ni_povezana")
        return 200, {"sent": True}

    # ------------------------------------------------------------------ deljenje (zaslon)

    def zacni_zaslon(self, zeton: str, cilj: str) -> tuple:
        """POST /cast/share/screen/start {target}. Vrne (koda HTTP, odgovor) - isti odgovor kot sredisce na Androidu
        ({id, push_path, view_path}). Ciljni napravi zacetek pove sredisce (share.screen start)."""
        lastnik = self.naprava_zetona(zeton)
        if not lastnik:
            return 401, link_hub_deljenje.napaka("Naprava ni seznanjena.", "naprava_ni_seznanjena")
        posiljatelj, ime = lastnik
        cilj = str(cilj or "").strip()[:NAJVEC_IMENA]
        zavrnjeno = self.cilj_deljenja(cilj, posiljatelj, zaslon=True)
        if zavrnjeno is not None:
            return zavrnjeno[0], link_hub_deljenje.napaka(zavrnjeno[1], zavrnjeno[2])
        ime_naprave = self._ime_naprave(posiljatelj)
        z, koda, kdo = self.zasloni.zacni(posiljatelj, cilj, self.ime_v_krogu(posiljatelj)
                                          or (ime_naprave if ime_naprave != posiljatelj else ime))
        if z is None:
            if koda == "naprava_zasedena":
                ime_kdo = self._ime_naprave(kdo)
                odgovor = link_hub_deljenje.napaka("Z napravo trenutno deli %s. Počakaj, da konča." % ime_kdo, koda)
                odgovor.update({"busy_by": kdo, "busy_by_name": ime_kdo, "target": cilj})
                return 409, odgovor
            return 503, link_hub_deljenje.napaka(link_hub_deljenje.BESEDILO_BREZ_VIROV, koda)
        # Cilj izve za deljenje od sredisca in odpre stran gledalca. Ce mu tega ni mogoce povedati, deljenja ne
        # zacnemo - posiljatelj bi sicer delil v prazno.
        if not self.posreduj_deljenje("share.screen", posiljatelj, cilj, z.tovor_zacetka(), ime):
            self.zasloni.koncaj(z.id)
            return 502, link_hub_deljenje.napaka("Ciljne naprave ni bilo mogoče obvestiti.", "posredovanje_ni_uspelo")
        return 200, {"id": z.id, "push_path": z.pot_potiskanja(), "view_path": z.pot_gledanja()}

    def koncaj_zaslon(self, zeton: str, id_deljenja: str) -> tuple:
        """POST /cast/share/screen/stop {id}: konca ga posiljatelj (ali cilj). Vrne (koda HTTP, odgovor). Ze koncano
        deljenje ni napaka - posiljatelj stop poslje tudi potem, ko je tok okvirjev ze zaprl."""
        lastnik = self.naprava_zetona(zeton)
        if not lastnik:
            return 401, link_hub_deljenje.napaka("Naprava ni seznanjena.", "naprava_ni_seznanjena")
        z = self.zasloni.po_idju(str(id_deljenja or "").strip())
        if z is not None and lastnik[0] in (z.posiljatelj, z.cilj):
            self.zasloni.koncaj(z.id, link_hub_deljenje.KONEC_USTAVLJENO)
        return 200, {"stopped": True}

    def _zaslon_koncan(self, z) -> None:
        """Deljenje zaslona se je koncalo (posiljatelj je nehal, odsel ali ga nihce vec ne gleda): cilj naj neha
        gledati. Ce cilja ni vec, sporocilo preprosto ne gre nikamor."""
        self.posreduj_deljenje("share.screen", z.posiljatelj, z.cilj, z.tovor_konca())

    def steviloCakajocihKlepetov(self, cilj: str) -> int:  # noqa: N802 (enako ime kot na Androidu)
        with self._klepet_zaklep:
            return len(self._klepet_cakajoci.get(cilj, []))

    def _usmeri_klepet(self, sporocilo: dict, id_sporocila: str, cilj: str, moj_id: str) -> str:
        """Safeer Chat. Cilj je fizicna naprava (kljuc iz kroga) ali posamezen id; nepovezani pocaka."""
        tovor = sporocilo.get("payload") if isinstance(sporocilo.get("payload"), dict) else {}
        besedilo_kl = str(tovor.get("text") or "")
        if not besedilo_kl or len(besedilo_kl.encode("utf-8")) > 16 * 1024:
            return self._potrditev(id_sporocila, "chat", "rejected", "Sporočilo je prazno ali preveliko.", "meja")
        with self._zaklep:
            vse = list(self._naprave.values())
        kandidati = [n for n in vse if "chat" in (n.zmoznosti or []) and self.naprava_iz_kljuca(n.id) == cilj]
        naprava = self.najdi(cilj)
        if naprava is None and not kandidati:
            return self._potrditev(id_sporocila, "chat", "rejected", "Naprave ni na Safeer Linku.", "ni_naprave")
        moj_kljuc = self.naprava_iz_kljuca(moj_id)
        if moj_kljuc and moj_kljuc == cilj:
            return self._potrditev(id_sporocila, "chat", "rejected", "Ista naprava.", "isti_naprava")
        sporocilo["sender"] = moj_id
        sporocilo["sender_name"] = self._ime_naprave(moj_id)
        # Posiljatelja doloci sredisce, ne odjemalec: naprava brez kljuca v krogu se ne sme predstaviti kot druga naprava
        # (pregled 25. 10. 2026 - Android sender_device verjame najprej).
        sporocilo.pop("sender_device", None)
        if moj_kljuc:
            sporocilo["sender_device"] = moj_kljuc
        besedilo = json.dumps(sporocilo, ensure_ascii=False)
        prejemnik = naprava.povezava if naprava is not None and naprava.povezava is not None else next(
            (n.povezava for n in kandidati if n.povezava is not None), None)
        if prejemnik is not None:
            try:
                prejemnik.poslji(besedilo)
                self._osvezi(moj_id)
                return self._potrditev(id_sporocila, "chat", "accepted")
            except Exception:
                pass
        with self._klepet_zaklep:
            vrsta = self._klepet_cakajoci.setdefault(cilj, [])
            vrsta.append((self.ura(), besedilo))
            del vrsta[:-KLEPET_NA_NAPRAVO]
        return self._potrditev(id_sporocila, "chat", "queued")

    def _dostavi_klepet(self, cilj: str, povezava) -> None:
        with self._klepet_zaklep:
            cakajoci = self._klepet_cakajoci.pop(cilj, [])
        zdaj, ostanek = self.ura(), []
        for cas, sporocilo in cakajoci:
            if zdaj - cas > KLEPET_ZIVLJENJE_S:
                continue
            try:
                povezava.poslji(sporocilo)
            except Exception:
                ostanek.append((cas, sporocilo))
        if ostanek:
            with self._klepet_zaklep:
                self._klepet_cakajoci[cilj] = ostanek + self._klepet_cakajoci.get(cilj, [])

    def registriraj(self, povezava, tovor: dict, dovoljeni_id: str) -> tuple:
        """(status, koda_napake). Vstopnica je vezana na en id: druge naprave z njo ni mogoce vpisati."""
        device_id = str(tovor.get("device_id") or "").strip()[:NAJVEC_IMENA]
        if not device_id:
            return "rejected", "manjka_device_id"
        if dovoljeni_id and device_id != dovoljeni_id:
            return "rejected", "vstopnica_ni_za_to_napravo"
        podatki = getattr(povezava, "podatki", None)
        if isinstance(podatki, dict) and "izdano" in podatki and \
                (self._preklican(device_id, str(podatki.get("stars") or ""), podatki.get("izdano"),
                                 str(podatki.get("kljuc") or ""))
                 or self._drug_kljuc(device_id, povezava)):
            # Umik med izdajo vstopnice in prijavo: povezava ne nastane (preklici_umaknjene je ta hip ni videl).
            return "rejected", "umaknjen"
        ime = str(tovor.get("name") or device_id).strip()[:NAJVEC_IMENA]
        vloga = str(tovor.get("role") or "receiver")[:16]
        zmoznosti = [str(z)[:24] for z in (tovor.get("capabilities") or [])][:24]
        stara = None
        # Nova naprava: odlocajo viri racunalnika, ne stevilka (merjeno zunaj kljucavnice - bere /proc).
        razlog = "" if device_id in self._naprave else link_viri.preveri(DESKRIPTORJEV_NAPRAVE, POMNILNIK_NAPRAVE)
        with self._zaklep:
            obstojeca = self._naprave.get(device_id)
            if obstojeca is not None and obstojeca.sosed:
                # Naprava je bila vidna prek soseda, zdaj se prijavlja pri nas: velja lokalna povezava.
                self._sosed_naprave.get(obstojeca.sosed, set()).discard(device_id)
                obstojeca.sosed = ""
                obstojeca.posredno = False
                obstojeca.povezava = None
            if obstojeca is not None and obstojeca.povezava is not None and obstojeca.povezava is not povezava:
                # Nova povezava iste naprave zamenja staro; sicer naprava ostane "povezana", a nevidna.
                stara = obstojeca.povezava
                obstojeca.povezava = None
            if obstojeca is None:
                if razlog:
                    link_viri.zabelezi(razlog, "naprava")
                    return "rejected", link_viri.KODA
                obstojeca = Naprava(device_id, ime, vloga, zmoznosti, getattr(povezava, "naslov", ""))
                self._naprave[device_id] = obstojeca
            obstojeca.ime = ime
            obstojeca.vloga = vloga
            obstojeca.zmoznosti = zmoznosti
            obstojeca.naslov = getattr(povezava, "naslov", "")
            obstojeca.zadnjic = self.ura()
            obstojeca.povezava = povezava
            obstojeca.protokol = str(tovor.get("protocol") or "")[:8]
            obstojeca.platforma = str(tovor.get("platform") or "")[:16]
            obstojeca.vrsta = str(tovor.get("kind") or "")[:16]
            obstojeca.razlicica = str(tovor.get("version") or "")[:32]
            try:
                obstojeca.prioriteta = max(0, min(1000, int(tovor.get("priority") or 0)))
            except Exception:
                obstojeca.prioriteta = 0
            if isinstance(tovor.get("apps"), dict):
                obstojeca.aplikacije = tovor["apps"]
        if stara is not None:
            # Zunaj kljucavnice: zapiranje je omrezje in ne sme zadrzati registra.
            try:
                stara.zapri(1000, "nova povezava iste naprave")
            except Exception:
                pass
        self._stik(device_id)
        return "accepted", ""

    def _stik(self, idji) -> None:
        """Clan se je oglasil (prijava, sosed, seznam soseda): zabelezi za pospravljanje kroga (link_krog.pospravi)."""
        try:
            link_krog.krog().zabelezi_stik(idji, self.ura())
        except Exception:
            pass

    def pospravi_krog(self) -> list:
        """Umakne clane brez stika vec kot DNI_BREZ_STIKA (stare identitete po ponovni namestitvi); umik gre vsem."""
        try:
            umaknjeni = link_krog.krog().pospravi(self.nas_id or IDENTITETA_HUBA, self.ura())
        except Exception:
            return []
        if umaknjeni:
            logging.getLogger("safeer.link").info("Krog: umaknjeni clani brez stika %d dni: %s", link_krog.DNI_BREZ_STIKA, ", ".join(umaknjeni))
            self._po_spremembi_kroga()
        return umaknjeni

    def odklopi(self, povezava) -> None:
        sosed = self._sosed_povezave(povezava)
        if sosed:
            self._odstrani_soseda(sosed, povezava)
            return
        spremenjeno = False
        with self._zaklep:
            for n in self._naprave.values():
                if n.povezava is povezava:
                    n.povezava = None
                    spremenjeno = True
        if spremenjeno:
            self.objavi_naprave()

    # ------------------------------------------------------------------ Link Mesh (docs/LINK-MESH.md)

    def zapri_tihe_sosede(self, samo: Optional[str] = None) -> List[str]:
        """Zapre polodprte dohodne sosednje povezave (_tiha) - vse ali samo soseda `samo`. Vrne id-je zaprtih.

        Bralna zanka (link_ws) bi tako povezavo zaprla sele po treh tihih krogih (~100 s); ves ta cas bi ukazi
        napravam tega soseda tiho izginjali. Odstranitev soseda zbudi Mesh (ob_sosedu), ki ga takoj poklice znova."""
        with self._zaklep:
            tihi = [(sid, p) for sid, p in self._sosedje.items() if (samo is None or sid == samo) and _tiha(p)]
        for sid, p in tihi:
            print("[SafeerLink] mesh: sosed %s %d s brez odziva - povezavo zapiram" % (
                sid, int(time.monotonic() - getattr(p, "zadnji_prejem", 0.0))), flush=True)
            self._odstrani_soseda(sid, p)
            try:
                p.zapri(1001, "sosed ne odgovarja")
            except Exception:
                pass
        return [sid for sid, _p in tihi]

    def sosedje(self) -> List[str]:
        with self._zaklep:
            return sorted(self._sosedje)

    def povezave_sosedov(self) -> Dict[str, object]:
        """Sosednje povezave (id -> povezava), kopija: Link Mesh jih obcasno izmeri (MeshPovezovalec.en_krog)."""
        with self._zaklep:
            return dict(self._sosedje)

    def poti_sosedov(self) -> Dict[str, dict]:
        """Meritve poti sosednjih povezav (core/link_pot.py): id -> zamik, nihanje, izgube, pot (lan/rele) in kdo je
        povezavo odprl. Samo povezave, ki meritev ze imajo (odhodne vedno, dohodne po prvem izmeri())."""
        with self._zaklep:
            sosedje = list(self._sosedje.items())
        izid: Dict[str, dict] = {}
        for hid, p in sosedje:
            meritev = getattr(p, "meritev", None)
            if meritev is None or not hasattr(meritev, "stanje"):
                continue
            try:
                izid[hid] = dict(meritev.stanje(), zacel=getattr(p, "podatki", {}).get("zacel"))
            except Exception:  # noqa: BLE001 - meritev je samo opazovanje
                continue
        return izid

    def _sosed_povezave(self, povezava) -> str:
        with self._zaklep:
            for sid, p in self._sosedje.items():
                if p is povezava:
                    return sid
        return ""

    def _je_clan(self, device_id: str) -> bool:
        try:
            return link_krog.krog().clan_za_id(device_id) is not None
        except Exception:
            return False

    def _lokalne_json(self, nas_naslov: Optional[str] = None) -> Dict[str, dict]:
        """Nase lokalne naprave za sosede (id -> zapis): samo clani kroga, brez oddaljenih in brez casa
        zadnjega stika. Oblika je ista kot na Androidu (HubUsmerjevalnik.lokalneZaSosede).

        `nas_naslov` je nas naslov na poti do soseda, ki mu seznam posiljamo: program s TEGA racunalnika (pri nas
        127.0.0.1) gre cez mejo s tem naslovom - gl. `_naslov_za_druge`. Brez njega (None) ostane zapis surov; tak
        je samo kljuc, po katerem vemo, ali se je seznam spremenil."""
        naprave = {}
        for n in self.povezane():
            if n.sosed or not self._je_clan(n.id):
                continue
            zapis = n.json()
            for polje in ("id", "last_seen", "port"):
                zapis.pop(polje, None)
            if nas_naslov is not None:
                zapis["ip"] = _naslov_za_druge(n.naslov, nas_naslov)
            naprave[n.id] = zapis
        return naprave

    def _pomaga(self) -> bool:
        try:
            return bool(self.pomaga())
        except Exception:  # noqa: BLE001 - neberljiva nastavitev: privzeto (vklopljeno)
            return True

    def osvezi_pomoc(self) -> None:
        """Nastavitev pomoci se je spremenila: sosedje takoj dobijo nov seznam (z ali brez naprav drugih sosedov)."""
        self._objavi_sosedom()

    def _posredne_json(self) -> Dict[str, dict]:
        """Naprave nasih NEPOSREDNIH sosedov (ne tistih, ki jih ze sami vidimo posredno): sosed, ki
        do njih nima svoje poti, jih doseze prek nas. Tako je pot najvec en vmesni Hub - brez zank.
        Ce uporabnik pomoci drugim napravam ne dovoli (link_mesh.pomaga_pri_povezavi), jih ne predstavimo."""
        naprave = {}
        if not self._pomaga():
            return naprave
        for n in self.povezane():
            if not n.sosed or n.posredno or not self._je_clan(n.id):
                continue
            zapis = n.json()
            for polje in ("id", "last_seen", "port"):
                zapis.pop(polje, None)
            zapis["hub"] = n.sosed
            naprave[n.id] = zapis
        return naprave

    def _mesh_posnetek(self, pogled: "link_spremembe.Pogled") -> str:
        """Posnetek za sosede: isti `mesh.devices` kot doslej, z verzijo in zmoznostjo (`caps`) - starejsi sosed ju prezre,
        novejsi po `caps` ve, da nam sme posiljati samo spremembe."""
        return json.dumps({"type": link_spremembe.MESH_POSNETEK, "id": link_ws.nakljucni(8),
                           "payload": {"hub": self.nas_id, "devices": pogled.slovar("devices"),
                                       "relay": pogled.slovar("relay"), "epoch": pogled.epoha, "ver": pogled.ver,
                                       "caps": [link_spremembe.ZMOZNOST]}}, ensure_ascii=False)

    def _mesh_spremembe(self, pogled: "link_spremembe.Pogled") -> str:
        tovor = {"hub": self.nas_id, "epoch": pogled.epoha, "base": pogled.ver - 1, "ver": pogled.ver}
        tovor.update(pogled.zadnja or {})
        return json.dumps({"type": link_spremembe.MESH_SPREMEMBE, "id": link_ws.nakljucni(8), "payload": tovor},
                          ensure_ascii=False)

    def _objavi_sosedom(self, samo: Optional[object] = None) -> None:
        """Sosedom nase naprave: vsem ob spremembi, novemu (`samo`) vedno posnetek."""
        if samo is not None:
            podatki = getattr(samo, "podatki", None)
            if isinstance(podatki, dict):
                podatki[link_spremembe.POSLANO] = None
        self._dusilec.sprozi()

    def dodaj_soseda(self, sosed_id: str, povezava, zacel: str) -> bool:
        """Sosednja povezava je vzpostavljena (`zacel` = id Huba, ki jo je odprl).

        Ce za istega soseda ze obstaja povezava (oba sta klicala hkrati), ostane tista, ki jo je
        odprl manjsi id - obe strani tako izbereta isto in ena povezava se zapre.

        Prej pa velja pot: povezava v domacem omrezju ima prednost pred Global Linkom (lastnik, 13. 10. 2026).
        Ko se naprava vrne domov, neposredna povezava zamenja tisto prek releja; rele domace nikoli ne zamenja.
        """
        if not sosed_id or sosed_id == self.nas_id:
            return False
        stara = None
        with self._zaklep:
            obstojeca = self._sosedje.get(sosed_id)
            if obstojeca is not None and obstojeca is not povezava:
                nova_pot, stara_pot = _pot_povezave(povezava), _pot_povezave(obstojeca)
                # Boljsa pot ostane: domace omrezje > neposredno od zunaj > rele (link_pot.RANG_POTI).
                from core import link_pot
                if link_pot.RANG_POTI.get(nova_pot, 0) < link_pot.RANG_POTI.get(stara_pot, 0):
                    return False
                zacetnik_stare = getattr(obstojeca, "podatki", {}).get("zacel", "")
                # Prednost manjsega id velja samo za ZIVO staro povezavo: kabel izvlecen med sejo (izmerjeno 17. 11. 2026)
                # je pustil staro (odprl jo je ta Hub) v TCP ponovnih poskusih ~15 min, TV pa je prek Wi-Fi vsakic dobil
                # podvojen_sosed in seja zaslona se ni zacela.
                if (nova_pot == stara_pot and zacetnik_stare == min(sosed_id, self.nas_id)
                        and zacel != zacetnik_stare and _ziva(obstojeca)):
                    return False
                if nova_pot == stara_pot and zacel == zacetnik_stare and _ziva(obstojeca):
                    # Isti sosed nas klice znova, stara povezava pa se utripa: klical je isti Hub pod drugim id-jem
                    # (ali dvakrat hkrati). Ostane stara; nova se zavrne (sosed jo umakne s premorom).
                    return False
                stara = obstojeca
            try:
                povezava.podatki["zacel"] = zacel
            except Exception:
                pass
            self._sosedje[sosed_id] = povezava
        if stara is not None:
            self._pocisti_soseda(sosed_id)
            try:
                stara.zapri(1000, "podvojena sosednja povezava")
            except Exception:
                pass
        if self.ob_sosedu is not None:
            try:
                self.ob_sosedu(sosed_id, str(getattr(povezava, "naslov", "") or ""))
            except Exception:
                pass
        self._stik(sosed_id)
        # Novemu sosedu takoj nase naprave in nas krog.
        self._objavi_sosedom(samo=povezava)
        try:
            povezava.poslji(json.dumps({"type": "mesh.trust", "id": link_ws.nakljucni(8),
                                        "payload": link_krog.krog().json()}, ensure_ascii=False))
        except Exception:
            pass
        return True

    def _sprejmi_soseda(self, povezava, tovor: dict, id_sporocila: str) -> str:
        """Drug Hub se je prijavil kot sosed. Samo clan kroga s podpisom kljuca, pod svojim id.
        Zavrnjena povezava se po odgovoru zapre - sicer bi vsak ponovni poskus pustil odprto vticnico."""
        odgovor = self._sprejmi_soseda_odlocitev(povezava, tovor, id_sporocila)
        if '"rejected"' in odgovor:
            try:
                povezava.podatki["zapri_po_odgovoru"] = True
            except Exception:
                pass
        return odgovor

    def _sprejmi_soseda_odlocitev(self, povezava, tovor: dict, id_sporocila: str) -> str:
        sosed_id = str(tovor.get("device_id") or "").strip()[:NAJVEC_IMENA]
        podatki = getattr(povezava, "podatki", {}) or {}
        if not sosed_id or podatki.get("id") != sosed_id or not podatki.get("podpis") or not self._je_clan(sosed_id) \
                or self._drug_kljuc(sosed_id, povezava):
            return self._potrditev(id_sporocila, "cast", "rejected", "Sosed mora biti clan kroga s podpisom.", "ni_sosed")
        from core import link_mesh
        if sosed_id in link_mesh.brez_neposredne():
            return self._potrditev(id_sporocila, "cast", "rejected", "Preizkus: brez neposredne povezave.", "preizkus")
        with self._zaklep:
            nov_sosed = sosed_id not in self._sosedje
        razlog = link_viri.preveri(DESKRIPTORJEV_NAPRAVE, POMNILNIK_NAPRAVE) if nov_sosed else ""
        if razlog:
            link_viri.zabelezi(razlog, "sosed")
            return self._potrditev(id_sporocila, "cast", "rejected",
                                   link_viri.besedilo(link_viri.KODA, ime=self._ime_tega() or "Safeer Link")[1],
                                   link_viri.KODA)
        try:
            # Sosed, ki zna spremembe seznama, to pove ze v prijavi (link_spremembe.ZMOZNOST); prvi seznam je vseeno posnetek.
            povezava.podatki[link_spremembe.ZNA] = link_spremembe.ZMOZNOST in (tovor.get("capabilities") or [])
        except Exception:
            pass
        if not self.dodaj_soseda(sosed_id, povezava, sosed_id):
            return self._potrditev(id_sporocila, "cast", "rejected", "Sosednja povezava ze obstaja.", "podvojen_sosed")
        return self._potrditev(id_sporocila, "cast", "accepted")

    def _pocisti_soseda(self, sosed_id: str) -> List[str]:
        """Odstrani oddaljene naprave soseda iz registra. Vrne njihove id-je.

        Neposredne naprave izgubljenega soseda so morda se dosegljive prek drugega soseda (relay):
        zato posredne poti takoj preracunamo."""
        with self._zaklep:
            ids = list(self._sosed_naprave.pop(sosed_id, set()))
            self._zadnji_relay.pop(sosed_id, None)
            for i in ids:
                n = self._naprave.get(i)
                if n is not None and n.sosed == sosed_id and not n.posredno:
                    # Ostane znana, a nepovezana (kot lokalna po odklopu): klepet zanjo pocaka.
                    n.sosed = ""
                    n.povezava = None
            ids += self._pocisti_posredne_prek(sosed_id)
        self._uporabi_posredne()
        return ids

    def _odstrani_soseda(self, sosed_id: str, povezava=None) -> None:
        with self._zaklep:
            if povezava is not None and self._sosedje.get(sosed_id) is not povezava:
                return          # zaprla se je stara (podvojena) povezava; velja nova
            self._sosedje.pop(sosed_id, None)
        if self._pocisti_soseda(sosed_id):
            self.objavi_naprave()
        if self.ob_sosedu is not None:
            try:
                self.ob_sosedu(sosed_id, "")
            except Exception:
                pass

    def _pocisti_posredne_prek(self, sosed_id: str) -> List[str]:
        """Pod kljucavnico: posredne naprave prek tega soseda postanejo nepovezane."""
        ids = []
        for i, n in self._naprave.items():
            if n.posredno and n.sosed == sosed_id:
                n.sosed, n.posredno, n.povezava = "", False, None
                ids.append(i)
        return ids

    def _napolni(self, n: "Naprava", z: dict) -> None:
        n.ime = str(z.get("name") or n.id)[:NAJVEC_IMENA]
        n.vloga = str(z.get("role") or "receiver")[:16]
        n.zmoznosti = [str(x)[:24] for x in (z.get("capabilities") or [])][:24]
        n.naslov = str(z.get("ip") or "")[:64]
        n.protokol = str(z.get("protocol") or "")[:8]
        n.platforma = str(z.get("platform") or "")[:16]
        n.vrsta = str(z.get("kind") or "")[:16]
        n.razlicica = str(z.get("version") or "")[:32]
        try:
            n.prioriteta = max(0, min(1000, int(z.get("priority") or 0)))
        except Exception:
            n.prioriteta = 0
        n.aplikacije = z["apps"] if isinstance(z.get("apps"), dict) else {}
        n.zadnjic = self.ura()

    def _uporabi_posredne(self) -> None:
        """Iz zadnjih relay zemljevidov sosedov sestavi posredne poti. Lokalna in neposredna pot imata
        vedno prednost; ce napravo ponuja vec sosedov, velja prvi po id (vsi Hubi izberejo enako)."""
        novi: List[str] = []
        with self._zaklep:
            zeljene: Dict[str, tuple] = {}
            for sosed in sorted(self._zadnji_relay):
                if sosed not in self._sosedje:
                    continue
                for did, z in list(self._zadnji_relay[sosed].items()):
                    if (did in zeljene or did == self.nas_id or str(z.get("hub") or "") == self.nas_id
                            or not self._je_clan(did)):
                        continue                  # tudi naprava, ki je med tem odsla iz kroga
                    n = self._naprave.get(did)
                    if n is not None and n.povezava is not None and not n.posredno:
                        continue                  # lokalna ali neposredna pot
                    zeljene[did] = (sosed, z)
            for did, n in list(self._naprave.items()):
                if n.posredno and (did not in zeljene or zeljene[did][0] != n.sosed):
                    n.sosed, n.posredno, n.povezava = "", False, None
            for did, (sosed, z) in zeljene.items():
                n = self._naprave.get(did)
                if n is None:
                    n = Naprava(did, "", "receiver", [], "")
                    self._naprave[did] = n
                if n.povezava is None:
                    novi.append(did)
                self._napolni(n, z)
                n.naslov = _naslov_za_druge(n.naslov, "")[:64]
                n.sosed, n.posredno = sosed, True
                if not (isinstance(n.povezava, _Namestnik) and n.povezava.sosed_id == sosed and n.povezava.posredno):
                    n.povezava = _Namestnik(sosed, self._sosedje[sosed], did, n.naslov, posredno=True,
                                            izvor_fn=self._izvor_za)
        self._dostavi_cakajoce(novi)

    def _dostavi_cakajoce(self, ids: List[str]) -> None:
        """Klepet, ki je cakal na napravo, gre zdaj prek soseda."""
        for did in ids:
            n = self.najdi(did)
            if n is not None and n.povezava is not None:
                self._dostavi_klepet(did, n.povezava)
                kljuc = self.naprava_iz_kljuca(did)
                if kljuc and "chat" in (n.zmoznosti or []):
                    self._dostavi_klepet(kljuc, n.povezava)

    def _sosedove_naprave(self, sosed_id: str, povezava, naprave: dict, relay: Optional[dict] = None) -> None:
        novi: Dict[str, dict] = {}
        # Brez stevilske meje (prej prvih 32): velikost seznama omeji NAJVEC_MESH_SPOROCILO, cez mejo gredo samo clani.
        for did, z in list((naprave if isinstance(naprave, dict) else {}).items()):
            if not isinstance(z, dict):
                continue
            did = str(did or "").strip()
            if len(did) > NAJVEC_IMENA:
                continue
            # Cez mejo Huba gredo samo clani kroga (sosed ne more pripeljati tujca) in nikoli mi sami.
            # Ne id drugega soseda (sosed bi govoril v njegovem imenu); lasten id soseda je njegov odjemalec.
            if did and did != self.nas_id and (did == sosed_id or did not in self._sosedje) and self._je_clan(did):
                novi[did] = z
        self._stik(list(novi))
        dodani = []
        gostitelj = _gostitelj_soseda(povezava)
        with self._zaklep:
            if self._sosedje.get(sosed_id) is not povezava:
                return
            stari = self._sosed_naprave.get(sosed_id, set())
            obdrzani = set()
            for did, z in novi.items():
                n = self._naprave.get(did)
                if n is not None and not n.sosed and n.povezava is not None:
                    continue                      # lokalna prijava ima prednost
                if n is not None and n.sosed and n.sosed != sosed_id and not n.posredno and n.povezava is not None:
                    continue                      # ze vidna neposredno prek drugega soseda
                if n is None:
                    n = Naprava(did, "", "receiver", [], "")
                    self._naprave[did] = n
                if n.povezava is None:
                    dodani.append(did)
                self._napolni(n, z)
                n.naslov = _naslov_za_druge(n.naslov, gostitelj)[:64]
                n.sosed, n.posredno = sosed_id, False
                n.povezava = _Namestnik(sosed_id, povezava, did, n.naslov, izvor_fn=self._izvor_za)
                obdrzani.add(did)
            for did in stari - obdrzani:
                n = self._naprave.get(did)
                if n is not None and n.sosed == sosed_id and not n.posredno:
                    n.sosed = ""
                    n.povezava = None
            self._sosed_naprave[sosed_id] = obdrzani
            if relay is not None:
                cisti = {}
                for did, zz in list((relay if isinstance(relay, dict) else {}).items()):
                    did = str(did or "").strip()
                    if isinstance(zz, dict) and did and len(did) <= NAJVEC_IMENA and self._je_clan(did):
                        cisti[did] = zz
                self._zadnji_relay[sosed_id] = cisti
        self._dostavi_cakajoce(dodani)
        self._uporabi_posredne()
        self.objavi_naprave()

    def _oznaci_posiljatelja(self, sporocilo: dict, moj_id: str) -> None:
        """Posiljatelja doloci sredisce: `sender` je prijavljena naprava, `sender_device` njen kljuc iz kroga, nikoli
        vrednost iz sporocila."""
        sporocilo["sender"] = moj_id
        sporocilo.pop("sender_device", None)
        kljuc = self.naprava_iz_kljuca(moj_id)
        if kljuc:
            sporocilo["sender_device"] = kljuc

    def _sender_device_na_novo(self, vsebina: dict, msg: str) -> str:
        """`sender_device` iz kroga za `sender`, ne iz sporocila soseda.
        Sporocilo brez polja gre naprej nespremenjeno (prejemnik vzame `sender`)."""
        if "sender_device" not in vsebina:
            return msg
        vsebina.pop("sender_device", None)
        posiljatelj = str(vsebina.get("sender") or "")
        kljuc = self.naprava_iz_kljuca(posiljatelj) if posiljatelj else None
        if kljuc:
            vsebina["sender_device"] = kljuc
        return json.dumps(vsebina, ensure_ascii=False)

    def _povezava_umaknjena(self, device_id: str, povezava, strogo: bool = False) -> bool:
        """Ali je bila naprava te povezave umaknjena iz kroga po dokazu, s katerim je povezava nastala (podpis, zeton).
        `strogo`: samo izmerjen umik (za zapiranje povezav), ne neznano stanje kroga."""
        podatki = getattr(povezava, "podatki", None)
        podatki = podatki if isinstance(podatki, dict) else {}
        umik = self._umik(device_id, str(podatki.get("stars") or ""), podatki.get("izdano") or 0.0, str(podatki.get("kljuc") or ""))
        return (umik is True if strogo else umik is not False) or self._drug_kljuc(device_id, povezava, strogo)

    def _drug_kljuc(self, device_id: str, povezava, strogo: bool = False) -> bool:
        """Ali je pod id-jem naprave te povezave zdaj drug kljuc kot ob prijavi (glej _isti_kljuc). `strogo` kot zgoraj."""
        podatki = getattr(povezava, "podatki", None)
        if not isinstance(podatki, dict) or "kljuc" not in podatki:
            return False
        isti = self._isti_kljuc(device_id, str(podatki["kljuc"] or ""))
        return isti is False if strogo else not isti

    def preklici_umaknjene(self) -> List[str]:
        """Umik iz kroga velja takoj: zetoni (tudi sorodnikov) in seje umaknjenih naprav gredo iz shrambe, njihove
        povezave WebSocket se zaprejo. Prej je zeton veljal do ZETON_VELJA_S, povezava pa, dokler je naprava sama ni
        zaprla (pregled 19. 10. 2026). Vrne id-je naprav, katerih povezave so se zaprle."""
        povezave = []
        with self._zaklep:
            self._po_odjavi()
            # Samo izmerjen umik (True): napaka branja kroga (None) ne sme izbrisati seznanitve vseh naprav.
            odvec = [z for z, v in self._zetoni.items() if self._umik(v[0], v[3] if len(v) > 3 else "", v[2], v[5] if len(v) > 5 else "") is True]
            for z in odvec:
                self._zetoni.pop(z, None)
            if odvec:
                self._shrani_zetone()
            self._pocisti_prijave()     # cakajoce kode po umiku ugasnejo takoj
            for z in [z for z, v in self._seje.items() if not self._je_clan(v[0]) or self._isti_kljuc(v[0], v[2]) is False
                      or self._umik(v[0], "", v[1] - SEJA_VELJA_S, v[2]) is True]:
                self._seje.pop(z, None)
            for i, n in self._naprave.items():
                if n.sosed or n.povezava is None or not self._povezava_umaknjena(i, n.povezava, strogo=True):
                    continue
                povezave.append((i, n.povezava))
                n.povezava = None
        for _i, p in povezave:
            try:
                p.zapri(1008, "umaknjen iz kroga")
            except Exception:
                pass
        if povezave:
            self.objavi_naprave()       # odklopi() teh povezav ne najde vec (zgoraj smo jih ze vzeli iz registra)
        return [i for i, _p in povezave]

    def _odstrani_zunaj_kroga(self) -> bool:
        """Sosednji hubi, ki niso vec v krogu, izgubijo povezavo; naprave, vidne prek sosedov, ki niso vec v krogu,
        gredo iz registra. Vrne, ali se je kaj spremenilo. Samo izmerjeno: krog, ki ga ta hip ni mogoce prebrati, ne
        zapre nobene povezave (kot preklici_umaknjene)."""
        def zunaj(i: str) -> bool:
            try:
                return link_krog.krog().clan_za_id(i) is None
            except Exception:  # noqa: BLE001
                return False
        with self._zaklep:
            sosedje = [(sid, p) for sid, p in self._sosedje.items() if zunaj(sid) or self._drug_kljuc(sid, p, strogo=True)]
        for sid, p in sosedje:
            self._odstrani_soseda(sid, p)
            try:
                p.zapri(1008, "umaknjen iz kroga")
            except Exception:
                pass
        with self._zaklep:
            tujci = [i for i, n in self._naprave.items() if n.sosed and zunaj(i)]
            for i in tujci:
                sosed = self._naprave[i].sosed
                self._sosed_naprave.get(sosed, set()).discard(i)
                del self._naprave[i]
        return bool(sosedje or tujci)

    def uveljavi_krog(self) -> bool:
        """Krog je spremenil drug del programa mimo sredisca (odjemalec Linka zdruzi trust.update drugega sredisca,
        odjava): umik velja takoj - zetoni, seje in povezave umaknjenih naprav ter umaknjeni sosedje. Prej je povezava
        WebSocket umaknjene naprave ostala odprta do pospravljanja na 10 minut in je smela posiljati (pregled
        19. 10. 2026). Klice HubStreznik ob spremembi stevca kroga; brez spremembe ne naredi nicesar."""
        stevec = link_krog.razlicica()
        if stevec == self._krog_videno:
            return False
        self._krog_videno = stevec
        self.preklici_umaknjene()
        if self._odstrani_zunaj_kroga():
            self.objavi_naprave()
        # Naprej tudi drugim: sicer bi umik iz vmesnika ostal na tej napravi do naslednje povezave sosedov.
        self._po_spremembi_kroga()
        return True

    def _po_spremembi_kroga(self, razen: Optional[object] = None) -> None:
        """Krog se je spremenil: lokalnim napravam trust.update, sosedom mesh.trust; umaknjeni
        clani izgubijo sosednjo povezavo in oddaljene zapise, lokalni pa zetone, seje in povezavo."""
        # Spremembo je uveljavilo sredisce samo: uveljavi_krog je ne ponovi.
        self._krog_videno = link_krog.razlicica()
        self.preklici_umaknjene()
        try:
            krog = link_krog.krog().json()
        except Exception:
            return
        posodobitev = json.dumps({"type": "trust.update", "payload": krog}, ensure_ascii=False)
        for n in self.povezane():
            if n.povezava is not None and not n.sosed:
                try:
                    n.povezava.poslji(posodobitev)
                except Exception:
                    pass
        mesh = json.dumps({"type": "mesh.trust", "id": link_ws.nakljucni(8), "payload": krog}, ensure_ascii=False)
        self._odstrani_zunaj_kroga()
        with self._zaklep:
            sosedje = list(self._sosedje.items())
        for sid, p in sosedje:
            if p is not razen and self._je_clan(sid):
                try:
                    p.poslji(mesh)
                except Exception:
                    pass
        self.objavi_naprave()

    @staticmethod
    def _zrcalo_soseda(povezava) -> Optional["link_spremembe.Zrcalo"]:
        """Kopija seznama, ki nam ga posilja sosed po tej povezavi (posnetek + spremembe). None brez `podatki`."""
        podatki = getattr(povezava, "podatki", None)
        if not isinstance(podatki, dict):
            return None
        zrcalo = podatki.get(link_spremembe.PREJETO)
        if zrcalo is None:
            zrcalo = podatki[link_spremembe.PREJETO] = link_spremembe.Zrcalo({"devices": False, "relay": False})
        return zrcalo

    def _zahtevaj_posnetek(self, povezava) -> bool:
        """Ali naj posnetek zahtevamo zdaj (najvec vsakih link_spremembe.ZAHTEVA_NAJPREJ_S, dokler ga ni)."""
        podatki = getattr(povezava, "podatki", None)
        if not isinstance(podatki, dict):
            return False
        zdaj = time.monotonic()
        prej = podatki.get("seznam_zahtevano")
        if isinstance(prej, float) and zdaj - prej < link_spremembe.ZAHTEVA_NAJPREJ_S:
            return False
        podatki["seznam_zahtevano"] = zdaj
        return True

    def obdelaj_soseda(self, sosed_id: str, povezava, sporocilo: dict) -> Optional[str]:
        """Sporocilo sosednjega Huba. Sosed nikoli ne posreduje naprej - samo nasim lokalnim napravam."""
        tip = str(sporocilo.get("type") or "")
        tovor = sporocilo.get("payload") if isinstance(sporocilo.get("payload"), dict) else {}
        if tip == link_spremembe.MESH_POSNETEK:
            zrcalo = self._zrcalo_soseda(povezava)
            if zrcalo is not None:
                zrcalo.posnetek({"devices": tovor.get("devices"), "relay": tovor.get("relay")},
                                tovor.get("epoch"), tovor.get("ver"))
                caps = tovor.get("caps")
                if isinstance(caps, list) and link_spremembe.ZMOZNOST in caps:
                    povezava.podatki[link_spremembe.ZNA] = True
            self._sosedove_naprave(sosed_id, povezava, tovor.get("devices"), tovor.get("relay") or {})
            return None
        if tip == link_spremembe.MESH_SPREMEMBE:
            zrcalo = self._zrcalo_soseda(povezava)
            if zrcalo is None:
                return None
            izid = zrcalo.uporabi(tovor)
            if izid != "ok":
                # Vrzel ali dvom: seznam soseda velja sele s posnetkom. Do takrat ostane zadnji pravi.
                if self._zahtevaj_posnetek(povezava):
                    try:
                        povezava.poslji(json.dumps({"type": link_spremembe.MESH_ZAHTEVA, "id": link_ws.nakljucni(8),
                                                    "payload": {"hub": self.nas_id}}, ensure_ascii=False))
                    except Exception:
                        pass
                return None
            self._sosedove_naprave(sosed_id, povezava, zrcalo.slovar("devices"), zrcalo.slovar("relay"))
            return None
        if tip == link_spremembe.MESH_ZAHTEVA:
            # Sosed je izgubil nit: naslednja objava mu da posnetek.
            self._objavi_sosedom(samo=povezava)
            return None
        if tip == "mesh.route":
            cilj = str(tovor.get("to") or "")
            msg = tovor.get("msg")
            if not isinstance(msg, str) or len(msg.encode("utf-8")) > NAJVEC_MESH_SPOROCILO:
                return None
            n = self.najdi(cilj)
            try:
                vsebina = json.loads(msg, object_pairs_hook=_brez_podvojenih)
            except Exception:
                return None
            if not isinstance(vsebina, dict):
                return None
            posiljatelj = str(vsebina.get("sender") or "")
            if posiljatelj and str(vsebina.get("type") or "") in SISTEMSKI_TIPI:
                return None                       # sistemsko sporocilo v imenu naprave: samo sredisce, ne sosed
            if tovor.get("relay"):
                # En vmesni skok: samo napravi, ki je NEPOSREDNO pri nasem drugem sosedu, in samo v imenu
                # naprave, ki je lokalno pri sosedu, ki prosi za posredovanje. Nikoli se enkrat naprej.
                if not self._pomaga():
                    return None                   # uporabnik pomoci drugim napravam ni dovolil
                with self._zaklep:
                    njegove = set(self._sosed_naprave.get(sosed_id, set()))
                if n is None or not n.sosed or n.posredno or n.sosed == sosed_id or n.povezava is None:
                    return None
                if not posiljatelj or posiljatelj not in njegove:
                    return None
                izvor = tovor.get("izvor")
                # Vmesni skok: izvor mora biti sosed, ki prosi, s veljavnim podpisom; msg in izvor gresta naprej
                # nespremenjena (sender_device izracuna koncno sredisce).
                if not isinstance(izvor, dict) or str(izvor.get("hub") or "") != sosed_id \
                        or not self._izvor_velja(izvor, posiljatelj, cilj, msg, porabi=False):
                    return None
                try:
                    n.povezava.poslji(msg, izvor=izvor)
                except Exception:
                    pass
                return None
            if n is None or n.sosed or n.povezava is None:
                return None                       # samo lokalne naprave; nikoli naprej
            izvor = tovor.get("izvor")
            izvor_hub = str(izvor.get("hub") or "") if isinstance(izvor, dict) else ""
            # Naprava pri DRUGEM srediscu (posredovanje) samo s podpisom tega sredisca; neveljaven ali manjkajoc izvor
            # velja kot nepodpisano (prehod: samo naprave neposredno pri sosedu). Spec mesh-izvor v1.
            # ZNANA OMEJITEV (lastnik 16. 12. 2026, ODLOCITVE.md): sosed, ki napravo drugega sredisca oglasi med svojimi
            # `devices`, jo prehod sprejme kot neposredno; zapre jo sele podpis naprave (link-relay-e2e, lokalni agent).
            with self._zaklep:
                njegove = set(self._sosed_naprave.get(sosed_id, set()))
                vnos = self._zadnji_relay.get(sosed_id, {}).get(posiljatelj) if posiljatelj else None
                pot = self._naprave.get(posiljatelj) if posiljatelj else None
                lokalna = pot is not None and not pot.sosed and pot.povezava is not None
                # Nikoli nas lasten podpis (sosed bi nam vrnil nase sporocilo v imenu naprave; pregled Gemini 1.0.144).
                kandidat = bool(izvor_hub and izvor_hub not in (sosed_id, self.nas_id) and isinstance(vnos, dict)
                                and str(vnos.get("hub") or "") == izvor_hub and not lokalna
                                and posiljatelj != self.nas_id and self._je_clan(posiljatelj))
            # Nonce se porabi sele, ko so vse ostale preverbe za to napravo prestane (podpis preverjen zunaj zaklepa).
            if kandidat and posiljatelj not in njegove and self._izvor_velja(izvor, posiljatelj, cilj, msg):
                njegove.add(posiljatelj)
            # Sosed sme govoriti samo v imenu naprav, ki so prijavljene pri njem (ali v svojem).
            # Brez posiljatelja smejo samo obvestila Huba o seznanitvi (koda za novo napravo).
            if not posiljatelj:
                # Brez posiljatelja samo koda seznanitve, ki jo sredisce objavi vsem napravam (tudi sosedovim);
                # pair.invite.ok gre samo napravi, ki je prosila, pri njenem srediscu.
                if str(vsebina.get("type") or "") not in ("pair.code", "pair.done"):
                    return None
                if vsebina.get("type") == "pair.code" and not link_dostop.je_porok(cilj):
                    return None                   # sosed s starejso razlicico kodo poslje vsem (glej _objavi_kodo)
            elif posiljatelj not in njegove and posiljatelj != sosed_id:
                return None
            try:
                n.povezava.poslji(self._sender_device_na_novo(vsebina, msg))
            except Exception:
                pass
            return None
        if tip == "mesh.trust":
            try:
                # Nov clan in drug kljuc samo s podpisom clana, ki ga ze poznamo; umik samo naprave s polnim dostopom ali svoj.
                spremenjeno = link_krog.krog().zdruzi(tovor, preveri_podpise=True)
            except Exception:
                spremenjeno = False
            if spremenjeno:
                self._po_spremembi_kroga(razen=povezava)
            return None
        if tip == "cast.ping":
            return json.dumps({"id": str(sporocilo.get("id") or ""), "type": "cast.pong"}, ensure_ascii=False)
        return None

    # ------------------------------------------------------------------ sporocila

    @staticmethod
    def prostor(tip: str) -> str:
        if not tip or "." not in tip:
            return "cast"
        return tip.split(".", 1)[0]

    def _odstrani_na_prosnjo(self, moj_id: str, povezava, cilj: str) -> str:
        """trust.remove: "" ob uspehu, sicer koda zavrnitve."""
        from . import link_dostop
        podatki = getattr(povezava, "podatki", None) or {}
        try:
            jedro = link_krog.id_iz_kljuca(str(podatki["kljuc"])) if podatki.get("podpis") else ""
        except Exception:  # noqa: BLE001 - brez uporabnega kljuca ni dokaza
            jedro = ""
        if not jedro or self._povezava_umaknjena(moj_id, povezava):
            return "ni_prijavljena"
        if not link_dostop.je_porok(jedro):
            return "ni_dostopa"
        try:
            krog = link_krog.krog()
            # Jedro kljuca, ne nas_id: ta ima pri Meshu lahko pripono (id_za_oglas) in zascita sebe ne bi prijela.
            nas = link_krog.id_iz_kljuca(link_krog.javni_kljuc_b64())
            clan = krog.clan_za_id(cilj)
            cilj_jedro = link_krog.id_iz_kljuca(clan["kljuc"]) if clan else ""
            if cilj_jedro == nas or cilj.startswith(nas):
                return "sredisce"
            if cilj_jedro == jedro or cilj.startswith(jedro):
                return "ta_naprava"
            with self._zaklep:
                znana = bool(clan) or cilj in self._naprave or any(v[0] == cilj for v in self._zetoni.values())
            if not znana or not link_krog.odstrani_napravo(krog, cilj, nas):
                return "ni_znana"
        except Exception as e:  # noqa: BLE001 - posiljatelj dobi zavrnitev, ne molka
            logging.getLogger("safeer.link").warning("trust.remove: %s", type(e).__name__)
            return "ni_znana"
        self.uveljavi_krog()
        self.objavi_naprave()
        return ""

    def _potrditev(self, id_sporocila: str, prostor: str, status: str, napaka: str = "", koda: str = "") -> str:
        zapis = {"id": str(int(self.ura() * 1000)), "type": prostor + ".ack",
                 "ref_id": id_sporocila, "status": status}
        if napaka:
            zapis["error"] = napaka
        if koda:
            zapis["error_code"] = koda
        return json.dumps(zapis, ensure_ascii=False)

    def obdelaj(self, povezava, surovo: str) -> Optional[str]:
        """Eno sporocilo naprave. Vrne odgovor (potrditev) ali None."""
        try:
            sporocilo = json.loads(surovo)
        except Exception:
            return self._potrditev("", "cast", "rejected", "Sporočila ni mogoče prebrati.", "pokvarjeno")
        if not isinstance(sporocilo, dict):
            return self._potrditev("", "cast", "rejected", "Sporočila ni mogoče prebrati.", "pokvarjeno")
        tip = str(sporocilo.get("type") or "")
        id_sporocila = str(sporocilo.get("id") or "")
        prostor = self.prostor(tip)

        sosed = self._sosed_povezave(povezava)
        if sosed:
            return self.obdelaj_soseda(sosed, povezava, sporocilo)
        if tip.startswith("mesh."):
            return self._potrditev(id_sporocila, "mesh", "rejected", "Samo sosednji Hub.", "ni_sosed")

        if tip == "cast.register":
            tovor = sporocilo.get("payload")
            tovor = tovor if isinstance(tovor, dict) else {}
            if str(tovor.get("role") or "") == "hub" and MESH in (tovor.get("capabilities") or []):
                return self._sprejmi_soseda(povezava, tovor, id_sporocila)
            status, koda = self.registriraj(povezava, tovor, getattr(povezava, "podatki", {}).get("id", ""))
            if status == "accepted":
                podatki = getattr(povezava, "podatki", None)
                if isinstance(podatki, dict):
                    # Odjemalec, ki zna (core/link_spremembe.py), dobi po posnetku samo spremembe; ponovna prijava po
                    # isti povezavi zacne s posnetkom.
                    podatki[link_spremembe.ZNA] = link_spremembe.ZMOZNOST in (tovor.get("capabilities") or [])
                    podatki[link_spremembe.POSLANO] = None
                self.objavi_naprave()
                p = povezava
                try:
                    p.poslji(json.dumps({"type": "trust.update", "payload": link_krog.krog().json()},
                                        ensure_ascii=False))
                except Exception:
                    pass
                prijavljen = str(tovor.get("device_id") or "")
                self._dostavi_klepet(prijavljen, povezava)
                kljuc = self.naprava_iz_kljuca(prijavljen)
                if kljuc and "chat" in (tovor.get("capabilities") or []):
                    self._dostavi_klepet(kljuc, povezava)
            if koda == link_viri.KODA:
                besedilo = link_viri.besedilo(link_viri.KODA, ime=self._ime_tega() or "Safeer Link")[1]
            else:
                besedilo = "" if status == "accepted" else "Prijava zavrnjena."
            return self._potrditev(id_sporocila, "cast", status, besedilo, koda)

        if tip == "cast.ping":
            return json.dumps({"id": id_sporocila, "type": "cast.pong"}, ensure_ascii=False)

        moj_id = self.id_povezave(povezava)
        if moj_id is None:
            # Vticnica brez prijave (npr. po zamenjavi povezave): odjemalec to prepozna in se vrne.
            return self._potrditev(id_sporocila, prostor, "rejected", "Naprava ni povezana.", "naprava_ni_povezana")

        if tip == link_spremembe.ZAHTEVA:
            # Odjemalec je izgubil nit seznama (vrzel ali dvom): naslednja objava mu da posnetek. Ne gre nikomur naprej.
            podatki = getattr(povezava, "podatki", None)
            if isinstance(podatki, dict):
                podatki[link_spremembe.POSLANO] = None
            self.objavi_naprave()
            return None

        # Sistemska sporocila posilja samo sredisce; prijavljena naprava jih ne sme podtakniti drugim napravam (PREGLED-136 #6).
        # Opomba: cast.ack posilja tudi prejemnik ob zavrnitvi/potrditvi cast.url (z `sender`); odjemalec pri ni_virov zahteva brez `sender`.
        if tip in SISTEMSKI_TIPI:
            return self._potrditev(id_sporocila, prostor, "rejected", "Sistemsko sporočilo pošilja samo središče.",
                                   "sistemsko")

        # Safeer Chat uporablja isto ze avtenticirano/podpisano sejo Linka. Meja je
        # bistveno nizja od splosne WebSocket meje, da klepet ne more izriniti nadzora.
        if tip == "chat.send":
            tovor = sporocilo.get("payload") if isinstance(sporocilo.get("payload"), dict) else {}
            besedilo = str(tovor.get("text") or tovor.get("besedilo") or "")
            if not besedilo or len(besedilo.encode("utf-8")) > 16 * 1024:
                return self._potrditev(id_sporocila, "chat", "rejected", "Sporočilo je prazno ali preveliko.", "meja")
        elif tip == "chat.list":
            tovor = sporocilo.get("payload") if isinstance(sporocilo.get("payload"), dict) else {}
            try:
                meja = int(tovor.get("limit") or 50)
            except (TypeError, ValueError):
                meja = 0
            if meja < 1 or meja > 200:
                return self._potrditev(id_sporocila, "chat", "rejected", "Neveljavna omejitev seznama.", "meja")

        cilj = str(sporocilo.get("target") or "")
        if cilj and cilj != "all":
            if cilj == moj_id:
                return self._potrditev(id_sporocila, prostor, "rejected", "Ista naprava.", "isti_naprava")
            naprava = self.najdi(cilj)
            if tip == "chat.send":
                return self._usmeri_klepet(sporocilo, id_sporocila, cilj, moj_id)
            if naprava is None or naprava.povezava is None:
                return self._potrditev(id_sporocila, prostor, "rejected", "Naprave ni na Safeer Linku.", "ni_naprave")
            if isinstance(naprava.povezava, _Namestnik) and self.zapri_tihe_sosede(naprava.povezava.sosed_id):
                # Naprava je v seznamu, pot do nje pa je mrtva: ukaz bi izginil brez odgovora. Povemo takoj.
                return self._potrditev(id_sporocila, prostor, "rejected", "Do naprave trenutno ni poti.", "ni_poti")
            self._oznaci_posiljatelja(sporocilo, moj_id)
            naprava.povezava.poslji(json.dumps(sporocilo, ensure_ascii=False))
            self._osvezi(moj_id)
            if tip.endswith(".result") or tip.endswith(".ack"):
                return None          # odgovorov in potrditev Hub ne potrjuje
            if prostor == "internet":
                # Tokovi Safeer Internet Gatewaya: potrditev za vsak kos bi podvojila promet in polnila vrsto
                # posiljatelja. Potrjujeta si napravi sami (internet.window); Hub javi samo zavrnitev.
                return None
            return self._potrditev(id_sporocila, prostor, "accepted")

        if tip == "trust.names":
            # Naprava ponudi imena iz svojega kroga; hub vzame samo imena znanih clanov z istim kljucem - in samo od
            # naprave, ki je clan kroga s kljucem (glej _sme_imenovati).
            tovor = sporocilo.get("payload")
            clani = tovor.get("clani") if isinstance(tovor, dict) else None
            kdo = self.naprava_iz_kljuca(moj_id)
            dovoljeni = {i: z for i, z in clani.items()
                         if self._sme_imenovati(kdo, self.naprava_iz_kljuca(str(i)))} if isinstance(clani, dict) else {}
            try:
                spremenjeno = bool(dovoljeni) and link_krog.krog().zdruzi_imena({"clani": dovoljeni})
            except Exception:
                spremenjeno = False
            if spremenjeno:
                self._po_spremembi_kroga()
            return self._potrditev(id_sporocila, "trust", "accepted")

        if tip == "trust.remove":
            # Naprava s polnim dostopom odstrani drugo, ne da bi sama vodila Link (lastnik 28. 12.; ista oblika kot
            # Android). Pravico da samo dokazan kljuc povezave, nikoli besedilo sporocila.
            tovor = sporocilo.get("payload")
            cilj = str((tovor if isinstance(tovor, dict) else {}).get("device_id") or "")
            koda = self._odstrani_na_prosnjo(moj_id, povezava, cilj)
            odgovor = json.loads(self._potrditev(id_sporocila, "trust", "rejected" if koda else "accepted", koda=koda))
            if not koda:
                # Dokaz izvedbe: staro sredisce neznano sporocilo razposlje in prav tako odgovori »accepted«.
                odgovor["removed"] = cilj
            return json.dumps(odgovor, ensure_ascii=False)

        if tip == "pair.invite":
            # Naprava v Linku (televizor, tablica) pokaze QR kodo za novo napravo: sredisce ustvari
            # skrivnost, naprava jo samo narise. Tako se lahko nova naprava pridruzi na katerikoli napravi.
            if self._povezava_umaknjena(moj_id, povezava):
                # Umik, ki ga sredisce se ni videlo (krog je spremenil drug del programa): umaknjena naprava ne vabi.
                # Povezava gre iz registra zdaj, zaprta pa po zavrnitvi (_na_sporocilo), da jo naprava se dobi.
                with self._zaklep:
                    n = self._naprave.get(moj_id)
                    if n is not None and n.povezava is povezava:
                        n.povezava = None
                try:
                    povezava.podatki["zapri_po_odgovoru"] = True
                except Exception:
                    pass
                self.preklici_umaknjene()
                self.objavi_naprave()
                return self._potrditev(id_sporocila, "pair", "rejected", "Naprava ni več v krogu zaupanja.", "umaknjen")
            tovor = sporocilo.get("payload") if isinstance(sporocilo.get("payload"), dict) else {}
            self.preklici_pridruzitev(str(tovor.get("preklici") or ""))
            podatki = getattr(povezava, "podatki", None) or {}
            qr_id, skrivnost = self.ustvari_pridruzitev(
                self._porok_povezave(povezava) if podatki.get("podpis") else "",
                (moj_id, str(podatki.get("stars") or ""), str(podatki.get("kljuc") or "") or self._kljuc_naprave(moj_id),
                 podatki.get("izdano") or 0.0))
            povezava = self.najdi(moj_id)
            if povezava is not None and povezava.povezava is not None:
                povezava.povezava.poslji(json.dumps({"id": str(int(self.ura() * 1000)), "type": "pair.invite.ok",
                                                     "payload": {"qr_id": qr_id, "secret": skrivnost, "fp": self.odtis,
                                                                 "address": self.naslov_za_qr,
                                                                 "expires_in_seconds": int(PIN_VELJA_S)}},
                                                    ensure_ascii=False))
            return self._potrditev(id_sporocila, "pair", "accepted")

        if tip == "pair.invite.cancel":
            tovor = sporocilo.get("payload") if isinstance(sporocilo.get("payload"), dict) else {}
            self.preklici_pridruzitev(str(tovor.get("qr_id") or ""))
            return self._potrditev(id_sporocila, "pair", "accepted")

        if tip == "pair.reject":
            tovor = sporocilo.get("payload")
            self.zavrni_seznanitev(str((tovor if isinstance(tovor, dict) else {}).get("pair_id") or ""))
            return self._potrditev(id_sporocila, "pair", "accepted")

        if tip == "apps.announce":
            tovor = sporocilo.get("payload")
            if isinstance(tovor, dict) and isinstance(tovor.get("apps"), dict):
                with self._zaklep:
                    naprava = self._naprave.get(moj_id)
                    if naprava is not None:
                        naprava.aplikacije = tovor["apps"]
                self.objavi_naprave()
            return self._potrditev(id_sporocila, "apps", "accepted")

        # Brez cilja (ali target=all): vsem drugim. Izjema sta stanje predvajanja in usklajevanje: nosita zasebno stanje
        # naprave, zato gresta samo napravam, ki jih navede izvor (`allow`) - gl. link_dostop.prejemniki.
        self._oznaci_posiljatelja(sporocilo, moj_id)
        smejo = self._prejemniki_oddaje(tip, sporocilo, moj_id)
        besedilo = json.dumps(sporocilo, ensure_ascii=False)
        for n in self.povezane():
            if n.id != moj_id and n.povezava is not None and (smejo is None or _jedro_naprave(n.id) in smejo):
                n.povezava.poslji(besedilo)
        self._osvezi(moj_id)
        if tip.endswith(".result") or tip.endswith(".ack"):
            return None
        return self._potrditev(id_sporocila, prostor, "accepted")

    def _prejemniki_oddaje(self, tip: str, sporocilo: dict, moj_id: str) -> Optional[set]:
        """Jedra naprav, ki smejo dobiti oddajo brez cilja; None = vse (oddaja ni zasebna). Polje `allow` je namenjeno
        srediscu in ne gre naprej."""
        zahteva = OMEJENE_ODDAJE.get(tip)
        if zahteva is None:
            return None
        navedeni = sporocilo.pop("allow", None)
        try:
            return link_dostop.prejemniki(navedeni, moj_id, zahteva)
        except Exception:  # noqa: BLE001 - brez zapisa samo izvor sam (varna stran)
            return {_jedro_naprave(moj_id)}

    def _osvezi(self, device_id: str) -> None:
        with self._zaklep:
            naprava = self._naprave.get(device_id)
            if naprava is not None:
                naprava.zadnjic = self.ura()

    # ------------------------------------------------------------------ stanje

    def zdravje(self) -> dict:
        povezane = self.povezane()
        return {"status": "ok", "protocol": RAZLICICA_PROTOKOLA,
                "receivers": len([n for n in povezane if n.vloga == "receiver"]),
                "senders": len([n for n in povezane if n.vloga != "receiver"]),
                "sync_peers": len([n for n in povezane if "sync" in n.zmoznosti]),
                "sync_categories": []}


# ---------------------------------------------------------------------- omrezje

class _BralnikGlav(socket.SocketIO):
    """Surovi bralnik povezave zahteve: med vrstico zahteve in glavami (obravnava._v_glavah) velja en skupni rok od
    prvega bajta (ROK_GLAV_S). Rok vticnika velja samo za vsak recv posebej - do prvega bajta ostane rok cakanja.
    Med branjem telesa JSON (obravnava._telo_do, glej _Obravnava._telo) velja skupni rok telesa."""

    def __init__(self, vticnik, obravnava) -> None:
        super().__init__(vticnik, "rb")
        self._obravnava = obravnava

    def readinto(self, b):
        h = self._obravnava
        if h._v_glavah:
            do = h._glave_do
            if do is None:
                n = super().readinto(b)
                if n:
                    h._glave_do = time.monotonic() + h.ROK_GLAV_S
                return n
        else:
            do = h._telo_do
            if do is None:
                return super().readinto(b)
        ostane = do - time.monotonic()
        if ostane <= 0:
            h._prepozno()
            raise TimeoutError("zahteva ni prisla v roku")
        vticnik = self._sock
        prej = vticnik.gettimeout()
        vticnik.settimeout(ostane if prej is None else min(prej, ostane))
        try:
            return super().readinto(b)
        except TimeoutError:
            if time.monotonic() >= do:
                h._prepozno()
            raise
        finally:
            try:
                vticnik.settimeout(prej)
            except OSError:
                pass


class _Obravnava(http.server.BaseHTTPRequestHandler):
    """Koncne tocke Huba. Namenoma jih je malo - vse drugo tece po WebSocketu."""

    protocol_version = "HTTP/1.1"
    server_version = "SafeerHub"
    sys_version = ""
    #: Skupni rok za vrstico zahteve in glave (glej _BralnikGlav); stanje velja za trenutno zahtevo.
    ROK_GLAV_S = ROK_GLAV_S
    _v_glavah = False
    _glave_do: Optional[float] = None
    _glave_prepozno = False
    #: Telo JSON (do 64 KiB) mora priti v toliko sekundah od zacetka branja. Prej je veljal samo rok tisine
    #: ROK_BRANJA_S za vsak recv: bajt na 59 s je nit drzal ~45 dni (pregled 19. 10. 2026). Oddaje datotek imajo
    #: samo rok tisine - trajajo lahko ure.
    ROK_TELESA_S = 30.0
    _telo_do: Optional[float] = None

    def _prepozno(self) -> None:
        """Zahteva po kapljicah (glave ali telo JSON) je presegla skupni rok."""
        self._glave_prepozno = True

    # Dnevnik vticnika bi ob vsaki zahtevi pisal v terminal; Safeer pise sam, kadar je kaj vredno.
    def log_message(self, *_a) -> None:
        pass

    #: Kako dolgo povezava keep-alive (HTTP/1.1) caka na naslednjo zahtevo. Prej brez roka: naprave Linka so odpirale
    #: nove povezave, stare pa so ostale odprte, vsaka s svojo nitjo - po 16 minutah 41 povezav z dveh naprav, po urah
    #: vec kot 1024 deskriptorjev in WebKit je ob odpiranju Sporocil koncal s SIGTRAP (lastnik, 16. 10. 2026).
    #: Rok velja samo za cakanje na zahtevo; obravnava (WebSocket, tok zaslona, datoteke) ima svoje roke kot prej.
    #: 17. 10. 2026 (zivi proces): naprave po zahtevi povezave ne zaprejo in je ne uporabijo vec - 120 s je drzalo
    #: ~40 mrtvih povezav hkrati; 10 s (lastnik) - odjemalec po roku odpre novo povezavo.
    ROK_CAKANJA_ZAHTEVE_S = os_deskriptorji.ROK_CAKANJA_ZAHTEVE_S   # lastnik 17. 10. 2026: 10 s
    #: Rok tisine med branjem telesa zahteve (JSON in oddaja datoteke): prej brez roka - naprava, ki je sredi
    #: oddaje izgubila omrezje, je za vedno drzala nit in deskriptor. Velja za tisino, ne za trajanje oddaje.
    ROK_BRANJA_S = 60.0

    def setup(self) -> None:
        super().setup()
        # Isti bralnik kot connection.makefile("rb"), le surovi del pozna skupni rok glav (_BralnikGlav).
        try:
            surovi = _BralnikGlav(self.connection, self)
            # Kot socket.makefile: vticnica se zares zapre sele z zadnjim bralnikom (zaprtje iz druge niti med branjem
            # ne sprosti stevilke deskriptorja) - stari bralnik spodaj steje enega manj.
            self.connection._io_refs += 1
        except Exception:  # noqa: BLE001 - nenavadna vticnica: bralnik brez roka glav, kot prej
            return
        stari = self.rfile
        self.rfile = io.BufferedReader(surovi, io.DEFAULT_BUFFER_SIZE)
        stari.close()

    def handle_one_request(self) -> None:
        try:
            self.connection.settimeout(self.ROK_CAKANJA_ZAHTEVE_S)
        except OSError:
            pass
        # Med cakanjem je povezava prosta: tiha se po roku zapre (os_deskriptorji).
        proste = getattr(self.server, "proste", None)
        if proste is not None:
            proste.caka(self.client_address[0] if self.client_address else "", self.connection)
        self._v_glavah, self._glave_do, self._glave_prepozno = True, None, False
        try:
            super().handle_one_request()
        finally:
            self._v_glavah = False
            if proste is not None:
                proste.dela(self.connection)
            if self._glave_prepozno:
                # Zahteva po kapljicah (slowloris): steje kot tipanje; ponavljanje vir zapre (core/link_obramba).
                self._sovrazno("tipanje")

    def parse_request(self) -> bool:
        proste = getattr(self.server, "proste", None)
        if proste is not None:
            proste.dela(self.connection)        # zahteva je prisla: povezava dela (WebSocket, tok) in ni odvecna
        # Glave beremo se z rokom cakanja in skupnim rokom glav (_BralnikGlav); po glavah velja rok streznika po
        # rokovanju (link_tls.RokovanjeVNiti), kot doslej.
        try:
            return super().parse_request()
        finally:
            self._v_glavah = False
            try:
                self.connection.settimeout(getattr(self.server, "rok_po_rokovanju", None))
            except OSError:
                pass

    # ------------------------------------------------------------------ pomozno
    @property
    def _hub(self) -> "Hub":
        return self.server.hub          # type: ignore[attr-defined]

    def _je_krajevni(self) -> bool:
        naslov = self.client_address[0] if self.client_address else ""
        return _je_krajevni_naslov(naslov)

    def _odgovori(self, koda: int, telo: dict) -> None:
        podatki = _json(telo)
        self.send_response(koda)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(podatki)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(podatki)
        except Exception:
            pass
        if koda >= 400:
            self._sovrazno(link_obramba.vrsta_napake(koda, str(telo.get("error_code") or telo.get("code") or "")))

    # ------------------------------------------------------------------ obramba
    def _vir(self) -> str:
        return self.client_address[0] if self.client_address else ""

    def _sovrazno(self, vrsta: str) -> None:
        """Sovrazen dogodek tega vira (core/link_obramba): zavrnjen podpis, tipanje poti, ugibanje kode ..."""
        obramba = getattr(self.server, "obramba", None)
        if obramba is not None and vrsta:
            obramba.dogodek(self._vir(), vrsta)

    def _zaupaj(self) -> None:
        """Vir se je izkazal kot clan kroga (veljaven podpis, vstopnica ali zeton)."""
        obramba = getattr(self.server, "obramba", None)
        if obramba is not None:
            obramba.zaupaj(self._vir())

    def _lastnik_zetona(self):
        """Naprava, ki ji pripada zeton v glavi (id, ime), ali None. Veljaven zeton pomeni zaupan vir."""
        lastnik = self._hub.naprava_zetona(self.headers.get("X-Safeer-Token") or "")
        if lastnik:
            self._zaupaj()
        return lastnik

    def _napaka(self, koda: int, sporocilo: str, oznaka: str) -> None:
        self._odgovori(koda, {"error": sporocilo, "error_code": oznaka, "detail": sporocilo, "code": oznaka})

    def _zaseden(self, razlog: str) -> None:
        """409: id je ze v krogu ali pa naprave brez dokaza kljuca ta clan ne more dodati (rabi_poroka). Koda je ista, ker
        starejsi odjemalci druge ne poznajo; `reason` in besedilo povesta, kaj je res."""
        besedilo = BESEDILO_RABI_POROKA if razlog == "rabi_poroka" else BESEDILO_ID_ZASEDEN
        self._odgovori(409, {"error": besedilo, "error_code": "id_zaseden", "detail": besedilo, "code": "id_zaseden",
                             "reason": razlog})

    def _telo(self) -> dict:
        if self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            return {}
        try:
            dolzina = int(self.headers.get("Content-Length") or 0)
        except Exception:
            self.close_connection = True
            return {}
        if dolzina <= 0 or dolzina > 64 * 1024:
            if dolzina < 0 or dolzina > 64 * 1024:
                self.close_connection = True
            return {}
        try:
            prej = self.connection.gettimeout()
            self.connection.settimeout(self.ROK_BRANJA_S)     # telo, ki ne pride, ne drzi niti za vedno
        except OSError:
            prej = None
        self._telo_do = time.monotonic() + self.ROK_TELESA_S    # in telo po kapljicah tudi ne (_BralnikGlav)
        try:
            telo = json.loads(self.rfile.read(dolzina).decode("utf-8"))
            return telo if isinstance(telo, dict) else {}
        except Exception:
            self.close_connection = True
            return {}
        finally:
            self._telo_do = None
            try:
                self.connection.settimeout(prej)
            except OSError:
                pass

    # ------------------------------------------------------------------ GET
    def do_GET(self) -> None:
        pot = urlparse(self.path).path
        if not self._je_krajevni():
            self._napaka(403, "Safeer Link deluje samo v krajevnem omrežju.", "samo_krajevno")
            return
        if pot == POT_WS:
            self._nadgradi()
            return
        if pot == "/cast/health":
            # Samo stevila, nikoli imena naprav: to je preverba, da tu res tece Safeer Hub.
            self._odgovori(200, self._hub.zdravje())
            return
        if self._je_pot_datotek(pot):
            self._datoteka(pot, samo_glava=False)
            return
        if pot.startswith(POT_PREVZEM):
            self._prevzem_datoteke(pot)
            return
        if pot == POT_NAMIZJE:
            self._namizje()
            return
        if pot.startswith(POT_ZASLON):
            self._gledalec_zaslona(pot)
            return
        if pot in ("/cast/devices", "/cast/trust/ring"):
            # Seznam naprav in krog zaupanja (kljuci, imena, kdo je koga dodal) dobijo samo prijavljene
            # naprave, po WebSocketu (cast.devices, trust.update). Po HTTP ju ta Hub ne daje nikomur:
            # zetonov za HTTP (se) ne izdaja, brez zetona pa ju ne da niti Hub na televizorju.
            self._napaka(401, "Naprava ni seznanjena.", "naprava_ni_seznanjena")
            return
        if pot in ("/cast/ticket", "/cast/pair/start", "/cast/pair/spake", "/cast/pair/finish",
                   "/cast/pair/cancel", "/cast/pair/sibling", "/cast/trust/enroll", "/cast/devices/leave",
                   "/cast/pair/qr/join", "/cast/pair/qr/invite", "/cast/pair/qr/invite/status",
                   "/cast/pair/qr/invite/cancel", "/cast/pair/qr/odprto",
                   "/cast/pair/qr/start", "/cast/pair/qr/info", "/cast/pair/qr/approve",
                   "/cast/pair/qr/status", "/cast/pair/qr/cancel", POT_BESEDILO, POT_ODDAJA, POT_PREIMENUJ,
                   POT_ZASLON_START, POT_ZASLON_STOP):
            # Pot obstaja, a ne kot GET. Po tem naprava loci Safeer Hub od poljubnega streznika.
            self._napaka(405, "Ta način za to pot ni dovoljen.", "metoda_ni_dovoljena")
            return
        self._napaka(404, "Ni te poti.", "ni_poti")

    def do_HEAD(self) -> None:
        pot = urlparse(self.path).path
        if self._je_krajevni() and self._je_pot_datotek(pot):
            self._datoteka(pot, samo_glava=True)
            return
        if self._je_krajevni() and pot == POT_ODDAJA:
            self._odmik_oddaje()
            return
        # HEAD nima telesa (HTTP/1.1).
        self.send_response(403 if not self._je_krajevni() else 404)
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()

    @staticmethod
    def _je_pot_datotek(pot: str) -> bool:
        """Pot streznika datotek pod /cast: /cast/d/, /cast/thumb/, /cast/m/, /cast/live/, /cast/kosi/."""
        if not pot.startswith("/cast/"):
            return False
        from core import link_datoteke
        return link_datoteke.je_pot_streznika(pot[5:])

    def _streznik_datotek(self, pot: str = ""):
        """Streznik datotek te naprave za zahtevo (tisti, ki pozna zeton) ali None; obrambi pove izid."""
        dobi = getattr(self.server, "datoteke", None)
        streznik = dobi() if callable(dobi) else None
        z = (self.headers.get("X-Safeer-Token") or "").strip()
        if isinstance(streznik, (list, tuple)):
            # Vec streznikov (npr. Windows: loceno za omejen dostop in za cel disk): tisti, ki pozna zeton.
            streznik = next((s for s in streznik if s is not None and s.zeton_velja(z)), None) or \
                next((s for s in streznik if s is not None), None)
        if streznik is None:
            self._napaka(404, "Ta naprava ne deli datotek.", "ni_datotek")
            return None
        if z and streznik.zeton_velja(z):
            self._zaupaj()
        elif not pot.startswith(POT_SLICICE) or _steje_zavrnjeno_slicico(self._vir()):
            self._sovrazno("brez_zaupanja")
        return streznik

    def _uredi_datoteko(self, pot: str) -> None:
        """POST /cast/d/<id>: urejanje datoteke prek Huba (Global Link) - isti zeton in ista pravila kot doma."""
        streznik = self._streznik_datotek()
        if streznik is None:
            return
        from core import link_datoteke
        self.close_connection = True
        link_datoteke.uredi_pot(self, streznik, pot[5:])

    def _datoteka(self, pot: str, samo_glava: bool) -> None:
        """Pot streznika datotek prek Huba (Global Link: rele pripelje samo do vrat Huba). Isti zeton in ista
        pravila kot doma (core/link_datoteke.postrezi_pot): datoteka, slicica, tok torrenta, sprotni tok."""
        streznik = self._streznik_datotek(pot)
        if streznik is None:
            return
        from core import link_datoteke
        link_datoteke.postrezi_pot(self, streznik, pot[5:], samo_glava)

    # ------------------------------------------------------------------ zaslon tega racunalnika prek Huba
    def _namizje(self) -> None:
        """GET /cast/desktop (Upgrade: safeer-desktop): slika zaslona TEGA racunalnika za gledalca, ki je zdoma.

        Po Global Linku rele pripelje samo do vrat Huba; do vrat seje zaslona (core/link_zaslon) zdoma ni poti.
        Gledalec zato pride sem z zetonom seje iz odgovora na `screen.start` (glava X-Safeer-Desktop). Po odgovoru
        101 povezavo prevzame seja zaslona: po njej tece isti pretok kot po neposredni povezavi (glava JSON,
        okvirji, vnos nazaj). Rele vidi samo sifrirane bajte - TLS je do tega Huba, s pripetim odtisom.
        """
        dobi = getattr(self.server, "zaslon", None)
        zaslon = dobi() if callable(dobi) else None
        zeton = (self.headers.get("X-Safeer-Desktop") or "").strip()
        if zaslon is None or not hasattr(zaslon, "prevzemi") or not zeton or not zaslon.caka(zeton):
            self._napaka(404, "Seje zaslona s tem žetonom ni.", "ni_seje")
            return
        if (self.headers.get("Upgrade") or "").strip().lower() != "safeer-desktop":
            self._napaka(400, "Manjka nadgradnja povezave.", "ni_nadgradnje")
            return
        self._zaupaj()
        try:
            self.wfile.write(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: safeer-desktop\r\n"
                             b"Connection: Upgrade\r\n\r\n")
            self.wfile.flush()
        except Exception:
            return
        self.close_connection = True          # po seji te povezave ni mogoce uporabiti znova
        zaslon.prevzemi(self.connection, zeton)

    # ------------------------------------------------------------------ deljenje: datoteka
    def _odmik_oddaje(self) -> None:
        """HEAD /cast/file?target=&sha256=&size=: koliko te datoteke ze imamo od prekinjene oddaje. Glava
        x-safeer-offset (0 = od zacetka) in x-safeer-resume: 1 (to sredisce nadaljevanje zna; starejse odgovori 404)."""
        lastnik = self._lastnik_zetona()
        q = parse_qs(urlparse(self.path).query)
        odmik = 0
        if lastnik:
            try:
                odmik = self._hub.deljenje.odmik(lastnik[0], (q.get("target") or [""])[0].strip()[:NAJVEC_IMENA],
                                                  (q.get("sha256") or [""])[0], int((q.get("size") or ["-1"])[0]))
            except ValueError:
                odmik = 0
        self.send_response(200 if lastnik else 401)
        self.send_header("x-safeer-offset", str(odmik))
        self.send_header("x-safeer-resume", "1")
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    @staticmethod
    def _zacetek_obsega(glava: str, velikost: int) -> int:
        """Range: bytes=N- (nadaljevanje prevzema) -> N; brez glave, z drugo obliko ali zunaj datoteke -> 0 (cela)."""
        glava = str(glava or "").strip().lower()
        if not glava.startswith("bytes=") or "," in glava:
            return 0
        zacetek, _, konec = glava[6:].partition("-")
        if konec.strip() or not zacetek.strip().isdigit():
            return 0
        n = int(zacetek)
        return n if 0 < n < velikost else 0

    def _prevzem_datoteke(self, pot: str) -> None:
        """GET /cast/file/<id>?k=<kljuc>: ciljna naprava prevzame datoteko, ki ji jo je napovedal share.file."""
        zaloga = self._hub.deljenje
        kljuc = (parse_qs(urlparse(self.path).query).get("k") or [""])[0]
        d = zaloga.najdi(pot[len(POT_PREVZEM):].split("/")[0], kljuc)
        if d is None:
            self._odgovori(404, link_hub_deljenje.napaka("Te datoteke ni.", "ni_datoteke"))
            return
        if not zaloga.zacni_prevzem():
            self._odgovori(503, link_hub_deljenje.napaka(link_hub_deljenje.BESEDILO_BREZ_VIROV, link_viri.KODA))
            return
        cela = False
        zacetek = self._zacetek_obsega(self.headers.get("Range") or "", d.velikost)
        try:
            with open(d.pot, "rb") as vhod:
                if zacetek:
                    # Cilj nadaljuje prekinjen prevzem (izpad Wi-Fi): samo se manjkajoci del.
                    vhod.seek(zacetek)
                    self.send_response(206)
                    self.send_header("Content-Range", "bytes %d-%d/%d" % (zacetek, d.velikost - 1, d.velikost))
                else:
                    self.send_response(200)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(d.velikost - zacetek))
                self.send_header("x-safeer-sha256", d.sha256)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                poslano = 0
                while True:
                    kos = vhod.read(link_hub_deljenje.KOS)
                    if not kos:
                        break
                    self.wfile.write(kos)
                    poslano += len(kos)
                self.wfile.flush()
                cela = zacetek + poslano == d.velikost
        except Exception:  # noqa: BLE001 - cilj je prekinil prevzem; datoteka pocaka na nov poskus
            self.close_connection = True
        finally:
            zaloga.koncaj_prevzem(d, cela)

    # ------------------------------------------------------------------ deljenje: zaslon
    def _zaslon_iz_poti(self, pot: str) -> tuple:
        """(zaslon ali None, del) za /cast/screen/<id>[/<del>]?k=<kljuc>; del je "" (tok okvirjev posiljatelja),
        "view", "stream", "state" ... ali "?" pri predolgi poti."""
        deli = pot[len(POT_ZASLON):].split("/")
        kljuc = (parse_qs(urlparse(self.path).query).get("k") or [""])[0]
        z = self._hub.zasloni.najdi(deli[0], kljuc) if deli[0] else None
        return z, ("" if len(deli) == 1 else deli[1] if len(deli) == 2 else "?")

    def _html(self, koda: int, besedilo: str) -> None:
        podatki = besedilo.encode("utf-8")
        self.send_response(koda)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(podatki)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(podatki)
        except Exception:
            pass

    def _gledalec_zaslona(self, pot: str) -> None:
        """GET /cast/screen/<id>/view|stream|state?k=<kljuc>: stran gledalca, tok MJPEG in stanje deljenja.
        Kljuc je iz share.screen; glave z zetonom gledalec ne more dodati (tece v spletnem pogledu)."""
        z, del_poti = self._zaslon_iz_poti(pot)
        if del_poti == "view":
            if z is None:
                self._html(404, link_hub_deljenje.STRAN_KONEC)
            else:
                self._html(200, link_hub_deljenje.stran_gledalca(z))
            return
        if del_poti == "":
            # Pot obstaja, a ne kot GET (tok okvirjev posiljatelja je POST).
            self._napaka(405, "Ta način za to pot ni dovoljen.", "metoda_ni_dovoljena")
            return
        if del_poti not in ("stream", "state"):
            self._napaka(404, "Ni te poti.", "ni_poti")
            return
        if z is None:
            self._odgovori(404, link_hub_deljenje.napaka("Tega deljenja ni.", "ni_zaslona"))
            return
        if del_poti == "state":
            self._odgovori(200, {"running": True, "frames": z.okvirjev})
            return
        zasloni = self._hub.zasloni
        g, koda = zasloni.dodaj_gledalca(z)
        if g is None:
            if koda == link_viri.KODA:
                self._odgovori(503, link_hub_deljenje.napaka(link_hub_deljenje.BESEDILO_BREZ_VIROV, koda))
            else:
                self._odgovori(404, link_hub_deljenje.napaka("Tega deljenja ni.", koda))
            return
        self.close_connection = True
        try:
            # Gledalec, ki ne bere, ne sme za vedno drzati niti: pisanje ima rok.
            self.connection.settimeout(link_hub_deljenje.BREZ_OKVIRJA_S)
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=" + link_hub_deljenje.MEJA_TOKA)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            while z.tece and not g.konec:
                okvir = g.naslednji(1.0)
                if okvir is not None:
                    self.wfile.write(link_hub_deljenje.del_toka(okvir))
            self.wfile.write(link_hub_deljenje.KONEC_TOKA)
        except Exception:  # noqa: BLE001 - gledalec je odsel
            pass
        finally:
            zasloni.odstrani_gledalca(z, g)

    def _tok_zaslona(self, pot: str) -> None:
        """POST /cast/screen/<id>?k=<kljuc>: tok okvirjev posiljatelja. Telo nima dolzine - tece, dokler deli."""
        self.close_connection = True          # po odgovoru te povezave ni mogoce uporabiti znova
        z, del_poti = self._zaslon_iz_poti(pot)
        if z is None or del_poti:
            self._odgovori(404, link_hub_deljenje.napaka("Tega deljenja ni.", "ni_zaslona"))
            return
        lastnik = self._lastnik_zetona()
        if not lastnik:
            self._odgovori(401, link_hub_deljenje.napaka("Naprava ni seznanjena.", "naprava_ni_seznanjena"))
            return
        if lastnik[0] != z.posiljatelj:
            # Okvirje sme potiskati samo naprava, ki je deljenje zacela.
            self._odgovori(403, link_hub_deljenje.napaka("To deljenje pripada drugi napravi.", "tuje_deljenje"))
            return
        try:
            self.connection.settimeout(link_hub_deljenje.BREZ_OKVIRJA_S)
        except Exception:
            pass
        okvirjev = self._hub.zasloni.sprejmi(z, self.rfile.read)
        if okvirjev < 0:
            self._odgovori(409, link_hub_deljenje.napaka("To deljenje tok okvirjev že ima.", "tok_ze_tece"))
            return
        # Po razlogu posiljatelj ve, da je deljenje koncalo sredisce (npr. nihce vec ne gleda) in da povezava ni padla.
        self._odgovori(200, {"koncano": True, "razlog": z.razlog, "okvirjev": okvirjev})
        self._izprazni_vhod()

    def _izprazni_vhod(self, najvec_s: float = 2.0) -> None:
        """Po odgovoru na tok brez dolzine posiljatelj se posilja. Ce povezavo zapremo z neprebranimi podatki, dobi
        RST in odgovora morda ne prebere - zato se kratek cas beremo in zavrzemo."""
        try:
            self.wfile.flush()
            self.connection.settimeout(0.5)
            konec = time.monotonic() + najvec_s
            while time.monotonic() < konec:
                if not self.rfile.read1(link_hub_deljenje.KOS):
                    break
        except Exception:
            pass

    def _zavrzi_telo(self) -> None:
        """Pred odgovorom z napako: majhno telo preberemo (odjemalec ga se posilja), pri velikem zapremo povezavo."""
        try:
            dolzina = int(self.headers.get("Content-Length") or 0)
        except Exception:
            dolzina = -1
        if dolzina < 0 or dolzina > NAJVEC_ZAVRZENEGA:
            self.close_connection = True
            return
        try:
            self.connection.settimeout(self.ROK_BRANJA_S)
            ostalo = dolzina
            while ostalo > 0:
                kos = self.rfile.read(min(link_hub_deljenje.KOS, ostalo))
                if not kos:
                    break
                ostalo -= len(kos)
        except Exception:
            self.close_connection = True

    def do_PUT(self) -> None:
        """PUT /cast/file?name=&target=: naprava odda datoteko za drugo napravo; cilju pove Hub (share.file)."""
        u = urlparse(self.path)
        if not self._je_krajevni():
            self._zavrzi_telo()
            self._napaka(403, "Safeer Link deluje samo v krajevnem omrežju.", "samo_krajevno")
            return
        if u.path != POT_ODDAJA:
            self._zavrzi_telo()
            self._napaka(404, "Ni te poti.", "ni_poti")
            return
        hub = self._hub
        lastnik = self._lastnik_zetona()
        if not lastnik:
            self._zavrzi_telo()
            self._odgovori(401, link_hub_deljenje.napaka("Naprava ni seznanjena.", "naprava_ni_seznanjena"))
            return
        posiljatelj, ime_posiljatelja = lastnik
        q = parse_qs(u.query)
        ime = link_hub_deljenje.varno_ime((q.get("name") or [""])[0])
        cilj = (q.get("target") or [""])[0].strip()[:NAJVEC_IMENA]
        try:
            dolzina = int(self.headers.get("Content-Length") or -1)
        except Exception:
            dolzina = -1
        zavrnjeno = hub.cilj_deljenja(cilj, posiljatelj, datoteka=True) if cilj else None
        if zavrnjeno is not None:
            self._zavrzi_telo()
            self._odgovori(zavrnjeno[0], link_hub_deljenje.napaka(zavrnjeno[1], zavrnjeno[2]))
            return
        vnaprej = hub.deljenje.preveri(ime, cilj, dolzina)
        if vnaprej is not None:
            self._zavrzi_telo()
            self._odgovori(vnaprej[0], vnaprej[1])
            return
        # Nadaljevanje oddaje: x-safeer-size (cela datoteka) in x-safeer-offset (od kod); brez njiju kot prej.
        try:
            skupaj = int(self.headers.get("x-safeer-size")) if self.headers.get("x-safeer-size") else None
            odmik = int(self.headers.get("x-safeer-offset") or 0)
        except ValueError:
            skupaj, odmik = None, 0
        try:
            self.connection.settimeout(self.ROK_BRANJA_S)
        except OSError:
            pass
        koda, odgovor, d = hub.deljenje.sprejmi(self.rfile, dolzina, ime, cilj, posiljatelj,
                                               self.headers.get("x-safeer-sha256") or "", skupaj=skupaj,
                                               odmik=odmik if skupaj is not None else 0,
                                               mapa=(q.get("dir") or [""])[0])
        if d is None:
            self.close_connection = True      # telo morda ni prebrano do konca
        else:
            # Ce je cilj medtem odsel, datoteka pocaka na Hubu (eno uro); posiljatelj je svoje opravil.
            hub.posreduj_deljenje("share.file", posiljatelj, cilj, d.tovor(), ime_posiljatelja)
        self._odgovori(koda, odgovor)

    # ------------------------------------------------------------------ POST
    def do_POST(self) -> None:
        pot = urlparse(self.path).path
        if not self._je_krajevni():
            self._napaka(403, "Safeer Link deluje samo v krajevnem omrežju.", "samo_krajevno")
            return
        if pot.startswith(POT_DATOTEKE):
            self._uredi_datoteko(pot)
            return
        if pot.startswith("/cast/popravek/"):
            # Teamwork prek Huba (Global Link): shranitev datoteke z naprave, ki jo ureja (core/link_teamwork).
            streznik = self._streznik_datotek()
            if streznik is None:
                return
            from core import link_datoteke
            from urllib.parse import unquote
            link_datoteke.sprejmi_popravek(self, streznik, unquote(pot[len("/cast/popravek/"):]))
            return
        if pot == POT_PREIMENUJ:
            telo = self._telo()
            koda, odgovor = self._hub.preimenuj_napravo(self.headers.get("X-Safeer-Token") or "",
                                                        str(telo.get("device_id") or ""), str(telo.get("name") or ""))
            self._odgovori(koda, odgovor)
            return
        if pot == POT_BESEDILO:
            telo = self._telo()
            koda, odgovor = self._hub.deli_besedilo(self.headers.get("X-Safeer-Token") or "",
                                                    str(telo.get("target") or ""), str(telo.get("text") or ""))
            self._odgovori(koda, odgovor)
            return
        if pot == POT_ZASLON_START:
            telo = self._telo()
            koda, odgovor = self._hub.zacni_zaslon(self.headers.get("X-Safeer-Token") or "", str(telo.get("target") or ""))
            self._odgovori(koda, odgovor)
            return
        if pot == POT_ZASLON_STOP:
            telo = self._telo()
            koda, odgovor = self._hub.koncaj_zaslon(self.headers.get("X-Safeer-Token") or "", str(telo.get("id") or ""))
            self._odgovori(koda, odgovor)
            return
        if pot.startswith(POT_ZASLON):
            self._tok_zaslona(pot)
            return
        if pot == "/cast/auth/challenge":
            telo = self._telo()
            try:
                clan = link_krog.krog().clan_za_id(str(telo.get("device_id") or "").strip())
            except Exception:
                clan = None
            if not clan:
                # Kot HubUsmerjevalnik: 401 pove napravi, da jo vodimo pod drugim id-jem (alias) ali z zetonom.
                self._napaka(401, "Naprava ni v krogu zaupanja.", "naprava_ni_v_krogu")
                return
            izziv = self._hub.izziv(str(telo.get("device_id") or ""), self._vir())
            if izziv is None:
                self._napaka(429, "Preveč prijav; poskusite čez nekaj minut.", "prevec_prijav")
                return
            self._odgovori(200, izziv)
            return
        if pot == "/cast/auth/ticket":
            telo = self._telo()
            odgovor = self._hub.vstopnica_s_podpisom(
                str(telo.get("device_id") or ""), str(telo.get("nonce") or ""),
                str(telo.get("signature") or ""), str(telo.get("name") or ""),
                str(telo.get("platform") or ""))
            if odgovor is None:
                # 401 pomeni: te naprave (s tem kljucem) v krogu nimamo. Odjemalec to razume.
                self._napaka(401, "Naprave ni v krogu zaupanja.", "ni_v_krogu")
                return
            self._zaupaj()
            self._odgovori(200, odgovor)
            return
        if pot == "/cast/ticket":
            # Samo zeton iz seznanitve na tem hubu (prva prijava nove naprave); sicer podpis.
            odgovor = self._hub.vstopnica_z_zetonom(self.headers.get("X-Safeer-Token") or "")
            if odgovor is None:
                self._napaka(401, "Naprava ni seznanjena.", "naprava_ni_seznanjena")
                return
            self._zaupaj()
            self._odgovori(200, odgovor)
            return
        if pot == "/cast/pair/sibling":
            telo = self._telo()
            zeton, napaka = self._hub.sorodni_zeton(
                self.headers.get("X-Safeer-Token") or "", str(telo.get("device_id") or ""),
                str(telo.get("name") or ""))
            if zeton is None:
                kodi = {"naprava_ni_seznanjena": 401, "manjka_device_id": 400, "ni_sorodnik": 403}
                self._napaka(kodi.get(napaka or "", 400), "Sorodne naprave ni mogoče povezati.", napaka or "napaka")
                return
            self._odgovori(200, {"token": zeton, "hub_id": IDENTITETA_HUBA, "fp": self._hub.odtis})
            return
        if pot == "/cast/devices/leave":
            idji = self._hub.odidi(self.headers.get("X-Safeer-Token") or "", self._telo().get("umiki"))
            if idji is None:
                self._napaka(401, "Naprava ni seznanjena.", "naprava_ni_seznanjena")
                return
            if not idji:                          # naprava ostaja v krogu (umik zavrnjen); enako kot sredisce na Androidu
                self._napaka(409, "Naprava ostaja v krogu zaupanja.", "umik_zavrnjen")
                return
            self._odgovori(200, {"left": True, "count": len(idji)})
            return
        if pot == "/cast/trust/enroll":
            telo = self._telo()
            odgovor, napaka = self._hub.vpisi_v_krog(self.headers.get("X-Safeer-Token") or "", str(telo.get("pubkey") or ""),
                                                   str(telo.get("name") or ""), str(telo.get("platform") or ""),
                                                   str(telo.get("proof") or ""), str(telo.get("device_id") or ""))
            if odgovor is None:
                if napaka == "naprava_ni_seznanjena":
                    self._napaka(401, "Naprava ni seznanjena.", napaka)
                elif napaka == "kljuc_ni_dokazan":
                    self._napaka(403, "Napravo s tem ID-jem lahko doda samo naprava s polnim dostopom.", napaka)
                elif napaka == "umaknjen":
                    self._napaka(403, "Umaknjeno napravo lahko vrne samo naprava s polnim dostopom.", napaka)
                elif napaka == "id_zaseden":
                    self._napaka(409, "Pod tem imenom naprave je v krogu že drug ključ.", napaka)
                else:
                    self._napaka(400, "Manjka ali neveljaven javni ključ.", napaka)
                return
            self._odgovori(200, odgovor)
            return
        if pot == "/cast/pair/qr/odprto":
            # Ali ta naprava ravno kaze 6-mestno kodo: naprava, kamor jo uporabnik vtipka, po tem izbere
            # pravo sredisce (z Link Mesh ima Hub vsaka naprava). Koda sama ne gre po omrezju.
            self._odgovori(200, {"open": self._hub.ima_odprto_kodo()})
            return
        if pot == "/cast/pair/qr/join":
            telo = self._telo()
            zeton, napaka = self._hub.pridruzi(str(telo.get("qr_id") or ""), str(telo.get("secret") or ""),
                                               str(telo.get("device_id") or ""), str(telo.get("name") or ""),
                                               str(telo.get("pubkey") or ""), str(telo.get("proof") or ""),
                                               self.client_address[0] if self.client_address else "")
            if zeton is None:
                if napaka in ("id_zaseden", "rabi_poroka"):     # razlika pove, ali je id v krogu: oboje steje
                    self._sovrazno("seznanitev")      # zavrnjena pridruzitev steje kot poskus (kot napacna skrivnost)
                    self._zaseden(napaka)
                    return
                koda = 429 if napaka == "prevec_poskusov" else 400 if napaka == "manjka_device_id" else 404
                self._napaka(koda, "Koda ni veljavna." if koda != 400 else "Manjka device_id.", napaka or "qr_ne_obstaja")
                return
            self._odgovori(200, {"approved": True, "token": zeton, "hub_id": IDENTITETA_HUBA, "fp": self._hub.odtis})
            return
        if pot in ("/cast/pair/qr/invite", "/cast/pair/qr/invite/status", "/cast/pair/qr/invite/cancel"):
            if not self._lastnik_zetona():
                self._napaka(401, "Naprava ni seznanjena.", "naprava_ni_seznanjena")
                return
            telo = self._telo()
            qr_id = str(telo.get("qr_id") or "").strip()
            if pot == "/cast/pair/qr/invite":
                if qr_id:
                    self._hub.preklici_pridruzitev(qr_id)
                zeton = self.headers.get("X-Safeer-Token") or ""
                zapis = self._hub._zapis_zetona(zeton)
                if zapis is None:       # umik med preverbo zgoraj in izdajo vabila
                    self._napaka(401, "Naprava ni seznanjena.", "naprava_ni_seznanjena")
                    return
                nov_id, skrivnost = self._hub.ustvari_pridruzitev(
                    self._hub.porok_zetona(zeton),
                    (zapis[0], zapis[3], zapis[5] or self._hub._kljuc_naprave(zapis[0]), zapis[2]))
                pin = self._hub.pin_pridruzitve(nov_id)
                # address: naslov sredisca v domacem omrezju. Naprava, ki vabi, se nanj lahko poveze
                # prek 127.0.0.1 (svoj Hub) - tega naslova nova naprava ne sme dobiti v QR kodi.
                self._odgovori(200, {"qr_id": nov_id, "secret": skrivnost, "fp": self._hub.odtis,
                                     "pin": pin, "code": pin, "address": self._hub.naslov_za_qr,
                                     "expires_in_seconds": int(PIN_VELJA_S), "web_port": 0})
                return
            if pot.endswith("/status"):
                self._odgovori(200, self._hub.stanje_pridruzitve(qr_id))
                return
            self._hub.preklici_pridruzitev(qr_id)
            self._odgovori(200, {"cancelled": True})
            return
        if pot == "/cast/pair/qr/start":
            telo = self._telo()
            device_id = str(telo.get("device_id") or "").strip()[:NAJVEC_IMENA]
            if not device_id:
                self._napaka(400, "Manjka device_id.", "manjka_device_id")
                return
            qr_id, napaka = self._hub.zacni_qr(device_id, str(telo.get("name") or ""),
                                              str(telo.get("platform") or ""),
                                              str(telo.get("secret_sha256") or ""),
                                              str(telo.get("poll_secret") or ""),
                                              str(telo.get("pake_pb") or ""),
                                              str(telo.get("pubkey") or ""), str(telo.get("proof") or ""))
            if not qr_id:
                if napaka == "id_zaseden":
                    self._sovrazno("seznanitev")      # kot uspesen zacetek: preverjanje clanstva ni brezplacno
                    self._zaseden(napaka)
                    return
                koda = 429 if napaka == "prevec_prijav" else 400
                self._napaka(koda, "Prijava ni mogoča.", napaka or "napaka")
                return
            self._sovrazno("seznanitev")
            self._odgovori(200, {
                "qr_id": qr_id,
                "hub_id": IDENTITETA_HUBA,
                "fp": self._hub.odtis,
                # Naslov v domacem omrezju (kot pri vabilu): naprava, ki se prijavlja na lastni Hub (127.0.0.1),
                # ga da v QR - sicer bi telefon iskal sredisce na samem sebi (»Safeer Link se ne oglasi«).
                "address": self._hub.naslov_za_qr,
                "expires_in_seconds": int(PIN_VELJA_S)
            })
            return
        if pot in ("/cast/pair/qr/info", "/cast/pair/qr/approve"):
            odobril = self._lastnik_zetona()
            telo = self._telo()
            qr_id = str(telo.get("qr_id") or "").strip()
            skrivnost = str(telo.get("secret") or "").strip()
            clan = None
            if not odobril and telo.get("signature"):
                # Clan kroga brez zetona tega sredisca (telefon, ki gosti svojega): dokaze se s kljucem.
                clan = self._hub.odobritelj_s_podpisom(
                    str(telo.get("device_id") or ""), str(telo.get("nonce") or ""), str(telo.get("signature") or ""),
                    pot.rsplit("/", 1)[1], qr_id)
                if clan:
                    self._zaupaj()
            if not odobril and not clan:
                self._napaka(401, "Naprava ni seznanjena.", "naprava_ni_seznanjena")
                return
            # Brez qr_id: clan Linka je vpisal 6-mestno kodo naprave, ki se prijavlja (glej Hub._qr_po_kodi).
            if not skrivnost or not qr_id and not (len(skrivnost) == 6 and skrivnost.isdigit()):
                self._napaka(400, "Koda ne obstaja.", "qr_ne_obstaja")
                return
            if pot.endswith("/info"):
                podatki, napaka = self._hub.qr_podatki(qr_id, skrivnost)
            else:
                podatki, napaka = self._hub.odobri_qr(
                    qr_id, skrivnost, (odobril or clan)[0],
                    clan[1] if clan else self._hub.porok_zetona(self.headers.get("X-Safeer-Token") or ""),
                    samo_porok=bool(clan))       # s podpisom doda napravo samo clan s polnim dostopom
            if not podatki:
                if napaka in ("id_zaseden", "rabi_poroka"):
                    self._zaseden(napaka)
                    return
                koda = 429 if napaka == "prevec_poskusov" else 404
                self._napaka(koda, "Koda ne velja več.", napaka or "qr_ne_obstaja")
                return
            if pot.endswith("/approve"):
                podatki["approved"] = True
            self._odgovori(200, podatki)
            return
        if pot == "/cast/pair/qr/status":
            telo = self._telo()
            stanje, zeton, dokaz = self._hub.prevzemi_qr_z_dokazom(str(telo.get("qr_id") or ""),
                                                                   str(telo.get("device_id") or ""),
                                                                   str(telo.get("poll_secret") or ""))
            if stanje == "qr_ne_obstaja":
                self._napaka(404, "Koda ne obstaja več.", "qr_ne_obstaja")
                return
            izid = {"approved": bool(zeton)}
            if stanje == "caka":
                izziv = self._hub.qr_izziv(str(telo.get("qr_id") or ""), str(telo.get("device_id") or ""),
                                           str(telo.get("poll_secret") or ""), str(telo.get("pake_cb") or "")[:128])
                if izziv:
                    izid["pake_pa"], izid["pake_ca"] = izziv[0].hex(), izziv[1].hex()
            if zeton:
                izid["token"] = zeton
                izid["hub_id"] = IDENTITETA_HUBA
                izid["fp"] = self._hub.odtis
                if dokaz:
                    izid["qr_dokaz"] = dokaz
            self._odgovori(200, izid)
            return
        if pot == "/cast/pair/qr/cancel":
            telo = self._telo()
            ok = self._hub.preklici_qr(str(telo.get("qr_id") or ""),
                                       str(telo.get("device_id") or ""),
                                       str(telo.get("poll_secret") or ""))
            self._odgovori(200, {"cancelled": ok})
            return
        if pot in ("/cast/pair/start", "/cast/pair/spake", "/cast/pair/finish", "/cast/pair/cancel"):
            self._seznanitev(pot, self._telo())
            return
        self._napaka(404, "Ni te poti.", "ni_poti")

    def _seznanitev(self, pot: str, telo: dict) -> None:
        """Seznanitev s kodo: iste poti, polja in napake kot HubHttp.odgovoriSeznanitev na Androidu."""
        pair_id = str(telo.get("pair_id") or "").strip()
        device_id = str(telo.get("device_id") or "").strip()[:NAJVEC_IMENA]
        if pot == "/cast/pair/start":
            if not device_id:
                self._napaka(400, "Manjka device_id.", "manjka_device_id")
                return
            naslov = self.client_address[0] if self.client_address else ""
            odgovor = self._hub.zacni_seznanitev(device_id, str(telo.get("name") or ""), naslov)
            if odgovor is None:
                self._napaka(429, "Preveč čakajočih prijav; poskusite čez nekaj minut.", "prevec_prijav")
                return
            if odgovor.get("napaka") == "seznanitev_zaprta":
                self._napaka(429, BESEDILO_KODA_ZAPRTA, "seznanitev_zaprta")
                return
            if odgovor.get("napaka") == "id_zaseden":
                # Steje kot vsak zacetek: sicer bi kdorkoli v omrezju brez meje preverjal, kateri id-ji so v krogu.
                self._sovrazno("zacetek_seznanitve")
                self._zaseden("id_zaseden")
                return
            # Vsak zacetek uporabniku pokaze obvestilo s kodo: cetrti v minuti vir zapre.
            self._sovrazno("zacetek_seznanitve")
            self._odgovori(200, odgovor)
            return
        if not pair_id or not device_id:
            self._napaka(400, "Manjka pair_id ali device_id.", "manjka_pair_id")
            return
        if pot == "/cast/pair/cancel":
            self._odgovori(200, {"cancelled": self._hub.preklici_seznanitev(pair_id, device_id)})
            return
        polje = "pb" if pot == "/cast/pair/spake" else "cb"
        try:
            podatki = bytes.fromhex(str(telo.get(polje) or "").strip())
        except ValueError:
            podatki = b""
        if not podatki:
            self._napaka(400, "Manjka pair_id, device_id ali %s." % polje, "manjka_" + polje)
            return
        sporocila = {"prevec_poskusov": (429, "Preveč poskusov. Začnite znova."),
                     "prijava_ne_obstaja": (404, "Prijava je potekla. Začnite znova."),
                     "neveljavna_tocka": (400, "Neveljavno sporočilo."),
                     "napacna_koda": (401, "Koda ni pravilna."),
                     "seznanitev_zaprta": (429, BESEDILO_KODA_ZAPRTA),
                     "manjka_korak": (409, "Najprej pošljite pb.")}
        if pot == "/cast/pair/spake":
            pa, ca, napaka = self._hub.spake_korak1(pair_id, device_id, podatki)
            if pa is None:
                koda, besedilo = sporocila.get(napaka or "", (409, "Seznanitev ni mogoča."))
                self._napaka(koda, besedilo, napaka or "seznanitev_ni_mogoca")
                return
            # Odgovor napravi pove, ali je njena koda prava (potrditev sredisca): vsak krog je poskus kode.
            self._sovrazno("poskus_kode")
            self._odgovori(200, {"pa": pa.hex(), "ca": ca.hex()})
            return
        zeton, napaka = self._hub.spake_korak2(pair_id, device_id, podatki, str(telo.get("pubkey") or ""),
                                                     str(telo.get("proof") or ""))
        if napaka in ("id_zaseden", "rabi_poroka"):
            self._zaseden(napaka)
            return
        if zeton is None:
            koda, besedilo = sporocila.get(napaka or "", (409, "Seznanitev ni mogoča."))
            self._napaka(koda, besedilo, napaka or "seznanitev_ni_mogoca")
            return
        self._odgovori(200, {"approved": True, "token": zeton})

    # ------------------------------------------------------------------ WebSocket
    def _nadgradi(self) -> None:
        glave = {k: v for k, v in self.headers.items()}
        if not link_ws.je_nadgradnja(glave):
            self._napaka(400, "Manjka nadgradnja na WebSocket.", "ni_nadgradnje")
            return
        vstopnica = (parse_qs(urlparse(self.path).query).get("ticket") or [""])[0]
        zapis = self._hub.porabi_vstopnico_zapis(vstopnica)
        if not zapis:
            self._napaka(401, "Neveljavna ali potekla vstopnica.", "ni_vstopnice")
            return
        device_id, s_podpisom, izdano, stars, kljuc = zapis
        self._zaupaj()
        try:
            self.wfile.write(link_ws.odgovor_rokovanja(link_ws.kljuc_iz_glav(glave)))
            self.wfile.flush()
        except Exception:
            return
        self.close_connection = True
        vticnik = self.connection
        try:
            vticnik.settimeout(link_ws.PING_VSAKIH_S)
        except Exception:
            pass
        hub = self._hub
        povezava = link_ws.Povezava(
            vticnik, self.client_address[0] if self.client_address else "",
            ob_sporocilu=lambda p, s: _na_sporocilo(hub, p, s),
            ob_koncu=hub.odklopi)
        # Vstopnica je vezana na en id: prijava z drugim id-jem se zavrne (glej registriraj).
        povezava.podatki["id"] = device_id
        povezava.podatki["podpis"] = s_podpisom
        # Cas dokaza in naprava, ki je izdala zeton sorodnika: po njiju se povezava zapre ob poznejsem umiku iz kroga.
        povezava.podatki["izdano"] = izdano
        povezava.podatki["stars"] = stars
        povezava.podatki["kljuc"] = kljuc
        povezava.zanka_branja()


def _na_sporocilo(hub: "Hub", povezava, surovo: str) -> None:
    odgovor = hub.obdelaj(povezava, surovo)
    if odgovor:
        povezava.poslji(odgovor)
    if getattr(povezava, "podatki", {}).get("zapri_po_odgovoru"):
        povezava.zapri(1008, "zavrnjeno")


def _je_krajevni_naslov(naslov: str) -> bool:
    """Ali je naslov iz domacega omrezja? Hub se ne pogovarja z internetom."""
    if not naslov:
        return False
    if naslov.lower().startswith("::ffff:"):
        naslov = naslov[7:]
    if naslov in ("127.0.0.1", "::1", "localhost"):
        return True
    deli = naslov.split(".")
    if len(deli) == 4 and all(d.isdigit() for d in deli):
        a, b = int(deli[0]), int(deli[1])
        if a == 10:
            return True
        if a == 192 and b == 168:
            return True
        if a == 172 and 16 <= b <= 31:
            return True
        if a == 169 and b == 254:
            return True
        return False
    # IPv6 krajevno omrezje: fe80::/10 (link-local), fc00::/7 (unique local) in ::1 (loopback);
    # brez ip.is_private, ki v Pythonu sprejme tudi 2002::/16 (6to4), 2001::/32 (Teredo) in :: (PREGLED-137 #7).
    import ipaddress
    try:
        ip = ipaddress.ip_address(naslov.split("%", 1)[0])
        return isinstance(ip, ipaddress.IPv6Address) and (
            ip.is_link_local or ip.is_loopback or ip in ipaddress.IPv6Network("fc00::/7")
        )
    except ValueError:
        return False


def besedilo_kode(ime: str, koda: str, slovensko: bool) -> tuple:
    """(naslov, besedilo) obvestila s kodo za novo napravo - loceno, da je preizkusljivo."""
    ime = " ".join(str(ime or "").split())[:40]
    if slovensko:
        return ("Safeer Link: nova naprava", "%s se želi povezati. Vpiši kodo %s %s" % (ime, koda[:3], koda[3:]))
    return ("Safeer Link: new device", "%s wants to connect. Enter the code %s %s" % (ime, koda[:3], koda[3:]))


#: Program z oknom (Safeer OS za Windows) se tu prijavi, da kodo nove naprave pokaze sam: fn(ime, koda).
POSLUSALCI_KODE: List[Callable[[str, str], None]] = []
#: Jezik obvestil, kadar ga doloca program (Safeer OS za Windows ima svoj jezik vmesnika): "sl", "en" ...;
#: None = jezik seje oziroma sistema.
JEZIK_OBVESTIL: Optional[str] = None


def _obvestilo_kode(ime: str, koda: str) -> None:
    """Koda za novo napravo tudi na racunalniku (Link je lahko brez televizorja): najprej v odprtih oknih programa
    (poslusalci), nato obvestilo namizja."""
    for poslusalec in list(POSLUSALCI_KODE):
        try:
            poslusalec(ime, koda)
        except Exception:
            pass
    _obvestilo(*besedilo_kode(ime, koda, _slovensko()), cas_ms=int(PIN_VELJA_S * 1000))


def _slovensko() -> bool:
    """Jezik obvestil: ki ga je nastavil program (JEZIK_OBVESTIL), sicer jezik seje po istem vrstnem redu kot Control
    (LANGUAGE, LC_ALL, LC_MESSAGES, LANG), na Windows jezik prikaza."""
    if JEZIK_OBVESTIL:
        return str(JEZIK_OBVESTIL).strip().lower().startswith("sl")
    for kljuc in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        vrednost = (os.environ.get(kljuc) or "").strip().lower()
        if vrednost and vrednost not in ("c", "posix"):
            return vrednost.startswith("sl")
    if sys.platform == "win32":
        try:
            import ctypes
            # Primarni jezik prikaza Windows: spodnjih 10 bitov oznake jezika; 0x24 = slovenscina.
            return (int(ctypes.windll.kernel32.GetUserDefaultUILanguage()) & 0x3FF) == 0x24
        except Exception:
            return False
    return False


def _obvestilo_windows(naslov: str, besedilo: str) -> bool:
    """Obvestilo v kotu zaslona na Windows (PowerShell, brez dodatnih modulov). Besedilo gre v okolje, ne v ukaz."""
    import subprocess
    from xml.sax.saxutils import escape
    xml = ("<toast duration='long'><visual><binding template='ToastGeneric'><text>%s</text><text>%s</text>"
           "</binding></visual></toast>") % (escape(naslov), escape(besedilo))
    skripta = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null;"
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime] | Out-Null;"
        "$x = New-Object Windows.Data.Xml.Dom.XmlDocument; $x.LoadXml($env:SAFEER_TOAST);"
        "$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe';"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show("
        "[Windows.UI.Notifications.ToastNotification]::new($x))"
    )
    import shutil
    exe = shutil.which("powershell")             # polna pot, ne ime iz PATH ob zagonu (Suricode 16. 12. 2026)
    if not exe:
        return False
    try:
        subprocess.Popen([exe, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", skripta],
                         env=dict(os.environ, SAFEER_TOAST=xml), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return True
    except Exception:
        return False


def _obvestilo(naslov: str, besedilo: str, cas_ms: int = 15000, dejanja: Optional[list] = None) -> None:
    """Obvestilo namizja; sredisce tece v ozadju, uporabnik drugace ne izve. Ne caka nanj.

    `dejanja`: [(kljuc, napis, klic)] - gumbi. Na Linuxu ena pot obvestil Safeerja (core/obvestila.py)."""
    if sys.platform == "win32":
        threading.Thread(target=_obvestilo_windows, args=(naslov, besedilo), name="safeer-obvestilo", daemon=True).start()
        return
    from core import obvestila
    obvestila.poslji(naslov, besedilo, gumbi=dejanja, cas_ms=cas_ms, prioriteta="high" if dejanja else "normal")


def _obvesti_o_virih(razlog: str, kje: str, zavrnjenih: int) -> None:
    """Clan kroga ni bil sprejet, ker racunalniku zmanjkuje virov (core/link_viri.py): uporabnik to izve v svojem
    jeziku (najvec enkrat na link_viri.OBVESTILO_VSAKIH_S), ne ugiba, zakaj se naprava ne poveze."""
    _obvestilo(*link_viri.besedilo(razlog, n=zavrnjenih), cas_ms=30000)


def besedilo_zapore(vir: str, trajanje_s: float, razlog: str, slovensko: bool, ime: str = "") -> tuple:
    """(naslov, besedilo) obvestila ob zapori vira - loceno, da je preizkusljivo. `ime`: naprava, ki jo sredisce pozna
    s tega naslova - potem je to najbrz uporabnikova naprava s pokvarjeno prijavo, ne tujec."""
    minut = max(1, int(round(trajanje_s / 60.0)))
    ime = " ".join(str(ime or "").split())[:40]
    if ime:
        if slovensko:
            return ("Safeer Link: naprava ustavljena",
                    "»%s« (%s) se prijavlja narobe. Za %d min je ne poslušam. Če je tvoja, jo potem v Safeer Linku poveži znova."
                    % (ime, vir, minut))
        return ("Safeer Link: device stopped",
                "\u201c%s\u201d (%s) keeps signing in incorrectly. I will not listen to it for %d min. If it is yours, connect it again in Safeer Link afterwards."
                % (ime, vir, minut))
    if slovensko:
        kaj = {"seznanitev": "je ugibala kodo za povezavo", "zacetek_seznanitve": "se je vsiljevala v Safeer Link",
               "poskus_kode": "je ugibala kodo za povezavo",
               "brez_zaupanja": "se je prijavljala brez dovoljenja",
               "povezava": "je odpirala preveč povezav", "rokovanje": "je tipala vrata Safeer Linka",
               "tipanje": "je tipala po Safeer Linku", "okvir": "je pošiljala pokvarjena sporočila"}.get(razlog, "se je vedla sumljivo")
        return ("Safeer Link: naprava ustavljena",
                "Naprava z naslova %s %s. Za %d min je ne poslušam več. Tvoje naprave delajo naprej." % (vir, kaj, minut))
    kaj = {"seznanitev": "was guessing the pairing code", "zacetek_seznanitve": "kept asking to join Safeer Link",
           "poskus_kode": "was guessing the pairing code",
           "brez_zaupanja": "kept signing in without permission",
           "povezava": "was opening too many connections", "rokovanje": "was probing the Safeer Link port",
           "tipanje": "was probing Safeer Link", "okvir": "was sending broken messages"}.get(razlog, "behaved suspiciously")
    return ("Safeer Link: device stopped",
            "The device at %s %s. I will not listen to it for %d min. Your devices keep working." % (vir, kaj, minut))


def _trajanje(sekund: float, slovensko: bool) -> str:
    """»1 uro«, »1 dan«, »7 dni« (tozilnik) oziroma »1 hour«, »1 day«, »7 days«."""
    ur = max(1, int(round(sekund / 3600.0)))
    if ur < 24:
        if slovensko:
            return "%d %s" % (ur, "uro" if ur == 1 else "uri" if ur == 2 else "ure" if ur in (3, 4) else "ur")
        return "%d %s" % (ur, "hour" if ur == 1 else "hours")
    dni = max(1, int(round(ur / 24.0)))
    if slovensko:
        return "%d %s" % (dni, "dan" if dni == 1 else "dneva" if dni == 2 else "dni")
    return "%d %s" % (dni, "day" if dni == 1 else "days")


def besedilo_zapore_kode(dogodek: dict, slovensko: bool, imena: Optional[dict] = None) -> tuple:
    """(naslov, besedilo) obvestila, ko varovalka zapre povezovanje s kodo. `imena`: naslov -> ime naprave, ki jo
    sredisce pozna s tega naslova."""
    trajanje = _trajanje(float(dogodek.get("trajanje_s") or 0.0), slovensko)
    viri = []
    for vir, _stevilo in (dogodek.get("viri") or [])[:3]:
        ime = " ".join(str((imena or {}).get(vir) or "").split())[:40]
        viri.append("%s (%s)" % (ime, vir) if ime else str(vir))
    if slovensko:
        kaj = "Nekdo je ugibal kodo za povezavo" if dogodek.get("razlog") == "kode" \
            else "Nekdo je znova in znova začenjal povezovanje"
        od_kod = (" (%s)" % ", ".join(viri)) if viri else ""
        return ("Safeer Link: povezovanje s kodo je zaprto",
                "%s%s. Povezovanje s kodo je zaprto za %s. Novo napravo povežeš tako, da na eni od svojih naprav "
                "odpreš »Poveži naprave«, ali s kodo QR. Tvoje naprave delajo naprej." % (kaj, od_kod, trajanje))
    kaj = "Someone was guessing the pairing code" if dogodek.get("razlog") == "kode" \
        else "Someone kept starting to pair over and over"
    od_kod = (" (%s)" % ", ".join(viri)) if viri else ""
    return ("Safeer Link: pairing by code is closed",
            "%s%s. Pairing by code is closed for %s. To add a device, open \u201cConnect devices\u201d on one of "
            "your devices, or use the QR code. Your devices keep working." % (kaj, od_kod, trajanje))


def besedilo_sprostitve(kdo: str, slovensko: bool) -> tuple:
    """(naslov, besedilo) potrditve, ko uporabnik ustavljeno napravo sprosti z gumbom na obvestilu."""
    kdo = " ".join(str(kdo or "").split())[:60]
    if slovensko:
        return ("Safeer Link: naprava sproščena", "%s je sproščena. Spet se lahko poveže." % kdo)
    return ("Safeer Link: device released", "%s is released. It can connect again." % kdo)


def besedilo_odprtja_kode(slovensko: bool) -> tuple:
    if slovensko:
        return ("Safeer Link: povezovanje s kodo je odprto", "Povezovanje s kodo je spet odprto. Naslednja zapora bo daljša.")
    return ("Safeer Link: pairing by code is open", "Pairing by code is open again. The next closure will last longer.")


def besedilo_napada(viri: list, slovensko: bool) -> tuple:
    if slovensko:
        return ("Safeer Link: napad v domačem omrežju",
                "Ustavljene naprave: %s. Preveri, kdo je v tvojem omrežju (gostje, neznane naprave)." % ", ".join(viri[:6]))
    return ("Safeer Link: attack in the home network",
            "Stopped devices: %s. Check who is in your network (guests, unknown devices)." % ", ".join(viri[:6]))


def nastavitve_vticnika(sistem: str = os.name) -> tuple:
    """(deli naslov [SO_REUSEADDR], izkljucna raba [SO_EXCLUSIVEADDRUSE]) za vticnik sredisca na danem sistemu.

    Linux: SO_REUSEADDR pomeni samo, da vrata dobimo tudi takoj po ponovnem zagonu (stare povezave v TIME_WAIT jih ne
    drzijo); na vrata, kjer kdo poslusa, se ne da vezati. Windows: ista nastavitev pomeni, da si vrata DELIMO z drugim
    procesom - vezava na 8990 je uspela, ceprav jih je drzal drug program (izmerjeno 5. 10. 2026), povezave pa je
    dobival tisti. Tam zato brez deljenja in z izkljucno rabo, ki tudi drugim prepreci, da bi se vezali na nasa vrata.
    """
    windows = sistem == "nt"
    return (not windows), windows


class _MejePovezav:
    """Hkratne povezave virov, ki se (se) niso izkazali kot clan kroga: najvec `na_vir` z enega naslova in `skupaj` vseh.

    Prej meje ni bilo (os_deskriptorji.NAJVEC_PROSTIH_NA_VIR = None): vsaka povezava je dobila nit, in kdor je glave
    posiljal po kapljicah, jih je odprl, kolikor je hotel (pregled 19. 10. 2026). Clani (zaupani viri) in ta racunalnik
    meje nimajo - zanje odlocajo viri racunalnika (core/link_viri.py)."""

    def __init__(self, na_vir: int = NAJVEC_NEPREVERJENIH_NA_VIR, skupaj: int = NAJVEC_NEPREVERJENIH) -> None:
        self.na_vir = na_vir
        self.skupaj = skupaj
        self._zaklep = threading.Lock()
        self._po_viru: Dict[str, int] = {}
        self._povezave: Dict[int, str] = {}
        #: Koliko povezav smo zavrnili (za dnevnik in preizkuse).
        self.zavrnjenih = 0

    def sprejmi(self, kljuc: int, vir: str) -> str:
        """"" = povezava sprejeta (steje, dokler je ne sprostimo); sicer razlog: "vir" ali "skupaj"."""
        self.sprosti(kljuc)          # isti kljuc (id predmeta) ne sme steti dvakrat
        with self._zaklep:
            if self._po_viru.get(vir, 0) >= self.na_vir:
                self.zavrnjenih += 1
                return "vir"
            if len(self._povezave) >= self.skupaj:
                self.zavrnjenih += 1
                return "skupaj"
            self._povezave[kljuc] = vir
            self._po_viru[vir] = self._po_viru.get(vir, 0) + 1
            return ""

    def sprosti(self, kljuc: int) -> None:
        with self._zaklep:
            vir = self._povezave.pop(kljuc, None)
            if vir is None:
                return
            ostane = self._po_viru.get(vir, 0) - 1
            if ostane > 0:
                self._po_viru[vir] = ostane
            else:
                self._po_viru.pop(vir, None)

    def stevilo(self, vir: Optional[str] = None) -> int:
        with self._zaklep:
            return self._po_viru.get(vir, 0) if vir is not None else len(self._povezave)


class _Streznik(os_deskriptorji.BrezBujenja, link_tls.RokovanjeVNiti, http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = nastavitve_vticnika()[0]
    #: Vrsta povezav, ki cakajo na sprejem (listen). Privzeta v Pythonu je 5: ob valu prijav (podjetje zjutraj, ponovni
    #: zagon sredisca) je jedro preostale klice zavrglo in naprave so cakale na ponovni SYN 1, 3, 7, 15 s. Meritev 18. 10.
    #: 2026 (tools/link_val_prijav.py zanka, 100 naprav hkrati): glej docs/LINK-MESH.md. Jedro vrsto omeji s somaxconn.
    #: Preverjanje (obramba, TLS v niti) je isto kot prej - vrsta samo ne zavrze klica, preden ga lahko preverimo.
    request_queue_size = 512

    def __init__(self, *a, **k) -> None:
        super().__init__(*a, **k)
        #: Povezave, ki cakajo na naslednjo zahtevo - po napravah, z zgornjo mejo (core/os_deskriptorji).
        self.proste = os_deskriptorji.ProsteZveze()
        #: Hkratne povezave nepreverjenih virov (glej _MejePovezav).
        self.meje = _MejePovezav()

    def server_bind(self) -> None:
        izkljucno = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if nastavitve_vticnika()[1] and izkljucno is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, izkljucno, 1)
        super().server_bind()

    #: Obrambni mehanizem (core/link_obramba.Obramba) ali None.
    obramba = None

    def verify_request(self, request, client_address) -> bool:
        """Zaprt vir ne pride niti do rokovanja TLS: povezava se zapre brez potrdila in brez odgovora. Enako vir, ki se
        ni izkazal kot clan, ce ima ze NAJVEC_NEPREVERJENIH_NA_VIR povezav (ali vsi taki skupaj NAJVEC_NEPREVERJENIH)."""
        vir = client_address[0] if client_address else ""
        obramba = self.obramba
        if obramba is not None and not obramba.dovoli(vir):
            return False
        if not vir or link_obramba.je_ta_naprava(vir) or (obramba is not None and obramba.zaupa(vir)):
            return True
        razlog = self.meje.sprejmi(id(request), vir)
        if not razlog:
            return True
        if razlog == "vir" and obramba is not None:
            # Samo prekoracitev na viru je njegova: polna skupna meja ni krivda naprave, ki je prisla zadnja.
            obramba.dogodek(vir, "tipanje")
        return False

    def shutdown_request(self, request) -> None:
        self.meje.sprosti(id(request))
        super().shutdown_request(request)

    def ob_neuspelem_rokovanju(self, client_address) -> None:
        if self.obramba is not None:
            self.obramba.dogodek(client_address[0] if client_address else "", "rokovanje")

    def handle_error(self, request, client_address) -> None:
        """Naprava, ki prekine povezavo, ni napaka Huba in ne sodi v uporabnikov terminal.

        Privzeto bi socketserver ob vsakem prekinjenem rokovanju TLS izpisal celo sled - ob
        ugasnjeni tablici ali zaprtem pokrovu bi bil dnevnik poln sledi, ki ne pomenijo nicesar.
        """
        return


class HubStreznik:
    """Hub racunalnika na omrezju: TLS, HTTP koncne tocke in WebSocket.

    Potrdilo je isto kot pri Controlovem strezniku datotek, torej isti kljuc, ki je v krogu
    zaupanja - naprava ta Hub prepozna po kljucu v potrdilu in se prijavi s podpisom, brez kode.
    """

    def __init__(self, tls_mapa: Optional[str] = None) -> None:
        self.tls_mapa = tls_mapa
        self.odtis = ""
        self.vrata = 0
        self.hub: Optional[Hub] = None
        #: Streznik datotek (core/link_datoteke.StreznikDatotek ali funkcija, ki ga vrne) za tok prek
        #: Huba (/cast/d/<id>); None = ta naprava datotek ne deli.
        self.datoteke = None
        #: Deljenje zaslona tega racunalnika (core/link_zaslon.Zaslon ali funkcija, ki ga vrne) za sliko prek
        #: Huba (/cast/desktop); None = ta naprava zaslona ne deli.
        self.zaslon = None
        self._streznik: Optional[_Streznik] = None
        self._nit: Optional[threading.Thread] = None
        self._zaklep = threading.Lock()
        #: Obrambni mehanizem: zivi dlje kot streznik (zapora velja tudi po ponovnem zagonu sredisca v istem procesu).
        self.obramba = link_obramba.Obramba(ob_zapori=self._ob_zapori, ob_napadu=self._ob_napadu,
                                            ob_opozorilu=self._ob_opozorilu)
        #: Povratna klica za vmesnik: (vir, trajanje_s, razlog) in (seznam virov).
        self.ob_zapori: Optional[Callable[[str, float, str], None]] = None
        self.ob_napadu: Optional[Callable[[List[str]], None]] = None
        #: Varovalka je zaprla povezovanje s kodo (dogodek link_varovalka).
        self.ob_zapori_kode: Optional[Callable[[dict], None]] = None

    def tece(self) -> bool:
        return self._streznik is not None

    @staticmethod
    def _sestava(teze: dict) -> str:
        return ", ".join("%s %d" % (k, v) for k, v in sorted(teze.items(), key=lambda kv: -kv[1]))

    def _ob_opozorilu(self, vir: str, vsota: int, teze: dict) -> None:
        """Vir je na polovici praga: samo v dnevnik (ce je to uporabnikova naprava, se tu vidi, kaj pocne)."""
        print("[SafeerLink] obramba: %s na %d od %d (%s)" % (vir, vsota, link_obramba.PRAG, self._sestava(teze)), flush=True)

    def _ob_zapori(self, vir: str, trajanje_s: float, razlog: str) -> None:
        sestava = ""
        try:
            sestava = self._sestava(next((z["sestava"] for z in self.obramba.stanje()["zaprti"] if z["vir"] == vir), {}))
        except Exception:
            pass
        logging.getLogger("safeer.link").warning("obramba: vir %s zaprt za %d s (%s)", vir, int(trajanje_s), sestava or razlog)
        print("[SafeerLink] obramba: %s zaprt za %d min (%s)" % (vir, int(trajanje_s // 60), sestava or razlog), flush=True)
        ime = ""
        try:
            ime = self.hub.ime_po_naslovu(vir) if self.hub is not None else ""
        except Exception:
            pass
        slovensko = _slovensko()
        _obvestilo(*besedilo_zapore(vir, trajanje_s, razlog, slovensko, ime),
                   dejanja=[("sprosti", "Sprosti" if slovensko else "Release", lambda: self.sprosti_vir(vir, ime))])
        if self.ob_zapori is not None:
            try:
                self.ob_zapori(vir, trajanje_s, razlog)
            except Exception:
                pass

    def sprosti_vir(self, vir: str, ime: str = "") -> bool:
        """Uporabnik je ustavljeno napravo sprostil sam (gumb na obvestilu)."""
        sproscen = self.obramba.sprosti(vir)
        print("[SafeerLink] obramba: %s %s" % (vir, "sproščen (uporabnik)" if sproscen else "ni bil zaprt"), flush=True)
        if sproscen:
            _obvestilo(*besedilo_sprostitve("»%s« (%s)" % (ime, vir) if ime else vir, _slovensko()))
        return sproscen

    def odpri_povezovanje_s_kodo(self) -> bool:
        """Uporabnik je povezovanje s kodo odprl sam (gumb na obvestilu). Stetje ponovitev ostane."""
        hub = self.hub
        if hub is None or not hub.varovalka.zaprto():
            return False
        hub.varovalka.odpri()
        print("[SafeerLink] varovalka: povezovanje s kodo odprto (uporabnik)", flush=True)
        _obvestilo(*besedilo_odprtja_kode(_slovensko()))
        return True

    def _ob_zapori_kode(self, dogodek: dict) -> None:
        """Varovalka je zaprla povezovanje s kodo (skupna meja, ne po viru)."""
        viri = [str(v) for v, _n in (dogodek.get("viri") or [])]
        logging.getLogger("safeer.link").warning("varovalka: povezovanje s kodo zaprto za %d s (%s; viri: %s)",
                                                 int(dogodek.get("trajanje_s") or 0), dogodek.get("razlog"), ", ".join(viri))
        print("[SafeerLink] varovalka: povezovanje s kodo zaprto za %d min (%s; viri: %s)"
              % (int((dogodek.get("trajanje_s") or 0) // 60), dogodek.get("razlog"), ", ".join(viri) or "-"), flush=True)
        imena = {}
        for vir in viri:
            try:
                imena[vir] = self.hub.ime_po_naslovu(vir) if self.hub is not None else ""
            except Exception:
                pass
        slovensko = _slovensko()
        _obvestilo(*besedilo_zapore_kode(dogodek, slovensko, imena), cas_ms=60000,
                   dejanja=[("odpri", "Odpri povezovanje s kodo" if slovensko else "Open pairing by code", self.odpri_povezovanje_s_kodo)])
        if self.ob_zapori_kode is not None:
            try:
                self.ob_zapori_kode(dogodek)
            except Exception:
                pass

    def _ob_napadu(self, viri: List[str]) -> None:
        logging.getLogger("safeer.link").warning("obramba: napad, zaprti viri: %s", ", ".join(viri))
        print("[SafeerLink] obramba: NAPAD - zaprti viri: %s" % ", ".join(viri), flush=True)
        _obvestilo(*besedilo_napada(viri, _slovensko()), cas_ms=60000)
        if self.ob_napadu is not None:
            try:
                self.ob_napadu(viri)
            except Exception:
                pass

    @staticmethod
    def _ze_gosti_lokalno() -> bool:
        """Ali na tem racunalniku ze posluša drug Hub (Safeer OS ali Safeer Control) na privzetih
        vratih? Varnostna mreza poleg mDNS izvolitve: oba procesa privzeto delita isto TLS identiteto
        (core/link_datoteke.TLS_MAPA), zato se v izvolitvi napacno prepoznata kot "jaz sam" namesto
        kot dva razlicna kandidata - brez tega preverjanja bi oba hkrati gostila Hub."""
        import socket as _s
        v = _s.socket(_s.AF_INET, _s.SOCK_STREAM)
        v.settimeout(0.3)
        try:
            v.connect(("127.0.0.1", PRIVZETA_VRATA))
        except OSError:
            return False
        finally:
            try:
                v.close()
            except Exception:
                pass
        # Nekdo poslusa. Ce to dokazano NI Safeer Hub (drug program na istih vratih), gostimo na drugih vratih;
        # prej je tak program gostovanje preprecil in racunalnik je ostal brez sredisca.
        return not ni_safeer_hub(PRIVZETA_VRATA)

    def zazeni(self) -> bool:
        if _obvesti_o_virih not in link_viri.POSLUSALCI:
            link_viri.POSLUSALCI.append(_obvesti_o_virih)
        with self._zaklep:
            if self._streznik is not None:
                return True
            if self._ze_gosti_lokalno():
                return False
            from core import link_datoteke
            if self.tls_mapa:
                kljuc, potrdilo, self.odtis = link_datoteke.zagotovi_potrdilo(self.tls_mapa)
            else:
                kljuc, potrdilo, self.odtis = link_datoteke.zagotovi_potrdilo()
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            ctx.load_cert_chain(potrdilo, kljuc)
            nas_id = ""
            try:
                nas_id = link_krog.id_iz_kljuca(link_krog.javni_kljuc_b64())
            except Exception:
                pass
            import os
            self.hub = Hub(odtis=self.odtis, nas_id=nas_id,
                           pot_zetonov=os.path.join(link_krog._mapa_nastavitev(), "hub-zetoni.json"),
                           pot_varovalke=os.path.join(link_krog._mapa_nastavitev(), "hub-varovalka.json"),
                           okno_s=link_spremembe.OKNO_S)
            self.hub.ob_kodi = _obvestilo_kode
            self.hub.ob_zapori_kode = self._ob_zapori_kode
            try:
                # Starejsi vnosi brez podpisa: sosedje jih zavrnejo in nova naprava tega racunalnika ne spozna.
                podpisani = link_krog.krog().podpisi_lastne()
                if podpisani:
                    logging.getLogger("safeer.link").info("Krog: podpisani starejsi vnosi tega racunalnika: %d", len(podpisani))
            except Exception:  # noqa: BLE001 - podpis ni pogoj za zagon Huba
                pass
            streznik = None
            # Privzeta vrata naprave poznajo tudi brez mDNS; ce so zasedena, vzamemo katerakoli.
            for vrata in (PRIVZETA_VRATA, 0):
                try:
                    streznik = _Streznik(("0.0.0.0", vrata), _Obravnava)
                    break
                except OSError:
                    streznik = None
            if streznik is None:
                return False
            if streznik.server_address[1] != PRIVZETA_VRATA and os.environ.get("SAFEER_HUB_DRUGI") != "1" and _na_privzetih_vratih_ze_tece_hub():
                # Na tem racunalniku ze tece Safeer Hub (npr. Safeer Control v ozadju). Drugi Hub z lastno
                # identiteto bi se v omrezju oglasal z istim imenom racunalnika in druge naprave bi se povezovale
                # nanj - ta bi jih zavrnil (30. 9. 2026: Windows -> "Safeer Control (racunalnik-...)" zavrnjen).
                logging.getLogger("safeer.link").warning("Hub na vratih %d ze tece - drugega Huba v tem procesu ne zazenem (SAFEER_HUB_DRUGI=1 za razvoj)", PRIVZETA_VRATA)
                try:
                    streznik.server_close()
                except Exception:
                    pass
                return False
            try:
                streznik.socket = ctx.wrap_socket(streznik.socket, server_side=True, do_handshake_on_connect=False)
            except Exception:
                streznik.server_close()         # ponovni poskus zagona ne sme pustiti odprtih poslusalnih vrat
                raise
            streznik.hub = self.hub          # type: ignore[attr-defined]
            streznik.obramba = self.obramba
            self.obramba.zaupan = self.hub.ima_povezavo_z
            streznik.datoteke = lambda: self.datoteke() if callable(self.datoteke) else self.datoteke  # type: ignore[attr-defined]
            streznik.zaslon = lambda: self.zaslon() if callable(self.zaslon) else self.zaslon  # type: ignore[attr-defined]
            self.vrata = streznik.server_address[1]
            try:
                self.hub.naslov_za_qr = "%s:%d" % (_krajevni_ip(), self.vrata)
            except Exception:
                self.hub.naslov_za_qr = ""

            self._streznik = streznik
            self._nit = threading.Thread(target=streznik.serve_forever, name="safeer-hub", daemon=True)
            self._nit.start()
            threading.Thread(target=self._pospravljanje, name="safeer-hub-pospravljanje", daemon=True).start()
            return True

    #: Pospravljanje (datoteke, umaknjeni) vsakih toliko sekund; krog enkrat na dan, prvic uro po zagonu.
    POSPRAVLJANJE_S = 600.0
    #: Po spremembi kroga pocakamo toliko, da se zberejo spremembe istega dejanja (pospravi umakne vec clanov) in da
    #: sredisce spremembo, ki jo je naredilo samo, uveljavi prej (_po_spremembi_kroga) - potem je tu ne ponovimo.
    ZBIRANJE_SPREMEMB_S = 0.2

    def _pospravljanje(self) -> None:
        """Umik iz kroga, ki ga je prinesel drug del programa mimo sredisca (odjemalec Linka: trust.update drugega
        sredisca, odjava), velja takoj (Hub.uveljavi_krog) - nit caka na spremembo kroga, ne bdi. Vsakih 10 min
        neprevzete datoteke in umaknjeni, enkrat na dan krog (Hub.pospravi_krog). Tece, dokler tece ta streznik."""
        with self._zaklep:
            moj = self._streznik
        do_kroga = 3600.0
        naslednje = time.monotonic() + self.POSPRAVLJANJE_S
        videna = link_krog.razlicica()
        while True:
            prej = videna
            videna = link_krog.pocakaj_spremembo(videna, naslednje - time.monotonic())
            with self._zaklep:
                if self._streznik is None or self._streznik is not moj:
                    return              # ustavljen (ali zagnan znova - tam tece nova nit)
                hub = self.hub
            if videna != prej and hub is not None:
                time.sleep(self.ZBIRANJE_SPREMEMB_S)
                videna = link_krog.razlicica()
                try:
                    hub.uveljavi_krog()
                except Exception:  # noqa: BLE001
                    pass
            if time.monotonic() < naslednje:
                continue
            naslednje = time.monotonic() + self.POSPRAVLJANJE_S
            do_kroga -= self.POSPRAVLJANJE_S
            try:
                if hub is not None:
                    # Neprevzete deljene datoteke (veljajo eno uro) ne ostajajo na disku.
                    hub.deljenje.pocisti()
            except Exception:
                pass
            try:
                # Varovalka: umik, ki ga stevec kroga ni prinesel (npr. krog se je prebral znova z diska).
                if hub is not None:
                    hub.preklici_umaknjene()
            except Exception:
                pass
            if do_kroga > 0:
                continue
            try:
                if hub is not None:
                    hub.pospravi_krog()
            except Exception:
                pass
            do_kroga = 86400.0

    def ustavi(self) -> None:
        with self._zaklep:
            streznik = self._streznik
            self._streznik = None
        link_krog.zbudi()              # nit pospravljanja caka na krog: konca se takoj, ne sele po roku
        if streznik is not None:
            try:
                if self.hub is not None:
                    self.hub.ustavi_objave()           # cakajoca objava seznama ne gre vec v zapirajoce se povezave
                    self.hub.zasloni.koncaj_vse()      # cilji se pred zaprtjem povezav izvejo, da je deljenja konec
            except Exception:
                pass
            for n in (self.hub.povezane() if self.hub else []):
                if n.povezava is not None:
                    try:
                        n.povezava.zapri(1001, "hub se ustavlja")
                    except Exception:
                        pass
            try:
                streznik.shutdown()
                streznik.server_close()
            except Exception:
                pass
            try:
                if self.hub is not None:
                    self.hub.deljenje.izprazni()
            except Exception:
                pass
        self.vrata = 0
        self.hub = None


# ---------------------------------------------------------------------- oglas in prevzem

#: Ime storitve mDNS, po kateri naprave iscejo Safeer Hub (isto kot na Androidu).
STORITEV_MDNS = "_safeercast._tcp.local."
#: Prioriteta racunalnika pri izvolitvi huba (IzvolitevHuba.PRIORITETA_LINUX).
PRIORITETA_LINUX = 80
#: Dodatek k prioriteti glede na vrsto naprave za prelom ob izenacenju.
DODATEK_VRSTE = {
    "streznik": 4,
    "racunalnik": 3,
    "tv": 2,
    "tablica": 1,
    "telefon": 0,
}
#: Pragovi histereze za baterijo (enako kot core/link_daljinec.py)
VKLOP_BATERIJA = 40
IZKLOP_BATERIJA = 30
#: Cas cakanja na soseda v Mesh pred prehodom v rezervni nacin
#: Samodejni prehod iz Mesha v rezervo (izvolitev enega Huba) in vrnitev, ko Mesh spet dela. Izklopljen v 1.0.129-1.0.132
#: (neodvisni pregled OpenAI, 20. 10. 2026: HubGostitelj brez hubi/clan/nas_id, brez rednega preveri() - iz rezerve ni
#: bilo poti). Popravljeno 25. 10. 2026 (PreverjeniHubi, zacni_nadzor, odziv SafeerLink) in vklopljeno z lastnikovim
#: »da« (25. 10. 07:26); preizkus na testnem PC pred izdajo. Rocno vsiljena rezerva ostane SAFEER_LINK_MESH=0.
SAMODEJNA_REZERVA = True
ROK_REZERVNEGA_NACINA_S = 60.0
#: Cas v rezervnem nacinu pred ponovnim poskusom Link Mesh
ROK_POSKUSA_MESH_S = 60.0
#: Najdaljsi zamik med poskusi Link Mesh (30 minut)
ZAMIK_POSKUSA_MAX_S = 1800.0
#: Razmik rednega pregleda nacina (HubGostitelj.zacni_nadzor): dovolj pogosto za rok 60 s brez sosedov in za preizkus
#: vrnitve v Mesh, a brez stalnega iskanja (en pregled = mDNS ~1,5 s + iskanje tujega Huba).
NADZOR_S = 20.0
#: Preverjen oglas clana kroga (kljuc potrdila TLS = kljuc v krogu) velja toliko casa - brez rokovanja TLS ob vsakem pregledu.
PREVERJEN_OGLAS_VELJA_S = 600.0


class PreverjeniHubi:
    """Oglasi mDNS clanov kroga, katerih potrdilo TLS nosi kljuc tega clana v krogu zaupanja (kot
    link_hub.poisci_hub_z_odtisom za izvoljeni hub). Oglas sam (id, prioriteta) je nepreverjen: brez tega bi naprava v
    omrezju, ki oglasi id clana z visjo prioriteto, racunalnik v rezervi pripravila do tega, da neha gostiti.

    [kljuc_clana](id) -> javni kljuc clana v krogu ali "" (ni clan ali umaknjen); [potrdilo](naslov) -> (odtis, kljuc)."""

    def __init__(self, kljuc_clana: Callable[[str], str], potrdilo: Optional[Callable[[str], tuple]] = None,
                 ura: Optional[Callable[[], float]] = None, velja_s: float = PREVERJEN_OGLAS_VELJA_S) -> None:
        self.kljuc_clana = kljuc_clana
        self.potrdilo = potrdilo or (lambda naslov: link_tls.potrdilo_huba(naslov, timeout=3.0))
        self.ura = ura or time.monotonic
        self.velja_s = velja_s
        self._preverjeni: Dict[tuple, tuple] = {}      # (id, naslov, fp) -> (cas, ali velja)

    def filtriraj(self, oglasi: List[dict]) -> List[dict]:
        izid, zdaj = [], self.ura()
        for h in oglasi or []:
            hid, naslov = str(h.get("id") or ""), str(h.get("naslov") or "")
            if not hid or not naslov.startswith("wss://"):
                continue
            try:
                kljuc = self.kljuc_clana(hid) or ""
            except Exception:  # noqa: BLE001 - krog ni berljiv: oglas ne steje
                kljuc = ""
            if not kljuc:
                continue
            k = (hid, naslov, str(h.get("fp") or "").lower())
            v = self._preverjeni.get(k)
            if v is None or zdaj - v[0] >= self.velja_s:
                try:
                    videni, kljuc_potrdila = self.potrdilo(naslov)
                except Exception:  # noqa: BLE001 - nedosegljiv: ne steje (poskusimo ob naslednjem pregledu)
                    videni, kljuc_potrdila = "", ""
                v = (zdaj, bool(videni) and link_tls.isti(kljuc_potrdila, kljuc))
                if videni:
                    self._preverjeni[k] = v
            if v[1]:
                izid.append(h)
        if len(self._preverjeni) > 64:
            for k in sorted(self._preverjeni, key=lambda x: self._preverjeni[x][0])[:-64]:
                self._preverjeni.pop(k, None)
        return izid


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


def izracunaj_prioriteto(
    ram_prosto_mb: Optional[int] = None,
    cpu_obremenitev: Optional[float] = None,
    baterija_info: Optional[dict] = None,
    streznik: Optional[bool] = None,
    zadnja_prioriteta: Optional[int] = None,
    vrsta: str = "racunalnik",
) -> int:
    """Izracun prioritete za izvolitev po trenutni zmogljivosti (prost RAM, CPU, baterija).

    Zmogljivost v trenutku doloca stopnjo, vrsta naprave pa le prelom ob izenacenju.
    Izrecna izbira domacega streznika ohrani prioriteto 100.
    """
    if streznik is True:
        return 100

    # 1. Baterija / napajanje (0 do 30 tock)
    if baterija_info is None:
        try:
            baterija_info = baterija()
        except Exception:
            baterija_info = {}

    na_omrezju = not baterija_info or bool(baterija_info.get("polni"))
    raven = int(baterija_info.get("raven", 100)) if baterija_info else 100

    if na_omrezju:
        tocke_baterija = 30
    else:
        # Histereza: ce je prejsnja prioriteta ze bila visoka (>= 50), ohranimo tocke do 30 %
        prag = IZKLOP_BATERIJA if (zadnja_prioriteta is not None and zadnja_prioriteta >= 50) else VKLOP_BATERIJA
        if raven >= prag:
            tocke_baterija = 20
        else:
            tocke_baterija = 0

    # 2. Prost pomnilnik (0 do 30 tock, penal ob kriticnem pomanjkanju)
    if ram_prosto_mb is None:
        try:
            with open("/proc/meminfo", encoding="utf-8", errors="replace") as f:
                for vrstica in f:
                    if vrstica.startswith("MemAvailable:"):
                        ram_prosto_mb = int(vrstica.split()[1]) // 1024
                        break
        except Exception:
            pass
        if ram_prosto_mb is None:
            ram_prosto_mb = 2048

    if ram_prosto_mb >= 2048:
        tocke_ram = 30
    elif ram_prosto_mb >= 1024:
        tocke_ram = 20
    elif ram_prosto_mb >= 500:
        tocke_ram = 10
    else:
        tocke_ram = -10

    # 3. Obremenitev CPU (0 do 30 tock, penal ob preobremenitvi)
    if cpu_obremenitev is None:
        try:
            jedra = os.cpu_count() or 1
            cpu_obremenitev = os.getloadavg()[0] / jedra
        except Exception:
            cpu_obremenitev = 0.2

    if cpu_obremenitev < 0.5:
        tocke_cpu = 30
    elif cpu_obremenitev < 1.0:
        tocke_cpu = 20
    elif cpu_obremenitev < 1.8:
        tocke_cpu = 10
    else:
        tocke_cpu = -15

    skupaj = tocke_baterija + tocke_ram + tocke_cpu

    # Naprava na bateriji pod 30 % ne sme postati koordinator pred napravami z lastnim napajanjem
    if not na_omrezju and raven < IZKLOP_BATERIJA:
        skupaj = min(skupaj, 20)

    # 4. Zaokrozevanje v stopnje (80, 60, 40, 20, 10) s histerezo
    zadnja_osnova = None
    if zadnja_prioriteta is not None and zadnja_prioriteta < 100:
        for d in DODATEK_VRSTE.values():
            if (zadnja_prioriteta - d) in (80, 60, 40, 20, 10):
                zadnja_osnova = zadnja_prioriteta - d
                break
        if zadnja_osnova is None:
            zadnja_osnova = (zadnja_prioriteta // 10) * 10

    if skupaj >= 75 or (zadnja_osnova == 80 and skupaj >= 65):
        osnova = 80
    elif skupaj >= 55 or (zadnja_osnova == 60 and skupaj >= 45):
        osnova = 60
    elif skupaj >= 35 or (zadnja_osnova == 40 and skupaj >= 25):
        osnova = 40
    elif skupaj >= 15 or (zadnja_osnova == 20 and skupaj >= 10):
        osnova = 20
    else:
        osnova = 10

    # 5. Prelom izenacenja: vrsta naprave
    dodatek = DODATEK_VRSTE.get(vrsta, 3)
    return max(0, min(100, osnova + dodatek))


def trenutna_prioriteta(zadnja: Optional[int] = None) -> int:
    """Trenutna prioriteta racunalnika glede na zmogljivost."""
    return izracunaj_prioriteto(zadnja_prioriteta=zadnja)


def ime_oglasa(id_naprave: str) -> str:
    """Ime primerka storitve mDNS za Hub racunalnika: za vsako napravo drugacno.

    Prej »safeer-« + zadnjih 8 znakov id-ja. Id Controla se konca na »-control«, zato sta se dva racunalnika v istem
    omrezju oglasala z istim imenom (»safeer--control«); drugemu registracija ni uspela in v omrezju ga ni bilo
    videti (ugotovljeno 5. 10. 2026: testni Windows ob racunalniku z Linuxom). Ime zdaj nastane iz dela id-ja, ki
    je pri vsaki napravi drugacen (brez pripone vloge); naprave Hub prepoznajo po polju `id`, ne po tem imenu.
    """
    jedro = (id_naprave or "").strip()
    for pripona in ("-control", "-os"):
        if jedro.endswith(pripona):
            jedro = jedro[:-len(pripona)]
            break
    znaki = "".join(z for z in jedro if z.isascii() and z.isalnum())[-12:]
    return "safeer-%s" % (znaki or "pc")


class Oglas:
    """Oglas Huba prek mDNS. Brez zeroconfa mirno ne naredi nicesar - paket ostane brez nove
    obvezne odvisnosti, naprave pa Hub najdejo tudi po privzetem imenu in vratih."""

    def __init__(self) -> None:
        self._zc = None
        self._info = None
        self._prioriteta: int = PRIORITETA_LINUX

    def zacni(self, vrata: int, odtis: str, id_naprave: str, ime: str, prioriteta: Optional[int] = None) -> bool:
        if self._info is not None:
            return True
        prio = prioriteta if prioriteta is not None else trenutna_prioriteta()
        self._prioriteta = prio
        try:
            import socket as _s
            from zeroconf import ServiceInfo, Zeroconf   # type: ignore
        except Exception:
            return False
        try:
            lastnosti = {
                b"ws": POT_WS.encode(),
                b"tls": b"1",
                b"fp": (odtis or "").encode(),
                b"name": (ime or "").encode("utf-8")[:63],
                b"id": (id_naprave or "").encode(),
                b"prio": str(prio).encode(),
                # Link Mesh: ta Hub zna sosednje povezave (star Hub tega ne oglasi in ga ne klicemo).
                b"mesh": MESH.encode(),
            }
            naslov = _s.inet_aton(_krajevni_ip())
            ime_storitve = "%s.%s" % (ime_oglasa(id_naprave), STORITEV_MDNS)
            info = ServiceInfo(STORITEV_MDNS, ime_storitve, addresses=[naslov], port=vrata,
                               properties=lastnosti, server=_s.gethostname().rstrip(".") + ".local.")
            zc = Zeroconf()
            try:
                # Ce je ime vseeno zasedeno (ostanek prejsnjega zagona v omrezju), dobi pripono - oglas z
                # drugacnim imenom je boljsi kot nobenega.
                zc.register_service(info, allow_name_change=True)
            except Exception:
                zc.close()
                raise
            self._zc, self._info = zc, info
            return True
        except Exception as e:  # noqa: BLE001
            # Prej tiho: Hub brez oglasa je tekel, ne da bi bilo iz dnevnika razvidno, da ga v omrezju ni videti.
            print("[SafeerLink] oglas mDNS ni uspel: %s: %s" % (type(e).__name__, e), flush=True)
            self._zc, self._info = None, None
            return False

    def posodobi_prioriteto(self, nova_prio: int) -> bool:
        """Posodobi objavljeno prioriteto v oglasu mDNS brez prekinitve delovanja streznika."""
        if getattr(self, "_prioriteta", None) == nova_prio:
            return True
        self._prioriteta = nova_prio
        if self._zc is None or self._info is None:
            return False
        try:
            # ServiceInfo.text (zapis TXT) se izracuna samo v konstruktorju - sprememba slovarja properties ga ne
            # spremeni (zeroconf 0.131, pomocnik 20. 10. 2026: v omrezju je ostala stara prioriteta). Nov oglas z istim
            # imenom (tudi ce ga je register_service preimenoval), naslovi, vrati in strezniskim imenom.
            from zeroconf import ServiceInfo   # type: ignore
            star = self._info
            lastnosti = dict(star.properties or {})
            lastnosti[b"prio"] = str(nova_prio).encode()
            nov = ServiceInfo(star.type, star.name, addresses=star.addresses, port=star.port, properties=lastnosti,
                              server=star.server)
            self._zc.update_service(nov)
            self._info = nov
            return True
        except Exception as e:  # noqa: BLE001
            print("[SafeerLink] posodobitev prioritete mDNS ni uspela: %s: %s" % (type(e).__name__, e), flush=True)
            return False

    def koncaj(self) -> None:
        zc, info = self._zc, self._info
        self._zc, self._info = None, None
        if zc is None:
            return
        try:
            if info is not None:
                zc.unregister_service(info)
        except Exception:
            pass
        try:
            zc.close()
        except Exception:
            pass


def ni_safeer_hub(vrata: int = PRIVZETA_VRATA, timeout: float = 1.5, gostitelj: str = "127.0.0.1") -> bool:
    """True samo, kadar na vratih DOKAZANO poslusa nekaj, kar ni Safeer Hub: ne govori TLS ali na pot zdravja ne
    odgovori kot sredisce. Ob dvomu (nihce ne poslusa, ne odgovori pravocasno, prekine) False - lahko je nase
    sredisce, ki se ravno zaganja ali je zasedeno."""
    import socket as _s
    try:
        surov = _s.create_connection((gostitelj, vrata), timeout=timeout)
    except OSError:
        return False
    tls = None
    try:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        try:
            tls = ctx.wrap_socket(surov)
        except (ssl.SSLEOFError, ssl.SSLZeroReturnError):
            return False                 # zaprl med rokovanjem: ne vemo
        except ssl.SSLError:
            return True                  # ne govori TLS: drug program
        except OSError:
            return False                 # cas ali prekinitev: ne vemo
        glava = b""
        try:
            tls.settimeout(timeout)
            tls.sendall(b"GET /cast/health HTTP/1.1\r\nHost: 127.0.0.1\r\nAccept: application/json\r\n"
                        b"Connection: close\r\n\r\n")
            while b"\r\n" not in glava and len(glava) < 4096:
                kos = tls.recv(1024)
                if not kos:
                    break
                glava += kos
        except OSError:
            return False
        prva = glava.split(b"\r\n", 1)[0].split()
        if not glava:
            return False                 # brez odgovora: ne vemo
        if len(prva) < 2 or not prva[0].startswith(b"HTTP/"):
            return True                  # odgovoril je, a ne s HTTP
        # Sredisce na pot zdravja odgovori 200; 401/403 sta se vedno sredisce (zahteva zeton, zapora vira).
        return prva[1] not in (b"200", b"401", b"403")
    finally:
        for v in (tls, surov):
            try:
                if v is not None:
                    v.close()
            except Exception:
                pass


def _na_privzetih_vratih_ze_tece_hub(timeout: float = 1.5) -> bool:
    """Ali na tem racunalniku na privzetih vratih ze odgovarja Safeer Hub (pot zdravja, TLS brez preverjanja)."""
    import ssl as _ssl
    import urllib.request as _u
    from core import varen_url
    try:
        ctx = _ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = _ssl.CERT_NONE
        with varen_url.odpri(_u.Request("https://127.0.0.1:%d/cast/health" % PRIVZETA_VRATA, headers={"Accept": "application/json"}), timeout=timeout, context=ctx) as o:
            return o.status == 200
    except Exception as e:  # noqa: BLE001
        return getattr(e, "code", 0) == 401


def _krajevni_ip() -> str:
    """Nas naslov v domacem omrezju (brez posiljanja cesarkoli)."""
    import socket as _s
    v = _s.socket(_s.AF_INET, _s.SOCK_DGRAM)
    try:
        v.connect(("192.168.0.1", 9))     # samo izbira poti, paket ne gre nikamor
        return v.getsockname()[0]
    except Exception:
        try:
            return _s.gethostbyname(_s.gethostname())
        except Exception:
            return "127.0.0.1"
    finally:
        try:
            v.close()
        except Exception:
            pass


def je_pred(a_prio: int, a_id: str, b_prio: int, b_id: str) -> bool:
    """Izvolitev huba, isto pravilo kot IzvolitevHuba.jePred na Androidu: visja prioriteta, pri enaki
    manjsi id. Vsaka naprava tako izracuna istega zmagovalca brez pogovora."""
    if a_id == b_id:
        return False
    if a_prio != b_prio:
        return a_prio > b_prio
    return a_id < b_id


def boljsi_hub(hubi: List[dict], nas_id: str, nas_odtis: str = "", prioriteta: Optional[int] = None,
               clan: Optional[Callable[[str], bool]] = None) -> Optional[dict]:
    """Oglasen hub clana kroga zaupanja, ki je pri izvolitvi pred nami (ali None: gostimo mi).

    Nas lastni oglas (isti id ali odtis) in oglasi zunaj kroga ne stejejo - tuj oglas nima glasu.
    """
    if prioriteta is None:
        prioriteta = trenutna_prioriteta()
    naj = None
    for h in hubi:
        hid = str(h.get("id") or "")
        if not hid or hid == nas_id or (nas_odtis and str(h.get("fp") or "").lower() == nas_odtis.lower()):
            continue
        if clan is not None and not clan(hid):
            continue
        if naj is None or je_pred(int(h.get("prio") or 0), hid, int(naj.get("prio") or 0), str(naj["id"])):
            naj = h
    if naj is not None and je_pred(int(naj.get("prio") or 0), str(naj["id"]), prioriteta, nas_id):
        return naj
    return None


def naj_gostimo(najden_hub: Optional[dict], nas_id: str = "", nas_odtis: str = "") -> bool:
    """Ali naj racunalnik zdaj sam gosti Hub?

    Pravilo je namenoma zadrzano: gostimo **samo, kadar drugega Huba ni**. Televizor, ki tece,
    ostane sredisce kot doslej - nocemo, da bi posodobitev cez noc premaknila sredisce hise.
    Ko televizor ugasne, racunalnik prevzame in telefon ter tablica ga najdeta; ko se televizor
    vrne, se naprave vrnejo k njemu, nas Hub pa se umakne (glej HubGostitelj.preveri).

    Nas lastni Hub seveda ni razlog za umik. Prepoznamo ga po dvojem, ker oglas ne pove vedno
    obojega: po id-ju iz oglasa in po odtisu potrdila. Brez tega bi se racunalnik ugasnil takoj,
    ko bi nasel samega sebe.
    """
    if najden_hub is None:
        return True
    if nas_id and str(najden_hub.get("id") or "") == nas_id:
        return True
    if nas_odtis and str(najden_hub.get("fp") or "").lower() == nas_odtis.lower():
        return True
    return False



def id_za_oglas() -> str:
    """Id, s katerim se Hub racunalnika oglasi prek mDNS.

    Mora biti id, pod katerim je nas kljuc **res v krogu zaupanja**: naprava oglasu ne verjame,
    ampak poisce tega clana v krogu in primerja njegov kljuc s kljucem v nasem potrdilu TLS. Ce bi
    oglasili id, ki ga v krogu ni (npr. svez id iz kljuca, ko je naprava vpisana pod imenom
    `...-control`), nam nihce ne bi zaupal in racunalnik bi gostil Hub, ki bi ostal prazen.
    """
    try:
        znan = link_krog.znan_id_za_nas_kljuc()
        if znan:
            return znan
    except Exception:
        pass
    try:
        return link_krog.id_iz_kljuca(link_krog.javni_kljuc_b64())
    except Exception:
        return ""

def mesh_vklopljen() -> bool:
    """Link Mesh (docs/LINK-MESH.md): vsaka naprava gosti svoj Hub in se poveze s sosedi.
    Izklop za primerjavo/odpravljanje napak: SAFEER_LINK_MESH=0."""
    import os
    return os.environ.get("SAFEER_LINK_MESH", "1") != "0"


class HubGostitelj:
    """Zdruzi Hub, oglas, samodejno rezervo in izvolitev po trenutni zmogljivosti.

    `poisci()` naj vrne isto kot link_hub.poisci_hub_z_odtisom (ali None). Loceno zato, da je
    pravilo preizkusljivo brez omrezja.
    """

    def __init__(self, poisci: Callable[[], Optional[dict]], ime: str = "Safeer Control",
                 streznik: Optional["HubStreznik"] = None, oglas: Optional["Oglas"] = None,
                 hubi: Optional[Callable[[], List[dict]]] = None,
                 clan: Optional[Callable[[str], bool]] = None,
                 nas_id: Optional[Callable[[], str]] = None,
                 sosedje: Optional[Callable[[], List[str]]] = None,
                 ura: Optional[Callable[[], float]] = None,
                 zmogljivost: Optional[Callable[[], dict]] = None) -> None:
        self.poisci = poisci
        # Gateway (izvolitev): vsi oglaseni hubi s prioriteto, clanstvo v krogu in nas id za oglas.
        # Brez njih (ali ko mDNS ne vidi nobenega huba) velja staro pravilo »samo, kadar drugega ni«.
        self.hubi = hubi
        self.clan = clan
        self.nas_id_fn = nas_id
        self.sosedje_fn = sosedje
        self.ura = ura or time.monotonic
        self.zmogljivost_fn = zmogljivost
        self.ime = ime
        self.streznik = streznik or HubStreznik()
        self.oglas = oglas or Oglas()
        self.nas_id = ""
        self._zaklep = threading.Lock()
        self.mesh = None

        # Stanje nacina delovanja: "mesh" ali "rezerva"
        self._nacin = "mesh" if mesh_vklopljen() else "rezerva"
        self._samodejna_rezerva = False
        self._brez_sosedov_od: Optional[float] = None
        self._poskus_mesh_ob: float = 0.0
        self._zamik_poskusa_s: float = ROK_POSKUSA_MESH_S
        self._preizkus_mesh = False
        self._preizkus_zacetek: Optional[float] = None
        self._preizkus_zagnan_streznik = False
        self._prioriteta: int = PRIORITETA_LINUX
        self._nadzor: Optional[threading.Thread] = None
        self._nadzor_konec = threading.Event()

    def zacni_nadzor(self, ob_spremembi: Optional[Callable[[tuple, tuple], None]] = None,
                     razmik_s: float = NADZOR_S) -> None:
        """Reden preveri() v ozadju (samodejna rezerva). Prej ga je SafeerLink klical samo ob iskanju Huba - v Mesh, ko
        gostimo, in v rezervi nikoli - zato se rok 60 s brez sosedov ni iztekel in iz rezerve se ni vrnil (neodvisni
        pregled OpenAI 1.0.129). [ob_spremembi]((nacin, gostimo) prej, zdaj) pove odjemalcu, da naj se poveze drugam."""
        if self._nadzor is not None:
            return
        self._nadzor_konec.clear()

        def zanka() -> None:
            while not self._nadzor_konec.wait(razmik_s):
                prej = (self.nacin(), self.gostimo())
                try:
                    self.preveri()
                except Exception as e:  # noqa: BLE001 - naslednji pregled poskusi znova
                    print("[SafeerLink] pregled gostovanja: %s" % type(e).__name__, flush=True)
                zdaj = (self.nacin(), self.gostimo())
                if zdaj != prej and ob_spremembi is not None and not self._nadzor_konec.is_set():
                    try:
                        ob_spremembi(prej, zdaj)
                    except Exception as e:  # noqa: BLE001
                        print("[SafeerLink] sprememba gostovanja: %s" % type(e).__name__, flush=True)

        self._nadzor = threading.Thread(target=zanka, name="safeer-link-gostitelj", daemon=True)
        self._nadzor.start()

    def ustavi_nadzor(self) -> None:
        self._nadzor_konec.set()
        self._nadzor = None

    def gostimo(self) -> bool:
        """Ali ta racunalnik aktivno gosti Hub za omrezje (ne le preizkus v ozadju)."""
        return self.streznik.tece() and not self._preizkus_zagnan_streznik

    def v_rezervi(self) -> bool:
        """Ali je Safeer Link trenutno v rezervnem nacinu (izvolitev enega Huba)."""
        return self._nacin == "rezerva"

    def nacin(self) -> str:
        """Trenutni nacin: 'mesh' ali 'rezerva'."""
        return self._nacin

    def v_preizkusu_mesh(self) -> bool:
        """Ali trenutno v ozadju tece preizkus Link Mesh."""
        return self._preizkus_mesh

    def trenutna_prioriteta(self) -> int:
        """Izracunana prioriteta po trenutni zmogljivosti s histerezo."""
        parametri = {}
        if self.zmogljivost_fn is not None:
            try:
                parametri = self.zmogljivost_fn() or {}
            except Exception:
                parametri = {}
        prio = izracunaj_prioriteto(zadnja_prioriteta=self._prioriteta, **parametri)
        self._prioriteta = prio
        return prio

    def _povezani_sosedje(self) -> List[str]:
        if self.sosedje_fn is not None:
            try:
                return list(self.sosedje_fn() or [])
            except Exception:
                return []
        hub = getattr(self.streznik, "hub", None)
        if hub is not None and callable(getattr(hub, "sosedje", None)):
            try:
                return list(hub.sosedje() or [])
            except Exception:
                return []
        return []

    def _tuji_clani_mdns(self, oglaseni: List[dict], najden: Optional[dict]) -> List[dict]:
        vsi = list(oglaseni or [])
        if najden and najden not in vsi:
            vsi.append(najden)
        clani = []
        nas_id = self.nas_id or (self.nas_id_fn() if self.nas_id_fn is not None else "")
        nas_odtis = (self.streznik.odtis if self.streznik.tece() else "").lower()
        for h in vsi:
            hid = str(h.get("id") or "")
            if not hid or hid == nas_id:
                continue
            odtis = str(h.get("fp") or "").lower()
            if nas_odtis and odtis == nas_odtis:
                continue
            if self.clan is not None and not self.clan(hid):
                continue
            clani.append(h)
        return clani

    def _preidi_v_rezervo(self, razlog: str) -> None:
        self._nacin = "rezerva"
        self._samodejna_rezerva = True
        self._poskus_mesh_ob = self.ura()
        self._zamik_poskusa_s = ROK_POSKUSA_MESH_S
        self._brez_sosedov_od = None
        self._pocisti_preizkus()
        print("[SafeerLink] prehod v rezervni način (%s)" % razlog, flush=True)

    def _zazeni_mesh(self) -> None:
        if self.mesh is not None:
            return
        nas_id = self.nas_id or (self.nas_id_fn() if self.nas_id_fn is not None else "") or id_za_oglas()
        self.nas_id = nas_id
        if self.nas_id and getattr(self.streznik, "hub", None) is not None:
            try:
                from core import link_mesh
                self.streznik.hub.nas_id = self.nas_id
                import os
                self.mesh = link_mesh.MeshPovezovalec(
                    self.streznik.hub, self.nas_id, self.ime,
                    pot_znanih=os.path.join(link_krog._mapa_nastavitev(), "mesh-sosedje.json"),
                    vrata=lambda s=self.streznik: s.vrata if s.tece() else 0)
                self.mesh.zazeni()
            except Exception as e:
                print("[SafeerLink] zagon MeshPovezovalec ni uspel: %s: %s" % (type(e).__name__, e), flush=True)

    def _ustavi_mesh(self) -> None:
        if self.mesh is not None:
            try:
                self.mesh.ustavi()
            except Exception:
                pass
            self.mesh = None

    def _pocisti_preizkus(self) -> None:
        self._ustavi_mesh()
        if self._preizkus_zagnan_streznik:
            self.streznik.ustavi()
            self._preizkus_zagnan_streznik = False
        self._preizkus_mesh = False
        self._preizkus_zacetek = None

    def _zacni_preizkus_mesh(self, zdaj: float) -> None:
        self._preizkus_mesh = True
        self._preizkus_zacetek = zdaj
        self._preizkus_zagnan_streznik = False
        print("[SafeerLink] preizkus Link Mesh v ozadju ...", flush=True)
        if self.streznik.tece():
            # Ze gostimo v rezervi: zazeni MeshPovezovalec na svojem Hubu
            self._zazeni_mesh()
        else:
            # Ne gostimo: zazeni svoj streznik BREZ oglasa vloge v rezervi in MeshPovezovalec samo za preizkus
            if self.streznik.zazeni():
                self._preizkus_zagnan_streznik = True
                self._zazeni_mesh()
            else:
                self._neuspesen_preizkus(zdaj)

    def _neuspesen_preizkus(self, zdaj: float) -> None:
        self._pocisti_preizkus()
        self._poskus_mesh_ob = zdaj
        self._zamik_poskusa_s = min(self._zamik_poskusa_s * 2, ZAMIK_POSKUSA_MAX_S)
        print("[SafeerLink] preizkus Link Mesh ni uspel; naslednji poskus čez %d s" % int(self._zamik_poskusa_s), flush=True)

    def _preklopi_v_mesh(self, zdaj: float, oglaseni: List[dict], najden: Optional[dict]) -> None:
        self._nacin = "mesh"
        self._samodejna_rezerva = False
        self._preizkus_mesh = False
        self._preizkus_zacetek = None
        self._preizkus_zagnan_streznik = False
        self._zamik_poskusa_s = ROK_POSKUSA_MESH_S
        self._brez_sosedov_od = None
        print("[SafeerLink] vrnitev v Link Mesh uspela", flush=True)

        nas_id = self.nas_id or (self.nas_id_fn() if self.nas_id_fn is not None else "") or id_za_oglas()
        self.nas_id = nas_id

        if not self.streznik.tece():
            self.streznik.zazeni()

        try:
            self.oglas.zacni(self.streznik.vrata, self.streznik.odtis, self.nas_id, self.ime, prioriteta=PRIORITETA_LINUX)
        except TypeError:
            self.oglas.zacni(self.streznik.vrata, self.streznik.odtis, self.nas_id, self.ime)
        if hasattr(self.oglas, "posodobi_prioriteto"):
            try:
                self.oglas.posodobi_prioriteto(PRIORITETA_LINUX)
            except Exception:
                pass

        self._zazeni_mesh()

    def preveri(self) -> bool:
        """En pregled: preveri nacin (Mesh ali rezerva), stanje streznika in izvolitev."""
        # V Mesh racunalnik gosti vedno; clane kroga v omrezju povedo preverjeni oglasi (hubi). Iskanje tujega Huba
        # (mDNS + preverbe HTTP/TLS, vec sekund) je tam odvec - redni pregled (zacni_nadzor) je zato poceni.
        v_mesh = self._nacin == "mesh" and self.hubi is not None and mesh_vklopljen()
        try:
            najden = None if v_mesh else self.poisci()
        except Exception:
            najden = None
        try:
            oglaseni = self.hubi() if self.hubi is not None else []
        except Exception:
            oglaseni = []

        with self._zaklep:
            nas_odtis = self.streznik.odtis if self.streznik.tece() else ""
            zdaj = self.ura()

            # 1. Rocni izklop SAFEER_LINK_MESH=0 vedno vsili rezervo
            if not mesh_vklopljen():
                self._nacin = "rezerva"
                self._samodejna_rezerva = False
                if self._preizkus_mesh:
                    self._pocisti_preizkus()

            # 2. V rezervnem nacinu tece preizkus Mesha v ozadju z narascajocim zamikom
            elif self._samodejna_rezerva and self._nacin == "rezerva":
                if self._preizkus_mesh:
                    sosedje = self._povezani_sosedje()
                    if len(sosedje) > 0:
                        self._preklopi_v_mesh(zdaj, oglaseni, najden)
                    elif self._preizkus_zacetek is not None and zdaj - self._preizkus_zacetek >= ROK_REZERVNEGA_NACINA_S:
                        self._neuspesen_preizkus(zdaj)
                else:
                    if zdaj - self._poskus_mesh_ob >= self._zamik_poskusa_s:
                        self._zacni_preizkus_mesh(zdaj)
                        sosedje = self._povezani_sosedje()
                        if len(sosedje) > 0:
                            self._preklopi_v_mesh(zdaj, oglaseni, najden)

            # 3. Odlocitev: ali naj ta racunalnik gosti Hub za omrezje?
            if self._nacin == "mesh":
                gostimo = True
            elif oglaseni:
                nas_id = self.nas_id or (self.nas_id_fn() if self.nas_id_fn is not None else "")
                nas_prio = self.trenutna_prioriteta()
                gostimo = boljsi_hub(oglaseni, nas_id, nas_odtis, prioriteta=nas_prio, clan=self.clan) is None
            else:
                gostimo = naj_gostimo(najden, self.nas_id, nas_odtis)

            if gostimo:
                if self.streznik.tece():
                    if self._nacin == "mesh":
                        sosedje = self._povezani_sosedje()
                        tuji_mdns = self._tuji_clani_mdns(oglaseni, najden)
                        if len(sosedje) > 0:
                            if self._samodejna_rezerva:
                                print("[SafeerLink] vrnitev v Link Mesh uspela", flush=True)
                            self._brez_sosedov_od = None
                            self._samodejna_rezerva = False
                        elif len(tuji_mdns) > 0 and SAMODEJNA_REZERVA:
                            if self._brez_sosedov_od is None:
                                self._brez_sosedov_od = zdaj
                            elif zdaj - self._brez_sosedov_od >= ROK_REZERVNEGA_NACINA_S:
                                cas_s = int(zdaj - self._brez_sosedov_od)
                                self._preidi_v_rezervo("sosedje v Mesh niso dosegljivi %d s" % cas_s)
                                nas_id = self.nas_id or (self.nas_id_fn() if self.nas_id_fn is not None else "")
                                nas_prio = self.trenutna_prioriteta()
                                if oglaseni:
                                    gostimo = boljsi_hub(oglaseni, nas_id, nas_odtis, prioriteta=nas_prio, clan=self.clan) is None
                                else:
                                    gostimo = naj_gostimo(najden, self.nas_id, nas_odtis)
                                if not gostimo:
                                    print("[SafeerLink] drug Safeer Link je spet na voljo; računalnik neha gostiti", flush=True)
                                    self._ustavi_mesh()
                                    self.oglas.koncaj()
                                    self.streznik.ustavi()
                                    return False
                                else:
                                    self._ustavi_mesh()
                        else:
                            self._brez_sosedov_od = None

                    if self._nacin == "rezerva":
                        nas_prio = self.trenutna_prioriteta()
                        if self._preizkus_zagnan_streznik:
                            self._preizkus_zagnan_streznik = False
                            nas_id = (self.nas_id_fn() if self.nas_id_fn is not None else "") or id_za_oglas()
                            self.nas_id = nas_id
                            try:
                                self.oglas.zacni(self.streznik.vrata, self.streznik.odtis, self.nas_id, self.ime, prioriteta=nas_prio)
                            except TypeError:
                                self.oglas.zacni(self.streznik.vrata, self.streznik.odtis, self.nas_id, self.ime)
                        elif hasattr(self.oglas, "posodobi_prioriteto"):
                            try:
                                self.oglas.posodobi_prioriteto(nas_prio)
                            except Exception:
                                pass

                    return True

                if not self.streznik.zazeni():
                    if self._nacin == "mesh" and SAMODEJNA_REZERVA:
                        self._preidi_v_rezervo("zagon strežnika ni uspel")
                    return False

                self.nas_id = (self.nas_id_fn() if self.nas_id_fn is not None else "") or id_za_oglas()
                nas_prio = self.trenutna_prioriteta() if self._nacin == "rezerva" else PRIORITETA_LINUX
                try:
                    self.oglas.zacni(self.streznik.vrata, self.streznik.odtis, self.nas_id, self.ime, prioriteta=nas_prio)
                except TypeError:
                    self.oglas.zacni(self.streznik.vrata, self.streznik.odtis, self.nas_id, self.ime)
                if self._nacin == "rezerva":
                    print("[SafeerLink] računalnik gosti Safeer Link v rezervnem načinu (vrata %d, prioriteta %d)"
                          % (self.streznik.vrata, nas_prio), flush=True)
                else:
                    print("[SafeerLink] računalnik gosti Safeer Link (vrata %d)" % self.streznik.vrata, flush=True)

                if self._nacin == "mesh":
                    sosedje = self._povezani_sosedje()
                    tuji_mdns = self._tuji_clani_mdns(oglaseni, najden)
                    if len(sosedje) == 0 and len(tuji_mdns) > 0:
                        self._brez_sosedov_od = zdaj
                    self._zazeni_mesh()
                return True

            if self.streznik.tece() and not self._preizkus_zagnan_streznik:
                print("[SafeerLink] drug Safeer Link je spet na voljo; računalnik neha gostiti", flush=True)
                self._ustavi_mesh()
                self.oglas.koncaj()
                self.streznik.ustavi()
            return False

    def koncaj(self) -> None:
        self.ustavi_nadzor()
        with self._zaklep:
            self._ustavi_mesh()
            self.oglas.koncaj()
            self.streznik.ustavi()
            self._preizkus_mesh = False
            self._preizkus_zagnan_streznik = False
