"""Gledalec zaslona racunalnika (pregled 10. 12. 2026, tocke C1, C2, C3, C5, C8, C10): zvok, lepljenje po kosih,
izbira monitorja in kakovosti, bliznjice s krmilkami, samodejna obnova. Brez okna in brez omrezja."""
import json
import tempfile
import types
import unittest
from unittest import mock

import safeer_control
from core import link_daljinec, link_gledalec, link_vnos, link_zaslon, link_zaslon_profil, prostori_gledalec

JEZIKI = ("sl", "en", "de", "es", "fr", "it")
Gdk = safeer_control.Gdk


def _okno(**dodatno):
    okno = mock.MagicMock()
    okno.zaprto = False
    okno.control.nastavitve = types.SimpleNamespace(get=lambda k, d=None: d)
    for k, v in dodatno.items():
        setattr(okno, k, v)
    return okno


class Bliznjice(unittest.TestCase):
    def _tipke(self, zaporedje):
        okno = _okno(_crke_dol=set())
        okno.is_fullscreen.return_value = False
        for keyval, stanje, dol in zaporedje:
            safeer_control.OddaljeniGledalec._tipka(okno, None, types.SimpleNamespace(keyval=keyval, state=stanje), dol)
        return [c.args[0] for c in okno._poslji.call_args_list if c.args[0]]

    def test_ctrl_shift_in_alt_posljeta_tipko_ne_crke(self):
        ctrl, shift, alt = (Gdk.ModifierType.CONTROL_MASK, Gdk.ModifierType.SHIFT_MASK, Gdk.ModifierType.ALT_MASK)
        for stanje, keyval, crka in ((ctrl | shift, Gdk.KEY_T, "t"), (alt, Gdk.KEY_f, "f"), (ctrl, Gdk.KEY_t, "t")):
            # krmilka je spuscena pred crko: crka mora vseeno dobiti spust
            poslano = self._tipke(((keyval, stanje, True), (keyval, 0, False)))
            self.assertEqual(poslano, [{"vrsta": "tipka_dol", "tipka": crka}, {"vrsta": "tipka_gor", "tipka": crka}])
            self.assertIn(crka, link_vnos.TIPKE)

    def test_sam_ctrl_c_ostane_en_dogodek(self):
        ctrl = Gdk.ModifierType.CONTROL_MASK
        self.assertEqual(self._tipke(((Gdk.KEY_c, ctrl, True), (Gdk.KEY_c, ctrl, False))),
                         [{"vrsta": "tipka", "tipka": "kopiraj"}])

    def test_navadna_crka_ostane_besedilo(self):
        self.assertEqual(self._tipke(((Gdk.KEY_c, 0, True), (Gdk.KEY_c, 0, False))),
                         [{"vrsta": "besedilo", "besedilo": "c"}])


class Zvok(unittest.TestCase):
    GLAVA = {"hz": 48000, "kanali": 2, "oblika": "s16le"}

    def test_cevovod_samo_za_veljavno_glavo(self):
        self.assertIn("rate=48000,channels=2", link_gledalec.niz_zvoka(self.GLAVA))
        for slabo in (None, {}, dict(self.GLAVA, hz="48000"), dict(self.GLAVA, kanali=9), dict(self.GLAVA, oblika="x")):
            self.assertIsNone(link_gledalec.niz_zvoka(slabo))

    def test_okvir_zvoka_gre_v_predvajanje(self):
        zvok = mock.MagicMock()

        class _Gledalec:
            def __init__(self, *_a, **_k):
                pass

            def povezi(self):
                return types.SimpleNamespace(sirina=10, visina=10, podatki={"zvok": Zvok.GLAVA})

            def okvirji(self):
                yield link_gledalec.OKVIR_ZVOK, b"\0\0\0\0"

        okno = _okno()
        okno._pripravi_zvok.return_value = zvok
        with mock.patch.object(safeer_control, "Gledalec", _Gledalec), \
                mock.patch.object(safeer_control.threading, "Thread") as nit, \
                mock.patch.object(safeer_control.GLib, "idle_add"):
            safeer_control.OddaljeniGledalec._zacni(okno, {"naslov": "192.0.2.10", "seja": {}})
            nit.call_args.kwargs["target"]()
        self.assertEqual([c.args[0] for c in zvok.emit.call_args_list], ["push-buffer"])


