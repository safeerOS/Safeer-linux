"""Najdbe pregleda CodeRabbit, kos 11 (20. 12. 2026): posodobitve (najvisji videni cas izdaje, zamenjava AppImage),
zapiski (neberljiva zbirka ni prazna), pretvorba datotek (ime izhoda tik pred premikom), nasi podprocesi (skupina z
zivimi potomci), tok torrenta v Medijskem centru (zapis rabe pred tokom, priprava v teku, odprt tok, zmogljivost za
novo datoteko obstojecega torrenta) in sledilniki s skrajsanim zapisom naslova.

Brez omrezja, brez pravih podprocesov in signalov (Popen, os.killpg in /proc so nadomesceni), brez pravega rqbit;
vse datoteke v zacasni mapi preizkusa."""
import errno
import json
import os
import signal
import subprocess
import threading
import time
import types

import pytest

from core import link_datoteke, os_posodobitve, os_pretvorba_datotek, os_torrent, os_torrent_tok, os_zapiski, otroci
from core import storitve_na_zahtevo

H1, H2 = "a" * 40, "b" * 40


@pytest.fixture(autouse=True)
def _doma_v_zacasni(tmp_path, monkeypatch):
    for ime, mapa in (("HOME", "dom"), ("XDG_CONFIG_HOME", "dom/.config"), ("XDG_CACHE_HOME", "dom/.cache"),
                      ("XDG_DATA_HOME", "dom/.local/share")):
        monkeypatch.setenv(ime, str(tmp_path / mapa))
    os.makedirs(tmp_path / "dom", exist_ok=True)


# ---------------------------------------------------------------- posodobitve: najvisji videni cas izdaje ostane

def test_starejsi_cas_izdaje_ne_zamenja_ze_videnega_novejsega(tmp_path):
    # Dve hkratni preverbi sta obe prebrali isti stari cas; tista z 12 shrani prva, zakasnjena z 11 za njo.
    pot = str(tmp_path / "posodobitve.json")
    os_posodobitve.nastavi_kanal("beta", pot)
    os_posodobitve._shrani_izdano(pot, "2026-12-12T00:00:00Z")
    os_posodobitve._shrani_izdano(pot, "2026-12-11T00:00:00Z")
    assert os_posodobitve._zadnje_izdano(pot) == "2026-12-12T00:00:00Z"
    # Seznam, izdan 11., se po tem zavrne (prej je bil sprejet, ker je v stanju ostalo 11).
    with pytest.raises(os_posodobitve.NapakaSvezine):
        os_posodobitve.preveri_svezino({"izdano": "2026-12-11T00:00:00Z", "potece": "2030-01-01T00:00:00Z"},
                                       os_posodobitve._zadnje_izdano(pot))
    # Kljuca kanalov sta locena, izbrani kanal ostane.
    os_posodobitve._shrani_izdano(pot, "2026-12-01T00:00:00Z", "izdano_beta")
    assert os_posodobitve._zadnje_izdano(pot, "izdano_beta") == "2026-12-01T00:00:00Z"
    assert os_posodobitve._zadnje_izdano(pot) == "2026-12-12T00:00:00Z"
    assert os_posodobitve.izbrani_kanal(pot) == "beta"


def test_novejsi_in_enak_cas_izdaje_se_shranita_neveljaven_se_zamenja(tmp_path):
    pot = str(tmp_path / "posodobitve.json")
    os_posodobitve._shrani_izdano(pot, "2026-12-12T00:00:00Z")
    os_posodobitve._shrani_izdano(pot, "2026-12-13T00:00:00Z")
    assert os_posodobitve._zadnje_izdano(pot) == "2026-12-13T00:00:00Z"
    with open(pot, "w", encoding="ascii") as f:
        json.dump({"izdano": "zzzz ni cas", "kanal": "beta"}, f)
    os_posodobitve._shrani_izdano(pot, "2026-12-01T00:00:00Z")      # neveljavna shranjena vrednost ne blokira
    assert os_posodobitve._zadnje_izdano(pot) == "2026-12-01T00:00:00Z"
    assert os_posodobitve.izbrani_kanal(pot) == "beta"
    with open(pot, "w", encoding="ascii") as f:
        json.dump({"izdano": "2026-99-99T00:00:00Z"}, f)            # prave oblike, a ni datum: preverba ga ne uposteva
    os_posodobitve._shrani_izdano(pot, "2026-12-01T00:00:00Z")
    assert os_posodobitve._zadnje_izdano(pot) == "2026-12-01T00:00:00Z"


