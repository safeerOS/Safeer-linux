"""Kljuc TMDB ni v kodi: vsak uporabnik vnese svojega (Nastavitve, okno Viri). Odlocitev lastnika 12. 12. 2026.

Preizkusi uporabljajo samo lazen kljuc. Pravega nikjer ne navajamo: odsotnost v kodi preverja vzorec 32-hex, trditev
pa je izracunan bool s stalnim sporocilom (pytest ob padcu sicer izpise ujemanje).
"""
import json
import os
import re
import shutil
import stat
import subprocess
import threading
import urllib.error
from pathlib import Path

import pytest

from core import os_media
from core.os_media import MediaCenter

KOREN = Path(__file__).resolve().parent.parent
LAZEN = "ab" * 16                      # 32 znakov hex, samo za preizkus
DRUGI_LAZEN = "cd" * 16


class Odgovor:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        return b'{"images": {}}'


class Omrezje:
    """Nadomestek za odpri_varno: steje klice in si zapomni naslove (v testu, ne v izpisu)."""

    def __init__(self, napaka=None):
        self.naslovi = []
        self.napaka = napaka

    def __call__(self, url, **k):
        self.naslovi.append(str(url))
        if self.napaka is not None:
            raise self.napaka
        return Odgovor()


@pytest.fixture
def mc(tmp_path, monkeypatch):
    monkeypatch.delenv("SAFEER_TMDB_API_KEY", raising=False)
    return MediaCenter(str(tmp_path), roots=[])


@pytest.fixture
def omrezje(monkeypatch):
    o = Omrezje()
    monkeypatch.setattr(os_media, "odpri_varno", o)
    return o


def test_v_kodi_ni_kljuca_tmdb():
    koda = (KOREN / "core" / "os_media.py").read_text(encoding="utf-8")
    najden = re.search(r"(?<![0-9A-Za-z])[0-9a-f]{32}(?![0-9A-Za-z])", koda) is not None
    assert not najden, "core/os_media.py vsebuje niz 32-hex (trdokodiran kljuc?)"


def test_brez_kljuca_ni_zahteve(mc, omrezje):
    with pytest.raises(Exception):
        mc._tmdb("/movie/popular")
    assert mc.watch_regions("sl") == {"regions": []}
    assert mc._tmdb_catalog({}, "", "film", "", 1) == ([], 1)
    assert omrezje.naslovi == [], "brez kljuca ne sme biti nobene zahteve"
    assert mc.tmdb_stanje() == {"nastavljen": False, "okolje": False, "shranjen": False}


def test_shrani_preveri_enkrat_in_zapise_0600(mc, omrezje):
    r = mc.tmdb_shrani("  " + LAZEN + " ")
    assert r["ok"] is True and r["koda"] == "shranjen"
    assert len(omrezje.naslovi) == 1, "preverba je en sam klic"
    assert LAZEN not in json.dumps(r), "kljuc se ne vrne strani"
    dat = Path(mc.config_dir) / "tmdb-kljuc.json"
    assert stat.S_IMODE(dat.stat().st_mode) == 0o600
    assert mc.tmdb_stanje() == {"nastavljen": True, "okolje": False, "shranjen": True}
    assert mc.tmdb_kljuc() == LAZEN
    mc._tmdb("/movie/popular")
    assert "api_key=" + LAZEN in omrezje.naslovi[-1]


@pytest.mark.parametrize("vnos", [None, "", "   ", "kratek", "zz" * 16, LAZEN + "0", 12345])
def test_napacna_oblika_brez_omrezja(mc, omrezje, vnos):
    r = mc.tmdb_shrani(vnos)
    assert r["ok"] is False and r["koda"] == "n_oblika"
    assert omrezje.naslovi == []
    assert mc.tmdb_stanje()["nastavljen"] is False


def test_zavrnjen_kljuc_se_ne_shrani(mc, monkeypatch):
    o = Omrezje(urllib.error.HTTPError("https://x.example/?api_key=" + LAZEN, 401, "Unauthorized", {}, None))
    monkeypatch.setattr(os_media, "odpri_varno", o)
    r = mc.tmdb_shrani(LAZEN)
    assert (r["ok"], r["koda"]) == (False, "ne_velja")
    assert LAZEN not in json.dumps(r)
    assert mc.tmdb_stanje()["nastavljen"] is False
    assert not (Path(mc.config_dir) / "tmdb-kljuc.json").exists()


