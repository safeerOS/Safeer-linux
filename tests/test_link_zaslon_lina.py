"""Seja "screen": "lina" (lastnik 17. 12. 2026): gledalec vidi Linin zaslon, uporabnik dela na monitorju.

Samo naprava iz ozjega kroga z zascitenim ukazom; zajem Lininega DISPLAY s piskotkom Line; brez vnosa, ploscka, zvoka
in KMS; kazalec v sliki (Linin zaslon nima uporabnikovega kazalca)."""
import os
import socket
import tempfile
import threading
import unittest
from unittest import mock

from core import link_daljinec, link_zaslon

LINA = {"DISPLAY": ":51", "XAUTHORITY": "/podatki/linin-zaslon.auth"}


class SejaLina(unittest.TestCase):
    def setUp(self):
        self.mapa = tempfile.TemporaryDirectory()
        self.z = link_zaslon.Zaslon(tls_mapa=self.mapa.name, ffmpeg="/bin/true", vklopljeno=True, kms=True)
        self.zajeto = []
        zajeto = self.zajeto
        izvirni_get = os.environ.get
        self.izvor = mock.Mock(return_value=(1920, 1080))
        self.popravki = [
            mock.patch.object(link_zaslon.Zaslon, "_streci", lambda self, *a: zajeto.append(a)),
            mock.patch("core.seja_prikaza.je_wayland", return_value=False),
            mock.patch.object(link_zaslon, "_deljeni_monitor", return_value=None),
            mock.patch.object(link_zaslon, "_izvor_zaslona", self.izvor),
            mock.patch.object(link_zaslon, "vaapi_naprava", return_value="/dev/dri/renderD128"),
            mock.patch.object(link_zaslon, "hevc_vaapi_mozen", return_value=False),
            mock.patch.object(link_zaslon, "gpu_lestvica_mozna", return_value=True),
            mock.patch.object(link_zaslon, "graficna_polni_razpon", return_value=False),   # sicer KMS zavrne ze razpon
            mock.patch.object(link_zaslon, "rob_gpu_mozen", return_value=False),
            mock.patch.object(link_zaslon, "privzeti_monitor", return_value="monitor.zvok"),
            mock.patch.object(link_zaslon, "kms_na_voljo", return_value=True),
            mock.patch.object(link_zaslon, "kms_monitorji", return_value=1),
            mock.patch.object(link_zaslon, "seja_aktivna", return_value=True),
            mock.patch.object(os.environ, "get",
                              side_effect=lambda k, d=None: ":0" if k == "DISPLAY" else izvirni_get(k, d)),
        ]
        for p in self.popravki:
            p.start()

    def tearDown(self):
        for p in reversed(self.popravki):
            p.stop()
        self.z.ustavi()
        self.mapa.cleanup()

    def test_lina_zajame_linin_zaslon_brez_vnosa_in_zvoka(self):
        seja = self.z.zacni("tv", cilj="lina", lina=LINA, zmoznosti=["kazalec"])
        self.assertEqual(seja["screen"], "lina")
        self.assertFalse(seja["input"])
        self.assertFalse(seja["gamepad"])
        self.assertIsNone(seja["audio"])
        self.assertNotIn("monitors", seja)
        posluh, ctx, ukaz, st, sestavi, kms, display = self.zajeto[-1]
        self.assertEqual(display, ":51")
        self.assertIsNone(kms, "kmsgrab bi zajel uporabnikov monitor")
        i = ukaz.index("-draw_mouse")
        self.assertEqual(ukaz[i + 1], "1", "Linin zaslon: kazalec v sliki, tudi ce gledalec zna kazalec")
        self.assertEqual(ukaz[ukaz.index("-i") + 1].split("+")[0], ":51")
        self.assertIsNone(self.z._kazalec_x11)
        self.assertTrue(self.z._brez_vnosa)
        self.assertEqual(self.z._okolje_zajema["DISPLAY"], ":51")
        self.assertEqual(self.z._okolje_zajema["XAUTHORITY"], LINA["XAUTHORITY"])
        self.assertEqual(self.izvor.call_args[0][0], ":51")
        self.assertEqual(self.izvor.call_args[1].get("okolje", {}).get("XAUTHORITY"), LINA["XAUTHORITY"])

    def test_lina_na_waylandu_ne_zajame_uporabnikovega_monitorja(self):
        with mock.patch("core.seja_prikaza.je_wayland", return_value=True), \
                mock.patch.object(link_zaslon.Zaslon, "_odpri_portal") as portal, \
                mock.patch.object(link_zaslon.Zaslon, "_na_drugem", return_value=True) as drugi:
            seja = self.z.zacni("tv", cilj="lina", lina=LINA)
            portal.assert_not_called()
            drugi.assert_not_called()
        self.assertEqual(seja["screen"], "lina")
        self.assertEqual(self.zajeto[-1][6], ":51")
        self.assertIsNone(self.z._geometrija_x11)

    def test_extended_samo_ko_seja_zajema_navidezni_monitor(self):
        nav = {"ime": "DVI-I-1-1", "x": 1920, "y": 0, "sirina": 1920, "visina": 1080}
        link_zaslon.nastavi_podaljsan("tv", "DVI-I-1-1")
        self.addCleanup(link_zaslon.nastavi_podaljsan)
        with mock.patch.object(link_zaslon, "_deljeni_monitor", side_effect=lambda izhod="": nav if izhod else None):
            self.assertTrue(self.z.zacni("tv").get("extended", False))
            self.assertFalse(self.z.zacni("telefon").get("extended", False), "druga naprava gleda primarni monitor")
        with mock.patch.object(link_zaslon, "_deljeni_monitor", return_value=None):
            self.assertFalse(self.z.zacni("tv").get("extended", False), "monitorja ni: brez tihega zrcaljenja kot podaljsek")

    def test_namizje_kot_prej(self):
        seja = self.z.zacni("tv", cilj="desktop")
        self.assertEqual(seja["screen"], "desktop")
        self.assertFalse(self.z._brez_vnosa)
        self.assertEqual(self.zajeto[-1][6], ":0")

    def test_lina_brez_zapisa_ni_mogoca(self):
        with self.assertRaises(RuntimeError):
            self.z.zacni("tv", cilj="lina", lina=None)