# ---------------------------------------------------------------- posodobitve: AppImage na drugem datotecnem sistemu

def test_appimage_prekinjeno_kopiranje_ne_pokvari_tekoce_datoteke(tmp_path, monkeypatch):
    star, nov = tmp_path / "Safeer-OS.AppImage", tmp_path / "dol" / "Safeer-OS-nov.AppImage"
    nov.parent.mkdir()
    star.write_bytes(b"star, tekoci AppImage")
    nov.write_bytes(b"nov" * 100)
    monkeypatch.setenv("APPIMAGE", str(star))

    def premik_na_drug_disk(izvor, cilj):
        # Kot shutil.move med datotecnima sistemoma: kopira v cilj; disk se napolni sredi kopiranja.
        with open(cilj, "wb") as f:
            f.write(b"nov")
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(os_posodobitve.shutil, "move", premik_na_drug_disk)
    with pytest.raises(OSError):
        os_posodobitve.namesti_linux("appimage", [str(nov)])
    assert star.read_bytes() == b"star, tekoci AppImage"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Safeer-OS.AppImage", "dol", "dom"]     # brez ostankov
    assert nov.exists()                                                                           # prenos ostane


def test_appimage_z_drugega_diska_zamenja_atomarno(tmp_path, monkeypatch):
    star, nov = tmp_path / "Safeer-OS.AppImage", tmp_path / "dol" / "Safeer-OS-nov.AppImage"
    nov.parent.mkdir()
    star.write_bytes(b"star")
    nov.write_bytes(b"nov")
    monkeypatch.setenv("APPIMAGE", str(star))
    cilji = []

    def premik_na_drug_disk(izvor, cilj):
        cilji.append(cilj)
        with open(izvor, "rb") as a, open(cilj, "wb") as b:
            b.write(a.read())
        os.unlink(izvor)

    monkeypatch.setattr(os_posodobitve.shutil, "move", premik_na_drug_disk)
    r = os_posodobitve.namesti_linux("appimage", [str(nov)])
    assert r.returncode == 0 and r.stdout == str(star)
    assert cilji and cilji[0] != str(star) and os.path.dirname(cilji[0]) == str(tmp_path)   # nikoli naravnost v tekoco
    assert star.read_bytes() == b"nov" and os.access(star, os.X_OK)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Safeer-OS.AppImage", "dol", "dom"]


# ---------------------------------------------------------------- zapiski: neberljiva zbirka ni prazna zbirka

def test_pokvarjena_datoteka_zapiskov_se_ob_shranjevanju_ne_prepise(tmp_path):
    pot = tmp_path / "zapiski.json"
    pokvarjeno = b'{"zapiski": [{"id": "z1", "naslov": "Pomembno", "besedilo": "dolgo besedi'      # odrezan zapis
    pot.write_bytes(pokvarjeno)
    z = os_zapiski.Zapiski(str(pot))
    with pytest.raises(ValueError):
        z.shrani("", "Nov", "besedilo")
    assert pot.read_bytes() == pokvarjeno
    with pytest.raises(ValueError):
        z.izbrisi("z1")
    assert pot.read_bytes() == pokvarjeno
    assert z.seznam() == []                       # ogled ostane kot prej: prazen seznam, brez izjeme
    # Veljaven JSON napacne oblike je prav tako neznana vsebina.
    pot.write_text('["nekaj drugega"]', encoding="utf-8")
    with pytest.raises(ValueError):
        z.shrani("", "Nov", "besedilo")
    assert pot.read_text(encoding="utf-8") == '["nekaj drugega"]'


def test_zapiski_brez_datoteke_in_s_prazno_datoteko_delajo_kot_prej(tmp_path):
    z = os_zapiski.Zapiski(str(tmp_path / "novi" / "zapiski.json"))
    prvi = z.shrani("", "Prvi", "a")
    assert [x["id"] for x in z.seznam()] == [prvi["id"]]
    prazna = tmp_path / "prazna.json"
    prazna.write_bytes(b"")
    z2 = os_zapiski.Zapiski(str(prazna))
    drugi = z2.shrani("", "Drugi", "b")
    assert [x["id"] for x in z2.seznam()] == [drugi["id"]]
    assert z2.izbrisi(drugi["id"]) and z2.seznam() == []


