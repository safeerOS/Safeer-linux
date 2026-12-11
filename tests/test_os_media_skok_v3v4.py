"""PreverjenSkok (prenos virov v os_media): ista pravila kot varen_naslov za vdelan IPv4, 169.254 in zanko."""
import urllib.error
import urllib.request
from unittest import mock

import pytest

from core import os_media


def _skok(zacetni, domace, cilj, naslov):
    zahteva = urllib.request.Request(zacetni)
    zahteva._safeer_domace = domace
    with mock.patch.object(os_media, "_naslovi_skoka", return_value=[naslov]):
        return os_media.PreverjenSkok().redirect_request(zahteva, None, 302, "Found", {}, cilj)


@pytest.mark.parametrize("naslov", ["::10.0.0.1", "64:ff9b::192.168.1.1"])
def test_javni_streznik_ne_preusmeri_na_vdelan_zasebni_naslov(naslov):
    with pytest.raises(urllib.error.HTTPError):
        _skok("http://javen.example/", False, "http://skok.example/", naslov)


@pytest.mark.parametrize("cilj,naslov", [("http://169.254.169.254/x", "169.254.169.254"),
                                         ("http://127.0.0.1:37700/x", "127.0.0.1"),
                                         ("http://skok.example/x", "::1")])
def test_domaci_streznik_ne_preusmeri_na_metapodatke_ali_ta_racunalnik(cilj, naslov):
    with pytest.raises(urllib.error.HTTPError):
        _skok("http://192.168.1.20/", True, cilj, naslov)


def test_domaca_preusmeritev_in_zanka_z_zanke_delata():
    assert _skok("http://192.168.1.20/", True, "http://192.168.1.21/x", "192.168.1.21")
    assert _skok("http://127.0.0.1:8096/", True, "http://127.0.0.1:8096/x", "127.0.0.1")


@pytest.mark.parametrize("ime", ["nas.local.", "x.localhost"])
def test_javni_streznik_ne_preusmeri_na_krajevno_ime(ime):
    with pytest.raises(urllib.error.HTTPError):
        _skok("http://javen.example/", False, "http://%s/x" % ime, "93.184.215.14")
