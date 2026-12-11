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


@pytest.mark.parametrize("cilj", ["http://u:g@cdn.example/x", "http://a%2eb.example/x", "http://cdn.example:99999/x"])
def test_neveljaven_cilj_preusmeritve(cilj):
    with pytest.raises(urllib.error.HTTPError):
        _skok("http://javen.example/", False, cilj, "93.184.215.14")


@pytest.mark.parametrize("url", ["http://169.254.169.254/x", "http://meta.example/x", "http://a%2eb.example/x"])
def test_zacetni_naslov_ne_na_povezavno_lokalni(url):
    razresi = lambda *a, **k: [(2, 1, 6, "", ("169.254.169.254", 80))]  # noqa: E731
    with mock.patch.object(os_media.socket, "getaddrinfo", razresi), \
            mock.patch.object(os_media.socket, "create_connection") as povezi, \
            mock.patch.dict(os_media.os.environ, {}, clear=True):
        with pytest.raises(urllib.error.URLError):
            os_media.MediaCenter._download(None, url)
    povezi.assert_not_called()


def test_pripeta_povezava_ob_neujemanju_ne_gre_naprej():
    zahteva = urllib.request.Request("http://vir.example/x")
    zahteva.host = "vir.example"
    zahteva._safeer_pripeto = ("drug.example", 80, ["93.184.215.14"])
    razred = os_media._pripeta_povezava(os_media.http.client.HTTPConnection, zahteva)
    with pytest.raises(urllib.error.URLError):
        razred("vir.example")