class VnosLina(unittest.TestCase):
    def test_brez_vnosa_noben_dogodek_ne_pride_do_racunalnika(self):
        z = link_zaslon.Zaslon()
        a, b = socket.socketpair()
        z._odjemalec = a
        z._brez_vnosa = True
        izvedeni = []
        z._vnos = mock.Mock(izvedi=lambda d: izvedeni.append(d) or True, mozno=False)
        z._plosek_dogodek = lambda d: izvedeni.append(d) or True
        z._medij = lambda o, d: izvedeni.append(d)
        z._nastavi_merilo = lambda o, d: izvedeni.append(d)
        for vrstica in (b'{"vrsta": "tocka", "x": 1, "y": 1}\n', b'{"vrsta": "tipka", "ime": "Return"}\n',
                        b'{"vrsta": "medij", "ukaz": "pavza"}\n', b'{"vrsta": "plosek", "gumb": "a"}\n'):
            b.sendall(vrstica)
        b.close()
        nit = threading.Thread(target=z._beri_vnos, args=(a,), daemon=True)
        nit.start()
        nit.join(5)
        a.close()
        self.assertEqual(izvedeni, [])


class ScreenStartLina(unittest.TestCase):
    def _zaslon(self, klici):
        class Lazni:
            def na_voljo(self):
                return {"dovoljeno": True, "mozno": True, "ffmpeg": True}

            def zacni(self, *a, **k):
                klici.append((a, k))
                return {"port": 1, "screen": a[2] if len(a) > 2 else ""}
        return Lazni()

    def _start(self, zascita="jedro", ozji=True, okolje=LINA):
        klici, izidi = [], []
        with mock.patch("core.link_dostop.v_ozjem_krogu", return_value=ozji), \
                mock.patch("core.linin_zaslon.okolje", return_value=dict(okolje or {})):
            link_daljinec.izvedi_control("screen.start", {"screen": "lina"}, lambda u: None, izidi.append,
                                         posiljatelj="tv", zaslon=self._zaslon(klici), zascita=zascita)
        return klici, izidi[-1]

    def test_ozji_krog_z_zascito_dobi_lina(self):
        klici, izid = self._start()
        self.assertTrue(izid["ok"], izid)
        self.assertEqual(klici[-1][0][2], "lina")
        self.assertEqual(klici[-1][1]["lina"], LINA)

    def test_brez_zascite_ni_dovoljeno(self):
        klici, izid = self._start(zascita="")
        self.assertFalse(izid["ok"])
        self.assertEqual(izid.get("code"), "ni_ozji_krog")
        self.assertEqual(klici, [])

    def test_izven_ozjega_kroga_ni_dovoljeno(self):
        klici, izid = self._start(ozji=False)
        self.assertFalse(izid["ok"])
        self.assertEqual(izid.get("code"), "ni_ozji_krog")
        self.assertEqual(klici, [])

    def test_lina_nima_zaslona(self):
        klici, izid = self._start(okolje={})
        self.assertFalse(izid["ok"])
        self.assertEqual(izid.get("code"), "ni_lininega_zaslona")
        self.assertEqual(klici, [])
