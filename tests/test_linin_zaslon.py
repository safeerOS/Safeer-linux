"""Linin zaslon za Safeer Link (lastnik 17. 12. 2026): zapis Line se sprejme samo z istimi preverbami kot jedro Line
(scripts/lina-kernel.py okolje_zaslona): navadni datoteki uporabnika, DISPLAY :47-:99, uporabnikova vticnica X,
ziv pid Line z enakim casom zagona (polje 22 v /proc/<pid>/stat)."""
import json
import os
import socket

import pytest

from core import linin_zaslon as lz


@pytest.fixture
def okolje(tmp_path, monkeypatch):
    podatki = tmp_path / "lina"
    podatki.mkdir(mode=0o700)
    x11 = tmp_path / "x11"
    x11.mkdir()
    proc = tmp_path / "proc"
    (proc / "4242").mkdir(parents=True)
    (proc / "4242" / "stat").write_text("4242 (node (lina)) S " + " ".join(["0"] * 18) + " 987654 0 0\n")
    vt = socket.socket(socket.AF_UNIX)
    vt.bind(str(x11 / "X51"))
    monkeypatch.setattr(lz, "X11_MAPA", str(x11))
    monkeypatch.setattr(lz, "PROC", str(proc))
    monkeypatch.setattr(lz, "KAZALEC", str(tmp_path / "run" / "lina" / "linin-zaslon.pot"))
    monkeypatch.setenv("LINA_DATA", str(podatki))
    (podatki / "linin-zaslon.auth").write_bytes(b"piskotek")
    (podatki / "linin-zaslon.okolje").write_text(json.dumps({"DISPLAY": ":51", "pid": 4242, "zagon": "987654"}))
    yield podatki
    vt.close()


def test_veljaven_zapis(okolje):
    assert lz.okolje() == {"DISPLAY": ":51", "XAUTHORITY": str(okolje / "linin-zaslon.auth")}


def test_polje_zagona_iz_stat_z_oklepaji_v_imenu(okolje):
    assert lz.zagon_procesa(4242) == "987654"


@pytest.mark.parametrize("zapis", [
    {"DISPLAY": ":51", "pid": 4242, "zagon": "111"},          # pid je dobil drug proces
    {"DISPLAY": ":51", "pid": 4242, "zagon": ""},
    {"DISPLAY": ":51", "pid": 4242},
    {"DISPLAY": ":51", "pid": 999, "zagon": "987654"},        # proces ne zivi
    {"DISPLAY": ":51", "pid": True, "zagon": "987654"},
    {"DISPLAY": ":0", "pid": 4242, "zagon": "987654"},        # uporabnikov zaslon, ne Linin
    {"DISPLAY": ":46", "pid": 4242, "zagon": "987654"},
    {"DISPLAY": ":52", "pid": 4242, "zagon": "987654"},       # vticnice ni
    {"DISPLAY": ":51 ", "pid": 4242, "zagon": "987654"},
    ["DISPLAY"],
])
def test_neveljaven_zapis(okolje, zapis):
    (okolje / "linin-zaslon.okolje").write_text(json.dumps(zapis))
    assert lz.okolje() == {}


def test_brez_piskotka(okolje):
    (okolje / "linin-zaslon.auth").unlink()
    assert lz.okolje() == {}


def test_povezava_namesto_datoteke(okolje, tmp_path):
    tuja = tmp_path / "tuja"
    tuja.write_text((okolje / "linin-zaslon.okolje").read_text())
    (okolje / "linin-zaslon.okolje").unlink()
    os.symlink(tuja, okolje / "linin-zaslon.okolje")
    assert lz.okolje() == {}


def test_pokvarjen_json(okolje):
    (okolje / "linin-zaslon.okolje").write_text("{")
    assert lz.okolje() == {}


