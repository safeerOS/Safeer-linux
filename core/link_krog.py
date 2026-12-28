"""Krog zaupanja Safeer Linka na racunalniku (Safeer Control / brskalnik za Linux).

Isti zapis in ista pravila kot na Androidu (tv-browser-2, cast/KrogZaupanja.kt): vsaka naprava ima svoj
kljuc, krog je seznam javnih kljucev vseh seznanjenih naprav in ga hrani vsaka naprava. Kdorkoli iz
kroga je lahko hub; hub preveri podpis naprave, ne zetona.

Kljuc naprave je kljuc EC P-256, ki ga Control ze dela za svoje TLS potrdilo (core/link_datoteke.py,
`zagotovi_potrdilo`). Podpisujemo prek core.link_kripto (cryptography, openssl le rezerva).

Zapis kroga (samo objekti, brez seznamov - tako ga bere tudi JsonLahki na Androidu):
  {"v": 1,
   "clani": {"<id>": {"kljuc": "<base64 SPKI DER>", "ime": "...", "platforma": "linux",
                      "dodano": 1758300000.0, "dodal": "<id>"}},
   "umiki": {"<id>": {"umaknjeno": 1758300000.0, "umaknil": "<id>"}},
   "umikiPrej": {isti zapis: zadnji umik naprave, ki je bila medtem vrnjena; polja ni, ce takih naprav ni},
   "odstranitve": {"<id>": {"<podpisnik>": {"umaknjeno": 1758300000.0, "podpis": "..."}}},   # se druge, ki jih zgoraj ni
   "vrnitve": {"<id>": {"<podpisnik>": {"kljuc": "...", "platforma": "tv", "dodano": 1758300000.0, "podpis": "..."}}}}
                                                  # dokazi, da je odstranjeno napravo vrnil poln dostop; samo, ce jih `clani` ne kazejo

Zdruzevanje je deterministicno: unija clanov po id (novejsi zapis zmaga), umik ima prednost pred
vnosom, ki je starejsi od njega; vnos, novejsi od umika, napravo vrne.
"""
from __future__ import annotations

import contextlib
import base64
import functools
import hashlib
import json
import math
import os
import subprocess
import threading
import time
import weakref
from typing import Callable, Dict, Optional, Tuple


def _mapa_nastavitev() -> str:
    from core import link_hub  # pozno: link_hub uvaza ta modul
    return link_hub.NASTAVITVE_MAPA


def _pot_kroga() -> str:
    return os.path.join(_mapa_nastavitev(), "krog.json")


# ------------------------------------------------------------------ kljuc naprave

def _pot_kljuca() -> str:
    from core import link_datoteke
    kljuc, _potrdilo, _odtis = link_datoteke.zagotovi_potrdilo()
    return kljuc


_javni: Optional[str] = None
_zaklep = threading.Lock()
#: Svoj zaklep: krog pod svojim zaklepom vprasa za kljuc, pozabi_krog pa pod _zaklep za krog (smrtni objem).
_zaklep_kljuca = threading.Lock()


def javni_kljuc_b64() -> str:
    """Javni kljuc te naprave, base64 zapisa SubjectPublicKeyInfo (DER)."""
    global _javni
    with _zaklep_kljuca:
        if _javni:
            return _javni
        from core import link_kripto
        der = link_kripto.javni_kljuc_der(_pot_kljuca())
        _javni = base64.b64encode(der).decode("ascii")
        return _javni


def podpisi(podatki: bytes) -> str:
    """Podpis SHA256withECDSA (DER), base64 - isto kot HubTls.podpisi na Androidu."""
    from core import link_kripto
    return base64.b64encode(link_kripto.podpisi(_pot_kljuca(), podatki)).decode("ascii")


def podatki_dokaza(odtis: str, vezava: str, device_id: str) -> bytes:
    return ("safeer-link-pair\n%s\n%s\n%s" % (odtis.lower(), vezava, device_id)).encode("utf-8")


def dokaz_kljuca(odtis: str, vezava: str, device_id: str) -> dict:
    """{"pubkey", "proof"} za zahtevo seznanitve: naprava dokaze zasebni kljuc (kot HubPairing.dokazKljuca na Androidu).
    `vezava`: pair_id, qr_id, secret_sha256 ali zeton - dokaz velja samo za to seznanitev pri srediscu s tem potrdilom."""
    try:
        return {"pubkey": javni_kljuc_b64(), "proof": podpisi(podatki_dokaza(odtis, vezava, device_id))}
    except Exception as e:  # noqa: BLE001 - brez kljuca seznanitev tece kot doslej
        print("[SafeerKrog] dokaza kljuca ni bilo mogoce narediti: %s" % type(e).__name__, flush=True)
        return {}


def dokazan_kljuc(odtis: str, vezava: str, device_id: str, kljuc_b64: str, dokaz: str) -> bool:
    """Ali je naprava z id-jem iz kljuca dokazala prav ta kljuc."""
    try:
        return je_id_iz_kljuca(device_id) and id_iz_kljuca(kljuc_b64) == device_id[:DOLZINA_ID_IZ_KLJUCA] \
            and preveri_podpis(kljuc_b64, podatki_dokaza(odtis, vezava, device_id), dokaz)
    except Exception:  # noqa: BLE001 - neveljaven kljuc ni dokaz
        return False


def preveri_podpis(kljuc_b64: str, podatki: bytes, podpis_b64: str) -> bool:
    """Ali je `podpis_b64` res podpis `podatki` s tem javnim kljucem (SHA256withECDSA)?

    Rabi ga hub, ko preverja prijavo naprave iz kroga - doslej je racunalnik znal samo podpisati,
    ker ni bil nikoli hub. Isto orodje kot pri podpisovanju (core.link_kripto).
    Vsaka napaka pomeni False: neveljaven kljuc ali pokvarjen podpis nista izjema, ampak zavrnitev.
    """
    if not kljuc_b64 or not podpis_b64:
        return False
    try:
        der = base64.b64decode(kljuc_b64, validate=True)
        podpis = base64.b64decode(podpis_b64, validate=True)
    except Exception:
        return False
    if not podpis or not _veljaven_kljuc(kljuc_b64):
        return False
    from core import link_kripto
    return link_kripto.preveri(der, podatki, podpis)


def podatki_clana(device_id: str, kljuc: str, platforma: str, dodano: float, dodal: str) -> bytes:
    """Kar podpise naprava, ki v krog doda drugo napravo (KrogZaupanja.podatkiClana).

    Podpis je vezan na id, kljuc, platformo, cas in podpisnika, zato vnosa ni mogoce ne spremeniti
    ne prestaviti k drugemu clanu. Brez njega bi lahko vsak, ki krog posreduje (npr. rele), vanj
    podtaknil svoj kljuc - zato je podpis pogoj, kadar krog pride od naprave in ne od nasega huba.
    """
    return ("safeer-krog-clan-v1\n%s\n%s\n%s\n%.3f\n%s" % (device_id, kljuc, platforma or "", dodano, dodal or "")).encode("utf-8")


def podatki_umika(device_id: str, umaknjeno: float, umaknil: str) -> bytes:
    """Kar podpise naprava, ki clana umakne (KrogZaupanja.podatkiUmika)."""
    return ("safeer-krog-umik-v1\n%s\n%.3f\n%s" % (device_id, umaknjeno, umaknil or "")).encode("utf-8")


def podatki_za_podpis(odtis_huba: str, nonce: str, device_id: str) -> bytes:
    """Kar naprava podpise ob prijavi: vezano na odtis huba in enkratni izziv (HubUsmerjevalnik.podatkiZaPodpis)."""
    return f"safeer-link-auth\n{(odtis_huba or '').lower()}\n{nonce}\n{device_id}".encode("utf-8")


def podatki_za_qr(odtis_huba: str, nonce: str, device_id: str, dejanje: str, qr_id: str) -> bytes:
    """Kar clan kroga podpise, ko brez zetona potrdi QR prijavo (`dejanje`: info ali approve). Skupni primeri:
    tests/skupni-primeri/link-qr-podpis.json."""
    return f"safeer-link-qr\n{(odtis_huba or '').lower()}\n{nonce}\n{device_id}\n{dejanje}\n{qr_id}".encode("utf-8")


@functools.lru_cache(maxsize=65536)
def id_iz_kljuca(kljuc_b64: str) -> str:
    """Id nove naprave iz javnega kljuca (KrogZaupanja.idIzKljuca): n- + 16 hex SHA-256.

    Zapomnjeno (cista funkcija kljuca): clan_za_id in kljuc_za_jedro jo klicejo za VSAKEGA clana kroga. Meritev
    18. 10. 2026, 1000 clanov: brez spomina 1,9 ms na iskanje (vsak trk neposredne poti, vsaka naprava v seznamu
    soseda - pri tisoc napravah ~2 s procesorja na seznam), s spominom 0,2 ms."""
    return "n-" + hashlib.sha256(base64.b64decode(kljuc_b64)).hexdigest()[:16]


DOLZINA_ID_IZ_KLJUCA = 18


#: Pripona programa za jedrom (`-control`, `-os` ...): samo te znake.
_PRIPONA_ID = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")
NAJVEC_ID = 128


def je_id_iz_kljuca(device_id: str) -> bool:
    """Ali je id izpeljan iz kljuca: `n-<16 hex>`, po zelji s pripono programa (`-control`, `-os` ...).

    Pripona sme imeti samo crke, stevke, piko, podcrtaj in vezaj. Id z drugimi znaki (presledek, prelom vrstice ...)
    NI id iz kljuca in kljuca po jedru ne dobi: z njim je sredisce sejo zascite ene naprave prevezalo na drugo (drugi
    neodvisni pregled, 7. 10. 2026)."""
    if not isinstance(device_id, str) or not (DOLZINA_ID_IZ_KLJUCA <= len(device_id) <= NAJVEC_ID):
        return False
    if not device_id.startswith("n-") or any(z not in "0123456789abcdef" for z in device_id[2:DOLZINA_ID_IZ_KLJUCA]):
        return False
    if len(device_id) == DOLZINA_ID_IZ_KLJUCA:
        return True
    return device_id[DOLZINA_ID_IZ_KLJUCA] == "-" and all(z in _PRIPONA_ID for z in device_id[DOLZINA_ID_IZ_KLJUCA + 1:])


# ------------------------------------------------------------------ krog

def _veljaven_kljuc(b64: str) -> bool:
    try:
        der = base64.b64decode(b64, validate=True)
    except Exception:
        return False
    # SPKI za P-256 (nestisnjena tocka) ima 91 bajtov; dovolimo razumen razpon, ne nesmisla.
    # Samo obicajni zapis base64: isti kljuc kot drug niz bi obsel vse primerjave kljucev (KrogZaupanja.dekodirajKljuc).
    return 60 <= len(der) <= 200 and der[:1] == b"\x30" and base64.b64encode(der).decode("ascii") == b64


#: Clan, ki ga ni bilo toliko dni, se umakne iz kroga (pospravi); stiki se na disk zapisejo najvec vsakih 10 min.
DNI_BREZ_STIKA = 90
STIKI_ZAPIS_S = 600.0

#: Stevec sprememb clanov in umikov v tem procesu. Krog spreminja tudi odjemalec Linka mimo sredisca (trust.update
#: drugega sredisca, odjava); sredisce na stevec caka (pocakaj_spremembo) in umik uveljavi v delcku sekunde - prej
#: sele ob pospravljanju na 10 minut (pregled 19. 10. 2026). Pogoj ima svoj zaklep: krog ga vzame znotraj svojega,
#: cakajoci nikoli obratno (vrstni red zaklepov krog -> stevec).
_sprememba = threading.Condition(threading.Lock())
_stevec = 0


#: Sredisca tega programa (nastavi_zaseden), sibke reference.
_zasedeni_klici: list = []


def nastavi_zaseden(klic: Callable[[str, str], bool]) -> None:
    """`klic(id, kljuc)`, poklican brez zaklepa kroga: ali ima id nas zeton, vezan na drug kljuc ali na nobenega."""
    _zasedeni_klici[:] = [r for r in _zasedeni_klici if r() is not None] + [weakref.WeakMethod(klic)]


