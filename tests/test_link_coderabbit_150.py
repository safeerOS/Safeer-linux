"""Najdbe zunanjega pregleda Safeer Linka (1.0.150). Vsak preizkus (razen kontrolnih) brez popravka pade."""
import json
import os
import shutil
import time
import types
import unittest
from html.parser import HTMLParser
from unittest import mock

import test_link_podpis_sredisca as P
import test_link_stran_dogodki as STRAN
from core import link_hub, link_hub_streznik, link_krog, link_predvajanje, safeer_link
from core.spake2 import Spake2

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
L = safeer_link.SafeerLink


# ---------------------------------------------------------------- 1. vabila odstranjene naprave

class VabilaOdstranjene(unittest.TestCase):
    setUp, seja, kljuc, dokaz = (P.PodpisSredisca.setUp, P.PodpisSredisca.seja, P.PodpisSredisca.kljuc,
                                 P.PodpisSredisca.dokaz)
    post, povabi, pridruzi, s_kodo, prijavi = (P.PodpisSredisca.post, P.PodpisSredisca.povabi, P.PodpisSredisca.pridruzi,
                                               P.PodpisSredisca.s_kodo, P.PodpisSredisca.prijavi)

    def vabi(self, zeton):
        return self.post("/cast/pair/qr/invite", {}, zeton)

    def odstrani(self, i):
        self.assertTrue(self.krog.umakni(i, self.nas, time.time()))
        self.hub.preklici_umaknjene()

    def zavrnjeno(self, v):
        """Niti QR niti koda vabila ne vpiseta nove naprave."""
        self.pridruzi(v, self.b, self.k_b, pricakovano=404)
        self.s_kodo(v["pin"], self.b, self.k_b, pricakovano=401)

    def test_qr_in_koda_po_umiku(self):
        v = self.vabi(self.seja(self.a))
        self.odstrani(self.a)
        self.zavrnjeno(v)

    def test_vabilo_po_stalni_povezavi(self):
        p = self.prijavi(self.a)
        self.hub.obdelaj(p, json.dumps({"id": "v", "type": "pair.invite", "payload": {}}))
        o = p.zadnji("pair.invite.ok")["payload"]
        self.odstrani(self.a)
        self.pridruzi(o, self.b, self.k_b, pricakovano=404)

    def test_umik_po_kljucu_pod_drugim_idjem(self):
        drugi = self.a + "-os"
        self.krog.dodaj(drugi, self.k_a, "A OS", "android", "n-0123456789abcdef")
        v = self.vabi(self.seja(drugi))
        self.odstrani(self.a)
        self.zavrnjeno(v)

    def test_odhod(self):
        zeton = self.seja(self.a)
        v = self.vabi(zeton)
        self.post("/cast/devices/leave", {}, zeton)
        self.zavrnjeno(v)

    def test_zacet_vpis_kode_konca_umik(self):
        v = self.vabi(self.seja(self.a))
        p = self.post("/cast/pair/start", {"device_id": self.b, "name": "Nova"})["pair_id"]
        s = Spake2.odjemalec(v["pin"], self.b, link_hub_streznik.IDENTITETA_HUBA, self.hub.odtis.encode(), p.encode())
        o = self.post("/cast/pair/spake", {"pair_id": p, "device_id": self.b, "pb": s.sporocilo().hex()})
        self.odstrani(self.a)
        cb = s.zakljuci(bytes.fromhex(o["pa"]))[1]
        self.post("/cast/pair/finish", {"pair_id": p, "device_id": self.b, "cb": cb.hex(),
                                        **self.dokaz(p, self.b, self.k_b)}, pricakovano=404)

    def koda_zacete_prijave(self):
        """Nova naprava zacne prijavo; vrne (pair_id, koda, ki jo vidijo porocne naprave)."""
        p = self.post("/cast/pair/start", {"device_id": self.b, "name": "Nova"})["pair_id"]
        return p, self.hub._prijave[p]["pin"]

    def dokoncaj(self, p, koda, pricakovano):
        s = Spake2.odjemalec(koda, self.b, link_hub_streznik.IDENTITETA_HUBA, self.hub.odtis.encode(), p.encode())
        o = self.post("/cast/pair/spake", {"pair_id": p, "device_id": self.b, "pb": s.sporocilo().hex()},
                      pricakovano=404 if pricakovano == 404 else 200)
        if pricakovano == 404:
            return
        cb = s.zakljuci(bytes.fromhex(o["pa"]))[1]
        self.post("/cast/pair/finish", {"pair_id": p, "device_id": self.b, "cb": cb.hex(),
                                        **self.dokaz(p, self.b, self.k_b)}, pricakovano=pricakovano)

    def test_prijava_brez_vabila_pade_z_umikom(self):
        self.polni.add(self.a)
        p, koda = self.koda_zacete_prijave()
        self.odstrani(self.a)
        self.dokoncaj(p, koda, 404)

    def test_prijava_brez_vabila_pade_z_odhodom(self):
        self.polni.add(self.a)
        zeton = self.seja(self.a)
        p, koda = self.koda_zacete_prijave()
        self.post("/cast/devices/leave", {}, zeton)
        self.dokoncaj(p, koda, 404)

    def test_objavljena_koda_tujega_vabila_po_umiku_ne_velja(self):
        """Umaknjeni porok je kodo vabila videl (pair.code); nova prijava z njo ne sme uspeti."""
        self.polni.add(self.a)
        v = self.vabi(self.seja(self.zrtev))
        p, _koda = self.koda_zacete_prijave()
        self.odstrani(self.a)
        self.s_kodo(v["pin"], self.b, self.k_b, pricakovano=401)

    def test_kontrola_umik_z_datumom_v_prihodnosti_ne_zapre_seznanitve(self):
        """Umik z uro, ki prehiteva, brez zabelezenega `videno`, ne sme za vedno zapirati kod."""
        self.krog.umiki["n-0000000000000000"] = {"umaknjeno": time.time() + 60, "umaknil": self.nas}
        p, koda = self.koda_zacete_prijave()
        self.dokoncaj(p, koda, 200)

    def test_kontrola_prijava_po_umiku_velja(self):
        self.odstrani(self.a)
        p, koda = self.koda_zacete_prijave()
        self.dokoncaj(p, koda, 200)

    def test_umik_med_preverbo_zetona_in_izdajo_vabila(self):
        def vmes(*_a):
            self.odstrani(self.a)
            return ""
        zeton = self.seja(self.a)
        with mock.patch.object(self.hub, "porok_zetona", side_effect=vmes):
            v = self.vabi(zeton)
        self.pridruzi(v, self.b, self.k_b, pricakovano=404)

    def test_umik_med_preverbo_povezave_in_izdajo_vabila(self):
        p = self.prijavi(self.a)

        def vmes(*_a):
            self.odstrani(self.a)
            return ""
        with mock.patch.object(self.hub, "_porok_povezave", side_effect=vmes):
            self.hub.obdelaj(p, json.dumps({"id": "v", "type": "pair.invite", "payload": {}}))
        o = next(s for s in p.poslano if s.get("type") == "pair.invite.ok") if p.zadnji("pair.invite.ok") else None
        if o is not None:
            self.pridruzi(o["payload"], self.b, self.k_b, pricakovano=404)
        self.assertFalse(self.hub.ima_odprto_kodo())

    def test_odhod_vabitelja_ki_ni_v_krogu(self):
        """Umika v krogu ni (naprava samo z zetonom): vabilo zapre odidi sam."""
        zaslon, skrivnost = self.hub.ustvari_pridruzitev(link_hub_streznik.ZASLON)
        zeton = self.pridruzi({"qr_id": zaslon, "secret": skrivnost}, "telefon-1")
        v = self.vabi(zeton)
        self.post("/cast/devices/leave", {}, zeton)
        self.pridruzi(v, self.b, self.k_b, pricakovano=404)

    def test_odhod_obvesti_sosednja_sredisca(self):
        sosed = P.LaznaPovezava()
        self.hub._sosedje[self.zrtev] = sosed
        self.post("/cast/devices/leave", {}, self.seja(self.a))
        self.assertTrue(any(s.get("type") == "mesh.trust" for s in sosed.poslano), sosed.poslano)

    def test_kontrola_drugo_vabilo_ostane(self):
        zaslon, _ = self.hub.ustvari_pridruzitev(link_hub_streznik.ZASLON)
        v = self.vabi(self.seja(self.zrtev))
        self.odstrani(self.a)
        self.assertTrue(self.hub.pin_pridruzitve(zaslon))
        self.assertTrue(self.pridruzi(v, self.b, self.k_b))


