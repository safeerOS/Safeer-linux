"""Najdbe pregleda CodeRabbit, kos 12 (20. 12. 2026): izid seznanitve po preklicu in prvi odgovor cakajocega ukaza
(safeer_link), okrnjen prenos seznama (seznami_sink), meja stetja v sami mapi (sistem_podatki), menjava vrat
sistemskega posrednika (sistemski_posrednik), okno DRM, vstavljeno po skritju zavihka (safeer_drm), in skupna meja
besedila PPTX/XLSX (predogled_datotek).

Brez omrezja, oken in podprocesov: gsettings, Xlib in Hub so lazni predmeti, datoteke so v tmp_path."""
import json
import threading
import types
import zipfile

import pytest

from core import predogled_datotek, seznami_sink, sistem_podatki
from core import sistemski_posrednik as sp


@pytest.fixture(autouse=True)
def _zacasni_dom(tmp_path, monkeypatch):
    # Noben preizkus ne sme brati ali pisati uporabnikovih map.
    for ime in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR"):
        mapa = tmp_path / ("okolje-" + ime.lower())
        mapa.mkdir()
        monkeypatch.setenv(ime, str(mapa))


# ---------------------------------------------------------------- seznanitev po preklicu (safeer_link)

class _Most:
    """Del SafeerLink za seznanitev s kodo (vzorec tests/test_pregled_link_ostanki.py), brez okna in omrezja."""

    def __init__(self):
        from core import safeer_link
        self.odzivi, self.povezav = [], 0
        self._seznanjanje = False
        self._prijava = None
        self.ob_seznanitvi = None
        self._zaupaj_ob_prijavi = False
        self.nastavitve = types.SimpleNamespace(podatki={}, shrani=lambda: True)
        for ime in ("_seznani", "_potrdi_kodo", "_prekini_seznanitev"):
            setattr(self, ime, types.MethodType(getattr(safeer_link.SafeerLink, ime), self))

    def _hub(self):
        return "wss://127.0.0.1:1/cast/ws"

    def _id(self):
        return "n-preizkus"

    def _ime(self):
        return "Preizkus"

    def _odziv(self, vrsta, podatki):
        self.odzivi.append((vrsta, podatki))

    def _zapomni_seznanitev(self):
        pass

    def _povezi(self):
        self.povezav += 1


@pytest.fixture
def most(monkeypatch):
    from core import safeer_link
    monkeypatch.setattr(safeer_link.link_seja, "po_prijavi", lambda *a, **k: None)
    return _Most()


PRIJAVA = {"pair_id": "p1", "odtis": "ab" * 32, "hub_id": "hub"}


def test_potrjena_koda_po_preklicu_ne_shrani_zetona_in_ne_poveze(most, monkeypatch):
    from core import link_hub

    def potrdi(naslov, prijava, id_naprave, koda):
        most._prekini_seznanitev()          # uporabnik preklice, medtem ko Hub se preverja kodo
        return "saf_zeton", ""
    monkeypatch.setattr(link_hub, "potrdi_kodo", potrdi)
    most._prijava = dict(PRIJAVA)
    most._potrdi_kodo("123456")
    assert "control_token" not in most.nastavitve.podatki
    assert (most.povezav, most.odzivi) == (0, [])


def test_potrjena_koda_brez_preklica_seznani_kot_prej(most, monkeypatch):
    from core import link_hub
    monkeypatch.setattr(link_hub, "potrdi_kodo", lambda *a: ("saf_zeton", ""))
    most._prijava = dict(PRIJAVA)
    most._potrdi_kodo("123456")
    assert most.nastavitve.podatki["control_token"] == "saf_zeton"
    assert most.nastavitve.podatki["hub_fp"] == "ab" * 32
    assert (most.povezav, most.odzivi) == (1, [("seznanitev", True)])


def test_zacetek_seznanitve_po_preklicu_ne_obnovi_prijave(most, monkeypatch):
    from core import link_hub

    def zacni(naslov, id_naprave, ime):
        most._prekini_seznanitev()          # preklic, medtem ko Hub odpira prijavo
        return dict(PRIJAVA)
    monkeypatch.setattr(link_hub, "zacni_seznanitev", zacni)
    most._seznani()
    assert not most._prijava, "preklicana prijava ne sme spet cakati na kodo"
    assert most.odzivi == []
    assert most._seznanjanje is False


def test_zacetek_seznanitve_brez_preklica_caka_na_kodo(most, monkeypatch):
    from core import link_hub
    monkeypatch.setattr(link_hub, "zacni_seznanitev", lambda *a: dict(PRIJAVA))
    most._seznani()
    assert most._prijava == PRIJAVA
    assert most.odzivi == [("nacin", {"nacin": "koda_na_gostitelju", "koda": ""})]