# ---------------------------------------------------------------- pretvorba datotek: ime izhoda tik pred premikom

def _pretvori(tmp_path, monkeypatch, med_pretvorbo):
    """Ena pretvorba Slika.png -> webp z laznim orodjem; `med_pretvorbo(mapa)` tece, ko orodje ze dela."""
    mapa = tmp_path / "slike"
    mapa.mkdir()
    izvirnik = mapa / "Slika.png"
    izvirnik.write_bytes(b"png")
    zacasna = tmp_path / "zacasna"
    zacasna.mkdir()
    monkeypatch.setattr(os_pretvorba_datotek, "_zacasna_mapa", lambda: str(zacasna))

    def orodje(ukaz, **_k):
        with open(ukaz[-1], "wb") as f:
            f.write(b"webp iz pretvorbe")
        med_pretvorbo(mapa)
        return subprocess.CompletedProcess(ukaz, 0, b"", b"")

    P = os_pretvorba_datotek.Pretvorbe(najdi=lambda x: "/bin/" + x, zazeni=orodje)
    delo = {"id": "d1", "stanje": "caka", "koda": "", "izhod": "", "pot_izhoda": ""}
    P._teci(delo, str(izvirnik), "webp", "slika", "/bin/convert")
    return mapa, delo


def test_pretvorba_ne_prepise_datoteke_ki_je_nastala_med_pretvorbo(tmp_path, monkeypatch):
    # Uporabnik (ali druga pretvorba) med dolgo pretvorbo shrani datoteko z imenom, ki je bilo ob zacetku prosto.
    mapa, delo = _pretvori(tmp_path, monkeypatch, lambda m: (m / "Slika.webp").write_bytes(b"uporabnikova"))
    assert delo["stanje"] == "koncano"
    assert (mapa / "Slika.webp").read_bytes() == b"uporabnikova"
    assert delo["izhod"] == "Slika (1).webp"
    assert (mapa / "Slika (1).webp").read_bytes() == b"webp iz pretvorbe"
    assert sorted(os.listdir(mapa)) == ["Slika (1).webp", "Slika.png", "Slika.webp"]


def test_pretvorba_ne_zamenja_povezave_brez_cilja(tmp_path, monkeypatch):
    mapa, delo = _pretvori(tmp_path, monkeypatch, lambda m: os.symlink(str(m / "ni-je"), str(m / "Slika.webp")))
    assert delo["stanje"] == "koncano" and delo["izhod"] == "Slika (1).webp"
    assert os.path.islink(mapa / "Slika.webp")
    assert (mapa / "Slika (1).webp").read_bytes() == b"webp iz pretvorbe"


def test_pretvorba_ob_neuspelem_premiku_ne_pusti_rezervacije(tmp_path, monkeypatch):
    def premik(_a, _b):
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(os_pretvorba_datotek.shutil, "move", premik)
    mapa, delo = _pretvori(tmp_path, monkeypatch, lambda m: None)
    assert (delo["stanje"], delo["koda"]) == ("napaka", "ni_uspelo")
    assert sorted(os.listdir(mapa)) == ["Slika.png"]


# ---------------------------------------------------------------- otroci: skupina z zivimi potomci ostane v evidenci

class _LazniOtrok:
    """Namesto subprocess.Popen: brez procesa. Stevilke so izmisljene; os.killpg in /proc sta nadomescena."""
    naslednji = [700001]

    def __init__(self, ukaz, **_k):
        self.pid = self.naslednji[0]
        self.naslednji[0] += 1
        self.returncode = None

    def poll(self):
        return self.returncode