# ---------------------------------------------------------------- 2. odjava med prijavo in iskanjem

class OdjavaMedOmrezjem(unittest.TestCase):
    def most(self):
        m = mock.MagicMock(_odjav=0, _hub_gostitelj=None, povezava=None, ob_seznanitvi=None)
        m.nastavitve.podatki = {}
        m._hub.return_value = ""

        def odjava():
            m._odjav += 1
        return m, odjava

    def nic_zapisanega(self, m):
        self.assertEqual(m.nastavitve.podatki, {})
        m.nastavitve.set.assert_not_called()
        m.nastavitve.shrani.assert_not_called()
        m._povezi.assert_not_called()

    def test_prijava_ob_zasedenem(self):
        m, odjava = self.most()

        def vstopnica(*_a):
            odjava()
            return "vstopnica", 200
        with mock.patch.object(safeer_link.link_tls, "potrdilo_huba", return_value=("cd" * 32, "k")), \
                mock.patch.object(safeer_link, "_kljuc_clana_kroga", return_value=True), \
                mock.patch.object(link_hub, "vzemi_vstopnico_s_podpisom", side_effect=vstopnica):
            L._prijava_ob_zasedenem(m, "wss://192.0.2.1:8990/cast/ws")
        self.nic_zapisanega(m)
        self.assertNotIn(mock.call("seznanitev", True), m._odziv.call_args_list)

    def test_poisci_hub(self):
        for isti in (True, False):
            with self.subTest(isti=isti):
                m, odjava = self.most()

                def poisci():
                    odjava()
                    return {"naslov": "wss://192.0.2.1:8990/cast/ws", "fp": "ab" * 32, "isti": isti}
                m._poisci_tuj_hub.side_effect = poisci
                m._seznanitve.return_value = {}
                with mock.patch.object(link_hub_streznik, "mesh_vklopljen", return_value=False):
                    self.assertFalse(L._poisci_hub(m))
                self.nic_zapisanega(m)

    def test_prevzem_gostovanja(self):
        m, odjava = self.most()
        g = m._gostitelj.return_value

        def preveri():
            odjava()
            return True
        g.preveri.side_effect = preveri
        g.streznik.vrata, g.streznik.odtis = 1, "ab" * 32
        self.assertFalse(L._prevzemi_gostovanje(m))
        self.nic_zapisanega(m)
        g.koncaj.assert_called_once()

    def test_odjava_pred_prevzemom_v_poisci_hub(self):
        m, odjava = self.most()
        m._prevzemi_gostovanje = types.MethodType(L._prevzemi_gostovanje, m)
        g = m._gostitelj.return_value
        g.streznik.vrata, g.streznik.odtis = 1, "ab" * 32

        def clan():
            odjava()
            return True
        m._clan_kroga.side_effect = clan
        m._hub_gostitelj = None
        m._poisci_tuj_hub.return_value = None
        with mock.patch.object(link_hub_streznik, "mesh_vklopljen", return_value=True):
            self.assertFalse(L._poisci_hub(m))
        self.nic_zapisanega(m)

    def test_odjava_pred_zagonom_v_mesh_lastni_hub(self):
        m, odjava = self.most()

        def v_rezervi():
            odjava()
            return False
        m._hub_gostitelj = mock.Mock()
        m._hub_gostitelj.v_rezervi.side_effect = v_rezervi
        g = m._gostitelj.return_value
        g.streznik.vrata, g.streznik.odtis = 1, "ab" * 32
        with mock.patch.object(link_hub_streznik, "mesh_vklopljen", return_value=True):
            L._mesh_lastni_hub(m)
        self.nic_zapisanega(m)

    def test_mesh_lastni_hub(self):
        m, odjava = self.most()
        g = m._gostitelj.return_value
        g.gostimo.side_effect = [False, True]
        g.preveri.side_effect = odjava
        g.streznik.vrata, g.streznik.odtis = 1, "ab" * 32
        with mock.patch.object(link_hub_streznik, "mesh_vklopljen", return_value=True):
            L._mesh_lastni_hub(m)
        self.nic_zapisanega(m)
        g.koncaj.assert_called_once()