# ---------------------------------------------------------------- cakajoci ukaz: velja prvi odgovor (safeer_link)

def _link_s_cakajocim():
    from core import safeer_link
    link = safeer_link.SafeerLink.__new__(safeer_link.SafeerLink)
    vnos = [threading.Event(), None]
    link._cakajoci = {"cakaj-a": vnos, "cakaj-b": vnos}      # dva poskusa istega ukaza (ukaz_pocakaj)
    return link, vnos


def test_poznejsa_zavrnitev_drugega_poskusa_ne_prepise_uspeha():
    link, vnos = _link_s_cakajocim()
    link._ukaz_odziv({"type": "control.result", "ref_id": "cakaj-b", "payload": {"ok": True, "data": {"n": 1}}})
    link._ukaz_odziv({"type": "control.ack", "status": "rejected", "ref_id": "cakaj-a", "error_code": "ni_poti"})
    link._ukaz_odziv({"type": "control.result", "ref_id": "cakaj-a", "payload": {"ok": False, "code": "pozno"}})
    assert vnos[0].is_set()
    assert (vnos[1]["ok"], vnos[1]["data"], vnos[1]["koda"]) == (True, {"n": 1}, "")


def test_sprejeto_potrdilo_ni_koncni_odgovor():
    link, vnos = _link_s_cakajocim()
    link._ukaz_odziv({"type": "control.ack", "status": "accepted", "ref_id": "cakaj-a"})
    assert not vnos[0].is_set() and vnos[1] is None
    link._ukaz_odziv({"type": "control.result", "ref_id": "cakaj-a", "payload": {"ok": True}})
    assert vnos[0].is_set() and vnos[1]["ok"] is True


# ---------------------------------------------------------------- prazna stran pred koncem seznama (seznami_sink)

def _skladbe(n):
    return [{"naslov": "S%d" % i, "izvajalec": "", "youtube": "", "slika": "", "sekund": 0} for i in range(n)]


def _naprava(strani):
    """vprasaj za prevzemi_od: kazalo napove 150 skladb seznama »Dolg«, strani so podane po odmiku."""
    def vprasaj(p):
        if not p:
            return {"lists": [{"ime": "Dolg", "vir": "", "cas": 9, "stevilo": 150}], "deleted": {}}
        return {"ime": "Dolg", "skladbe": strani.get(p["od"], [])}
    return vprasaj


def test_prazna_stran_pred_napovedanim_koncem_ne_zamenja_seznama():
    moji = [{"ime": "Dolg", "vir": "", "cas": 5, "skladbe": _skladbe(150)}]
    novi, _izbrisani, spremenjeno = seznami_sink.prevzemi_od(_naprava({0: _skladbe(100)}), moji, {}, 1000)
    assert spremenjeno is False
    assert [(x["cas"], len(x["skladbe"])) for x in novi] == [(5, 150)], "okrnjen prenos ne sme zamenjati celega seznama"


def test_cel_prenos_po_straneh_se_namesti():
    vse = _skladbe(150)
    moji = [{"ime": "Dolg", "vir": "", "cas": 5, "skladbe": _skladbe(3)}]
    novi, _izbrisani, spremenjeno = seznami_sink.prevzemi_od(_naprava({0: vse[:100], 100: vse[100:]}), moji, {}, 1000)
    assert spremenjeno is True
    assert [(x["cas"], len(x["skladbe"])) for x in novi] == [(9, 150)]


# ---------------------------------------------------------------- meja stetja v sami mapi (sistem_podatki)

def test_meja_vnosov_velja_tudi_za_datoteke_neposredno_v_mapi(tmp_path):
    for i in range(600):
        (tmp_path / ("d%d" % i)).write_bytes(b"")
    r = sistem_podatki.velikosti_map(str(tmp_path), najvec=100)
    assert r["ok"] is True and r["popolno"] is False and r["preklicano"] is False
    assert sistem_podatki.velikosti_map(str(tmp_path))["popolno"] is True       # privzeta meja: kot prej


def test_rok_velja_tudi_za_datoteke_neposredno_v_mapi(tmp_path):
    for i in range(600):
        (tmp_path / ("d%d" % i)).write_bytes(b"")
    casi = iter([0.0] + [100.0] * 10)           # zacetek, nato je rok ze mimo
    r = sistem_podatki.velikosti_map(str(tmp_path), rok=6.0, ura=lambda: next(casi))
    assert r["ok"] is True and r["popolno"] is False