def _zasedeni_od(vnosi: list) -> set:
    """Id-ji iz `vnosi` [(id, kljuc)], ki imajo nas zeton, vezan na drug kljuc ali na nobenega."""
    klici = [k for k in (r() for r in list(_zasedeni_klici)) if k is not None]
    if klici or not vnosi:
        return {i for i, kljuc in vnosi if any(k(i, kljuc) for k in klici)}
    # Sredisce tece v drugem programu tega racunalnika: isti krog, zetoni so na disku (link_hub_streznik.Hub._shrani_zetone),
    # 86400 = njegov ZETON_VELJA_S (uvoz bi bil krozen).
    try:
        with open(os.path.join(_mapa_nastavitev(), "hub-zetoni.json"), encoding="utf-8") as d:
            zetoni = [v for v in json.load(d).values() if isinstance(v, list) and len(v) > 2]
    except FileNotFoundError:
        return set()
    except (OSError, ValueError, AttributeError):
        return {i for i, _ in vnosi}            # ne vemo, kdo ima zeton: odloci podpis naprave s polnim dostopom
    zivi = {(str(v[0]), str(v[5] or "") if len(v) > 5 else "") for v in zetoni if (_cas(v[2]) or 0.0) > time.time() - 86400}
    return {i for i, kljuc in vnosi if any(z == i and k != kljuc for z, k in zivi)}


def _vnosi(tuj: dict, polje: str) -> Dict[str, dict]:
    """Vnosi polja prejetega kroga brez pokvarjenih: vsak mora biti zapis, ki ga lahko podpisemo in shranimo (UTF-8)."""
    def cist(i, v) -> bool:
        try:
            return isinstance(v, dict) and bool(json.dumps([i, v], ensure_ascii=False).encode("utf-8"))
        except (ValueError, TypeError, RecursionError):
            return False
    vnosi = tuj.get(polje)
    return {i: v for i, v in vnosi.items() if cist(i, v)} if isinstance(vnosi, dict) else {}


def _cisto_ime(ime) -> str:
    """Ime, ki ga je mogoce shraniti in poslati: en sam znak, ki ni UTF-8, bi ustavil zapis celega kroga."""
    return str(ime or "").encode("utf-8", "ignore").decode("utf-8").strip()[:64]


def _odstranitve(tuj: dict) -> list:
    """Polje `odstranitve` {id: {podpisnik: {umaknjeno, podpis}}} kot pari (id, umik); pokvarjenih zapisov ni."""
    return [(i, dict(u, umaknil=kdo)) for i, po in _vnosi(tuj, "odstranitve").items() for kdo, u in po.items() if isinstance(u, dict)]


def _vrnitve(tuj: dict) -> list:
    """Polje `vrnitve` {id: {podpisnik: {kljuc, platforma, dodano, podpis}}} kot vnosi clanov; pokvarjenih in prihodnjih ni."""
    vnosi = []
    for i, po in _vnosi(tuj, "vrnitve").items():
        for kdo, c in po.items():
            if not isinstance(c, dict):
                continue
            dodano, kljuc = _cas(c.get("dodano")), str(c.get("kljuc") or "")
            if (dodano is not None and dodano <= time.time() + PRIHODNOST_S and c.get("podpis") and _veljaven_kljuc(kljuc)
                    and (not je_id_iz_kljuca(i) or id_iz_kljuca(kljuc) == i[:DOLZINA_ID_IZ_KLJUCA])):
                vnosi.append({"id": i, "kljuc": kljuc, "platforma": str(c.get("platforma") or ""), "dodano": dodano, "dodal": kdo,
                              "podpis": str(c["podpis"])})
    return vnosi


def _ob_spremembi() -> None:
    global _stevec
    with _sprememba:
        _stevec += 1
        _sprememba.notify_all()


def razlicica() -> int:
    """Stevec sprememb kroga v tem procesu (vsaka sprememba clanov ali umikov ga poveca)."""
    with _sprememba:
        return _stevec


def pocakaj_spremembo(videna: int, rok_s: float) -> int:
    """Caka, da stevec ni vec `videna` (ali do roka ali do zbudi()); vrne trenutni stevec."""
    with _sprememba:
        if _stevec == videna and rok_s > 0:
            _sprememba.wait(rok_s)
        return _stevec


def zbudi() -> None:
    """Zbudi cakajoce brez spremembe (sredisce se ustavlja)."""
    with _sprememba:
        _sprememba.notify_all()


# Ena trdna meja casa za vse poti (omrezje, lokalno, disk), neodvisna od ure naprave in pod 2**43, kjer je +0.001 se
# vecje stevilo. Umik ali ponovna seznanitev, ki bi jo presegla, se zavrne (umakni vrne False, seznanitev ne uspe).
NAJVEC_CAS = 1e12


#: Toliko sme biti v prihodnosti (ura, ki prehiteva) prejet vpis s podpisom navadnega clana ali umik same sebe. Android
#: zavrne vpis nad 300 s: po poznejsem umiku naprave tam ne bi bilo mogoce znova seznaniti.
PRIHODNOST_S = 299

#: Isti umik v zapisu druge naprave se zaradi zaokrozitve razlikuje za najvec 1 ms.
ODMEV_S = 0.0015


def _ms(x: float) -> int:
    """Cas v milisekundah, zaokrozen kot v zapisu na 3 decimalke (Android, Math.round)."""
    return math.floor(x * 1000 + 0.5)


def _za_podpis(cas: float) -> float:
    """Cel ms: pri pol milisekunde bi Android zaokrozil drugace in podpisa ne bi priznal. Enako kot _ms, zato vrstni red ostane."""
    return _ms(cas) / 1000


def _nizje(x: float) -> float:
    """Strogo pod [x] tudi po zapisu na 3 decimalke (Android KrogZaupanja.nizje)."""
    return min(math.nextafter(x, -math.inf), x - 0.001)


def _cas(v, meja: float = NAJVEC_CAS) -> Optional[float]:
    """Cas iz kroga: koncno stevilo med 0 in mejo, sicer None."""
    try:
        t = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return t if math.isfinite(t) and 0.0 <= t <= meja else None


