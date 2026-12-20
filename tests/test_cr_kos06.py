"""Najdbe pregleda CodeRabbit, kos 06 (20. 12. 2026): en proces (delo na glavni niti), programi iz povezav, DoH (star
naslov po blokadi), zasciten video (sporocilo WebKit2GTK 4.1), IMDb po naslovu, preverba kanalov IPTV (piskotek, kodirana
pot Xtream), izvirni jeziki (odgovor brez glave), preusmeritve Jellyfin in opisi prenosov za naprave.

Brez omrezja in brez naprav: DoH, Wikidata, Cinemeta in motor torrentov so lazni predmeti, streznik HLS tece na
127.0.0.1, nastavitve in zapisi so v zacasnih mapah."""
import http.server
import io
import json
import os
import pathlib
import threading
import time
import urllib.request

import pytest

from core import (doh_proxy, drm, en_proces, external_apps, imdb_po_naslovu, izvirni_jezik, kanali_iptv, link_datoteke,
                  media_servers)

TU = pathlib.Path(__file__).resolve().parents[1]
ROK = 5.0


def _pocakaj(pogoj, rok=ROK):
    konec = time.monotonic() + rok
    while time.monotonic() < konec:
        if pogoj():
            return True
        time.sleep(0.01)
    return bool(pogoj())


# ---------------------------------------------------------------- en proces: delo na glavni niti (core/en_proces.py)

def _po_roku(**k):
    """Klic iz druge niti, ko glavna zanka ne tece: vrne (izid klica, seznam izvedb dela)."""
    izvedbe, izid = [], {}
    nit = threading.Thread(target=lambda: izid.setdefault(
        "v", en_proces.na_glavni(lambda: izvedbe.append(1) or "narejeno", cas=0.2, privzeto="rok", **k)))
    nit.start()
    nit.join(ROK)
    return izid.get("v"), izvedbe


def _zavrti_glavno_zanko():
    from gi.repository import GLib
    kontekst = GLib.MainContext.default()
    for _ in range(50):
        if not kontekst.iteration(False):
            break


def test_delo_preklicano_ob_roku_se_pozneje_ne_izvede():
    pytest.importorskip("gi")
    # Klicatelj po roku naredi isto po drugi poti (privzeti brskalnik, locen Control): pozno delo bi bilo drugo dejanje.
    izid, izvedbe = _po_roku(preklici_ob_roku=True)
    assert izid == "rok"
    _zavrti_glavno_zanko()
    assert izvedbe == [], "delo se je po roku in rezervi klicatelja vseeno izvedlo"


def test_brez_preklica_pozno_delo_ostane():
    pytest.importorskip("gi")
    # Klicatelji brez rezerve (zaupanje, deljenje predvajanja) racunajo, da se dejanje zgodi, ko zanka spet tece.
    izid, izvedbe = _po_roku()
    assert izid == "rok"
    _zavrti_glavno_zanko()
    assert izvedbe == [1]


def test_klicatelji_z_rezervo_preklicejo_ob_roku():
    # Izvorna koda: vsak klic, ki po roku uporabi rezervno pot, mora cakajoce delo preklicati.
    control = (TU / "safeer_control.py").read_text(encoding="utf-8")
    os_ = (TU / "safeer_os.py").read_text(encoding="utf-8")
    assert "en_proces.na_glavni(lambda: aplikacija._splet(cist, True), privzeto=False, preklici_ob_roku=True)" in control
    for zacetek in ("en_proces.na_glavni(aplikacija._vgradi_control,", "en_proces.na_glavni(v_procesu,"):
        klic = os_[os_.index(zacetek):]
        assert "preklici_ob_roku=True" in klic[:klic.index("):")], zacetek


# ---------------------------------------------------------------- programi iz povezav (core/external_apps.py)

