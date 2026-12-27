"""Ob prijavi samozagon locenega Controla ne sme odpreti okna vgrajenega Controla (namizje najprej, 14. 10. 2026)."""
import os
import unittest
from unittest import mock

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def vir():
    with open(os.path.join(KOREN, "safeer_control.py"), encoding="utf-8") as f:
        return f.read()


class ZagonBrezOkna(unittest.TestCase):
    def test_vgrajen_ob_zagonu_ne_pokaze_okna(self):
        import safeer_control as sc
        app = mock.MagicMock()
        app.ozadje, app._prva_aktivacija = True, False
        app._ZAGNAN_OB = sc.time.time()
        app.ZAGON_BREZ_OKNA_S = 60
        with mock.patch.object(sc, "VGRAJEN", True):
            sc.SafeerControl.do_activate(app)
        app.pokazi_okno.assert_not_called()

    def test_vgrajen_pozneje_pokaze_okno(self):
        import safeer_control as sc
        app = mock.MagicMock()
        app.ozadje, app._prva_aktivacija = True, False
        app._ZAGNAN_OB = sc.time.time() - 120
        app.ZAGON_BREZ_OKNA_S = 60
        with mock.patch.object(sc, "VGRAJEN", True):
            sc.SafeerControl.do_activate(app)
        app.pokazi_okno.assert_called_once()

    def test_samozagon_s_zasedenim_imenom_konca_tiho(self):
        s = vir()
        self.assertIn("if ozadje and _ime_zasedeno():", s)
        self.assertLess(s.index("if ozadje and _ime_zasedeno():"), s.index("app = SafeerControl(ozadje=ozadje)"))


