"""CodeRabbit kos 16, skupina meritve: tools/webkit_backdrop_meritev.py brez pravega WebKita (nadomestni otrok in pogled)."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

KOREN = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("webkit_backdrop_meritev", KOREN / "tools" / "webkit_backdrop_meritev.py")
wb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wb)

_POPEN = subprocess.Popen


def _nadomestni_otrok(monkeypatch, koda: str) -> list:
    """Namesto otroka z WebKitom zazene kratek Python s podano kodo; vrne seznam zagnanih (za pospravljanje)."""
    zagnani: list = []

    def popen(argv, **k):
        p = _POPEN([sys.executable, "-I", "-c", koda], stdout=k.get("stdout"), text=True,
                   start_new_session=k.get("start_new_session", False))
        zagnani.append(p)
        return p
    monkeypatch.setattr(wb.subprocess, "Popen", popen)
    return zagnani


def _v_niti(f, rok: float):
    izid: dict = {}

    def tek():
        try:
            izid["v"] = f()
        except BaseException as e:  # noqa: BLE001 - napako preveri test
            izid["napaka"] = e
    n = threading.Thread(target=tek, daemon=True)
    n.start()
    n.join(rok)
    return n.is_alive(), izid


def _pospravi(zagnani):
    for p in zagnani:
        if p.poll() is None:
            p.kill()
            p.wait()


def test_obtican_otrok_brez_zacetka_ne_blokira(monkeypatch):
    monkeypatch.setattr(wb, "ROK_OTROKA", 0.5, raising=False)
    zagnani = _nadomestni_otrok(monkeypatch, "import time; time.sleep(60)")
    try:
        zivi, izid = _v_niti(lambda: wb._meri("/nic", "file:///x.html", 0.3), 8)
        assert not zivi, "branje ZACETEK brez roka blokira"
        assert "napaka" not in izid, izid.get("napaka")
        assert izid["v"][1] != 0          # neuspeh: meri() poskusi znova
        assert zagnani[0].poll() is not None
    finally:
        _pospravi(zagnani)


def test_obtican_otrok_brez_okvirjev_ne_blokira(monkeypatch):
    monkeypatch.setattr(wb, "ROK_OTROKA", 0.5, raising=False)
    zagnani = _nadomestni_otrok(monkeypatch, "import time; print('ZACETEK', flush=True); time.sleep(60)")
    try:
        zivi, izid = _v_niti(lambda: wb._meri("/nic", "file:///x.html", 0.3), 10)
        assert not zivi, "branje OKVIRJI brez roka blokira"
        assert "napaka" not in izid, izid.get("napaka")
        assert izid["v"][1] != 0
        assert zagnani[0].poll() is not None
    finally:
        _pospravi(zagnani)


def test_obtican_vnuk_z_odprto_cevjo_ne_blokira(monkeypatch):
    """Potomec otroka (spletni proces) podeduje cev stdout: straza mora ubiti celo skupino, sicer branje ne dobi EOF."""
    monkeypatch.setattr(wb, "ROK_OTROKA", 0.5, raising=False)
    zagnani = _nadomestni_otrok(monkeypatch, "import subprocess, sys, time; "
                                "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
                                "print('ZACETEK', flush=True); time.sleep(60)")
    try:
        zivi, izid = _v_niti(lambda: wb._meri("/nic", "file:///x.html", 0.3), 8)
        assert not zivi, "vnuk z odprto cevjo zadrzi branje"
        assert izid["v"][1] != 0
    finally:
        for p in zagnani:
            try:
                os.killpg(p.pid, 9)
            except OSError:
                pass
        _pospravi(zagnani)


def test_ctrl_c_ustavi_otroka_v_svoji_seji(monkeypatch):
    """Otrok je v svoji seji in Ctrl+C ne dobi: prekinitev starsa ga mora ustaviti, sicer osiroti."""
    zagnani = _nadomestni_otrok(monkeypatch, "import time; print('ZACETEK', flush=True); time.sleep(60)")

    def prekinitev(_pid):
        raise KeyboardInterrupt
    monkeypatch.setattr(wb, "_otroci", prekinitev)
    try:
        try:
            wb._meri("/nic", "file:///x.html", 5)
        except KeyboardInterrupt:
            pass
        else:
            raise AssertionError("KeyboardInterrupt ni bil posredovan")
        zagnani[0].wait(timeout=5)
        assert zagnani[0].returncode == -9
    finally:
        _pospravi(zagnani)


def test_cpu_in_okvirji_iz_istega_intervala(monkeypatch):
    """Otrok izpise okvirje ob sekunde po ZACETEK in zivi se 1 s; CPU (1 s na s) se steje samo do konca okna."""
    okvirji = list(range(0, 3000, 10))
    koda = ("import time, json; print('ZACETEK', flush=True); time.sleep(3); "
            "print('OKVIRJI ' + json.dumps(%r), flush=True); time.sleep(1.2)" % okvirji)
    zagnani = _nadomestni_otrok(monkeypatch, koda)
    monkeypatch.setattr(wb, "_otroci", lambda pid: {999999999: "WebKitWebProcess"})
    monkeypatch.setattr(wb, "_rss_cpu", lambda pid: (2**20, time.monotonic()))
    try:
        izid, koda_izhoda = wb._meri("/nic", "file:///x.html", 3.0)
    finally:
        _pospravi(zagnani)
    assert koda_izhoda == 0
    assert 80 <= izid["cpu_ustaljeno_pct"] <= 125, izid
    assert izid["cpu_ms_na_okvir"] <= 12.5, izid


def test_otrok_vrti_samo_preostanek_okna(monkeypatch):
    """Nalaganje 0,4 s od 1 s: okno strani se konca hkrati z oknom CPU starsa, ne sekunde po nalaganju."""
    vrti: list = []
    monkeypatch.setattr(wb, "_pogled", lambda: (None, None))
    monkeypatch.setattr(wb, "_nalozi", lambda *a, **k: time.sleep(0.4))
    monkeypatch.setattr(wb, "_vrti", lambda Gtk, s: vrti.append(s))
    monkeypatch.setattr(wb, "_js", lambda *a, **k: "[]")
    wb.proces_meri("file:///x.html", 1.0)
    assert len(vrti) == 1 and 0.45 <= vrti[0] <= 0.62, vrti


def test_vse_z_relativno_mapo_da_pravi_file_url(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    urlji: list = []
    monkeypatch.setattr(wb, "meri", lambda lib, url, s: urlji.append(url) or {})
    monkeypatch.setattr(wb.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(wb, "primerjaj", lambda a, b: {})
    monkeypatch.setattr(sys, "argv", ["x", "vse", "--lib", "A=/nic", "--izhod", "izid", "--strani", "zlozene-30"])
    wb.main()
    assert urlji == [(tmp_path / "izid" / "strani" / "zlozene-30.html").as_uri()]


def test_posnetki_z_relativno_mapo_da_pravi_file_url(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    urlji: list = []

    class Konec(Exception):
        pass

    def nalozi(Gtk, pogled, url, rok=30.0):
        urlji.append(url)
        raise Konec
    monkeypatch.setitem(sys.modules, "cairo", types.ModuleType("cairo"))
    monkeypatch.setattr(wb, "_pogled", lambda: (None, None))
    monkeypatch.setattr(wb, "_nalozi", nalozi)
    try:
        wb.proces_posnetki("strani", str(tmp_path / "png"))
    except Konec:
        pass
    assert urlji == [(tmp_path / "strani" / "p1-blur0.html").as_uri()]
