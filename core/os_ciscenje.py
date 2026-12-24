"""Ciscenje v »O tem racunalniku«: znani predpomnilniki, stari prenosi in podvojene datoteke (lastnik, 24. 12. 2026).

Pravila: iz predpomnilnika gre samo, kar ni bilo uporabljeno NEUPORABLJENO_UR; brise se samo iz tabele SKUPINE (vmesnik poslje le oznako, nikoli poti); predpomnilnik programa, ki tece,
ostane; uporabnikove datoteke gredo SAMO v Smeti in vsaj en enak izvod vedno ostane.
"""
from __future__ import annotations

import hashlib
import os
import re
import stat
import threading
import time
from typing import Callable, Optional

from core import os_datoteke

#: oznaka -> (mapa pod domaco, imena procesov, pri katerih je ne brisemo)
SKUPINE = {
    "chrome": (".cache/google-chrome", ("chrome",)),
    "chromium": (".cache/chromium", ("chromium", "chromium-browser")),
    "firefox": (".cache/mozilla", ("firefox", "firefox-bin", "firefox-esr")),
    "opera": (".cache/opera", ("opera",)),
    "brave": (".cache/BraveSoftware", ("brave", "brave-browser")),
    "edge": (".cache/microsoft-edge", ("msedge", "microsoft-edge")),
    "slicice": (".cache/thumbnails", ()),
    "npm": (".npm/_cacache", ("npm", "npm-cli.js", "npx", "npx-cli.js")),
    "pip": (".cache/pip", ("pip", "pip3")),
    "uv": (".cache/uv", ("uv", "uvx")),
    "go": (".cache/go-build", ("go",)),
    "gradle": (".gradle/caches", ("GradleDaemon", "gradle", "gradlew")),
}
#: Imena programov za vmesnik in potrditev; slicic ni (prevedeno ime ima klicatelj).
IMENA = {"chrome": "Google Chrome", "chromium": "Chromium", "firefox": "Firefox", "opera": "Opera", "brave": "Brave",
         "edge": "Microsoft Edge", "npm": "npm", "pip": "pip", "uv": "uv", "go": "Go", "gradle": "Gradle"}
#: Lastnik, 24. 12. 2026: predpomnilnik, ki ga uporabnik uporablja, ostane. Sistem (relatime) cas dostopa osvezi
#: najvec enkrat na 24 ur, zato je 44 ur varno nad to mejo.
NEUPORABLJENO_UR = 44
#: relatime ob branju ne osvezi casa dostopa, mlajsega od 24 ur: datoteka, brana pred 21 urami, lahko kaze 44+ ur.
ZAMIK_DOSTOPA_UR = 24
#: Orodja, pri katerih bi napol izbrisan paket pokvaril namestitev: odloca CEL vnos na tej globini.
CEL_VNOS = {"uv": 2, "gradle": 2}
STARI_DNI = 90
NAJMANJ_PODVOJENA = 1024 * 1024
NAJVEC_DATOTEK = 100_000
NAJVEC_SKUPIN = 100
ROK_PODVOJENE = 60.0

_rod = 0                              # preklic iskanja: nov klic ali preklici()
_zaklep = threading.Lock()            # dva klica hkrati bi lahko vsak obdrzala drugi izvod in odstranila oba
_zadnje: list = []                    # skupine zadnjega iskanja; samo te poti se smejo v Smeti


def _dom(dom: Optional[str]) -> str:
    return os.path.realpath(dom or os.path.expanduser("~"))


def _velikost(pot: str) -> int:
    skupaj = 0
    for koren, _mape, datoteke in os.walk(pot):
        for ime in datoteke:
            try:
                st = os.lstat(os.path.join(koren, ime))
            except OSError:
                continue
            skupaj += getattr(st, "st_blocks", 0) * 512 or st.st_size
    return skupaj