# ---------------------------------------------------------------- menjava vrat (sistemski_posrednik)

SLUZBENI = {
    "org.gnome.system.proxy mode": "'manual'",
    "org.gnome.system.proxy.http host": "'proxy.example'", "org.gnome.system.proxy.http port": "3128",
    "org.gnome.system.proxy.https host": "'proxy.example'", "org.gnome.system.proxy.https port": "3128",
    "org.gnome.system.proxy.socks host": "''", "org.gnome.system.proxy.socks port": "0",
}


class _LazniGsettings:
    """Slovar namesto gsettings (pravega preizkus nikoli ne poklice); `pade` = stevilo naslednjih neuspelih »set«."""

    def __init__(self, vrednosti):
        self.v, self.klici, self.pade = dict(vrednosti), [], 0

    def __call__(self, *a):
        self.klici.append(a)
        ime = a[1] + " " + a[2]
        if a[0] == "get":
            return self.v.get(ime)
        if self.pade > 0:
            self.pade -= 1
            return None
        self.v[ime] = a[3]
        return ""


def _posrednik(tmp_path):
    g = _LazniGsettings(SLUZBENI)
    s = sp.SistemskiPosrednik(str(tmp_path / "sistemski-posrednik.json"), gsettings=g,
                              okolje={"XDG_CURRENT_DESKTOP": "X-Cinnamon"})
    assert s.vklopi(8000) is True
    return s, g


def test_menjava_vrat_brez_shranjenega_zapisa_ne_spremeni_nicesar(tmp_path, monkeypatch):
    s, g = _posrednik(tmp_path)
    pred, klicev = dict(g.v), len(g.klici)
    monkeypatch.setattr(s, "_zapisi_stanje", lambda d: False)       # disk poln, mapa samo za branje ...
    assert s.vklopi(9000) is False
    assert g.v == pred and [k for k in g.klici[klicev:] if k[0] == "set"] == []
    with open(s.pot_stanja, encoding="utf-8") as f:
        assert json.load(f)["vrata"] == 8000, "zapis za povrnitev se opisuje vrata, ki so nastavljena"
    monkeypatch.undo()
    assert s.izklopi() is True and g.v == SLUZBENI


def test_napaka_sredi_menjave_vrat_vrne_tudi_stara_vrata(tmp_path):
    s, g = _posrednik(tmp_path)
    g.pade = 1                                  # prvi »set« novih vrat ne uspe: namizje ima se vrata 8000
    assert s.vklopi(9000) is False
    assert g.v == SLUZBENI, "stara vrata 8000 so nasa in gredo nazaj na uporabnikova"
    assert not (tmp_path / "sistemski-posrednik.json").exists()


def test_menjava_vrat_uspe_in_izklop_vrne_uporabnikove_vrednosti(tmp_path):
    s, g = _posrednik(tmp_path)
    assert s.vklopi(9000) is True
    assert g.v["org.gnome.system.proxy.http port"] == "9000"
    g.v["org.gnome.system.proxy.https port"] = "4444"              # uporabnik je vmes nastavil svoje
    assert s.izklopi() is True
    assert g.v == dict(SLUZBENI, **{"org.gnome.system.proxy.https port": "4444"})


# ---------------------------------------------------------------- okno DRM po skritju zavihka (safeer_drm)

class _LazniX11:
    def __init__(self):
        self.klici = []

    def vstavi(self, *a):
        self.klici.append(("vstavi",) + a)

    def pokazi(self, okno, vidno):
        self.klici.append(("pokazi", okno, vidno))

    def velikost(self, *a):
        self.klici.append(("velikost",) + a)


def _gostitelj(prikazan):
    from core import safeer_drm
    g = safeer_drm.Gostitelj.__new__(safeer_drm.Gostitelj)       # brez GTK: samo vstavitev okna
    g._x11, g._okno, g._mesto = _LazniX11(), 0, None
    g._mesto_gradnika = types.SimpleNamespace(xid_starsa=lambda: 5, pravokotnik=lambda: (1, 2, 30, 40))
    g.gradnik = types.SimpleNamespace(get_mapped=lambda: prikazan)
    return g


def test_okno_drm_vstavljeno_po_skritju_zavihka_ostane_skrito_do_prikaza():
    g = _gostitelj(prikazan=False)
    g._vstavi(77)
    assert g._x11.klici == [("vstavi", 77, 5, 1, 2, 30, 40), ("pokazi", 77, False)]
    g._vidno(True)                              # »map«: zavihek je spet izbran
    assert g._x11.klici[2:] == [("pokazi", 77, True), ("velikost", 77, 1, 2, 30, 40)]