class Krog:
    """Krog zaupanja te naprave; ob vsaki spremembi se zapise na disk (0600)."""

    def __init__(self, pot: Optional[str] = None) -> None:
        self.pot = pot
        self.clani: Dict[str, dict] = {}
        self.umiki: Dict[str, dict] = {}
        #: Zadnji znani umik naprave; vrnitev ga (za razliko od `umiki`) ne izbrise in gre s krogom naprej: naprava, ki je
        #: bila ob umiku ugasnjena, vidi samo koncni krog. O clanstvu NE odloca, razveljavi pa zetone in dovoljenja izpred umika.
        self.umiki_prej: Dict[str, dict] = {}
        #: Zadnji umik po napravi, ki ga je podpisala (id -> podpisnik), tudi lastna odjava: kdor zadnjemu podpisniku ne
        #: priznava polnega dostopa, bi sicer za prejsnjo, zanj veljavno odstranitev nikoli ne izvedel.
        self.odstranitve: Dict[str, Dict[str, dict]] = {}
        #: Zadnji vnos po napravi, ki ga je podpisala naprava s polnim dostopom (id -> podpisnik), polje `vrnitve`. Ko ga po odjavi
        #: prekrije vnos navadnega clana, je edini dokaz, da je odstranitev koncana.
        self.dokazi: Dict[str, Dict[str, dict]] = {}
        # Pravilo o vrnitvi (lastnik 27. 12. 2026, skupna tabela z Androidom). Samo krajevno: v datoteki, ne v json().
        #: Naprava (_naprava) -> cas zadnje odstranitve, ki je ni naredila sama, in `dodano` zadnjega vnosa, sprejetega s pravico.
        #: Dokler je odstranitev novejsa, napravo vrne samo naprava s polnim dostopom; lastna odjava je ne prekrije.
        self.odstranjeno: Dict[str, float] = {}
        self.vrnjeno: Dict[str, float] = {}
        #: Jedro -> cas zadnjega umika id-ja iz tega kljuca: velja za vse id-je naprave z zgodnejsim `dodano`.
        self.umik_kljuca: Dict[str, float] = {}
        #: »id@ms« -> umik, ki smo ga podpisali mi, a ni odstranitev (odjava brez podpisa naprave, 90 dni brez stika).
        self.odjave: Dict[str, float] = {}
        self._vrnitve_urejene = False
        self._krajevno_spremenjeno = False
        self._drzi_datoteko = False               # pod zaklepom kroga: zaklep datoteke ze drzi _izmenjava
        #: Zadnji stik s clanom (id -> cas): naprava se je prijavila, bila sosed ali na seznamu soseda.
        self.stiki: Dict[str, float] = {}
        self._stiki_zapisani = 0.0
        self._zaklep = threading.RLock()
        self._na_disku: Optional[tuple] = None    # odtis datoteke, ki smo jo nazadnje prebrali ali zapisali
        self._odjava = _oznaka_odjave(pot)        # pred branjem kroga
        if pot:
            self._preberi()
            self._preberi_stike()

    def _odtis_datoteke(self) -> Optional[tuple]:
        try:
            s = os.stat(self.pot or "")
            return s.st_ino, s.st_mtime_ns, s.st_size
        except OSError:
            return None

    def _preberi(self) -> None:
        """Datoteko kroga zdruzi v pomnilnik (zagon ali zapis drugega programa)."""
        nasi = {(i, u["umaknjeno"]) for umiki in (self.umiki_prej, self.umiki) for i, u in umiki.items()}
        nase = self._casi(self.clani, self.umiki_prej, self.umik_kljuca)
        self._na_disku = self._odtis_datoteke()
        videno: dict = {}
        try:
            with open(self.pot or "", "r", encoding="utf-8") as d:
                zapis = json.load(d)
            videno = zapis.get("videno") if isinstance(zapis.get("videno"), dict) else {}
            stranski = self._stranski_zapis()
            krajevno = self._preberi_krajevno(zapis.get("krajevno")), self._preberi_krajevno(stranski.get("krajevno"))
            self.zdruzi(zapis, shrani=False)
            self.zdruzi({p: stranski.get(p) for p in ("umikiPrej", "odstranitve", "vrnitve")}, shrani=False)
            # Sele zdaj: pri branju umikov lastniki starih id-jev se niso znani in odjava bi bila videti kot odstranitev.
            for i in self.umiki:
                self._zapomni_odstranitev(i, self.umiki[i])
            if not any(krajevno) and not self._vrnitve_urejene:
                # Prvi zagon s to razlicico: clani ostanejo; umaknjene je odstranil tisti, ki je umik podpisal.
                for c in self.clani.values():
                    if self._veljaven(c):
                        for n in (self._naprava(c["id"]), c["id"]):
                            self._povecaj(self.vrnjeno, n, c["dodano"])
            # Kaj je vedel program, ki je datoteko zapisal: starejsa razlicica o odstranitvah nicesar.
            vedel = zapis["krajevno"] if krajevno[0] else {}
            self._uveljavi_med_programi(nase, self._casi(
                _vnosi(zapis, "clani"), {**_vnosi(zapis, "umikiPrej"), **_vnosi(zapis, "umiki")}, vedel.get("umik_kljuca") or {}))
        except Exception:  # noqa: BLE001, S110 - pokvarjena ali tuja datoteka kroga ne sme ustaviti branja
            pass
        self._vrnitve_urejene = True
        # Umik z diska brez casa prejema (starejsa razlicica): umik iz prihodnosti velja od zdaj.
        zdaj = time.time()
        for umiki in (self.umiki_prej, self.umiki):
            for i, u in umiki.items():
                if (i, u["umaknjeno"]) not in nasi:
                    u["videno"] = min(_cas(videno.get(i)) or float(u["umaknjeno"]), zdaj)

    @staticmethod
    def _casi(clani: dict, umiki: dict, umik_kljuca: dict) -> Dict[str, Tuple[float, float]]:
        """Id clana -> (dodano, zadnji umik, ki zanj velja), kot ju pozna en program."""
        casi = {}
        for i, c in clani.items():
            dodano, kljuc = _cas(c.get("dodano")), str(c.get("kljuc") or "")
            if dodano is not None and _veljaven_kljuc(kljuc):
                casi[i] = (dodano, max(_cas((umiki.get(i) or {}).get("umaknjeno")) or 0.0,
                                       _cas(umik_kljuca.get(id_iz_kljuca(kljuc))) or 0.0))
        return casi

    def _uveljavi_med_programi(self, *programa) -> None:
        """Umik, za katerega je vedel samo en program, velja tudi za clana, ki ga ima drugi: sicer bi ga ta ob zapisu vrnil.
        Umika, ki sta ga poznala oba (tudi ob zagonu), ne presojamo znova, razen ce je odstranitev se odprta; odstranitve drugih imen
        istega kljuca (_odprta_za) tu ne stejejo, ker bi ze sprejetemu clanu vzele clanstvo. [programa]: _casi po programih."""
        spremenjeno = False
        for i, (dodano, ob) in self._casi(self.clani, self.umiki_prej, self.umik_kljuca).items():
            c = self.clani[i]
            if not self._veljaven(c):
                continue
            # Dokler je odstranitev naprave ali imena odprta, vnos brez pravice ne velja; nepotrjen ne preglasi umika, ki ga en program ni poznal.
            n = next((n for n in (self._naprava(i), i) if self._odprta_odstranitev(n)), None)
            if n or (dodano > self.vrnjeno.get(self._naprava(i), 0.0) + 0.0005 and not self._potrjen(c)
                     and any(p[i][0] >= ob and ob - p[i][1] >= ODMEV_S for p in programa if i in p)):
                # Vnos ostane: pove, cigav je id. Starejsega od odstranitve ne premikamo: visji cas bi mu razveljavil podpis.
                prej, c["dodano"] = c["dodano"], min(c["dodano"], _nizje(self.odstranjeno[n] if n else ob))
                spremenjeno = self._uveljavi_prej(i) or c["dodano"] != prej or spremenjeno
        if spremenjeno:
            _ob_spremembi()

    def _preberi_krajevno(self, zapis) -> bool:
        """Stanje vrnitev iz datoteke; False, ce ga v njej ni (zapis starejse razlicice)."""
        if not isinstance(zapis, dict):
            return False
        for polje in ("odstranjeno", "vrnjeno", "umik_kljuca", "odjave"):
            vnosi = zapis.get(polje)
            for i, v in vnosi.items() if isinstance(vnosi, dict) else ():
                if _cas(v) is not None:
                    self._povecaj(getattr(self, polje), i, float(v))
        return True

    def _pot_krajevnega(self) -> str:
        return (self.pot or "") + "-krajevno.json"

    def _stranski_zapis(self) -> dict:
        """Umiki, odstranitve in dokazi o vrnitvah v svoji datoteki: 1.0.149, ki med posodobitvijo se tece, jih iz datoteke kroga zavrze."""
        try:
            with open(self._pot_krajevnega(), "r", encoding="utf-8") as d:
                zapis = json.load(d)
            return zapis if isinstance(zapis, dict) else {}
        except (OSError, ValueError, RecursionError):
            return {}

    def _povecaj(self, kam: Dict[str, float], i: str, cas: float) -> None:
        if cas > kam.get(i, 0.0):
            kam[i] = cas
            self._krajevno_spremenjeno = True

    # -- stiki in pospravljanje

    def _pot_stikov(self) -> str:
        return (self.pot or "") + "-stiki.json"

    def _preberi_stike(self) -> None:
        try:
            with open(self._pot_stikov(), "r", encoding="utf-8") as d:
                self.stiki = {str(k): float(v) for k, v in (json.load(d) or {}).items()}
        except Exception:  # noqa: BLE001, S110 - pokvarjena datoteka stikov: prazni stiki
            self.stiki = {}

    def zabelezi_stik(self, idji, zdaj: Optional[float] = None) -> None:
        """Clan(i) se je/so oglasil(i): zapomnimo si cas (na disk najvec vsakih 10 min)."""
        zdaj = zdaj if zdaj is not None else time.time()
        with self._zaklep:
            for i in ([idji] if isinstance(idji, str) else list(idji or [])):
                if i and i in self.clani:
                    self.stiki[i] = zdaj
            if self.pot and zdaj - self._stiki_zapisani >= STIKI_ZAPIS_S:
                try:
                    from core import shramba_json
                    with shramba_json.zaklep(self.pot, 0.0) as drzi:      # zaseden: zapisemo ob naslednjem stiku
                        if drzi and self._osvezi():
                            self._stiki_zapisani = zdaj
                            with shramba_json.atomsko_odpri(self._pot_stikov()) as d:
                                json.dump(self.stiki, d)
                            if self._odjava not in (NEZNANA_OZNAKA, _oznaka_odjave(self.pot)):      # odjava zaklepa ni docakala
                                os.remove(self._pot_stikov())
                except Exception:
                    pass

    def zadnji_stik(self, device_id: str) -> float:
        """Zadnji stik z napravo (vsi id-ji z istim kljucem stejejo): najvec od stika, vpisa in imenovanja."""
        c = self.clani.get(device_id)
        if not c:
            return 0.0
        kljuc = c.get("kljuc")
        with self._zaklep:
            sorodniki = [x for x in self.clani.values() if x.get("kljuc") == kljuc] if kljuc else [c]
            return max([self.stiki.get(x["id"], 0.0) for x in sorodniki] +
                       [float(x.get("dodano") or 0.0) for x in sorodniki] +
                       [float(x.get("imenovano") or 0.0) for x in sorodniki])

    def pospravi(self, kdo: str, zdaj: Optional[float] = None, meja_s: float = DNI_BREZ_STIKA * 86400.0) -> list:
        """Umakne clane, ki jih ni bilo vec kot [meja_s] (privzeto 90 dni): stare identitete naprav po ponovni
        namestitvi (nov kljuc) bi sicer ostale v krogu za vedno. Naprava z istim kljucem kot kateri koli zivi clan
        ostane; nase naprave ne umikamo. Vrne umaknjene id-je; umik podpisemo; drugje velja, kjer imamo
        poln dostop, sicer napravo pospravi vsaka sama."""
        zdaj = zdaj if zdaj is not None else time.time()
        umaknjeni = []
        with self._zaklep:
            # Ce MI nismo videli nikogar zadnjih 7 dni (racunalnik je bil ugasnjen), smo bili odsotni mi, ne oni.
            if not self.stiki or zdaj - max(self.stiki.values()) > 7 * 86400.0:
                return []
            kandidati = [c for c in self.clani.values() if self._veljaven(c) and not self._smo_mi(c["id"])]
        for c in kandidati:
            if zdaj - self.zadnji_stik(c["id"]) <= meja_s:
                continue
            if self.umakni(c["id"], kdo, zdaj, odjava=True):
                umaknjeni.append(c["id"])
        return umaknjeni

    # -- branje

    def _veljaven(self, c: dict) -> bool:
        u = self.umiki.get(c["id"])
        if u and u["umaknjeno"] > c["dodano"]:
            return False
        return not self.umik_kljuca or _ms(self.umik_kljuca.get(id_iz_kljuca(c["kljuc"]), 0.0)) <= _ms(c["dodano"])

    def clan(self, device_id: str) -> Optional[dict]:
        with self._zaklep:
            c = self.clani.get(device_id)
            return dict(c) if c and self._veljaven(c) else None

    def vnos_z_podpisom(self, device_id: str) -> Optional[Tuple[str, bool]]:
        """Isto kot KrogZaupanja.vnosZPodpisom: (dodal, podpisan) za veljavnega clana ali None, ce clana ni ali je umaknjen.

        `podpisan` = vnos je res podpisal clan `dodal` (ki je v krogu in ni umaknjen); preveri se samo podpis, ki ga
        preveri kljuc porocevalca. Za »porocitev« polnega dostopa (link_dostop.poroceno)."""
        with self._zaklep:
            c = self.clan_za_id(device_id)
            if not c:
                return None
            dodal = str(c.get("dodal") or "")
            podpis = str(c.get("podpis") or "")
            if not podpis or not dodal:
                return dodal, False
            porocevalec = self.clan_za_id(dodal)
            if not porocevalec:
                return dodal, False
            ok = preveri_podpis(str(porocevalec.get("kljuc") or ""),
                                podatki_clana(c["id"], c["kljuc"], c.get("platforma", ""), float(c["dodano"]), dodal), podpis)
            return dodal, ok

    def je_clan(self, device_id: str) -> bool:
        return self.clan(device_id) is not None

    def clan_za_id(self, device_id: str) -> Optional[dict]:
        """Clan za id, tudi ce je id iz kljuca (n-...) in je ta kljuc v krogu pod drugim (starim) id-jem.

        Isto kot KrogZaupanja.clanZaId: id iz kljuca dokazuje isti kljuc, torej isto napravo.
        """
        c = self.clan(device_id)
        if c or not je_id_iz_kljuca(device_id):
            return c
        jedro = device_id[:DOLZINA_ID_IZ_KLJUCA]
        with self._zaklep:
            for i, c in self.clani.items():
                if self._veljaven(c) and id_iz_kljuca(c["kljuc"]) == jedro:
                    return dict(c)
        return None

    def kljuc_za_jedro(self, jedro: str) -> Optional[str]:
        """Javni kljuc veljavnega clana, ki da to jedro (`n-<16 hex>`), ali None. Isce po VSEH vnosih: oznaka iz kljuca
        je vezana na kljuc, zato ni pomembno, pod katero oznako je vpisan (naprava sama, sorodnik, stara oznaka) - in
        vnos z oznako tega jedra, a z drugim kljucem, pravega ne more zasenciti."""
        if not je_id_iz_kljuca(jedro) or len(jedro) != DOLZINA_ID_IZ_KLJUCA:
            return None
        with self._zaklep:
            for c in self.clani.values():
                try:
                    if self._veljaven(c) and c.get("kljuc") and id_iz_kljuca(c["kljuc"]) == jedro:
                        return str(c["kljuc"])
                except Exception:  # noqa: BLE001 - pokvarjen vnos preskocimo
                    continue
        return None

    def znani(self) -> Tuple[set, set]:
        """(jedra kljucev, id-ji) veljavnih clanov - za preverjanje DOLGEGA seznama naprav naenkrat: en prehod kroga
        namesto enega za vsako napravo (tisoc naprav, tisoc clanov: ~0,2 s z iskanjem po napravah)."""
        jedra, idji = set(), set()
        with self._zaklep:
            for i, c in self.clani.items():
                if not self._veljaven(c):
                    continue
                idji.add(i)
                try:
                    if c.get("kljuc"):
                        jedra.add(id_iz_kljuca(c["kljuc"]))
                except Exception:  # noqa: BLE001 - pokvarjen vnos preskocimo
                    continue
        return jedra, idji

    def je_umaknjen(self, device_id: str) -> bool:
        """Ali je naprava izrecno umaknjena iz kroga (nadgrobnik je novejsi od vpisa).

        Id iz kljuca (n-...) se ujema tudi s clanom pod starim id-jem z istim kljucem. Naprava, ki je
        krog sploh ne pozna, NI umaknjena - o njej odloca kdo drug (npr. seznanitev s hubom)."""
        if not device_id:
            return False
        with self._zaklep:
            u = self.umiki.get(device_id)
            c = self.clani.get(device_id)
            if u and (not c or u["umaknjeno"] > c["dodano"]):
                return True
            if c:
                return not self._veljaven(c)
            if not je_id_iz_kljuca(device_id):
                return False
            jedro = device_id[:DOLZINA_ID_IZ_KLJUCA]
            ujemanja = [c for c in self.clani.values() if id_iz_kljuca(c["kljuc"]) == jedro]
            return not any(self._veljaven(c) for c in ujemanja) and (bool(ujemanja) or self._umik_jedra(jedro))

    def _umik_jedra(self, jedro: str) -> bool:
        """Umik katerega koli id-ja s tem jedrom, tudi naprave, ki je v krogu nikoli nismo imeli."""
        return any(je_id_iz_kljuca(i) and i[:DOLZINA_ID_IZ_KLJUCA] == jedro for i in self.umiki)

    def _odprta_odstranitev(self, naprava: str) -> bool:
        return self.odstranjeno.get(naprava, 0.0) > self.vrnjeno.get(naprava, 0.0)

    def _odstranjena_imena(self, jedro: str) -> list:
        """Id-ji v krogu z istim kljucem. Starejse razlicice podpisejo samo umik imena: ob vrnitvi zato velja za vse id-je naprave.
        Ime lahko clan pripise tudi tuji napravi; ta clanstva ne izgubi, po odjavi pa jo vrne samo poln dostop."""
        return [i for i, c in self.clani.items() if i in self.odstranjeno and id_iz_kljuca(c["kljuc"]) == jedro]

    def _odprta_za(self, i: str, kljuc: str) -> bool:
        """Odprta odstranitev imena, naprave ali drugega imena iste naprave (skupno pravilo z Androidom: odprtaZa)."""
        jedro = id_iz_kljuca(kljuc)
        return (self._odprta_odstranitev(i) or self._odprta_odstranitev(jedro)
                or any(self._odprta_odstranitev(n) and self.odstranjeno[n] > self.vrnjeno.get(jedro, 0.0) for n in self._odstranjena_imena(jedro)))

    def _umiki_naprave(self, device_id: str, kljuc: str) -> list:
        """Znani umiki (umiki, umikiPrej) naprave s [kljuc]em pod katerim koli id-jem."""
        jedro = id_iz_kljuca(kljuc) if kljuc else self._naprava(device_id)
        return [(i, u) for umiki in (self.umiki, self.umiki_prej) for i, u in umiki.items()
                if i == device_id or self._naprava(i) == jedro]

    def _zadnji_umik(self, device_id: str, kljuc: str) -> float:
        return max((float(u["umaknjeno"]) for _i, u in self._umiki_naprave(device_id, kljuc)), default=0.0)

    def znani_umiki(self, device_id: str, kljuc: str) -> frozenset:
        """Vsi znani umiki naprave: vpis po tem primerja, ali je med njim prisel nov, tudi z zgodnejsim casom."""
        with self._zaklep:
            jedro = id_iz_kljuca(kljuc)
            podpisani = [(i, u) for i, po in self.odstranitve.items() if i == device_id or self._naprava(i) == jedro for u in po.values()]
            return frozenset((i, u["umaknil"], u["umaknjeno"]) for i, u in self._umiki_naprave(device_id, kljuc) + podpisani)

    def umaknjen_ob(self, device_id: str) -> Optional[float]:
        """Cas umika, ki za napravo velja zdaj (isto ujemanje kot je_umaknjen), ali None. Sredisce po njem loci zeton,
        izdan pred umikom (ne velja vec), od zetona nove seznanitve po umiku (velja, naprava se lahko vrne)."""
        if not device_id:
            return None
        with self._zaklep:
            c = self.clani.get(device_id)
            if not self.je_umaknjen(device_id):
                return None
            jedro = self._naprava(device_id)
            casi = [self.umik_kljuca.get(jedro, 0.0)] + [float(v["umaknjeno"]) for i, v in self.umiki.items()
                                                         if i == device_id or not c and self._naprava(i) == jedro]
            return max(casi) or None

    def vpis_po_umiku(self, device_id: str, kljuc: str = "") -> Optional[float]:
        """Najzgodnejsi `dodano`, s katerim nova seznanitev velja kljub znanim umikom te naprave (tudi preteklim, brez vnosa
        naprave), ali None. Umik je lahko postavila ura, ki prehiteva."""
        with self._zaklep:
            ob = self._zadnji_umik(device_id, kljuc)
        return _za_podpis(ob + 0.002) if ob else None

    def umaknjen_videno(self, device_id: str) -> Optional[float]:
        """Kdaj je ta proces (po SVOJI uri) prvic videl umik, ki za napravo velja zdaj, ali None.

        Cas umika (umaknjen_ob) postavi ura naprave, ki je umikala; sredisce pa z njim primerja cas izdaje zetona po
        svoji uri. Ura, ki prehiteva, je preklicala tudi novo seznanitev takoj po umiku, ura, ki zaostaja, pa je pustila
        veljati zetone iz razmika (pregled 19. 10. 2026). Umik z diska (ponovni zagon) velja od min(cas umika, zdaj)."""
        ob = self.umaknjen_ob(device_id)
        if ob is None:
            return None
        with self._zaklep:
            u = self.umiki.get(device_id)
            kandidati = [u] if u and u.get("umaknjeno") == ob else \
                [v for umiki in (self.umiki, self.umiki_prej) for v in umiki.values() if abs(v["umaknjeno"] - ob) < ODMEV_S]
            videno = [float(v["videno"]) for v in kandidati if v.get("videno") is not None]
        return max(videno) if videno else min(ob, time.time())

    def pretekli_umik(self, device_id: str) -> Optional[float]:
        """Kdaj (po nasi uri) smo izvedeli za umik, po katerem je bila naprava vrnjena, ali None: zetoni izpred tega casa ne
        veljajo, naprava se prijavi s podpisom."""
        with self._zaklep:
            if self.clan_za_id(device_id) is None:
                return None
            # Umik id-ja iz kljuca velja za vso napravo, umik starega id-ja samo zanj.
            jedro = self._naprava(device_id)
            casi = [float(u["videno"]) for i, u in self.umiki_prej.items()
                    if i == device_id or self._naprava(i) == jedro
                    and (je_id_iz_kljuca(i) or device_id not in self.clani and self.je_clan(i))]
            return max(casi) if casi else None

    def _zapomni_umik(self, i: str, umik: dict) -> bool:
        """False, ce ga ze poznamo (odmev je zaokrozen na 3 decimalke, tudi navzgor)."""
        prej = self.umiki_prej.get(i)
        if prej is not None and umik["umaknjeno"] - prej["umaknjeno"] < ODMEV_S:
            return False
        self.umiki_prej[i] = umik
        return True

    def _zapomni_odstranitev(self, i: str, umik: dict) -> bool:
        """Zapise umik po podpisniku; True, ce je to odstranitev (ne odjava), za katero se nismo vedeli."""
        kdo, ob = umik["umaknil"], float(umik["umaknjeno"])
        if umik.get("podpis"):
            po = self.odstranitve.setdefault(i, {})
            if kdo not in po or ob - po[kdo]["umaknjeno"] >= ODMEV_S:
                po[kdo] = {p: umik[p] for p in ("umaknjeno", "umaknil", "podpis")}
        n = self._odstranjen(i)
        if (self._naprava(kdo) == self._naprava(i) or ob - self.odstranjeno.get(n, 0.0) < ODMEV_S
                or any(k.rpartition("@")[0] == i and abs(v - ob) < ODMEV_S for k, v in self.odjave.items())):
            return False
        self._povecaj(self.odstranjeno, n, ob)
        return True

    @staticmethod
    def _odstranjen(i: str) -> str:
        """Pod cim vodimo odstranitev: id iz kljuca pomeni napravo, star id samo ime. Cigav je star id, ve tisti, ki odstranjuje, in
        umakne tudi id iz kljuca (umakni); iz vnosov clanov tega ne sklepamo, ker bi ga clan lahko pripisal drugi napravi."""
        return i[:DOLZINA_ID_IZ_KLJUCA] if je_id_iz_kljuca(i) else i

    def _zapomni_umik_kljuca(self, i: str, ob: float) -> None:
        if je_id_iz_kljuca(i):
            self._povecaj(self.umik_kljuca, self._naprava(i), ob)

    def _uveljavi_prej(self, i: str) -> bool:
        """Vnos, starejsi od umika, ki ga ze poznamo, je umaknjen tudi, ce je umik prisel pred njim; brez vnosa umik ostane
        kot spomin (poznejsi vnos je vrnitev). True, ce se je krog spremenil."""
        prej = self.umiki_prej.get(i)
        dodano = self.clani[i]["dodano"] if i in self.clani else 0.0
        if prej is None or _ms(dodano) >= _ms(prej["umaknjeno"]) or (self.umiki.get(i) or {}).get("umaknjeno", 0.0) >= prej["umaknjeno"]:
            return False
        self.umiki[i] = dict(prej)
        return True

    def _naprava(self, i: str) -> str:
        if je_id_iz_kljuca(i):
            return i[:DOLZINA_ID_IZ_KLJUCA]
        return id_iz_kljuca(self.clani[i]["kljuc"]) if i in self.clani else i

    def _zapomni_dokaz(self, c: dict) -> None:
        """[c]: vnos s preverjenim podpisom naprave s polnim dostopom."""
        po = self.dokazi.setdefault(c["id"], {})
        if c["dodano"] > (po.get(c["dodal"]) or {}).get("dodano", 0.0):
            po[c["dodal"]] = {p: c[p] for p in ("kljuc", "platforma", "dodano", "podpis")}
            self._krajevno_spremenjeno = True

    def _dokazi_naprej(self) -> dict:
        """Dokazi, ki koncajo znano odstranitev, prejemnik pa jih v `clani` ne vidi."""
        naprej: Dict[str, dict] = {}
        for i, po in sorted(self.dokazi.items()):
            v_krogu = self.clani.get(i) or {}
            for kdo, c in sorted(po.items()):
                jedro = id_iz_kljuca(c["kljuc"])
                od = max(self.odstranjeno.get(n, 0.0) for n in (i, jedro, *self._odstranjena_imena(jedro)))
                if 0.0 < od < c["dodano"] and (v_krogu.get("dodal"), v_krogu.get("dodano")) != (kdo, c["dodano"]):
                    naprej.setdefault(i, {})[kdo] = dict(c)
        return naprej

    def _druge_odstranitve(self) -> dict:
        """Podpisani umiki, ki jih v `umiki` in `umikiPrej` ni."""
        druge = {}
        for i, po in sorted(self.odstranitve.items()):
            zadnji = self.umiki.get(i) or self.umiki_prej.get(i) or {}
            vec = {kdo: {"umaknjeno": u["umaknjeno"], "podpis": u["podpis"]} for kdo, u in sorted(po.items())
                   if (kdo != zadnji.get("umaknil") or abs(u["umaknjeno"] - zadnji["umaknjeno"]) >= ODMEV_S)}
            if vec:
                druge[i] = vec
        return druge

    def stevilo(self) -> int:
        with self._zaklep:
            return sum(1 for c in self.clani.values() if self._veljaven(c))

    def json(self) -> dict:
        """Zapis kroga; clani in umiki po id, da je isti krog na vsaki napravi tudi isti zapis."""
        def zapis(umiki: Dict[str, dict]) -> dict:
            return {i: dict({"umaknjeno": u["umaknjeno"], "umaknil": u["umaknil"]},
                            **({"podpis": u["podpis"]} if u.get("podpis") else {})) for i, u in sorted(umiki.items())}
        with self._zaklep:
            vrnjeni = {i: u for i, u in self.umiki_prej.items() if i not in self.umiki}
            odstranitve, vrnitve = self._druge_odstranitve(), self._dokazi_naprej()
            return {
                "v": 1,
                "clani": {i: dict({"kljuc": c["kljuc"], "ime": c["ime"], "platforma": c["platforma"],
                                   "dodano": c["dodano"], "dodal": c["dodal"]},
                                  **({"imenovano": c["imenovano"]} if c.get("imenovano") else {}),
                                  **({"podpis": c["podpis"]} if c.get("podpis") else {}))
                            for i, c in sorted(self.clani.items())},
                "umiki": zapis(self.umiki),
                **({"umikiPrej": zapis(vrnjeni)} if vrnjeni else {}),
                **({"odstranitve": odstranitve} if odstranitve else {}),
                **({"vrnitve": vrnitve} if vrnitve else {}),
            }

    # -- pisanje

    def dodaj(self, device_id: str, kljuc: str, ime: str, platforma: str, dodal: str,
              dodano: Optional[float] = None, podpis: str = "", pogoj: Optional[Callable[[], bool]] = None) -> bool:
        if not device_id or not _veljaven_kljuc(kljuc):
            return False
        dodano = dodano if dodano is not None else time.time()
        if not podpis and self._smo_mi(dodal):
            # Vnos podpisemo s kljucem te naprave: tako ga druge naprave lahko preverijo tudi takrat,
            # ko krog ne pride od huba, ampak od naprave ali prek releja.
            dodano = _za_podpis(dodano)
            try:
                podpis = podpisi(podatki_clana(device_id, kljuc, platforma, dodano, dodal))
            except Exception:
                podpis = ""
        vnos = {"kljuc": kljuc, "ime": ime, "platforma": platforma, "dodano": dodano, "dodal": dodal}
        if podpis:
            vnos["podpis"] = podpis
        # Vpis naredi ta naprava sama (hub po preverjenem zetonu seznanitve): zanj ne velja preverba prejetih krogov.
        return self.zdruzi({"clani": {device_id: vnos}}, lokalno=True, pogoj=pogoj)

    def podpisi_lastne(self) -> list:
        """Podpise vnose, ki jih je dodala ta naprava, a so shranjeni brez podpisa (kot KrogZaupanja.podpisiLastne na
        Androidu). Brez podpisa jih sosedje v mesh zavrnejo: naprava, ki krog dobi na novo (ponovna namestitev, nova
        identiteta), takega clana ne spozna. Izmerjeno 21. 11. 2026: vnos glavnega id-ja tega racunalnika je bil brez
        podpisa - televizor z novo identiteto racunalnika ni videl, racunalnik pa je televizor videl. Vrne podpisane id-je."""
        podpisani = []
        try:
            nas = javni_kljuc_b64()
        except Exception:  # noqa: BLE001 - brez kljuca ne podpisemo nicesar
            return podpisani
        with self._izmenjava(True):
            for device_id, c in list(self.clani.items()):
                # Samo vnos z NASIM kljucem (izmerjeni primer: glavni id tega racunalnika). Polje »dodal« pride lahko od
                # huba ali soseda in ga ne preverimo: tujo napravo z »dodal« = nas id bi sicer podpisali z nasim kljucem
                # in sosedje bi jo sprejeli kot nas vnos (slepi pregled 22. 11. 2026, najdba 1).
                # Tudi id vnosa mora biti nas (jedro = id iz nasega kljuca): hub bi sicer poslal star id druge naprave
                # (npr. »tv-dnevna«) z nasim kljucem in nas »dodal«, mi bi ga podpisali, sosedje pa bi pravi napravi
                # prepisali kljuc z nasim (tedenski pregled 25. 11. 2026, S1).
                if not (je_id_iz_kljuca(device_id) and device_id[:DOLZINA_ID_IZ_KLJUCA] == id_iz_kljuca(nas)):
                    continue
                if c.get("podpis") or c.get("kljuc") != nas or not self._smo_mi(str(c.get("dodal") or "")):
                    continue
                # Shranjeni cas ostane: starejsega bi izrinil nepodpisani izvirnik vrstnika, novejsi bi preskocil umik.
                try:
                    podpis = podpisi(podatki_clana(device_id, c["kljuc"], c.get("platforma", ""), c["dodano"], c["dodal"]))
                except Exception:  # noqa: BLE001 - brez kljuca ali z nepopolnim vnosom ostane, kot je
                    continue
                if podpis:
                    c["podpis"] = podpis
                    podpisani.append(device_id)
            if podpisani:
                self._shrani()
        return podpisani

    def _smo_mi(self, device_id: str) -> bool:
        """Ali je ta id nasa naprava (isti kljuc)? Samo zase lahko podpisujemo."""
        if not device_id:
            return False
        try:
            nas = javni_kljuc_b64()
        except Exception:
            return False
        c = self.clani.get(device_id)
        if c and c.get("kljuc") == nas:
            return True
        return id_iz_kljuca(nas) == device_id[:DOLZINA_ID_IZ_KLJUCA]

    def umakni(self, device_id: str, kdo: str, ob: Optional[float] = None, odjava: bool = False) -> bool:
        """Umakne clana (nadgrobnik ostane, da umik preide na vse naprave). Naprava, ki je ni v
        krogu, ne spremeni nicesar - sicer bi vsak tuj id pustil nadgrobnik. [odjava]: pri nas to ni odstranitev."""
        with self._zaklep:
            c, prej = self.clani.get(device_id), self.umiki.get(device_id)
            # Id, ki je umaknjen samo z umikom sorodnega: svoj umik dobi tudi on, starejse razlicice sorodnih ne povezejo.
            if c is None or prej and prej["umaknjeno"] > c["dodano"]:
                return False
            c = dict(c)
        ob = ob if ob is not None else time.time()
        dodano = float(c.get("dodano") or 0.0)
        # Umik, ki ga naredimo zdaj, velja za vnos, ki ga vidimo zdaj - tudi ce ga je dodala ura, ki prehiteva (sicer bi
        # bil umik starejsi od vnosa in ga naprave s starejso logiko kroga ne bi sprejele).
        novejsi = max(float(ob), (_ms(dodano) + 1) / 1000)
        # Nepotrjenemu casu sledimo samo do polovice meje: sicer bi umik in nato posten ponoven (potrjen) vpis segla
        # do meje, kjer se vpisa ne bi dalo vec umakniti.
        if self._potrjen(c) or novejsi <= NAJVEC_CAS / 2:
            ob = novejsi
        # Sicer ostane zdajsnji cas: zdruzi nepotrjen vpis spusti pod umik.
        ob = _za_podpis(ob)
        # Star id drugim ne pove, cigav je: zadnji id naprave zato umakne tudi njen id iz kljuca (enako Android).
        jedro = id_iz_kljuca(c["kljuc"])
        with self._zaklep:
            zadnji = not any(self._veljaven(d) for d in self.clani.values() if d["id"] != device_id and id_iz_kljuca(d["kljuc"]) == jedro)
        umiki = {i: {"umaknjeno": ob, "umaknil": kdo} for i in ((device_id, jedro) if zadnji and not je_id_iz_kljuca(device_id) else (device_id,))}
        for i, umik in umiki.items():
            if self._smo_mi(kdo):
                try:
                    umik["podpis"] = podpisi(podatki_umika(i, ob, kdo))
                except Exception:  # noqa: BLE001, S110 - brez kljuca ostane nepodpisan umik
                    pass
            if odjava:
                with self._zaklep:
                    self._povecaj(self.odjave, "%s@%d" % (i, _ms(ob)), ob)
        # Po odjavi iz drugega programa naprave ni vec: njen umik bi njen id zapisal nazaj.
        self.zdruzi({"umiki": umiki}, lokalno=True, pogoj=lambda: device_id in self.clani)
        # Uspeh samo, ce naprava po umiku res ni vec clan.
        return self.clan(device_id) is None

    def umakni_neznano(self, device_id: str, kdo: str) -> bool:
        """Umik naprave, ki je tukaj ne poznamo (vnosa drugega sredisca brez podpisa nismo sprejeli): podpisan nagrobnik
        jo izbrise tam, kjer je vpisana in kjer imamo poln dostop. Samo id iz kljuca: staro ime ne pove, cigavo je."""
        if not je_id_iz_kljuca(device_id):
            return False
        ob = _za_podpis(time.time())
        try:
            podpis = podpisi(podatki_umika(device_id, ob, kdo))
        except Exception:  # noqa: BLE001 - brez podpisa drugi umika ne sprejmejo
            return False
        self.zdruzi({"umiki": {device_id: {"umaknjeno": ob, "umaknil": kdo, "podpis": podpis}}}, lokalno=True)
        return device_id in self.json().get("umiki", {})

    def umiki_odhoda(self) -> dict:
        """Podpisani umiki vseh id-jev te naprave za odhod: na drugih napravah velja odhod samo z njenim podpisom ali podpisom
        poroka, sredisce, prek katerega odhaja, pa tam ni nujno porok."""
        kljuc = javni_kljuc_b64()
        kdo = id_iz_kljuca(kljuc)
        umiki = {}
        with self._zaklep:
            for i, c in self.clani.items():
                if c["kljuc"] == kljuc and self._veljaven(c):
                    ob = _za_podpis(max(time.time(), (_ms(float(c["dodano"])) + 1) / 1000))
                    umiki[i] = {"umaknjeno": ob, "umaknil": kdo, "podpis": podpisi(podatki_umika(i, ob, kdo))}
        return umiki

    def preimenuj(self, device_id: str, ime: str, ob: Optional[float] = None) -> bool:
        """Uporabnik je napravo poimenoval: samo ime in cas imena, dodano ostane (preimenovanje ne obudi umaknjene)."""
        cisto = _cisto_ime(ime)
        ob = time.time() if ob is None else ob
        if _cas(ob) is None:
            return False                          # nad mejo bi ime ob ponovnem zagonu in pri sosedih izgubilo prednost
        with self._izmenjava(True):
            c = self.clani.get(device_id)
            if (not cisto or not c or not self._veljaven(c) or ob <= c.get("imenovano", 0.0)
                    or (c["ime"] == cisto and c.get("imenovano"))):
                return False
            c["ime"], c["imenovano"] = cisto, ob
            self._shrani()
        return True

    def posodobi_ime(self, device_id: str, kljuc: str, ime: str) -> bool:
        """Clan sam sporoci svoje ime (ponoven vpis); uporabnikovo ime ostane. False: s tem kljucem (vec) ni clan. Preverba in
        zapis sta pod istim zaklepom, casa in podpisa se ne dotakneta: hkraten umik zato vedno obvelja."""
        ime = _cisto_ime(ime)
        with self._izmenjava(True):               # najprej prebere datoteko: ime iz nje sicer povozi novo
            c = self.clani.get(device_id)
            if not c or c["kljuc"] != kljuc or not self._veljaven(c):
                return False
            if ime and c["ime"] != ime and not c.get("imenovano"):
                c["ime"] = ime
                self._shrani()
                _ob_spremembi()
            return self.je_clan(device_id)

    def zdruzi_imena(self, tuj) -> bool:
        """Imena, ki jih ponudi naprava (trust.names): samo ime znanih, neumaknjenih clanov z ISTIM kljucem in
        samo novejse. Nov clan, drug kljuc ali umik po tej poti ne pride (KrogZaupanja.zdruziImena)."""
        if isinstance(tuj, str):
            try:
                tuj = json.loads(tuj)
            except Exception:
                return False
        clani = (tuj or {}).get("clani") if isinstance(tuj, dict) else None
        if not isinstance(clani, dict):
            return False
        meja = time.time() + 86400
        spremenjeno = False
        with self._izmenjava(True):
            for i, z in clani.items():
                c = self.clani.get(i)
                if not isinstance(z, dict) or not c or not self._veljaven(c):
                    continue
                ob = _cas(z.get("imenovano") or 0.0)
                if ob is None:
                    continue
                ime = _cisto_ime(z.get("ime"))
                if str(z.get("kljuc") or "") != c["kljuc"] or not ime or ob <= c.get("imenovano", 0.0) or ob > meja:
                    continue
                c["ime"], c["imenovano"] = ime, ob
                spremenjeno = True
            if spremenjeno:
                self._shrani()
        return spremenjeno

    def _kljuc_clana(self, device_id: str) -> str:
        """Javni kljuc clana (tudi prek id-ja iz kljuca), ali prazno."""
        c = self.clani.get(device_id)
        if not c and je_id_iz_kljuca(device_id):
            jedro = device_id[:DOLZINA_ID_IZ_KLJUCA]
            for _i, d in self.clani.items():
                if id_iz_kljuca(d["kljuc"]) == jedro:
                    c = d
                    break
        return str((c or {}).get("kljuc") or "")

    def _kljuc_podpisnika(self, device_id: str) -> str:
        """Javni kljuc VELJAVNEGA clana (ne umaknjenega), ki sme podpisati vnos ali umik; prazno sicer. Pregled TV
        10. 11. 2026: umaknjena naprava s svojim kljucem ne sme podpisati vrnitve sebe ali drugih. Umaknjen le en id
        naprave ni umik kljuca (kot KrogZaupanja.clanZaId)."""
        c = self.clani.get(device_id)
        if c is not None and not self._veljaven(c):
            c = None
        if c is None and je_id_iz_kljuca(device_id):
            jedro = device_id[:DOLZINA_ID_IZ_KLJUCA]
            c = next((d for d in self.clani.values() if self._veljaven(d) and id_iz_kljuca(d["kljuc"]) == jedro), None)
        return str((c or {}).get("kljuc") or "")

    def _potrjen(self, c: dict) -> bool:
        """Vnos clana je podpisal drug veljaven clan (ne naprava sama): njegovemu `dodano` verjamemo pred umikom."""
        try:
            return bool(c.get("podpis")) and self._podpis_vnosa_velja(c, ne_sam=True)
        except Exception:  # noqa: BLE001 - pokvarjen vnos ni potrjen
            return False

    def _podpis_vnosa_velja(self, nov: dict, ne_sam: bool = False) -> bool:
        """Podpis vnosa clana s kljucem veljavnega clana, ki ga je dodal. [ne_sam]: podpisnik ni naprava sama -
        umaknjena naprava se ne more vrniti s svojim podpisom."""
        kljuc = self._kljuc_podpisnika(nov["dodal"])
        try:
            if not kljuc or (ne_sam and id_iz_kljuca(kljuc) == id_iz_kljuca(nov["kljuc"])):
                return False
        except Exception:  # noqa: BLE001 - pokvarjen kljuc: ni podpisa
            return False
        return preveri_podpis(kljuc, podatki_clana(nov["id"], nov["kljuc"], nov["platforma"], nov["dodano"], nov["dodal"]),
                              str(nov.get("podpis") or ""))

    def zdruzi(self, tuj, shrani: bool = True, preveri_podpise: bool = False, lokalno: bool = False,
               pogoj: Optional[Callable[[], bool]] = None) -> bool:
        """Zdruzi tuj krog (dict ali JSON niz). Vrne True, ce se je nas krog spremenil.

        `preveri_podpise` velja za kroge, ki NE pridejo od nasega huba (naprava, rele, internet):
        nov ali spremenjen clan mora biti podpisan s kljucem tistega, ki ga je dodal, in
        ta mora biti ze v nasem krogu. Tako tuja naprava ne more podtakniti svojega kljuca.

        Vedno (tudi krog od huba, trust.update; pregled TV 10. 11. 2026): vnos, ki bi UMAKNJENO napravo vrnil (novejsi
        `dodano` od umika), in vnos z drugim kljucem znanega clana veljata samo s podpisom veljavnega clana, ki ni
        naprava sama; vnos s podpisom, ki ga znan podpisnik ni dal, ne velja. Nepodpisan nov clan od huba ostane
        mogoc (prva seznanitev: kroga se ne poznamo). [lokalno]: vpis te naprave same (Krog.dodaj), ne prejet krog.
        [pogoj]: pod zaklepom kroga, tik pred zdruzitvijo; ce ne velja, se ne spremeni nic.

        Skupna pravila z Androidom (KrogZaupanja.zdruzi, 2.1.250): id iz kljuca ima samo svoj kljuc; kljuc starega id-ja
        zamenja samo podpis naprave s polnim dostopom tukaj (link_dostop.je_porok, po stanju PRED zdruzevanjem), enako
        za star id, ki ima nas zeton, v krogu pa ga se ni;
        odstranjeno napravo vrne samo podpis naprave s polnim dostopom ali te naprave, odjavljeno pa vsak clan (sme_vrniti);
        vnosa s pravico navaden clan ne zamenja; umik id-ja iz kljuca velja za vse id-je naprave (lastnik 27. 12. 2026);
        umik in vrnitev katerega koli id-ja naprave vzameta dovoljenja izpred umika (Android jih ob starejsem sorodniku pusti);
        umik (tudi `umikiPrej` in `odstranitve`), od soseda ali sredisca, velja samo s podpisom te naprave, naprave s polnim dostopom tukaj ali
        naprave, ki odhaja sama (_umik_velja; lastnik 27. 12. 2026).
        """
        if isinstance(tuj, str):
            try:
                tuj = json.loads(tuj)
            except Exception:
                return False
        if not isinstance(tuj, dict):
            return False
        pretekli = [*_vnosi(tuj, "umikiPrej").items(), *_odstranitve(tuj)]
        vrnitve = _vrnitve(tuj)
        tuj = {polje: _vnosi(tuj, polje) for polje in ("clani", "umiki")}
        podpisniki = {str(u.get("umaknil") or "") for u in (*tuj["umiki"].values(), *(u for _i, u in pretekli))} - {""}
        spremenjeno = False
        umaknjena: set = set()
        vracajo: Dict[str, float] = {}
        novi: list = []                 # umiki, za katere nismo vedeli: (id, cas)
        # Shranjen krog (zagon, zapis drugega programa) ni prejet krog: v njem nihce ne prevzema id-ja. Zdruzi se tudi pod
        # zaklepom kroga (_shrani), zato sredisca in link_dostop tu ne sprasujemo.
        varuj = shrani and not lokalno
        if varuj:
            self._osvezi()
        zasedeni = self._zasedeni(tuj) if varuj else set()
        try:
            nas = javni_kljuc_b64() if varuj else ""
        except Exception:  # noqa: BLE001 - brez kljuca ni nase seznanitve
            nas = ""
        with self._zaklep:
            podpisniki |= {str(c.get("dodal") or "") for c in (*tuj["clani"].values(), *self.clani.values(), *vrnitve)} if varuj else set()
        poroki = self._poroki(podpisniki) if varuj else {}
        zavrnjeni: Dict[str, float] = {}
        with self._izmenjava(shrani):
            if pogoj is not None and not pogoj():
                return False
            # Pravice po stanju pred zdruzevanjem: umik poroka v istem krogu ne razveljavi njegovih umikov.
            umikalci = {k: self._kljuc_podpisnika(k) for k in podpisniki}

            def s_pravico(c: dict) -> bool:
                """Vnos je podpisala naprava s polnim dostopom ali mi; svojo novo seznanitev prizna tudi naprava sama."""
                kljuc = poroki.get(c["dodal"])
                return (c["kljuc"] == nas or bool(kljuc) and kljuc == self._kljuc_podpisnika(c["dodal"])) and self._potrjen(c)

            def priznaj(c: dict) -> None:
                # Kljuc iz vnosa, ne iz kroga: vnos z nasim kljucem pod id-jem druge naprave je ne vrne. Odstranitev starega imena
                # konca samo poln dostop: nase seznanitve pod tem imenom sme podpisati vsak clan.
                polni = lokalno or c["dodal"] in poroki
                for n in (id_iz_kljuca(c["kljuc"]), *([c["id"]] if polni else [])):
                    self._povecaj(self.vrnjeno, n, c["dodano"])
                if polni and c.get("podpis"):
                    self._zapomni_dokaz(c)

            def odprta(c: dict) -> bool:
                return self._odprta_za(c["id"], c["kljuc"])

            def sme_vrniti(c: dict) -> bool:
                return (_ms(c["dodano"]) >= _ms(self._zadnji_umik(c["id"], c["kljuc"]))
                        and (s_pravico(c) or not odprta(c) and self._potrjen(c)))

            def vrnitev_ostane(c: dict, umaknjen: str) -> bool:
                """Vrnitev, ki smo jo videli pred umikom id-ja [umaknjen]: vrstni red ne odloca."""
                if s_pravico(c):
                    priznaj(c)
                    return True
                return (c["dodano"] <= self.vrnjeno.get(self._odstranjen(umaknjen), 0.0) + 0.0005
                        or not odprta(c) and self._potrjen(c))

            def znizaj_sorodne(i: str, ob: float) -> None:
                """Nov umik velja za vse id-je naprave; novejsi sorodni vnos ostane, ce bi tudi sam veljal kot vrnitev."""
                nonlocal spremenjeno
                if not je_id_iz_kljuca(i):
                    return                      # star id je samo ime: umik velja le zanj
                self._zapomni_umik_kljuca(i, ob)
                sorodni = [c for c in self.clani.values() if id_iz_kljuca(c["kljuc"]) == self._naprava(i)]
                for c in sorodni:               # najprej vrnitev s pravico: konca odstranitev za vse id-je
                    if s_pravico(c):
                        priznaj(c)
                for c in sorodni:
                    if c["dodano"] >= ob and not vrnitev_ostane(c, i):
                        c["dodano"] = _nizje(ob)
                        spremenjeno = True

            def zapomni(i: str, umik: dict) -> bool:
                """_zapomni_odstranitev; nov zapis po podpisniku je sprememba kroga, tudi ce ni odstranitev."""
                nonlocal spremenjeno
                pred = self.odstranitve.get(i, {}).get(umik["umaknil"])
                nova = self._zapomni_odstranitev(i, umik)
                spremenjeno = spremenjeno or self.odstranitve.get(i, {}).get(umik["umaknil"]) != pred
                return nova
            # Krog te naprave (ne preizkusni ali zacasni): katere naprave (jedra kljucev) so bile clan pred zdruzitvijo -
            # ki niso vec, izgubijo dostop do vsebin tega racunalnika (core/link_dostop.ob_umiku_iz_kroga).
            jedra_prej = self.znani()[0] if self is _krog else None
            dokazi_prej = self._dokazi_naprej()
            for i, u in tuj["umiki"].items():
                ob = _cas(u.get("umaknjeno"))
                # Pod 3-decimalno locljivostjo umika ni (umakni da vedno vsaj dodano + 0.001); _nizje bi bil negativen.
                if ob is None or ob < 0.001:
                    continue
                umaknil = str(u.get("umaknil") or "")
                podpis = str(u.get("podpis") or "")
                if varuj and not self._umik_velja(i, ob, umaknil, podpis, umikalci, poroki):
                    zavrnjeni[i] = ob
                    continue
                zdaj_clan = self.clani.get(i)
                if varuj and zdaj_clan is not None and zdaj_clan["dodano"] >= ob and zdaj_clan["dodal"] not in podpisniki:
                    continue                    # vpisan po izracunu pravic: umik pride znova
                # `videno`: nasa ura ob prvem prejemu (ne gre v poslani krog, glej umaknjen_videno).
                umik = dict({"umaknjeno": ob, "umaknil": umaknil, "videno": time.time()}, **({"podpis": podpis} if podpis else {}))
                neznan = self._zapomni_umik(i, umik)
                nova = shrani and zapomni(i, umik) or neznan      # z diska sele po clanih (_preberi)
                if varuj and nova:
                    znizaj_sorodne(i, ob)
                elif lokalno:
                    self._zapomni_umik_kljuca(i, ob)
                if neznan:
                    spremenjeno = True
                    novi.append((i, ob))
                obstojeci = self.umiki.get(i)
                if zdaj_clan is not None and zdaj_clan["dodano"] >= ob:
                    # Umik, ki ga ze poznamo, sprejete vrnitve ne presoja znova.
                    if vrnitev_ostane(zdaj_clan, i) if varuj and nova else self._potrjen(zdaj_clan):
                        # Umik, ki ga je vrnitev naprave ze razveljavila (zapis naprave, ki vrnitve se ni videla): ne
                        # sprejmemo ga znova - vsaka taka zdruzitev bi sicer napravo znova »vrnila« in ji vzela dostop,
                        # tudi privolitev po vrnitvi (pregled 17, M2). Vrnitev vedno podpise drug clan.
                        continue
                    # Novejsi `dodano`, ki ga ni potrdil drug clan, si je lahko naprava izbrala sama: umik velja.
                    # Strogo pod umikom tudi po zapisu na 3 decimalke (Android, JsonLahki.stevilo): sama nextafter bi
                    # se zaokrozila nazaj na cas umika in Android bi napravo ob nalaganju vrnil (pregled Grok).
                    # Ze odstranjene naprave starejsi umik ne spremeni (njen vpis iz istega kroga bi cas vsakic povrnil).
                    if obstojeci is None or obstojeci["umaknjeno"] <= zdaj_clan["dodano"]:
                        zdaj_clan["dodano"] = _nizje(ob)
                        spremenjeno = True
                if obstojeci is None or obstojeci["umaknjeno"] < ob:
                    odmev = obstojeci is not None and ob - obstojeci["umaknjeno"] < ODMEV_S
                    self.umiki[i] = dict(umik, videno=obstojeci["videno"]) if odmev else dict(umik)
                    if not neznan and not odmev:
                        self.umiki_prej[i]["videno"] = umik["videno"]
                        novi.append((i, ob))
                    spremenjeno = True
            for c in vrnitve if varuj or not shrani else ():
                if not varuj:                   # nas shranjen krog
                    self._zapomni_dokaz(c)
                elif s_pravico(c):
                    priznaj(c)

            def pretekli_umiki(pari) -> None:
                nonlocal spremenjeno
                for i, u in pari:
                    ob = _cas(u.get("umaknjeno"))
                    if ob is None or ob < 0.001:
                        continue
                    umaknil, podpis = str(u.get("umaknil") or ""), str(u.get("podpis") or "")
                    if varuj and not self._umik_velja(i, ob, umaknil, podpis, umikalci, poroki):
                        continue
                    c = self.clani.get(i)
                    if varuj and c is not None and c["dodano"] >= ob and c["dodal"] not in podpisniki:
                        continue
                    dodano = c["dodano"] if c is not None else 0.0
                    umik = dict({"umaknjeno": ob, "umaknil": umaknil, "videno": time.time()}, **({"podpis": podpis} if podpis else {}))
                    neznan = self._zapomni_umik(i, umik)
                    nova = zapomni(i, umik)
                    if c is None:
                        self._uveljavi_prej(i)          # vnos iz istega kroga je zato vrnitev, ne nova naprava
                    if neznan:
                        spremenjeno = True
                        novi.append((i, ob))
                    if not varuj or not (neznan or nova):
                        continue
                    znizaj_sorodne(i, ob)
                    if c is not None and c["dodano"] >= ob and not vrnitev_ostane(c, i):
                        c["dodano"] = _nizje(ob)
                    if c is not None and c["dodano"] != dodano:
                        spremenjeno = True
                        if not neznan:
                            novi.append((i, ob))

            # Pred vpisi: nova naprava, ki jo je odstranil porok, v istem krogu ne podpise druge. Drugi po vpisih: stari id lahko
            # v istem krogu dobi drug kljuc in sele takrat vemo, cigav je.
            znane = {id_iz_kljuca(c["kljuc"]) for c in self.clani.values()}

            def odjava(i: str, kdo: str) -> bool:
                """Po vnosu iz istega kroga je stari id podpisnikov: to pove sele sprejet vnos."""
                kljuc = str(tuj["clani"].get(i, {}).get("kljuc") or "")
                return _veljaven_kljuc(kljuc) and id_iz_kljuca(kljuc) == self._naprava(kdo)
            umikali = [str(u.get("umaknil") or "") for _i, u in pretekli]
            zdaj_vemo = [i not in self.clani and self._naprava(i) not in znane and kdo in poroki and not odjava(i, kdo)
                         for (i, _u), kdo in zip(pretekli, umikali)]
            pretekli_umiki(p for p, vemo in zip(pretekli, zdaj_vemo) if vemo)
            # Vrnitve pridejo na vrsto zadnje: podpisnik je lahko v istem krogu za njimi.
            vrsta = [(i, c, False) for i, c in tuj["clani"].items()]
            for i, c, odlozen in vrsta:
                if not _veljaven_kljuc(str(c.get("kljuc") or "")):
                    continue
                if je_id_iz_kljuca(i) and id_iz_kljuca(str(c["kljuc"])) != i[:DOLZINA_ID_IZ_KLJUCA]:
                    continue
                dodano = _cas(c.get("dodano") or 0.0)
                if dodano is None:
                    continue
                if (varuj and dodano > time.time() + PRIHODNOST_S and c.get("podpis")
                        and not poroki.get(str(c.get("dodal") or ""))):
                    # Potrjen vpis iz prihodnosti bi preglasil vsak umik do takrat, ob meji casa pa bi bil neodstranljiv.
                    # Nepotrjenega sprejmemo: umik ga vedno preglasi, nepoznane naprave pa od tu ne bi bilo mogoce odstraniti.
                    continue
                imenovano = _cas(c.get("imenovano") or 0.0) or 0.0
                nov = {"id": i, "kljuc": str(c["kljuc"]), "ime": str(c.get("ime") or i),
                       "platforma": str(c.get("platforma") or ""), "dodano": dodano,
                       "dodal": str(c.get("dodal") or ""), "imenovano": imenovano}
                if c.get("podpis"):
                    nov["podpis"] = str(c["podpis"])
                if zavrnjeni.get(i, 0.0) > dodano and not self.je_clan(i):
                    # Posiljatelj steje napravo za odstranjeno: umika ne sprejmemo, novega ali vrnjenega clana iz istega
                    # zapisa pa tudi ne (nova naprava bi sicer sprejela vse, ki so bili kdaj odstranjeni).
                    continue
                obstojeci = self.clani.get(i)
                if not lokalno and imenovano > time.time() + 86400:
                    # Ime in cas imena nista v podpisu: cas v prihodnosti ne velja (sicer imena ne bi mogel nihce vec
                    # spremeniti), ime ostane dosedanje.
                    nov["imenovano"] = imenovano = 0.0
                    if obstojeci is not None and obstojeci["kljuc"] == nov["kljuc"]:
                        nov["ime"] = obstojeci["ime"]
                umik = self.umiki.get(i)
                ob_umika = float(umik["umaknjeno"]) if umik is not None else None
                if ob_umika is not None and _nizje(ob_umika) < dodano < ob_umika and not self._potrjen(nov):
                    # Odmev soseda s starejso logiko (dodano = nextafter(umik)): ob zapisu na 3 decimalke bi bil enak
                    # umiku in Android bi napravo ob nalaganju vrnil (pregled Grok link-1612, delta).
                    # Ostane samo vnos, ki ga je podpisal drug clan; ponarejen ali lastni podpis ne velja (Gemini 1.0.144)
                    # in po znizanju ne bi vec ustrezal casu.
                    nov.pop("podpis", None)
                    nov["dodano"] = dodano = _nizje(ob_umika)
                if varuj and s_pravico(nov):
                    # Tudi, ce ga je pozneje prekrila lastna odjava ali za odstranitev se ne vemo (ve pa morda drug program).
                    priznaj(nov)
                # Tudi vpis, enak casu umika, je poskus vrnitve (sicer bi brez podpisa obveljal kot novejsi vpis).
                if umik is not None:
                    vrnitev = dodano >= float(umik["umaknjeno"])
                elif not shrani:
                    vrnitev = False                 # nas shranjen krog
                else:
                    # Kljuc, ki je v krogu samo se umaknjen, se vraca pod tem ali drugim id-jem.
                    isti = [d for d in self.clani.values() if d["kljuc"] == nov["kljuc"]]
                    vrnitev = not any(self._veljaven(d) for d in isti) and (bool(isti) or self._umik_jedra(id_iz_kljuca(nov["kljuc"])))
                if vrnitev and not lokalno and not odlozen:
                    vrsta.append((i, c, True))
                    continue
                vrnitev = vrnitev or odlozen
                if odlozen and varuj and not sme_vrniti(nov):
                    continue
                drug_kljuc = obstojeci is not None and obstojeci["kljuc"] != nov["kljuc"] and self._veljaven(obstojeci)
                # Id iz kljuca ima tu ze pravi kljuc (zgoraj): popraviti sme napacnega iz starejse razlicice.
                prevzame = not je_id_iz_kljuca(i) and (i in zasedeni if obstojeci is None else obstojeci["kljuc"] != nov["kljuc"])
                if (varuj and prevzame
                        and (not poroki.get(nov["dodal"]) or poroki[nov["dodal"]] != self._kljuc_podpisnika(nov["dodal"])
                             or not self._podpis_vnosa_velja(nov))):
                    continue
                if preveri_podpise and (obstojeci is None or obstojeci["kljuc"] != nov["kljuc"]):
                    # Nov clan ali drug kljuc: samo s podpisom clana, ki ga je dodal in ga ze poznamo.
                    if not self._podpis_vnosa_velja(nov, ne_sam=vrnitev):
                        continue
                elif lokalno:
                    pass
                elif vrnitev or drug_kljuc:
                    # Umaknjena naprava se vraca ali znan clan dobi drug kljuc: tudi od huba samo s podpisom (prej je
                    # novejsi nepodpisan vnos izbrisal umik in naprava je bila spet v krogu).
                    if not self._podpis_vnosa_velja(nov, ne_sam=vrnitev):
                        continue
                elif shrani and nov.get("podpis") and self._kljuc_podpisnika(nov["dodal"]) and not self._podpis_vnosa_velja(nov):
                    # Podpis je, podpisnika poznamo, a ga ni dal on: vnos je ponarejen ali pokvarjen. Nasa datoteka je bila
                    # preverjena ob prejemu; pozneje podpisu ne ustreza vec po umiku (nizji cas) ali novem kljucu podpisnika.
                    continue
                if (not lokalno and obstojeci is not None and obstojeci["kljuc"] == nov["kljuc"]
                        and self._potrjen(obstojeci) and not self._potrjen(nov)):
                    # Nepotrjen vnos ne zamenja vpisa, ki ga je potrdil drug clan (sicer bi izgubil potrditev in ga
                    # bi star umik znova umaknil); ime pride po svoji poti.
                    # Kot zdruzi_imena: cas imena ne sme biti v prihodnosti (sicer ga lastnik ne bi mogel vec spremeniti).
                    if obstojeci.get("imenovano", 0.0) < imenovano <= time.time() + 86400 and nov["ime"]:
                        obstojeci["ime"], obstojeci["imenovano"] = nov["ime"], imenovano
                        spremenjeno = True
                    continue
                if (varuj and obstojeci is not None and obstojeci["kljuc"] == nov["kljuc"] and obstojeci["dodano"] < dodano
                        and self._veljaven(obstojeci) and not s_pravico(nov) and s_pravico(obstojeci)):
                    # Vnosa s pravico navaden clan ne zamenja: kdor krog dobi za nami, bi izgubil dokaz o vrnitvi.
                    if self._potrjen(nov):
                        self.stiki[i] = max(self.stiki.get(i, 0.0), dodano)      # za pospravljanje je naprava dejavna
                    if imenovano > obstojeci.get("imenovano", 0.0) and nov["ime"]:
                        obstojeci["ime"], obstojeci["imenovano"] = nov["ime"], imenovano
                        spremenjeno = True
                    continue
                if (obstojeci is None or obstojeci["dodano"] < dodano
                        or (obstojeci["dodano"] == dodano and obstojeci["kljuc"] != nov["kljuc"]
                            and obstojeci["kljuc"] < nov["kljuc"])):
                    # Novejsi vnos iste naprave ne izgubi imena, ki ga je dal uporabnik (KrogZaupanja.zdruzi).
                    if obstojeci is not None and obstojeci["kljuc"] == nov["kljuc"] \
                            and obstojeci.get("imenovano", 0.0) > imenovano:
                        nov["ime"], nov["imenovano"] = obstojeci["ime"], obstojeci["imenovano"]
                    if varuj and obstojeci is not None and s_pravico(obstojeci):
                        priznaj(obstojeci)      # vnos v krogu izgine, dokaz o vrnitvi ostane
                    self.clani[i] = nov
                    spremenjeno = True
                elif obstojeci["kljuc"] == nov["kljuc"] and imenovano > obstojeci.get("imenovano", 0.0) and nov["ime"]:
                    obstojeci["ime"], obstojeci["imenovano"] = nov["ime"], imenovano
                    spremenjeno = True
                elif (obstojeci["kljuc"] == nov["kljuc"] and obstojeci["dodano"] == dodano and obstojeci["ime"] != nov["ime"]
                      and not obstojeci.get("imenovano") and not imenovano and (lokalno or not shrani)):
                    # Naprava je sama spremenila svoje ime (uporabnik je ni poimenoval). V nasi datoteki je ime
                    # zadnje: vsak program ga zapise takoj. Iz prejetega kroga ne: ime brez casa bi se med napravama z
                    # razlicnima imenoma menjavalo ob vsaki izmenjavi (Android ga prav tako ne prevzame).
                    obstojeci["ime"] = nov["ime"]
                    spremenjeno = True
                spremenjeno = self._uveljavi_prej(i) or spremenjeno      # takoj: umaknjena naprava v istem krogu ne podpise druge
                if lokalno and self._smo_mi(nov["dodal"]) and self.je_clan(i):
                    priznaj(nov)
            pretekli_umiki(p for p, vemo in zip(pretekli, zdaj_vemo) if not vemo)
            for i in self.umiki_prej:
                spremenjeno = self._uveljavi_prej(i) or spremenjeno
            for i in list(self.umiki):
                c = self.clani.get(i)
                if c and c["dodano"] >= self.umiki[i]["umaknjeno"]:
                    umaknjeno = float(self.umiki[i]["umaknjeno"])
                    del self.umiki[i]
                    spremenjeno = True
                    if jedra_prej is not None:
                        # Naprava se vraca po umiku: dostop do vsebin tega racunalnika samo z novo privolitvijo -
                        # tudi ce zapis umika takrat ni uspel (pregled 11, N3). Cas umika: privolitev po njem ostane.
                        try:
                            j = id_iz_kljuca(c["kljuc"])
                            vracajo[j] = max(umaknjeno, vracajo.get(j, umaknjeno))
                        except Exception as e:  # noqa: BLE001 - pokvarjen vnos preskocimo
                            print(f"[SafeerKrog] naprave, ki se vraca, ni mogoce prepoznati: {e}", flush=True)
            for i, ob in novi if jedra_prej is not None else ():
                # Umik, za katerega izvemo sele po vrnitvi: dovoljenja izpred njega gredo, novejsa ostanejo.
                j = self._naprava(i)
                if self.clan_za_id(i) is not None and je_id_iz_kljuca(j):
                    vracajo[j] = max(ob, vracajo.get(j, ob))
            spremenjeno = spremenjeno or self._dokazi_naprej() != dokazi_prej
            if (spremenjeno or self._krajevno_spremenjeno) and shrani:
                self._shrani()
            if spremenjeno:
                _ob_spremembi()
                if jedra_prej:
                    umaknjena = jedra_prej - self.znani()[0]
        zdaj = time.time()
        vracajo = {j: min(ob, zdaj) for j, ob in vracajo.items()}      # odlozen odvzem ne vzame poznejse privolitve
        if umaknjena or vracajo:
            _po_umiku(umaknjena, self._zaklep, vracajo)
        return spremenjeno

    def _zasedeni(self, tuj: dict) -> set:
        """Stari id-ji iz prejetega kroga, ki jih v nasem ni, so pa od naprave z zetonom in drugim kljucem. Klicati PRED
        zaklepom kroga: sredisce pod svojim zaklepom bere krog."""
        with self._zaklep:
            neznani = [(i, str(c.get("kljuc") or "")) for i, c in tuj["clani"].items() if i not in self.clani and not je_id_iz_kljuca(i)]
        return _zasedeni_od(neznani)

    def _umik_velja(self, i: str, ob: float, umaknil: str, podpis: str, umikalci: Dict[str, str], poroki: Dict[str, str]) -> bool:
        """Prejet umik: podpisal ga je porok (ta racunalnik ali naprava s polnim dostopom tukaj) ali naprava za svoj kljuc."""
        # Odjava ze odstranjene naprave: kljuc poznamo, clan pa ni vec. Kdor odstranitve ne priznava, jo mora izvedeti.
        kljuc = umikalci.get(umaknil) or next((c["kljuc"] for c in self.clani.values()
                                               if id_iz_kljuca(c["kljuc"]) == umaknil[:DOLZINA_ID_IZ_KLJUCA]), "")
        if not kljuc:
            return False
        if je_id_iz_kljuca(i):
            sama = id_iz_kljuca(kljuc) == i[:DOLZINA_ID_IZ_KLJUCA]
        else:
            sama = (self.clani.get(i) or {}).get("kljuc") == kljuc
        if sama and ob > time.time() + PRIHODNOST_S:
            return False                        # po ponovnem povabilu je ne bi bilo mogoce vec odstraniti
        return (sama or poroki.get(umaknil) == kljuc) and preveri_podpis(kljuc, podatki_umika(i, ob, umaknil), podpis)

    def _poroki(self, podpisniki: set) -> Dict[str, str]:
        """Podpisniki (id -> kljuc), ki smejo staremu id-ju dati drug kljuc, odstraniti drugo napravo, vrniti odstranjeno ali
        vpisati cas v prihodnosti (PRIHODNOST_S). Klicati PRED zaklepom
        kroga: link_dostop pod svojim zaklepom bere krog. Nalaganje z diska jih ne potrebuje."""
        with self._zaklep:
            kljuci = {d: self._kljuc_podpisnika(d) for d in podpisniki if d}
        if not any(kljuci.values()):
            return {}
        from core import link_dostop
        return {d: k for d, k in kljuci.items() if k and link_dostop.je_porok(d)}

    def _osvezi(self) -> bool:
        """Zapisal je drug program: njegov umik ali clan mora ostati, prejet krog pa presojamo po zadnjem stanju. False: drug program
        je to napravo odjavil (nova oznaka odjave; starejsa razlicica datoteko samo izbrise), zato krog pozabimo tudi mi."""
        with self._zaklep:
            oznaka = _oznaka_odjave(self.pot)
            if self.pot and (oznaka != self._odjava or self._na_disku is not None and self._izbrisana()):
                for stanje in (self.clani, self.umiki, self.umiki_prej, self.odstranitve, self.dokazi, self.odstranjeno, self.vrnjeno,
                               self.umik_kljuca, self.odjave, self.stiki):
                    stanje.clear()
                self._na_disku, self._odjava, self._krajevno_spremenjeno, self._vrnitve_urejene = None, oznaka, False, False
                if self._odtis_datoteke() is not None:
                    self._preberi()               # krog, nastal po odjavi (ali neznani oznaki)
                    self._preberi_stike()
                _ob_spremembi()
                return False
            if self.pot and self._odtis_datoteke() not in (None, self._na_disku):
                self._preberi()
            return True

    def _izbrisana(self) -> bool:
        """Datoteke zanesljivo ni; druga napaka diska (pravice, odklopljen pogon) kroga ne sme izprazniti."""
        try:
            os.stat(self.pot or "")
        except FileNotFoundError:
            return True
        except OSError:
            pass
        return False

    @contextlib.contextmanager
    def _izmenjava(self, shrani: bool):
        """Zaklep kroga; ce bomo pisali, tudi datoteke, od branja zadnjega stanja do zapisa: programa z isto datoteko ne odlocata
        hkrati. Zaseden zaklep po 0,5 s ne ustavi: takrat razlike uredi _uveljavi_med_programi."""
        pot = self.pot                            # enkrat: pozabi_krog jo lahko vmes vzame
        if not (shrani and pot):
            with self._zaklep:
                yield
            return
        from core import shramba_json
        with shramba_json.zaklep(pot, 0.5) as drzi, self._zaklep:
            self._drzi_datoteko = drzi
            try:
                self._osvezi()
                yield
            finally:
                self._drzi_datoteko = False

    def _shrani(self) -> None:
        if not self.pot:
            return
        try:
            os.makedirs(os.path.dirname(self.pot), exist_ok=True)
            from core import shramba_json
            # Zaseden zaklep zapisa ne ustavi: izgubljen umik bi bil hujsi od prepisa. _izmenjava je nanj ze cakala; tu, z zaklenjenim
            # krogom, ne cakamo.
            with contextlib.nullcontext() if self._drzi_datoteko else shramba_json.zaklep(self.pot, 0.0):
                if not self._osvezi():
                    return
                krajevno = {p: getattr(self, p) for p in ("odstranjeno", "vrnjeno", "umik_kljuca", "odjave")}
                with shramba_json.atomsko_odpri(self._pot_krajevnega()) as d:
                    json.dump({"umikiPrej": self.umiki_prej, "odstranitve": self.odstranitve, "vrnitve": self.dokazi, "krajevno": krajevno}, d)
                with shramba_json.atomsko_odpri(self.pot) as d:
                    # `videno` je samo krajevno (nasa ura): v json(), ki gre drugim, ga ni.
                    videno = {i: u["videno"] for i, u in {**self.umiki_prej, **self.umiki}.items()}
                    json.dump({**self.json(), "videno": videno, "krajevno": krajevno}, d, ensure_ascii=False, indent=1)
                    d.flush()
                    s = os.fstat(d.fileno())
                    nasa = (s.st_ino, s.st_mtime_ns, s.st_size)      # sama stevilka se po brisanju lahko ponovi
                self._na_disku = self._odtis_datoteke()
                self._krajevno_spremenjeno = False
                if _oznaka_odjave(self.pot) != self._odjava:      # brez zaklepa: odjava je koncala med nasim zapisom
                    if self._odjava != NEZNANA_OZNAKA and self._odtis_datoteke() == nasa:              # sicer je to ze krog nove prijave
                        for dat in (self.pot, self._pot_krajevnega()):
                            os.remove(dat)
                    self._osvezi()
        except Exception:
            pass