class Lepljenje(unittest.TestCase):
    def test_kosi_pridejo_celi_skozi_gostitelja(self):
        besedilo = "ena\ndva\ttri " + "č" * 1000
        kosi = prostori_gledalec.kosi_besedila(besedilo)
        vnos = link_vnos.Vnos(xdotool="x")
        natipkano = []
        vnos._pozeni = lambda a: natipkano.append(a[-1]) or True
        for k in kosi:
            self.assertTrue(vnos.izvedi({"vrsta": "besedilo", "besedilo": k}), k[:20])
        self.assertEqual("".join(natipkano), "ena dva tri " + "č" * 1000)

    def test_meja_in_besedila_v_vseh_jezikih(self):
        self.assertEqual(len("".join(prostori_gledalec.kosi_besedila("a" * 9000))), prostori_gledalec.NAJVEC_BESEDILA)
        for j in JEZIKI:
            self.assertEqual(set(prostori_gledalec.BESEDILA[j]), set(prostori_gledalec.BESEDILA["en"]), j)
            for konec in ("prevzeto", "zaslon_spremenjen"):
                self.assertNotEqual(link_gledalec.sporocilo_konca(j, konec), konec)


class Obnova(unittest.TestCase):
    def test_omejeni_poskusi_samo_po_uspeli_povezavi(self):
        o = link_gledalec.Obnova()
        self.assertIsNone(o.naslednji(0))
        o.povezano(0)
        self.assertEqual([o.naslednji(1), o.naslednji(2), o.naslednji(3), o.naslednji(4)], [1.0, 3.0, 8.0, None])
        o.povezano(10)
        self.assertEqual(o.naslednji(10 + link_gledalec.STABILNA_SEJA_S), 1.0)

    def _konec(self, okvirji):
        class _Gledalec:
            def __init__(self, *_a, **_k):
                pass

            def povezi(self):
                return types.SimpleNamespace(sirina=10, visina=10, podatki={})

            def okvirji(self):
                yield from okvirji
                raise link_gledalec.NapakaGledalca("Povezava z napravo je bila prekinjena.")

        okno = _okno()
        napake = []
        with mock.patch.object(safeer_control, "Gledalec", _Gledalec), \
                mock.patch.object(safeer_control.threading, "Thread") as nit, \
                mock.patch.object(safeer_control.GLib, "idle_add",
                                  side_effect=lambda f, *a: f is okno._pokazi_napako and napake.append(a)):
            safeer_control.OddaljeniGledalec._zacni(okno, {"naslov": "192.0.2.10", "seja": {}})
            nit.call_args.kwargs["target"]()
        return napake[0][1]

    def test_znova_po_pretrgani_povezavi_ne_po_odvzemu(self):
        def obvestilo(konec):
            return [(link_gledalec.OKVIR_OBVESTILO, json.dumps({"konec": konec}).encode())]

        self.assertTrue(self._konec([]))
        self.assertTrue(self._konec(obvestilo("zaslon_spremenjen")))
        for konec in ("dostop", "prevzeto", "zajem"):
            self.assertFalse(self._konec(obvestilo(konec)), konec)


class PonovniZahtevek(unittest.TestCase):
    def test_po_zavrnitvi_ne_ponavlja(self):
        for koda, pricakovano in (("cas", True), ("ni_naprave", True), ("zajem_pada", False), ("", False)):
            okno = _okno()
            okno.control._nova_oddaljena_seja.return_value = {"ok": False, "koda": koda, "message": "m"}
            with mock.patch.object(safeer_control.threading, "Thread") as nit, \
                    mock.patch.object(safeer_control.GLib, "idle_add", side_effect=lambda f, *a: f(*a)):
                safeer_control.OddaljeniGledalec._ponovi(okno)
                nit.call_args.kwargs["target"]()
            self.assertEqual(okno._pokazi_napako.call_args_list, [mock.call("m", pricakovano)], koda)


class Nvenc(unittest.TestCase):
    def test_preizkus_odloci_in_brez_kartice_nic_ne_tece(self):
        klici = []

        def zazeni(ukaz, **_k):
            klici.append(ukaz)
            return types.SimpleNamespace(returncode=0 if ukaz[0] == "dela" else 1)

        with mock.patch.dict(link_zaslon._NVENC, clear=True):
            self.assertFalse(link_zaslon.nvenc_mozen("dela", zazeni, naprava="/ni/take"))
            self.assertEqual(klici, [])
            self.assertTrue(link_zaslon.nvenc_mozen("dela", zazeni, naprava="/dev/null"))
            self.assertFalse(link_zaslon.nvenc_mozen("ne", zazeni, naprava="/dev/null"))
            self.assertIn("h264_nvenc", klici[0])

    def test_ukaz_zajema(self):
        u = link_zaslon.ukaz_ffmpeg(":0", 1920, 1080, 1920, 1080, 60, "24M", None, nvenc=True)
        self.assertEqual((u[u.index("-c:v") + 1], link_zaslon.kodirnik_ukaza(u, True)), ("h264_nvenc", "h264_nvenc"))
        self.assertNotIn("libx264", u)


