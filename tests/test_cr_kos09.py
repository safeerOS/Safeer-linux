"""Najdbe pregleda CodeRabbit, kos 09 (20. 12. 2026): zeton Huba brez pripetega odtisa (link_tls), zavrnjen
screen.start in stevec sej (link_zaslon), povezava lupine, ki pade ze ob pozdravu (lupina_proces), ponovni vstop v
dnevnik (log), poverilnice streznika tujim naslovom (media_servers), stevec ponovitev po zacetem odgovoru
(network_errors) ter Datoteke: domaca mapa po drugi poti, tuj cilj kopije in opis v Smeteh (os_datoteke).

Brez omrezja, naprav in podprocesov: lazni predmeti, zacasne mape (HOME in XDG_DATA_HOME sta preusmerjena vanje),
brez Qt (PySide6.QtCore je nadomescen) in brez pravega dnevnika (log.install se ne klice)."""
import json
import logging
import os
import sys
import threading
import types
from unittest import mock

import pytest

from core import link_tls, link_zaslon, log, lupina_most, lupina_proces, media_servers
from core import os_datoteke as D

ODTIS = "ab" * 32


# ---------------------------------------------------------------- zeton samo Hubu s pripetim odtisom (link_tls)

class _LaznaHttps:
    """Namesto link_tls._PripetaHttps: belezi, kaj bi slo po zici, in odgovori 200 {}."""
    zahteve: list = []

    def __init__(self, gostitelj, vrata, pripeti, timeout, odpri=None):
        self.pripeti, self.videni = pripeti, pripeti or "tuj-odtis"

    def request(self, metoda, pot, body=None, headers=None):
        type(self).zahteve.append((self.pripeti, dict(headers or {})))

    def getresponse(self):
        return types.SimpleNamespace(status=200, read=lambda: b"{}")

    def close(self):
        pass


@pytest.fixture
def lazna_https(monkeypatch):
    _LaznaHttps.zahteve = []
    monkeypatch.setattr(link_tls, "_PripetaHttps", _LaznaHttps)
    return _LaznaHttps.zahteve


def test_zeton_ne_gre_po_https_brez_pripetega_odtisa(lazna_https):
    # Brez odtisa `ovij` sprejme katerokoli potrdilo: zeton bi dobil vsak, ki se v omrezju postavi vmes.
    assert link_tls.zahteva("https://127.0.0.1:1/cast/ticket", {}, zeton="saf_x") == (0, {}, "")
    assert lazna_https == []


def test_zeton_gre_hubu_s_pripetim_odtisom_in_seznanitev_brez_zetona_ostane(lazna_https):
    koda, _odgovor, videni = link_tls.zahteva("https://127.0.0.1:1/cast/ticket", {}, zeton="saf_x", pripeti=ODTIS)
    assert (koda, videni) == (200, ODTIS)
    assert lazna_https[0][1]["X-Safeer-Token"] == "saf_x"
    # Seznanitev in odkrivanje (brez zetona) gresta kot prej tudi brez odtisa.
    assert link_tls.zahteva("https://127.0.0.1:1/cast/pair/start", {"device_id": "x"})[0] == 200
    assert "X-Safeer-Token" not in lazna_https[1][1]


# ---------------------------------------------------------------- zavrnjen screen.start ne steje kot nova seja

def test_zavrnjen_program_ne_spremeni_stevca_tekoce_seje(tmp_path, monkeypatch):
    from core import seja_prikaza
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setattr(seja_prikaza, "je_wayland", lambda: False)
    z = link_zaslon.Zaslon(tls_mapa=str(tmp_path), ffmpeg="ffmpeg", vklopljeno=True)
    z.drugi = types.SimpleNamespace(tece=lambda: False)
    ustavljeno = []
    z.ustavi = lambda *a, **k: ustavljeno.append(1)
    z._seja_st = 7                                  # tece seja 7: njene straze primerjajo s to stevilko
    with pytest.raises(link_zaslon.ProgramaNi):
        z.zacni("tv-1", cilj="apps")
    assert z._seja_st == 7
    assert ustavljeno == []


# ---------------------------------------------------------------- lupina: povezava pade ze ob pozdravu

class _LazenObvestilnik:
    class Type:
        Read, Write = 0, 1

    def __init__(self, *_a):
        self.activated = types.SimpleNamespace(connect=lambda *_a: None)

    def setEnabled(self, _v):  # noqa: N802 - ime kot Qt
        pass

    def deleteLater(self):  # noqa: N802
        pass


