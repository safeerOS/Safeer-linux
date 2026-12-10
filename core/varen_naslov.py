"""Skupen preverjevalnik naslovov za prenose po omrezju (L1, Suricode 8548b334).

Zakaj: vec klicev je uporabljalo gol ``urllib.request.urlopen`` z naslovom, ki ga doloci uporabnikova
nastavitev ali vsebina strani. Brez preverbe je sel skozi tudi ``file:///etc/passwd`` (branje lokalne
datoteke) ali ``http://169.254.169.254/...`` (SSRF v krajevno omrezje), preusmeritvam pa se je sledilo
brez preverbe cilja.

Pravila (enaka za zacetni naslov in za vsak skok preusmeritve):
- dovoljen je samo ``https``; ``http`` samo na javnega gostitelja, ce klicatelj to izrecno dovoli
  (``dovoli_http=True``, npr. javni seznami IPTV), ali samo na localhost/povratni naslov, ce klicatelj
  to izrecno dovoli (``http_lokalno=True``, npr. Chatwoot na tem racunalniku);
- vse drugo (``file://``, ``ftp://``, ``gopher://`` ...) je zavrnjeno;
- poverilnice v naslovu so zavrnjene;
- gostitelj, ki je dobesedni IP, mora biti javen (``is_global``), razen povratnega naslova pri
  ``http_lokalno=True`` in samo za ``http``;
- gostitelj, ki je ime, se razresi z DNS in je zavrnjen, ce je KATERIKOLI naslov ne-javen (zasebni,
  povratni, povezavno-lokalni, CGNAT, rezervirani) - kot ``PreverjenSkok`` v ``core/os_media.py``,
  da imena z javnim IN zasebnim naslovom ne gresta skozi (DNS rebinding);
- preusmeritev s ``https`` na ``http`` je zavrnjena;
- povezava gre samo na naslove, preverjene tu (pripeta povezava, vzorec iz ``core/os_media.py``),
  ime se med preverbo in povezavo ne razresi znova.

Izjema ``razresi_dns=False`` velja samo za naslov streznika, ki ga je uporabnik izrecno nastavil in
kamor gre zeton (Chatwoot): tam se se vedno preverita shema in dobesedni IP, ime pa se ne razresuje,
ker je gostitelj izbira upravljavca in ker preusmeritve tam sploh niso dovoljene.
"""
from __future__ import annotations

import http.client
import ipaddress
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional


class ZavrnjenNaslov(ValueError):
    """Naslov ni dovoljen za prenos po omrezju."""


_LOKALNE_KONCNICE = (".local", ".lan", ".home.arpa")


def _ni_javen(naslov: str) -> bool:
    """Naslov, ki ni javen (zasebni, zanka, povezavno-lokalni, CGNAT, rezervirani ...); ::ffff:a.b.c.d kot IPv4."""
    try:
        ip = ipaddress.ip_address(naslov.split("%", 1)[0])
    except ValueError:
        return True
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return not ip.is_global


def _je_lokalno_ime(gostitelj: str) -> bool:
    g = (gostitelj or "").lower()
    return g == "localhost" or g.endswith(_LOKALNE_KONCNICE)


def _naslovi(gostitelj: str, vrata: int) -> list[str]:
    """Vsi naslovi imena (getaddrinfo enkrat), po vrsti in brez ponovitev."""
    try:
        izid: list[str] = []
        for *_x, naslov in socket.getaddrinfo(gostitelj, vrata, type=socket.SOCK_STREAM):
            if naslov[0] not in izid:
                izid.append(naslov[0])
        return izid
    except (OSError, UnicodeError) as napaka:
        raise ZavrnjenNaslov(f"naslova ni mogoce razresiti: {gostitelj}") from napaka


def _privzeta_vrata(deli) -> int:
    return deli.port or (443 if deli.scheme == "https" else 80)


def preveri_naslov(url: str, *, dovoli_http: bool = False, http_lokalno: bool = False,
                   razresi_dns: bool = True) -> str:
    """Preveri naslov in vrne isti naslov, ce je dovoljen, sicer zavrne z ZavrnjenNaslov."""
    try:
        deli = urllib.parse.urlsplit(str(url or "").strip())
        deli.port  # neveljavna vrata sprozijo ValueError
    except ValueError as napaka:
        raise ZavrnjenNaslov(f"neveljaven naslov: {url!r}") from napaka
    gostitelj = (deli.hostname or "").lower()
    if not gostitelj or deli.username or deli.password:
        raise ZavrnjenNaslov("naslov brez gostitelja ali s poverilnicami ni dovoljen")
    if deli.scheme == "https":
        pass
    elif deli.scheme == "http":
        if _je_lokalno_ime(gostitelj):
            if not http_lokalno:
                raise ZavrnjenNaslov("http na krajevno ime ni dovoljen")
        else:
            try:
                ip = ipaddress.ip_address(gostitelj)
            except ValueError:
                ip = None
            if ip is not None:
                if ip.is_loopback:
                    if not http_lokalno:
                        raise ZavrnjenNaslov("http na povratni naslov ni dovoljen")
                elif ip.is_global:
                    if not dovoli_http:
                        raise ZavrnjenNaslov("http na javnega gostitelja ni dovoljen")
                else:
                    raise ZavrnjenNaslov("http na zasebni IP ni dovoljen")
            elif not dovoli_http:
                raise ZavrnjenNaslov("http na javnega gostitelja ni dovoljen")
    else:
        raise ZavrnjenNaslov(f"shema {deli.scheme!r} ni dovoljena (samo http(s))")
    # Gostitelj: dobesedni IP mora biti javen, razen povratnega pri http_lokalno in samo za http.
    try:
        ip = ipaddress.ip_address(gostitelj)
    except ValueError:
        ip = None
    if ip is not None:
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if ip.is_loopback:
            if not (http_lokalno and deli.scheme == "http"):
                raise ZavrnjenNaslov("povratni naslov ni dovoljen")
        elif not ip.is_global:
            raise ZavrnjenNaslov("zasebni ali rezervirani IP ni dovoljen")
        return str(url).strip()
    # Ime: krajevno ime samo za http_lokalno; drugace razresi DNS in zavrni, ce je katerikoli naslov ne-javen.
    if _je_lokalno_ime(gostitelj):
        if not (http_lokalno and deli.scheme == "http"):
            raise ZavrnjenNaslov("krajevno ime ni dovoljeno")
        return str(url).strip()
    if razresi_dns:
        naslovi = _naslovi(gostitelj, _privzeta_vrata(deli))
        if not naslovi or any(_ni_javen(n) for n in naslovi):
            raise ZavrnjenNaslov(f"gostitelj {gostitelj} se razresi v ne-javen naslov")
    return str(url).strip()


