"""Ciscenje v »O tem racunalniku«: znani predpomnilniki, stari prenosi in podvojene datoteke (lastnik, 24. 12. 2026).

Pravila: iz predpomnilnika gre samo, kar ni bilo uporabljeno NEUPORABLJENO_UR; brise se samo iz tabele SKUPINE (vmesnik poslje le oznako, nikoli poti); predpomnilnik programa, ki tece,
ostane; uporabnikove datoteke gredo SAMO v Smeti in vsaj en enak izvod vedno ostane.
"""
from __future__ import annotations

import contextlib
import functools
import hashlib
import os
import secrets
import stat
import threading
import time
from typing import Callable, Optional

from core import os_datoteke
from core.os_datoteke import _bajtov, _pod, _priklopi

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
#: Meja, ki res velja; to stevilo pove tudi vmesnik.
DEJANSKO_UR = NEUPORABLJENO_UR + ZAMIK_DOSTOPA_UR
#: Orodja, pri katerih bi napol izbrisan paket pokvaril namestitev: odloca CEL vnos na tej globini.
CEL_VNOS = {"uv": 2, "gradle": 2}
#: Predpona kosa med brisanjem; ostanek prekinjenega brisanja pobere naslednje ciscenje.
UMIK = ".safeer-brisanje-"
STARI_DNI = 90
NAJMANJ_PODVOJENA = 1024 * 1024
NAJVEC_DATOTEK = 100_000
NAJVEC_SKUPIN = 100
ROK_PODVOJENE = 60.0
ROK_PREGLED = 60.0
#: Primerjava cele vsebine pred premikom v Smeti: dolgo, ker so datoteke lahko velike; preklici() jo ustavi prej.
ROK_SMETI = 600.0
#: Med brisanjem tako pogosto znova pogledamo, ali se je program zagnal (branje vsega /proc ni zastonj).
PREVERI_PROGRAM_S = 0.5

_rod = 0                              # preklic iskanja: nov klic ali preklici()
_zaklep = threading.Lock()            # dva klica hkrati bi lahko vsak obdrzala drugi izvod in odstranila oba
_zadnje: list = []                    # skupine zadnjega iskanja; samo te poti se smejo v Smeti


def _dom(dom: Optional[str]) -> str:
    return os.path.realpath(dom or os.path.expanduser("~"))


def _nikoli() -> bool:
    return False


def _velikost(pot: str, ustavi: Callable[[], bool]) -> int:
    try:
        naprava = os.stat(pot).st_dev
    except OSError:
        return 0
    priklopi = _priklopi()
    return sum(_bajtov(st) for _p, st in _vnosi(pot, naprava, priklopi, ustavi)) if priklopi else 0


def _vnosi(pot: str, naprava: int, priklopi: set, ustavi: Callable[[], bool] = _nikoli,
           luknje: Optional[list] = None) -> list:
    """(pot, stanje) vseh datotek in povezav pod `pot`; povezavam ne sledimo. En prehod (velik predpomnilnik).
    V `luknje` zapise, cesar ni videl (priklop, neberljiva mapa): kosa z luknjo ne smemo razglasiti za starega."""
    izid, vrsta = [], [pot]
    luknje = [] if luknje is None else luknje
    while vrsta and not ustavi():
        mapa = vrsta.pop()
        try:
            with os.scandir(mapa) as vnosi:
                for v in vnosi:
                    try:
                        if v.path in priklopi:
                            luknje.append(v.path)
                        elif v.is_dir(follow_symlinks=False):
                            ista = os.stat(v.path, follow_symlinks=False).st_dev == naprava     # priklopov ne brisemo
                            (vrsta if ista else luknje).append(v.path)
                        else:
                            izid.append((v.path, v.stat(follow_symlinks=False)))
                    except OSError:
                        luknje.append(v.path)
        except OSError:
            luknje.append(mapa)
    luknje += vrsta[:1]     # rok ali preklic: vsega nismo prebrali; ena luknja dovolj pove, tisoce bi dolgo preverjali
    return izid


def _zaprta(pot: str) -> bool:
    """Ali smo pri `pot` obstali zaradi pravic (mapa ali njena nadrejena ni berljiva), ne zaradi priklopa ali izbrisa."""
    return any(os.path.isdir(m) and not os.access(m, os.R_OK | os.X_OK) for m in (pot, os.path.dirname(pot)))