def _lazni_procesi(monkeypatch):
    zive, signali, izdane = set(), [], set()

    def killpg(skupina, sig):
        if skupina not in zive:
            raise ProcessLookupError(skupina)
        if sig:
            signali.append((skupina, sig))
            zive.discard(skupina)               # skupina uboga SIGTERM

    monkeypatch.setattr(otroci.subprocess, "Popen", _LazniOtrok)
    monkeypatch.setattr(otroci.os, "killpg", killpg)
    monkeypatch.setattr(otroci.os, "getpgrp", lambda: 1)
    monkeypatch.setattr(otroci.os, "getpgid", lambda pid: pid)
    monkeypatch.setattr(otroci, "_zivi_clan", lambda skupina: skupina in zive)
    monkeypatch.setattr(otroci, "_stevilka_ponovno_izdana", lambda skupina: skupina in izdane, raising=False)
    monkeypatch.setattr(otroci, "_dolgozivi", {})
    monkeypatch.setattr(otroci, "_skupine", {})
    monkeypatch.setattr(otroci, "_atexit", {"namescen": True})      # atexit ne sme klicati pravega killpg z lazno stevilko
    return zive, signali, izdane


def test_koncan_glavni_proces_z_zivimi_potomci_ostane_za_pospravljanje(monkeypatch):
    zive, signali, izdane = _lazni_procesi(monkeypatch)
    prvi = otroci.zazeni(["soffice"], dolgoziv=True)
    zive.add(prvi.pid)
    prvi.returncode = 0                              # oosplash je koncal, soffice.bin v isti skupini tece naprej
    drugi = otroci.zazeni(["ffmpeg"])                # naslednji zagon je prej zapis prvega zavrgel
    assert prvi.pid in otroci._dolgozivi
    assert otroci.pospravi_vse(rok=0.2) == 1
    assert signali == [(prvi.pid, signal.SIGTERM)]
    assert prvi.pid not in otroci._dolgozivi and drugi.pid not in otroci._dolgozivi


def test_koncan_glavni_proces_s_prazno_skupino_se_zavrze_kot_prej(monkeypatch):
    zive, signali, izdane = _lazni_procesi(monkeypatch)
    prvi = otroci.zazeni(["soffice"], dolgoziv=True)
    prvi.returncode = 0                              # skupina je prazna (ni v `zive`)
    otroci._dolgozivi[700999] = (object(), 700999)   # nadomestni objekt brez poll(): ni pravi otrok
    otroci.zazeni(["ffmpeg"])
    assert otroci._dolgozivi == {} and prvi.pid not in otroci._skupine
    assert otroci.pospravi_vse(rok=0.2) == 0 and signali == []


def test_ponovno_izdana_stevilka_skupine_ni_nasa(monkeypatch):
    # Skupina se je izpraznila in jedro je stevilko dalo tujemu vodji skupine: zapis gre, tujec ne dobi signala.
    zive, signali, izdane = _lazni_procesi(monkeypatch)
    prvi = otroci.zazeni(["soffice"], dolgoziv=True)
    prvi.returncode = 0
    zive.add(prvi.pid)
    izdane.add(prvi.pid)
    otroci.zazeni(["ffmpeg"])
    assert prvi.pid not in otroci._dolgozivi and prvi.pid not in otroci._skupine
    assert otroci.pospravi_vse(rok=0.2) == 0 and signali == []


def test_preverba_ponovno_izdane_stevilke_bere_proc(monkeypatch):
    videno = []
    monkeypatch.setattr(otroci.os.path, "exists", lambda pot: videno.append(pot) or pot == "/proc/4242")
    preveri = getattr(otroci, "_stevilka_ponovno_izdana", lambda _s: None)
    assert preveri(4242) is True and preveri(4243) is False
    assert videno == ["/proc/4242", "/proc/4243"]


# ---------------------------------------------------------------- tok torrenta (Medijski center)

