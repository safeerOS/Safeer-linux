"""Pregled 20. 12. 2026 (ob najdbah CodeRabbita, kos 7): varovalo uporabnika v releju Linka je gledalo samo
/proc/net/tcp. Program z vticnico IPv6 (povezan na ::ffff:127.0.0.1) je samo v /proc/net/tcp6, zato je veljal za
neznanega in sel mimo - tudi program drugega uporabnika."""
import os
import socket

import pytest

from core import link_rele

GLAVA = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
VRSTICA = "   0: %s:%04X %s:%04X 01 00000000:00000000 00:00000000 00000000  %d        0 1 1 0 0 0 0 0 0\n"


def _tabeli(tmp_path, monkeypatch, v4="", v6=""):
    a, b = tmp_path / "tcp", tmp_path / "tcp6"
    a.write_text(GLAVA + v4, encoding="ascii")
    b.write_text(GLAVA + v6, encoding="ascii")
    monkeypatch.setattr(link_rele, "_TABELE_TCP", ((str(a), False), (str(b), True)))


def test_drug_uporabnik_z_vticnico_ipv6_ni_neznan(tmp_path, monkeypatch):
    _tabeli(tmp_path, monkeypatch, v6=VRSTICA % (link_rele._ZANKA_V6, 0xA1B2, link_rele._ZANKA_V6, 0x1F90, 1001))
    assert link_rele._uid_lokalne_povezave(0xA1B2, 0x1F90) == 1001
    r = link_rele.LokalniRele.__new__(link_rele.LokalniRele)
    r.vrata = 0x1F90
    monkeypatch.setattr(os, "getuid", lambda: 1000)
    assert r._nas_proces(("127.0.0.1", 0xA1B2)) is False


def test_tuja_povezava_ipv6_z_istimi_vrati_ne_zavrne_nasega_programa(tmp_path, monkeypatch):
    # Povezava drugega uporabnika na oddaljen streznik IPv6 z istim parom vrat ni povezava na nas rele.
    drugje = "20010DB8000000000000000000000001"
    _tabeli(tmp_path, monkeypatch, v4=VRSTICA % ("0100007F", 0xA1B2, "0100007F", 0x1F90, 1000),
            v6=VRSTICA % (drugje, 0xC000, drugje, 0x1F90, 1001))
    assert link_rele._uid_lokalne_povezave(0xA1B2, 0x1F90) == 1000
    assert link_rele._uid_lokalne_povezave(0xC000, 0x1F90) is None


def test_brez_tabel_ostane_neznano_in_dovoljeno(tmp_path, monkeypatch):
    monkeypatch.setattr(link_rele, "_TABELE_TCP", ((str(tmp_path / "ni"), False), (str(tmp_path / "ni6"), True)))
    assert link_rele._uid_lokalne_povezave(1, 2) is None


def test_prava_povezava_z_vticnico_ipv6_ima_nas_uid():
    if not os.path.exists("/proc/net/tcp6") or not socket.has_ipv6:
        pytest.skip("brez IPv6 ali /proc/net/tcp6")
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    o = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    try:
        try:
            o.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            o.connect(("::ffff:127.0.0.1", s.getsockname()[1]))
        except OSError:
            pytest.skip("IPv4 v IPv6 ni na voljo")
        p, naslov = s.accept()
        try:
            assert link_rele._uid_lokalne_povezave(int(naslov[1]), s.getsockname()[1]) == os.getuid()
        finally:
            p.close()
    finally:
        o.close()
        s.close()
