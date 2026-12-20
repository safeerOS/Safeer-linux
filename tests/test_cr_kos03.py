"""Najdbe pregleda CodeRabbit, kos 03 (20. 12. 2026): delovna.js, izhod.js, kavc.js, delovna.css, katalog.css.

Vedenje pravih funkcij tece v node (tests/test_cr_kos03.js, lazni DOM in most); tu so trditve po najdbah in preizkusi
vrstnega reda pravil CSS. KOS03_KOREN = koren drugega drevesa (za dokaz, da preizkusi brez popravkov padejo)."""
import functools
import json
import os
import pathlib
import re
import shutil
import subprocess

import pytest

TU = pathlib.Path(__file__).resolve().parents[1]
KOREN = pathlib.Path(os.environ.get("KOS03_KOREN") or TU)

potrebuje_node = pytest.mark.skipif(shutil.which("node") is None, reason="node ni namescen")


def _beri(ime):
    return (KOREN / "assets" / "os" / ime).read_text(encoding="utf-8")


@functools.lru_cache(maxsize=1)
def _izidi():
    r = subprocess.run(["node", "tests/test_cr_kos03.js"], cwd=TU, text=True, capture_output=True, timeout=60,
                       check=False, env=dict(os.environ, KOS03_KOREN=str(KOREN)))
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-3000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


@potrebuje_node
def test_okno_novo_odgovor_preklicane_potrditve_ne_gre_v_drugo_okno():
    i = _izidi()
    uspeh = i["oknoDrugoUspeh"]
    assert uspeh["oknoOdprto"] and uspeh["nastavitveDrugega"], uspeh       # drugo okno ostane odprto s svojim vnosom
    assert uspeh["gumbOnemogocen"], uspeh                                  # gumb drugega okna ni njegov
    assert uspeh["razveljavitev"] == 1 and uspeh["navigacija"] == [], uspeh  # dejanje zapisano, brez skoka v mapo
    assert not i["oknoDrugoNapaka"]["napakaVidna"], i["oknoDrugoNapaka"]
    # Novo odprtje gumb samo omogoci (prej ga je omogocil sele odgovor prejsnje potrditve) - preizkus izvorne kode.
    assert '$("novoPotrdi").disabled = false;' in _beri("delovna.js").split("  function odpriOknoNovo(o) {", 1)[1].split("\n  }\n", 1)[0]
    lastnik = i["oknoLastnik"]                                             # obicajna pot ostane: zapre in pokaze mapo
    assert not lastnik["oknoOdprto"] and lastnik["navigacija"] == ["/d"] and lastnik["razveljavitev"] == 1, lastnik


@potrebuje_node
def test_iskanje_namizja_zaprtje_razveljavi_cakajoce():
    i = _izidi()["iskanje"]
    assert i == {"odgovorVelja": False, "ziviCasovniki": 0, "poEnter": False, "enterCakaVPrazno": False, "skrito": True}, i


@potrebuje_node
def test_klik_na_odstranjeno_vrstico_ne_preklice_novega_iskanja():
    # Varovalo ob popravku skrijZadetke: zastarela vrstica Line sprozi novo iskanje, ki odstrani kliknjeno vrstico.
    i = _izidi()["klikZunaj"]
    assert i == {"odstranjenaVrstica": False, "namizje": True, "odstranjenDrugElement": True, "vLupi": False}, i
    assert "if (klikZunajLupe(e.target)) skrijZadetke();" in _beri("delovna.js")


@potrebuje_node
def test_iskanje_medijev_pocisti_razveljavi_cakajoce():
    assert _izidi()["iskanjeMedijev"] == {"odlozenoZivo": 0, "risanjPoZaprtju": 0}


@potrebuje_node
def test_programi_postaje_samo_za_zadnjo_izbiro():
    assert _izidi()["tokovi"] == {"poPoznemA": None, "poB": "B", "poLokalni": None}


@potrebuje_node
def test_razveljavi_zavrnjen_klic_ne_izgubi_zapisa():
    i = _izidi()["razveljavi"]
    # Po zavrnjenem klicu je zapis spet zadnji (Ctrl+Z ga ponovi); po drugem neuspehu ne zapre poti do starejsih.
    assert i == {"zapisOstane": True, "drugiPoskusIsti": True, "poDrugemSeZatakne": False, "starejsiOstane": True}, i


