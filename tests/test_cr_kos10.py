"""Najdbe pregleda CodeRabbit, kos 10 (20. 12. 2026): govor (»delno« po koncni prepoznavi), zrcalo skrivnosti (pozabljena
oznaka ne gre nazaj), prenos programov z GitHuba (socasna prenosa, nic se ne prepise), indeks datotek (sprememba med
gradnjo), medijski katalog (file: samo iz krajevnega vira, dodatki nad deset, skrivnost strežnika brez sirot, uvoz JSON)
in lupina (QT_XCB_GL_INTEGRATION po neuspelem zagonu Qt).

Brez omrezja in brez pravih podprocesov: snemalnik, whisper, zbirka skrivnosti, GitHub in dodatki so lazni predmeti;
vse datoteke so v zacasni mapi. Skrivnosti so izmisljene vrednosti."""
import io
import os
import sys
import threading
import time
from pathlib import Path

import pytest

from core import (media_servers, os_github_programi, os_govor, os_iskalnik, os_katalog, os_lupina, os_media,
                  skrivni_dodatki)

ROK = 4.0


# ---------------------------------------------------------------- govor: sprotna prepoznava po koncni (os_govor)

class _LazniSnemalnik:
    """Namesto arecord: neskoncen tok glasnih kosov; noben pravi proces."""

    def __init__(self, *_a, **_k):
        self.stdout = self

    def read(self, n):
        return b"\x00\x10" * (n // 2)

    def poll(self):
        return None

    def terminate(self):
        pass

    def wait(self, timeout=None):
        return 0

    def kill(self):
        pass


def _govor(monkeypatch, prepoznaj):
    g = object.__new__(os_govor.Govor)
    g.snemalnik = lambda: ["lazni-snemalnik"]
    g.prepoznaj = prepoznaj
    monkeypatch.setattr(os_govor.subprocess, "Popen", _LazniSnemalnik)
    return g


def test_sprotna_prepoznava_po_koncu_zaznave_ne_poslje_delno(monkeypatch):
    # Snemanje konca zaznava (tisina po govoru), ne uporabnik: sprotna nit se tece in odgovori sele med koncno
    # prepoznavo. Njen »delno« bi v polju zamenjal koncno besedilo.
    niti, spusti = [], threading.Event()

    class Nit(threading.Thread):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            niti.append(self)
    monkeypatch.setattr(os_govor.threading, "Thread", Nit)

    class Zaznava:
        govor, kosov = True, 0

        def kos(self, _r):
            self.kosov += 1
            # Sprotna nit nastane, ko je posnetega vsaj SPROTNO_VSAKIH s zvoka; takoj zatem zaznava konca snemanje.
            return "konec" if niti else None
    monkeypatch.setattr(os_govor, "ZaznavaGovora", Zaznava)

    def prepoznaj(pcm, jezik, seja=None, kopiraj=True):
        if not kopiraj:                         # sprotna: odgovori sele, ko koncna ze tece
            assert spusti.wait(ROK)
            return "delno besedilo"
        spusti.set()
        for n in niti:
            n.join(ROK)
        return "koncno besedilo"

    dogodki = []
    seja = {"ustavi": threading.Event(), "preklici": threading.Event()}
    _govor(monkeypatch, prepoznaj)._delo(seja, "sl", lambda vrsta, podatki: dogodki.append(vrsta))
    vrste = [d for d in dogodki if d not in ("raven", "poslusam")]
    assert niti, "sprotna prepoznava se je zacela (sicer preizkus ne preverja nicesar)"
    assert vrste == ["prepoznavam", "besedilo"], "po »prepoznavam« ne sme biti »delno«"


def test_sprotna_nit_po_koncu_ne_zazene_whisperja(monkeypatch):
    # Nit, ki pride na vrsto sele po zacetku koncne prepoznave, ne zazene drugega whisperja (~470 MB) ob koncnem.
    klici = []
    g = _govor(monkeypatch, lambda *a, **k: klici.append(a) or "delno")
    seja = {"ustavi": threading.Event(), "preklici": threading.Event()}
    seja["ustavi"].set()
    sprotno = {"nit": None, "dolzina": 0}
    g._sprotno(seja, sprotno, bytearray(int(os_govor.SPROTNO_VSAKIH * os_govor.VZORCI * 2) + 2), "sl",
               lambda *_a: klici.append("dogodek"))
    sprotno["nit"].join(ROK)
    assert klici == []


# ---------------------------------------------------------------- zrcalo skrivnosti: pozabljena oznaka (os_katalog)

@pytest.fixture
def zrcalo(tmp_path, monkeypatch):
    monkeypatch.setattr(os_katalog, "ZRCALO_POT", str(tmp_path / "zrcalo.json"))
    monkeypatch.setattr(os_katalog, "_ZRCALO_POZABLJENO", set())
    monkeypatch.setattr(os_katalog.sys, "platform", "linux")
    os_katalog._zrcalo_shrani("druga", "izmisljena-druga")
    return tmp_path


def _zbirka(monkeypatch, ob_iskanju):
    class Secret:
        @staticmethod
        def password_lookup_sync(_shema, atributi, _preklic):
            ob_iskanju(atributi["id"])
            return "izmisljeno-geslo"
    monkeypatch.setattr(os_katalog, "_zbirka", lambda: (Secret, object()))


def test_razkrij_ne_vrne_pozabljene_skrivnosti_v_zrcalo(zrcalo, monkeypatch):
    # Druga nit pozabi oznako med branjem iz zbirke: prebrana vrednost ne sme nazaj v zrcalo (ostala bi po odstranitvi vira).
    _zbirka(monkeypatch, os_katalog._zrcalo_pozabi)
    assert os_katalog.razkrij("zbirka:oznaka1") == "izmisljeno-geslo"
    assert os_katalog._zrcalo_beri() == {"druga": "izmisljena-druga"}
    assert "oznaka1" in os_katalog._ZRCALO_POZABLJENO, "oznaka ostane pozabljena"


def test_razkrij_brez_pozabi_se_vedno_napolni_zrcalo(zrcalo, monkeypatch):
    # Zrcalo po odklepu zbirke (lastnik 29. 11. 2026) deluje kot prej.
    _zbirka(monkeypatch, lambda _oznaka: None)
    assert os_katalog.razkrij("zbirka:oznaka2") == "izmisljeno-geslo"
    assert os_katalog._zrcalo_beri() == {"druga": "izmisljena-druga", "oznaka2": "izmisljeno-geslo"}


def test_razkrij_med_pozabi_in_brisanjem_iz_zbirke_ne_napolni_zrcala(zrcalo, monkeypatch):
    # pozabi najprej oznaci in pocisti zrcalo, sele nato brise iz zbirke: razkrij v tem oknu vrednost v zbirki se najde.
    _zbirka(monkeypatch, lambda _oznaka: None)
    os_katalog._zrcalo_pozabi("oznaka3")
    assert os_katalog.razkrij("zbirka:oznaka3") == "izmisljeno-geslo"
    assert os_katalog._zrcalo_beri() == {"druga": "izmisljena-druga"}
    assert "oznaka3" in os_katalog._ZRCALO_POZABLJENO


# ---------------------------------------------------------------- prenos z GitHuba (os_github_programi)

NASLOV = "https://github.com/a/b/releases/download/v1/app.deb"


class _Odgovor(io.BytesIO):
    headers = {}

    def __init__(self, podatki, ob_prvem_branju=None):
        super().__init__(podatki)
        self._ob = ob_prvem_branju

    def geturl(self):
        return NASLOV

    def read(self, n=-1):
        ob, self._ob = self._ob, None
        if ob is not None:
            ob()
        return super().read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _delo(mapa):
    return {"id": "x", "stanje": "prenasam", "ime": "app.deb", "mapa": str(mapa), "prebrano": 0, "skupaj": 0, "pot": "",
            "koda": "", "sha256": "", "preverjeno": False}


def test_socasna_prenosa_iste_datoteke_ostaneta_celi(tmp_path):
    # Dvojni klik »Shrani«: drugi prenos tece (in konca) med prvim. Prej sta pisala v isto zacasno datoteko.
    prvi, drugi = _delo(tmp_path), _delo(tmp_path)
    p = os_github_programi.Prenosi(odpri=lambda z, timeout: odgovori.pop(0))
    odgovori = [_Odgovor(b"A" * 5000, ob_prvem_branju=lambda: p._teci(drugi, NASLOV)), _Odgovor(b"B" * 3000)]
    p._teci(prvi, NASLOV)
    assert (prvi["stanje"], drugi["stanje"]) == ("koncano", "koncano")
    vsebine = sorted(Path(d["pot"]).read_bytes() for d in (prvi, drugi))
    assert vsebine == [b"A" * 5000, b"B" * 3000]
    assert sorted(os.listdir(tmp_path)) == ["app (2).deb", "app.deb"], "brez zacasnih ostankov"


def test_datoteka_nastala_med_prenosom_se_ne_prepise(tmp_path):
    # »nic se ne prepise«: ime preverimo tik pred premikom, ne samo pred zacetkom dolgega prenosa.
    delo = _delo(tmp_path)
    p = os_github_programi.Prenosi(odpri=lambda z, timeout: _Odgovor(
        b"preneseno", ob_prvem_branju=lambda: (tmp_path / "app.deb").write_bytes(b"uporabnikovo")))
    p._teci(delo, NASLOV)
    assert delo["stanje"] == "koncano"
    assert (tmp_path / "app.deb").read_bytes() == b"uporabnikovo"
    assert os.path.basename(delo["pot"]) == "app (2).deb" and Path(delo["pot"]).read_bytes() == b"preneseno"


# ---------------------------------------------------------------- indeks datotek: sprememba med gradnjo (os_iskalnik)

def test_sprememba_med_gradnjo_indeks_oznaci_za_starega(tmp_path, monkeypatch):
    # Premor med gradnjama je tu 0 s, da star() preverja samo primerjavo casa spremembe (brez premikanja ure indeksa).
    monkeypatch.setattr(os_iskalnik, "NAJMANJ_MED_GRADNJAMA_S", 0.0)
    (tmp_path / "mapa").mkdir()
    (tmp_path / "mapa" / "a.txt").write_text("x")
    idx = os_iskalnik.Indeks(koren=str(tmp_path))
    pravi, med_gradnjo = os.scandir, []

    def scandir(pot):
        if med_gradnjo:                         # Safeer premakne datoteko, ko gradnja ze tece
            med_gradnjo.pop()
            time.sleep(0.002)
            idx.zastarel()
            time.sleep(0.002)
        return pravi(pot)
    monkeypatch.setattr(os_iskalnik.os, "scandir", scandir)
    idx.zgradi()
    time.sleep(0.002)
    assert not idx.star(), "brez spremembe se ne gradi znova"
    med_gradnjo.append(1)
    idx.zgradi()
    time.sleep(0.002)
    assert not med_gradnjo
    assert idx.star(), "sprememba med gradnjo je v indeksu morda ni: naslednje iskanje ga obnovi"
    idx.zgradi()
    time.sleep(0.002)
    assert not idx.star(), "po gradnji, ki se je zacela za spremembo, je indeks svez"


# ---------------------------------------------------------------- katalog: file: samo iz krajevnega vira (os_media)

def test_oddaljeni_katalog_ne_doda_krajevne_poti():
    oddaljen = "https://seznam.example/list.m3u"
    assert os_media._absolute(oddaljen, "file:///etc/passwd") == ""
    assert os_media._absolute(oddaljen, "file://streznik/mapa/film.mp4") == ""
    assert os_media._absolute("", "file:///home/u/film.mp4") == "", "brez krajevne osnove (prilepljen JSON) tudi ne"
    m3u = "#EXTM3U\n#EXTINF:-1,Krajevna\nfile:///home/u/Videi/zasebno.mp4\n#EXTINF:-1,Prava\nhttps://tok.example/a.mp3\n"
    vnosi = os_media.parse_payload(m3u.encode(), "audio/x-mpegurl", oddaljen)
    assert [v["url"] for v in vnosi] == ["https://tok.example/a.mp3"]
    json_ = b'[{"title": "Krajevna", "url": "file:///home/u/x.mp4"}, {"title": "Prava", "url": "/b.mp4", "image": "file:///home/u/s.png"}]'
    vnosi = os_media.parse_payload(json_, "application/json", "https://seznam.example/k.json")
    assert [(v["url"], v["slika"]) for v in vnosi] == [("https://seznam.example/b.mp4", "")]


def test_krajevna_knjiznica_se_vedno_dobi_file_naslove(tmp_path):
    # Uporabnikove datoteke (skener knjiznice, DVD) imajo krajevno osnovo: zanje se nic ne spremeni.
    film = tmp_path / "Videi" / "Moj film.mp4"
    film.parent.mkdir()
    film.write_bytes(b"\x00" * 64)
    assert os_media._absolute(film.parent.as_uri() + "/", "Moj%20film.mp4") == film.as_uri()
    assert os_media._absolute(film.as_uri(), film.as_uri()) == film.as_uri()
    mc = os_media.MediaCenter(str(tmp_path / "nastavitve"), roots=[str(film.parent)], secret_decryptor=lambda s: s)
    vnos = mc._krajevni_vnos(film, int(film.stat().st_mtime))
    assert vnos is not None and vnos["url"] == film.as_uri()
    assert os_media._absolute("https://a.example/x/", "b.mp3") == "https://a.example/x/b.mp3"


# ---------------------------------------------------------------- dodatki Stremio nad deset (os_media)

def _mc_z_dodatki(tmp_path, monkeypatch, stevilo):
    mc = os_media.MediaCenter(str(tmp_path), roots=[], secret_decryptor=lambda s: s)
    mc.zasebno = True
    dodatki = ["https://d%02d.test" % i for i in range(stevilo)]
    klici = []
    monkeypatch.setattr(mc, "_stremio_strezniki", lambda: [{"url": k + "/manifest.json", "ime": k[8:11]} for k in dodatki])
    monkeypatch.setattr(media_servers, "stremio_tokovi", lambda k, tip, ident: klici.append(k) or [])
    monkeypatch.setattr(skrivni_dodatki, "je_nadomestek", lambda k: False)
    monkeypatch.setattr(mc, "_oznaci_webtor", lambda k, t: t, raising=False)
    return mc, dodatki, klici


def test_nevprasani_dodatki_nad_deset_niso_odgovor_tega_ni(tmp_path, monkeypatch):
    # Deset dodatkov odgovori »nimam«, enajsti in dvanajsti nista vprasana: naslov se ne sme skriti za 6 ur.
    mc, dodatki, klici = _mc_z_dodatki(tmp_path, monkeypatch, 12)
    assert mc._stremio_tokovi_vseh(dodatki[0], "movie", "tt0000001") == []
    assert sorted(klici) == dodatki[:10]
    assert mc._tokovi_odgovor.vsi is False


def test_do_deset_dodatkov_brez_toka_je_se_vedno_odgovor_vseh(tmp_path, monkeypatch):
    mc, dodatki, klici = _mc_z_dodatki(tmp_path, monkeypatch, 3)
    assert mc._stremio_tokovi_vseh(dodatki[0], "movie", "tt0000001") == []
    assert mc._tokovi_odgovor.vsi is True


# ---------------------------------------------------------------- add_server: skrivnost brez sirot (os_media)

class _Zbirka:
    """Lazna zbirka skrivnosti: belezi izdane in pozabljene oznake (vrednosti so izmisljene)."""

    def __init__(self):
        self.izdane, self.pozabljene = [], []

    def skrij(self, skrivnost):
        if not skrivnost:
            return ""
        self.izdane.append("oznaka-%d" % len(self.izdane))
        return self.izdane[-1]

    def pozabi(self, oznaka):
        if oznaka:
            self.pozabljene.append(oznaka)

    def sirote(self, mc):
        shranjene = {s.get("secret_enc") for s in mc._load().get("osebni_strezniki", [])}
        return set(self.izdane) - set(self.pozabljene) - shranjene


@pytest.fixture
def strezniki(tmp_path, monkeypatch):
    z = _Zbirka()
    mc = os_media.MediaCenter(str(tmp_path), roots=[], secret_encryptor=z.skrij, secret_decryptor=lambda s: s,
                              secret_forget=z.pozabi)
    monkeypatch.setattr(media_servers, "authenticate", lambda *a: {"token": "izmisljen-zeton", "user_id": "u1"})
    return mc, z


def _dodaj(mc, ponudnik="jellyfin", naslov="https://jf.example"):
    return mc.add_server(ponudnik, "Moj", naslov, "uporabnik", "izmisljeno-geslo")


def test_uspesno_dodan_streznik_obdrzi_svojo_skrivnost(strezniki):
    mc, z = strezniki
    assert _dodaj(mc)["ok"] is True
    assert z.izdane == ["oznaka-0"] and z.pozabljene == [] and z.sirote(mc) == set()


def test_ponovno_dodajanje_ne_pusti_sirote(strezniki):
    mc, z = strezniki
    assert _dodaj(mc)["ok"] is True
    assert _dodaj(mc).get("podvojen") is True
    assert z.pozabljene == ["oznaka-1"] and z.sirote(mc) == set()


def test_podvojitev_tik_pred_zapisom_ne_pusti_sirote(strezniki, monkeypatch):
    # Druga preverba (pod zaklepom, tik pred zapisom): drug klic je isti streznik dodal med sifriranjem.
    mc, z = strezniki
    assert _dodaj(mc)["ok"] is True
    pravi, klicev = mc._load, []

    def nalozi():
        klicev.append(1)
        return {"osebni_strezniki": []} if len(klicev) == 1 else pravi()
    monkeypatch.setattr(mc, "_load", nalozi)
    assert _dodaj(mc).get("podvojen") is True
    monkeypatch.setattr(mc, "_load", pravi)
    assert z.pozabljene == ["oznaka-1"] and z.sirote(mc) == set()


def test_zavrnjen_dodatek_ne_pusti_sirote(strezniki, monkeypatch):
    mc, z = strezniki
    monkeypatch.setattr(media_servers, "stremio_preveri", lambda base: "Dodatek ne ponuja nicesar predvajljivega.")
    r = _dodaj(mc, "stremio", "https://dodatek.example/manifest.json")
    assert r["ok"] is False
    assert z.izdane == ["oznaka-0"] and z.sirote(mc) == set()


def test_neuspel_zapis_ne_pusti_sirote(strezniki, monkeypatch):
    mc, z = strezniki

    def poln_disk(_data):
        raise OSError("ni prostora")
    pravi = mc._save
    monkeypatch.setattr(mc, "_save", poln_disk)
    with pytest.raises(OSError):
        _dodaj(mc)
    monkeypatch.setattr(mc, "_save", pravi)
    assert z.izdane == ["oznaka-0"] and z.sirote(mc) == set()


# ---------------------------------------------------------------- uvoz JSON, primer 1 (os_media.import_json)

def test_uvoz_virov_zavrne_stevilski_id_in_neveljavne_vnose(tmp_path):
    mc = os_media.MediaCenter(str(tmp_path), roots=[], secret_decryptor=lambda s: s)
    dober = {"id": "v1", "naslov": "Dober", "url": "https://tok.example/a.mp3", "vrsta": "glasba", "lastni": True}
    r = mc.import_json({"viri": [
        {"id": 5, "url": "https://a.example/list.m3u", "ime": "Stevilka"},
        {"id": "datoteka", "url": "file:///home/u/seznam.m3u", "ime": "Krajevna pot"},
        {"id": "dober", "url": "https://b.example/list.m3u", "ime": "Dober vir", "vnosi": [
            dober, {"naslov": "Krajevna", "url": "file:///home/u/zasebno.mp4"},
            {"naslov": "Skripta", "url": "javascript:alert(1)"}, {"naslov": "Arhiv", "url": "https://b.example/x.zip"}, "niz"]},
    ]})
    assert r["ok"] is True and r["st_dodanih"] == 1
    viri = mc._load()["viri"]
    assert [v["id"] for v in viri] == ["dober"], "id, ki ni niz, je podrl osvezitev vseh virov"
    assert viri[0]["vnosi"] == [{k: v for k, v in dober.items() if k != "lastni"}] and viri[0]["stevilo"] == 1


def test_uvoz_lastnega_izvoza_ohrani_vnose(tmp_path):
    prvi = os_media.MediaCenter(str(tmp_path / "a"), roots=[], secret_decryptor=lambda s: s)
    vnosi = os_media.parse_payload(b"#EXTM3U\n#EXTINF:-1,Radio\nhttps://tok.example/radio.mp3\n", "audio/x-mpegurl",
                                   "https://b.example/list.m3u", "vir1", "Moj vir")
    assert prvi.import_json({"viri": [{"id": "vir1", "url": "https://b.example/list.m3u", "ime": "Moj vir", "vnosi": vnosi}]})["ok"]
    drugi = os_media.MediaCenter(str(tmp_path / "b"), roots=[], secret_decryptor=lambda s: s)
    assert drugi.import_json(prvi.export_json())["st_dodanih"] == 1
    assert drugi._load()["viri"][0]["vnosi"] == vnosi and vnosi


# ---------------------------------------------------------------- lupina: okolje po neuspelem zagonu Qt (os_lupina)

@pytest.mark.parametrize("prej", [None, ""])
def test_neuspel_zagon_qt_povrne_gl_integracijo(monkeypatch, prej):
    # pozno=True nastavi xcb_egl; ce Qt ne vstane (manjkajoca knjiznica), programi, ki jih Safeer OS zazene, tega ne
    # smejo podedovati. Brez Qt: uvoz PySide6.QtCore je nadomescen z neuspehom.
    monkeypatch.setattr(os_lupina, "_qt_app", None)
    monkeypatch.setattr(os_lupina, "zelena", lambda: True)
    monkeypatch.setitem(sys.modules, "PySide6.QtCore", None)
    if prej is None:
        monkeypatch.delenv("QT_XCB_GL_INTEGRATION", raising=False)
    else:
        monkeypatch.setenv("QT_XCB_GL_INTEGRATION", prej)
    assert os_lupina.pripravi(["safeer-os"], pozno=True) is False
    assert os.environ.get("QT_XCB_GL_INTEGRATION") == prej
