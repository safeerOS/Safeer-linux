"""Najdba G148 (rele): varovalo uporabnika v releju Linka je v /proc/net/tcp primerjalo samo vrata. Drug lokalni
uporabnik, ki zveze 127.0.0.2:P z istimi vrati P kot nasa povezava 127.0.0.1:P, je dobil uid prve vrstice (nas)
in sel mimo. Vrstica mora imeti tudi naslov odjemalca iz accept."""
import os

from core import link_rele

GLAVA = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
VRSTICA = "   0: %s:%04X %s:%04X 01 00000000:00000000 00:00000000 00000000  %d        0 1 1 0 0 0 0 0 0\n"
ZANKA, DRUGA = "0100007F", "0200007F"   # 127.0.0.1, 127.0.0.2 v zapisu jedra (x86/ARM, little-endian)


def _tabeli(tmp_path, monkeypatch, v4="", v6=""):
    a, b = tmp_path / "tcp", tmp_path / "tcp6"
    a.write_text(GLAVA + v4, encoding="ascii")
    b.write_text(GLAVA + v6, encoding="ascii")
    monkeypatch.setattr(link_rele, "_TABELE_TCP", ((str(a), False), (str(b), True)))


def _rele(monkeypatch):
    r = link_rele.LokalniRele.__new__(link_rele.LokalniRele)
    r.vrata = 0x1F90
    monkeypatch.setattr(os, "getuid", lambda: 1000)
    return r


def test_tuj_uporabnik_na_127_0_0_2_z_istimi_vrati_ne_gre_mimo(tmp_path, monkeypatch):
    _tabeli(tmp_path, monkeypatch, v4=VRSTICA % (ZANKA, 0xA1B2, ZANKA, 0x1F90, 1000)
            + VRSTICA % (DRUGA, 0xA1B2, ZANKA, 0x1F90, 1001))
    r = _rele(monkeypatch)
    assert r._nas_proces(("127.0.0.2", 0xA1B2)) is False
    assert r._nas_proces(("127.0.0.1", 0xA1B2)) is True


def test_nasa_povezava_ni_zavrnjena_zaradi_tuje_vrstice_pred_njo(tmp_path, monkeypatch):
    _tabeli(tmp_path, monkeypatch, v4=VRSTICA % (DRUGA, 0xA1B2, ZANKA, 0x1F90, 1001)
            + VRSTICA % (ZANKA, 0xA1B2, ZANKA, 0x1F90, 1000))
    assert _rele(monkeypatch)._nas_proces(("127.0.0.1", 0xA1B2)) is True


def test_nasa_vticnica_ipv6_na_ffff_127_0_0_1_ostane_nasa(tmp_path, monkeypatch):
    v6 = link_rele._ZANKA_V6
    _tabeli(tmp_path, monkeypatch, v6=VRSTICA % (v6, 0xA1B2, v6, 0x1F90, 1000))
    assert _rele(monkeypatch)._nas_proces(("127.0.0.1", 0xA1B2)) is True


def test_neposredna_pot_od_zunaj_preveri_tudi_naslov(tmp_path, monkeypatch):
    """Isti vzorec v core/link_neposredno.py (LokalniOdZunaj._sprejemaj): tuj uporabnik na 127.0.0.2 z istimi vrati."""
    import socket
    from core import link_neposredno
    _tabeli(tmp_path, monkeypatch, v4=VRSTICA % (ZANKA, 0xA1B2, ZANKA, 0x1F90, 1000)
            + VRSTICA % (DRUGA, 0xA1B2, ZANKA, 0x1F90, 1001))
    monkeypatch.setattr(os, "getuid", lambda: 1000)
    o = link_neposredno.LokalniOdZunaj.__new__(link_neposredno.LokalniOdZunaj)
    o._tece, o.zadnja_napaka, sprejeti = True, "", []
    o._povezava = lambda tcp, naslov, samo=False: sprejeti.append(naslov)
    a, b = socket.socketpair()
    b.close()

    class Streznik:
        n = 0

        def accept(self):
            self.n += 1
            if self.n > 1:
                o._tece = False
                raise OSError("konec")
            return a, ("127.0.0.2", 0xA1B2)

    o._sprejemaj(Streznik(), 0x1F90, False)
    assert o.zadnja_napaka == "tuj_uporabnik" and not sprejeti


class _EnaPovezava:
    """Poslusalec, ki sprejme eno povezavo z 127.0.0.1:0xA1B2, nato konca zanko lastnika `o`."""
    def __init__(self, o, tcp):
        self.o, self.tcp, self.n = o, tcp, 0

    def accept(self):
        self.n += 1
        if self.n > 1:
            self.o._tece = False
            raise OSError("konec")
        return self.tcp, ("127.0.0.1", 0xA1B2)


def _neposredna_sprejme(monkeypatch):
    import socket
    from core import link_neposredno
    monkeypatch.setattr(os, "getuid", lambda: 1000)
    o = link_neposredno.LokalniOdZunaj.__new__(link_neposredno.LokalniOdZunaj)
    o._tece, o.zadnja_napaka, sprejeti = True, "", []
    a, b = socket.socketpair()
    b.close()

    class Nit:
        def __init__(self, target=None, args=(), **k):
            self.args = args

        def start(self):
            sprejeti.append(self.args[1])
    monkeypatch.setattr(link_neposredno.threading, "Thread", Nit)
    o._sprejemaj(_EnaPovezava(o, a), 0x1F90, False)
    a.close()
    return bool(sprejeti), o.zadnja_napaka


def test_neznan_uporabnik_ne_gre_ne_v_rele_ne_v_neposredno_pot(tmp_path, monkeypatch):
    """Najdba S1 (24. 12. 2026): tabela jedra je berljiva, vrstice te povezave pa ni - lastnik ni dokazan."""
    _tabeli(tmp_path, monkeypatch)
    assert _rele(monkeypatch)._nas_proces(("127.0.0.1", 0xA1B2)) is False
    assert _neposredna_sprejme(monkeypatch) == (False, "tuj_uporabnik")


def test_vrstica_ki_jo_prvo_branje_izpusti_ni_zavrnitev(tmp_path, monkeypatch):
    """Branje tabele ni atomarno: nasa povezava, ki je prvic ni v izpisu, gre skozi ob drugem branju."""
    _tabeli(tmp_path, monkeypatch)
    odgovori = [None, 1000]
    monkeypatch.setattr(link_rele, "_uid_lokalne_povezave", lambda *a, **k: odgovori.pop(0))
    assert _rele(monkeypatch)._nas_proces(("127.0.0.1", 0xA1B2)) is True


def test_sistem_brez_tabele_deluje_kot_prej(tmp_path, monkeypatch):
    monkeypatch.setattr(link_rele, "_TABELE_TCP", ((str(tmp_path / "ni"), False),))
    assert _rele(monkeypatch)._nas_proces(("127.0.0.1", 0xA1B2)) is True
    assert _neposredna_sprejme(monkeypatch)[0] is True