class _LazenCasovnik:
    def __init__(self):
        self.tece = True

    def start(self):
        self.tece = True

    def stop(self):
        self.tece = False


class _VticnicaKiPade:
    def __init__(self, uspesnih: int):
        self.uspesnih, self.zaprta = uspesnih, False

    def fileno(self):
        return 0

    def send(self, podatki):
        if self.uspesnih <= 0:
            raise BrokenPipeError(32, "EPIPE")
        self.uspesnih -= 1
        return len(podatki)

    def close(self):
        self.zaprta = True


def _odjemalec(tmp_path, monkeypatch):
    lazni_qt = types.SimpleNamespace(QSocketNotifier=_LazenObvestilnik)
    monkeypatch.setitem(sys.modules, "PySide6", types.SimpleNamespace(QtCore=lazni_qt))
    monkeypatch.setitem(sys.modules, "PySide6.QtCore", lazni_qt)
    monkeypatch.setattr(lupina_most, "beri_stanje_varuha", lambda: {})
    dogodki, odgovori = [], []
    lupina = types.SimpleNamespace(
        zdravo=lambda: {"pid": 1, "razmerje": 1.0}, dogodek=lambda v, p: dogodki.append((v, p)),
        most=types.SimpleNamespace(odgovor=types.SimpleNamespace(emit=lambda *a: odgovori.append(a))))
    o = lupina_proces.Odjemalec(lupina, str(tmp_path / "ni-vticnice.sock"))     # ponovni poskus zato ne uspe
    o._casovnik = _LazenCasovnik()
    o._casovnik.stop()
    return o, dogodki, odgovori


def test_povezava_ki_pade_ob_pozdravu_ne_velja_za_povezano(tmp_path, monkeypatch):
    o, dogodki, odgovori = _odjemalec(tmp_path, monkeypatch)
    o._vrsta = [(5, "splet", [], lupina_proces.time.monotonic())]
    o._bila_povezava = True                         # ponovni zagon Safeer OS: brez povezave je stanje »znova«
    s = _VticnicaKiPade(0)
    o._povezi(s)
    assert s.zaprta and o.sock is None
    assert o._casovnik.tece, "casovnik ponovne povezave mora teci, sicer namizje ostane brez Safeer OS"
    assert dogodki[-1][1]["stanje"] == "znova", "namizje ne sme dobiti »povezano«"
    # Klic iz vrste ni bil poslan: pocaka naslednjo povezavo (ne obvisi med poslanimi brez odgovora).
    assert [k[0] for k in o._vrsta] == [5] and o._caka == {} and odgovori == []


def test_povezava_ki_pade_med_posiljanjem_vrste_ohrani_neposlane_klice(tmp_path, monkeypatch):
    o, dogodki, _odgovori = _odjemalec(tmp_path, monkeypatch)
    zdaj = lupina_proces.time.monotonic()
    o._vrsta = [(5, "splet", [], zdaj), (6, "datoteke", [], zdaj)]
    o._povezi(_VticnicaKiPade(1))                   # pozdrav gre, prvi klic iz vrste ne vec
    assert o.sock is None and o._casovnik.tece
    assert dogodki[-1][1]["stanje"] == "znova"
    assert [k[0] for k in o._vrsta] == [6] and o._caka == {}


def test_zdrava_povezava_poslje_vrsto_in_ustavi_casovnik(tmp_path, monkeypatch):
    o, dogodki, _odgovori = _odjemalec(tmp_path, monkeypatch)
    o._casovnik.start()
    o._vrsta = [(5, "splet", [], lupina_proces.time.monotonic())]
    s = _VticnicaKiPade(99)
    o._povezi(s)
    assert o.sock is s and not o._casovnik.tece
    assert dogodki[-1] == ("osStanje", {"stanje": "", "ponovno": False})
    assert list(o._caka) == [5] and o._vrsta == []


# ---------------------------------------------------------------- dnevnik: ponovni vstop iste niti ne obvisi

class _Tok:
    def __init__(self):
        self.zapisano = []

    def write(self, besedilo):
        self.zapisano.append(besedilo)