def _uporaba(st) -> float:
    # Povezavi ze branje poti osvezi cas dostopa, zato pri njej velja cas spremembe.
    return st.st_mtime if stat.S_ISLNK(st.st_mode) else max(st.st_atime, st.st_mtime)


def _enote(mapa: str, globina: int, naprava: int, priklopi: set, ustavi: Callable[[], bool], luknje: list, nevidno: list):
    """Kosi predpomnilnika, o katerih se odloca skupaj (globina 0 = vsaka datoteka posebej); `luknje` veljajo za zadnji
    kos, `nevidno` (cesar nismo mogli prebrati zunaj kosov) za ves predpomnilnik."""
    if not globina:
        yield from ([v] for v in _vnosi(mapa, naprava, priklopi, ustavi, nevidno))
        return
    try:
        imena = os.listdir(mapa)
    except OSError:
        nevidno.append(mapa)
        return
    for ime in imena:
        if ustavi():
            return
        pot = os.path.join(mapa, ime)
        if pot in priklopi:
            nevidno.append(pot)
            continue
        if os.path.isdir(pot) and not os.path.islink(pot):
            try:
                if os.stat(pot, follow_symlinks=False).st_dev != naprava:       # priklopov ne brisemo
                    continue
            except OSError:
                continue
            if globina > 1:
                yield from _enote(pot, globina - 1, naprava, priklopi, ustavi, luknje, nevidno)
            else:
                yield _vnosi(pot, naprava, priklopi, ustavi, luknje)
        else:
            try:
                yield [(pot, os.lstat(pot))]
            except OSError:
                nevidno.append(pot)


def _meja(zdaj: float) -> float:
    return zdaj - DEJANSKO_UR * 3600


def _meri(oznaka: str, mapa: str, zdaj: float, priklopi: set, ustavi: Callable[[], bool] = _nikoli) -> tuple:
    """(neuporabljeni kosi, njihova velikost, velikost vsega, ali za del nimamo pravic, ali je del priklopljen). Kos je neuporabljen, ce NICESAR
    v njem ni nihce bral ali spremenil DEJANSKO_UR. `priklopi`: seznam, prebran pred preverbo mape. Z `ustavi` je izid samo za prikaz."""
    meja = _meja(zdaj)
    try:        # disk, ki ne belezi uporabe: ne vemo, torej ne brisemo
        belezi = not os.statvfs(mapa).f_flag & getattr(os, "ST_NOATIME", 1024)
        naprava = os.stat(mapa).st_dev
    except (OSError, AttributeError):
        return [], 0, 0, False, False
    globina, stari, skupaj, luknje, nevidno = CEL_VNOS.get(oznaka, 0), [], 0, [], []
    for enota in _enote(mapa, globina, naprava, priklopi, ustavi, luknje, nevidno):
        skupaj += sum(_bajtov(st) for _p, st in enota)
        if belezi and enota and not luknje and all(_uporaba(st) <= meja for _p, st in enota):
            stari.append(enota)
        nevidno += luknje
        luknje.clear()
    potem = _priklopi()         # priklop, nastal med pregledom: kar smo pod njim videli, je tuje
    novi = potem - priklopi if potem else {"/"}
    if novi:
        stari = [enota for enota in stari if not any(_pod(p, novi) for p, _st in enota)]
    # Iz mape v lasti skrbnika (program, zagnan s sudo) ne moremo brisati: tega ne obljubimo, ampak povemo.
    sme = functools.lru_cache(maxsize=None)(lambda m: os.access(m, os.W_OK | os.X_OK))
    def nad(pot: str) -> str:       # mapa, v kateri kos preimenujemo (datoteka v korenu predpomnilnika: koren)
        return os.path.join(mapa, *os.path.relpath(pot, mapa).split(os.sep)[:-1][:globina - 1])
    nasi = [enota for enota in stari if all(sme(os.path.dirname(p)) for p, _st in enota)
            and (not globina or sme(nad(enota[0][0])))]
    zaprto = len(nasi) < len(stari) or any(_zaprta(p) for p in nevidno if p not in priklopi)
    return nasi, sum(_bajtov(st) for enota in nasi for _p, st in enota), skupaj, zaprto, any(p in priklopi for p in nevidno)