def test_brez_omrezja_se_ne_shrani(mc, monkeypatch):
    monkeypatch.setattr(os_media, "odpri_varno", Omrezje(OSError("brez omrezja " + LAZEN)))
    r = mc.tmdb_shrani(LAZEN)
    assert (r["ok"], r["koda"]) == (False, "omrezje")
    assert LAZEN not in json.dumps(r)
    assert mc.tmdb_stanje()["nastavljen"] is False


def test_odstrani(mc, omrezje):
    mc.tmdb_shrani(LAZEN)
    r = mc.tmdb_odstrani()
    assert r["ok"] is True
    assert mc.tmdb_stanje()["nastavljen"] is False and mc.tmdb_kljuc() == ""
    stevilo = len(omrezje.naslovi)
    with pytest.raises(Exception):
        mc._tmdb("/movie/popular")
    assert len(omrezje.naslovi) == stevilo
    assert mc.tmdb_odstrani()["ok"] is True            # drugic ni napaka


def test_okolje_ima_prednost(mc, omrezje, monkeypatch):
    mc.tmdb_shrani(LAZEN)
    monkeypatch.setenv("SAFEER_TMDB_API_KEY", DRUGI_LAZEN)
    assert mc.tmdb_kljuc() == DRUGI_LAZEN
    assert mc.tmdb_stanje() == {"nastavljen": True, "okolje": True, "shranjen": True}
    mc.tmdb_odstrani()
    assert mc.tmdb_kljuc() == DRUGI_LAZEN               # okolje ostane, shranjenega ni vec
    monkeypatch.delenv("SAFEER_TMDB_API_KEY")
    assert mc.tmdb_kljuc() == ""


def test_odstrani_samo_kljuc_iz_okolja_ne_trdi_odstranjen(mc, omrezje, monkeypatch):
    # Pregled agy 1.0.142 (6b): brez shranjenega kljuca je Odstrani izpisal »odstranjen«, kljuc iz okolja pa je ostal.
    monkeypatch.setenv("SAFEER_TMDB_API_KEY", DRUGI_LAZEN)
    spremembe = []
    monkeypatch.setattr(mc, "_tmdb_spremenjen", lambda: spremembe.append(1))
    r = mc.tmdb_odstrani()
    assert r["ok"] is False and r["koda"] == "okolje"
    assert r["stanje"] == {"nastavljen": True, "okolje": True, "shranjen": False}
    assert mc.tmdb_kljuc() == DRUGI_LAZEN and spremembe == []


def test_odstrani_shranjenega_ob_okolju_pove_da_okolje_ostane(mc, omrezje, monkeypatch):
    mc.tmdb_shrani(LAZEN)
    monkeypatch.setenv("SAFEER_TMDB_API_KEY", DRUGI_LAZEN)
    spremembe = []
    monkeypatch.setattr(mc, "_tmdb_spremenjen", lambda: spremembe.append(1))
    r = mc.tmdb_odstrani()
    assert r["ok"] is True and r["koda"] == "odstranjen_okolje"
    assert r["stanje"] == {"nastavljen": True, "okolje": True, "shranjen": False}
    assert spremembe == [], "veljavni kljuc (iz okolja) se ni spremenil: pogledi kataloga ostanejo"


@pytest.mark.parametrize("sprememba", ["odstrani", "shrani"])
def test_sprememba_kljuca_izbrise_poglede_in_odgovore(mc, omrezje, sprememba):
    """Po odstranitvi ali zamenjavi kljuca shranjeni pogledi kataloga in odgovori TMDB ne smejo vec priti na zaslon."""
    if sprememba == "odstrani":
        mc.tmdb_shrani(LAZEN)
    mc._zapomni_katalog("pogled", {"vnosi": [{"id": "catalog:gladiator", "naslov": "Gladiator"}]})
    with mc._predpomnilnik_lock:
        mc._nalozi_predpomnilnik()["tmdb"]["odtis"] = {"cas": 1.0, "uporabljeno": 1.0, "podatki": {"results": [1]}}
    mc.tmdb_odstrani() if sprememba == "odstrani" else mc.tmdb_shrani(DRUGI_LAZEN)
    with mc._predpomnilnik_lock:
        shramba = mc._nalozi_predpomnilnik()
        assert shramba["katalog"] == {} and shramba["tmdb"] == {}