def test_okno_drm_v_prikazanem_zavihku_se_vstavi_kot_prej():
    g = _gostitelj(prikazan=True)
    g._vstavi(77)
    assert g._x11.klici == [("vstavi", 77, 5, 1, 2, 30, 40)] and g._okno == 77


# ---------------------------------------------------------------- skupna meja besedila PPTX in XLSX (predogled_datotek)

def _zip(pot, deli):
    with zipfile.ZipFile(pot, "w", zipfile.ZIP_DEFLATED) as z:
        for ime, vsebina in deli.items():
            z.writestr(ime, vsebina)
    return str(pot)


def _prosojnica(besedilo):
    return ('<p:sld xmlns:p="urn:p" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            '<a:p><a:r><a:t>%s</a:t></a:r></a:p></p:sld>' % besedilo)


def _list(besedilo):
    return ('<worksheet xmlns="urn:x"><sheetData><row><c t="inlineStr"><is><t>%s</t></is></c></row>'
            '</sheetData></worksheet>' % besedilo)


@pytest.fixture
def prebrani(monkeypatch):
    """Majhna meja (da preizkus ne pise megabajtov) in seznam delov, ki jih je predogled res razsiril."""
    monkeypatch.setattr(predogled_datotek, "NAJVEC_BESEDILO", 1000)
    imena, pravi = [], predogled_datotek._beri_zip
    monkeypatch.setattr(predogled_datotek, "_beri_zip", lambda z, ime, *a: (imena.append(ime), pravi(z, ime, *a))[1])
    return imena


def test_pptx_z_mnogo_prosojnicami_ima_skupno_mejo_besedila(tmp_path, prebrani):
    pot = _zip(tmp_path / "bomba.pptx", {"ppt/slides/slide%d.xml" % i: _prosojnica("x" * 400) for i in range(1, 41)})
    golo = predogled_datotek.besedilo_dokumenta(pot)
    assert golo.startswith("— 1 —\nxxxx") and len(golo) <= 1000
    assert len(prebrani) <= 4, "po dosezeni meji se nadaljnje prosojnice ne razsirjajo vec"


def test_xlsx_z_mnogo_listi_ima_skupno_mejo_besedila(tmp_path, prebrani):
    pot = _zip(tmp_path / "bomba.xlsx", {"xl/worksheets/sheet%d.xml" % i: _list("y" * 400) for i in range(1, 41)})
    golo = predogled_datotek.besedilo_dokumenta(pot)
    assert golo.startswith("yyyy") and len(golo) <= 1000
    assert len(prebrani) <= 4


def test_pptx_in_xlsx_brez_besedila_imata_skupno_mejo_razsirjenih_bajtov(tmp_path, prebrani, monkeypatch):
    # Deli z veliko XML in nic besedila meje besedila ne dosezejo: steje se tudi, koliko je bilo razsirjenega.
    monkeypatch.setattr(predogled_datotek, "NAJVEC_RAZSIRJENO", 5000, raising=False)
    prazen = '<p:sld xmlns:p="urn:p">%s</p:sld>' % ("<p:x/>" * 300)
    predogled_datotek.besedilo_dokumenta(_zip(tmp_path / "b.pptx", {"ppt/slides/slide%d.xml" % i: prazen for i in range(1, 41)}))
    assert 1 <= len(prebrani) <= 4, "po dosezeni meji se nadaljnji deli ne razsirjajo vec"
    del prebrani[:]
    prazen = '<worksheet xmlns="urn:x"><sheetData>%s</sheetData></worksheet>' % ("<x/>" * 400)
    predogled_datotek.besedilo_dokumenta(_zip(tmp_path / "b.xlsx", {"xl/worksheets/sheet%d.xml" % i: prazen for i in range(1, 41)}))
    assert 1 <= len(prebrani) <= 4


def test_majhen_pptx_in_xlsx_ostaneta_cela(tmp_path):
    pptx = _zip(tmp_path / "a.pptx", {"ppt/slides/slide1.xml": _prosojnica("Prva"), "ppt/slides/slide2.xml": _prosojnica("Druga")})
    assert predogled_datotek.besedilo_dokumenta(pptx) == "— 1 —\nPrva\n\n— 2 —\nDruga"
    xlsx = _zip(tmp_path / "a.xlsx", {"xl/worksheets/sheet1.xml": _list("A"), "xl/worksheets/sheet2.xml": _list("B")})
    assert predogled_datotek.besedilo_dokumenta(xlsx) == "A\n\nB"