# ---------------------------------------------------------------- 3. opozorilo po odjavi

class _Html(HTMLParser):
    def __init__(self):
        super().__init__()
        self.sklad, self.v = [], {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"):
            self.v[a["id"]] = list(self.sklad)
        if tag == "section":
            self.sklad.append(a.get("id") or "")

    def handle_endtag(self, tag):
        if tag == "section" and self.sklad:
            self.sklad.pop()


def _beri(*pot):
    with open(os.path.join(KOREN, *pot), encoding="utf-8") as d:
        return d.read()


class OpozoriloPoOdjavi(unittest.TestCase):
    def odjavi(self, naslov, zeton, uspe):
        m = mock.MagicMock(povezava=None, _hub_gostitelj=None)
        m._hub.return_value, m._zeton_http.return_value = naslov, zeton
        m.nastavitve.podatki = {}
        with mock.patch.object(link_hub, "odidi", return_value=uspe), \
                mock.patch.object(link_krog, "krog", return_value=mock.Mock(clani={})), \
                mock.patch.object(link_krog, "javni_kljuc_b64", return_value="k"), \
                mock.patch.object(link_krog, "pozabi_krog"):
            L._pozabi_napravo(m)
        return [c.args[1] for c in m._odziv.call_args_list if c.args[0] == "pozabljeno"]

    def test_izid_odhoda(self):
        for naslov, zeton, uspe, pricakovano in (("wss://h", "z", False, False), ("wss://h", None, True, False),
                                                 ("wss://h", "z", True, True), ("", None, False, True)):
            with self.subTest(naslov=naslov, zeton=zeton, uspe=uspe):
                self.assertEqual(self.odjavi(naslov, zeton, uspe), [pricakovano])

    def test_lastno_sredisce_in_clani_brez_povezave(self):
        clani = {"jaz": {"kljuc": "k"}, "tv": {"kljuc": "tv"}}
        krog = mock.Mock(clani=clani, clan=clani.get, clan_za_id=clani.get)
        for naslov, povezani, pricakovano in (("wss://127.0.0.1:1/cast/ws", [], False),
                                              ("wss://127.0.0.1:1/cast/ws", [{"id": "tv"}], True),
                                              ("wss://192.0.2.1:1/cast/ws", [], True), ("", [], False)):
            with self.subTest(naslov=naslov, povezani=povezani):
                m = mock.MagicMock(_hub_gostitelj=None, naprave_vse=povezani)
                m.povezava.aktivna = True
                m._hub.return_value, m._zeton_http.return_value = naslov, "z"
                m.nastavitve.podatki = {}
                with mock.patch.object(link_hub, "odidi", return_value=True), \
                        mock.patch.object(link_krog, "krog", return_value=krog), \
                        mock.patch.object(link_krog, "javni_kljuc_b64", return_value="k"), \
                        mock.patch.object(link_krog, "pozabi_krog"):
                    L._pozabi_napravo(m)
                m._odziv.assert_any_call("pozabljeno", pricakovano)

    @unittest.skipUnless(shutil.which("node"), "ni node")
    def test_stran_pokaze_izid(self):
        for izid, del_besedila in ((False, "ni bilo mogoče obvestiti"), (True, "Znova jo lahko")):
            with self.subTest(izid=izid):
                o = STRAN._stran([["__nastavi", "opombaPozabljeno", "hidden", True],
                                  ["pozabljeno", izid]])[-1]["opombaPozabljeno"]
                self.assertIn(del_besedila, o["besedilo"])
                self.assertFalse(o["skrit"])

    def test_stran(self):
        h = _Html()
        h.feed(_beri("assets", "link", "index.html"))
        self.assertEqual(h.v["opombaPozabljeno"], [], "sporocilo ne sme biti v zaslonu, ki se ob odjavi skrije")
        js = _beri("assets", "link", "link.js")
        self.assertEqual(js.count("\n      pozabljenoTu: "), js.count("\n      pozabljeno: "))


# ---------------------------------------------------------------- 4. pasica velja za svojo ponudbo

class PasicaPonudbe(unittest.TestCase):
    def test_klik_na_prejsnjo_ponudbo_ne_sprejme_nove(self):
        try:
            import safeer_control as sc
        except (ImportError, ValueError) as e:
            self.skipTest(f"GTK ni na voljo: {e}")
        from core import en_proces, obvestila, seja_prikaza
        for gumb in ("sprejmi", "zavrni"):
            with self.subTest(gumb=gumb):
                pr = link_predvajanje.Predvajanje.__new__(link_predvajanje.Predvajanje)
                a, b = ({"od": i, "cas": time.time(), "item": {"naslov": i}} for i in ("a", "b"))
                app = types.SimpleNamespace(link=types.SimpleNamespace(predvajanje=pr, naprave=[]), datoteke=None,
                                            nastavitve={"ui_language": "sl"}, _umakni_pasico=lambda *_a: None)
                app.predaja_sprejmi = types.MethodType(sc.SafeerControl.predaja_sprejmi, app)
                app.predaja_zavrni = types.MethodType(sc.SafeerControl.predaja_zavrni, app)
                pr.cakajoca = a
                with mock.patch.object(seja_prikaza, "je_wayland", return_value=True), \
                        mock.patch.object(obvestila, "poslji") as poslji:
                    sc.SafeerControl._pokazi_ponudbo(app, a)
                klik = {g[0]: g[2] for g in poslji.call_args.kwargs["gumbi"]}[gumb]
                pr.cakajoca = b          # nova ponudba je prisla, pasica se kaze prejsnjo
                with mock.patch.object(en_proces, "os_app") as os_app:
                    klik()
                self.assertIs(pr.cakajoca, b)
                os_app.return_value.activate_action.assert_not_called()


class PonudbaPrekDbus(unittest.TestCase):
    def test_prevzemi_ne_sprejme_tuje_ponudbe(self):
        try:
            import safeer_control as sc
        except (ImportError, ValueError) as e:
            self.skipTest(f"GTK ni na voljo: {e}")
        pr = link_predvajanje.Predvajanje.__new__(link_predvajanje.Predvajanje)
        link = types.SimpleNamespace(predvajanje=pr, naprave=[])
        app = types.SimpleNamespace(link=link, datoteke=None, _umakni_pasico=lambda *_a: None)
        app.predaja_sprejmi = types.MethodType(sc.SafeerControl.predaja_sprejmi, app)
        podatki = {"item": {"id": "x", "naslov": "A", "zvok": "https://a/b"}, "position_ms": 1, "duration_ms": 2}
        with mock.patch.object(sc.GLib, "idle_add") as idle:
            self.assertTrue(sc.SafeerControl._naprave_metoda(app, "Prevzemi", ["n-tv", json.dumps(podatki), "0"])["ok"])
        b = {"od": "b", "cas": time.time(), "item": {}}
        pr.cakajoca = b
        from core import en_proces
        with mock.patch.object(en_proces, "os_app") as os_app:
            idle.call_args.args[0](*idle.call_args.args[1:])
        self.assertIs(pr.cakajoca, b)
        os_app.return_value.activate_action.assert_not_called()


# ---------------------------------------------------------------- 5. sredisce z vec kodami

class VecKod(unittest.TestCase):
    ODTIS, PAR, NAPRAVA = "ab" * 32, "p1", "pc"

    def potrdi(self, kode, vnos, se_kod=None):
        krogi = []

        def zahteva(url, telo, **_k):
            if url.endswith("/spake"):
                koda = kode[len(krogi) % len(kode)]
                s = Spake2.streznik(koda, link_hub.IDENTITETA_HUBA, self.NAPRAVA, self.ODTIS.encode(), self.PAR.encode())
                _k, ca = s.zakljuci(bytes.fromhex(telo["pb"]))
                krogi.append(s)
                o = {"pa": s.sporocilo().hex(), "ca": ca.hex()}
                if len(kode) > 1:
                    o["se_kod"] = se_kod if se_kod is not None else len(kode) - len(krogi)
                return 200, o
            ok = krogi[-1].preveri(bytes.fromhex(telo["cb"]))
            return (200, {"token": "z"}) if ok else (409, {"code": "napacna_koda"})
        with mock.patch.object(link_hub, "_zahteva", side_effect=zahteva), \
                mock.patch.object(link_krog, "dokaz_kljuca", return_value={}):
            izid = link_hub.potrdi_kodo("wss://192.0.2.1:1/cast/ws", {"odtis": self.ODTIS, "pair_id": self.PAR},
                                        self.NAPRAVA, vnos)
        return izid, len(krogi)

    def test_druga_in_tretja_koda(self):
        self.assertEqual(self.potrdi(["111111", "222222"], "222222"), (("z", ""), 2))
        self.assertEqual(self.potrdi(["111111", "222222", "333333"], "333333"), (("z", ""), 3))

    def test_napacna_koda_ima_mejo(self):
        self.assertEqual(self.potrdi(["111111", "222222"], "999999"), ((None, "napacna_koda"), 2))
        self.assertEqual(self.potrdi(["1111", "2222"], "9999", se_kod=1000), ((None, "napacna_koda"), 3))
        self.assertEqual(self.potrdi(["1111", "2222"], "9999", se_kod="x"), ((None, "napacna_koda"), 1))

    def test_sredisce_z_eno_kodo(self):
        self.assertEqual(self.potrdi(["111111"], "999999"), ((None, "napacna_koda"), 1))


if __name__ == "__main__":
    unittest.main()