def test_poskodovana_datoteka_ne_zrusi(mc):
    Path(mc.config_dir, "tmdb-kljuc.json").write_text("{ne json", encoding="utf-8")
    assert mc.tmdb_kljuc() == ""
    Path(mc.config_dir, "tmdb-kljuc.json").write_text(json.dumps({"kljuc": 5}), encoding="utf-8")
    assert mc.tmdb_stanje()["nastavljen"] is False


def test_most_vrne_samo_kode(tmp_path, monkeypatch):
    from core import os_katalog as K
    monkeypatch.delenv("SAFEER_TMDB_API_KEY", raising=False)
    kat = K.Katalog(str(tmp_path), lambda *_: None, lambda f: f(), *(lambda *a, **k: True,) * 4)
    assert kat.pozna("mediaTmdbKljuc")
    izid = {}
    t = threading.Thread(target=lambda: izid.update(v=kat.izvedi("mediaTmdbKljuc", ["stanje"])))
    t.start()
    t.join(10)
    assert izid["v"]["stanje"] == {"nastavljen": False, "okolje": False, "shranjen": False}
    monkeypatch.setattr(os_media, "odpri_varno", Omrezje(RuntimeError("v izjemi je kljuc " + LAZEN)))
    r = kat.izvedi("mediaTmdbKljuc", ["shrani", LAZEN])
    assert r["ok"] is False and LAZEN not in json.dumps(r)
    assert kat.izvedi("mediaTmdbKljuc", ["neznano"])["ok"] is False
    assert kat.izvedi("mediaTmdbKljuc", ["odstrani"])["ok"] is True


JEZIKI = ("sl", "en", "de", "es", "fr", "it")


def _besedila(jezik):
    src = (KOREN / "assets" / "os" / "besedila.js").read_text(encoding="utf-8")
    bloki = re.findall(r"Object\.assign\(BESEDILA_OS\.%s, (\{\"tmdbNaslov\".*?\})\);" % jezik, src)
    assert len(bloki) == 1, jezik
    return json.loads(bloki[0])


def test_besedila_v_vseh_jezikih():
    sl = _besedila("sl")
    for k in ("tmdbNavodilo", "tmdbPreveri", "tmdbOdstrani", "tmdbNastavljen", "tmdbNiNastavljen", "tmdbNamig",
              "tmdbKoda_shranjen", "tmdbKoda_n_oblika", "tmdbKoda_ne_velja", "tmdbKoda_omrezje", "tmdbKoda_napaka",
              "tmdbKoda_okolje", "tmdbKoda_odstranjen_okolje"):
        assert k in sl, k
    assert sl["tmdbNamig"] == "Za plakate in opise vnesi svoj ključ TMDB v Nastavitvah"
    for j in JEZIKI[1:]:
        b = _besedila(j)
        assert set(b) == set(sl), j
        assert all(isinstance(v, str) and v.strip() for v in b.values()), j


def test_vmesnik_je_povezan():
    html = (KOREN / "assets" / "os" / "index.html").read_text(encoding="utf-8")
    js = (KOREN / "assets" / "os" / "os.js").read_text(encoding="utf-8")
    for ident in ("tmdbSekcija", "tmdbObrazec", "tmdbKljuc", "tmdbPreveri", "tmdbOdstrani", "tmdbStanje", "tmdbSporocilo",
                  "mediaTmdbNamig"):
        assert 'id="%s"' % ident in html, ident
    assert re.search(r'id="tmdbKljuc"[^>]*type="password"|type="password"[^>]*id="tmdbKljuc"', html)
    assert "themoviedb.org" in (KOREN / "assets" / "os" / "besedila.js").read_text(encoding="utf-8")
    assert js.count('klic("mediaTmdbKljuc"') >= 3
    assert "os_media.py" not in html


# --- stran: prave funkcije iz os.js v node (kot tests/test_debrid_izbor_usenet.py) ---------------------------------
STRAN_OKOLJE = r"""
function Seznam() { this.c = {}; }
Seznam.prototype.toggle = function (k, v) { this.c[k] = !!v; };
Seznam.prototype.add = function (k) { this.c[k] = true; };
Seznam.prototype.remove = function (k) { this.c[k] = false; };
Seznam.prototype.contains = function (k) { return !!this.c[k]; };
function El() { this.hidden = false; this.disabled = false; this.value = ""; this.textContent = ""; this.placeholder = "";
  this.classList = new Seznam(); }
var elementi = {};
function $(id) { return elementi[id] || (elementi[id] = new El()); }
%s
var jezik = "sl";
function t(k, z) { var b = BESEDILA_OS[jezik][k]; if (b == null) b = k; return b; }
var odzivi = {}, klici = [];
function klic(ime, args) { klici.push([ime, args]); var o = odzivi[ime]; return Promise.resolve(typeof o === "function" ? o(args) : o); }
var kat = { filter: "film" };
function izpisi(x) { setTimeout(function () { console.log(JSON.stringify(x())); }, 20); }
"""