class OknoPoPosodobitvi(unittest.TestCase):
    """Stari Control po posodobitvi: WebKita pod njim ni vec, novo okno bi bilo belo (Toshiba, 26. 12. 2026)."""

    def setUp(self):
        import tempfile
        import safeer_control as sc
        self.sc, d = sc, tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.kod, self.odtis = os.path.join(d.name, "safeer_control.py"), os.path.join(d.name, "odtis")
        os.mkdir(os.path.join(d.name, "packaging"))
        self.razlicica = os.path.join(d.name, "packaging", "VERSION_CONTROL")
        for pot in (self.kod, self.odtis, self.razlicica):
            self._zamenjaj(pot, "1")
        self.namescanje, self.zaposlen, self.casovniki, self.shranjeno, self.obvestila = False, "", {}, [], []
        glib = mock.Mock()
        glib.timeout_add_seconds.side_effect = lambda _s, f: (self.casovniki.update({len(self.casovniki) + 1: f}),
                                                              len(self.casovniki))[1]
        glib.source_remove.side_effect = lambda n: self.casovniki.pop(n)
        for cilj, ime, v in ((sc, "KOREN", d.name), (sc, "GLib", glib), (sc, "VGRAJEN", False),
                             (sc.zasebni_webkit, "pot_odtisa", lambda: self.odtis),
                             (sc.nova_razlicica.Cakanje.__init__, "__defaults__",
                              sc.nova_razlicica.Cakanje.__init__.__defaults__[:-1] + (lambda: self.namescanje,)),
                             (sc.nova_razlicica, "paketi_nedokoncani", lambda: ""),
                             (sc.nova_razlicica, "nedejavnost_s", lambda *_a: 0.0),
                             (sc.nova_razlicica, "zaslon_zaklenjen", lambda *_a: False),
                             (sc.nova_razlicica, "shrani_stanje", lambda _p, st, **_k: self.shranjeno.append(st))):
            p = mock.patch.object(cilj, ime, v)
            p.start()
            self.addCleanup(p.stop)
        from core import obvestila
        self.vprasanja, self.napisi = [], []
        for cilj, ime, v in ((obvestila, "poslji", lambda *_a, **k: self.obvestila.append(k["gumbi"][0][2] if k["gumbi"] else None)),
                             (sc, "_vprasaj", lambda *a, **_k: (self.napisi.append(a[1:4]), self.vprasanja.append(a[4]))),
                             (sc.nova_razlicica, "velja", lambda _k: True)):
            p = mock.patch.object(cilj, ime, v)
            p.start()
            self.addCleanup(p.stop)
        self.app = self._app()

    def _zamenjaj(self, pot, vsebina):
        """Kot dpkg: nova datoteka s casom gradnje iz paketa, preimenovana cez staro."""
        with open(pot + ".dpkg-new", "w", encoding="utf-8") as f:
            f.write(vsebina)
        os.utime(pot + ".dpkg-new", (1, 1))
        os.replace(pot + ".dpkg-new", pot)

    def _app(self):
        S = self.sc.SafeerControl
        app = mock.Mock(OKNO_VELJA_S=S.OKNO_VELJA_S, _DATOTEKE_KODE=("safeer_control.py",), _nova_cakanje=None, _nova_razlicica="", _koncano=False,
                        _ponovni_zagon=False, _okno_zahtevano=None, _okno_razdelek="", _okno_vprasanje=False, gledalec=None)
        app.link.okno, app.link.pogled = None, None
        app.zaposlenost.side_effect = lambda: self.zaposlen
        for ime in ("pokazi_okno", "_koda_posodobljena", "_stanje_kode", "_webkit_zamenjan", "_raje_nova_razlicica",
                    "_ob_novi_razlicici", "_obvesti_novo_razlicico", "_znova_v_novo",
                    "dostop_odpri_naprave", "_odpri_gledalca", "_povej_novo_razlicico", "prijava_iz_os", "nova_naprava"):
            setattr(app, ime, getattr(S, ime).__get__(app))
        app._razlicica_na_disku = S._razlicica_na_disku
        app._koda_ob_zagonu = app._stanje_kode()
        return app

    def test_iz_pladnja_zazene_novo_razlicico_z_oknom(self):
        self._zamenjaj(self.kod, "2")
        self._zamenjaj(self.razlicica, "2")
        self.app.pokazi_okno()
        self.app.koncaj.assert_called_once_with()
        self.app.link.pokazi.assert_not_called()
        self.assertTrue(self.app._ponovni_zagon)
        self.assertEqual((self.shranjeno[0]["okno"], self.shranjeno[0]["v"]), (True, "2"))

    def test_veliko_klikov_med_namestitvijo_nikoli_ne_zazene_sredi_nje(self):
        self._zamenjaj(self.kod, "2")
        self.namescanje = True
        for _ in range(31):
            self.app.pokazi_okno()
        self.assertEqual(len(self.vprasanja), 1, "eno pogovorno okno, ne glede na stevilo klikov")
        self.assertEqual(self.obvestila, [], "pogovorno okno pove dovolj, obvestila ob njem ni")
        self.assertEqual(len(self.napisi[0][2]), 1, "med namestitvijo ni gumba, ki ne bi naredil nicesar: samo »V redu«")
        self.vprasanja[0](0)
        self.assertEqual(len(self.casovniki), 1)
        tik, = self.casovniki.values()
        for _ in range(200):
            self.assertTrue(tik())
        self.app.koncaj.assert_not_called()
        self.app.link.pokazi.assert_not_called()
        self._zamenjaj(self.razlicica, "3")        # razlicica je znana sele ob koncu namestitve
        self.namescanje = False
        self.assertFalse(tik())
        self.app.koncaj.assert_called_once_with()
        self.assertEqual((self.shranjeno[0]["okno"], self.shranjeno[0]["v"]), (True, "3"), "klik se ne izgubi")

    def test_prenosa_ne_prekine_ampak_ponudi_gumb(self):
        self._zamenjaj(self.kod, "2")
        self.zaposlen = "prenos"
        self.app.pokazi_okno()
        self.app.koncaj.assert_not_called()
        self.app.link.pokazi.assert_not_called()
        self.vprasanja[0](-1)
        self.app.koncaj.assert_not_called()
        self.app.pokazi_okno()
        self.vprasanja[1](0)
        self.app.koncaj.assert_called_once_with()

    def test_namen_klika_prezivi_ponovni_zagon(self):
        """Samostojni Control: QR za novo napravo in prijava iz Safeer OS se po novi razlicici odpreta, ne le golo okno."""
        for klic, razdelek in (("nova_naprava", "nova"), ("prijava_iz_os", "prijava")):
            with self.subTest(klic):
                self.app = self._app()
                self._zamenjaj(self.kod, klic)
                getattr(self.app, klic)()
                self.assertEqual((self.shranjeno[-1]["okno"], self.shranjeno[-1]["razdelek"]), (True, razdelek))
                nova = mock.Mock()
                with mock.patch.object(self.sc.nova_razlicica, "preberi_stanje", return_value=self.shranjeno[-1]):
                    self.assertTrue(self.sc.SafeerControl._okno_po_novi_razlicici(nova))
                if razdelek == "nova":
                    self.assertIn("novaNaprava", nova.link.ob_nalozitvi_js)
                else:
                    self.sc.GLib.idle_add.call_args[0][0]()
                    nova.prijava_iz_os.assert_called_once_with()

    def test_star_gtk_pokaze_vsaj_obvestilo(self):
        self._zamenjaj(self.kod, "2")
        self.zaposlen = "prenos"
        with mock.patch.object(self.sc, "_vprasaj", side_effect=AttributeError("AlertDialog")):
            self.app.pokazi_okno()
        self.obvestila[-1]()
        self.app.koncaj.assert_called_once_with()

    def test_pozabljen_klik_po_dolgem_prenosu_ne_odpre_okna(self):
        self._zamenjaj(self.kod, "2")
        self.zaposlen = "prenos"
        self.app.pokazi_okno()
        self.app._okno_zahtevano -= self.app.OKNO_VELJA_S + 1
        self.zaposlen = ""
        list(self.casovniki.values())[-1]()
        self.assertFalse(self.shranjeno[0]["okno"])

    def test_razvojna_mapa_se_ne_zaganja_znova(self):
        self._zamenjaj(self.kod, "2")
        with mock.patch.object(self.sc.nova_razlicica, "velja", return_value=False):
            self.app.pokazi_okno()
        self.app.link.pokazi.assert_called_once_with()

    def test_zagon_iz_menija_prevzame_stanje(self):
        app = mock.MagicMock(ozadje=False, _prva_aktivacija=True, _koncano=False, _izhod_v_teku=False, _ZAGNAN_OB=0)
        self.sc.SafeerControl.do_activate(app)
        app._okno_po_novi_razlicici.assert_called_once_with()
        app.pokazi_okno.assert_called_once_with()

    def test_brez_posodobitve_in_odprto_okno_kot_prej(self):
        with mock.patch.object(self.sc.time, "time", return_value=0.0):      # ura racunalnika kasni: brez kroga zagonov
            self.app.pokazi_okno()
        self.app.link.pokazi.assert_called_once_with()
        self.app.link.okno = okno = mock.Mock()
        self._zamenjaj(self.kod, "2")
        self.app.pokazi_okno()
        okno.present.assert_called_once_with()
        self.app.koncaj.assert_not_called()

    def test_zamenjan_samo_webkit(self):
        os.link(self.odtis, self.odtis + ".vez")   # ista gradnja: postinst datoteke samo poveze
        self.assertFalse(self.app._koda_posodobljena())
        self._zamenjaj(self.odtis, "2")
        self.assertTrue(self.app._koda_posodobljena())
        self.app._odpri_gledalca("https://x")      # tudi gledalec bi bil bel
        self.assertIsNone(self.app.gledalec)
        self.app.koncaj.assert_called_once_with()

    def test_vgrajen_prepusti_safeer_os(self):
        from core import en_proces
        os_app = mock.Mock(_nova_razlicica="2")
        os_app.zahtevaj_novo_razlicico.return_value.koncano = False
        with mock.patch.object(self.sc, "VGRAJEN", True), mock.patch.object(en_proces, "os_app", return_value=os_app):
            self._zamenjaj(self.kod, "2")
            self.app.pokazi_okno()                 # koda na disku vgrajenega okna ne pobeli
            self.app.link.pokazi.assert_called_once_with()
            self._zamenjaj(self.odtis, "2")
            self.app.pokazi_okno()
            self.app.prijava_iz_os()               # brez okna ne sme spremeniti izbire »brez povezave«
            self.app.nova_naprava()
        self.app.link._povezi_naprave.assert_not_called()
        self.app.link.pokazi.assert_called_once_with()
        self.assertEqual(os_app.zahtevaj_novo_razlicico.call_count, 3)
        self.assertEqual(len(self.vprasanja), 1)
        self.app.koncaj.assert_not_called()

    def test_safeer_os_zahtevo_controla_ponudi_in_ne_podvoji(self):
        import safeer_os
        app = mock.Mock(_koncano=False, _ponovni_zagon=False, _nova_cakanje=None)

        def novo(_v, tiho=False):
            self.assertTrue(tiho)
            app._nova_cakanje = mock.Mock(koncano=False)
        app._ob_novi_razlicici.side_effect = novo
        for _ in range(2):
            safeer_os.SafeerOS.zahtevaj_novo_razlicico(app)
        app._ob_novi_razlicici.assert_called_once()
        app._koncano, app._nova_cakanje = True, None
        self.assertIsNone(safeer_os.SafeerOS.zahtevaj_novo_razlicico(app))
        app._ob_novi_razlicici.assert_called_once()

    def test_razdelek_iz_obvestila_prezivi_ponovni_zagon(self):
        self._zamenjaj(self.kod, "2")
        self.namescanje = True
        self.app.dostop_odpri_naprave()
        self.namescanje = False
        tik, = self.casovniki.values()
        tik()
        self.assertEqual(self.shranjeno[0]["razdelek"], "naprave")
        app = mock.Mock()
        for razdelek, js in (("naprave", True), ("\");zlo(\"", False)):
            app.link.ob_nalozitvi_js = ""
            with mock.patch.object(self.sc.nova_razlicica, "preberi_stanje",
                                   return_value={"okno": True, "razdelek": razdelek}):
                self.assertTrue(self.sc.SafeerControl._okno_po_novi_razlicici(app))
            self.assertIs("razdelek" in app.link.ob_nalozitvi_js, js)

    def test_padec_strani_po_posodobitvi(self):
        """Odprto okno: ce spletni proces pade po zamenjavi WebKita, ga reload ne obudi."""
        def pokazi():
            self.app.link.okno, self.app.link.pogled = mock.Mock(), mock.Mock()
        self.app.link.pokazi.side_effect = pokazi
        self.app.pokazi_okno()
        signal, ob_padcu = self.app.link.pogled.connect.call_args[0]
        self.assertEqual(signal, "web-process-terminated")
        ob_padcu()
        self.app.koncaj.assert_not_called()
        self._zamenjaj(self.odtis, "2")
        ob_padcu()
        self.app.koncaj.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
