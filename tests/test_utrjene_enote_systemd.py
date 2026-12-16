"""Enote systemd, ki tecejo kot root ali s posebnimi zmoznostmi, so utrjene (systemd-analyze security).

Ocena pove samo, kaj enota sme; ali navidezni zaslon in zajem po utrditvi se delujeta, preveri sele zagon na napravi.
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

KOREN = Path(__file__).resolve().parents[1]
#: Najvecja dovoljena izpostavljenost (0 = zaprto, 10 = nic omejitev). evdi tece kot root in pise v /sys.
MEJE = {"safeer-kms.service": 2.0, "safeer-evdi-pravice.service": 3.5}


def _enota_evdi() -> str:
    besedilo = (KOREN / "packaging" / "namesti_navidezni_zaslon.sh").read_text(encoding="utf-8")
    m = re.search(r"<<'UNIT'\n(.*?)\nUNIT\n", besedilo, re.S)
    assert m, "enota evdi ni vec v namesti_navidezni_zaslon.sh"
    return m.group(1) + "\n"


def _enote(mapa: Path) -> dict:
    (mapa / "safeer-evdi-pravice.service").write_text(_enota_evdi(), encoding="utf-8")
    shutil.copy(KOREN / "packaging" / "systemd" / "safeer-kms.service", mapa)
    shutil.copy(KOREN / "packaging" / "systemd" / "safeer-kms.socket", mapa)
    return {ime: mapa / ime for ime in MEJE}


def _orodje() -> str:
    pot = shutil.which("systemd-analyze")
    if not pot:
        pytest.skip("ni systemd-analyze")
    izpis = subprocess.run([pot, "--version"], capture_output=True, text=True).stdout
    m = re.search(r"systemd (\d+)", izpis)
    if not m or int(m.group(1)) < 250:
        pytest.skip("systemd-analyze security --offline rabi systemd >= 250")
    return pot


@pytest.mark.parametrize("ime", sorted(MEJE))
def test_izpostavljenost_pod_mejo(ime, tmp_path):
    orodje = _orodje()
    pot = _enote(tmp_path)[ime]
    r = subprocess.run([orodje, "security", "--offline=true", "--no-pager", str(pot)],
                       capture_output=True, text=True, timeout=60)
    m = re.search(r"Overall exposure level for \S+: ([0-9.]+)", r.stdout)
    assert m, r.stdout[-500:] + r.stderr[-500:]
    assert float(m.group(1)) <= MEJE[ime], f"{ime}: {m.group(1)}"


def _ukaz_evdi(mapa: Path) -> str:
    """Skripta iz ExecStart, kot jo dobi sh (systemd odstrani \\"), s potmi v zacasni mapi."""
    ukaz = next(v for v in _enota_evdi().splitlines() if v.startswith("ExecStart="))
    m = re.fullmatch(r"ExecStart=/bin/sh -c '(.*)'", ukaz)
    assert m, ukaz
    skripta = m.group(1).replace('\\"', '"')
    return (skripta.replace("/etc/safeer-evdi-uporabniki", str(mapa / "uporabniki"))
            .replace("/sys/devices/evdi/", str(mapa) + "/"))


@pytest.mark.parametrize("vrstica,pricakovano", [
    ("uporabnik", ["chown uporabnik:video", "chmod 0660"]),
    ("ime.z_pomislajem-1", ["chown ime.z_pomislajem-1:video", "chmod 0660"]),
    ("", []),
    ("-R root", []),                      # zastavica v chown
    ("a b", []),                          # vec argumentov
    ("x;touch /tmp/safeer-vdor", []),     # ukaz
    ("$(id)", []),
])
def test_evdi_ime_uporabnika_preverjeno(vrstica, pricakovano, tmp_path):
    """Ime iz /etc/safeer-evdi-uporabniki gre v chown samo kot preverjeno ime (zagon ukaza enote z lazmi chown/chmod)."""
    (tmp_path / "uporabniki").write_text(vrstica + "\n", encoding="utf-8")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for prog in ("chown", "chmod"):
        (bin_ / prog).write_text(f'#!/bin/sh\necho "{prog} $1" >> "{tmp_path}/klici"\n', encoding="utf-8")
        (bin_ / prog).chmod(0o755)
    okolje = {"PATH": f"{bin_}:/usr/bin:/bin"}
    r = subprocess.run(["/bin/sh", "-c", _ukaz_evdi(tmp_path)], env=okolje, capture_output=True, text=True, timeout=10)
    assert r.returncode == 0, r.stderr
    klici = (tmp_path / "klici").read_text().splitlines() if (tmp_path / "klici").exists() else []
    assert klici == pricakovano


def test_evdi_zmoznosti_in_zapisljiv_sys():
    enota = _enota_evdi()
    assert "CapabilityBoundingSet=CAP_CHOWN CAP_FOWNER" in enota
    # /sys mora ostati zapisljiv: ta enota pise v /sys/devices/evdi.
    assert "ProtectKernelTunables=yes" not in enota
