"""Najdbe pregleda CodeRabbit, kos 07 (20. 12. 2026): internet prek telefona - tok (okno toka, zadnji kos pred zaprtjem,
nedejavnost med cakanjem na okno in proracun) in krajevni posrednik (vrata nad 65535, vec zank sonde, pol uveljavljene
nastavitve, lastnik povezave iz /proc/net/tcp in /proc/net/tcp6).

Brez omrezja in brez naprav: ponudnik je lazen predmet, program je par vticnic, posrednik poslusa na 127.0.0.1,
nastavitve so v zacasni mapi. Tabeli povezav sta pravi (/proc/net/tcp*, samo branje) ali zacasna datoteka."""
import base64
import os
import socket
import struct
import threading
import time
import types

import pytest

from core import link_internet as li
from core import link_internet_posrednik as lp

ROK = 5.0


def _pocakaj(pogoj, rok=ROK):
    konec = time.monotonic() + rok
    while time.monotonic() < konec:
        if pogoj():
            return True
        time.sleep(0.01)
    return bool(pogoj())


# ---------------------------------------------------------------- tok (core/link_internet.py)

class _Upravitelj:
    """Kar Tok potrebuje od InternetPrekLinka: oddaja v Link (zapomni si sporocila) in proracun naprave."""

    def __init__(self, proracun=None):
        self.sporocila = []
        self.proracun = proracun or li.Proracun()

    def _oddaj(self, sporocilo):
        self.sporocila.append(sporocilo)
        return True

    def _proracun(self, _naprava):
        return self.proracun

    def _stej(self, _tok, _gor, _dol):
        pass

    def _odstrani(self, _tok):
        pass

    def podatki(self):
        return [s for s in self.sporocila if s["type"] == "internet.data"]


@pytest.fixture
def tok_in_program():
    """(tok, program, upravitelj): tok z okni, program je drugi konec para vticnic. Na koncu se vse zapre."""
    ustvarjeni = []

    def naredi(proracun=None):
        program, nas = socket.socketpair()
        program.settimeout(ROK)
        u = _Upravitelj(proracun)
        tok = li.Tok(u, "s1", "tel", "primer.test", 443, nas, True)
        tok._na_odprto("p1", "mobile")
        ustvarjeni.append((tok, program))
        return tok, program, u
    yield naredi
    for tok, program in ustvarjeni:
        tok.prekini("local", obvesti=False)
        program.close()


def _posiljaj(program, bajti):
    """Program pise v ozadju (vticnica se napolni, ko tok caka na okno)."""
    def delo():
        try:
            program.sendall(bajti)
        except OSError:
            pass
    threading.Thread(target=delo, daemon=True).start()


def test_kos_ne_gre_cez_okno_toka(tok_in_program):
    tok, program, u = tok_in_program()
    vsebina = os.urandom(li.OKNO_TOKA + 3 * li.NAJVEC_KOS)
    tok.zazeni()
    _posiljaj(program, vsebina)
    assert _pocakaj(lambda: tok._poslano >= li.OKNO_TOKA)
    time.sleep(0.2)                                   # brez potrditve ne sme naprej
    assert tok._poslano == li.OKNO_TOKA, "nepotrjenih %d B, okno toka je %d B" % (tok._poslano, li.OKNO_TOKA)
    # Potrditev, ki ni veckratnik kosa: naslednji kosi zapolnijo okno natanko do meje, tok pa ostane brez lukenj.
    tok._na_okno(40000)
    assert _pocakaj(lambda: tok._poslano >= 40000 + li.OKNO_TOKA)
    time.sleep(0.2)
    assert tok._poslano == 40000 + li.OKNO_TOKA
    kosi = u.podatki()
    assert [k["off"] for k in kosi] == [sum(len(base64.b64decode(p["data"])) for p in kosi[:i]) for i in range(len(kosi))]
    assert b"".join(base64.b64decode(k["data"]) for k in kosi) == vsebina[:tok._poslano]
    assert max(len(base64.b64decode(k["data"])) for k in kosi) <= li.NAJVEC_KOS