class Zaostanek(unittest.TestCase):
    """27. 12. 2026: dekoder ni dohajal, slike so se kopicile pred njim (91 MB), slika pa je zaostajala vec sekund."""

    def tek(self, dekodira, sekund=10, kos=70_000, zacetek=0.0):
        z, vrsta, t = link_gledalec.Zaostanek(), 0.0, zacetek
        for n in range(sekund * 60):
            t += 1 / 60
            vrsta = max(0.0, vrsta + kos - dekodira(n / 60) * kos / 60)
            if z.vstavljeno(kos, int(vrsta), t):
                return t - zacetek
        return None

    def test_prepocasen_dekoder(self):
        self.assertLess(self.tek(lambda _t: 34), 4)
        self.assertLess(self.tek(lambda _t: 46), 6)

    def test_dohaja_ali_dohiti(self):
        self.assertIsNone(self.tek(lambda _t: 60))
        self.assertIsNone(self.tek(lambda _t: 75))
        self.assertIsNone(self.tek(lambda t: 0 if 3 < t < 4 else 240), "enkraten zastoj, ki ga dohiti")

    def test_premor_omrezja_ni_pocasen_dekoder(self):
        """Slike iz premora pridejo naenkrat; dekoder jih dohiteva, zato se vrsta krajsa."""
        for premor in (1, 2, 3):
            for rezerva in (1.2, 1.5, 2.0):
                z, vrsta, kos = link_gledalec.Zaostanek(), 0.0, 70_000
                for n in range(60 * 30):
                    t = max(n / 60, 5 + premor) if 5 <= n / 60 < 5 + premor else n / 60
                    prej = (n - 1) / 60 if not 5 <= (n - 1) / 60 < 5 + premor else 5 + premor
                    vrsta = max(0.0, vrsta - rezerva * 60 * kos * max(0.0, t - prej)) + kos
                    self.assertFalse(z.vstavljeno(kos, int(vrsta), t), (premor, rezerva, n))

    def test_ena_velika_slika_ni_zaostanek(self):
        z = link_gledalec.Zaostanek()
        self.assertFalse(any(z.vstavljeno(1_500_000 if n % 60 == 0 else 9_000, 1_500_000 if n % 60 == 0 else 0, n / 60)
                             for n in range(600)))

    def okno(self, kakovost):
        o = mock.MagicMock(zaprto=False, id_naprave="n-zaost")
        safeer_control._IZBIRA_ZASLONA["n-zaost"] = {"quality": kakovost}
        self.addCleanup(safeer_control._IZBIRA_ZASLONA.pop, "n-zaost", None)
        return o

    def test_kakovost_gre_za_eno_stopnjo_nize(self):
        for kakovost, izbran in (("najvisja", 1), ("visoka", 2), ("srednja", 3)):
            o = self.okno(kakovost)
            safeer_control.OddaljeniGledalec._znizaj_kakovost(o, o.gledalec)
            o.izbira_kakovosti.set_selected.assert_called_once_with(izbran)
            o.vrstica.t.assert_called_once_with("kakovost_nizja")
            o.vrstica.sporoci.assert_called_once()
        for kakovost, stara_seja in (("nizka", False), ("najvisja", True)):
            o = self.okno(kakovost)
            safeer_control.OddaljeniGledalec._znizaj_kakovost(o, object() if stara_seja else o.gledalec)
            o.izbira_kakovosti.set_selected.assert_not_called()
            o.vrstica.sporoci.assert_not_called()

    def test_sporocilo_o_kakovosti_prezivi_novo_povezavo(self):
        for sporocilo_tece in (False, True):
            o = self.okno("visoka")
            o._seja, o._glava, o.vrstica.ime, o.vrstica._napis_cas = {}, {"profil": {"opis": "LAN"}}, "Prenosnik", int(sporocilo_tece)
            safeer_control.OddaljeniGledalec._povezano(o)
            self.assertEqual(o.vrstica.ime, "Prenosnik · LAN")
            self.assertEqual(o.vrstica.napis.set_text.called, not sporocilo_tece)