def _vnosi(pot: str, naprava: int, priklopi: set) -> list:
    """(pot, stanje) vseh datotek in povezav pod `pot`; povezavam ne sledimo. En prehod (velik predpomnilnik)."""
    izid, vrsta = [], [pot]
    while vrsta:
        try:
            with os.scandir(vrsta.pop()) as vnosi:
                for v in vnosi:
                    try:
                        if v.path in priklopi:
                            continue
                        if v.is_dir(follow_symlinks=False):
                            if os.stat(v.path, follow_symlinks=False).st_dev == naprava:    # priklopov ne brisemo
                                vrsta.append(v.path)
                        else:
                            izid.append((v.path, v.stat(follow_symlinks=False)))
                    except OSError:
                        continue
        except OSError:
            continue
    return izid


def _priklopi(pot: str = "/proc/self/mountinfo") -> Optional[set]:
    """Vse priklopne tocke (tudi mount --bind z istega diska, ki ga st_dev ne loci); None, ce jih ne moremo prebrati."""
    try:
        with open(pot, "rb") as d:
            vrstice = d.read().split(b"\n")
        return {os.fsdecode(re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m.group(1), 8)]), v.split(b" ")[4])) for v in vrstice if v}
    except (OSError, IndexError):
        return None


def _bajtov(st) -> int:
    return getattr(st, "st_blocks", 0) * 512 or st.st_size


def _uporaba(st) -> float:
    # Povezavi ze branje poti osvezi cas dostopa, zato pri njej velja cas spremembe.
    return st.st_mtime if stat.S_ISLNK(st.st_mode) else max(st.st_atime, st.st_mtime)


def _enote(mapa: str, globina: int, naprava: int, priklopi: set):
    """Kosi predpomnilnika, o katerih se odloca skupaj (globina 0 = vsaka datoteka posebej)."""
    if not globina:
        yield from ([v] for v in _vnosi(mapa, naprava, priklopi))
        return
    try:
        imena = os.listdir(mapa)
    except OSError:
        return
    for ime in imena:
        pot = os.path.join(mapa, ime)
        if pot in priklopi:
            continue
        if os.path.isdir(pot) and not os.path.islink(pot):
            try:
                if os.stat(pot, follow_symlinks=False).st_dev != naprava:       # priklopov ne brisemo
                    continue
            except OSError:
                continue
            if globina > 1:
                yield from _enote(pot, globina - 1, naprava, priklopi)
            else:
                yield _vnosi(pot, naprava, priklopi)
        else:
            try:
                yield [(pot, os.lstat(pot))]
            except OSError:
                continue


def _meri(oznaka: str, mapa: str, zdaj: float) -> tuple:
    """(neuporabljeni kosi, njihova velikost, velikost vsega). Kos je neuporabljen, ce NICESAR v njem ni nihce bral ali
    spremenil NEUPORABLJENO_UR."""
    meja = zdaj - (NEUPORABLJENO_UR + ZAMIK_DOSTOPA_UR) * 3600
    try:        # disk, ki ne belezi uporabe: ne vemo, torej ne brisemo
        belezi = not os.statvfs(mapa).f_flag & getattr(os, "ST_NOATIME", 1024)
    except (OSError, AttributeError):
        belezi = False
    stari, prosto, skupaj = [], 0, 0
    priklopi = _priklopi()
    if priklopi is None:        # ne vemo, kaj je priklopljeno: ne brisemo
        belezi, priklopi = False, set()
    try:
        naprava = os.stat(mapa).st_dev
    except OSError:
        return stari, prosto, skupaj
    for enota in _enote(mapa, CEL_VNOS.get(oznaka, 0), naprava, priklopi):
        velikost = sum(_bajtov(st) for _p, st in enota)
        skupaj += velikost
        if belezi and enota and all(_uporaba(st) <= meja for _p, st in enota):
            stari.append(enota)
            prosto += velikost
    return stari, prosto, skupaj