def test_zadnji_kos_pride_do_programa_pred_zaprtjem(tok_in_program):
    tok, program, _u = tok_in_program()
    pise, spusti = threading.Event(), threading.Event()
    pravi_pisi = tok._pisi

    def pocasen_pisi(kos):
        pise.set()                                    # kos je ze vzet iz vrste, programu se ni zapisan
        spusti.wait(ROK)
        return pravi_pisi(kos)
    tok._pisi = pocasen_pisi
    zadnji = os.urandom(5000)
    tok.zazeni()
    tok._na_podatke(zadnji, 0)
    assert pise.wait(ROK)
    tok._na_eof()                                     # ponudnik je koncal
    program.shutdown(socket.SHUT_WR)                  # program je koncal: nit »gor« dobi konec in preveri, ali je vse
    assert _pocakaj(lambda: tok._konec_gor)
    time.sleep(0.1)
    assert not tok.koncan, "tok se je zaprl, medtem ko se zadnji kos se pise programu"
    spusti.set()
    dobil = b""
    while len(dobil) < len(zadnji):
        kos = program.recv(65536)
        if not kos:
            break
        dobil += kos
    assert dobil == zadnji
    assert tok.pocakaj(ROK) and tok.razlog == "done"


def _po_koncu_ponudnikove_smeri(tok):
    """Ponudnik je svojo smer koncal: nit »dol« odide in nedejavnosti toka ne preverja vec."""
    tok.zazeni()
    tok._na_eof()
    assert _pocakaj(lambda: tok._dol_koncal)


def test_polno_okno_brez_potrditve_se_konca_z_nedejavnostjo(tok_in_program, monkeypatch):
    monkeypatch.setattr(li, "NEDEJAVNOST_S", 0.3)
    tok, program, u = tok_in_program()
    _po_koncu_ponudnikove_smeri(tok)
    _posiljaj(program, bytes(li.OKNO_TOKA + 2 * li.NAJVEC_KOS))        # ponudnik nicesar ne potrdi
    assert tok.pocakaj(3.0), "tok caka na okno brez konca (poslano %d B)" % tok._poslano
    assert tok.razlog == "idle"
    assert (u.proracun.bajtov, u.proracun.okvirjev) == (0, 0), "zakup naprave je ostal"
    assert [s.get("reason") for s in u.sporocila if s["type"] == "internet.close"] == ["idle"]


def test_poln_proracun_naprave_se_konca_z_nedejavnostjo(tok_in_program, monkeypatch):
    monkeypatch.setattr(li, "NEDEJAVNOST_S", 0.3)
    tok, program, u = tok_in_program(li.Proracun(okvirjev=0))          # na poti do naprave ni prostora za noben okvir
    _po_koncu_ponudnikove_smeri(tok)
    program.sendall(b"zahteva")
    assert tok.pocakaj(3.0), "tok caka na proracun naprave brez konca"
    assert tok.razlog == "idle"
    assert u.podatki() == []


# ---------------------------------------------------------------- posrednik: vrata (core/link_internet_posrednik.py)

def test_zasedena_vrata_65535_ne_ustavijo_zagona():
    zasedena = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        zasedena.bind(("127.0.0.1", 65535))
        zasedena.listen(1)
    except OSError:
        pass                                          # vrata ima ze kdo drug: zasedena so tako ali tako
    p = lp.Posrednik(lambda _c, _z: None)
    try:
        vrata = p.zazeni(65535)                       # prej OverflowError pri poskusu 65536
        assert 0 < vrata < 65535 and p.tece
    finally:
        p.ustavi()
        zasedena.close()


# ---------------------------------------------------------------- posrednik: sonda