_znane_oznake: Dict[str, str] = {}
NEZNANA_OZNAKA = "?"        # oznake v tem procesu se ni bilo mogoce prebrati


def _oznaka_odjave(pot: Optional[str]) -> str:
    pot = pot or ""
    try:
        with open(pot + "-odjava", encoding="ascii") as d:
            _znane_oznake[pot] = d.read(64)
    except FileNotFoundError:
        _znane_oznake[pot] = ""
    except (OSError, ValueError):
        pass                    # napaka branja ni odjava: velja zadnja prebrana, sicer bi izbrisala vse seznanitve
    return _znane_oznake.get(pot, NEZNANA_OZNAKA)


def oznaka_odjave() -> str:
    """Nakljucna oznaka zadnje odjave te naprave: krog, prebran ali prejet pred njo, ne velja vec."""
    return _oznaka_odjave(_pot_kroga())


def _oznaci_odjavo(pot: str) -> None:
    from core import shramba_json
    try:
        oznaka = os.urandom(16).hex()
        with shramba_json.atomsko_odpri(pot + "-odjava") as d:
            d.write(oznaka)
        _znane_oznake[pot] = oznaka
    except Exception as e:  # noqa: BLE001 - brez oznake drugi programi odjavo prepoznajo po izbrisani datoteki
        print(f"[SafeerKrog] oznake odjave ni bilo mogoce zapisati: {e}", flush=True)


