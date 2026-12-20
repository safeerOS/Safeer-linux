"""Pregled ecc, kos 10: add_server (core/os_media.py) pozabi skrivnost v zbirki (libsecret prek D-Bus, lahko traja ali
obvisi) sele PO sprostitvi zaklepa Medijskega centra, da druge niti ne cakajo nanj. Izid ostane enak: podvojen vnos
je zavrnjen, neuspel zapis vrze OSError, skrivnost je pozabljena.

Lazna zbirka skrivnosti z izmisljenimi vrednostmi, brez omrezja; vse datoteke v zacasni mapi."""
import threading

import pytest

from core import media_servers, os_media


class _Zbirka:
    """Lazna zbirka: ob vsaki pozabi iz DRUGE niti preveri, ali je zaklep mc._lock prost."""

    def __init__(self):
        self.mc = None
        self.izdane, self.pozabljene, self.pod_zaklepom = [], [], []

    def skrij(self, skrivnost):
        if not skrivnost:
            return ""
        self.izdane.append("oznaka-%d" % len(self.izdane))
        return self.izdane[-1]

    def pozabi(self, oznaka):
        prost = []

        def poskusi():
            if self.mc._lock.acquire(blocking=False):
                self.mc._lock.release()
                prost.append(True)
            else:
                prost.append(False)
        nit = threading.Thread(target=poskusi)
        nit.start()
        nit.join(2)
        if not prost[0]:
            self.pod_zaklepom.append(oznaka)
        self.pozabljene.append(oznaka)


@pytest.fixture
def strezniki(tmp_path, monkeypatch):
    z = _Zbirka()
    mc = os_media.MediaCenter(str(tmp_path), roots=[], secret_encryptor=z.skrij, secret_decryptor=lambda s: s,
                              secret_forget=z.pozabi)
    z.mc = mc
    monkeypatch.setattr(media_servers, "authenticate", lambda *a: {"token": "izmisljen-zeton", "user_id": "u1"})
    return mc, z


def _dodaj(mc):
    return mc.add_server("jellyfin", "Moj", "https://jf.example", "uporabnik", "izmisljeno-geslo")


def test_podvojen_vnos_pozabi_zunaj_zaklepa(strezniki):
    mc, z = strezniki
    assert _dodaj(mc)["ok"] is True
    r = _dodaj(mc)
    assert r["ok"] is False and r.get("podvojen") is True
    assert z.pozabljene == ["oznaka-1"]
    assert z.pod_zaklepom == []


def test_podvojitev_tik_pred_zapisom_pozabi_zunaj_zaklepa(strezniki, monkeypatch):
    mc, z = strezniki
    assert _dodaj(mc)["ok"] is True
    pravi, klicev = mc._load, []

    def nalozi():
        klicev.append(1)
        return {"osebni_strezniki": []} if len(klicev) == 1 else pravi()
    monkeypatch.setattr(mc, "_load", nalozi)
    r = _dodaj(mc)
    assert r["ok"] is False and r.get("podvojen") is True
    assert z.pozabljene == ["oznaka-1"]
    assert z.pod_zaklepom == []


def test_neuspel_zapis_pozabi_zunaj_zaklepa_in_vrze_oserror(strezniki, monkeypatch):
    mc, z = strezniki

    def poln_disk(_data):
        raise OSError("ni prostora")
    monkeypatch.setattr(mc, "_save", poln_disk)
    with pytest.raises(OSError, match="ni prostora"):
        _dodaj(mc)
    assert z.pozabljene == ["oznaka-0"]
    assert z.pod_zaklepom == []