def test_stran_http_ne_uporabi_dovoljenja_strani_https():
    dovoljenja = external_apps.remember({}, external_apps.site_of("https://example.com/prijava"), "zoommtg")
    assert external_apps.is_allowed(dovoljenja, external_apps.site_of("https://example.com/drugo"), "zoommtg")
    for stran in ("http://example.com/", "http://example.com:8080/", "https://example.com:8443/"):
        assert not external_apps.is_allowed(dovoljenja, external_apps.site_of(stran), "zoommtg"), stran


def test_stran_http_nima_kljuca_druga_vrata_so_druga_stran():
    assert external_apps.site_of("http://example.com/") == ""          # vprasana vsakic, »vedno« ni ponujen
    assert external_apps.site_of("https://Example.com.:443/x") == "example.com"      # shranjena dovoljenja veljajo
    assert external_apps.site_of("https://example.com:8443/") == "example.com:8443"
    assert external_apps.site_of("https://example.com:ni/") == ""


# ---------------------------------------------------------------- DoH: star naslov po blokadi (core/doh_proxy.py)

def _razresevalnik_s_starim(odgovor):
    r = doh_proxy.DoHResolver()
    r._query_doh = lambda h, t: odgovor
    r._cache["x.example.com"] = ("203.0.113.5", time.time() - 1)
    assert r.resolve("x.example.com") == "203.0.113.5"       # star naslov takoj, osvezitev v ozadju
    assert _pocakaj(lambda: not r._pending)
    return r


@pytest.mark.parametrize("stanje", [doh_proxy.BLOKIRANO, doh_proxy.NI_IMENA])
def test_blokada_ob_osvezitvi_zamenja_star_naslov(stanje):
    r = _razresevalnik_s_starim(doh_proxy._izid(None, 300, stanje))
    assert r._cache["x.example.com"][0] is None, "star naslov je po odgovoru »%s« ostal v predpomnilniku" % stanje
    assert r.resolve("x.example.com") is None


def test_napaka_ob_osvezitvi_obdrzi_star_naslov():
    r = _razresevalnik_s_starim(doh_proxy._izid(None, 15, doh_proxy.NAPAKA))
    assert r._cache["x.example.com"][0] == "203.0.113.5"


# ---------------------------------------------------------------- zasciten video: sporocilo skripte (core/drm.py)

class _Upravitelj:
    def __init__(self):
        self.rokovalnik = None

    def register_script_message_handler(self, ime, svet):
        pass

    def connect(self, signal, f):
        self.rokovalnik = f

    def add_script(self, s):
        pass


class _Pogled:
    def __init__(self):
        self.upr = _Upravitelj()

    def get_user_content_manager(self):
        return self.upr

    def get_uri(self):
        return "https://video.primer.si/film"

    def evaluate_javascript(self, koda, *a):
        pass


class _Skripta:
    def __init__(self, *a):
        pass

    new_for_world = staticmethod(lambda *a: None)


class _W:
    UserScript = _Skripta
    UserContentInjectedFrames = type("O", (), {"TOP_FRAME": "TOP"})
    UserScriptInjectionTime = type("C", (), {"START": "START"})


class _Vrednost:
    def __init__(self, v):
        self.v = v

    def to_string(self):
        return self.v


class _Rezultat41:
    """WebKitJavascriptResult (WebKit2GTK 4.1): besedila nima sam, da ga get_js_value()."""

    def __init__(self, v):
        self.v = v

    def get_js_value(self):
        return _Vrednost(self.v)


def _drm_brez_vrstice():
    vdelano, odprto = [], []
    pre = type("P", (), {"odpri": lambda self, url: (odprto.append(url), ("odprto", "Brave"))[1]})()
    pogled = _Pogled()
    drm.prikljuci(_W, pogled, pre, lambda: "sl", vdelaj=lambda p, u: vdelano.append(u) or True)
    return pogled, vdelano, odprto


@pytest.mark.parametrize("sporocilo", [_Rezultat41("safeer:zapis"), _Rezultat41("safeer:zastoj"), object(), _Vrednost("")])
def test_sum_in_neberljivo_sporocilo_ne_zazeneta_nicesar(sporocilo):
    pogled, vdelano, odprto = _drm_brez_vrstice()
    pogled.upr.rokovalnik(None, sporocilo)
    assert (vdelano, odprto) == ([], [])