def test_napaka_dnevnika_ki_pise_na_isti_tok_ne_obvisi():
    izvirni = _Tok()
    tee = log._Tee(izvirni, logging.WARNING)
    vrstice = []

    class _Pokvarjen(logging.Handler):
        def emit(self, zapis):
            vrstice.append(zapis.getMessage())
            tee.write("--- Logging error ---\n")      # kot logging.Handler.handleError na sys.stderr

    dnevnik = logging.getLogger(log._LOGGER_NAME)
    rocaj, prej = _Pokvarjen(), (dnevnik.level, dnevnik.propagate)
    dnevnik.addHandler(rocaj)
    dnevnik.setLevel(logging.INFO)
    dnevnik.propagate = False
    try:
        nit = threading.Thread(target=lambda: tee.write("prva vrstica\n"), daemon=True)
        nit.start()
        nit.join(2.0)
        assert not nit.is_alive(), "nit je obvisela na svojem zaklepu"
        # Nic se ne izgubi iz izvirnega toka; zaklep je prost in naslednji izpis gre spet v dnevnik.
        assert izvirni.zapisano == ["prva vrstica\n", "--- Logging error ---\n"]
        tee.write("druga vrstica\n")
        assert vrstice == ["prva vrstica", "druga vrstica"]
    finally:
        dnevnik.removeHandler(rocaj)
        dnevnik.setLevel(prej[0])
        dnevnik.propagate = prej[1]


# ---------------------------------------------------------------- poverilnice streznika samo njegovim naslovom

BAZA = "http://192.168.1.5:9981/tv"


def test_tvheadend_prijave_ne_doda_sliki_na_tujem_naslovu(monkeypatch):
    kanali = {"entries": [{"uuid": "a1", "name": "Ena", "icon_public_url": "https://slike.example/logo.png"},
                          {"uuid": "b2", "name": "Dva", "icon_public_url": "imagecache/7"}]}
    monkeypatch.setattr(media_servers, "_request", lambda *a, **k: json.dumps(kanali).encode())
    vrstice = media_servers._tvheadend_items(BAZA, {"id": "streznik-1", "ime": "TVH", "uporabnik": "ana"}, "geslo1")
    assert vrstice[0]["slika"] == "https://slike.example/logo.png"
    # Slika in tok na tem strezniku (z vrati in predpono poti) dobita prijavo kot prej.
    assert vrstice[1]["slika"] == "http://ana:geslo1@192.168.1.5:9981/tv/imagecache/7"
    assert vrstice[0]["url"].startswith("http://ana:geslo1@192.168.1.5:9981/tv/stream/channel/a1")


def test_funkwhale_zetona_ne_doda_toku_na_tujem_naslovu(monkeypatch):
    skladbe = {"results": [{"id": 1, "title": "Tuja", "listen_url": "https://cdn.example/t/1.mp3"},
                           {"id": 2, "title": "Nasa", "listen_url": "/api/v1/listen/2/"}]}
    monkeypatch.setattr(media_servers, "_request", lambda *a, **k: json.dumps(skladbe).encode())
    vrstice = media_servers._funkwhale_items("https://glasba.test", {"id": "streznik-2", "ime": "FW"}, "zet0n", "")
    assert vrstice[0]["url"] == "https://cdn.example/t/1.mp3"
    assert vrstice[1]["url"] == "https://glasba.test/api/v1/listen/2/?token=zet0n"


def test_plex_zetona_ne_doda_tujim_naslovom(monkeypatch):
    odseki = b'<MediaContainer><Directory key="1"/></MediaContainer>'
    vsebina = (b'<MediaContainer>'
               b'<Video ratingKey="10" type="movie" title="Tuj" thumb="https://slike.example/p.jpg">'
               b'<Media><Part key="https://cdn.example/film.mkv"/></Media></Video>'
               b'<Video ratingKey="11" type="movie" title="Nas" thumb="/library/metadata/11/thumb">'
               b'<Media><Part key="/library/parts/11/file.mkv"/></Media></Video></MediaContainer>')
    monkeypatch.setattr(media_servers, "_request",
                        lambda url, *a, **k: odseki if url.endswith("/library/sections") else vsebina)
    vrstice = media_servers._plex_items("http://192.168.1.9:32400", {"id": "streznik-3", "ime": "Plex"}, "plexzet")
    assert (vrstice[0]["url"], vrstice[0]["slika"]) == ("https://cdn.example/film.mkv", "https://slike.example/p.jpg")
    assert vrstice[1]["url"] == "http://192.168.1.9:32400/library/parts/11/file.mkv?X-Plex-Token=plexzet"
    assert vrstice[1]["slika"] == "http://192.168.1.9:32400/library/metadata/11/thumb?X-Plex-Token=plexzet"


