"""Najdbe pregleda CodeRabbit, kos 04 (20. 12. 2026): assets/os/os.js in QML Datoteke, DodajSpletno, MeniVnos, IzbiraNaprave.

Vedenje pravih funkcij os.js tece v node (tests/test_cr_kos04.js, lazni DOM in most). QML in oznake aria-label so
preizkusi izvorne kode (Qt preizkusi tu ne tecejo). KOS04_KOREN = koren drugega drevesa (dokaz, da brez popravkov padejo)."""
import functools
import json
import os
import pathlib
import re
import shutil
import subprocess

import pytest

TU = pathlib.Path(__file__).resolve().parents[1]
KOREN = pathlib.Path(os.environ.get("KOS04_KOREN") or TU)

potrebuje_node = pytest.mark.skipif(shutil.which("node") is None, reason="node ni namescen")


def _beri(ime):
    return (KOREN / "assets" / "os" / ime).read_text(encoding="utf-8")


@functools.lru_cache(maxsize=1)
def _izidi():
    r = subprocess.run(["node", "tests/test_cr_kos04.js"], cwd=TU, text=True, capture_output=True, timeout=60,
                       check=False, env=dict(os.environ, KOS04_KOREN=str(KOREN)))
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-3000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


@potrebuje_node
def test_gumbi_predvajaj_na_se_po_odkritju_osvezijo_vsi():
    assert _izidi()["gumbiTv"] == {"osvezeni": 12, "zahtev": 1, "cakajoPoKoncu": 0}


@potrebuje_node
def test_odgovor_posiljanja_ne_pocisti_osnutka_drugega_pogovora():
    i = _izidi()
    assert i["posiljanjeDrug"] == {"besedilo": "osnutek za Bora", "priloge": 1, "odprti": [], "seznam": 1}, i["posiljanjeDrug"]
    # Drug pogovor brez novega osnutka: poslano besedilo ne ostane v vnosu (sicer bi ga uporabnik poslal se osebi B).
    assert i["posiljanjeDrugBrezOsnutka"] == {"besedilo": "", "priloge": 1, "odprti": [], "seznam": 1}, i["posiljanjeDrugBrezOsnutka"]
    # Isti pogovor s svezim predmetom (osvezitev seznama med posiljanjem): vnos se pocisti in pogovor odpre kot prej.
    assert i["posiljanjeIsti"] == {"besedilo": "", "priloge": 0, "odprti": ["a"], "seznam": 1}, i["posiljanjeIsti"]


@potrebuje_node
def test_zapoznel_odgovor_iskanja_datotek_ni_zadetek_novega_iskanja():
    assert _izidi()["iskanjeDatotek"] == {"poZapoznelemA": [], "poB": ["abc.txt"], "niz": "abc"}


@potrebuje_node
def test_ustavi_razveljavi_cakajoce_nadaljevanje_seznama():
    i = _izidi()
    assert i["nadaljevanjePoUstavi"] == 0, i["nadaljevanjePoUstavi"]
    assert i["nadaljevanjeBrezUstavi"] == 1, i["nadaljevanjeBrezUstavi"]      # ista vrsta: nadaljevanje ostane


@potrebuje_node
def test_zapoznel_odgovor_odpiranja_zapiska_ne_prepise_novejsega():
    assert _izidi()["zapiski"] == {"aktivni": "C", "polje": "besedilo C"}


@potrebuje_node
def test_omemba_datoteke_ohrani_pot_z_odstotkom():
    i = _izidi()["omemba"]
    assert i["odprto"] == [i["pricakovano"], "/tmp/stara omemba.txt"], i


@potrebuje_node
def test_vsak_plakat_dobi_svojo_sliko():
    i = _izidi()["plakati"]
    assert i == {"hkrati": 4, "slike": ["file:///p/%d" % n for n in range(5)], "teko": 0}, i


def test_gumbi_samo_z_ikono_imajo_aria_label():
    # Preizkus izvorne kode: gumbi nastanejo v velikih funkcijah izrisa. Oznaka je isti kljuc kot namig (title).
    js = _beri("os.js")
    for gumb, kljuc, koliko in (("odstrani", "odstrani", 3), ("u", "utisaj", 2), ("refresh", "katOsvezi", 1), ("remove", "odstrani", 1)):
        vzorec = '%s.title = t("%s"); %s.setAttribute("aria-label", t("%s"));' % (gumb, kljuc, gumb, kljuc)
        assert js.count(vzorec) == koliko, vzorec
        assert js.count('%s.title = t("%s");' % (gumb, kljuc)) - js.count(vzorec) == (1 if gumb == "odstrani" else 0), gumb
    # Potrditev »Odstrani z vseh naprav?« je vidno besedilo gumba: oznaka mu sledi in se z misko vrne.
    assert 'remove.textContent = t("virOdstraniPovsod"); remove.setAttribute("aria-label", t("virOdstraniPovsod"));' in js
    assert 'remove.innerHTML = svg("x"); remove.setAttribute("aria-label", t("odstrani"));' in js
    slovar = (TU / "assets" / "os" / "besedila.js").read_text(encoding="utf-8")
    for kljuc in ("odstrani", "utisaj", "katOsvezi", "virOdstraniPovsod"):
        assert len(re.findall(r'(?<![A-Za-z_])"?%s"?\s*:' % kljuc, slovar)) >= 6, kljuc


def _telo(qml, glava):
    return qml.split(glava, 1)[1].split("\n    }\n", 1)[0]


def test_qml_nalozi_vec_po_neuspelem_odgovoru_vrne_odmik():
    # Preizkus izvorne kode (QML).
    telo = _telo(_beri("qml/Datoteke.qml"), "    function naloziVec() {")
    assert "if (st !== zahteva) return\n" in telo
    assert "if (!r || !r.ok) { naslednjiDel = odmik; return }" in telo
    assert telo.index("if (st !== zahteva) return\n") < telo.index("naslednjiDel = odmik; return }") < telo.index("if (!r.shared) return")
    assert "function () { if (st === zahteva) naslednjiDel = odmik })" in telo      # zavrnjen klic kot prej


def test_qml_dodaj_spletno_odgovor_prejsnjega_odprtja():
    # Preizkus izvorne kode (QML).
    qml = _beri("qml/DodajSpletno.qml")
    assert "property int odprtje: 0" in qml
    assert "odprtje++" in _telo(qml, "    function odpri() {")
    telo = _telo(qml, "    function potrdi() {")
    assert "var st = odprtje" in telo
    # Zastarel odgovor: obrazca ne spreminja, uspesen dodatek pa se vedno javi.
    assert "if (st !== odprtje) { if (r && r.ok) okno.dodano(r); return }\n            dela = false" in telo
    assert "function () { if (st !== odprtje) return; dela = false;" in telo


def test_qml_vnos_menija_pusti_prostor_puscici_podmenija():
    # Preizkus izvorne kode (QML).
    assert "rightPadding: vnos.checkable || !!vnos.subMenu ? koren.px(22) : 0" in _beri("qml/MeniVnos.qml")


def test_qml_izbira_naprave_ime_kot_golo_besedilo():
    # Preizkus izvorne kode (QML): ime naprave pride od zunaj in ni oblikovanje.
    qml = _beri("qml/IzbiraNaprave.qml")
    assert "Text { text: izbira.displayText; textFormat: Text.PlainText;" in qml
    assert "contentItem: Text { text: modelData.ime; textFormat: Text.PlainText;" in qml
    assert len(re.findall(r"\bText \{ text: (?!\"▾\")", qml)) == qml.count("textFormat: Text.PlainText")
