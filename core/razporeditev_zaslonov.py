"""Razporeditev fizicnih zaslonov racunalnika (X11), kot »Razsiri te zaslone« v Windows 10 (Win+P).

Prvi (glavni) zaslon je primarni; drugi je lahko njegova razsiritev (desno od njega), podvojena slika ali izklopljen.
Uporabnik izbere sam. Brez posebnih pravic: samo `xrandr`.
"""
import re
import subprocess
from typing import Callable, Dict, List, Optional

NACINI = ("razsirjeno", "podvojeno", "samo_prvi")
_IZHOD = re.compile(r"^[A-Za-z0-9_.-]+$")
_GEOM = re.compile(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)")


def _zazeni(ukaz: List[str]) -> str:
    return subprocess.run(ukaz, capture_output=True, text=True, timeout=15, check=False).stdout


def izhodi(zazeni: Callable[[List[str]], str] = _zazeni) -> List[Dict]:
    """Povezani izhodi iz `xrandr --query`: ime, vklopljen, primarni, sirina, visina, x, y."""
    rezultat = []
    for vrstica in zazeni(["xrandr", "--query"]).splitlines():
        deli = vrstica.split()
        if len(deli) < 2 or deli[1] != "connected" or not _IZHOD.match(deli[0]):
            continue
        g = _GEOM.search(vrstica)
        rezultat.append({
            "ime": deli[0], "primarni": "primary" in deli[2:4],
            "vklopljen": g is not None,
            "sirina": int(g.group(1)) if g else 0, "visina": int(g.group(2)) if g else 0,
            "x": int(g.group(3)) if g else 0, "y": int(g.group(4)) if g else 0,
        })
    return rezultat


def glavni(seznam: List[Dict]) -> Optional[Dict]:
    """Prvi zaslon: tisti z oznako primarni, sicer prvi povezani (vrstni red xrandr)."""
    for i in seznam:
        if i["primarni"]:
            return i
    return seznam[0] if seznam else None


def nacin(seznam: List[Dict]) -> str:
    if len(seznam) < 2:
        return "en_zaslon"
    g = glavni(seznam)
    drugi = [i for i in seznam if i is not g]
    vklopljeni = [i for i in drugi if i["vklopljen"]]
    if not vklopljeni:
        return "samo_prvi"
    if all((i["x"], i["y"]) == (g["x"], g["y"]) for i in vklopljeni):
        return "podvojeno"
    return "razsirjeno"


def stanje(zazeni: Callable[[List[str]], str] = _zazeni) -> Dict:
    s = izhodi(zazeni)
    g = glavni(s)
    return {"ok": True, "izhodi": s, "glavni": g["ime"] if g else "", "nacin": nacin(s), "vec": len(s) >= 2}


def ukaz_za(nacin_: str, seznam: List[Dict]) -> Optional[List[str]]:
    """xrandr ukaz za izbrani nacin; None, ce ni dveh zaslonov ali nacin ni znan."""
    g = glavni(seznam)
    if nacin_ not in NACINI or g is None or len(seznam) < 2:
        return None
    u = ["xrandr", "--output", g["ime"], "--primary", "--auto"]
    levi = g["ime"]
    for i in seznam:
        if i is g:
            continue
        if nacin_ == "samo_prvi":
            u += ["--output", i["ime"], "--off"]
        elif nacin_ == "podvojeno":
            u += ["--output", i["ime"], "--auto", "--same-as", g["ime"]]
        else:
            u += ["--output", i["ime"], "--auto", "--right-of", levi]
            levi = i["ime"]
    return u


def nastavi(nacin_: str, zazeni: Callable[[List[str]], str] = _zazeni) -> Dict:
    s = izhodi(zazeni)
    u = ukaz_za(nacin_, s)
    if u is None:
        return {"ok": False, "koda": "ni_dveh_zaslonov" if len(s) < 2 else "neznan_nacin"}
    zazeni(u)
    return stanje(zazeni)