def _odpri_mape(zacetek: int, deli: list) -> list:
    """Odprte mape od `zacetek` navzdol po `deli`; simbolna povezava kjerkoli vmes je OSError. Klicatelj jih zapre."""
    mape = [zacetek]
    try:
        for ime in deli:
            mape.append(os.open(ime, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=mape[-1]))
    except OSError:
        _zapri(mape)
        raise
    return mape


def _zapri(mape: list) -> None:
    for m in mape:
        os.close(m)


def _izbrisi_datoteko(koren: int, deli: list, st, meja: float) -> int:
    """Izbrise datoteko (ali simbolno povezavo, nikoli njen cilj), ce je se ista kot ob pregledu (stevilka vozlisca) in
    neuporabljena. Med to preverbo in izbrisom ostane kratek hip, ki ga sistem ne zna zapreti."""
    izbrisano = 0
    mape = []
    try:
        mape = _odpri_mape(os.dup(koren), deli[:-1])
        zdaj = os.stat(deli[-1], dir_fd=mape[-1], follow_symlinks=False)
        if (zdaj.st_dev, zdaj.st_ino) == (st.st_dev, st.st_ino) and _uporaba(zdaj) <= meja:
            os.unlink(deli[-1], dir_fd=mape[-1])
            izbrisano = _bajtov(st)
            for i in range(len(mape) - 1, 0, -1):         # prazne mape za seboj; neprazna ustavi
                os.rmdir(deli[i - 1], dir_fd=mape[i - 1])
    except OSError:
        pass
    finally:
        _zapri(mape)
    return izbrisano


def _izbrisi_enoto(mapa: str, koren: int, enota: list, meja: float, globina: int) -> int:
    """Izbrise kos predpomnilnika in vrne sproscene bajte. Kos z vec datotekami najprej v enem koraku preimenuje, da ga
    noben program ne vidi napol izbrisanega; ce se je od pregleda karkoli spremenilo, mu ime vrne in ostane cel."""
    vnosi = [(os.path.relpath(pot, mapa).split(os.sep), st) for pot, st in enota]
    if not globina or len(vnosi[0][0]) <= globina:
        return sum(_izbrisi_datoteko(koren, deli, st, meja) for deli, st in vnosi)
    nad, ime = vnosi[0][0][:globina - 1], vnosi[0][0][globina - 1]
    umik = UMIK + secrets.token_hex(8)       # nikoli zasedeno ali predolgo
    try:
        mape = _odpri_mape(os.dup(koren), nad)
    except OSError:
        return 0
    brisi, izbrisano = False, 0
    try:
        os.rename(ime, umik, src_dir_fd=mape[-1], dst_dir_fd=mape[-1])
        try:
            pot, luknje, priklopi = os.path.join(mapa, *nad, umik), [], _priklopi()     # priklop gre z mapo pod novo ime
            zdaj = {os.path.relpath(p, pot): (st.st_dev, st.st_ino, _uporaba(st) <= meja)
                    for p, st in _vnosi(pot, os.stat(mape[-1]).st_dev, priklopi or set(), luknje=luknje)}
            # isto kot ob pregledu, vse vidno in v mapah, kjer smemo brisati (ne npr. v lasti roota)
            brisi = (bool(priklopi) and not luknje and zdaj == {os.path.join(*deli[globina:]): (st.st_dev, st.st_ino, True) for deli, st in vnosi}
                     and all(os.access(m, os.W_OK | os.X_OK) for m in {os.path.dirname(os.path.join(pot, p)) for p in zdaj}))
        finally:
            if not brisi:
                os.rename(umik, ime, src_dir_fd=mape[-1], dst_dir_fd=mape[-1])
        if brisi:       # od tu naprej kos imena ne dobi vec nazaj: necel ne sme biti videti kot pravi
            izbrisano = sum(_izbrisi_datoteko(koren, [*nad, umik, *deli[globina:]], st, float("inf")) for deli, st in vnosi)
            for _m, podmape, _d, fd in os.fwalk(umik, topdown=False, dir_fd=mape[-1]):
                for ime in podmape:
                    with contextlib.suppress(OSError):      # rmdir izbrise samo prazno mapo
                        os.rmdir(ime, dir_fd=fd)
            os.rmdir(umik, dir_fd=mape[-1])
    except OSError:
        pass
    finally:
        _zapri(mape)
    return izbrisano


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