class _Motor:
    """Namesto rqbit: torrent z dvema epizodama."""

    def __init__(self, mapa):
        self.mapa_prenosov = str(mapa)
        self.torrenti = {}              # hash -> id
        self.vkljucene = {}             # hash -> mnozica izbranih datotek
        self.dodane, self.odstranjeni, self.ustavitve = [], [], 0
        self.tok_pade = 0
        self.odprti = set()             # id-ji torrentov z odprtim tokom
        self.tece_odgovori = []         # vnaprej dolocen izid tece(); nato True
        self.v_branju, self.naprej = threading.Event(), None

    def zazeni(self):
        pass

    def tece(self):
        return self.tece_odgovori.pop(0) if self.tece_odgovori else True

    def ustavi_motor(self):
        self.ustavitve += 1

    def preberi(self, uri):
        self.v_branju.set()
        if self.naprej is not None:
            assert self.naprej.wait(4)
        return {"hash": os_torrent.razcleni_magnet(uri)["hash"], "ime": "Serija", "uri": uri, "datoteke": [
            {"i": 0, "ime": "Serija/S01E01.mkv", "velikost": 5000, "vrsta": "video"},
            {"i": 1, "ime": "Serija/S01E02.mkv", "velikost": 7000, "vrsta": "video"}]}

    def dodaj(self, uri, izbrane):
        h = os_torrent.razcleni_magnet(uri)["hash"]
        self.torrenti.setdefault(h, len(self.torrenti) + 1)
        self.vkljucene.setdefault(h, set()).update(izbrane)
        self.dodane.append((h, list(izbrane)))
        return self.torrenti[h]

    def tok(self, tid, i):
        if self.tok_pade:
            self.tok_pade -= 1
            raise os_torrent.NapakaTorrenta("api_500")
        return "http://127.0.0.1:5555/t/skrito%d/%d.mkv" % (tid, i)

    def podnapisi_za(self, tid, i):
        return []

    def seznam(self):
        return [{"id": tid, "hash": h, "ime": "Serija",
                 "datoteke": [{"i": i, "vkljucena": i in self.vkljucene.get(h, ())} for i in (0, 1)]}
                for h, tid in self.torrenti.items()]

    def magnet(self, tid):
        return ""

    def tok_odprt(self, tid):
        return tid in self.odprti

    def odstrani(self, tid, z_datotekami=False):
        h = next(h for h, t in self.torrenti.items() if t == tid)
        self.torrenti.pop(h)
        self.odstranjeni.append((h, z_datotekami))
        return True


def _pripravi(m, raba, h=H1, **k):
    k.setdefault("zmogljivost", lambda mapa, potrebno: "")
    return os_torrent_tok.pripravi(h, torrenti=m, mape_stanja=[], pot=str(raba), **k)


def test_spodletel_tok_ne_naredi_iz_samodejnega_prenosa_uporabnikovega(tmp_path):
    m, raba = _Motor(tmp_path), tmp_path / "raba.json"
    m.tok_pade = 1
    with pytest.raises(os_torrent.NapakaTorrenta):
        _pripravi(m, raba, indeks=0)
    assert H1 in m.torrenti                                           # motor ga ze ima
    assert H1 in link_datoteke._beri_rabo(str(raba))                  # ... in je zapisan kot prenos zaradi gledanja
    assert _pripravi(m, raba, indeks=0)["zacasen"] is True            # ponovni poskus ga ne steje za uporabnikovega
    # Po 12 urah brez gledanja ga ciscenje odstrani (prej je ostal za vedno).
    assert os_torrent_tok.pocisti(m, str(raba), zdaj=time.time() + 13 * 3600) == [H1]


def test_uporabnikov_torrent_ostane_brez_zapisa_tudi_ce_tok_pade(tmp_path):
    m, raba = _Motor(tmp_path), tmp_path / "raba.json"
    m.torrenti[H1], m.vkljucene[H1] = 9, {0}                          # dodal ga je uporabnik (Magnet povezave)
    m.tok_pade = 1
    with pytest.raises(os_torrent.NapakaTorrenta):
        _pripravi(m, raba, indeks=0)
    assert _pripravi(m, raba, indeks=0)["zacasen"] is False
    assert link_datoteke._beri_rabo(str(raba)) == {}


def test_nova_datoteka_obstojecega_torrenta_preveri_zmogljivost(tmp_path):
    m, raba = _Motor(tmp_path), tmp_path / "raba.json"
    _pripravi(m, raba, indeks=0)                                      # prva epizoda se prenasa
    vprasano = []

    def poln_disk(mapa, potrebno):
        vprasano.append(potrebno)
        return "ni_prostora"

    with pytest.raises(os_torrent.NapakaTorrenta) as e:
        _pripravi(m, raba, indeks=1, zmogljivost=poln_disk)           # druga epizoda: 7000 bajtov, prostora ni
    assert str(e.value) == "ni_prostora" and 7000 in vprasano
    assert m.dodane == [(H1, [0])]                                    # druga epizoda se ni zacela prenasati
    # Datoteka, ki se ze prenasa, zmogljivosti ne preverja znova (kot prej): predvajanje se nadaljuje.
    assert _pripravi(m, raba, indeks=0, zmogljivost=poln_disk)["indeks"] == 0


