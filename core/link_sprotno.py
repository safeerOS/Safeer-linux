"""Zakon solidarnosti, korak 5 na racunalniku: sprotno pretvarjanje za napravo, ki videa ne zna predvajati.

Naprava (televizor s Full HD dekodirnikom, telefon brez AV1 ...) poslje `video.stream` {url, fp?, token?, name,
mime?, width?, height?, seek_ms?, duration_ms?, size?}. Racunalnik izvirnik bere sproti (pripeto TLS s
potrdilom naprave ali racunalnika, ki video deli), ga s ffmpeg pretvori v H.264/AAC (strojno VAAPI, sicer
x264) v fragmentiran MP4, ki raste v predpomnilniku, in ga streze na `/live/<id>` streznika datotek
(link_datoteke): {id, url, fp, token}. Ko ga nihce ne bere vec ali ko bi zmanjkalo prostora, se ustavi.
`video.stream_stop` {id} ustavi takoj. Isti protokol kot Pretok.kt na Androidu. (link_pretok.py je nekaj drugega:
krajevni posrednik za predvajanje datotek z drugih naprav v lokalnem predvajalniku.)

ffmpeg izvirnika ne bere sam (pripetega potrdila ne zna preveriti): bere ga prek krajevnega posrednika
(127.0.0.1, skrivna pot, `Range` gre naprej), ki edini govori s pripetim virom.

Varnost (pregled 19. 10. 2026, ukaz zmore vsaka naprava z zmoznostjo "v"): zeton naprave gre samo pripetemu https;
zanka in povezavno-lokalni naslovi nikoli, domace omrezje samo z glavami toka brez poverilnic (VARNE_GLAVE); posrednik
ime razresi ob vsaki povezavi in se poveze na preverjeni naslov. ffmpeg sme samo HTTP prek posrednika, tudi za kose
seznama predvajanja. Seznam HLS posrednik prepise (vsak naslov -> nakljucen zeton kosa na posredniku), preusmeritvam
sledi sam; pravice glavnega vira (glave toka, zeton, domace omrezje) ima samo isti izvor, drug izvor je vgnezdena
zahteva (javni naslov, brez glav in zetona).
"""
from __future__ import annotations

import collections
import http.client
import http.server
import ipaddress
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import threading
import time
import urllib.parse
import uuid
from typing import Callable, Dict, List, Optional, Tuple

from core import budnost, os_deskriptorji, otroci

MB = 1024 * 1024
VISINA = 1080
BREZ_BRALCA_S = 60.0
NAJVEC_TOKOV = 8
VELIKOST_KOSA = 256 * 1024


class NapakaPretoka(Exception):
    """Kratka koda za napravo (napacna_zahteva, nedovoljen_cilj, ni_vira, ni_ffmpeg, preobremenjen, ni_prostora,
    napaka)."""


WINDOWS = os.name == "nt"


