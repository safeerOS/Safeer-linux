"""Datoteke in namizje QML pod tekmami (pregled 25. 12. 2026): osvezitev med izbiro, dvojni klik, pozni odgovori, tuja imena."""
import glob
import os
import re
import unittest

import test_qml_dodatki as qd

QML = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "os", "qml")


class Trdnost(qd.Osnova):
    def _jd(self, koda):
        """JS v dosegu Datoteke.qml (seznam, shrani ... niso vidni z namizja)."""
        return self._js(koda, self._obj("stanjeSeznama"))

    def _dokumenti(self):
        self._namizje()
        self._js('datoteke.odpriLokalno("%s")' % self.dok)
        self.assertTrue(self._pocakaj(lambda: self._js("datoteke.nalaga") is False and self._js("datoteke.prikazani.length") == 4))

    def test_po_osvezitvi_tipke_delajo_na_isti_datoteki(self):
        """Nad oznaceno vrstico pride nova datoteka: Delete bi po stevilki vrstice zadel sosednjo."""
        self._dokumenti()
        self._js('datoteke.skociNa("p")')
        i = [e["ime"] for e in self._js("datoteke.prikazani")].index("pesem.mp3")
        self._jd("seznam.currentIndex = %d; panel.izberiSamo(%d)" % (i, i))
        with open(os.path.join(self.dok, "aaa.txt"), "w") as f:
            f.write("x")
        self._js("datoteke.nalozi(true)")
        self.assertTrue(self._pocakaj(lambda: self._js("datoteke.prikazani.length") == 5))
        self.assertEqual(self._jd("seznam.izbran()")["ime"], "pesem.mp3")

    def test_razvrscanje_in_filter_obdrzita_fokus(self):
        """ListView ob novem vrstnem redu da fokus prvi vrstici: Delete bi v Smeti dal njo, ne oznacene datoteke."""
        self._dokumenti()
        i = [e["ime"] for e in self._js("datoteke.prikazani")].index("pesem.mp3")
        self._jd("seznam.currentIndex = %d; panel.izberiSamo(%d)" % (i, i))
        self._js('datoteke.razvrstiPo("ime"); datoteke.razvrstiPo("ime")')
        self.assertEqual(self._jd("seznam.izbran()")["ime"], "pesem.mp3")
        self._jd('panel.izberiVrsto("zvok")')
        self.assertEqual(self._jd("seznam.izbran()")["ime"], "pesem.mp3")
        self._jd('panel.izberiVrsto("")')
        self.assertEqual(self._jd("seznam.izbran()")["ime"], "pesem.mp3")
        self._jd('poljeFilter.text = "pesem"')
        self._jd('poljeFilter.text = ""')
        self.assertEqual(self._jd("seznam.izbran()")["ime"], "pesem.mp3")

    def test_filter_ki_skrije_datoteko_ne_da_fokusa_prvi(self):
        self._dokumenti()
        i = [e["ime"] for e in self._js("datoteke.prikazani")].index("pesem.mp3")
        self._jd("seznam.currentIndex = %d; panel.izberiSamo(%d)" % (i, i))
        self._jd('poljeFilter.text = "ni zadetka"')
        self._jd('poljeFilter.text = ""')
        self.assertIsNone(self._jd("seznam.izbran()"))
        self._jd("poljeFilter.forceActiveFocus(); seznam.forceActiveFocus()")      # nazaj v seznam: na izbrano, ne na prvo
        self.assertEqual(self._jd("seznam.izbran()")["ime"], "pesem.mp3")
        self._jd('panel.poSmeteh = true; panel.razvrstiPo("ime")')                 # razvrscanje pred odgovorom Smeti
        self.assertTrue(self._jd("panel.poSmeteh"))

    def test_izginula_datoteka_ne_da_fokusa_sosednji(self):
        self._dokumenti()
        i = [e["ime"] for e in self._js("datoteke.prikazani")].index("beri.txt")
        self._jd("seznam.currentIndex = %d; panel.izberiSamo(%d)" % (i, i))
        os.remove(os.path.join(self.dok, "beri.txt"))
        self._js("datoteke.nalozi(true)")
        self.assertTrue(self._pocakaj(lambda: self._js("datoteke.prikazani.length") == 3))
        self.assertIsNone(self._jd("seznam.izbran()"))
        # Tudi druga osvezitev (nadzor mape, zvezdica) ne sme dati fokusa prvi datoteki: Delete bi jo dal v Smeti.
        with open(os.path.join(self.dok, "nova.txt"), "w") as f:
            f.write("x")
        self._js("datoteke.nalozi(true)")
        self.assertTrue(self._pocakaj(lambda: self._js("datoteke.prikazani.length") == 4))
        self.assertIsNone(self._jd("seznam.izbran()"))

    def test_izpraznjen_seznam_ne_da_fokusa_prvi_ko_se_napolni(self):
        self._dokumenti()
        i = [e["ime"] for e in self._js("datoteke.prikazani")].index("beri.txt")
        self._jd("seznam.currentIndex = %d; panel.izberiSamo(%d)" % (i, i))
        umik = self.dok + "-umik"
        os.rename(self.dok, umik)
        os.mkdir(self.dok)
        self._js("datoteke.nalozi(true)")
        self.assertTrue(self._pocakaj(lambda: self._js("datoteke.prikazani.length") == 0))
        os.rmdir(self.dok)
        os.rename(umik, self.dok)
        self._js("datoteke.nalozi(true)")
        self.assertTrue(self._pocakaj(lambda: self._js("datoteke.prikazani.length") == 4))
        self.assertIsNone(self._jd("seznam.izbran()"))
        self._js('datoteke.odpriLokalno("%s")' % self.dok)        # na novo odprta mapa ima prvo vrstico kot doslej
        self.assertTrue(self._pocakaj(lambda: self._js("datoteke.nalaga") is False and self._js("datoteke.prikazani.length") == 4))
        self.assertIsNotNone(self._jd("seznam.izbran()"))

    def test_datoteke_naprave_po_osvezitvi_in_napaki_ne_dajo_fokusa_prvi(self):
        def vnosi(*imena):
            return {"ok": True, "shared": True, "items": [{"id": "s:" + i, "name": i, "type": "file"} for i in imena]}
        self._namizje()
        self.odgovori["datotekeNaprave"] = vnosi("a.txt", "b.txt", "c.txt")
        self._js('datoteke.izberiNapravo("tv1", "TV")')
        self.assertTrue(self._pocakaj(lambda: self._js("datoteke.prikazani.length") == 3))
        self._jd("seznam.currentIndex = 1; panel.izberiSamo(1)")
        self.odgovori["datotekeNaprave"] = vnosi("a.txt", "aa.txt", "b.txt", "c.txt")
        self._js("datoteke.nalozi(true)")
        self.assertTrue(self._pocakaj(lambda: self._js("datoteke.prikazani.length") == 4))
        self.assertEqual(self._jd("seznam.izbran()")["ime"], "b.txt")
        for napaka in ({"ok": False}, {"ok": True, "shared": False}):
            self._jd("seznam.currentIndex = 1; panel.izberiSamo(1)")
            polno, self.odgovori["datotekeNaprave"] = self.odgovori["datotekeNaprave"], napaka
            self._js("datoteke.nalozi(true)")
            self.assertTrue(self._pocakaj(lambda: self._js("datoteke.prikazani.length") == 0))
            self.odgovori["datotekeNaprave"] = polno
            self._js("datoteke.nalozi(true)")
            self.assertTrue(self._pocakaj(lambda: self._js("datoteke.prikazani.length") == 4))
            self.assertIsNone(self._jd("seznam.izbran()"), napaka)

    def test_preklop_skritih_obdrzi_datoteko(self):
        self._dokumenti()
        i = [e["ime"] for e in self._js("datoteke.prikazani")].index("pesem.mp3")
        self._jd("seznam.currentIndex = %d; panel.izberiSamo(%d)" % (i, i))
        with open(os.path.join(self.dok, ".aaa.txt"), "w") as f:
            f.write("x")
        self._obj("vnosSkrite").triggered.emit()
        self.assertTrue(self._pocakaj(lambda: self._js("datoteke.nalaga") is False and self._js("datoteke.prikazani.length") == 5))
        self.assertEqual(self._jd("seznam.izbran()")["ime"], "pesem.mp3")

    def test_izvrzen_disk_ne_zapre_diska_s_podobnim_imenom(self):
        self._dokumenti()
        self.odgovori["izvrziNosilec"] = {"ok": True}
        self._js('datoteke.izvrzi({ ime: "Dok", pot: "%s" })' % self.dok[:-2])
        self.assertTrue(self._klicano("izvrziNosilec", [self.dok[:-2]]))
        self._pocakaj(lambda: False, 0.3)
        self.assertEqual(self._js("datoteke.vir.pot"), self.dok)

    def test_neuspela_razveljavitev_ostane_na_voljo(self):
        self._dokumenti()
        self.odgovori["razveljaviDatoteke"] = {"ok": False, "narejeno": 0, "napake": [{"pot": "/a", "napaka": "ni_mape"}]}
        self._js('datoteke.zapomni({ vrsta: "premik", pari: [["/a", "/b"]] }); datoteke.razveljavi(null)')
        self.assertTrue(self._pocakaj(lambda: self._js("datoteke.razveljavitve.length") == 1))

    def test_premik_v_docku_med_odstranjevanjem_ne_zamenja_vrstnega_reda(self):
        """Po odstranitvi se izbira vrne na isto stevilko vrstice: premik vmes bi naslednji Delete obrnil na drug program."""
        self._namizje()
        o = self._obj("seznamDocka")
        self._js('okno.dock = ["a", "b", "c"].map(function (x) { return { id: x, ime: x, dockitem: x } });'
                 ' okno.odstranjujem = true; okno.premakni(2, -1)', o)
        self.assertEqual(self._js("okno.dock.map(function (x) { return x.id }).join('')", o), "abc")

    def test_dejanje_v_obvestilu_se_izvede_enkrat(self):
        self._namizje()
        self._js('obvestilo.pokazi("a", "Razveljavi", function () { koren.robSpodaj += 1 })')
        prej = self._js("koren.robSpodaj")
        self._js("obvestilo.izvedi(); obvestilo.izvedi()")
        self.assertEqual(self._js("koren.robSpodaj"), prej + 1)

    def test_obvestilo_iz_dejanja_ostane_vidno(self):
        self._namizje()
        self._js('obvestilo.pokazi("a", "Razveljavi", function () { obvestilo.pokazi("ni uspelo") }); obvestilo.izvedi()')
        self._pocakaj(lambda: False, 0.4)
        self.assertEqual(self._js("obvestilo.opacity"), 1)

    def test_nepricakovan_odgovor_iskanja_ne_pusti_lupe_v_cakanju(self):
        self._namizje()
        self.odgovori["isciDatoteke"] = {"napaka": "zasedeno"}
        self._js('polje.text = "beri"; zadetki.isci("beri")')
        self.assertTrue(self._pocakaj(lambda: self._js("zadetki.caka") == 0))

    def test_neuspela_namestitev_govora_zapre_ponudbo(self):
        self._namizje()
        self.odgovori["govorNamesti"] = RuntimeError("ni omrezja")
        self._js('govor.plosca = "ponudba"; govor.namesti()')
        self.assertTrue(self._pocakaj(lambda: self._js("govor.plosca") == "" and self._js("obvestilo.opacity") > 0))

    def test_novo_ime_pove_da_na_disku_ni_prostora(self):
        self._dokumenti()
        self.assertEqual(self._jd('oknoNovo.napakaBesedilo("ni_prostora")'), self._js('koren.t("prilepiNapaka_ni_prostora")'))

    def test_najboljse_ime_datoteke_je_pred_prvim(self):
        self._namizje()
        self.assertEqual(self._js('zadetki.privzeti([{ vrsta: "datoteka", ime: "racunovodstvo.pdf", kljuc: "a" },'
                                  ' { vrsta: "datoteka", ime: "racun.pdf", kljuc: "b" }], "racun")'), 1)
        # Oseba s polnim imenom ne sme izgubiti proti datoteki, ki se tako samo zacne.
        self.assertEqual(self._js('zadetki.privzeti([{ vrsta: "datoteka", ime: "Ana porocilo.pdf", kljuc: "a" },'
                                  ' { vrsta: "pogovor", ime: "Ana", kljuc: "b" }], "ana")'), 1)

    def test_starejsi_odgovor_predvajalnika_ne_povozi_novejsega(self):
        """Pri Spotifyju beremo stanje vsako sekundo: pocasen star odgovor bi drsnik vrnil na staro mesto."""
        self._namizje()
        self._js("koren.osveziMedij()")
        nov = self._js("koren.medijKlic")
        self._js('koren.prejmiMedij(%d, { naslov: "nov" }); koren.prejmiMedij(%d, { naslov: "star" })' % (nov + 2, nov + 1))
        self.assertEqual(self._js("koren.medij.naslov"), "nov")

    def test_znak_posodobitve_po_uspehu_izgine_in_prezivi_prekinitev(self):
        self._namizje()
        stanja = [RuntimeError("prekinitev"), {"posodabljanje": {"tece": True}}, {"posodabljanje": {"tece": False, "faza": "koncano"}}]
        self.odgovori["posodobitveStanje"] = lambda *_a: stanja.pop(0) if len(stanja) > 1 else stanja[0]
        self._js('koren.posodobitev = "1.0"; spremljajPosodobitev.interval = 30; spremljajPosodobitev.start()')
        self.assertTrue(self._pocakaj(lambda: self._js("koren.posodobitev") == ""))
        self.assertFalse(self._js("spremljajPosodobitev.running"))

    def test_pozen_seznam_programov_ne_zamenja_drugega_okna(self):
        self._dokumenti()
        self._jd('izbirnik.pokazi("A", []); var a = izbirnik.st; izbirnik.pokazi("B", [{ ime: "b", opis: "", ob: null }]);'
                 ' izbirnik.dopolni(a, [{ ime: "a", opis: "", ob: null }])')
        self.assertEqual(self._jd("izbirnik.moznosti[0].ime"), "b")

    def test_pretvorba_vec_ne_ponudi_oblik_ce_ena_datoteka_ni_odgovorila(self):
        self._dokumenti()
        self.odgovori["pretvorbaMoznosti"] = lambda pot: ({"cilji": ["png"], "orodje": "x", "skupina": "slika"} if pot == "/b"
                                                          else (_ for _ in ()).throw(RuntimeError("prekinitev")))
        self._jd('izbirnik.pretvoriVec([{ pot: "/a", ime: "a" }, { pot: "/b", ime: "b" }])')
        self.assertTrue(self._pocakaj(lambda: self._js("obvestilo.opacity") > 0))
        self._pocakaj(lambda: False, 0.3)
        self.assertFalse(self._jd("izbirnik.visible"))

    def test_bralnik_zaslona_loci_istoimenski_datoteki(self):
        self._dokumenti()
        for vrsta, zpotjo in (("lokalno", False), ("priljubljeno", True)):
            ime = self._js('datoteke.imeZaBralnik({ ime: "a.txt", pot: "/m/ena/a.txt" }, "%s")' % vrsta)
            self.assertEqual("ena" in ime, zpotjo)

    def test_enter_ne_odpre_zadetka_prejsnjega_niza(self):
        self._namizje()
        self._js('polje.text = "beri"; zadetki.isci("beri"); zadetki.premaknjen = true; polje.text = "nekaj drugega"; zadetki.enter()')
        self.assertEqual(self._js("zadetki.zadnjiNiz"), "nekaj drugega", "najprej iskanje za to, kar pise v polju")

    def test_pozni_odgovor_shrambe_ne_pripada_novi_datoteki(self):
        self._namizje()
        self.odgovori["shraniNaNapravo"] = lambda pot: {"ok": pot == "/a", "id": pot, "stanje": "pripravljam"}
        self._jd('shrani.zacni({ ime: "a", pot: "/a" }); shrani.zacni({ ime: "b", pot: "/b" })')
        self.assertTrue(self._klicano("shraniNaNapravo", ["/b"]))
        self._pocakaj(lambda: False, 0.3)
        self.assertEqual(self._jd("shrani.id_"), "")

    def test_zaprtje_med_brisanjem_izvirnika_seznam_vseeno_osvezi(self):
        self._namizje()
        self.odgovori["shraniNaNapravo"] = {"ok": True, "id": "s1", "stanje": "kopija"}
        self.odgovori["shrambaIzbrisi"] = {"ok": True}
        self._jd('shrani.izbrisano.connect(function () { shrani.ime = "IZBRISANO" }); shrani.zacni({ ime: "a", pot: "/a" })')
        self.assertTrue(self._pocakaj(lambda: self._jd("shrani.kopija") is True))
        self._jd("shrani.izbrisi(); shrani.close()")
        self.assertTrue(self._pocakaj(lambda: self._jd("shrani.ime") == "IZBRISANO"))

    def test_delna_obnova_iz_smeti_ni_neuspeh(self):
        self._namizje()
        self.odgovori["obnoviIzSmeti"] = {"ok": False, "napaka": "delno"}
        self._js('datoteke.obnoviVec([{ id: "1" }, { id: "2" }])')
        self.assertTrue(self._pocakaj(lambda: self._obj("napisObvestila").property("text") not in ("", None)))
        self.assertEqual(self._obj("napisObvestila").property("text"), self._js('koren.t("obnovljenoDelno")'))
        self.assertIn("Smeteh", self._js('koren.t("obnovljenoDelno")'))

    def test_delna_obnova_pove_stevilo_neuspelih(self):
        self._namizje()
        self.odgovori["obnoviIzSmeti"] = lambda i: {"ok": i == "1", "napaka": "delno" if i == "2" else "ni"}
        self._js('datoteke.obnoviVec([{ id: "1" }, { id: "2" }, { id: "3" }])')
        self.assertTrue(self._pocakaj(lambda: self._obj("napisObvestila").property("text") not in ("", None)))
        self.assertEqual(self._obj("napisObvestila").property("text"),
                         self._js('koren.t("delnoUspelo", { ok: 1, ne: 2 }) + " " + koren.t("obnovljenoDelno")'))

    def test_premik_brez_povezav_pove_razlog(self):
        """Prej »Uspelo: 1, ni uspelo: 1«: uporabnik ni vedel, kaj je ostalo in zakaj."""
        self._namizje()
        napake = [{"pot": "/a/povezava", "napaka": "ni_povezav"}]
        for dodatno, besedilo in (([], 'koren.t("prilepiNapaka_ni_povezav")'),
                                  ([{"pot": "/a", "napaka": "ni_dovoljenja"}], 'koren.t("delnoUspelo", { ok: 1, ne: 2 })')):
            self.odgovori["prilepiDatoteke"] = {"ok": True, "narejeno": ["/b/a"], "pari": [["/a", "/b/a"]], "napake": napake + dodatno}
            for ukaz in ('datoteke.prenesi(["/a"], "/b", true, "")',
                         'datoteke.odlozisce = { poti: ["/a"], rezi: true, ime: "a" }; datoteke.prilepi("/b")'):
                self._obj("napisObvestila").setProperty("text", "")
                self._js(ukaz)
                self.assertTrue(self._pocakaj(lambda: self._obj("napisObvestila").property("text") == self._js(besedilo)), ukaz)

    def test_razvrscanje_brez_izbire_ne_da_fokusa(self):
        self._dokumenti()
        self._jd("panel.pocistiIzbor(); seznam.currentIndex = -1")
        self._js('datoteke.razvrstiPo("ime"); datoteke.razvrstiPo("ime")')
        self.assertIsNone(self._jd("seznam.izbran()"))

    def test_poslano_samo_ko_je_res_poslano(self):
        self._namizje()
        self.odgovori["posljiNapravi"] = {"ok": True, "stanje": "napaka"}
        self._js('datoteke.posljiNapravi({ id: "t", ime: "Tablica" }, { ime: "a.txt", pot: "/a.txt" })')
        self.assertTrue(self._pocakaj(lambda: self._obj("napisObvestila").property("text") not in ("", None)
                                      and "Pošiljam" not in self._obj("napisObvestila").property("text")))
        self.assertEqual(self._obj("napisObvestila").property("text"), self._js('koren.t("posNapaka", { naprava: "Tablica" })'))


class Besedila(unittest.TestCase):
    def test_nobeno_besedilo_ne_bere_oznak(self):
        """Ime naprave, diska, skladbe ali zadetka z <img src=...> bi Qt sam prepoznal kot obogateno besedilo in sliko nalozil."""
        slabi = []
        for pot in glob.glob(os.path.join(QML, "*.qml")):
            with open(pot, encoding="utf-8") as f:
                s = f.read()
            for m in re.finditer(r"(?<![\w.])Text \{", s):
                globina, i, lastno = 1, m.end(), []
                while globina and i < len(s):
                    globina += {"{": 1, "}": -1}.get(s[i], 0)
                    if globina == 1:            # samo vrstice tega predmeta, ne vgnezdenih
                        lastno.append(s[i])
                    i += 1
                if "textFormat: Text.PlainText" not in "".join(lastno):
                    slabi.append("%s:%d" % (os.path.basename(pot), s.count("\n", 0, m.start()) + 1))
        self.assertEqual(slabi, [])


if __name__ == "__main__":
    unittest.main()