class IzbiraSeje(unittest.TestCase):
    def test_gledalec_poslje_kakovost_in_monitor(self):
        lazna = mock.MagicMock()
        lazna.link.naprave = [{"id": "n-izbira", "ime": "PC", "naslov": "192.0.2.10:7000"}]
        lazna.link.ukaz_pocakaj.return_value = {"ok": False}
        with mock.patch("core.link_zaslon_profil.lokalno_omrezje", return_value={}), \
                mock.patch.dict(safeer_control._IZBIRA_ZASLONA, {"n-izbira": {"quality": "srednja", "monitor": "HDMI-1"}}):
            safeer_control.SafeerControl._nova_oddaljena_seja(lazna, "n-izbira")
        poslano = lazna.link.ukaz_pocakaj.call_args.args[2]
        self.assertEqual((poslano["quality"], poslano["monitor"]), ("srednja", "HDMI-1"))

    def test_nizja_kakovost_ni_povozena_s_profilom(self):
        lan = {"vrsta": "ethernet", "hitrost_mbps": 1000}
        profil = link_zaslon_profil.izberi(False, "ethernet", lan, 1.0, safeer_control.zmoznosti_gledalca("nizka"))
        self.assertEqual((profil["kodek"], profil["izvorna"]), ("", False))
        self.assertEqual(link_zaslon_profil.velikost((2560, 1440), profil, (1280, 720)), (1280, 720))
        self.assertIn("brezizgubno", safeer_control.zmoznosti_gledalca("najvisja"))

    def test_gostitelj_prebere_monitor_samo_kot_kratek_niz(self):
        self.assertEqual(link_daljinec._zmoznosti_zaslona({"monitor": "HDMI-1"}), {"monitor": "HDMI-1"})
        for slabo in ({"monitor": 2}, {"monitor": "x" * 40}, {}):
            self.assertEqual(link_daljinec._zmoznosti_zaslona(slabo), {})


class Gostitelj(unittest.TestCase):
    """zacni() na namizju X11 z dvema monitorjema: izbrani se zajame; druga naprava dobi obvestilo o prevzemu."""

    MONITORJI = [{"ime": "eDP-1", "x": 0, "y": 0, "sirina": 1920, "visina": 1080},
                 {"ime": "HDMI-1", "x": 1920, "y": 0, "sirina": 2560, "visina": 1440}]

    def setUp(self):
        mapa = tempfile.TemporaryDirectory()
        self.addCleanup(mapa.cleanup)
        self.z = link_zaslon.Zaslon(tls_mapa=mapa.name, ffmpeg="/bin/true", vklopljeno=True)
        izvirni_get = link_zaslon.os.environ.get

        def deljeni(izhod=""):
            return next((m for m in self.MONITORJI if m["ime"] == izhod), self.MONITORJI[0])

        for p in (mock.patch.object(link_zaslon.Zaslon, "_streci", lambda self, *a: None),
                  mock.patch("core.seja_prikaza.je_wayland", return_value=False),
                  mock.patch.object(link_zaslon, "_monitorji", return_value=self.MONITORJI),
                  mock.patch.object(link_zaslon, "_deljeni_monitor", side_effect=deljeni),
                  mock.patch.object(link_zaslon, "vaapi_naprava", return_value=None),
                  mock.patch.object(link_zaslon, "privzeti_monitor", return_value=None),
                  mock.patch.object(link_zaslon.os.environ, "get",
                                    side_effect=lambda k, d=None: ":0" if k == "DISPLAY" else izvirni_get(k, d))):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.z.ustavi)

    def test_izbrani_monitor(self):
        seja = self.z.zacni("tv", monitor="HDMI-1")
        self.assertEqual((seja["monitor"], [m["name"] for m in seja["monitors"]]), ("HDMI-1", ["eDP-1", "HDMI-1"]))
        self.assertEqual(self.z._izvor, (2560, 1440))
        self.assertEqual(self.z._vnos.odmik, (1920, 0))
        self.assertEqual(self.z.zacni("tv", monitor="ni-ga")["monitor"], "eDP-1")

    def test_prevzem_pove_staremu_gledalcu(self):
        for druga, pricakovano in (("tablica", {"konec": "prevzeto"}), ("tv", None)):
            self.z.zacni("tv")
            self.z._povezan = True
            with mock.patch.object(self.z, "ustavi", wraps=self.z.ustavi) as ustavi:
                self.z.zacni(druga)
            self.assertEqual(ustavi.call_args_list[0].kwargs.get("obvestilo"), pricakovano)


if __name__ == "__main__":
    unittest.main()
