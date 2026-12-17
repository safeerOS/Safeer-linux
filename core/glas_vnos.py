"""Splosen sloj glasovnega vnosa: prepoznava govora (core/os_govor.py, na tem racunalniku) -> en izid za klicatelja.

Lastnik 17. 12. 2026: mikrofon v naslovni vrstici brskalnika Safeer OS; isti sloj je podlaga za ukaze Lini prek glasu.
Izidi so enaki kot na Androidu (GlasPravila): besedilo, preklic (tiho), ni_razumel, omrezje, mikrofon, napaka -
nikoli tisina. Kaj besedilo pomeni (naslov, iskanje ali ukaz), odloci klicatelj po kretnji uporabnika, ne ta sloj.
Brez Line ta sloj dela enako (lastnik 17. 12. 2026: »ce uporabnik nima namescene line se uporabi sedanja resitev«)."""
from typing import Callable, Optional

#: Dogodki os_govor, ki niso koncni izid (stanje prikaza).
VMESNI = frozenset({"poslusam", "prepoznavam", "raven", "delno", "namescam", "namesceno"})
#: Kljuc besedila (prevodi klicatelja) za izide, ki jih uporabnik mora videti.
SPOROCILA = {"ni_razumel": "glas_ni_razumel", "omrezje": "glas_omrezje", "mikrofon": "glas_mikrofon",
             "napaka": "glas_napaka"}


def izid(vrsta: str, podatki: Optional[dict] = None) -> Optional[dict]:
    """Dogodek os_govor -> {"izid", "besedilo"} ali None (vmesni dogodek). Neznan dogodek je napaka, ne tisina."""
    podatki = podatki or {}
    if vrsta in VMESNI:
        return None
    if vrsta == "besedilo":
        besedilo = str(podatki.get("besedilo") or "").strip()
        return {"izid": "besedilo" if besedilo else "ni_razumel", "besedilo": besedilo}
    if vrsta == "tisina":
        return {"izid": "ni_razumel", "besedilo": ""}
    if vrsta == "preklicano":
        return {"izid": "preklic", "besedilo": ""}
    if vrsta == "napaka":
        razlog = podatki.get("razlog")
        koncni = {"preklicano": "preklic", "mikrofon": "mikrofon", "prenos": "omrezje"}.get(razlog, "napaka")
        return {"izid": koncni, "besedilo": ""}
    return {"izid": "napaka", "besedilo": ""}


def sporocilo(koncni: str) -> Optional[str]:
    """Kljuc besedila za prikaz ali None (besedilo gre klicatelju, preklic je tih)."""
    return SPOROCILA.get(koncni)


class GlasVnos:
    """Ena seja mikrofona za enega klicatelja. `ob_izidu(izid)` dobi natanko en izid na sejo; `ob_stanju(s)` dobi
    "poslusam", "prepoznavam", "namescam" ali "" (za gumb). Klici pridejo iz niti govora: klicatelj jih prestavi na
    svojo nit (GLib.idle_add)."""

    def __init__(self, govor, jezik: Callable[[], str], ob_izidu: Callable[[dict], None],
                 ob_stanju: Optional[Callable[[str], None]] = None) -> None:
        self.govor, self.jezik, self.ob_izidu = govor, jezik, ob_izidu
        self.ob_stanju = ob_stanju or (lambda s: None)
        self.stanje = ""
        self._nato_poslusaj = True       # po prenosu takoj poslusaj; skrij() to preklice

    def _nastavi(self, s: str) -> None:
        if s != self.stanje:
            self.stanje = s
            self.ob_stanju(s)

    def _dogodek(self, vrsta: str, podatki: dict) -> None:
        if vrsta in ("poslusam", "prepoznavam", "namescam"):
            self._nastavi(vrsta)
        if vrsta == "namesceno":
            self._nastavi("")
            if self._nato_poslusaj:
                self._poslusaj()
            return
        koncni = izid(vrsta, podatki)
        if koncni is not None:
            self._nastavi("")
            self.ob_izidu(koncni)

    def _poslusaj(self) -> str:
        self._nastavi("poslusam")      # pred zagonom: nit govora lahko konca, se preden se klic vrne
        if not self.govor.poslusaj(self.jezik(), self._dogodek):
            self._nastavi("")
            self.ob_izidu({"izid": "napaka", "besedilo": ""})
            return "napaka"
        return "poslusam"

    def zacni(self) -> str:
        """Klik na mikrofon: "poslusam", "ustavljam" (drugi klik), "potrebna_namestitev" (klicatelj vprasa za prenos,
        velikost_prenosa), "namescam_drugje" (prenos je zacel drug del Safeer OS), "ni_podprto" ali "napaka". Prenos se nikoli ne zacne brez namesti()."""
        if self.stanje == "poslusam":
            self.govor.ustavi()
            return "ustavljam"
        if self.stanje in ("prepoznavam", "namescam"):
            self._nato_poslusaj = True
            return self.stanje
        s = self.govor.stanje()
        if s.get("namescam"):
            return "namescam_drugje"
        if not s.get("podprto"):
            self.ob_izidu({"izid": "napaka", "besedilo": ""})
            return "ni_podprto"
        if not s.get("namesceno"):
            return "potrebna_namestitev"
        return self._poslusaj()

    def preklici(self) -> None:
        """Esc: konec brez besedila (izid preklic, tih)."""
        self.govor.preklici()

    def skrij(self) -> None:
        """Gumb ni vec viden: mikrofon se ustavi in se po koncu prenosa ne odpre sam (prenos tece naprej)."""
        self._nato_poslusaj = False
        if self.stanje in ("poslusam", "prepoznavam"):
            self.govor.preklici()

    def velikost_prenosa(self) -> int:
        return int(self.govor.stanje().get("prenos") or 0)

    def namesti(self) -> str:
        """Po uporabnikovi potrditvi: prenos programa in modela, nato poslusanje. "namescam", "namescam_drugje" (med
        vprasanjem ga je zacel drug del; njegovih dogodkov ne dobimo) ali "napaka"."""
        if self.govor.stanje().get("namescam"):
            return "namescam_drugje"
        self._nato_poslusaj = True
        self._nastavi("namescam")        # pred zagonom: nit prenosa lahko konca, se preden se klic vrne
        if self.govor.namesti(self._dogodek):
            return "namescam"
        self._nastavi("")
        self.ob_izidu({"izid": "omrezje", "besedilo": ""})
        return "napaka"
