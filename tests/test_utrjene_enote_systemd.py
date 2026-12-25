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
    ("1000:44", ["chown 1000:44 {m}/add {m}/remove_all", "chmod 0660 {m}/add {m}/remove_all"]),
    ("1000:44\n1001:44", ["chown 1000:44 {m}/add {m}/remove_all", "chmod 0660 {m}/add {m}/remove_all"]),
    ("", None),
    ("uporabnik", None),                  # imena ne razresujemo (NSS je v enoti brez omrezja)
    ("Ana:video", None),
    ("1000", None),                       # brez skupine
    ("-1:44", None),
    ("1000:44 -R", None),
    ("1000:44;id", None),
    ("$(id):44", None),
])
def test_evdi_samo_stevilski_lastnik(vrstica, pricakovano, tmp_path):
    """V chown gre samo UID:GID v stevilkah; vse drugo enota glasno zavrne (izhod 1, sporocilo v dnevnik)."""
    (tmp_path / "uporabniki").write_text(vrstica + "\n", encoding="utf-8")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for prog in ("chown", "chmod"):
        (bin_ / prog).write_text(f'#!/bin/sh\necho "{prog} $*" >> "{tmp_path}/klici"\n', encoding="utf-8")
        (bin_ / prog).chmod(0o755)
    okolje = {"PATH": f"{bin_}:/usr/bin:/bin"}
    r = subprocess.run(["/bin/sh", "-c", _ukaz_evdi(tmp_path)], env=okolje, capture_output=True, text=True, timeout=10)
    klici = (tmp_path / "klici").read_text().splitlines() if (tmp_path / "klici").exists() else []
    if pricakovano is None:
        assert r.returncode != 0 and r.stderr.strip() and klici == []
    else:
        assert r.returncode == 0, r.stderr
        assert klici == [k.format(m=tmp_path) for k in pricakovano]


def test_evdi_zmoznosti_in_zapisljiv_sys():
    enota = _enota_evdi()
    nastavitve = [v.split("=", 1)[0] for v in enota.splitlines() if "=" in v and not v.startswith("#")]
    assert "CapabilityBoundingSet=CAP_CHOWN CAP_FOWNER" in enota
    # /sys mora ostati zapisljiv: ta enota pise v /sys/devices/evdi.
    assert "ProtectKernelTunables" not in nastavitve


def test_namestitev_zapise_samo_trenutnega_lastnika():
    """Ena vrstica UID:GID, ki jo namestitev prepise (ne dopise): enota bere samo prvo vrstico."""
    besedilo = (KOREN / "packaging" / "namesti_navidezni_zaslon.sh").read_text(encoding="utf-8")
    assert ">> /etc/safeer-evdi-uporabniki" not in besedilo and "sort -u" not in besedilo
    assert "> /etc/safeer-evdi-uporabniki" in besedilo


def _zazeni_namestitev(tmp_path, zapis=None, video="44", **okolje):
    """Skripta z laznimi ukazi: prva sprememba (mkdir) se samo zabelezi, install konca s 42, zato se v sistem ne zapise nic."""
    ukazi, dnevnik = tmp_path / "bin", tmp_path / "dnevnik"
    ukazi.mkdir(exist_ok=True)
    dnevnik.write_text("")
    telesa = {"id": "echo 0", "mokutil": "echo SecureBoot disabled", "getent": "echo 'video:x:%s:'" % video if video else "exit 2",
              "mkdir": 'echo mkdir >> "%s"' % dnevnik, "install": 'echo install >> "%s"; exit 42' % dnevnik}
    for ime, telo in telesa.items():
        (ukazi / ime).write_text("#!/bin/sh\n%s\n" % telo)
        (ukazi / ime).chmod(0o755)
    uporabniki = tmp_path / "uporabniki"
    uporabniki.unlink(missing_ok=True)
    if zapis is not None:
        uporabniki.write_text(zapis)
    skripta = tmp_path / "namesti.sh"
    skripta.write_text((KOREN / "packaging" / "namesti_navidezni_zaslon.sh").read_text(encoding="utf-8")
                       .replace("/etc/safeer-evdi-uporabniki", str(uporabniki)), encoding="utf-8")
    r = subprocess.run(["/bin/sh", str(skripta), "evdi.ko"], capture_output=True, text=True, timeout=20,
                       env={"PATH": "%s:/usr/bin:/bin" % ukazi, **okolje})
    return r, dnevnik.read_text().split()


def test_namestitev_brez_znanega_uporabnika_nicesar_ne_spremeni(tmp_path):
    for opis, moznosti in {"root brez sudo": {}, "sudo iz roota": {"SUDO_UID": "0"}, "ni stevilka": {"SUDO_UID": "ana"},
                           "staro ime v zapisu": {"zapis": "ana\n"}, "root v zapisu": {"zapis": "0:44\n"},
                           "nicle v sudo": {"SUDO_UID": "00"}, "nicle v zapisu": {"zapis": "00:44\n"},
                           "ni skupine video": {"SUDO_UID": "1000", "video": ""}}.items():
        r, spremembe = _zazeni_namestitev(tmp_path, **moznosti)
        assert (r.returncode, spremembe) == (3, []), (opis, r.returncode, spremembe, r.stderr)
        assert "sudo" in r.stderr or "video" in r.stderr, opis


def test_namestitev_z_znanim_uporabnikom_nadaljuje(tmp_path):
    for moznosti in ({"SUDO_UID": "1000"}, {"PKEXEC_UID": "1000"}, {"zapis": "1000:44\n"}):
        r, spremembe = _zazeni_namestitev(tmp_path, **moznosti)
        assert (r.returncode, spremembe) == (42, ["mkdir", "install"]), (moznosti, r.stderr)


def test_enota_evdi_veljavna(tmp_path):
    orodje = _orodje()
    pot = _enote(tmp_path)["safeer-evdi-pravice.service"]
    r = subprocess.run([orodje, "verify", "--man=no", str(pot)], capture_output=True, text=True, timeout=60)
    izpis = "\n".join(v for v in (r.stdout + r.stderr).splitlines() if "safeer-evdi-pravice" in v)
    assert r.returncode == 0 and not izpis, izpis