def tekoci_procesi(proc: str = "/proc") -> Optional[set]:
    """Imena tekocih programov (comm, prva dva argumenta, GradleDaemon); None, ce jih ni mogoce prebrati."""
    try:
        stevilke = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return None
    imena: set = set()
    for p in stevilke:
        try:
            with open(os.path.join(proc, p, "cmdline"), "rb") as d:
                argv = d.read().decode("utf-8", "replace").split("\0")
            with open(os.path.join(proc, p, "comm"), encoding="utf-8", errors="replace") as d:
                imena.add(d.read().strip())
        except OSError:
            continue
        imena.update(os.path.basename(a) for a in argv[:3] if a)
        imena.update(i.split()[0] for i in list(imena) if i.split())     # npm prepise ime v »npm install paket«
        if any(a.startswith("org.gradle.") for a in argv):        # daemon in ovoj gradlew
            imena.add("GradleDaemon")
    return imena or None


def _mapa_skupine(oznaka: str, dom: str) -> str:
    """Mapa skupine; prazno, ce je ni, vodi drugam (simbolna povezava kjerkoli v poti) ali je kaj od nje do domace
    mape priklopljeno (mount --bind tuje mape na .cache bi sicer pobrisal njeno vsebino)."""
    deli = SKUPINE[oznaka][0].split("/")
    pot = os.path.join(dom, *deli)
    priklopi = _priklopi() or set()
    if any(os.path.join(dom, *deli[:i + 1]) in priklopi for i in range(len(deli))):
        return ""
    return pot if os.path.isdir(pot) and os.path.realpath(pot) == pot else ""


def _tece(oznaka: str, procesi: Optional[set]) -> bool:
    imena = SKUPINE[oznaka][1]
    return bool(imena) and (procesi is None or any(i in procesi for i in imena))


def _stari_prenosi(dom: str, zdaj: float) -> dict:
    mapa = _uporabniske_mape(dom).get("DOWNLOAD", "")
    stevilo = skupaj = 0
    try:
        vnosi = list(os.scandir(mapa)) if mapa else []
    except OSError:
        vnosi = []
    for v in vnosi:
        try:
            st = v.stat(follow_symlinks=False)
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode) and not v.name.startswith(".") and zdaj - st.st_mtime > STARI_DNI * 86400:
            stevilo += 1
            skupaj += st.st_size
    return {"pot": mapa, "stevilo": stevilo, "velikost": skupaj, "dni": STARI_DNI}


def pregled(dom: Optional[str] = None, procesi: Callable[[], Optional[set]] = tekoci_procesi) -> dict:
    """Kaj se da pocistiti (samo branje)."""
    dom, teko = _dom(dom), procesi()
    skupine = []
    for oznaka in SKUPINE:
        mapa = _mapa_skupine(oznaka, dom)
        _stari, velikost, skupaj = _meri(oznaka, mapa, time.time()) if mapa else ([], 0, 0)
        if velikost >= 1024 * 1024:
            skupine.append({"id": oznaka, "ime": IMENA.get(oznaka, ""), "velikost": velikost, "skupaj": skupaj, "tece": _tece(oznaka, teko)})
    skupine.sort(key=lambda s: -s["velikost"])
    smeti = os.path.join(os_datoteke._mapa_smeti(), "files")
    return {"ok": True, "skupine": skupine, "smeti": _velikost(smeti), "prenosi": _stari_prenosi(dom, time.time()),
            "lahko": not os.path.exists("/.flatpak-info"), "ur": NEUPORABLJENO_UR}