def _mapa_skupine(oznaka: str, dom: str, priklopi: Optional[set]) -> str:
    """Mapa skupine; prazno, ce je ni, vodi drugam (simbolna povezava kjerkoli v poti), ce je kaj od nje do domace mape
    priklopljeno (mount --bind tuje mape na .cache bi sicer pobrisal njeno vsebino) ali ce priklopov ne poznamo."""
    if not priklopi:
        return ""
    deli = SKUPINE[oznaka][0].split("/")
    pot = os.path.join(dom, *deli)
    if any(os.path.join(dom, *deli[:i + 1]) in priklopi for i in range(len(deli))):
        return ""
    return pot if os.path.isdir(pot) and os.path.realpath(pot) == pot else ""


def _ovira(oznaka: str, dom: str, priklopi: set) -> tuple:
    """Zakaj mape skupine ni mogoce cistiti: (priklopljena mapa, "") ali ("", zaprta mapa) na poti do nje."""
    deli = SKUPINE[oznaka][0].split("/")
    for i in range(len(deli)):
        pot = os.path.join(dom, *deli[:i + 1])
        if pot in priklopi:
            return pot, ""
        if i + 1 < len(deli) and os.path.isdir(pot) and not os.access(pot, os.X_OK):
            return "", pot
    return "", ""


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


def pregled(dom: Optional[str] = None, procesi: Callable[[], Optional[set]] = tekoci_procesi, rok: float = ROK_PREGLED) -> dict:
    """Kaj se da pocistiti (samo branje); po `rok` sekundah vrne, kar je nasel (popolno = False)."""
    dom, teko, konec = _dom(dom), procesi(), time.monotonic() + rok
    ustavi = lambda: time.monotonic() > konec  # noqa: E731
    skupine, zaprto, priklopljeno = [], [], []

    def dodaj(seznam: list, oznaka: str, pot: str) -> None:       # ~/.cache je skupna vec skupinam: povemo jo enkrat
        cela = pot == os.path.join(dom, SKUPINE[oznaka][0])
        vnos = {"id": oznaka, "ime": IMENA.get(oznaka, "")} if cela else {"id": "", "ime": "~/" + os.path.relpath(pot, dom)}
        if vnos not in seznam:
            seznam.append(vnos)
    for oznaka in SKUPINE:
        priklopi = _priklopi()
        mapa = _mapa_skupine(oznaka, dom, priklopi)
        velikost = skupaj = 0
        priklop, zaprta = ("", "") if mapa or not priklopi else _ovira(oznaka, dom, priklopi)
        if mapa:
            _stari, velikost, skupaj, brez_pravic, del_priklopa = _meri(oznaka, mapa, time.time(), priklopi, ustavi)
            priklop, zaprta = del_priklopa and mapa, brez_pravic and mapa
        if priklop:
            dodaj(priklopljeno, oznaka, priklop)
        if zaprta:
            dodaj(zaprto, oznaka, zaprta)
        if velikost >= 1024 * 1024:
            skupine.append({"id": oznaka, "ime": IMENA.get(oznaka, ""), "velikost": velikost, "skupaj": skupaj, "tece": _tece(oznaka, teko)})
    skupine.sort(key=lambda s: -s["velikost"])
    smeti = os.path.join(os_datoteke._mapa_smeti(), "files")
    velikost_smeti = _velikost(smeti, ustavi)
    return {"ok": True, "popolno": not ustavi() and bool(_priklopi()), "skupine": skupine, "smeti": velikost_smeti,
            "zaprto": zaprto, "priklopljeno": priklopljeno, "prenosi": _stari_prenosi(dom, time.time()), "lahko": not os.path.exists("/.flatpak-info"),
            "ur": DEJANSKO_UR}