# ---------------------------------------------------------------- stevec ponovitev prezivi zacet odgovor

class _Pogled:
    def __init__(self):
        self.nalozeno, self.stran_napake = [], ""

    def connect(self, *_a):
        pass

    def load_uri(self, uri):
        self.nalozeno.append(uri)

    def get_uri(self):
        return "about:blank"

    def load_alternate_html(self, html, *_a):
        self.stran_napake = html


def _upravljalnik_napak():
    from gi.repository import Gio, GLib
    from core.network_errors import NetworkErrorHandler, WebKit2
    naslov = "https://duckduckgo.com/?q=test"
    napaka = GLib.Error.new_literal(Gio.tls_error_quark(), "EOF", Gio.TlsError.EOF)
    p = _Pogled()
    h = NetworkErrorHandler(p)
    h.requests[naslov] = "GET"
    return h, p, naslov, napaka, WebKit2.LoadEvent


def test_ponovitve_po_zacetem_odgovoru_imajo_mejo():
    h, p, naslov, napaka, dogodek = _upravljalnik_napak()
    from core import network_errors
    ponovitve = []
    with mock.patch.object(network_errors.GLib, "timeout_add", side_effect=lambda _ms, cb: ponovitve.append(cb) or 1):
        for _ in range(len(network_errors.ZAMIKI_PONOVITVE) + 3):
            # Odgovor se zacne (COMMITTED), nato povezava pade; WebKit javi load-failed in nato FINISHED.
            h.load_changed(p, dogodek.STARTED)
            h.load_changed(p, dogodek.COMMITTED)
            assert h.load_failed(p, dogodek.COMMITTED, naslov, napaka)
            h.load_changed(p, dogodek.FINISHED)
            if not ponovitve:
                break
            ponovitve.pop()()
    assert len(p.nalozeno) == len(network_errors.ZAMIKI_PONOVITVE), "samodejne ponovitve morajo imeti mejo"
    assert p.stran_napake, "po meji ponovitev se pokaze stran napake"


def test_uspesno_nalozena_stran_stevec_ponovitev_pobrise_stran_napake_ne():
    h, p, naslov, _napaka, dogodek = _upravljalnik_napak()
    h.retried[naslov] = 2
    h.show_error(naslov)                              # stran napake: STARTED, COMMITTED, FINISHED - stevec ostane
    for d in (dogodek.STARTED, dogodek.COMMITTED, dogodek.FINISHED):
        h.load_changed(p, d)
    assert h.retried == {naslov: 2}
    for d in (dogodek.STARTED, dogodek.COMMITTED, dogodek.FINISHED):
        h.load_changed(p, d)                          # uporabnik poskusi znova in stran se nalozi do konca
    assert h.retried == {} and p._safeer_load_failed is False


# ---------------------------------------------------------------- Datoteke: domaca mapa, tuj cilj, opis v Smeteh

@pytest.fixture
def dom(tmp_path, monkeypatch):
    """Domaca mapa in Smeti v zacasni mapi; preizkus se ne zacne, ce poti ne kazejo vanjo."""
    domaca = tmp_path / "home" / "ana"
    domaca.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(domaca))
    monkeypatch.setenv("XDG_DATA_HOME", str(domaca / ".local" / "share"))
    monkeypatch.delenv("HOST_XDG_DATA_HOME", raising=False)
    from core import gostitelj
    monkeypatch.setattr(gostitelj, "v_flatpaku", lambda *a, **k: False)
    assert os.path.expanduser("~") == str(domaca)
    assert D._mapa_smeti().startswith(str(tmp_path) + os.sep)
    return domaca


def test_domace_mape_ni_mogoce_premakniti_po_poti_s_povezavo(dom, tmp_path):
    (dom / "dokument.txt").write_text("x", encoding="utf-8")
    os.symlink(str(tmp_path / "home"), str(tmp_path / "homes"))
    cilj = tmp_path / "zunaj"
    cilj.mkdir()
    vir = str(tmp_path / "homes" / "ana")             # ista mapa po drugi poti; zadnji del ni povezava
    for premakni in (True, False):
        r = D.prilepi([vir], str(cilj), premakni=premakni)
        assert r["napake"] == [{"pot": vir, "napaka": "ni_dovoljeno"}] and r["narejeno"] == []
    assert (dom / "dokument.txt").read_text(encoding="utf-8") == "x"
    assert os.listdir(cilj) == []