def test_kazalec_na_izbrano_mapo(okolje, tmp_path, monkeypatch):
    izbrana = tmp_path / "izbrana"
    izbrana.mkdir(mode=0o700)
    for ime in ("linin-zaslon.auth", "linin-zaslon.okolje"):
        os.rename(okolje / ime, izbrana / ime)
    monkeypatch.delenv("LINA_DATA")
    os.makedirs(os.path.dirname(lz.KAZALEC), mode=0o700)
    with open(lz.KAZALEC, "w") as f:
        f.write(str(izbrana) + "\n")
    os.chmod(lz.KAZALEC, 0o600)
    assert lz.okolje()["XAUTHORITY"] == str(izbrana / "linin-zaslon.auth")


def test_kazalec_z_relativno_potjo_ne_velja(okolje):
    os.makedirs(os.path.dirname(lz.KAZALEC), mode=0o700)
    with open(lz.KAZALEC, "w") as f:
        f.write("relativna/mapa")
    assert "relativna/mapa" not in lz.mape()


def test_brez_zapisa(tmp_path, monkeypatch):
    monkeypatch.setattr(lz, "KAZALEC", str(tmp_path / "ni"))
    monkeypatch.setenv("LINA_DATA", str(tmp_path / "prazna"))
    monkeypatch.setenv("HOME", str(tmp_path))
    assert lz.okolje() == {}


def test_namescena_po_mapi_podatkov(okolje, tmp_path, monkeypatch):
    assert lz.namescena()
    monkeypatch.setenv("LINA_DATA", str(tmp_path / "ni"))
    monkeypatch.setenv("HOME", str(tmp_path / "dom"))
    assert not lz.namescena()


def test_v_flatpaku_ni_oglasa(okolje, monkeypatch):
    """Peskovnik ne vidi vticnic X in procesov Line: ogled ne bi nikoli uspel (neodvisni pregled 17. 12. 2026)."""
    from core import gostitelj
    monkeypatch.setattr(gostitelj, "v_flatpaku", lambda: True)
    assert not lz.namescena()


def test_flatpak_vidi_vticnico_line():
    """»Povej Lini« v Flatpaku: mapa $XDG_RUNTIME_DIR/lina je v peskovniku, tudi ce se Lina zazene pozneje (create)."""
    koren = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(koren, "io.github.memelandfaner.SafeerOS.yml"), encoding="utf-8") as f:
        assert "  - --filesystem=xdg-run/lina:create\n" in f.read()


def test_zmoznost_screen_lina_v_registru_in_prijavi():
    from core import link_zmoznosti
    koren = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(koren, "core", "safeer_link.py"), encoding="utf-8") as f:
        assert '+ (["screen.lina"] if self.zaslon is not None and _lina_namescena() else [])' in f.read()
    assert "screen.lina" in link_zmoznosti.ZMOZNOSTI


def test_globoko_gnezden_json(okolje):
    (okolje / "linin-zaslon.okolje").write_text("[" * 30000)
    assert lz.okolje() == {}


def test_nul_v_kazalcu(okolje):
    os.makedirs(os.path.dirname(lz.KAZALEC), mode=0o700)
    with open(lz.KAZALEC, "w") as f:
        f.write("/tmp/a\0b")
    assert lz.okolje()["DISPLAY"] == ":51"      # kazalec zavrnjen, LINA_DATA velja


def test_pid_pod_2(okolje):
    (okolje / "linin-zaslon.okolje").write_text(json.dumps({"DISPLAY": ":51", "pid": 1, "zagon": "987654"}))
    os.makedirs(lz.PROC + "/1", exist_ok=True)
    with open(lz.PROC + "/1/stat", "w") as f:
        f.write("1 (init) S " + " ".join(["0"] * 18) + " 987654 0 0\n")
    assert lz.okolje() == {}