def _stran(koda):
    node = shutil.which("node")
    if not node:
        pytest.skip("node ni namescen")
    js = (KOREN / "assets" / "os" / "os.js").read_text(encoding="utf-8")
    deklaracija = "var tmdb = { stanje" + js.split("  var tmdb = { stanje", 1)[1].split("\n", 1)[0]
    imena = ("tmdbNamig", "tmdbSporocilo", "tmdbPonastaviOdstrani", "tmdbNarisi", "tmdbOdgovor", "naloziTmdb",
             "naloziTmdbStanje", "tmdbShrani", "tmdbOdstrani")
    funkcije = "".join("function %s(" % i + js.split("  function %s(" % i, 1)[1].split("\n  }\n", 1)[0] + "\n  }\n"
                       for i in imena)
    besedila = (KOREN / "assets" / "os" / "besedila.js").read_text(encoding="utf-8")
    izid = subprocess.run([node, "-"], input=STRAN_OKOLJE % besedila + deklaracija + funkcije + koda,
                          capture_output=True, text=True, timeout=30)
    assert izid.returncode == 0, izid.stderr[-1500:]
    return json.loads(izid.stdout)


def test_stran_shrani_posle_vneseni_kljuc():
    izid = _stran(r"""
    tmdb.stanje = { nastavljen: false, okolje: false };
    odzivi.mediaTmdbKljuc = function (a) { return { ok: true, koda: "shranjen", stanje: { nastavljen: true, okolje: false } }; };
    $("tmdbKljuc").value = "%s";
    tmdbShrani();
    izpisi(function () { return [klici, $("tmdbKljuc").value, $("tmdbSporocilo").textContent, $("tmdbStanje").textContent,
                                 $("mediaTmdbNamig").hidden]; });
    """ % LAZEN)
    assert izid[0] == [["mediaTmdbKljuc", ["shrani", LAZEN]]]
    assert izid[1] == "", "polje se po uspehu izprazni"
    assert izid[2] == "Ključ je veljaven in shranjen."
    assert izid[3] == "Ključ je nastavljen." and izid[4] is True


def test_stran_zavrnjen_kljuc_ostane_v_polju():
    izid = _stran(r"""
    tmdb.stanje = { nastavljen: false, okolje: false };
    odzivi.mediaTmdbKljuc = function (a) { return { ok: false, koda: "ne_velja", stanje: { nastavljen: false, okolje: false } }; };
    $("tmdbKljuc").value = "%s";
    tmdbShrani();
    izpisi(function () { return [$("tmdbKljuc").value, $("tmdbSporocilo").textContent, $("tmdbOdstrani").disabled]; });
    """ % LAZEN)
    assert izid[0] == LAZEN and izid[1] == "TMDB je ključ zavrnil – ni shranjen." and izid[2] is True


def test_stran_namig_brez_kljuca_na_filmih_in_serijah():
    izid = _stran(r"""
    var r = [];
    tmdb.stanje = { nastavljen: false, okolje: false };
    ["film", "serija", "vse", "video", "glasba", "radio"].forEach(function (f) { kat.filter = f; tmdbNamig(); r.push([f, $("mediaTmdbNamig").hidden]); });
    tmdb.stanje = { nastavljen: true, okolje: false }; kat.filter = "film"; tmdbNamig(); r.push(["nastavljen", $("mediaTmdbNamig").hidden]);
    izpisi(function () { return r; });
    """)
    assert izid == [["film", False], ["serija", False], ["vse", False], ["video", False], ["glasba", True],
                    ["radio", True], ["nastavljen", True]]


def test_stran_odstrani_potrdi_z_drugim_klikom():
    izid = _stran(r"""
    tmdb.stanje = { nastavljen: true, okolje: false };
    odzivi.mediaTmdbKljuc = function (a) { return { ok: true, koda: "odstranjen", stanje: { nastavljen: false, okolje: false } }; };
    tmdbOdstrani();
    var po1 = klici.length;
    tmdbOdstrani();
    izpisi(function () { return [po1, klici, $("tmdbStanje").textContent, $("mediaTmdbNamig").hidden]; });
    """)
    assert izid[0] == 0 and izid[1] == [["mediaTmdbKljuc", ["odstrani"]]]
    assert izid[2] == "Ključ ni nastavljen." and izid[3] is False