def _pripni(zahteva, gostitelj: str, vrata: int) -> list[str]:
    """Razresi ime enkrat in si zapomni naslove (povezava gre samo nanje)."""
    naslovi = _naslovi(gostitelj, vrata)
    zahteva._varen_pripeto = (gostitelj.lower(), vrata, naslovi)
    return naslovi


class VarenSkok(urllib.request.HTTPRedirectHandler):
    """Preusmeritev: vsak skok posebej - samo http(s), nikoli s https na http, nikoli v krajevno
    omrezje, ce izvor ni krajevni. Cilj se razresi in pripne tu, da se povezava ne razresi znova."""

    def __init__(self, *, dovoli_http: bool = False, http_lokalno: bool = False,
                 razresi_dns: bool = True):
        super().__init__()
        self._dovoli_http = dovoli_http
        self._http_lokalno = http_lokalno
        self._razresi_dns = razresi_dns

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        star = urllib.parse.urlsplit(req.full_url)
        try:
            preveri_naslov(newurl, dovoli_http=self._dovoli_http, http_lokalno=self._http_lokalno,
                           razresi_dns=self._razresi_dns)
        except ZavrnjenNaslov as napaka:
            raise urllib.error.HTTPError(req.full_url, code, f"preusmeritev zavrnjena: {napaka}",
                                         headers, fp) from napaka
        nov = urllib.parse.urlsplit(newurl)
        if star.scheme == "https" and nov.scheme != "https":
            raise urllib.error.HTTPError(req.full_url, code, "preusmeritev s https na http",
                                         headers, fp)
        izid = super().redirect_request(req, fp, code, msg, headers, newurl)
        if izid is None:
            return None
        try:
            _pripni(izid, nov.hostname or "", _privzeta_vrata(nov))
        except ZavrnjenNaslov as napaka:
            raise urllib.error.URLError(napaka) from None
        return izid


def _odpiralec_naslovov(naslovi: list[str]):
    """Kot socket.create_connection, a vedno na enega od ze preverjenih naslovov (ime se ne razresi znova)."""
    def odpri(naslov, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
        napaka: Optional[OSError] = None
        for n in naslovi:
            try:
                return socket.create_connection((n, naslov[1]), timeout, source_address)
            except OSError as e:
                napaka = e
        raise napaka or OSError("ni naslova")
    return odpri


def _pripeta_povezava(osnova, req):
    """Razred povezave za to zahtevo: samo na naslove iz _pripni."""
    deli = urllib.parse.urlsplit(req.full_url)
    gostitelj, vrata = (deli.hostname or "").lower(), _privzeta_vrata(deli)
    pripeto = getattr(req, "_varen_pripeto", None)
    if pripeto is None and gostitelj and req.host == deli.netloc:
        try:
            _pripni(req, gostitelj, vrata)
        except ZavrnjenNaslov as napaka:
            raise urllib.error.URLError(napaka) from None
        pripeto = req._varen_pripeto

    class Povezava(osnova):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            if pripeto and (str(self.host).lower(), self.port) == pripeto[:2]:
                self._create_connection = _odpiralec_naslovov(pripeto[2])
    return Povezava


class _PripetHttp(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_pripeta_povezava(http.client.HTTPConnection, req), req)


class _PripetHttps(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_pripeta_povezava(http.client.HTTPSConnection, req), req,
                            context=self._context)


def odpri_varno(url: str, *, glave: Optional[dict] = None, podatki=None, metoda: Optional[str] = None,
                timeout: float = 30, dovoli_http: bool = False, http_lokalno: bool = False,
                razresi_dns: bool = True):
    """Odpre naslov po preverbi (preveri_naslov) in s preverbo vsake preusmeritve; vrne odgovor
    (kontekstni upravitelj, kot urllib.request.urlopen)."""
    preveri_naslov(url, dovoli_http=dovoli_http, http_lokalno=http_lokalno, razresi_dns=razresi_dns)
    zahteva = urllib.request.Request(url, data=podatki, method=metoda, headers=dict(glave or {}))
    deli = urllib.parse.urlsplit(url)
    _pripni(zahteva, deli.hostname or "", _privzeta_vrata(deli))
    odpiralec = urllib.request.build_opener(
        VarenSkok(dovoli_http=dovoli_http, http_lokalno=http_lokalno, razresi_dns=razresi_dns),
        _PripetHttp(), _PripetHttps())
    return odpiralec.open(zahteva, timeout=timeout)