def test_ponoven_zagon_sonde_med_krogom_pusti_eno_zanko(monkeypatch):
    monkeypatch.setattr(lp, "SONDA_DELA_S", 0.02)
    monkeypatch.setattr(lp, "SONDA_NE_DELA_S", 0.02)
    v_krogu, spusti, klici = threading.Event(), threading.Event(), []

    def dosegljiv(_cilj, _rok):
        klici.append(1)
        if len(klici) == 1:                           # prvi krog prve zanke obstane, dokler ga preizkus ne spusti
            v_krogu.set()
            spusti.wait(ROK)
        return True
    niti = []
    s = lp.Sonda(lambda _d: None, cilji=(("a", 1),), dosegljiv=dosegljiv)
    s.potrebna = lambda: niti.append(threading.get_ident()) or True      # klice jo zanka, enkrat na krog
    try:
        s.zazeni()
        assert v_krogu.wait(ROK)
        s.ustavi()                                    # npr. preklop »izpad« -> »vedno« ...
        s.zazeni()                                    # ... in nazaj, se preden se je stari krog koncal
        spusti.set()
        time.sleep(0.2)
        del niti[:]
        time.sleep(0.3)
        assert len(set(niti)) == 1, "po ponovnem zagonu meri %d zank" % len(set(niti))
    finally:
        spusti.set()
        s.ustavi()


# ---------------------------------------------------------------- posrednik: nastavitve

def test_zavrnjena_zahteva_ne_spremeni_nobene_nastavitve(tmp_path):
    pot = tmp_path / "internet.json"
    u = lp.InternetUpravitelj(li.InternetPrekLinka(lambda _s: True), lambda: [], str(pot),
                              sonda=lp.Sonda(lambda _d: None, cilji=()),
                              nadzor=types.SimpleNamespace(ob_spremembi=None))
    prej = (u.nacin, u.izbrano, u.naprava, u.gneca, u.pot, u.sistemski_vklopljen)
    for zahteva in ({"nacin": "vedno", "pot": "po-zraku"}, {"gneca": "oddaje", "naprava": "tel", "pot": "po-zraku"},
                    {"nacin": "vedno", "gneca": "nekaj"}, {"nacin": "nekaj", "naprava": "tel"}):
        assert u.nastavi(**zahteva) == {"ok": False, "koda": "napacna_zahteva"}
        assert (u.nacin, u.izbrano, u.naprava, u.gneca, u.pot, u.sistemski_vklopljen) == prej, zahteva
    assert not pot.exists() and not u.posrednik.tece


# ---------------------------------------------------------------- posrednik: lastnik povezave

def _vrstica(st, krajevni, oddaljeni, uid):
    def konec(naslov, vrata):
        return "%08X:%04X" % (struct.unpack("=I", socket.inet_aton(naslov))[0], vrata)
    return ("%4d: %s %s 01 00000000:00000000 00:00000000 00000000 %5d        0 1234%d 1 0000 20 4 30 10 -1\n"
            % (st, konec(*krajevni), konec(*oddaljeni), uid, st))


@pytest.fixture
def tabela(tmp_path):
    """Tabela v zapisu /proc/net/tcp: povezava nasega programa in povezava drugega uporabnika z ISTIMI vrati z
    naslova 127.0.0.2 (vsa 127/8 je zanka), oboje na posrednik na 127.0.0.1:47890."""
    pot = tmp_path / "tcp"
    pot.write_text("  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
                   + _vrstica(0, ("127.0.0.1", 47890), ("127.0.0.1", 51000), 1000)
                   + _vrstica(1, ("127.0.0.1", 51000), ("127.0.0.1", 47890), 1000)
                   + _vrstica(2, ("127.0.0.2", 51000), ("127.0.0.1", 47890), 1001), encoding="ascii")
    return str(pot)