def _gledalec(monkeypatch):
    """Control in okno gledalca brez GTK: prave metode nad laznimi polji."""
    import threading
    import types
    from unittest import mock

    import safeer_control as sc
    monkeypatch.setattr(sc, "_IZBIRA_ZASLONA", {})
    link = mock.Mock(naprave=[{"id": "pc", "ime": "PC", "naslov": "192.0.2.7", "zmoznosti": ["desktop", "screen.lina"]}])
    control = types.SimpleNamespace(link=link, _vrata_huba_naprave=lambda _i: None, _oddaljeni_gledalec=None,
                                    _zaslon_zaklepi={}, _seje_rod={}, _zaslon_zahteva=0,
                                    _zaslon_stanje=threading.Lock(), _ustavi_oddaljeno_sejo=mock.Mock(),
                                    _odpri_oddaljeni_gledalec=mock.Mock())
    for ime in ("_nova_oddaljena_seja", "_zaklep_zaslona", "upravljaj_racunalnik"):
        setattr(control, ime, types.MethodType(getattr(sc.SafeerControl, ime), control))
    link.ukaz_pocakaj.return_value = {"ok": True, "data": {"port": 40123, "fp": "ab" * 32, "token": "zeton-zeton"}}
    okno = mock.MagicMock(id_naprave="pc")
    for ime in ("_izberi", "_preklopi_lino", "_poslji"):
        setattr(okno, ime, types.MethodType(getattr(sc.OddaljeniGledalec, ime), okno))
    return sc, control, link, okno


def _zahtevano(control, link):
    r = control._nova_oddaljena_seja("pc")
    return r, link.ukaz_pocakaj.call_args.args[2]


def test_gledalec_linux_zahteva_linin_zaslon_in_nazaj_namizje(monkeypatch):
    sc, control, link, okno = _gledalec(monkeypatch)
    r, p = _zahtevano(control, link)
    assert p["screen"] == "desktop" and r["zmoznosti"] == ["desktop", "screen.lina"]
    sc._IZBIRA_ZASLONA["pc"] = {"monitor": "DP-1"}
    okno._preklopi_lino(True)
    okno._ponovi.assert_called_once()
    _, p = _zahtevano(control, link)
    assert p["screen"] == "lina" and "monitor" not in p
    okno.gumb_lina.set_active.side_effect = okno._preklopi_lino      # kot signal "toggled"
    okno._izberi("monitor", "DP-2")
    assert okno._ponovi.call_count == 2          # ena nova seja, ne dveh
    _, p = _zahtevano(control, link)
    assert p["screen"] == "desktop" and p["monitor"] == "DP-2"


def test_gledalec_linux_na_linin_zaslon_ne_posilja_vnosa(monkeypatch):
    sc, _control, _link, okno = _gledalec(monkeypatch)
    okno._preklopi_lino(True)
    okno.vrstica.gumb_prilepi.set_sensitive.assert_called_with(False)
    okno.vrstica.preklici_lepljenje.assert_called_once()      # zaceto lepljenje ne javi »poslano«
    okno._poslji({"vrsta": "besedilo", "besedilo": "x"})
    okno.gledalec.poslji.assert_not_called()
    okno._preklopi_lino(False)
    okno.vrstica.gumb_prilepi.set_sensitive.assert_called_with(True)
    okno._poslji({"vrsta": "besedilo", "besedilo": "x"})
    okno.gledalec.poslji.assert_called_once()


def test_gledalec_linux_zavrnitev_v_jeziku_in_novo_okno_na_namizje(monkeypatch):
    sc, control, link, okno = _gledalec(monkeypatch)
    monkeypatch.setattr(sc, "_jezik_controla", lambda _c: "de")
    okno._preklopi_lino(True)
    for koda in ("ni_lininega_zaslona", "ni_ozji_krog"):
        link.ukaz_pocakaj.return_value = {"ok": False, "koda": koda, "message": "slovensko"}
        assert control._nova_oddaljena_seja("pc")["message"] == sc.sporocilo_konca("de", koda) != koda
    link.ukaz_pocakaj.return_value = {"ok": False, "koda": "x"}
    control.upravljaj_racunalnik("pc")
    assert link.ukaz_pocakaj.call_args.args[2]["screen"] == "desktop"