_krog: Optional[Krog] = None


def krog() -> Krog:
    global _krog
    with _zaklep:
        if _krog is None:
            _krog = Krog(_pot_kroga())
        k = _krog
    k._osvezi()           # umik, ki ga je zapisal drug program, velja takoj: po tem stanju sodimo zetone in dovoljenja
    return k


def _po_umiku(jedra: set, zaklep_kroga=None, vracajo: Optional[Dict[str, float]] = None) -> None:
    """Naprave (jedra kljucev) niso vec v krogu te naprave: dostop do vsebin tega racunalnika (ozji krog,
    core/link_dostop) jim gre takoj - tudi ce se z istim kljucem znova seznanijo (sedmi pregled, 25. 10. 2026).
    Klicatelj, ki se drzi zaklepa kroga (umakni znotraj svojega `with krog._zaklep`), dobi klic v svoji niti: zapis
    dovoljenj bere krog pod svojim zaklepom (vrstni red zaklepov dostop -> krog). `vracajo`: jedro -> cas umika
    naprav, ki se vracajo (vzame se samo, kar je bilo dano pred umikom)."""
    def klic() -> None:
        try:
            from core import link_dostop
            if vracajo:
                link_dostop.ob_umiku_iz_kroga(set(jedra), dict(vracajo))
            else:
                link_dostop.ob_umiku_iz_kroga(set(jedra))
        except Exception as e:  # noqa: BLE001 - umik iz kroga velja tudi, ce zapisa dovoljenj ni mogoce spremeniti
            print(f"[SafeerKrog] dostopa umaknjenih naprav ni bilo mogoce vzeti: {e}", flush=True)
    # Tudi modulski zaklep (navaden Lock: zaseden pomeni, da ga morda drzi klicatelj) - pregled 11, N16.
    try:
        drzi = _zaklep.locked() or bool(zaklep_kroga is not None and zaklep_kroga._is_owned())
    except Exception:  # noqa: BLE001 - zaklep brez _is_owned: varneje v svoji niti
        drzi = True
    if drzi:
        threading.Thread(target=klic, name="safeer-umik-dostopa", daemon=True).start()
    else:
        klic()