def test_ciscenje_ne_odstrani_torrenta_z_odprtim_tokom(tmp_path):
    m, raba = _Motor(tmp_path), tmp_path / "raba.json"
    _pripravi(m, raba, H1, indeks=0)
    _pripravi(m, raba, H2, indeks=0)
    zdaj = time.time()
    link_datoteke._pisi_rabo(str(raba), {H1: zdaj - 13 * 3600, H2: zdaj - 13 * 3600})
    m.odprti = {m.torrenti[H1]}                                       # H1 nekdo gleda ze 13 ur brez nove priprave
    assert os_torrent_tok.pocisti(m, str(raba), zdaj=zdaj) == [H2]
    assert H1 in m.torrenti and H1 in link_datoteke._beri_rabo(str(raba))
    # Tudi ob pomanjkanju prostora ne (starejsi od 6 ur, a se predvaja).
    assert os_torrent_tok.pocisti(m, str(raba), zdaj=zdaj, dovolj=lambda: False) == []
    assert H1 in m.torrenti
    m.odprti = set()                                                  # predvajanje se je koncalo: naslednji pregled
    assert os_torrent_tok.pocisti(m, str(raba), zdaj=zdaj) == [H1]


def test_posrednik_toka_steje_odprte_tokove_po_torrentu(tmp_path, monkeypatch):
    t = os_torrent.Torrenti(str(tmp_path / "prenosi"), str(tmp_path / "stanje"), program="ni-programa",
                            nastavitve=str(tmp_path / "safeer.json"))
    try:
        monkeypatch.setattr(t, "tece", lambda: True)
        monkeypatch.setattr(t, "_rabi", lambda: None)
        t._tokovi["skrivnost"] = (7, 0)
        med_tokom = []
        odprt = lambda tid: getattr(t, "tok_odprt", lambda _tid: False)(tid)      # noqa: E731
        zahteva = object.__new__(os_torrent._Obravnava)
        zahteva.server = types.SimpleNamespace(torrenti=t)
        zahteva.client_address = ("127.0.0.1", 40000)
        zahteva.path = "/t/skrivnost/0.mkv"
        zahteva.headers = {}
        zahteva._prenesi_tok = lambda *_a: med_tokom.append((odprt(7), odprt(8)))
        zahteva._tok(False)
        assert med_tokom == [(True, False)]         # med branjem je odprt tok torrenta 7, ne drugega
        assert not odprt(7) and t._aktivni_tokovi == 0
    finally:
        storitve_na_zahtevo._za_preizkus()


def test_napaka_zagona_motorja_sprosti_stevca_toka(tmp_path, monkeypatch):
    """Pregled ecc 20. 12. 2026: napaka, ki ni NapakaTorrenta ali OSError (npr. BadStatusLine), je pustila tok odprt
    za vedno - torrenta ciscenje nikoli ne bi odstranilo."""
    import http.client
    t = os_torrent.Torrenti(str(tmp_path / "prenosi"), str(tmp_path / "stanje"), program="ni-programa",
                            nastavitve=str(tmp_path / "safeer.json"))
    try:
        monkeypatch.setattr(t, "tece", lambda: False)
        monkeypatch.setattr(t, "zazeni", lambda: (_ for _ in ()).throw(http.client.BadStatusLine("x")))
        t._tokovi["skrivnost"] = (7, 0)
        odgovori = []
        zahteva = object.__new__(os_torrent._Obravnava)
        zahteva.server = types.SimpleNamespace(torrenti=t)
        zahteva.client_address = ("127.0.0.1", 40000)
        zahteva.path = "/t/skrivnost/0.mkv"
        zahteva.headers = {}
        zahteva._prazen = odgovori.append
        zahteva._tok(False)
        assert odgovori == [503]
        assert not t.tok_odprt(7) and t._aktivni_tokovi == 0
    finally:
        storitve_na_zahtevo._za_preizkus()