def test_povezava_na_domaco_mapo_se_se_vedno_kopira_kot_povezava(dom, tmp_path):
    os.symlink(str(dom), str(tmp_path / "bliznjica"))
    cilj = tmp_path / "zunaj"
    cilj.mkdir()
    r = D.prilepi([str(tmp_path / "bliznjica")], str(cilj))
    assert r["napake"] == [] and os.path.islink(cilj / "bliznjica")


def test_kopija_ne_izbrise_cilja_ki_ga_je_med_tem_ustvaril_drug_program(dom, tmp_path, monkeypatch):
    vir = tmp_path / "album"
    vir.mkdir()
    (vir / "slika.jpg").write_text("s", encoding="utf-8")
    cilj = tmp_path / "cilj"
    cilj.mkdir()

    def prosto_ime_in_tekma(mapa, ime):
        # Med izbiro imena in kopiranjem drug program ustvari mapo z istim imenom in vanjo shrani svoje.
        os.mkdir(os.path.join(mapa, ime))
        with open(os.path.join(mapa, ime, "tuje.txt"), "w", encoding="utf-8") as f:
            f.write("tuje")
        return ime
    monkeypatch.setattr(D, "_prosto_ime", prosto_ime_in_tekma)
    r = D.prilepi([str(vir)], str(cilj))
    assert r["narejeno"] == [] and r["napake"] == [{"pot": str(vir), "napaka": "obstaja"}]
    assert (cilj / "album" / "tuje.txt").exists(), "mapa drugega programa je bila izbrisana"
    assert (cilj / "album" / "tuje.txt").read_text(encoding="utf-8") == "tuje"
    assert (vir / "slika.jpg").exists()


def test_napol_narejena_lastna_kopija_se_se_vedno_pospravi(dom, tmp_path, monkeypatch):
    vir = tmp_path / "album"
    vir.mkdir()
    (vir / "slika.jpg").write_text("s", encoding="utf-8")
    cilj = tmp_path / "cilj"
    cilj.mkdir()

    def kopija_brez_prostora(_od, _do, _koliko):
        raise OSError(28, "ENOSPC")
    monkeypatch.setattr(D.os, "copy_file_range", kopija_brez_prostora)
    r = D.prilepi([str(vir)], str(cilj))
    assert r["napake"] == [{"pot": str(vir), "napaka": "ni_prostora"}] and os.listdir(cilj) == []


def test_opis_v_smeteh_ostane_ce_predmeta_ni_bilo_mogoce_izbrisati(dom, monkeypatch):
    smeti = D._mapa_smeti()
    os.makedirs(os.path.join(smeti, "files", "Stare slike"))
    os.makedirs(os.path.join(smeti, "info"))
    with open(os.path.join(smeti, "files", "Stare slike", "a.jpg"), "w", encoding="utf-8") as f:
        f.write("a")
    with open(os.path.join(smeti, "files", "osnutek.txt"), "w", encoding="utf-8") as f:
        f.write("o")
    for ime, izvirna in (("Stare slike", "Slike/Stare slike"), ("osnutek.txt", "osnutek.txt")):
        with open(os.path.join(smeti, "info", ime + ".trashinfo"), "w", encoding="utf-8") as f:
            f.write("[Trash Info]\nPath=%s\nDeletionDate=2026-12-20T10:00:00\n" % os.path.join(str(dom), izvirna))

    def ne_gre(pot, *_a, **_k):
        raise PermissionError(13, "EACCES", pot)
    with monkeypatch.context() as m:
        m.setattr(D.os, "unlink", ne_gre)              # mapa ostane; osnutek.txt brise os.remove
        r = D.izprazni_smeti()
        assert (r["ok"], r["izbrisano"], r["ostalo"]) == (True, 1, 1)
    assert sorted(os.listdir(os.path.join(smeti, "files"))) == ["Stare slike"]
    # Opis predmeta, ki je ostal, je se tu (izvirna pot); opis izbrisanega je sel z njim.
    assert sorted(os.listdir(os.path.join(smeti, "info"))) == ["Stare slike.trashinfo"]
    r = D.obnovi_iz_smeti("Stare slike")
    assert r == {"ok": True, "pot": os.path.join(str(dom), "Slike", "Stare slike")}
    assert os.path.isfile(os.path.join(str(dom), "Slike", "Stare slike", "a.jpg"))