def pocisti(oznake, dom: Optional[str] = None, procesi: Callable[[], Optional[set]] = tekoci_procesi) -> dict:
    """TRAJNO izbrise neuporabljeno iz izbranih predpomnilnikov. Klicatelj mora prej dobiti potrditev v sistemskem oknu.
    `ostalo`: del neuporabljenega je ostal (program tece, medtem spremenjeno ali brez pravic); `ostaloBajtov`: koliko
    (kar je ostalo zaradi pravic, ni bilo obljubljeno in ne steje)."""
    if os.path.exists("/.flatpak-info"):      # v peskovniku ne vidimo tekocih programov gostitelja
        return {"ok": False, "napaka": "peskovnik", "sproscenih": 0, "preskoceno": list(oznake), "ostalo": True, "ostaloBajtov": 0}
    dom, teko = _dom(dom), procesi()
    sproscenih, ostalo_bajtov, preskoceno, ostalo = 0, 0, [], False
    for oznaka in oznake:
        priklopi = _priklopi()
        mapa = _mapa_skupine(oznaka, dom, priklopi) if oznaka in SKUPINE else ""
        if not mapa:
            preskoceno.append(oznaka)
            continue
        # shortcut: trde povezave (uv) lahko pokazejo vec, kot se v resnici sprosti; natancno bi stel nlink.
        zdaj = time.time()
        stari, velikost, _skupaj, brez_pravic, _priklopljeno = _meri(oznaka, mapa, zdaj, priklopi)
        ostalo = ostalo or brez_pravic
        ostalo_bajtov += velikost
        if _tece(oznaka, teko) or _tece(oznaka, procesi()):     # pregled velikega predpomnilnika traja: program se je lahko vmes zagnal
            preskoceno.append(oznaka)
            continue
        try:
            mape = _odpri_mape(os.open(dom, os.O_RDONLY | os.O_DIRECTORY), SKUPINE[oznaka][0].split("/"))
        except OSError:                     # mapa je medtem izginila ali postala povezava
            preskoceno.append(oznaka)
            continue
        try:
            naslednja = time.monotonic() + PREVERI_PROGRAM_S
            for enota in stari:             # ustavimo se samo med kosi: napol izbrisan paket bi bil pokvarjen
                if time.monotonic() >= naslednja:
                    if _tece(oznaka, procesi()):
                        preskoceno.append(oznaka)
                        break
                    naslednja = time.monotonic() + PREVERI_PROGRAM_S
                izbrisano = _izbrisi_enoto(mapa, mape[-1], enota, _meja(zdaj), CEL_VNOS.get(oznaka, 0))
                sproscenih += izbrisano
                ostalo_bajtov -= izbrisano
                ostalo = (ostalo or izbrisano < sum(_bajtov(st) for _p, st in enota)
                          or any(not _bajtov(st) and os.path.lexists(p) for p, st in enota))      # prazna datoteka ne sprosti nic
        finally:
            _zapri(mape)
    return {"ok": not preskoceno, "sproscenih": sproscenih, "preskoceno": preskoceno, "ostalo": ostalo or bool(preskoceno),
            "ostaloBajtov": ostalo_bajtov}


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


def podvojene_v_smeti(poti, rok: float = ROK_SMETI) -> dict:
    konec, rod = time.monotonic() + rok, _rod
    if not _zaklep.acquire(timeout=max(0.0, rok)):          # druga primerjava se tece
        return {"ok": False, "idji": [], "narejeno": [], "preskoceno": sorted(map(str, poti if isinstance(poti, (list, tuple)) else []))}
    try:
        return _v_smeti(poti, lambda: rod != _rod or time.monotonic() > konec)
    finally:
        _zaklep.release()


def _odtis(pot: str) -> tuple:
    """Ista, nespremenjena datoteka (cas spremembe vozlisca se ne da nastaviti nazaj); prazno, ce je ni."""
    try:
        st = os.stat(pot, follow_symlinks=False)
    except OSError:
        return ()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _v_smeti(poti, ustavi: Callable[[], bool]) -> dict:
    """Izbrane podvojene datoteke v Smeti. Tik pred tem znova primerja vsebino: v vsaki skupini mora ostati
    neizbran, ta hip enak izvod, sicer se iz te skupine ne premakne nic. Po preklicu ali roku ostanejo, kjer so."""
    izbrane = {str(p) for p in (poti if isinstance(poti, (list, tuple)) else [])}
    idji, narejeno, preskoceno = [], [], set(izbrane)
    for s in _zadnje:
        za_smeti = [p for p in s["poti"] if p in izbrane]
        ostanejo = [p for p in s["poti"] if p not in izbrane and not os.path.islink(p)]
        if not za_smeti:
            continue
        izvod = ""
        for ostane in ostanejo:
            odtis = _odtis(ostane)
            izvod = _zgoscena(ostane, ustavi)
            if izvod:
                break
        if not izvod:
            continue
        for pot in za_smeti:
            try:
                prej = _odtis(pot)
                if (os.path.islink(pot) or not os.path.isfile(pot) or any(os.path.exists(o) and os.path.samefile(pot, o) for o in ostanejo)
                        or _zgoscena(pot, ustavi) != izvod or _odtis(ostane) != odtis or _odtis(pot) != prej):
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
