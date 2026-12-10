"""Oddaljeni zaslon: naprave brez omreznega naslova za sliko sploh ne prosimo.

Slika gre neposredno z naprave. Naprava, dosegljiva samo prek Global Linka, naslova nima (tests/test_link_mesh_naslovi.py);
ce bi jo vseeno prosili, bi odprla vrata in zaman cakala, uporabnik pa bi dobil nerazumljivo napako.
"""
import os
import unittest
from unittest import mock

import safeer_control
from core import link_krog, link_pretok, link_rele


class _Link:
    def __init__(self, naprave, odgovor=None):
        self.naprave = naprave
        self.odgovor = odgovor or {"ok": True, "data": {"port": 40123, "fp": "ab" * 32, "token": "zeton-zeton-zeton"}}
        self.klici = []
        self.parametri = []

    def ukaz_pocakaj(self, naprava, dejanje, parametri, cas=6.0):
        self.klici.append((naprava, dejanje))
        self.parametri.append(parametri)
        return self.odgovor


def _control(naprave):
    control = safeer_control.SafeerControl.__new__(safeer_control.SafeerControl)
    control.link = _Link(naprave)
    return control


class NaslovNaprave(unittest.TestCase):
    def test_brez_naslova_naprave_ne_prosimo(self):
        for naslov in ("", "   ", None):
            control = _control([{"id": "pc-1", "ime": "Pisarna", "naslov": naslov}])
            izid = control._nova_oddaljena_seja("pc-1")
            self.assertFalse(izid["ok"])
            self.assertEqual(izid["koda"], "ni_naslova")
            self.assertIn("Pisarna", izid["message"])
            self.assertEqual(control.link.klici, [], "naprava ne sme dobiti screen.start")

    def test_z_naslovom_prosimo_in_vrnemo_naslov(self):
        control = _control([{"id": "pc-1", "ime": "Pisarna", "naslov": "192.0.2.74"}])
        izid = control._nova_oddaljena_seja("pc-1")
        self.assertTrue(izid["ok"], izid)
        self.assertEqual(izid["naslov"], "192.0.2.74")
        self.assertEqual(control.link.klici, [("pc-1", "screen.start")])

    def test_neznana_naprava(self):
        control = _control([])
        izid = control._nova_oddaljena_seja("pc-1")
        self.assertFalse(izid["ok"])
        self.assertEqual(control.link.klici, [])


class Zdoma(unittest.TestCase):
    """Naprava brez naslova, do katere pride Global Link (core/link_neposredno)."""

    ODGOVOR = {"ok": True, "data": {"port": 40123, "fp": "ab" * 32, "token": "zeton-zeton-zeton", "relay": True}}
    NAPRAVA = {"id": "pc-1", "ime": "Pisarna", "naslov": ""}

    def _control(self, odgovor):
        control = _control([self.NAPRAVA])
        control.link = _Link([self.NAPRAVA], odgovor)
        control._vrata_huba_naprave = lambda _id: (lambda: 4242)
        return control

    def test_prosimo_z_relay_in_damo_gledalcu_vrata(self):
        control = self._control(self.ODGOVOR)
        izid = control._nova_oddaljena_seja("pc-1")
        self.assertTrue(izid["ok"], izid)
        self.assertIs(control.link.parametri[0]["relay"], True)
        self.assertEqual(izid["vrata_huba"](), 4242)

    def test_star_gostitelj_brez_relay_dobi_stop(self):
        odgovor = {"ok": True, "data": {k: v for k, v in self.ODGOVOR["data"].items() if k != "relay"}}
        control = self._control(odgovor)
        izid = control._nova_oddaljena_seja("pc-1")
        self.assertFalse(izid["ok"])
        self.assertIn("Pisarna", izid["message"])
        self.assertEqual(control.link.klici, [("pc-1", "screen.start"), ("pc-1", "screen.stop")])


class VrataHubaNaprave(unittest.TestCase):
    KLJUC = "a2xqdWM="

    def _vrata(self, okolje="1", clan=True, umaknjen=False):
        control = _control([])
        krog = mock.Mock()
        krog.clan_za_id.return_value = {"kljuc": self.KLJUC} if clan else None
        tok = mock.Mock()
        tok.rele.return_value.vrata = 4242
        with mock.patch.dict(os.environ, {"SAFEER_GLOBAL_LINK": okolje}), \
                mock.patch.object(link_krog, "krog", return_value=krog), \
                mock.patch.object(link_krog, "je_umaknjen", return_value=umaknjen), \
                mock.patch.object(link_pretok, "pretok", return_value=tok):
            dobi = control._vrata_huba_naprave("pc-1")
            tok.rele.assert_not_called()          # vrata releja sele, ko jih gledalec potrebuje
            if dobi is not None:
                self.assertEqual(dobi(), 4242)
                tok.rele.assert_called_once_with(link_rele.id_iz_kljuca(self.KLJUC))
        return dobi

    def test_clan_kroga(self):
        self.assertIsNotNone(self._vrata())

    def test_izklopljen_global_link(self):
        self.assertIsNone(self._vrata(okolje="0"))

    def test_ni_v_krogu_ali_umaknjen(self):
        self.assertIsNone(self._vrata(clan=False))
        self.assertIsNone(self._vrata(umaknjen=True))


class NaslovIzSeznamaHuba(unittest.TestCase):
    """Hub programu na svojem racunalniku pripise 127.0.0.1. Kadar smo pripeti na Hub DRUGE naprave, je to naslov
    tiste naprave - ne nas. Starejsi Hubi zanko posljejo tudi odjemalcem od drugod."""

    def _link(self, hub):
        from unittest import mock
        from core import safeer_link
        link = safeer_link.SafeerLink.__new__(safeer_link.SafeerLink)
        link._hub = mock.Mock(return_value=hub)
        link._id = mock.Mock(return_value="jaz")
        link._odziv = mock.Mock()
        link._v_ozadju = lambda delo: delo()
        link.zapisi_stanje_za_os = mock.Mock()
        link.internet = None
        link.internet_upravitelj = None
        link.zvok = None
        # SafeerLink.__init__ ga vedno nastavi; od b3c51f9 (Sporocila: cakajoca brisanja) ga bere tudi seznam naprav.
        # Safeer Link brez Controla: brisanja Sporocil niso del tega preizkusa.
        link.control = False
        return link

    SEZNAM = {"type": "cast.devices", "devices": [
        {"id": "tablica", "name": "Tablica", "ip": "127.0.0.1", "capabilities": ["remote"]},
        {"id": "pc-2", "name": "Pisarna", "ip": "192.0.2.74", "capabilities": ["desktop"]},
        {"id": "daleč", "name": "Telefon", "ip": "", "capabilities": ["remote"]},
    ]}

    def test_hub_drugje(self):
        link = self._link("wss://192.0.2.72:8990/cast/ws")
        link._na_sporocilo_huba(self.SEZNAM)
        naslovi = {n["id"]: n["naslov"] for n in link.naprave_vse}
        self.assertEqual(naslovi, {"tablica": "192.0.2.72", "pc-2": "192.0.2.74", "daleč": ""})

    def test_svoj_hub(self):
        link = self._link("wss://127.0.0.1:8990/cast/ws")
        link._na_sporocilo_huba(self.SEZNAM)
        naslovi = {n["id"]: n["naslov"] for n in link.naprave_vse}
        self.assertEqual(naslovi["tablica"], "127.0.0.1")
        self.assertEqual(naslovi["pc-2"], "192.0.2.74")


if __name__ == "__main__":
    unittest.main()