def pocisti(oznake, dom: Optional[str] = None, procesi: Callable[[], Optional[set]] = tekoci_procesi) -> dict:
    """TRAJNO izbrise neuporabljeno iz izbranih predpomnilnikov. Klicatelj mora prej dobiti potrditev v sistemskem oknu."""
    if os.path.exists("/.flatpak-info"):      # v peskovniku ne vidimo tekocih programov gostitelja
        return {"ok": False, "napaka": "peskovnik", "sproscenih": 0, "preskoceno": list(oznake)}
    dom, teko = _dom(dom), procesi()
    sproscenih, preskoceno = 0, []
    for oznaka in oznake:
        mapa = _mapa_skupine(oznaka, dom) if oznaka in SKUPINE else ""
        if not mapa or _tece(oznaka, teko):
            preskoceno.append(oznaka)
            continue
        # shortcut: trde povezave (uv) lahko pokazejo vec, kot se v resnici sprosti; natancno bi stel nlink.
        stari = _meri(oznaka, mapa, time.time())[0]
        if _tece(oznaka, procesi()):        # pregled velikega predpomnilnika traja: program se je lahko vmes zagnal
            preskoceno.append(oznaka)
            continue
        for enota in stari:
            for pot, st in enota:
                try:
                    os.remove(pot)          # datoteka ali simbolna povezava, nikoli njen cilj
                    sproscenih += _bajtov(st)
                except OSError:
                    continue
                nad = os.path.dirname(pot)
                while nad != mapa:          # prazne mape za seboj; neprazna ustavi
                    try:
                        os.rmdir(nad)
                    except OSError:
                        break
                    nad = os.path.dirname(nad)
    return {"ok": not preskoceno, "sproscenih": sproscenih, "preskoceno": preskoceno}


# ---------------------------------------------------------------------- podvojene datoteke
def _uporabniske_mape(dom: str) -> dict:
    """XDG mape iz user-dirs.dirs, ki so PODmape domace (nikoli domaca sama)."""
    mape = {}
    try:
        with open(os.path.join(dom, ".config", "user-dirs.dirs"), encoding="utf-8") as d:
            for v in d:
                kljuc, locilo, vrednost = v.strip().partition("=")
                if locilo and kljuc.startswith("XDG_") and kljuc.endswith("_DIR"):
                    pot = os.path.normpath(vrednost.strip('"').replace("$HOME", dom))
                    if pot.startswith(dom + os.sep) and os.path.isdir(pot):
                        mape[kljuc[4:-4]] = pot
    except OSError:
        pass
    for kljuc, ime in (("DOWNLOAD", "Downloads"), ("DOCUMENTS", "Documents"), ("PICTURES", "Pictures"),
                       ("VIDEOS", "Videos"), ("MUSIC", "Music"), ("DESKTOP", "Desktop")):
        if kljuc not in mape and os.path.isdir(os.path.join(dom, ime)):
            mape[kljuc] = os.path.join(dom, ime)
    mape.pop("TEMPLATES", None)
    mape.pop("PUBLICSHARE", None)
    return mape


def _zgoscena(pot: str, ustavi: Callable[[], bool], meja: int = 0) -> str:
    """SHA-256 datoteke (ali prvih `meja` bajtov); prazno ob napaki ali preklicu."""
    h, ostane = hashlib.sha256(), meja
    try:
        with open(pot, "rb") as d:
            while not ustavi():
                kos = d.read(min(1024 * 1024, ostane) if meja else 1024 * 1024)
                if not kos:
                    return h.hexdigest()
                h.update(kos)
                if meja:
                    ostane -= len(kos)
                    if ostane <= 0:
                        return h.hexdigest()
    except OSError:
        pass
    return ""


def preklici() -> bool:
    global _rod
    _rod += 1
    return True


