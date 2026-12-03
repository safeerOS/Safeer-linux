"""Zasloni (Safeer Link Spaces) so stalen del pravega (QML) namizja: cip ob »Safeer Link«, brez bližnjice."""
import json
import re
import subprocess
from pathlib import Path

import pytest

KOREN = Path(__file__).resolve().parent.parent
QML = KOREN / "assets" / "os" / "qml"
KLJUCI = ("zasloniGumb", "zasloniNaslov", "zasloniPrazno", "zasloniBrezPovezave", "zasloniNiUspelo", "zasloniNamizje", "zasloniPodaljsaj", "zasloniPodaljsajIzklop", "zasloniPodaljsajNiUspelo", "zasloniPodaljsajNa", "zasloniPodvoji", "zasloniSamoPrvi", "zasloniRazpNiUspela", "zasloniFizicni")


def test_cip_zasloni_je_viden_v_vrstici_cipov():
    namizje = (QML / "Namizje.qml").read_text(encoding="utf-8")
    assert 'objectName: "gumbZasloni"' in namizje
    assert "zasloniPlosca.preklopi()" in namizje
    assert "Zasloni {" in namizje
    # cip ne sme biti odvisen od bližnjice: pogoj vidnosti je samo platforma
    blok = namizje.split('objectName: "gumbZasloni"', 1)[1][:200]
    assert 'visible: koren.platforma === "linux"' in blok


def test_plosca_uporablja_obstojece_metode_mostu():
    plosca = (QML / "Zasloni.qml").read_text(encoding="utf-8")
    klici = set(re.findall(r'koren\.klic\("(\w+)"', plosca))
    assert klici == {"prostori", "prostorOdpri", "navideznZaslon", "zaslonRazporeditev", "zaslonDeli"}
    os_py = (KOREN / "safeer_os.py").read_text(encoding="utf-8")
    for metoda in klici:
        assert f'"{metoda}": lambda' in os_py


@pytest.mark.skipif(not (KOREN / "assets/os/besedila-namizja.js").exists(), reason="ni besedil")
def test_besedila_v_vseh_jezikih():
    js = (KOREN / "assets/os/besedila-namizja.js").read_text(encoding="utf-8")
    for jezik in ("sl", "en", "de", "es", "fr", "it"):
        zacetek = re.search(r"\n  %s: \{" % jezik, js)
        assert zacetek, jezik
        telo = js[zacetek.end():]
        konec = re.search(r"\n  \},?\n", telo)
        telo = telo[:konec.start()]
        for k in KLJUCI:
            assert re.search(r"\n\s*%s: \"[^\"]+\"," % k, "\n" + telo), (jezik, k)


def test_zasloni_tudi_v_aplikaciji_safeer_os():
    """Zasloni iz namiznega okolja (Zasloni.qml) morajo biti na voljo tudi v aplikaciji Safeer OS (index.html + os.js)."""
    html = (KOREN / "assets/os/index.html").read_text(encoding="utf-8")
    js = (KOREN / "assets/os/os.js").read_text(encoding="utf-8")
    bes = (KOREN / "assets/os/besedila.js").read_text(encoding="utf-8")
    assert 'id="gumbProstori"' in html and 'data-t="prostori"' in html
    for eid in ("prostoriFizicni", "gumbRazpPodvojeno", "gumbRazpRazsirjeno", "gumbRazpSamoPrvi", "gumbPodaljsaj"):
        assert f'id="{eid}"' in html, eid
    for metoda in ("zaslonDeli", "zaslonRazporeditev", "navideznZaslon"):
        assert f'klic("{metoda}"' in js, metoda
    for kljuc in ("zasloniFizicni", "zasloniPodvoji", "zasloniPodaljsajNa", "zasloniSamoPrvi", "zasloniPodaljsaj", "zasloniPodaljsajIzklop", "zasloniNamizje"):
        assert bes.count(f'"{kljuc}"') >= 6, kljuc
