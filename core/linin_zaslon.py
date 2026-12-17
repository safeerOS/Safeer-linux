"""Linin zaslon za Safeer Link (lastnik 17. 12. 2026: gledalec spremlja, kako Lina dela, uporabnik pa dela na monitorju).

Lina vodi svoj zaslon X (Xvfb ali Xephyr, :47-:99) in v mapo podatkov zapise linin-zaslon.okolje
({"DISPLAY", "pid", "zagon"[, "dbus"]}) in piskotek linin-zaslon.auth. Zapisu zaupamo samo z istimi preverbami kot jedro
Line (scripts/lina-kernel.py okolje_zaslona): navadni datoteki uporabnika (brez povezav), stevilka v obmocju Line,
uporabnikova vticnica X, ziv pid Line z enakim casom zagona (polje 22 /proc/<pid>/stat - pid se po sesutju lahko
ponovno dodeli). Mapa podatkov: kazalec Line ($XDG_RUNTIME_DIR/lina/linin-zaslon.pot), LINA_DATA, privzeta.
Brez odvisnosti; nic ne zaganja.
"""

from __future__ import annotations

import json
import os
import re
import stat
from typing import Dict, List, Optional

X11_MAPA = "/tmp/.X11-unix"
PROC = "/proc"
KAZALEC = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid(), "lina", "linin-zaslon.pot")
_NAJVEC = 64 * 1024
_STEVILKA = re.compile(r":(4[7-9]|[5-9][0-9])")


def _moja_datoteka(pot: str) -> Optional[bytes]:
    """Vsebina navadne datoteke tega uporabnika (brez povezav, najvec 64 KiB) ali None."""
    try:
        fd = os.open(pot, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except (OSError, ValueError):       # ValueError: NUL v poti
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_size > _NAJVEC:
            return None
        return os.read(fd, _NAJVEC)
    except OSError:
        return None
    finally:
        os.close(fd)


def _moja_vticnica(pot: str) -> bool:
    try:
        st = os.lstat(pot)
    except OSError:
        return False
    return stat.S_ISSOCK(st.st_mode) and st.st_uid == os.getuid()


def zagon_procesa(pid: int) -> str:
    """Cas zagona procesa (polje 22 v /proc/<pid>/stat, za imenom v oklepajih); "" ce ga ni."""
    try:
        with open(os.path.join(PROC, str(int(pid)), "stat"), encoding="utf-8", errors="replace") as f:
            vrstica = f.read()
        polja = vrstica[vrstica.rfind(")") + 2:].split(" ")
        return polja[19] if len(polja) > 19 else ""
    except (OSError, ValueError):
        return ""


def mape() -> List[str]:
    """Kandidati za mapo podatkov Line po vrsti: kazalec Line, LINA_DATA, privzeta."""
    izid = []
    vsebina = _moja_datoteka(KAZALEC)
    if vsebina is not None:
        pot = vsebina.decode("utf-8", "replace").strip()
        if os.path.isabs(pot) and "\n" not in pot and "\0" not in pot:
            izid.append(pot)
    if os.environ.get("LINA_DATA"):
        izid.append(os.environ["LINA_DATA"])
    izid.append(os.path.join(os.path.expanduser("~"), ".local", "share", "lina"))
    return [m for i, m in enumerate(izid) if m not in izid[:i]]


def _iz_mape(podatki: str) -> Dict[str, str]:
    piskotek = os.path.join(podatki, "linin-zaslon.auth")
    vsebina = _moja_datoteka(os.path.join(podatki, "linin-zaslon.okolje"))
    if vsebina is None or _moja_datoteka(piskotek) is None:
        return {}
    try:
        zapis = json.loads(vsebina)
        zaslon, pid, zagon = zapis.get("DISPLAY"), zapis.get("pid"), zapis.get("zagon")
    except (ValueError, AttributeError, RecursionError):
        return {}
    m = _STEVILKA.fullmatch(zaslon) if isinstance(zaslon, str) else None
    if not m or not _moja_vticnica(os.path.join(X11_MAPA, "X" + m.group(1))):
        return {}
    if not isinstance(pid, int) or isinstance(pid, bool) or pid < 2:
        return {}
    if not isinstance(zagon, str) or not zagon or zagon_procesa(pid) != zagon:
        return {}
    return {"DISPLAY": zaslon, "XAUTHORITY": piskotek}


def namescena() -> bool:
    """Ali ima ta uporabnik Lino (mapa podatkov obstaja): samo takrat racunalnik oglasi "screen.lina". Ali je zaslon
    ta trenutek prizgan, se preveri ob vsaki zahtevi (okolje), zato oglas ne zastara. V Flatpaku vticnice X in procesi
    Line niso vidni (testni PC 17. 12. 2026): ogled tam ne more uspeti, zato ga ne oglasimo."""
    from core import gostitelj
    return not gostitelj.v_flatpaku() and any(os.path.isdir(m) for m in mape())


def okolje() -> Dict[str, str]:
    """{"DISPLAY", "XAUTHORITY"} Lininega zaslona ali {}, ce ga Lina ta trenutek nima (ali zapis ni veljaven)."""
    for podatki in mape():
        najdeno = _iz_mape(podatki)
        if najdeno:
            return najdeno
    return {}