def test_sledilnik_z_znakom_nul_ne_podre_razclenjevanja_magneta():
    assert os_torrent._javen_sledilnik("udp://a\x00.b:80/x") is True
    m = "magnet:?xt=urn:btih:" + "a" * 40 + "&tr=udp%3A%2F%2Fa%2500.b%3A80"
    assert os_torrent.razcleni_magnet(m) is not None


def test_ciscenje_ne_ugasne_motorja_med_pripravo_ki_se_tece(tmp_path, monkeypatch):
    m, raba = _Motor(tmp_path), tmp_path / "raba.json"
    opravila = {}
    monkeypatch.setattr(os_torrent_tok, "_CISCENJE_TECE", False)
    monkeypatch.setattr(os_torrent_tok, "podprto", lambda: True)
    monkeypatch.setattr(os_torrent_tok, "pot_rabe", lambda: str(raba))
    monkeypatch.setattr(os_torrent, "torrenti", lambda: m)
    monkeypatch.setattr(storitve_na_zahtevo, "opravilo", lambda ime, delo, *_a: opravila.setdefault(ime, delo))
    os_torrent_tok.zazeni_ciscenje()
    ciscenje = opravila["ciscenje_gledanja"]

    # Priprava zacne brati metapodatke (do 90 s) ...
    m.naprej = threading.Event()
    izid = {}
    nit = threading.Thread(target=lambda: izid.update(tok=_pripravi(m, raba, H1, indeks=0)), daemon=True)
    nit.start()
    assert m.v_branju.wait(4)
    time.sleep(0.02)
    # ... medtem pride na vrsto urno ciscenje: nasel je ugasnjen motor (tekel = False) in star zapis.
    link_datoteke._pisi_rabo(str(raba), {H2: time.time() - 13 * 3600})
    m.tece_odgovori = [False]
    ciscenje()
    assert m.ustavitve == 0, "motor je bil ugasnjen med branjem metapodatkov"
    m.naprej.set()
    nit.join(4)
    assert izid["tok"]["url"]


def test_ciscenje_brez_uporabnikovega_dela_motor_ugasne_kot_prej(tmp_path, monkeypatch):
    m, raba = _Motor(tmp_path), tmp_path / "raba.json"
    opravila = {}
    monkeypatch.setattr(os_torrent_tok, "_CISCENJE_TECE", False)
    monkeypatch.setattr(os_torrent_tok, "_ZADNJA_PRIPRAVA", 0.0)
    monkeypatch.setattr(os_torrent_tok, "podprto", lambda: True)
    monkeypatch.setattr(os_torrent_tok, "pot_rabe", lambda: str(raba))
    monkeypatch.setattr(os_torrent, "torrenti", lambda: m)
    monkeypatch.setattr(storitve_na_zahtevo, "opravilo", lambda ime, delo, *_a: opravila.setdefault(ime, delo))
    os_torrent_tok.zazeni_ciscenje()
    link_datoteke._pisi_rabo(str(raba), {H2: time.time() - 13 * 3600})
    m.tece_odgovori = [False]
    opravila["ciscenje_gledanja"]()
    assert m.ustavitve == 1


# ---------------------------------------------------------------- sledilniki: skrajsan zapis naslova ni javno ime

@pytest.mark.parametrize("sledilnik", ["http://127.1/announce", "http://0x7f.0.0.1:6969/announce",
                                        "udp://10.1:6969/announce", "http://192.168.257/announce",
                                        "http://0300.0250.1.1/announce"])
def test_sledilnik_s_skrajsanim_zasebnim_naslovom_se_zavrne(sledilnik):
    assert os_torrent._javen_sledilnik(sledilnik) is False
    m = os_torrent.razcleni_magnet("magnet:?xt=urn:btih:" + H1 + "&tr=" + sledilnik.replace(":", "%3A").replace("/", "%2F"))
    assert m is not None and m["sledilniki"] == [] and "tr=" not in m["uri"]


@pytest.mark.parametrize("sledilnik", ["udp://tracker.opentrackr.org:1337/announce", "udp://9.rarbg.to:2710/announce",
                                        "https://tracker.1337x.org/announce", "http://1.1.1.1/announce",
                                        "udp://tracker.0x7c0.com:6969/announce"])
def test_javni_sledilniki_ostanejo(sledilnik):
    assert os_torrent._javen_sledilnik(sledilnik) is True