def podvojene(dom: Optional[str] = None, rok: float = ROK_PODVOJENE) -> dict:
    """Popolnoma enake datoteke (>= 1 MB) v uporabnikovih mapah: velikost -> zacetek -> cela vsebina."""
    global _rod, _zadnje
    _rod += 1
    rod, dom, konec = _rod, _dom(dom), time.monotonic() + rok
    ustavi = lambda: rod != _rod or time.monotonic() > konec  # noqa: E731
    po_velikosti: dict = {}
    videni: set = set()
    stevilo = 0
    vrsta = sorted(set(_uporabniske_mape(dom).values()))
    while vrsta and stevilo < NAJVEC_DATOTEK and not ustavi():
        try:
            vnosi = list(os.scandir(vrsta.pop()))
        except OSError:
            continue
        if any(v.name == ".git" for v in vnosi):      # projekti s kodo: enake datoteke so namerne
            continue
        for v in vnosi:
            if v.name.startswith("."):
                continue
            try:
                st = v.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISDIR(st.st_mode):
                if v.name not in os_datoteke.PRESKOCI:
                    vrsta.append(v.path)
            elif stat.S_ISREG(st.st_mode) and st.st_size >= NAJMANJ_PODVOJENA and (st.st_dev, st.st_ino) not in videni:
                videni.add((st.st_dev, st.st_ino))      # trda povezava ni drugi izvod
                po_velikosti.setdefault(st.st_size, []).append(v.path)
                stevilo += 1
    popolno = not vrsta and stevilo < NAJVEC_DATOTEK
    skupine = []
    for velikost in sorted(po_velikosti, key=lambda v: -v * (len(po_velikosti[v]) - 1)):
        if len(po_velikosti[velikost]) < 2:
            continue
        if ustavi() or len(skupine) >= NAJVEC_SKUPIN:
            popolno = False
            break
        zacetki: dict = {}
        for pot in po_velikosti[velikost]:
            zacetki.setdefault(_zgoscena(pot, ustavi, 64 * 1024), []).append(pot)
        for zacetek, poti in zacetki.items():
            if not zacetek or len(poti) < 2:
                continue
            cele: dict = {}
            for pot in poti:
                cele.setdefault(_zgoscena(pot, ustavi), []).append(pot)
            skupine += [{"velikost": velikost, "poti": sorted(enake)} for z, enake in cele.items() if z and len(enake) > 1]
    if ustavi():
        popolno = False
    skupine.sort(key=lambda s: -s["velikost"] * (len(s["poti"]) - 1))
    if rod == _rod:
        _zadnje = skupine
    return {"ok": True, "popolno": popolno, "preklicano": rod != _rod, "skupine": skupine,
            "odvec": sum(s["velikost"] * (len(s["poti"]) - 1) for s in skupine)}


def podvojene_v_smeti(poti) -> dict:
    with _zaklep:
        return _v_smeti(poti)


def _v_smeti(poti) -> dict:
    """Izbrane podvojene datoteke v Smeti. Tik pred tem znova primerja vsebino: v vsaki skupini mora ostati
    neizbran, ta hip enak izvod, sicer se iz te skupine ne premakne nic."""
    izbrane = {str(p) for p in (poti if isinstance(poti, (list, tuple)) else [])}
    nikoli = lambda: False  # noqa: E731
    idji, narejeno, preskoceno = [], [], set(izbrane)
    for s in _zadnje:
        za_smeti = [p for p in s["poti"] if p in izbrane]
        ostanejo = [p for p in s["poti"] if p not in izbrane and not os.path.islink(p)]
        if not za_smeti:
            continue
        izvod = next((z for z in (_zgoscena(p, nikoli) for p in ostanejo) if z), "")
        if not izvod:
            continue
        for pot in za_smeti:
            try:
                if (os.path.islink(pot) or not os.path.isfile(pot) or any(os.path.exists(o) and os.path.samefile(pot, o) for o in ostanejo)
                        or _zgoscena(pot, nikoli) != izvod):
                    continue
            except OSError:          # datoteka je medtem izginila
                continue
            r = os_datoteke.v_smeti(pot)
            if r.get("ok"):
                narejeno.append(pot)
                preskoceno.discard(pot)
                if r.get("id"):
                    idji.append(r["id"])
    return {"ok": bool(narejeno) and not preskoceno, "idji": idji, "narejeno": narejeno, "preskoceno": sorted(preskoceno)}
