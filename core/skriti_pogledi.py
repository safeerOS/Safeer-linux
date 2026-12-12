"""Skrita okna razdelkov Safeer OS: pogled WebKit (in njegov spletni proces) se po mirovanju sprosti.

Zaprto okno razdelka se samo skrije, pogled pa je do tedaj zivel do konca seje (meritev 12. 12. 2026: 4 spletni procesi,
193 MiB PSS po 8 dneh). Ta razred hrani samo cas skritja in odloca, kateri pari so za sprostitev; GTK in WebKit se ga ne tikata."""
import time

MEJA_S = 600           # 10 min skritega okna
# Imena, ki se ne sprostijo nikoli (privzeto nobeno): stanje strani presoja gostitelj s pogojem zadrzi (safeer_os._skrit_zadrzan).
ZADRZANI: frozenset = frozenset()


class SkritiPogledi:
    def __init__(self, meja_s: float = MEJA_S, ura=time.monotonic, zadrzani=ZADRZANI) -> None:
        self.meja_s, self._ura, self._zadrzani = meja_s, ura, frozenset(zadrzani)
        self._od: dict = {}

    def skrij(self, ime: str) -> None:
        self._od[ime] = self._ura()

    def pokazi(self, ime: str) -> None:
        self._od.pop(ime, None)

    def za_sprostitev(self, zadrzi=lambda _ime: False) -> list:
        """Imena skritih parov, ki so skriti vsaj meja_s in jih ne zadrzi ne seznam ne zadrzi(ime). Zadrzan par dobi nov
        cas skritja: mirovanje se steje od trenutka, ko ga nic vec ne zadrzuje (pregled agy 12. 12. 2026, najdba 6)."""
        zdaj = self._ura()
        izid = []
        for ime, od in list(self._od.items()):
            if ime in self._zadrzani or zadrzi(ime):      # zadrzan ze pred mejo: cas se osvezi sproti
                self._od[ime] = zdaj
                continue
            if zdaj - od < self.meja_s:
                continue
            izid.append(ime)
        return izid

    def pozabi(self, ime: str) -> None:
        self._od.pop(ime, None)
