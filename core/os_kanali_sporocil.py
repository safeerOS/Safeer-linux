"""Vgrajeni kanali v Sporocilih Safeer OS: spletni klepeti (WhatsApp, Messenger, Telegram ...) in namizni programi
(Viber, Signal Desktop) kot del namizja - v istem procesu in v oknu Sporocil, ne v drugem oknu (lastnik, 15. 10. 2026:
»celovitost - vse je en proces«).

  * Spletni kanal je SpletnaAplikacija vgrajenega Spleta (core/os_splet.py): ista seja (ena prijava), zascita in
    dovoljenja kot Splet; pojavna okna za prijavo pri aplikaciji, navadne povezave v Splet, prenosi v Prejeme.
  * Namizni program se zazene (ce ze tece, se uporabi njegovo okno) in njegovo okno se vstavi v Sporocila
    (core/vstavi_okno.py, X11). Na Waylandu vgradnja ni mogoca: program ostane v svojem oknu in vmesnik to pove.
  * Kanali se nalozijo ob zagonu namizja (ko je namizje izrisano, zaporedoma po dva) in tecejo ves cas v realnem casu
    (brez dusenja skritih strani); izklopljen kanal ali izklopljena Sporocila: nic se ne nalozi, nic ne tece.
  * Neprebrano: naslov strani (spletni_klepeti.neprebrano) oziroma splosni viri D-Bus za programe
    (core/znacke_programov.py); zadnje znano stevilo se shrani, da je znacka pravilna ze ob zagonu.
  * Mesto v oknu: stran Sporocil (HTML) pove pravokotnik vsebine (CSS px); kanal je v Gtk.Stack nad stranjo
    (Gtk.Overlay okna Sporocil) na tem mestu. Ko je odprt sloj strani (pogovorno okno), se kanal skrije.
"""
from __future__ import annotations

import os
import threading
import time
from typing import Callable, Dict, Optional

from core import katalog_storitev, namizni_programi, spletni_klepeti
from core.sporocila import vklop

#: Najvec kanalov, ki se hkrati nalagajo ob zagonu (lastnik: »zaporedoma ali po dva hkrati«).
HKRATI_OB_ZAGONU = 2
#: Ce kanal ne javi konca nalaganja, naslednji pride na vrsto po tem casu.
NALAGANJE_NAJDLJE_S = 12
#: Koliko casa iscemo okno zagnanega programa.
OKNO_PROGRAMA_S = 60
#: Viri stevila neprebranih (manjse = prednost).
VIR_ZNACKA, VIR_PLADENJ, VIR_OBVESTILA, VIR_NASLOV = 1, 2, 3, 4


class _Kanal:
    """Zivi kanal (ustvarjen pogled ali zagnan program)."""

    def __init__(self, podatki: dict) -> None:
        self.podatki = podatki
        self.aplikacija = None          # SpletnaAplikacija
        self.program: Optional[dict] = None   # najdba (namizni_programi.najdi)
        self.okno = None                # VstavljenoOkno
        self.gradnik = None             # kar gre v sklad nad stranjo
        self.nalozen = False
        self.vgrajeno = True            # namizni program na Waylandu: False
        self.vir = VIR_NASLOV + 1
        self.obvestil = 0               # vir 3: obvestila programa od zadnjega odprtja kanala
        self.iskanje = 0
        self.zagnani: list = []         # PID-i procesov, ki jih je zagnal Safeer (preverba lastnika okna)
        self.pid = 0                    # _NET_WM_PID vstavljenega okna programa (poraba kanala, plosca »Info«)


