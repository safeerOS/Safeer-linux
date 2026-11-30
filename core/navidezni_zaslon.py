"""Navidezni (podaljsani) zaslon prek evdi (upstream DisplayLink/evdi 1.15.1), brez MOK kljuca (Secure Boot izklopljen).

Zakaj tak vrstni red: 29. 11. 2026 je na testnem racunalniku nenadna odstranitev navideznega monitorja
(odjemalec ustavljen, monitor se je v X se vedno vodil) zamrznila Cinnamon. Zato VEDNO najprej `xrandr --output X --off`,
sele nato ustavimo odjemalca, in sele nato odstranimo napravo.

Root ni potreben ob vsaki rabi: modul se nalozi ob namestitvi/zagonu (modules-load.d), pisanje v /sys/devices/evdi/add
in remove_all pa odobri pravilo udev (skupina uporabnika). Ta datoteka ne zahteva gesla in ne odpira pogovornih oken.
"""
from __future__ import annotations

import os
import subprocess
import time
from typing import Callable, List, Optional

SYS_EVDI = "/sys/devices/evdi"
SYS_ADD = SYS_EVDI + "/add"
SYS_REMOVE_ALL = SYS_EVDI + "/remove_all"
CAKAJ_MONITOR_S = 8.0


def modul_nalozen(pot: str = SYS_EVDI) -> bool:
    return os.path.isdir(pot)


def _pisi(pot: str, vrednost: str) -> bool:
    try:
        with open(pot, "w", encoding="ascii") as f:
            f.write(vrednost)
        return True
    except OSError:
        return False


def _zazeni(ukaz: List[str]) -> str:
    r = subprocess.run(ukaz, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
    return r.stdout


def izhodi_xrandr(zazeni: Callable[[List[str]], str] = _zazeni) -> List[str]:
    """Imena izhodov (povezanih) iz `xrandr --current`."""
    imena = []
    for vrstica in zazeni(["xrandr", "--current"]).splitlines():
        deli = vrstica.split()
        if len(deli) >= 2 and deli[1] == "connected":
            imena.append(deli[0])
    return imena


def nov_izhod(prej: List[str], potem: List[str]) -> Optional[str]:
    """Izhod, ki je po dodajanju naprave nastal (virtualni monitor); None, ce ga ni."""
    novi = [i for i in potem if i not in prej]
    return novi[0] if len(novi) == 1 else None


def varno_izklopi(izhod: str, zazeni: Callable[[List[str]], str] = _zazeni) -> None:
    """Izklopi monitor PRED ustavitvijo odjemalca (sicer se namizje zamrzne)."""
    if izhod and izhod.replace("-", "").replace(".", "").replace("_", "").isalnum():
        zazeni(["xrandr", "--output", izhod, "--off"])


class NavideznZaslon:
    """Zivljenje enega navideznega monitorja: dodaj -> odjemalec -> (prenos) -> izklopi -> ustavi -> odstrani."""

    def __init__(self, odjemalec: List[str], zazeni: Callable[[List[str]], str] = _zazeni,
                 pisi: Callable[[str, str], bool] = _pisi, spi: Callable[[float], None] = time.sleep,
                 cwd: Optional[str] = None):
        self._odjemalec_ukaz = odjemalec
        self._zazeni = zazeni
        self._pisi = pisi
        self._spi = spi
        self._cwd = cwd
        self.proces: Optional[subprocess.Popen] = None
        self.izhod: Optional[str] = None

    def zacni(self) -> Optional[str]:
        """Vrne ime novega izhoda ali None (modul ni naložen / ni pravic / monitor se ni pojavil)."""
        if not modul_nalozen():
            return None
        prej = izhodi_xrandr(self._zazeni)
        if not self._pisi(SYS_ADD, "1"):
            return None
        self.proces = subprocess.Popen(self._odjemalec_ukaz, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=self._cwd)
        konec = time.monotonic() + CAKAJ_MONITOR_S
        while time.monotonic() < konec:
            self._spi(0.5)
            self.izhod = nov_izhod(prej, izhodi_xrandr(self._zazeni))
            if self.izhod:
                return self.izhod
        self.ustavi()
        return None

    def ustavi(self) -> None:
        # 1) monitor ven iz X, 2) sele nato odjemalec, 3) sele nato naprava
        if self.izhod:
            varno_izklopi(self.izhod, self._zazeni)
            self._spi(1.0)
        if self.proces is not None:
            self.proces.terminate()
            try:
                self.proces.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proces.kill()
            self.proces = None
        # Naprave odstranimo samo, ce je ta primerek res naredil izhod: sicer bi remove_all podrl monitor, ki ga drzi
        # drug proces (29. 11. 2026: preizkusna skripta je ugasnila razsirjeni zaslon uporabnika).
        if self.izhod:
            self._pisi(SYS_REMOVE_ALL, "1")
        self.izhod = None
