"""Skrita okna razdelkov Safeer OS: pogled WebKit (in njegov spletni proces) se po mirovanju sprosti.

Zaprto okno razdelka se samo skrije, pogled pa je do tedaj zivel do konca seje (meritev 12. 12. 2026: 4 spletni procesi,
193 MiB PSS po 8 dneh). Ta razred hrani samo cas skritja in odloca, kateri pari so za sprostitev; GTK in WebKit se ga ne tikata."""
import time

MEJA_S = 600           # 10 min skritega okna
# Razdelki, ki jih ne sprostimo: Sporocila nosijo vdelane kanale (plasti so vezane na pogled), Zapiski imajo
# besedilo, za katero Python ne ve, ali je shranjeno. Brez varnega znamenja stanja ostaneta skrita, kot doslej.
ZADRZANI = frozenset({"sporocila", "zapiski"})


class SkritiPogledi:
    def __init__(self, meja_s: float = MEJA_S, ura=time.monotonic, zadrzani=ZADRZANI) -> None:
        self.meja_s, self._ura, self._zadrzani = meja_s, ura, frozenset(zadrzani)
        self._od: dict = {}

    def skrij(self, ime: str) -> None:
        self._od[ime] = self._ura()

    def pokazi(self, ime: str) -> None:
        self._od.pop(ime, None)

    def za_sprostitev(self, zadrzi=lambda _ime: False) -> list:
        """Imena skritih parov, ki so skriti vsaj meja_s in jih ne zadrzi ne seznam ne zadrzi(ime)."""
        zdaj = self._ura()
        return [ime for ime, od in self._od.items()
                if zdaj - od >= self.meja_s and ime not in self._zadrzani and not zadrzi(ime)]

    def pozabi(self, ime: str) -> None:
        self._od.pop(ime, None)