class KanaliSporocil:
    def __init__(self, Gtk, GLib, Gio, jedro: Callable[[], object], shramba, jezik: Callable[[], str],
                 dogodek: Callable[[str, object], None], odpri_kanal: Callable[[str], None],
                 obvestila=None) -> None:
        self.Gtk, self.GLib, self.Gio = Gtk, GLib, Gio
        self.jedro, self.jezik, self.dogodek, self.odpri_kanal = jedro, jezik, dogodek, odpri_kanal
        if obvestila is None:
            from core import obvestila as _o
            obvestila = _o
        self.obvestila = obvestila
        self.kanali = spletni_klepeti.Kanali(shramba)
        self.zivi: Dict[str, _Kanal] = {}
        #: id(pogled strani) -> {"prekrivanje", "sklad", "pogled", "kanal"}
        self.plasti: Dict[int, dict] = {}
        self._vrsta: list = []
        self._nalaga: set = set()
        self._znacke = None
        self._ikone_tecejo = False
        self._ikone_poskusene: set = set()
        #: Cas zacetka nalaganja posameznega kanala (meritev casa do vsebine).
        self.casi: Dict[str, dict] = {}
        #: Poraba kanalov (core/os_poraba_kanalov.PorabaKanalov, nastavi gostitelj): zivi kanali ji povedo zase.
        self.poraba = None

    # ------------------------------------------------------------------ stanje
    @staticmethod
    def vklopljena() -> bool:
        return vklop.sporocila_vklopljena()

    def seznam(self) -> list:
        """Kanali za stran: shranjeni podatki + ali je nalozen, vgrajen, namescen, ikona."""
        izid = []
        from core import ikone_strani
        manjkajo = []
        for k in self.kanali.seznam():
            z = self.zivi.get(k["id"])
            vnos = spletni_klepeti.po_id(k["katalog"]) or {}
            program = spletni_klepeti.je_program(vnos)
            d = dict(k, vrsta="program" if program else "splet", nalozen=bool(z and z.nalozen),
                     vgrajeno=bool(z.vgrajeno) if z else namizni_programi.x11_seja() or not program,
                     ikona="")
            if program:
                # Zivi kanal programa je program ze nasel; sicer iskanje (mape menija, AppImage) - seznam gre strani ob
                # vsaki spremembi znacke, zato brez iskanja po disku za zive kanale.
                d["namescen"] = (z is not None and z.program is not None) or \
                    namizni_programi.najdi(vnos["program"], k.get("pot", "")) is not None
            elif k["url"]:
                d["ikona"] = ikone_strani.iz_predpomnilnika(k["url"])
                if not d["ikona"]:
                    manjkajo.append(k["url"])
                    # Do prenosa ikone strani: ikona iz kataloga (core/katalog_storitev, brez omrezja).
                    d["ikona"] = katalog_storitev.ikona(k["katalog"])
            izid.append(d)
        manjkajo = [u for u in manjkajo if u not in self._ikone_poskusene]
        if manjkajo:
            self._prenesi_ikone(manjkajo)
        return izid

    def katalog(self) -> list:
        """Katalog za carovnik (spletni_klepeti.za_vmesnik) z »namescen« za namizne programe in ikono strani, ce je ze v
        predpomnilniku (core/ikone_strani). Odprtje kataloga NE klice strani storitev (zasebnost pred udobjem - lastnik,
        15. 10. 2026): ikono strani kanal dobi sele, ko je dodan (seznam); do takrat ikona iz kataloga
        (core/katalog_storitev, ze na disku), sicer ploscica z zacetnico."""
        from core import ikone_strani
        izid = []
        for v in spletni_klepeti.za_vmesnik(self.jezik()):
            v = dict(v, ikona="")
            if v.get("program"):
                v["namescen"] = namizni_programi.najdi(v["program"]) is not None
            if v.get("splet"):
                v["ikona"] = ikone_strani.iz_predpomnilnika(v["splet"]) or katalog_storitev.ikona(v["id"])
            izid.append(v)
        return izid

    def neprebrano_skupaj(self) -> int:
        if not self.vklopljena():
            return 0
        return sum(int(k.get("neprebrano") or 0) for k in self.kanali.seznam() if k.get("vklopljen"))

    def zasciteni(self) -> set:
        """Registrirane domene dodanih spletnih kanalov: njihove prijave in shrambe brisanje Spleta ne izbrise."""
        from core import pojavna_okna
        return {pojavna_okna.osnova(pojavna_okna.gostitelj(k["url"])) for k in self.kanali.seznam() if k.get("url")}

    def _sporoci(self) -> None:
        try:
            self.dogodek("kanaliSporocil", self.seznam())
        except Exception as e:  # noqa: BLE001
            print("[Sporocila] dogodek kanalov:", e, flush=True)

    # ------------------------------------------------------------------ urejanje (most strani)
    def dodaj(self, katalog: str = "", url: str = "", ime: str = "", pot: str = "") -> list:
        if not self.vklopljena():
            raise ValueError("izklopljeno")
        if pot and not namizni_programi.je_izvrsljiva(pot):
            raise ValueError("pot")
        k = self.kanali.dodaj(katalog=katalog, url=url, ime_kanala=ime, jezik=self.jezik(), pot=pot)
        self._ustvari(k)
        self._sporoci()
        return self.seznam()

    def odstrani(self, kid: str, izbrisi_podatke: bool = False) -> list:
        k = self.kanali.najdi(kid)
        self._unici(kid)
        if k is not None and izbrisi_podatke and k.get("url"):
            self._izbrisi_podatke_strani(k["url"])
        self.kanali.odstrani(kid)
        self._sporoci()
        return self.seznam()

    def preimenuj(self, kid: str, ime: str) -> list:
        self.kanali.preimenuj(kid, ime)
        self._sporoci()
        return self.seznam()

    def premakni(self, kid: str, smer: int) -> list:
        self.kanali.premakni(kid, smer)
        self._sporoci()
        return self.seznam()

    def vklopi(self, kid: str, vklopljen: bool) -> list:
        """Vklop ga takoj nalozi; izklop ga sprosti (pogled unicen, ne le skrit)."""
        k = self.kanali.vklopi(kid, bool(vklopljen))
        if vklopljen and self.vklopljena():
            self._ustvari(k)
        else:
            self._unici(kid)
            self.kanali.zapomni_neprebrano(kid, 0)
        self._sporoci()
        return self.seznam()

    def izbrisi_podatke(self, kid: str) -> list:
        """»Izbrisi podatke kanala«: prijava, shranjena sporocila in predpomnilnik te strani; kanal se nalozi znova."""
        k = self.kanali.najdi(kid)
        if k is None or not k.get("url"):
            raise ValueError("kanal")

        def znova():
            z = self.zivi.get(kid)
            if z is not None and z.aplikacija is not None:
                z.aplikacija.domov()
        self._izbrisi_podatke_strani(k["url"], znova)
        return self.seznam()

    def _izbrisi_podatke_strani(self, url: str, ob_koncu=None) -> None:
        from core import pojavna_okna
        splet = self.jedro()
        if splet is None:
            return
        domena = pojavna_okna.osnova(pojavna_okna.gostitelj(url))
        splet.izbrisi_strani(0, lambda ime: ime == domena, ob_koncu)

    # ------------------------------------------------------------------ nalaganje ob zagonu
    def zazeni_vse(self) -> None:
        """Vsi vklopljeni kanali, zaporedoma po HKRATI_OB_ZAGONU z nizko prednostjo (namizje je ze izrisano)."""
        if not self.vklopljena():
            return
        self._vrsta = [k["id"] for k in self.kanali.seznam() if k.get("vklopljen") and k["id"] not in self.zivi]
        self._naslednji()

    def _naslednji(self) -> None:
        while self._vrsta and len(self._nalaga) < HKRATI_OB_ZAGONU:
            kid = self._vrsta.pop(0)
            self._nalaga.add(kid)

            def zdaj(kid=kid):
                k = self.kanali.najdi(kid)
                if k is not None and k.get("vklopljen") and self.vklopljena():
                    self._ustvari(k)
                else:
                    self._nalozeno(kid)
                return False
            self.GLib.idle_add(zdaj, priority=self.GLib.PRIORITY_LOW)

            def rok(kid=kid):
                self._nalozeno(kid)
                return False
            self.GLib.timeout_add_seconds(NALAGANJE_NAJDLJE_S, rok)

    def _nalozeno(self, kid: str) -> None:
        if kid in self._nalaga:
            self._nalaga.discard(kid)
            self._naslednji()

    def ustavi_vse(self) -> None:
        """Sporocila izklopljena: vsi kanali se sprostijo."""
        self._vrsta = []
        for kid in list(self.zivi):
            self._unici(kid)

    # ------------------------------------------------------------------ ustvarjanje in unicenje
    def preklici(self, kid: str) -> list:
        """»Preklici dodajanje«: kanal, ki se ni v uporabi (dodan, prijava ni koncana), gre stran. Podatkov strani ne
        brisemo - seja je skupna s Spletom (prijava v Spletu ostane). Kanala v uporabi ta pot nikoli ne odstrani."""
        k = self.kanali.najdi(kid)
        if k is None:
            return self.seznam()
        if not k.get("caka"):
            raise ValueError("v_uporabi")
        return self.odstrani(kid, False)

    def _prijava_koncana(self, kid: str) -> bool:
        """Spletni kanal je na svoji strani (npr. mail.google.com, ne accounts.google.com): prijava je koncana.
        Namizni program nima prijave v Safeerju: v uporabi je, ko ga je uporabnik videl."""
        k = self.kanali.najdi(kid)
        z = self.zivi.get(kid)
        if k is None or z is None:
            return False
        if z.aplikacija is None:
            return z.program is not None or z.okno is not None
        return spletni_klepeti.ista_stran(z.aplikacija.uri() or "", k.get("url") or "")

    def _potrdi_ce_v_uporabi(self, kid: Optional[str]) -> None:
        if not kid:
            return
        k = self.kanali.najdi(kid)
        if k is not None and k.get("caka") and self._prijava_koncana(kid) and self.kanali.potrdi(kid):
            self._sporoci()

    def _ustvari(self, k: dict) -> Optional[_Kanal]:
        if k["id"] in self.zivi:
            return self.zivi[k["id"]]
        vnos = spletni_klepeti.po_id(k.get("katalog", "")) or {}
        z = _Kanal(k)
        self.casi[k["id"]] = {"zacetek": time.monotonic()}
        if spletni_klepeti.je_program(vnos):
            if not self._ustvari_program_zivo(z, vnos):
                self._nalozeno(k["id"])
                return None
        else:
            splet = self.jedro()
            if splet is None:      # brez peskovnika WebKit ni vgrajenega Spleta (glej safeer_os._peskovnik_na_voljo)
                self._nalozeno(k["id"])
                return None
            kid = k["id"]
            z.aplikacija = splet.aplikacija(k["url"], ob_naslovu=lambda n, kid=kid: self._naslov(kid, n, VIR_NASLOV),
                                            ob_obvestilu=lambda n, b, klik, kid=kid: self._obvestilo(kid, n, b, klik))
            z.aplikacija.pogled.connect("load-changed", lambda p, d, kid=kid: self._nalaganje(kid, p, d))
            z.gradnik = z.aplikacija.gradnik
            self._tipke_preklica(z.aplikacija.pogled, kid)
        self.zivi[k["id"]] = z
        if self.poraba is not None:
            self.poraba.prikljuci(k["id"], z)
        return z

    #: Esc in Nazaj (daljinec, tipka multimedijske tipkovnice) - keyval GDK.
    TIPKE_PREKLICA = (0xff1b, 0x1008ff26)

    def _tipke_preklica(self, gradnik, kid: str) -> None:
        """Fokus je v strani kanala, zato Esc ne pride do strani Safeer OS: ujamemo ga tu (pred stranjo kanala), a
        samo dokler kanal caka (prijava ni koncana) - takrat stran dobi dogodek »kanalPreklici«. Kanal v uporabi tipke
        dobi nespremenjene (Esc v klepetu zapre okno odgovora ...)."""
        try:
            ctl = self.Gtk.EventControllerKey()
            ctl.set_propagation_phase(self.Gtk.PropagationPhase.CAPTURE)
            ctl.connect("key-pressed", lambda _c, keyval, _koda, _stanje, kid=kid: self._tipka(kid, keyval))
            gradnik.add_controller(ctl)
        except Exception as e:  # noqa: BLE001 - brez tipke ostane gumb »Preklici dodajanje«
            print("[Sporocila] tipke kanala:", e, flush=True)

    def _tipka(self, kid: str, keyval: int) -> bool:
        if int(keyval) not in self.TIPKE_PREKLICA:
            return False
        k = self.kanali.najdi(kid)
        if k is None or not k.get("caka"):
            return False
        self.dogodek("kanalPreklici", kid)
        return True

    def _nalaganje(self, kid: str, _pogled, dogodek) -> None:
        if getattr(dogodek, "value_nick", "") != "finished":
            return
        z = self.zivi.get(kid)
        if z is not None and not z.nalozen:
            z.nalozen = True
            c = self.casi.get(kid)
            if c is not None and "vsebina_s" not in c:
                c["vsebina_s"] = round(time.monotonic() - c["zacetek"], 2)
            self._nalozeno(kid)
            self._sporoci()

    def _unici(self, kid: str) -> None:
        z = self.zivi.pop(kid, None)
        self._nalaga.discard(kid)
        if kid in self._vrsta:
            self._vrsta.remove(kid)
        if z is None:
            return
        if self.poraba is not None:
            self.poraba.pozabi(kid)
        for plast in self.plasti.values():
            if plast.get("kanal") == kid:
                plast["kanal"] = None
                plast["sklad"].set_visible(False)
        if z.aplikacija is not None:
            z.aplikacija.unici()
        if z.okno is not None:
            stars = z.gradnik.get_parent() if z.gradnik is not None else None
            z.okno.unici()          # okno programa nazaj na namizje (program se ne ustavi)
            if stars is not None:
                stars.remove(z.gradnik)
        if z.iskanje:
            self.GLib.source_remove(z.iskanje)
        if z.program is not None:
            self._uskladi_znacke()      # zadnji program izklopljen: opazovalec obvestil se ustavi
        try:
            from core import pomnilnik
            pomnilnik.obrezuj()
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ namizni programi
    def _ustvari_program(self, z: _Kanal, vnos: dict) -> bool:
        from core import vstavi_okno
        najdba = namizni_programi.najdi(vnos["program"], z.podatki.get("pot", ""))
        if najdba is None:
            return False
        z.program = najdba
        kid = z.podatki["id"]
        if not namizni_programi.x11_seja():
            # Wayland: okna drugega programa ni mogoce vstaviti - program v svojem oknu, vmesnik to pove (nikoli lazna
            # vgradnja). Zazene se samo, ce se ne tece.
            z.vgrajeno = False
            namizni_programi.zazeni(najdba)
            z.nalozen = True
            return True
        z.gradnik = self.Gtk.DrawingArea()
        z.gradnik.set_hexpand(True)
        z.gradnik.set_vexpand(True)
        z.okno = vstavi_okno.VstavljenoOkno(self.Gtk, self.GLib, z.gradnik,
                                            ob_naslovu=lambda n, kid=kid: self._naslov(kid, n, VIR_NASLOV),
                                            ob_koncu=lambda kid=kid: self._program_zaprl_okno(kid))
        try:
            x11 = vstavi_okno.X11()
        except OSError:
            z.vgrajeno = False
            namizni_programi.zazeni(najdba)
            z.nalozen = True
            return True
        okno = x11.najdi(najdba["razredi"], sprejmi=self._lastnik_okna(z))
        x11.zapri()
        if not okno:
            self._zazeni(z)      # ce program ze tece v pladnju, navadno pokaze svoje okno
        z.iskanje = self.GLib.timeout_add(500, self._isci_okno, kid, time.monotonic(), bool(okno))
        return True

    def _ustvari_program_zivo(self, z: _Kanal, vnos: dict) -> bool:
        """_ustvari_program in nato viri neprebranih (D-Bus) za vse zive programe."""
        ok = self._ustvari_program(z, vnos)
        if ok:
            self.zivi[z.podatki["id"]] = z
            self._uskladi_znacke()
        return ok

    def _isci_okno(self, kid: str, zacetek: float, takoj: bool) -> bool:
        from core import vstavi_okno
        z = self.zivi.get(kid)
        if z is None or z.okno is None:
            return False
        try:
            x11 = vstavi_okno.X11()
            okno = x11.najdi(z.program["razredi"], sprejmi=self._lastnik_okna(z))
            z.pid = x11.pid(okno) if okno else z.pid
            x11.zapri()
        except OSError:
            okno = 0
        if okno:
            z.iskanje = 0
            z.okno.vstavi(okno)
            z.nalozen = True
            c = self.casi.get(kid)
            if c is not None:
                c["vsebina_s"] = round(time.monotonic() - c["zacetek"], 2)
            self._naslov(kid, z.okno.naslov(), VIR_NASLOV)
            self._nalozeno(kid)
            self._sporoci()
            return False
        if time.monotonic() - zacetek > OKNO_PROGRAMA_S:
            z.iskanje = 0
            print("[Sporocila] okna programa ni:", z.podatki.get("ime"), flush=True)
            self._nalozeno(kid)
            return False
        return True

    def _zazeni(self, z: _Kanal) -> None:
        proces = namizni_programi.zazeni(z.program)
        if proces is not None:
            z.zagnani = (z.zagnani + [proces.pid])[-8:]

    @staticmethod
    def _lastnik_okna(z: _Kanal):
        """Okno vstavimo samo, ce pripada programu kanala (zagnal ga je Safeer ali je to ta program po imenu procesa),
        ne kateremukoli oknu z enakim WM_CLASS (pregled 15. 10. 2026)."""
        vnos = spletni_klepeti.po_id(z.podatki.get("katalog", "")) or {}
        return lambda pid: namizni_programi.pripada_programu(pid, z.program or {}, vnos.get("program") or {}, z.zagnani)

    def _program_zaprl_okno(self, kid: str) -> None:
        """Program je zaprl (unicil) svoje okno: ob naslednjem prikazu kanala ga poiscemo ali zazenemo znova."""
        z = self.zivi.get(kid)
        if z is not None:
            z.nalozen = False
            self._sporoci()

    def _uskladi_znacke(self) -> None:
        """Viri neprebranih namiznih programov (core/znacke_programov.py) tecejo samo, ko je vklopljen vsaj en kanal
        programa; opazovalec obvestil gleda samo obvestila teh programov (zasebnost, pregled 15. 10. 2026)."""
        programi = list(self._kanali_programa())
        if not programi:
            if self._znacke is not None:
                self._znacke.ustavi()
                self._znacke = None
            return
        if self._znacke is None:
            from core import znacke_programov
            self._znacke = znacke_programov.Poslusalec(self.Gio, self.GLib, ob_znacki=self._znacka,
                                                       ob_pladnju=self._pladenj, ob_obvestilu=self._obvestilo_programa)
        imena = set()
        for _kid, z, vnos in programi:
            imena |= self._imena_izvirna(z, vnos)
        self._znacke.nastavi_obvestila(imena)

    def _kanali_programa(self):
        for kid, z in self.zivi.items():
            if z.program is not None:
                yield kid, z, (spletni_klepeti.po_id(z.podatki.get("katalog", "")) or {})

    @staticmethod
    def _imena_izvirna(z: _Kanal, vnos: dict) -> set:
        """Imena, po katerih se program predstavi (WM_CLASS, ukaz, ime iz kataloga), v izvirni obliki."""
        p = vnos.get("program") or {}
        imena = {str(x) for x in list(p.get("razredi") or []) + list(p.get("ukazi") or []) + [vnos.get("ime", "")]}
        imena |= {os.path.basename(str(x)) for x in p.get("ukazi") or []}
        if z.program and z.program.get("ukaz"):
            imena.add(os.path.basename(z.program["ukaz"][0]))
        return {i for i in imena if i and "/" not in i}

    @classmethod
    def _imena(cls, z: _Kanal, vnos: dict) -> set:
        return {i.casefold() for i in cls._imena_izvirna(z, vnos)}

    def _znacka(self, desktop_id: str, n: int) -> None:
        for kid, z, vnos in self._kanali_programa():
            vnosi = set((vnos.get("program") or {}).get("vnosi") or [])
            if desktop_id in vnosi or (z.program and os.path.basename(z.program.get("vnos", "")) == desktop_id):
                self._stevilo(kid, n, VIR_ZNACKA)

    def _pladenj(self, ime: str, pozornost: bool) -> None:
        for kid, z, vnos in self._kanali_programa():
            if str(ime).casefold() in self._imena(z, vnos) and z.vir >= VIR_PLADENJ:
                self._stevilo(kid, max(1, int(self.kanali.najdi(kid).get("neprebrano") or 0)) if pozornost else 0,
                              VIR_PLADENJ)

    def _obvestilo_programa(self, app: str) -> None:
        for kid, z, vnos in self._kanali_programa():
            if str(app).casefold() in self._imena(z, vnos) and z.vir >= VIR_OBVESTILA:
                z.obvestil += 1
                self._stevilo(kid, z.obvestil, VIR_OBVESTILA)

    # ------------------------------------------------------------------ neprebrano in obvestila
    def _naslov(self, kid: str, naslov: str, vir: int) -> None:
        self._stevilo(kid, spletni_klepeti.neprebrano(naslov), vir)

    def _stevilo(self, kid: str, n: int, vir: int) -> None:
        z = self.zivi.get(kid)
        if z is None:
            return
        if vir > z.vir:
            return             # boljsi vir ze javlja stevilo (npr. LauncherEntry pred naslovom okna)
        z.vir = vir
        if self.kanali.zapomni_neprebrano(kid, n):
            self._sporoci()

    def _obvestilo(self, kid: str, naslov: str, besedilo: str, klik) -> None:
        """Spletno obvestilo kanala gre skozi obvestila Safeer OS; klik odpre Sporocila na tem kanalu."""
        k = self.kanali.najdi(kid)
        if k is None or not k.get("vklopljen") or not self.vklopljena():
            return
        ime = k.get("ime") or ""
        glava = naslov if (not ime or ime.casefold() in naslov.casefold()) else "%s · %s" % (ime, naslov)

        def kliknjeno():
            try:
                klik()
            except Exception:  # noqa: BLE001 - obvestilo strani je ze zaprto
                pass
            self.odpri_kanal(kid)
        self.obvestila.poslji(glava or ime, besedilo, "safeer-kanal-" + kid, privzeto=kliknjeno)

    def odprt(self, kid: str) -> None:
        """Uporabnik je odprl kanal: stevec obvestil (vir 3) se ponastavi."""
        z = self.zivi.get(kid)
        if z is not None and z.vir == VIR_OBVESTILA:
            z.obvestil = 0
            self._stevilo(kid, 0, VIR_OBVESTILA)

    # ------------------------------------------------------------------ mesto nad stranjo
    def plast(self, pogled, prekrivanje) -> dict:
        p = self.plasti.get(id(pogled))
        if p is None:
            sklad = self.Gtk.Stack()
            sklad.set_transition_type(self.Gtk.StackTransitionType.NONE)
            # Izrecno: sklad ne sme razsiriti prekrivanja (glavno okno zozi stran za Splet, glej _pokazi_spletni_nacin).
            sklad.set_hexpand(False)
            sklad.set_vexpand(False)
            sklad.set_halign(self.Gtk.Align.FILL)
            sklad.set_valign(self.Gtk.Align.FILL)
            sklad.set_visible(False)
            prekrivanje.add_overlay(sklad)
            p = self.plasti[id(pogled)] = {"prekrivanje": prekrivanje, "sklad": sklad, "pogled": pogled, "kanal": None}
            pogled.connect("destroy", lambda *_: self.plasti.pop(id(pogled), None))
        return p

    def pokazi(self, pogled, prekrivanje, kid: str, pravokotnik: dict) -> dict:
        """Kanal na mestu vsebine strani. Kanal, ki se ni nalozen (izklopljen in vklopljen, zagon se tece), se ustvari."""
        if not self.vklopljena():
            return {"ok": False, "razlog": "izklopljeno"}
        k = self.kanali.najdi(kid)
        if k is None or not k.get("vklopljen"):
            return {"ok": False, "razlog": "kanal"}
        z = self.zivi.get(kid) or self._ustvari(k)
        if z is None:
            vnos = spletni_klepeti.po_id(k.get("katalog", "")) or {}
            return {"ok": False, "razlog": "program" if spletni_klepeti.je_program(vnos) else "splet"}
        self.odprt(kid)
        if not z.vgrajeno:
            if z.program is not None:
                namizni_programi.zazeni(z.program)     # okno programa pride naprej (program z enim primerkom)
            return {"ok": True, "vgrajeno": False}
        if z.okno is not None and not z.okno.okno and not z.iskanje:
            self._ustvari_program_okno(z)   # program je medtem zaprl okno: poiscemo ga ali ga zazenemo znova
        p = self.plast(pogled, prekrivanje)
        stars = z.gradnik.get_parent()
        if stars is not p["sklad"]:
            if stars is not None:
                stars.remove(z.gradnik)
            p["sklad"].add_named(z.gradnik, kid)
        p["sklad"].set_visible_child(z.gradnik)
        p["kanal"] = kid
        self.polozaj(pogled, pravokotnik)
        p["sklad"].set_visible(True)
        if z.aplikacija is not None:
            z.aplikacija.pogled.grab_focus()
        if self.poraba is not None:
            self.poraba.ob_prikazu(kid)      # proces kanala se ni znan (plosca »Info«): sonda zdaj
        return {"ok": True, "vgrajeno": True}

    def _ustvari_program_okno(self, z: _Kanal) -> bool:
        if z.program is None:
            return False
        self._zazeni(z)
        z.iskanje = self.GLib.timeout_add(500, self._isci_okno, z.podatki["id"], time.monotonic(), False)
        return True

    def polozaj(self, pogled, r: dict) -> None:
        p = self.plasti.get(id(pogled))
        if p is None or not isinstance(r, dict):
            return
        try:
            merilo = float(r.get("dpr") or 1) / max(1, int(pogled.get_scale_factor() or 1))
            x, y, w, h = (float(r.get(k) or 0) for k in ("x", "y", "w", "h"))
            vw, vh = float(r.get("vw") or 0), float(r.get("vh") or 0)
        except (TypeError, ValueError):
            return
        s = p["sklad"]
        s.set_margin_start(max(0, round(x * merilo)))
        s.set_margin_top(max(0, round(y * merilo)))
        s.set_margin_end(max(0, round((vw - x - w) * merilo)))
        s.set_margin_bottom(max(0, round((vh - y - h) * merilo)))

    def skrij(self, pogled) -> None:
        p = self.plasti.get(id(pogled))
        if p is not None:
            # Uporabnik je zapustil kanal, ki je na svoji strani (prijavljen): zdaj je v uporabi, brez »Preklici«.
            self._potrdi_ce_v_uporabi(p.get("kanal"))
            p["sklad"].set_visible(False)
            p["kanal"] = None

    def odpni(self, pogled) -> None:
        """Pogled strani se sprosti: kanali ostanejo zivi (zivi/gradnik), le odpnemo jih od plasti te strani; naslednji
        pokazi() jih vstavi v novo plast."""
        p = self.plasti.pop(id(pogled), None)
        if p is None:
            return
        sklad = p["sklad"]
        otrok = sklad.get_first_child()
        while otrok is not None:
            naslednji = otrok.get_next_sibling()
            sklad.remove(otrok)
            otrok = naslednji

    def ukaz(self, kid: str, ukaz: str) -> bool:
        z = self.zivi.get(kid)
        if z is None or z.aplikacija is None:
            return False
        a = z.aplikacija
        if ukaz == "nazaj":
            a.nazaj()
        elif ukaz == "osvezi":
            a.osvezi()
        elif ukaz == "domov":
            a.domov()
        elif ukaz == "splet":
            self.jedro().odpri_zunaj(a.uri() or z.podatki["url"])
        else:
            return False
        return True

    def koncaj(self) -> None:
        """Konec Safeer OS: okna programov nazaj na namizje (programi tecejo naprej), poslusalec D-Bus ustavljen."""
        for z in list(self.zivi.values()):
            if z.okno is not None:
                z.okno.unici()
        if self._znacke is not None:
            self._znacke.ustavi()
            self._znacke = None

    # ------------------------------------------------------------------ ikone
    def _prenesi_ikone(self, naslovi: list, dogodek: str = "") -> None:
        if self._ikone_tecejo:
            return
        self._ikone_tecejo = True
        self._ikone_poskusene.update(naslovi[:30])
        naslovi = naslovi[:30]

        def delo():
            from core import ikone_strani
            novih = 0
            for url in naslovi:
                try:
                    ikona = ikone_strani.ikona_strani(url)
                except Exception:  # noqa: BLE001 - brez omrezja ali stran brez ikone: ostane zacetnica
                    ikona = ""
                if ikona:
                    ikone_strani.shrani(url, ikona)
                    novih += 1
            if self.GLib is None:                  # brez glavne zanke (preizkus brez GLib): koncamo kar tu
                self._ikone_tecejo = False
                return
            self.GLib.idle_add(lambda: (self._ikone_konec(novih, dogodek), False)[1])
        threading.Thread(target=delo, name="safeer-ikone-kanalov", daemon=True).start()

    def _ikone_konec(self, novih: int, dogodek: str = "") -> None:
        self._ikone_tecejo = False
        if novih:
            self._sporoci()
            if dogodek:
                try:
                    self.dogodek(dogodek, None)
                except Exception as e:  # noqa: BLE001
                    print("[Sporocila] dogodek kataloga:", e, flush=True)