def test_zahteva_za_widevine_v_obliki_41_se_prebere():
    pogled, vdelano, _odprto = _drm_brez_vrstice()
    pogled.upr.rokovalnik(None, _Rezultat41("com.widevine.alpha"))
    assert vdelano == ["https://video.primer.si/film"]


# ---------------------------------------------------------------- IMDb po naslovu (core/imdb_po_naslovu.py)

def test_naslova_v_drugi_pisavi_nista_isti_film():
    metas = [{"id": "tt0111111", "name": "速度 2", "releaseInfo": "2002"}]
    assert imdb_po_naslovu.izberi(metas, "英雄 2", 2002) is None, "drug film z isto stevilko je bil sprejet"
    assert imdb_po_naslovu.izberi(metas, "速度 2", 2002) == "tt0111111"
    assert imdb_po_naslovu.izberi([{"id": "tt0222222", "name": "Герой", "releaseInfo": "2019"}], "герой", 2019) == "tt0222222"
    # Znamenja drugih pisav so del crke: »й« ni »и«, »パ« ni »ハ«, tajski samoglasnik ne razdeli besede.
    assert imdb_po_naslovu.izberi([{"id": "tt0333333", "name": "Герои", "releaseInfo": "2019"}], "Герой", 2019) is None
    assert imdb_po_naslovu.normaliziraj("パパ") != imdb_po_naslovu.normaliziraj("ハハ")
    assert imdb_po_naslovu.normaliziraj("พี่มาก..พระโขนง") == "พี่มาก พระโขนง"


def test_latinicni_naslovi_kot_prej():
    assert imdb_po_naslovu.normaliziraj("  Amélie & Co.: Šola_2!") == "amelie and co sola 2"
    assert imdb_po_naslovu.normaliziraj("Don’t Look Up") == "dont look up"
    assert imdb_po_naslovu.normaliziraj("!!!") == ""
    assert imdb_po_naslovu.normaliziraj("Cafe\u0301 x\u0301 ﬁn ½") == "cafe x fin 12"       # razstavljen naglas, ligatura


# ---------------------------------------------------------------- kanali IPTV (core/kanali_iptv.py)

class _Hls(http.server.BaseHTTPRequestHandler):
    """Seznam na gostitelju izvor.test kaze na razlicico, kljuc in kos na gostitelju drug.test (isti streznik)."""
    piskotki: list = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        gostitelj = (self.headers.get("Host") or "").split(":")[0]
        _Hls.piskotki.append((gostitelj, self.path, self.headers.get("Cookie")))
        drug = "http://drug.test:%d" % self.server.server_address[1]
        telo, vrsta = {
            "/glavni.m3u8": (("#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\n%s/razlicica.m3u8\n" % drug).encode(),
                             "application/vnd.apple.mpegurl"),
            "/razlicica.m3u8": (b'#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="kljuc"\n#EXTINF:2,\nkos0.ts\n',
                                "application/vnd.apple.mpegurl"),
            "/kljuc": (b"k" * 16, "application/octet-stream"),
            "/kos0.ts": ((b"\x47" + b"\x00" * 187) * 12, "video/mp2t"),
        }.get(self.path, (None, ""))
        self.send_response(200 if telo is not None else 404)
        self.send_header("Content-Type", vrsta or "text/plain")
        self.send_header("Content-Length", str(len(telo or b"")))
        self.end_headers()
        self.wfile.write(telo or b"")