def test_stran_vnos_med_odpiranjem_ostane():
    """Polje se izprazni takoj ob odprtju; kljuc, vnesen pred odgovorom mostu, ostane."""
    izid = _stran(r"""
    odzivi.mediaTmdbKljuc = function (a) { return { stanje: { nastavljen: false, okolje: false } }; };
    $("tmdbKljuc").value = "star vnos";
    naloziTmdb();
    var takoj = $("tmdbKljuc").value;
    $("tmdbKljuc").value = "%s";
    izpisi(function () { return [takoj, $("tmdbKljuc").value]; });
    """ % LAZEN)
    assert izid == ["", LAZEN]


def test_stran_nov_vnos_med_shranjevanjem_ostane():
    """Uspeh shranjevanja izprazni polje samo, ce je v njem se shranjeni kljuc."""
    izid = _stran(r"""
    tmdb.stanje = { nastavljen: false, okolje: false };
    odzivi.mediaTmdbKljuc = function (a) { return { ok: true, koda: "shranjen", stanje: { nastavljen: true, okolje: false } }; };
    $("tmdbKljuc").value = "%s";
    tmdbShrani();
    $("tmdbKljuc").value = "%s";
    izpisi(function () { return $("tmdbKljuc").value; });
    """ % (LAZEN, DRUGI_LAZEN))
    assert izid == DRUGI_LAZEN


def test_pogled_iz_dela_pred_spremembo_kljuca_se_ne_shrani(mc, omrezje):
    """Katalog, izracunan pred odstranitvijo kljuca in shranjen po njej, ne sme priti v predpomnilnik."""
    mc.tmdb_shrani(LAZEN)
    vnosi = {"vnosi": [{"id": "catalog:gladiator", "naslov": "Gladiator"}]}

    def katalog_med_katerim_odstranimo(*a, **k):
        mc.tmdb_odstrani()               # uporabnik odstrani kljuc, medtem ko se katalog se racuna
        return dict(vnosi)

    mc.catalog = katalog_med_katerim_odstranimo
    mc.catalog_hitro("", "film")
    with mc._predpomnilnik_lock:
        assert mc._nalozi_predpomnilnik()["katalog"] == {}


def test_osvezitev_v_ozadju_pred_spremembo_kljuca_se_ne_shrani(mc, omrezje):
    mc.tmdb_shrani(LAZEN)
    kljuc = mc.kljuc_kataloga("", "film", "", 1)
    mc._zapomni_katalog(kljuc, {"vnosi": [{"id": "star"}]}, cas=0.0)
    koncano = threading.Event()

    def katalog_med_katerim_odstranimo(*a, **k):
        mc.tmdb_odstrani()
        return {"vnosi": [{"id": "catalog:gladiator"}]}

    mc.catalog = katalog_med_katerim_odstranimo
    mc._osvezi_v_ozadju(kljuc, "", "film", "", 1, ob_osvezitvi=lambda *a: koncano.set())
    koncano.wait(2)
    for _ in range(100):                 # nit se konca v finally
        with mc._predpomnilnik_lock:
            if kljuc not in mc._osvezujem:
                break
        threading.Event().wait(0.02)
    with mc._predpomnilnik_lock:
        assert mc._nalozi_predpomnilnik()["katalog"] == {}


def test_stran_odstrani_samo_za_shranjen_kljuc():
    izid = _stran(r"""
    var r = [];
    tmdbNarisi({ nastavljen: true, okolje: true, shranjen: false }); r.push($("tmdbOdstrani").disabled);
    tmdbNarisi({ nastavljen: true, okolje: true, shranjen: true }); r.push($("tmdbOdstrani").disabled);
    tmdbNarisi({ nastavljen: true, okolje: false, shranjen: true }); r.push($("tmdbOdstrani").disabled);
    izpisi(function () { return r; });
    """)
    assert izid == [True, False, False]


def test_node_z_absolutno_potjo():
    # Suricode main 0c78b77b: node po golem imenu je odvisen od PATH ob zagonu (zamenjan program).
    src = Path(__file__).read_text(encoding="utf-8")
    assert '["' + 'node", ' not in src