@potrebuje_node
def test_predogled_ne_odpre_vnosa_iz_smeti():
    assert _izidi()["predogled"] == {"smeti": 0, "navadna": 1}


@potrebuje_node
@pytest.mark.parametrize("okno", ["shraniNaNapravo", "pretvoriVideo", "pretvoriMapo", "pretvoriDatoteko"])
def test_okno_po_zaprtju_ne_poizveduje_vec(okno):
    assert _izidi()["okno_" + okno] == 0, _izidi()["okno_" + okno]


def test_github_prenos_po_zaprtju_ne_poizveduje_vec():
    # Preizkus izvorne kode: okno ponudnikov programov je ena velika funkcija, ki je v node ni mogoce izolirati.
    js = _beri("delovna.js")
    telo = js.split("  function ponudnikiProgramov() {", 1)[1].split("\n  }\n", 1)[0]
    assert "function zapri() { zaprto = true; clearTimeout(casovnik);" in telo
    assert "if (!zaprto) casovnik = setTimeout(spremljaj, 500);" in telo
    assert not re.search(r"^\s*casovnik = setTimeout\(", telo, flags=re.M)


@potrebuje_node
def test_predvajaj_na_z_namizja_poslje_video_s_sliko():
    i = _izidi()
    assert i["videoFilm"] == {"metoda": "predvajajNaNapravo", "obvestilo": "predvajaNa"}, i["videoFilm"]
    assert i["videoGlasba"]["metoda"] == "zvokNaNapravo", i["videoGlasba"]       # glasba ostane pri zvoku
    # Obvestilo o videu uporabi kljuc, ki ga slovar namizja ima v vseh jezikih.
    slovar = (KOREN / "assets" / "os" / "besedila-namizja.js").read_text(encoding="utf-8")
    assert len(re.findall(r"(?m)^\s*predvajaNa:", slovar)) == 6


@potrebuje_node
def test_izhod_oznako_povezujem_pocisti_samo_zadnja_zahteva():
    i = _izidi()["izhod"]
    assert i == {"poUspehuA": "b", "poUspehuB": "", "poNeuspehuNaprave": "b", "poNapakiA": "b"}, i


@potrebuje_node
def test_plosek_na_drsniku_spremeni_vrednost():
    i = _izidi()["plosek"]
    assert i["desnoNaDrsniku"] == {"vrednost": "6", "premiki": [], "dogodki": ["input", "change"]}, i
    assert i["levoNaDrsniku"] == {"vrednost": "4", "premiki": [], "dogodki": ["input", "change"]}, i
    assert i["gorNaDrsniku"] == {"vrednost": "5", "premiki": ["gor"], "dogodki": []}, i      # gor/dol zapustita drsnik
    assert i["desnoNaGumbu"]["premiki"] == ["desno"], i


def test_samo_programi_imajo_stolpec_s_sirino():
    css = _beri("delovna.css")
    stolpci = re.search(r"\.postavitev\.samo-b \{ grid-template-columns: ([^;]+); \}", css).group(1).strip()
    # stolpecA in locnica sta display: none (pravilo spodaj), zato stolpecB zasede PRVI stolpec mreze.
    assert ".postavitev.samo-b #stolpecA," in css and ".postavitev.samo-b #deliStolpca { display: none; }" in css
    assert not re.search(r"grid-column", css.split("/* ---- Postavitev", 1)[1].split("\n\n", 1)[0])
    assert stolpci.split()[0] != "0", stolpci


def test_katalog_ozko_okno_za_osnovnimi_pravili():
    css = _beri("katalog.css")
    ozko = css.index("@media (max-width: 900px) {\n  .kat-dodaj-vir { grid-template-columns: 1fr; }")
    for osnovno in (".kat-dodaj-vir { display:grid;", ".kat-epizoda>img { width:170px;", ".kat-epizoda { display:grid;",
                    ".kat-podrobnosti-junak { display:grid;", ".kat-podrobnosti-junak>img { width:150px;"):
        assert css.index(osnovno) < ozko, osnovno
    # Poznejsi pravili za stolpce epizode (stiri stolpci, ozko tri) ostaneta za blokom: postavitev epizod se ne spremeni.
    assert ozko < css.index(".kat-epizoda { grid-template-columns: 170px minmax(0, 1fr) auto auto; }")
    assert css.count("@media (max-width: 900px) {\n  .kat-dodaj-vir") == 1