def test_piskotek_kanala_ne_gre_razlicici_kljucu_in_kosu_na_drugem_gostitelju(monkeypatch):
    monkeypatch.setattr(kanali_iptv, "dovoljen_ip", lambda naslov, domace: True)      # zanka 127.0.0.1 samo v preizkusu
    streznik = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Hls)
    streznik.daemon_threads = True
    threading.Thread(target=streznik.serve_forever, daemon=True).start()
    try:
        _Hls.piskotki.clear()
        vrata = streznik.server_address[1]
        razresi = lambda gost, vrata, **k: [(2, 1, 6, "", ("127.0.0.1", vrata))]  # noqa: E731
        izid = kanali_iptv.preveri_tok("http://izvor.test:%d/glavni.m3u8" % vrata, domace=True, razresi=razresi,
                                       glave={"Cookie": "seja=SKRIVNO"})
    finally:
        streznik.shutdown()
        streznik.server_close()
    assert izid == (kanali_iptv.DELUJE, "hls")
    assert ("izvor.test", "/glavni.m3u8", "seja=SKRIVNO") in _Hls.piskotki
    drugam = [z for z in _Hls.piskotki if z[0] == "drug.test"]
    assert [z[1] for z in drugam] == ["/razlicica.m3u8", "/kljuc", "/kos0.ts"]
    assert [z for z in drugam if z[2]] == [], "piskotek kanala je sel drugemu gostitelju"


def test_po_znizanju_v_prejsnji_zahtevi_gre_referer_piskotek_pa_ne(monkeypatch):
    """Seznam na https, kos na http: predvajalnik Referer poslje (os_predvajalnik extra-headers), zato ga mora tudi
    preverba - sicer je kanal zaklenjen, ceprav se predvaja. Piskotek po znizanju ne gre vec nikamor."""
    videno = []

    class Glave(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            videno.append((self.headers.get("Referer"), self.headers.get("Cookie")))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *a):
            pass

    monkeypatch.setattr(kanali_iptv, "dovoljen_ip", lambda naslov, domace: True)
    streznik = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Glave)
    streznik.daemon_threads = True
    threading.Thread(target=streznik.serve_forever, daemon=True).start()
    try:
        vrata = streznik.server_address[1]
        razresi = lambda gost, vrata, **k: [(2, 1, 6, "", ("127.0.0.1", vrata))]  # noqa: E731
        stanje = {"izvor": "izvor.test", "znizano": True, "https": False}     # seznam je bil na https, zdaj http
        kanali_iptv._zahteva("http://izvor.test:%d/kos0.ts" % vrata, {"Referer": "https://seznam.test/", "Cookie": "seja=S"},
                             time.monotonic() + 5, True, 16, razresi=razresi, stanje=stanje)
    finally:
        streznik.shutdown()
        streznik.server_close()
    assert videno == [("https://seznam.test/", None)]


@pytest.mark.parametrize("kanal", ["https://provider.example/%6cive/user/password/123.ts",
                                   "https://provider.example/%4Cive/user/password/123.ts",
                                   "https://provider.example/live%2Fuser%2Fpassword%2F123.ts",
                                   "https://provider.example/get%2Ephp",
                                   "https://provider.example/user/password/123.ts"])
def test_kodirana_pot_xtream_je_racun(kanal):
    assert kanali_iptv.s_poverilnicami(kanal)
    assert not kanali_iptv.preverba_dovoljena("https://seznami.example/javni.m3u", kanal, oznacen=True)


def test_javni_kanal_brez_racuna_ostane_v_preverbi():
    assert kanali_iptv.preverba_dovoljena("https://seznami.example/javni.m3u",
                                          "https://cdn.example/tv/slo%201/index.m3u8", oznacen=True)


# ---------------------------------------------------------------- izvirni jeziki (core/izvirni_jezik.py)