def pozabi_krog() -> None:
    """Odjava te naprave (»Odjavi to napravo«): krajevna kopija kroga zaupanja, stiki in sosedje Link Mesh gredo
    stran. Odjavljena naprava ne sme vec poznati naprav, s katerimi je bila povezana (lastnik, 12. 10. 2026) - in
    nobena od njih nima vec dostopa do vsebin tega racunalnika (ob ponovni prijavi samo z novo privolitvijo)."""
    global _krog
    from core import shramba_json
    pot = _pot_kroga()
    with shramba_json.zaklep(pot, 0.5), _zaklep:      # drug program ravno pise: brisemo sele za njim
        try:
            jedra = (_krog if _krog is not None else Krog(pot)).znani()[0]
        except Exception:  # noqa: BLE001 - pokvarjen krog: odjava se vseeno izvede
            jedra = set()
        if _krog is not None:
            with _krog._zaklep:
                _krog.pot = None                  # nit, ki star krog se drzi, ga ne sme zapisati nazaj
        _oznaci_odjavo(pot)                       # pred brisanjem: kdor pise brez zaklepa, svoj zapis umakne
        for dat in (pot, pot + "-krajevno.json", pot + "-stiki.json",
                    *(os.path.join(_mapa_nastavitev(), i) for i in (
                        "mesh-sosedje.json", "mesh-poti.json", "global-link-poti.json", "hub-zetoni.json"))):
            try:
                os.remove(dat)
            except FileNotFoundError:
                pass
        _oznaci_odjavo(pot)                       # in po njem: kdor je med brisanjem se prebral star krog, ga pozabi
        _krog = None
    _ob_spremembi()
    if jedra:
        _po_umiku(jedra)