def test_lastnik_povezave_po_naslovu_in_vratih(tabela):
    assert lp.uid_odjemalca(("127.0.0.1", 51000), 47890, tabela) == 1000
    assert lp.uid_odjemalca(("127.0.0.2", 51000), 47890, tabela) == 1001, "povezava drugega uporabnika je dobila nas uid"


def test_povezava_brez_vrstice_v_berljivi_tabeli_nima_lastnika(tabela):
    uid = lp.uid_odjemalca(("127.0.0.1", 51001), 47890, tabela)
    assert uid is not None and uid != os.getuid() and uid < 0, "brez vrstice je povezava veljala za neznano in dovoljeno"
    assert lp.uid_odjemalca(("127.0.0.1", 51000), 47890, tabela + ".ni") is None      # tabele ni: ni mogoce vedeti


def test_prehodna_napaka_branja_tabele_ni_dovoljenje(tabela, monkeypatch):
    # Prevec odprtih datotek (to lahko povzroci tudi poplava povezav): tabela obstaja, lastnik pa ni dokazan.
    def poln(*_a, **_k):
        raise OSError(24, "Too many open files")
    monkeypatch.setattr(lp, "open", poln, raising=False)
    for pot in (tabela, ""):
        uid = lp.uid_odjemalca(("127.0.0.1", 51000), 47890, pot)
        assert uid is not None and uid != os.getuid() and uid < 0, "napaka branja je veljala za dovoljeno"
    assert lp.uid_odjemalca(("ni-naslov", 51000), 47890, "") != os.getuid()


class _Sprejeti:
    """Posrednik, ki si zapomni, katere zahteve je spustil do usmerjanja."""

    def __init__(self):
        self.cilji = []
        self.p = lp.Posrednik(lambda _c, zahteva: self.cilji.append(zahteva.host))
        self.vrata = self.p.zazeni(0)
        assert self.vrata

    def poskusi(self, druzina, naslov, cilj):
        """Program z vticnico `druzina` zahteva CONNECT; vrne, ko posrednik povezavo zapre."""
        try:
            c = socket.socket(druzina, socket.SOCK_STREAM)
        except OSError:
            pytest.skip("ni vticnic te druzine")
        with c:
            c.settimeout(ROK)
            try:
                c.connect((naslov, self.vrata))
            except OSError:
                pytest.skip("IPv6 na tem sistemu ni na voljo")
            try:
                c.sendall(("CONNECT %s:443 HTTP/1.1\r\n\r\n" % cilj).encode("ascii"))
                while c.recv(4096):
                    pass
            except OSError:
                pass


@pytest.fixture
def sprejeti():
    s = _Sprejeti()
    yield s
    s.p.ustavi()


def test_program_z_vticnico_ipv6_istega_uporabnika_sme(sprejeti):
    # Program z vticnico IPv6 (npr. Java) je v /proc/net/tcp6, ne v /proc/net/tcp: ne sme biti zavrnjen kot neznan.
    sprejeti.poskusi(socket.AF_INET, "127.0.0.1", "stiri.test")
    sprejeti.poskusi(socket.AF_INET6, "::ffff:127.0.0.1", "sest.test")
    assert sprejeti.cilji == ["stiri.test", "sest.test"]


def test_drug_uporabnik_ne_pride_mimo_z_vticnico_ipv6(sprejeti, monkeypatch):
    if not os.access("/proc/net/tcp6", os.R_OK):
        pytest.skip("ni /proc/net/tcp6")
    # Kot da posrednik tece pod drugim uporabnikom kot program: povezave tega procesa so zanj tuje.
    monkeypatch.setattr(lp.os, "getuid", lambda: 4_000_000)
    sprejeti.poskusi(socket.AF_INET, "127.0.0.1", "stiri.test")
    sprejeti.poskusi(socket.AF_INET6, "::ffff:127.0.0.1", "sest.test")
    assert sprejeti.cilji == [], "tuj program je prisel do posrednika: %r" % sprejeti.cilji