class _Odgovor(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _jeziki(tmp_path, telo, zahteve=None):
    def odpri(zahteva, timeout=None):
        if zahteve is not None:
            zahteve.append(zahteva)
        return _Odgovor(telo)
    return izvirni_jezik.IzvirniJeziki(str(tmp_path / "izvirni-jeziki.tsv"), "0.0.0", odpri=odpri,
                                       ura=lambda: 2_000 * 86_400.0)


@pytest.mark.parametrize("telo", [b"<html><body>502 Bad Gateway</body></html>", b"", b"napaka\n",
                                  b"?imdb\t?jezik\t?drzava\n" + b"x" * (4 * 1024 * 1024)])
def test_odgovor_brez_glave_tsv_ni_zapisan_kot_neznan(tmp_path, telo):
    zahteve: list = []
    viri = _jeziki(tmp_path, telo, zahteve)
    assert viri.jeziki(["tt0111161"]) == {}
    assert viri.znani("tt0111161") is None, "stran z napako je naslov za 7 dni zapisala kot neznan"
    assert not (tmp_path / "izvirni-jeziki.tsv").exists()
    assert viri.jeziki(["tt0111161"]) == {} and len(zahteve) == 1      # premor kot ob izpadu, ne vprasanje za vprasanjem


def test_veljaven_prazen_odgovor_je_neznan_naslov(tmp_path):
    viri = _jeziki(tmp_path, b"?imdb\t?jezik\t?drzava\n")
    assert viri.jeziki(["tt0111161"]) == {"tt0111161": []}
    assert viri.znani("tt0111161") == []


# ---------------------------------------------------------------- Jellyfin: preusmeritev (core/media_servers.py)

def test_preusmeritev_na_drug_streznik_ne_nosi_zetona():
    # Razsodba najdbe (lazna): varovalo ze obstaja; preizkus ga pripenja za zahteve core/jellyfin_vticniki._zahteva.
    glave = {"Accept": "application/json", **media_servers._glave_mediabrowser("jellyfin", "SKRIVNI-ZETON")}
    zahteva = urllib.request.Request("https://jellyfin.example/Plugins", headers=glave)
    nova = media_servers._HTTPSOnlyRedirect().redirect_request(zahteva, None, 302, "Found", {}, "https://drug.example/Plugins")
    vse = {**nova.headers, **nova.unredirected_hdrs}
    assert "SKRIVNI-ZETON" not in json.dumps(vse) and "Authorization" not in vse
    ista = media_servers._HTTPSOnlyRedirect().redirect_request(zahteva, None, 302, "Found", {}, "https://jellyfin.example/x")
    assert "SKRIVNI-ZETON" in ista.headers["Authorization"]
    with pytest.raises(ValueError):
        media_servers._HTTPSOnlyRedirect().redirect_request(zahteva, None, 302, "Found", {}, "http://jellyfin.example/x")


# ---------------------------------------------------------------- opisi prenosov za naprave (core/link_datoteke.py)

A = "a" * 40
B = "b" * 40


class _Motor:
    """Motor torrentov takoj po zagonu: tece, sejo (session.json) ima, torrentov pa se ne nasteje."""

    def __init__(self, mapa_stanja, v_seji):
        self.mapa_stanja = str(mapa_stanja)
        os.makedirs(self.mapa_stanja, exist_ok=True)
        with open(os.path.join(self.mapa_stanja, "session.json"), "w", encoding="utf-8") as d:
            json.dump({"torrents": {str(i): {"info_hash": h} for i, h in enumerate(v_seji)}}, d)

    def tece(self):
        return True

    def seznam(self):
        return []


def test_opis_prenosa_v_seji_motorja_ostane(tmp_path):
    raba = str(tmp_path / "raba-naprave.json")
    opisi = link_datoteke._pot_opisov(raba)
    zapis = {A: {"keep": True, "private": True, "narocniki": ["tel-1"]}, B: {"title": "Odstranjen", "narocniki": ["tel-1"]}}
    link_datoteke._pisi_rabo(opisi, zapis)
    d = link_datoteke.Datoteke([], tls_mapa=str(tmp_path / "tls"))
    try:
        assert d.prenosi_za_naprave(_Motor(tmp_path / "stanje", [A]), raba, "tel-1") == {"items": []}
    finally:
        d.ustavi()
    ostalo = link_datoteke._beri_opise(opisi)
    assert ostalo.get(A) == zapis[A], "opis prenosa, ki ga motor se bere iz seje, je bil izbrisan"
    assert B not in ostalo          # cesar v seji ni vec, se pocisti kot prej