def sprejmi(tuj, oznaka: Optional[str] = None) -> bool:
    """Krog, ki ga je poslal hub (trust.update ali odgovor na prijavo). [oznaka]: oznaka odjave ob odprtju povezave; po
    poznejsi odjavi krog s te povezave ne velja."""
    return krog().zdruzi(tuj, pogoj=None if oznaka is None else lambda: oznaka_odjave() == oznaka)


def je_vpisan(device_id: str) -> bool:
    """Ali je ta naprava v krogu s SVOJIM trenutnim kljucem."""
    c = krog().clan(device_id)
    if not c:
        return False
    try:
        return c["kljuc"] == javni_kljuc_b64()
    except Exception:
        return False


def znan_id_za_nas_kljuc(razen: str = "") -> Optional[str]:
    """Kateri koli id (razen `razen`), pod katerim je nas kljuc ze v krogu (stari id, sorodnik), ali None."""
    try:
        kljuc = javni_kljuc_b64()
    except Exception:
        return None
    k = krog()
    with k._zaklep:
        for i, c in k.clani.items():
            if i != razen and k._veljaven(c) and c["kljuc"] == kljuc:
                return i
    return None


def je_umaknjen(device_id: str) -> bool:
    """Ali je naprava umaknjena iz kroga zaupanja te naprave (glej Krog.je_umaknjen)."""
    try:
        return krog().je_umaknjen(device_id)
    except Exception:
        return False


def lahko_s_podpisom(device_id: str) -> bool:
    """Ali se naprava lahko prijavi s podpisom: id je v krogu z nasim kljucem ali pa je nas kljuc v krogu
    pod drugim id-jem (stari id pred prehodom na id iz kljuca) - hub tak podpis sprejme in nov id vpise
    kot alias, seznanitev prezivi."""
    return je_vpisan(device_id) or znan_id_za_nas_kljuc(razen=device_id) is not None


def odstrani_napravo(krog: "Krog", id_naprave: str, nas: str) -> bool:
    """»Odstrani napravo« (gumb in trust.remove): vsi id-ji z istim kljucem gredo iz kroga, umik podpise `nas`."""
    clan = krog.clan_za_id(id_naprave)
    jedro = id_iz_kljuca(clan["kljuc"]) if clan else ""
    if jedro and jedro != nas:
        idji = [i for i in krog.json()["clani"] if (c := krog.clan(i)) and id_iz_kljuca(c["kljuc"]) == jedro]
        return all([krog.umakni(i, nas) for i in idji]) and krog.clan_za_id(jedro) is None
    if not clan and id_naprave[:len(nas)] != nas:
        return krog.umakni_neznano(id_naprave, nas)
    return False