def mapa_predpomnilnika() -> str:
    if WINDOWS:
        return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "SafeerOS", "pretok")
    return os.path.join((os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")), "safeer-control", "pretok")


def _disk(mapa: str):
    """(skupaj, prosto) diska, na katerem je mapa (ali njen prvi obstojeci nadrejeni)."""
    pot = mapa
    while pot and not os.path.exists(pot):
        nad = os.path.dirname(pot)
        if nad == pot:
            break
        pot = nad
    u = shutil.disk_usage(pot or os.sep)
    return u.total, u.free


def rezerva(mapa: str) -> int:
    """Prostor, ki ga racunalnik vedno obdrzi zase: 10 % diska, 512 MB-2 GB (kot Pretvorba na Androidu)."""
    try:
        skupaj, _ = _disk(mapa)
        return max(512 * MB, min(2048 * MB, skupaj // 10))
    except OSError:
        return 2048 * MB


def prosto(mapa: str) -> int:
    try:
        return _disk(mapa)[1]
    except OSError:
        return -1


def _velikost(pot: str) -> int:
    try:
        return os.path.getsize(pot)
    except OSError:
        return 0


def ffmpeg_windows() -> str:
    """ffmpeg.exe na Windows: paket Safeer OS (LOCALAPPDATA/SafeerOS/ffmpeg, ffmpeg_win.py), winget, C:/ffmpeg."""
    import glob
    lokalno = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    kandidati = [os.path.join(lokalno, "SafeerOS", "ffmpeg", "bin", "ffmpeg.exe"),
                 os.path.join(lokalno, "Microsoft", "WinGet", "Links", "ffmpeg.exe"),
                 os.path.join("C:\\", "ffmpeg", "bin", "ffmpeg.exe")]
    kandidati += glob.glob(os.path.join(lokalno, "Microsoft", "WinGet", "Packages", "*FFmpeg*", "*", "bin", "ffmpeg.exe"))
    for k in kandidati:
        if os.path.isfile(k):
            return k
    return ""


#: Strojni kodirniki H.264, ki jih na Windows preizkusimo (nvenc/amf delujeta zanesljivo; QSV in MF "hw_encoding" na
#: starih Intelovih gonilnikih dajeta pokvarjen izhod ali napako - preizkus 2. 10. 2026, i5-4590 + HD 4600).
STROJNI_WINDOWS = ("h264_nvenc", "h264_amf")


def bitna_hitrost(velikost: int, trajanje_ms: int, sirina: int, visina: int) -> int:
    """Bitna hitrost izhoda (b/s) kot Pretvorba.bitnaHitrost: izvirnik x 1,6, 2-8 Mb/s pri 1080p; 0 = neznano."""
    if velikost <= 0 or trajanje_ms <= 0:
        return 0
    vir = velikost * 8000.0 / trajanje_ms
    izhod_visina = VISINA if visina > VISINA else max(1, visina)
    izhod_sirina = sirina * VISINA / visina if (visina > VISINA and sirina > 0) else max(1.0, float(sirina))
    delez = min(1.0, max(0.1, (izhod_sirina * izhod_visina) / (1920.0 * 1080.0)))
    return int(min(8_000_000.0 * delez, max(2_000_000.0 * delez, vir * 1.6)))


# ----------------------------------------------------------------------------- krajevni posrednik vira

#: ISO 639-1 -> ISO 639-2 (ffmpeg in vecina vsebnikov oznaci jezik s tremi crkami).
_JEZIK3 = {"en": "eng", "sl": "slv", "de": "ger", "fr": "fre", "es": "spa", "it": "ita", "pt": "por", "hr": "hrv",
           "sr": "srp", "ru": "rus", "hi": "hin", "ja": "jpn", "ko": "kor", "zh": "chi", "nl": "dut", "cs": "cze", "he": "heb", "pl": "pol", "sv": "swe", "da": "dan",
           "no": "nor", "fi": "fin", "el": "gre", "tr": "tur", "ar": "ara", "hu": "hun", "ro": "rum", "uk": "ukr", "sk": "slo",
           "bg": "bul", "mk": "mac", "id": "ind", "vi": "vie", "th": "tha"}
_JEZIK3_B = {"ger": "deu", "fre": "fra", "chi": "zho", "dut": "nld", "cze": "ces", "gre": "ell", "rum": "ron", "slo": "slk",
             "mac": "mkd"}
#: Stare oznake ISO 639-1, ki jih YouTube se uporablja (naprava posilja nove).
_STARI_JEZIKI = {"iw": "he", "in": "id", "ji": "yi"}
_OZNAKA_JEZIKA = re.compile(r"[a-z]{2,3}(-[a-z0-9]{2,8}){0,2}")


def _oznaka(o: str) -> str:
    """Oznaka jezika z malimi crkami, osnovni jezik v novi obliki (iw -> he)."""
    osnova, crta, ostalo = str(o or "").strip().lower().partition("-")
    return _STARI_JEZIKI.get(osnova, osnova) + crta + ostalo


#: Vsaka oblika oznake (slv, ger, deu) v dvocrkovno; bokmal in nynorsk sta norvescina.
_V_DVE = {tri: dve for dve, tri in _JEZIK3.items()}
_V_DVE.update({t: _V_DVE[b] for b, t in _JEZIK3_B.items()}, nb="no", nob="no", nn="no", nno="no")


def _enotna(o: str) -> str:
    """Oznaka z osnovnim jezikom v dvocrkovni obliki (slv-si -> sl-si), da se zelja in sled primerjata v isti."""
    osnova, crta, ostalo = _oznaka(o).partition("-")
    return _V_DVE.get(osnova, osnova) + crta + ostalo


def izberi_sled(oznake: List[str], jeziki: List[str]) -> int:
    """Indeks prve zvocne sledi, ki je v enem od `jeziki` (po vrsti zelja); 0, ce ni nobene."""
    oznake = [_enotna(o) for o in oznake]
    for j in map(_enotna, jeziki):
        for i, o in enumerate(oznake):
            if o == j:
                return i
        # Osnovni jezik (nl) velja tudi za sled z razlicico (nl-NL); zahtevana razlicica (es-419) samo zase.
        for i, o in enumerate(oznake):
            if o.partition("-")[0] == j:
                return i
    return 0


def jeziki_zahteve(polje) -> List[str]:
    """audio_langs iz video.stream: najvec 4 oznake jezika (en, slv, es-419, zh-Hans)."""
    if not isinstance(polje, list):
        return []
    izid = []
    for v in polje[:4]:
        v = str(v or "").strip().lower()
        if _OZNAKA_JEZIKA.fullmatch(v) and v not in izid:
            izid.append(v)
    return izid


def glave_zahteve(o) -> dict:
    """Glave zahteve za izvirnik, kot jih poslje naprava (Stremio proxyHeaders): najvec 16, brez prelomov vrstic,
    brez Range/Host/Content-Length (te doloca posrednik)."""
    if not isinstance(o, dict):
        return {}
    glave = {}
    for k, v in o.items():
        k, v = str(k or ""), str(v if v is not None else "")
        if not k or len(k) > 64 or len(v) > 2048 or any(c < " " for c in k) or "\r" in v or "\n" in v:
            continue
        if k.lower() in ("range", "host", "content-length"):
            continue
        glave[k] = v
        if len(glave) >= 16:
            break
    return glave


#: Glave toka brez poverilnic (Stremio proxyHeaders imajo pogosto User-Agent in Referer): tok z njimi sme tudi v
#: domace omrezje (Jellyfin, NAS). Vsaka druga glava (Authorization, Cookie, X-..., Proxy-...) samo javnemu naslovu.
VARNE_GLAVE = ("user-agent", "referer", "origin", "accept", "accept-language")


def v_domace_omrezje(glave: dict) -> bool:
    """Ali sme tok s temi glavami do naslova v domacem omrezju (dovoljeni_naslovi `zasebni`)."""
    return all(str(k).lower() in VARNE_GLAVE for k in glave)


# ----------------------------------------------------------------------------- cilji (pregled 19. 10. 2026)

#: Protokoli, ki jih smeta ffmpeg in ffprobe: samo navaden HTTP do nasega posrednika (tcp pod njim, crypto za sifrirane
#: kose HLS). Brez file, data, https/tls in httpproxy: preizkus s ffmpeg 6.1.1 (19. 10. 2026) - kos seznama HLS
#: `httpproxy://127.0.0.2:...` gre sicer naravnost na zanko, mimo posrednika in njegovih preverjanj.
PROTOKOLI_FFMPEG = "http,tcp,crypto"

#: 0.0.0.0/8 (Linux 0.0.0.0 poveze na zanko).
_TA_MREZA = ipaddress.ip_network("0.0.0.0/8")
#: IPv6 s prevajalnikom NAT64, ki nosi naslov IPv4 v zadnjih 32 bitih: dobro znana predpona (RFC 6052) in lokalna
#: predpona 64:ff9b:1::/48 (RFC 8215) - prevajalnik v omrezju jo lahko preslika na 127.0.0.1 ali 169.254.169.254.
#: Lokalne Python 3.12 steje med zasebne, zato je bil 64:ff9b:1::7f00:1 »zasebni« namesto prepovedan (pregled
#: 6. 11. 2026, kot TV PretokPravila).
NAT64 = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))
_NAT64_LOKALNA = NAT64[1]


def _biti(n: int, od: int, do: int) -> int:
    """Biti [od, do) 128-bitnega naslova `n` (0 = najvisji bit)."""
    return (n >> (128 - do)) & ((1 << (do - od)) - 1)


def _nat64_kandidati(ip) -> list:
    """CodeRabbit 9. 11. 2026: v lokalni predponi 64:ff9b:1::/48 dolzine predpone prevajalnika (RFC 6052: /48, /56,
    /64 ali /96) iz naslova ne razberemo - 64:ff9b:1:7f00:0:100:808:808 je pri /96 8.8.8.8, pri /48 pa 127.0.0.1.
    Vrne vse moznosti, /96 prva. Kratke oblike imajo bite 64-71 (»u«) nic; sicer je mozna samo /96. Moznost v
    0.0.0.0/8 se izpusti (nicle druge oblike, npr. 64:ff9b:1::a.b.c.d pri /48 da 0.0.0.0); ce ostane le taka, ostane
    /96 (prepovedan)."""
    n = int(ip)
    izid = [ipaddress.IPv4Address(n & 0xFFFFFFFF)]
    if not _biti(n, 64, 72):
        izid += [ipaddress.IPv4Address(v4) for v4 in (
            (_biti(n, 48, 64) << 16) | _biti(n, 72, 88),       # /48
            (_biti(n, 56, 64) << 24) | _biti(n, 72, 96),       # /56
            _biti(n, 72, 104))]                                # /64
    return [a for a in izid if a not in _TA_MREZA] or izid[:1]


def _vrsta_ip(ip) -> str:
    """Vrsta ze razvitega naslova (glej vrsta_naslova)."""
    if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved \
            or (ip.version == 4 and ip in _TA_MREZA):
        return "prepovedan"
    return "javni" if ip.is_global else "zasebni"


_STROGOST = {"javni": 0, "zasebni": 1, "prepovedan": 2}


def vgrajeni_ipv4(ip):
    """Naslov, ki ga je treba presoditi: IPv4, zavit v IPv6 (::ffff:a.b.c.d, 6to4 2002::/16, NAT64 obeh predpon,
    zastareli ::a.b.c.d), sicer `ip` sam. :: in ::1 ostaneta IPv6 (nedoloceni, zanka). Eno pravilo za vse preverbe
    naslovov v Linku (tok, preusmeritve, internet prek telefona)."""
    if ip.version != 6:
        return ip
    v4 = ip.ipv4_mapped or ip.sixtofour
    if v4 is None and ip in _NAT64_LOKALNA:
        # Dvoumen naslov presodimo po najstrozji moznosti (enaka strogost: /96).
        kandidati = _nat64_kandidati(ip)
        v4 = max(kandidati, key=lambda a: _STROGOST[_vrsta_ip(a)])
    if v4 is None and ip in NAT64[0]:
        v4 = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if v4 is None and int(ip) >> 32 == 0 and int(ip) > 1:     # ::a.b.c.d (zastarelo)
        v4 = ipaddress.IPv4Address(int(ip))
    return ip if v4 is None else v4


def vrsta_naslova(naslov: str) -> str:
    """Vrsta naslova IP: "javni", "zasebni" (domace omrezje, CGNAT, ULA ...) ali "prepovedan": zanka,
    povezavno-lokalni (tudi metapodatki oblaka 169.254.169.254), vecvrstni, rezervirani, nedoloceni - tudi zaviti
    v IPv6 (::ffff:127.0.0.1, 6to4, NAT64 64:ff9b::/96 in 64:ff9b:1::/48)."""
    try:
        ip = ipaddress.ip_address(str(naslov or "").split("%", 1)[0].strip("[]"))
    except ValueError:
        return "prepovedan"
    return _vrsta_ip(vgrajeni_ipv4(ip))


def _razresi(gostitelj: str, vrata: int) -> List[str]:
    """Vsi naslovi imena (getaddrinfo), po vrsti in brez ponovitev."""
    izid: List[str] = []
    for *_x, naslov in socket.getaddrinfo(gostitelj, vrata, type=socket.SOCK_STREAM):
        if naslov[0] not in izid:
            izid.append(naslov[0])
    return izid


def dovoljeni_naslovi(gostitelj: str, vrata: int, zasebni: bool) -> List[str]:
    """Naslovi, na katere se smemo povezati, sicer NapakaPretoka. Zanka in povezavno-lokalni nikoli (posrednik tece na
    tem racunalniku: sicer bi naprava prek njega dosegla storitve, ki poslusajo samo na 127.0.0.1), domace omrezje
    samo z `zasebni` (brez glav toka, ki jih je izbrala naprava). Ce kateri naslov imena ni dovoljen, ni nobeden."""
    if not gostitelj or not 0 < int(vrata) < 65536:
        raise NapakaPretoka("napacna_zahteva")
    try:
        naslovi = _razresi(gostitelj, vrata)
    except (OSError, UnicodeError):
        raise NapakaPretoka("ni_vira") from None
    if not naslovi:
        raise NapakaPretoka("ni_vira")
    for n in naslovi:
        vrsta = vrsta_naslova(n)
        if vrsta == "prepovedan" or (vrsta == "zasebni" and not zasebni):
            raise NapakaPretoka("nedovoljen_cilj")
    return naslovi


def _odpiralec(naslovi: List[str]) -> Callable[..., socket.socket]:
    """Kot socket.create_connection, a vedno na enega od ze preverjenih naslovov (ime se ne razresi znova)."""
    def odpri(naslov, timeout=None, *_a) -> socket.socket:
        napaka: Optional[OSError] = None
        for n in naslovi:
            try:
                return socket.create_connection((n, naslov[1]), timeout)
            except OSError as e:
                napaka = e
        raise napaka or OSError("ni naslova")
    return odpri


class _HttpNaNaslov(http.client.HTTPConnection):
    """HTTP, ki se poveze na preverjeni naslov; glava Host ostane ime."""

    def __init__(self, gostitelj: str, vrata: int, odpri: Callable[..., socket.socket], timeout: float) -> None:
        super().__init__(gostitelj, vrata, timeout=timeout)
        self._odpri = odpri

    def connect(self) -> None:  # noqa: D401 - http.client API
        self.sock = self._odpri((self.host, self.port), self.timeout)


class _HttpsNaNaslov(http.client.HTTPSConnection):
    """HTTPS (potrdilo overitelja, ime gostitelja) na preverjeni naslov."""

    def __init__(self, gostitelj: str, vrata: int, odpri: Callable[..., socket.socket], timeout: float) -> None:
        self._kontekst = ssl.create_default_context()
        super().__init__(gostitelj, vrata, timeout=timeout, context=self._kontekst)
        self._odpri = odpri

    def connect(self) -> None:  # noqa: D401 - http.client API
        surov = self._odpri((self.host, self.port), self.timeout)
        try:
            self.sock = self._kontekst.wrap_socket(surov, server_hostname=self.host)
        except Exception:
            surov.close()
            raise


def okolje_ffmpeg(vhod: str, okolje: Optional[dict] = None) -> dict:
    """Okolje za ffmpeg/ffprobe: http_proxy je nas posrednik, no_proxy in drugi posredniki sistema odpadejo - ffmpeg
    bi sicer z no_proxy (npr. "*") kose seznama predvajanja bral mimo posrednika."""
    izid = {k: v for k, v in (os.environ if okolje is None else okolje).items()
            if k.lower() not in ("http_proxy", "https_proxy", "all_proxy", "no_proxy", "ftp_proxy")}
    posrednik = _posrednik_vhoda(vhod)
    if posrednik:
        izid["http_proxy"] = posrednik
    return izid


def _posrednik_vhoda(vhod: str) -> str:
    """http://127.0.0.1:<vrata> nasega posrednika iz vhoda ffmpeg; prazno, ce vhod ni posrednik."""
    try:
        u = urllib.parse.urlsplit(str(vhod or ""))
        if u.scheme == "http" and u.hostname == "127.0.0.1" and u.port:
            return f"http://127.0.0.1:{u.port}"
    except ValueError:
        pass
    return ""


def zascita_vhoda(vhod: str) -> List[str]:
    """Moznosti pred vhodom ffmpeg/ffprobe: samo PROTOKOLI_FFMPEG in vsaka zahteva (tudi kosi HLS/DASH, ki jih ffmpeg
    sestavi sam) prek posrednika, ki cilj preveri."""
    posrednik = _posrednik_vhoda(vhod)
    return ["-protocol_whitelist", PROTOKOLI_FFMPEG] + (["-http_proxy", posrednik] if posrednik else [])


# ----------------------------------------------------------------------------- seznami HLS in preusmeritve

#: Seznam HLS posrednik prepise (ffmpeg relativne kose razresi glede na naslov posrednika -> 404, kosov https pa ne sme
#: odpreti sam). Meje: velikost seznama, naslovov v seznamu in zetonov kosov na tok (seznam v zivo se osvezuje:
#: najstarejsi odpadejo), dolzina naslova (MAX_URL_SIZE v ffmpeg), skoki preusmeritve.
NAJVEC_SEZNAM = 2 * MB
NAJVEC_KOSOV = 20000
NAJVEC_ZNAKOV_KOSOV = 16 * MB
NAJVEC_NASLOV = 4096
NAJVEC_PRESKOKOV = 5
_PREUSMERITVE = (301, 302, 303, 307, 308)

#: Oznake HLS z atributom URI (RFC 8216 in LL-HLS); ffmpeg 6.1 bere KEY, MAP in MEDIA.
_OZNAKE_Z_URI = ("#EXT-X-KEY:", "#EXT-X-SESSION-KEY:", "#EXT-X-MAP:", "#EXT-X-MEDIA:", "#EXT-X-I-FRAME-STREAM-INF:",
                 "#EXT-X-PRELOAD-HINT:", "#EXT-X-RENDITION-REPORT:", "#EXT-X-PART:", "#EXT-X-SESSION-DATA:")
#: ffmpeg (ff_get_line) konca vrstico pri \n, \r, \r\n in \0; delimo enako, da vidi iste vrstice kot mi.
_KONEC_VRSTICE = re.compile("\r\n|[\r\n\x00]")
_PRESLEDKI = " \t\n\v\f\r"          # av_isspace
_VARNI_ZNAKI = "!$&'()*+,/:;=?@[]~%"
_KONCNICA = re.compile(r"[A-Za-z0-9]{1,8}")


def _cist_naslov(naslov: str) -> str:
    """Absoluten naslov http(s) za vrstico zahteve: pot in poizvedba odstotno kodirani (brez presledkov, kontrolnih in
    ne-ASCII znakov), brez fragmenta, najvec NAJVEC_NASLOV znakov; sicer prazno."""
    try:
        u = urllib.parse.urlsplit(naslov)
        u.port                                  # ValueError ob napacnih vratih
    except ValueError:
        return ""
    if u.scheme not in ("http", "https") or not u.hostname \
            or any(c <= " " or c == "\x7f" or "\ud800" <= c <= "\udfff" for c in u.netloc):
        return ""
    pot = urllib.parse.quote(u.path or "/", safe=_VARNI_ZNAKI, errors="surrogateescape")
    poizvedba = urllib.parse.quote(u.query, safe=_VARNI_ZNAKI, errors="surrogateescape")
    izid = urllib.parse.urlunsplit((u.scheme, u.netloc, pot, poizvedba, ""))
    return izid if len(izid) <= NAJVEC_NASLOV else ""


def _izvor(naslov: str) -> Optional[Tuple[str, str, int]]:
    try:
        u = urllib.parse.urlsplit(naslov)
        shema = u.scheme.lower()
        return shema, (u.hostname or "").lower(), u.port or (443 if shema == "https" else 80)
    except ValueError:
        return None


def _isti_izvor(a: str, b: str) -> bool:
    """Shema, ime in vrata (privzeta vrata stejejo kot navedena)."""
    ia = _izvor(a)
    return ia is not None and ia[1] != "" and ia == _izvor(b)


def _koncnica(naslov: str) -> str:
    """Koncnica izvirnega kosa za naslov posrednika: novejsi ffmpeg (hls extension_picky) kos brez znane koncnice
    zavrne. Kot ffmpeg: koncnica poti ali sicer celega naslova."""
    for niz in (urllib.parse.urlsplit(naslov).path, naslov):
        rep = niz.rsplit(".", 1)
        if len(rep) == 2 and _KONCNICA.fullmatch(rep[1]):
            return "." + rep[1]
    return ""


def _atributi(niz: str) -> List[Tuple[str, str]]:
    """Atributi oznake, kot jih prebere ffmpeg (ff_parse_key_value): [(kljuc z '=', vrednost)], narekovaji in
    ubezni znaki odstranjeni. Isto branje kot ffmpeg, da ne ostane URI, ki ga ffmpeg vidi, mi pa ne."""
    izid: List[Tuple[str, str]] = []
    i, n = 0, len(niz)
    while True:
        while i < n and (niz[i] in _PRESLEDKI or niz[i] == ","):
            i += 1
        j = niz.find("=", i) if i < n else -1
        if j < 0:
            return izid
        kljuc, i, vrednost = niz[i:j + 1], j + 1, []
        if i < n and niz[i] == '"':
            i += 1
            while i < n and niz[i] != '"':
                if niz[i] == "\\":
                    if i + 1 >= n:
                        break
                    vrednost.append(niz[i + 1])
                    i += 2
                else:
                    vrednost.append(niz[i])
                    i += 1
            if i < n and niz[i] == '"':
                i += 1
        else:
            while i < n and niz[i] not in _PRESLEDKI and niz[i] != ",":
                vrednost.append(niz[i])
                i += 1
        izid.append((kljuc, "".join(vrednost)))


def prepisi_seznam(telo: bytes, osnova: str, vpisi: Callable[[str], str], mrtvi: str) -> Optional[bytes]:
    """Seznam HLS, v katerem vsak naslov (vrstica brez # in atribut URI) kaze na posrednik: naslov se razresi glede
    na pravi naslov seznama `osnova` in `vpisi(naslov)` vrne naslov posrednika; naslov, ki ni http(s) ali je predolg,
    dobi `mrtvi` (404). Oznaka z URI se sestavi znova (vsi URI izvirnika odpadejo, nas je zadnji - ffmpeg vzame
    zadnjega). None, ce je naslovov vec kot NAJVEC_KOSOV."""
    besedilo = telo.decode("utf-8", "surrogateescape")
    if besedilo.startswith("﻿"):
        besedilo = besedilo[1:]
    stevec = 0

    def naslov(uri: str) -> str:
        nonlocal stevec
        stevec += 1
        cist = _cist_naslov(urllib.parse.urljoin(osnova, uri.strip(_PRESLEDKI)))
        return vpisi(cist) if cist else mrtvi

    vrstice = []
    for vrstica in _KONEC_VRSTICE.split(besedilo):
        # Prazne vrstice ffmpeg preskoci; presledke na robu odstranimo, da ffmpeg vrstico razvrsti kot mi.
        vrstica = vrstica.strip()
        if not vrstica:
            continue
        if not vrstica.startswith("#"):
            vrstica = naslov(vrstica)
        elif vrstica.startswith(_OZNAKE_Z_URI):
            oznaka, _, ostanek = vrstica.partition(":")
            atributi = _atributi(ostanek)
            uri = [v for k, v in atributi if k == "URI="]
            if uri:
                drugi = ['%s"%s"' % (k, v.replace("\\", "\\\\").replace('"', '\\"')) for k, v in atributi if k != "URI="]
                vrstica = oznaka + ":" + ",".join(drugi + ['URI="%s"' % naslov(uri[-1])])
        if stevec > NAJVEC_KOSOV:
            return None
        vrstice.append(vrstica)
    return ("\n".join(vrstice) + "\n").encode("utf-8", "surrogateescape")


def _je_seznam(zacetek: bytes) -> bool:
    """Telo je seznam HLS (ffmpeg ga prepozna samo po #EXTM3U na zacetku; BOM odstranimo)."""
    return (zacetek[3:] if zacetek.startswith(b"\xef\xbb\xbf") else zacetek).startswith(b"#EXTM3U")


def _zacetek(r: http.client.HTTPResponse, n: int = 10) -> bytes:
    """Prvih n bajtov telesa (ali manj ob koncu), ne da bi cakali na cel kos toka."""
    zbrano = b""
    while len(zbrano) < n:
        kos = r.read1(n - len(zbrano))
        if not kos:
            break
        zbrano += kos
    return zbrano


def _cel_odgovor(r: http.client.HTTPResponse) -> bool:
    """200 ali 206, ki obsega celo telo (ffmpeg seznam odpre z Range: bytes=0-): delnega seznama ne prepisujemo."""
    if r.status == 200:
        return True
    m = re.fullmatch(r"bytes\s+0-(\d+)/(\d+|\*)", (r.getheader("Content-Range") or "").strip())
    return bool(m) and (m.group(2) == "*" or int(m.group(2)) == int(m.group(1)) + 1)


class _Kosi:
    """Naslovi iz seznamov enega toka: nakljucen zeton -> (pravi naslov, zaupan). Isti naslov dobi isti zeton (seznam
    v zivo se osvezuje); najvec NAJVEC_KOSOV in NAJVEC_ZNAKOV_KOSOV, najstarejsi odpadejo. Zivi s tokom (_viri)."""

    def __init__(self) -> None:
        self._po_zetonu: "collections.OrderedDict[str, Tuple[str, bool]]" = collections.OrderedDict()
        self._po_naslovu: Dict[Tuple[str, bool], str] = {}
        self._znakov = 0
        self._kljucavnica = threading.Lock()

    def vpisi(self, naslov: str, zaupan: bool) -> str:
        with self._kljucavnica:
            zeton = self._po_naslovu.get((naslov, zaupan))
            if zeton is not None:
                self._po_zetonu.move_to_end(zeton)
                return zeton
            zeton = secrets.token_urlsafe(12)
            self._po_zetonu[zeton] = (naslov, zaupan)
            self._po_naslovu[(naslov, zaupan)] = zeton
            self._znakov += len(naslov)
            while len(self._po_zetonu) > NAJVEC_KOSOV or self._znakov > NAJVEC_ZNAKOV_KOSOV:
                _, star = self._po_zetonu.popitem(last=False)
                del self._po_naslovu[star]
                self._znakov -= len(star[0])
            return zeton

    def naslov(self, zeton: str) -> Optional[Tuple[str, bool]]:
        with self._kljucavnica:
            return self._po_zetonu.get(zeton)

    def __len__(self) -> int:
        return len(self._po_zetonu)


class _Vir:
    """Izvirnik: pripeto HTTPS (odtis + zeton) ali navaden HTTP; vsaka zahteva nova povezava (Range gre naprej)."""

    def __init__(self, url: str, odtis: str, zeton: str, glave: Optional[dict] = None, zasebni: bool = False,
                 glavni: Optional["_Vir"] = None, zaupan: bool = True, skrivnost: str = "",
                 krajevna_vrata: int = 0) -> None:
        self.url = url
        #: Lastnik 5. 11. 2026 (Usenet za drugo napravo, core/link_usenet_pomoc): krajevni streznik lastnega pogona na
        #: 127.0.0.1 s TEMI vrati, ki ga je zagnal ta racunalnik sam (ne naslov iz sporocila). Samo glavni vir - kosi
        #: seznamov in preusmeritve (izpeljan) ga nimajo in gredo skozi dovoljeni_naslovi kot vsaka vgnezdena zahteva.
        self.krajevna_vrata = int(krajevna_vrata or 0)
        self.odtis = odtis
        self.zeton = zeton
        #: Glave zahteve za izvirnik (Stremio behaviorHints.proxyHeaders): brez njih streznik toka vrne 403.
        self.glave = dict(glave or {})
        #: Ali je cilj lahko v domacem omrezju (dovoljeni_naslovi).
        self.zasebni = zasebni
        #: Vir, ki ga je izbrala naprava; kosi seznamov in skoki preusmeritev so izpeljani iz njega.
        self.glavni = glavni or self
        #: Ali ima pravice glavnega vira (glave, zeton, domace omrezje): samo, dokler je vsak korak ostal na njegovem izvoru.
        self.zaupan = zaupan
        #: Pot toka na posredniku (samo glavni vir toka); prazno pri vgnezdeni zahtevi - njenega seznama ne prepisemo.
        self.skrivnost = skrivnost
        self.kosi = _Kosi() if glavni is None else glavni.kosi

    def izpeljan(self, url: str, zaupan: bool, zeton: bool = True) -> "_Vir":
        """Kos seznama ali skok preusmeritve: pravice glavnega vira samo za njegov izvor in samo, ce jih je imel ze
        tisti, ki je naslov dal (seznam ali preusmeritev drugega izvora ne vrne glav toka); sicer vgnezdena zahteva.
        `zeton`: False za skok preusmeritve - zahteve s kljucem ne sledijo preusmeritvam (AGENTS.md), tudi na isti
        pripeti izvor ne (streznik datotek Safeer Linka ne preusmerja)."""
        g = self.glavni
        if zaupan and g.zaupan and _isti_izvor(url, g.url):
            return _Vir(url, g.odtis, g.zeton if zeton else "", g.glave, g.zasebni, glavni=g)
        return _Vir(url, "", "", {}, False, glavni=g, zaupan=False)

    def preusmeritev(self, lokacija: str) -> "_Vir":
        """Naslednji skok (Location): samo http(s), nikoli s https na http (NapakaPretoka)."""
        # http.client glave bere kot latin-1: izvirne bajte vrnemo, ne-ASCII znake odstotno kodira _cist_naslov.
        surov = lokacija.encode("iso-8859-1", "replace").decode("utf-8", "surrogateescape")
        url = _cist_naslov(urllib.parse.urljoin(self.url, surov.strip(_PRESLEDKI)))
        if not url:
            raise NapakaPretoka("napaka")
        if (_izvor(self.url) or ("",))[0] == "https" and not url.startswith("https://"):
            raise NapakaPretoka("nedovoljen_cilj")
        return self.izpeljan(url, self.zaupan, zeton=False)

    def glave_zahteve(self, obseg: Optional[str]) -> dict:
        glave = {"User-Agent": "Safeer Control"}
        glave.update({k: v for k, v in self.glave.items() if k.lower() != "accept-encoding"})  # glave toka imajo prednost
        # Posrednik Content-Encoding ne posreduje, seznam pa mora prebrati: brez stiskanja.
        glave["Accept-Encoding"] = "identity"
        if self.zeton and self.pripeto():
            glave["X-Safeer-Token"] = self.zeton
        if obseg:
            glave["Range"] = obseg
        return glave

    def pripeto(self) -> bool:
        """Samo tak vir dobi zeton naprave: odtis potrdila se preveri, preden gre ven kak bajt zahteve."""
        return self.url.startswith("https://") and bool(self.odtis)

    def povezava(self) -> http.client.HTTPConnection:
        u = urllib.parse.urlsplit(self.url)
        https = u.scheme == "https"
        gostitelj, vrata = u.hostname or "", u.port or (443 if https else 80)
        if self.krajevna_vrata and not https and gostitelj == "127.0.0.1" and vrata == self.krajevna_vrata:
            return _HttpNaNaslov(gostitelj, vrata, _odpiralec(["127.0.0.1"]), 30.0)
        # Ime razresimo ob vsaki povezavi in se povezemo na preverjeni naslov (DNS rebinding: ime, ki je ob
        # video.stream kazalo na javni naslov, lahko zdaj kaze na 127.0.0.1).
        odpri = _odpiralec(dovoljeni_naslovi(gostitelj, vrata, self.zasebni))
        if https and self.odtis:
            from core import link_tls
            return link_tls._PripetaHttps(gostitelj, vrata, self.odtis, 30.0, odpri=odpri)
        if https:
            return _HttpsNaNaslov(gostitelj, vrata, odpri, 30.0)
        return _HttpNaNaslov(gostitelj, vrata, odpri, 30.0)

    def pot(self) -> str:
        u = urllib.parse.urlsplit(self.url)
        return (u.path or "/") + ("?" + u.query if u.query else "")


class _Posrednik(os_deskriptorji.RokCakanjaZahteve, http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):  # noqa: D401
        return

    def do_HEAD(self):  # noqa: N802
        self._naprej(True)

    def do_GET(self):  # noqa: N802
        self._naprej(False)

    def _prazen(self, koda: int) -> None:
        self.send_response(koda)
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()

    def _vir(self, sprotno: "Sprotno") -> Optional[_Vir]:
        pot = self.path
        if pot.startswith("http://"):
            # ffmpeg ima nas posrednik za HTTP proxy (zascita_vhoda): vsaka zahteva pride s polnim naslovom.
            try:
                u = urllib.parse.urlsplit(pot)
                lastni = (u.hostname, u.port) == ("127.0.0.1", self.server.server_address[1])
            except ValueError:
                return None
            if not lastni:
                return sprotno.vir_vgnezdene(pot)
            pot = u.path
        pot = pot.split("?")[0].strip("/")
        # /<skrivnost toka>/k/<zeton kosa>[.koncnica]: naslov iz prepisanega seznama (prepisi_seznam).
        skrivnost, kos, ostanek = pot.partition("/k/")
        if kos:
            return sprotno.vir_kosa(skrivnost, ostanek.split(".", 1)[0])
        return sprotno.vir_za(pot)

    def _odpri(self, vir: _Vir, metoda: str):
        """(povezava, odgovor, vir zadnjega skoka). Preusmeritvam sledi posrednik sam - ffmpeg glave Location ne dobi,
        zato vir s 301/302 prej ni delal nikoli -, najvec NAJVEC_PRESKOKOV; vsak skok gre skozi dovoljeni_naslovi
        (vir.povezava) in vir.preusmeritev (https -> http ne, glave in zeton samo na izvoru glavnega vira)."""
        for skok in range(NAJVEC_PRESKOKOV + 1):
            p = vir.povezava()
            try:
                p.request(metoda, vir.pot(), headers=vir.glave_zahteve(self.headers.get("Range")))
                r = p.getresponse()
                lokacija = r.getheader("Location") if r.status in _PREUSMERITVE else None
                if lokacija is None:
                    return p, r, vir
            except BaseException:
                p.close()
                raise
            p.close()
            if skok == NAJVEC_PRESKOKOV:
                break
            vir = vir.preusmeritev(lokacija)
        raise NapakaPretoka("napaka")

    def _seznam(self, r: http.client.HTTPResponse, vir: _Vir, zacetek: bytes) -> None:
        """Prepisan seznam HLS (prepisi_seznam): kosi, kljuci in seznami kakovosti prek posrednika z zetonom kosa
        tega toka; samo cel seznam do NAJVEC_SEZNAM, sicer 502."""
        telo = zacetek + r.read(NAJVEC_SEZNAM + 1 - len(zacetek))
        g = vir.glavni
        predpona = "http://127.0.0.1:%d/%s/k/" % (self.server.server_address[1], g.skrivnost)
        novo = None
        if len(telo) <= NAJVEC_SEZNAM and _cel_odgovor(r):
            novo = prepisi_seznam(telo, vir.url, lambda n: predpona + g.kosi.vpisi(n, vir.zaupan) + _koncnica(n),
                                  predpona + "-")
        if novo is None:
            _zapisi("sprotno: seznam predvajanja zavrnjen (prevelik, nepopoln ali prevec naslovov)")
            self._prazen(502)
            return
        self.send_response(200)
        # Standardna vrsta: naslov posrednika nima koncnice .m3u8, po kateri bi ffmpeg sicer seznam prepoznal.
        self.send_header("Content-Type", "application/vnd.apple.mpegurl")
        self.send_header("Content-Length", str(len(novo)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(novo)

    def _naprej(self, samo_glava: bool) -> None:
        sprotno: Sprotno = self.server.sprotno  # type: ignore[attr-defined]
        vir = self._vir(sprotno)
        if vir is None:
            self._prazen(404)
            return
        p = None
        try:
            try:
                p, r, vir = self._odpri(vir, "HEAD" if samo_glava else "GET")
            except NapakaPretoka as e:
                _zapisi(f"sprotno: posrednik zavrnil cilj ({e})")
                self._prazen(403 if str(e) == "nedovoljen_cilj" else 502)
                return
            except Exception:  # noqa: BLE001 - vir ni dosegljiv ali ima drugo potrdilo (link_tls.NeujemanjeOdtisa)
                self._prazen(502)
                return
            zacetek = b""
            if not samo_glava and r.status in (200, 206) and vir.glavni.skrivnost:
                zacetek = _zacetek(r)
                if _je_seznam(zacetek):
                    self._seznam(r, vir, zacetek)
                    return
            self.send_response(r.status)
            for ime in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
                if r.getheader(ime):
                    self.send_header(ime, r.getheader(ime))
            self.send_header("Connection", "close")
            self.end_headers()
            if samo_glava:
                return
            if zacetek:
                self.wfile.write(zacetek)
            while True:
                kos = r.read(VELIKOST_KOSA)
                if not kos:
                    break
                self.wfile.write(kos)
        except (OSError, ValueError, http.client.HTTPException):
            # Pokvarjen naslov ali odgovor (kos seznama predvajanja doloci tuj streznik) samo konca to zahtevo.
            pass
        finally:
            if p is not None:
                try:
                    p.close()
                except Exception:  # noqa: BLE001
                    pass


class _PosrednikStreznik(os_deskriptorji.BrezBujenja, http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


# ----------------------------------------------------------------------------- tok

class Tok:
    def __init__(self, ime: str, datoteka: str) -> None:
        self.id = str(uuid.uuid4())
        self.ime = ime
        self.datoteka = datoteka
        self.skrivnost = secrets.token_urlsafe(18)
        self.proces: Optional[subprocess.Popen] = None
        self.koncano = False
        self.napaka = ""
        self.zadnji_bralec = time.time()
        self.bralcev = 0
        self.zacetek = time.time()
        self.strojno = False
        self.kljucavnica = threading.Lock()

    def json(self) -> dict:
        return {"id": self.id, "name": self.ime, "done": self.koncano, "error": self.napaka,
                "bytes": os.path.getsize(self.datoteka) if os.path.exists(self.datoteka) else 0,
                "readers": self.bralcev, "hw": self.strojno}


class Sprotno:
    """Vsi sprotni tokovi tega racunalnika (en pretvornik naenkrat) in krajevni posrednik za ffmpeg."""

    def __init__(self, mapa: Optional[str] = None, ffmpeg: Optional[str] = None,
                 vaapi: Optional[Callable[[], Optional[str]]] = None,
                 strojni: Optional[Callable[[], Optional[str]]] = None) -> None:
        self.mapa = mapa or mapa_predpomnilnika()
        self._ffmpeg = ffmpeg
        self._vaapi = vaapi
        self._strojni = strojni          # Windows: ime strojnega kodirnika (h264_nvenc/h264_amf) ali None; preizkus se predpomni
        self._strojni_predpomnjen: Optional[str] = None
        self._strojni_preizkusen_za = ""
        self.tokovi: Dict[str, Tok] = {}
        self._viri: Dict[str, _Vir] = {}
        self._kljucavnica = threading.Lock()
        self._posrednik: Optional[_PosrednikStreznik] = None
        self._straza_tece = False

    # ---- orodja

    def ffmpeg(self) -> str:
        pot = self._ffmpeg or shutil.which("ffmpeg") or (ffmpeg_windows() if WINDOWS else "") or ""
        return pot if pot and os.path.isfile(pot) else ""

    def ffprobe(self) -> str:
        f = self.ffmpeg()
        ob = os.path.join(os.path.dirname(f), "ffprobe.exe" if WINDOWS else "ffprobe") if f else ""
        return ob if ob and os.path.isfile(ob) else (shutil.which("ffprobe") or ob)

    def programski_kodirnik(self) -> str:
        """Kodirnik brez posebne strojne opreme: x264 (Linux) ali Media Foundation (Windows, v sistemu)."""
        return "h264_mf" if WINDOWS else "libx264"

    def strojni_kodirnik(self) -> Optional[str]:
        """Windows: prvi od STROJNI_WINDOWS, ki dejansko kodira (kratek preizkus z lavfi; rezultat se predpomni za ta
        ffmpeg). Linux: None (strojno je VAAPI, glej vaapi())."""
        if self._strojni is not None:
            return self._strojni()
        if not WINDOWS:
            return None
        f = self.ffmpeg()
        if not f:
            return None
        if self._strojni_preizkusen_za == f:
            return self._strojni_predpomnjen
        najden = None
        for k in STROJNI_WINDOWS:
            try:
                r = subprocess.run([f, "-nostdin", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                                    "color=c=black:s=64x64:r=5", "-frames:v", "3", "-c:v", k, "-f", "null", "-"],
                                   capture_output=True, timeout=25, creationflags=_BREZ_OKNA)
            except (OSError, subprocess.TimeoutExpired):
                continue
            if r.returncode == 0:
                najden = k
                break
        self._strojni_predpomnjen, self._strojni_preizkusen_za = najden, f
        _zapisi(f"sprotno: strojni kodirnik {najden or 'ni'} (ffmpeg {f})")
        return najden

    def vaapi(self) -> Optional[str]:
        """Naprava za strojno kodiranje (Intel/AMD, kot link_zaslon.vaapi_naprava - brez uvoza, ker paket Safeer OS link_zaslon nima)."""
        if self._vaapi is not None:
            return self._vaapi()
        for ime in ("renderD128", "renderD129"):
            pot = os.path.join("/dev/dri", ime)
            if os.path.exists(pot):
                return pot
        return None

    def kodirniki(self) -> dict:
        """Za host.info: {strojno, kodirniki:[{vrsta, sirina, visina}], dekodirniki:[...]} ali {} brez ffmpeg."""
        if not self.ffmpeg():
            return {}
        strojno = bool(self.vaapi()) if not WINDOWS else bool(self.strojni_kodirnik())
        return {"strojno": strojno, "ffmpeg": True,
                "kodirniki": [{"vrsta": "avc", "sirina": 4096, "visina": 2304}],
                "dekodirniki": [{"vrsta": v, "sirina": 8192, "visina": 4320}
                                for v in ("avc", "hevc", "vp9", "vp8", "av1", "mpeg4", "mpeg2video", "h263")]}

    # ---- posrednik

    def _zazeni_posrednik(self) -> int:
        with self._kljucavnica:
            if self._posrednik is None:
                s = _PosrednikStreznik(("127.0.0.1", 0), _Posrednik)
                s.sprotno = self  # type: ignore[attr-defined]
                threading.Thread(target=s.serve_forever, name="safeer-pretok-posrednik", daemon=True).start()
                self._posrednik = s
            return self._posrednik.server_address[1]

    def vir_za(self, skrivnost: str) -> Optional[_Vir]:
        with self._kljucavnica:
            for k, v in self._viri.items():
                if secrets.compare_digest(k, skrivnost):
                    return v
        return None

    def vir_vgnezdene(self, url: str) -> Optional[_Vir]:
        """Zahteva, ki jo je ffmpeg sestavil sam iz seznama predvajanja (kos HLS/DASH, kljuc): samo javni naslov, brez
        glav toka in zetona, in samo, dokler kak tok tece (posrednik ni odprt posrednik za ves racunalnik)."""
        with self._kljucavnica:
            if not self._viri:
                return None
        return _Vir(url, "", "", {}, zasebni=False, zaupan=False)

    def vir_kosa(self, skrivnost: str, zeton: str) -> Optional[_Vir]:
        """Kos iz prepisanega seznama tega toka (zeton kosa velja samo s skrivnostjo toka in samo, dokler tok tece)."""
        glavni = self.vir_za(skrivnost)
        vnos = glavni.kosi.naslov(zeton) if glavni is not None else None
        return glavni.izpeljan(*vnos) if vnos is not None else None

    # ---- ukazi

    def predpreverba(self, p: dict) -> None:
        """Poceni preverbe pred drago pripravo vira (CodeRabbit 6. 11. 2026: Usenet za drugo napravo je prej prenesel NZB,
        porabil kvoto indeksatorja in odprl NNTP, sele zacni je nato rekel ni_ffmpeg, preobremenjen ali ni_prostora).
        Isti pogoji kot v zacni (ta jih preveri znova); NapakaPretoka s kodo."""
        if not self.ffmpeg():
            raise NapakaPretoka("ni_ffmpeg")
        trajanje_ms = int(p.get("duration_ms") or 0)
        seek_ms = max(0, int(p.get("seek_ms") or 0))
        with self._kljucavnica:
            zivi = [t for t in self.tokovi.values() if not t.koncano and not t.napaka]
        if any(t.bralcev > 0 for t in zivi):
            raise NapakaPretoka("preobremenjen")
        ocena = (8_000_000 // 8) * max(0, trajanje_ms - seek_ms) // 1000 * 12 // 10
        pr = prosto(self.mapa)
        umaknjeno = sum(_velikost(t.datoteka) for t in zivi)
        if 0 <= pr and pr + umaknjeno < ocena + rezerva(self.mapa):
            raise NapakaPretoka("ni_prostora")

    def zacni(self, p: dict, posiljatelj: str, streznik, krajevni: Optional[str] = None) -> dict:
        """`video.stream` -> {id, url, fp, token}; `streznik` je link_datoteke.StreznikDatotek (zazenemo ga, ce ne tece).
        [krajevni]: izvirnik je krajevni streznik Useneta, ki ga je zagnal TA racunalnik (core/link_usenet_pomoc) -
        url, fp, token in glave iz sporocila se takrat ne uporabijo."""
        krajevna_vrata = 0
        if krajevni is not None:
            m = re.fullmatch(r"http://127\.0\.0\.1:(\d{1,5})/[A-Za-z0-9_-]{16,}/video\.[a-z0-9]{1,8}", str(krajevni))
            if not m or not 0 < int(m.group(1)) < 65536:
                raise NapakaPretoka("napacna_zahteva")
            krajevna_vrata = int(m.group(1))
            p = {k: v for k, v in p.items() if k not in ("url", "fp", "token", "headers")}
            p["url"] = krajevni
        url = str(p.get("url") or "")
        odtis = str(p.get("fp") or "")
        zeton = str(p.get("token") or "")
        ime = os.path.basename(str(p.get("name") or "")).strip()[:120] or "video"
        glave = glave_zahteve(p.get("headers"))
        if not (url.startswith("https://") or url.startswith("http://")):
            raise NapakaPretoka("napacna_zahteva")
        if odtis and len(odtis) != 64:
            raise NapakaPretoka("napacna_zahteva")
        try:
            u = urllib.parse.urlsplit(url)
            gostitelj, vrata_vira = u.hostname or "", u.port or (443 if u.scheme == "https" else 80)
        except ValueError:
            raise NapakaPretoka("napacna_zahteva") from None
        if not gostitelj:
            raise NapakaPretoka("napacna_zahteva")
        # Zeton naprave samo pripetemu https (odtis se preveri pred posiljanjem): po http ga vidi vsak na poti,
        # nepripetemu https pa ga da vsak streznik s potrdilom overitelja (pregled 19. 10. 2026).
        if zeton and not (u.scheme == "https" and odtis):
            raise NapakaPretoka("napacna_zahteva")
        if not self.ffmpeg():
            raise NapakaPretoka("ni_ffmpeg")
        trajanje_ms = int(p.get("duration_ms") or 0)
        velikost = int(p.get("size") or 0)
        sirina = int(p.get("width") or 0)
        visina = int(p.get("height") or 0)
        seek_ms = max(0, int(p.get("seek_ms") or 0))
        jeziki = jeziki_zahteve(p.get("audio_langs"))     # zeleni jezik zvoka (TV: anglescina / slovenscina)
        os.makedirs(self.mapa, exist_ok=True)
        # En tok naenkrat: drugi bi oba zatikala. Tok, ki ga nihce ne bere vec, umaknemo - a sele, ko so vse preverbe
        # mimo: zavrnjena zahteva (prostor, cilj) ne sme ustaviti toka, ki dela (pregled 19. 10. 2026).
        with self._kljucavnica:
            zivi = [t for t in self.tokovi.values() if not t.koncano and not t.napaka]
        # CodeRabbit 5. 11. 2026: zaseden je samo tok, ki ga naprava res bere. Nov tok je imel zadnji_bralec = cas
        # nastanka, zato je neuspela povezava /live/<id> 60 s blokirala ponovni poskus in nov video.stream.
        if any(t.bralcev > 0 for t in zivi):
            raise NapakaPretoka("preobremenjen")
        # Prostor: ocena izhoda (najvec 8 Mb/s) + rezerva racunalnika; datoteke tokov, ki jih umaknemo, stejejo kot prosto.
        ocena = (8_000_000 // 8) * max(0, trajanje_ms - seek_ms) // 1000 * 12 // 10
        pr = prosto(self.mapa)
        umaknjeno = sum(_velikost(t.datoteka) for t in zivi)
        if 0 <= pr and pr + umaknjeno < ocena + rezerva(self.mapa):
            raise NapakaPretoka("ni_prostora")
        # Cilj preverimo ze zdaj, da naprava takoj izve zakaj ne (posrednik ga preveri se ob vsaki povezavi).
        # Glav s poverilnicami (Cookie, Authorization ...), ki jih je izbrala naprava, ne posiljamo v domace omrezje.
        zasebni = v_domace_omrezje(glave) and not krajevna_vrata
        if not krajevna_vrata:
            dovoljeni_naslovi(gostitelj, vrata_vira, zasebni=zasebni)
        for t in zivi:
            self.ustavi(t)
        with self._kljucavnica:      # tokovi se spreminjajo iz drugih niti (ustavi_ukaz, straza)
            v_rabi = {t.datoteka for t in self.tokovi.values()}
        for f in os.listdir(self.mapa):
            pot = os.path.join(self.mapa, f)
            if pot not in v_rabi:
                try:
                    os.remove(pot)
                except OSError:
                    pass
        t = Tok(ime, os.path.join(self.mapa, uuid.uuid4().hex + ".mp4"))
        vrata = self._zazeni_posrednik()
        with self._kljucavnica:
            self._viri[t.skrivnost] = _Vir(url, odtis, zeton, glave, zasebni=zasebni, skrivnost=t.skrivnost,
                                           krajevna_vrata=krajevna_vrata)
            self.tokovi[t.id] = t
            odvecni = []
            while len(self.tokovi) > NAJVEC_TOKOV:
                odvecni.append(self.tokovi.pop(next(iter(self.tokovi))))
        # Zunaj zaklepa: ustavi() ga vzame sam (navaden Lock) - znotraj je deveti tok ustavil vso storitev.
        for star in odvecni:
            self.ustavi(star)
        streznik.sprotno = self   # streznik datotek streze /live/<id> iz tega Sprotno (v testih svoj primerek)
        streznik.zazeni()
        from core.link_datoteke import krajevni_naslov
        osnova = streznik.osnova(krajevni_naslov())
        bitna = bitna_hitrost(velikost, trajanje_ms, sirina, visina)
        threading.Thread(target=self._pretvarjaj, args=(t, f"http://127.0.0.1:{vrata}/{t.skrivnost}", seek_ms, bitna, visina,
                                                         max(0, trajanje_ms - seek_ms), jeziki),
                         name="safeer-pretok", daemon=True).start()
        self._zazeni_strazo()
        return {"id": t.id, "url": f"{osnova}/live/{t.id}", "fp": streznik.odtis, "token": streznik.zeton_za(posiljatelj or "naprava")}

    def ustavi_ukaz(self, id_toka: str) -> bool:
        with self._kljucavnica:
            t = self.tokovi.pop(str(id_toka or ""), None)
        if t is None:
            return False
        self.ustavi(t)
        return True

    def stanje(self, id_toka: str) -> Optional[dict]:
        t = self.tokovi.get(str(id_toka or ""))
        return t.json() if t else None

    def ustavi(self, t: Tok) -> None:
        t.koncano = True
        pr = t.proces
        if pr is not None and pr.poll() is None:
            otroci.ustavi(pr)          # SIGTERM skupini, po 3 s SIGKILL (prej samo ffmpeg, brez cakanja po kill)
        with self._kljucavnica:
            self._viri.pop(t.skrivnost, None)
        if t.bralcev == 0:
            try:
                os.remove(t.datoteka)
            except OSError:
                pass

    # ---- ffmpeg

    def ukaz(self, vhod: str, izhod: str, seek_ms: int, bitna: int, visina_vira: int, vaapi: Optional[str],
             kodirnik: str = "", zvocna_sled: int = 0) -> List[str]:
        """Ukaz ffmpeg: strojno (VAAPI dekodiranje + kodiranje, CQP - edini nacin na Intelovem LP vhodu; na Windows
        h264_nvenc/h264_amf) ali programsko (x264; na Windows Media Foundation h264_mf, ki je v sistemu).
        Najvec 1080p, manjsega ne povecujemo; fragmentiran MP4 (2 s), da ga naprava bere sproti."""
        u = [self.ffmpeg(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y"] + zascita_vhoda(vhod)
        if seek_ms > 0:
            u += ["-ss", f"{seek_ms / 1000:.3f}"]
        lestvica = visina_vira <= 0 or visina_vira > VISINA
        kodirnik = kodirnik or self.programski_kodirnik()
        if vaapi:
            u += ["-hwaccel", "vaapi", "-hwaccel_device", vaapi, "-hwaccel_output_format", "vaapi", "-i", vhod]
            u += ["-vf", (f"scale_vaapi=w=-2:h={VISINA}:format=nv12" if lestvica else "scale_vaapi=format=nv12")]
            u += ["-c:v", "h264_vaapi", "-rc_mode", "CQP", "-qp", "23", "-profile:v", "high"]
        else:
            u += ["-i", vhod]
            if lestvica:
                u += ["-vf", f"scale=-2:'min(ih,{VISINA})'"]
            # Brez podatka o izvirniku: 5 Mb/s pri 1080p, 3 Mb/s pri 720p, 2 Mb/s manj (kot bitna_hitrost zgoraj).
            privzeta = 5_000_000 if (visina_vira <= 0 or visina_vira >= 1080) else (3_000_000 if visina_vira >= 720 else 2_000_000)
            if kodirnik == "libx264":
                u += ["-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-pix_fmt", "yuv420p"]
                if bitna > 0:
                    u += ["-b:v", str(bitna), "-maxrate", str(int(bitna * 1.5)), "-bufsize", str(bitna * 2)]
                else:
                    u += ["-crf", "22"]
            elif kodirnik == "h264_nvenc":
                u += ["-c:v", "h264_nvenc", "-preset", "p4", "-profile:v", "high", "-pix_fmt", "yuv420p"]
                u += (["-rc", "vbr", "-b:v", str(bitna), "-maxrate", str(int(bitna * 1.5)), "-bufsize", str(bitna * 2)]
                      if bitna > 0 else ["-rc", "vbr", "-cq", "23", "-b:v", "0"])
            elif kodirnik == "h264_amf":
                u += ["-c:v", "h264_amf", "-quality", "speed", "-profile:v", "high", "-pix_fmt", "yuv420p"]
                u += (["-rc", "vbr_peak", "-b:v", str(bitna), "-maxrate", str(int(bitna * 1.5))]
                      if bitna > 0 else ["-rc", "cqp", "-qp_i", "23", "-qp_p", "23"])
            else:
                # Media Foundation (Windows): programski kodirnik sistema; strojnega (hw_encoding) ne uporabljamo.
                u += ["-c:v", "h264_mf", "-rate_control", "cbr", "-b:v", str(bitna if bitna > 0 else privzeta),
                      "-pix_fmt", "nv12"]
        u += ["-c:a", "aac", "-b:a", "160k", "-ac", "2", "-sn", "-dn", "-map", "0:v:0", "-map", "0:a:%d?" % max(0, int(zvocna_sled)),
              "-f", "mp4", "-movflags", "frag_keyframe+empty_moov+default_base_moof", "-frag_duration", "2000000", izhod]
        return u

    def _cel(self, datoteka: str, velikost: int, pricakovano_ms: int) -> bool:
        if velikost <= MB:
            return False
        if pricakovano_ms <= 0:
            return True
        ffprobe = self.ffprobe()
        try:
            izpis = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", datoteka],
                                   capture_output=True, text=True, timeout=15, creationflags=_BREZ_OKNA).stdout.strip()
            return float(izpis) * 1000 >= pricakovano_ms * 0.95
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return False

    def zvocna_sled(self, vhod: str, jeziki: List[str]) -> int:
        """Katera zvocna sled vira je v zelenem jeziku (ffprobe, oznaka language): indeks med zvocnimi sledmi, 0 =
        prva (tudi ce jezika ne najdemo ali ga vir ne navaja). Lastnik, 11. 10. 2026: pretvorba je vzela privzeto
        sled (sinhronizacijo), cetudi je gledalec zelel anglescino."""
        if not jeziki:
            return 0
        try:
            izpis = subprocess.run([self.ffprobe()] + zascita_vhoda(vhod) + [
                                    "-v", "error", "-select_streams", "a", "-show_entries",
                                    "stream_tags=language", "-of", "csv=p=0", vhod],
                                   capture_output=True, text=True, timeout=20, creationflags=_BREZ_OKNA,
                                   env=okolje_ffmpeg(vhod)).stdout
        except (OSError, subprocess.TimeoutExpired):
            return 0
        oznake = [v.strip().lower() for v in izpis.splitlines()]
        return izberi_sled(oznake, jeziki)

    def _pretvarjaj(self, t: Tok, vhod: str, seek_ms: int, bitna: int, visina_vira: int, pricakovano_ms: int = 0,
                    jeziki: Optional[List[str]] = None) -> None:
        sled = self.zvocna_sled(vhod, jeziki or [])
        # Poskusi: (vaapi naprava, ime kodirnika) - najprej strojno, nato programsko.
        if WINDOWS:
            strojni = self.strojni_kodirnik()
            poskusi = ([(None, strojni)] if strojni else []) + [(None, self.programski_kodirnik())]
        else:
            vaapi = self.vaapi()
            poskusi = ([(vaapi, "h264_vaapi")] if vaapi else []) + [(None, self.programski_kodirnik())]
        for naprava, kodirnik in poskusi:
            if t.koncano:
                return
            t.strojno = naprava is not None or kodirnik in STROJNI_WINDOWS
            try:
                # Svoja skupina in pospravljanje ob izhodu (core/otroci.py, naloga 41).
                t.proces = otroci.zazeni(self.ukaz(vhod, t.datoteka, seek_ms, bitna, visina_vira, naprava, kodirnik,
                                                   zvocna_sled=sled),
                                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=_BREZ_OKNA,
                                         env=okolje_ffmpeg(vhod), dolgoziv=True)
            except OSError as e:
                t.napaka = "napaka"; t.koncano = True
                _zapisi(f"pretok {t.ime}: ffmpeg se ni zagnal ({e})")
                return
            if t.koncano:
                # ustavi() je tekel med preverbo zgoraj in zagonom, procesa se ni videl: ffmpeg ne sme ostati
                # (preizkus 19. 10. 2026: osirotel pretvornik je tekel naprej).
                otroci.ustavi(t.proces, rok=0)
                t.proces.communicate()
                return
            _, err = t.proces.communicate()
            koda = t.proces.returncode
            velikost = os.path.getsize(t.datoteka) if os.path.exists(t.datoteka) else 0
            if t.koncano:
                return
            # VAAPI ob koncu vira javi "Cannot allocate memory" (koda 244), ceprav je izhod cel: izhod stejemo za
            # uspeh, ce je dolg vsaj 95 % pricakovanega (ffprobe) ali - brez podatka o trajanju - vecji od 1 MB.
            if koda == 0 or self._cel(t.datoteka, velikost, pricakovano_ms):
                _zapisi(f"pretok {t.ime}: koncan ({velikost} B, {kodirnik}, koda {koda})")
                t.koncano = True
                return
            _zapisi(f"pretok {t.ime}: {kodirnik} ni uspel (koda {koda}): {(err or b'').decode('utf-8', 'replace').strip()[:300]}")
            try:
                os.remove(t.datoteka)
            except OSError:
                pass
        t.napaka = "napaka"
        t.koncano = True

    # ---- strezba /live/<id> (klice link_datoteke)

    def postrezi(self, obravnava, id_toka: str, samo_glava: bool) -> None:
        t = self.tokovi.get(str(id_toka or ""))
        if t is None:
            telo = b"ni takega toka"
            obravnava.send_response(404); obravnava.send_header("Content-Type", "text/plain")
            obravnava.send_header("Content-Length", str(len(telo))); obravnava.end_headers(); obravnava.wfile.write(telo)
            return
        obravnava.send_response(200)
        obravnava.send_header("Content-Type", "video/mp4")
        obravnava.send_header("Transfer-Encoding", "chunked")
        obravnava.send_header("Cache-Control", "no-store")
        obravnava.send_header("Connection", "close")
        obravnava.end_headers()
        if samo_glava:
            return
        with t.kljucavnica:
            t.bralcev += 1
        poslano = 0
        cakam = 0
        # Streznik datotek pove, ali naprava tok se sme dobiti (odvzem predvajalnika ali umik iz kroga konca tudi tok,
        # ki ze tece - core/link_datoteke._Straza; sedmi pregled, 25. 10. 2026).
        se_velja = getattr(obravnava, "safeer_se_velja", None)
        try:
            while True:
                if se_velja is not None and not se_velja():
                    break
                t.zadnji_bralec = time.time()
                budnost.dotik()      # naprava gleda sprotno pretvorjen tok: racunalnik medtem ne zaspi sam
                dolzina = os.path.getsize(t.datoteka) if os.path.exists(t.datoteka) else 0
                if dolzina > poslano:
                    with open(t.datoteka, "rb") as d:
                        d.seek(poslano)
                        while poslano < dolzina:
                            kos = d.read(min(VELIKOST_KOSA, dolzina - poslano))
                            if not kos:
                                break
                            obravnava.wfile.write(b"%x\r\n" % len(kos) + kos + b"\r\n")
                            poslano += len(kos)
                    obravnava.wfile.flush()
                    cakam = 0
                    continue
                if t.koncano:
                    break
                cakam += 1
                if cakam > 600:   # 60 s brez novih podatkov: pretvornik je obstal
                    break
                time.sleep(0.1)
            obravnava.wfile.write(b"0\r\n\r\n")
            obravnava.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            with t.kljucavnica:
                t.bralcev -= 1
            t.zadnji_bralec = time.time()
            if t.koncano and t.bralcev == 0 and t.napaka:
                try:
                    os.remove(t.datoteka)
                except OSError:
                    pass

    # ---- straza

    def _zazeni_strazo(self) -> None:
        with self._kljucavnica:
            if self._straza_tece:
                return
            self._straza_tece = True
        threading.Thread(target=self._straza, name="safeer-pretok-straza", daemon=True).start()

    def _straza(self) -> None:
        while True:
            time.sleep(5)
            with self._kljucavnica:
                tokovi = list(self.tokovi.values())
            if not any(not t.koncano for t in tokovi):
                with self._kljucavnica:
                    self._straza_tece = False
                return
            for t in tokovi:
                if t.koncano:
                    continue
                try:
                    if t.bralcev == 0 and time.time() - t.zadnji_bralec > BREZ_BRALCA_S:
                        _zapisi(f"pretok {t.ime}: nihce ga ne bere, ustavljam")
                        self.ustavi(t)
                    elif 0 <= prosto(self.mapa) < rezerva(self.mapa):
                        _zapisi(f"pretok {t.ime}: zmanjkalo prostora, ustavljam")
                        t.napaka = "ni_prostora"
                        self.ustavi(t)
                except Exception as e:  # noqa: BLE001 - straza ne sme umreti (_straza_tece bi ostal True za vedno)
                    _zapisi(f"pretok {t.ime}: straza: {type(e).__name__}: {e}")


#: Podprocesi na Windows brez konzolnega okna (CREATE_NO_WINDOW); drugje 0.
_BREZ_OKNA = 0x08000000 if WINDOWS else 0


def _zapisi(besedilo: str) -> None:
    try:
        from core import os_stabilnost
        os_stabilnost.zapisi("safeer-control", besedilo)
    except Exception:  # noqa: BLE001
        pass
    if WINDOWS:
        try:
            print("[SafeerSprotno] " + besedilo, flush=True)
        except Exception:  # noqa: BLE001
            pass


_SPROTNO: Optional[Sprotno] = None
_SPROTNO_KLJUC = threading.Lock()


def sprotno() -> Sprotno:
    """En Sprotno na proces (Control)."""
    global _SPROTNO
    with _SPROTNO_KLJUC:
        if _SPROTNO is None:
            _SPROTNO = Sprotno()
        return _SPROTNO
