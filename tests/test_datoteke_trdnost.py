"""Trdnost dela z datotekami (pregled 25. 12. 2026): priljubljene, posiljanje napravam, slicice, ikone."""
import errno
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import link_datoteke, os_datoteke, os_lupina, priljubljeno  # noqa: E402


class _Mapa(unittest.TestCase):
    def setUp(self):
        self.mapa = tempfile.mkdtemp(prefix="safeer-trdnost-")
        self.addCleanup(shutil.rmtree, self.mapa, True)

    def dat(self, ime, vsebina=b"x"):
        pot = os.path.join(self.mapa, ime)
        os.makedirs(os.path.dirname(pot), exist_ok=True)
        with open(pot, "wb") as f:
            f.write(vsebina)
        return pot


class Priljubljene(_Mapa):
    def setUp(self):
        super().setUp()
        self.p = priljubljeno.Priljubljeno(os.path.join(self.mapa, "nast", "priljubljeno.json"))

    def poti(self):
        with open(self.p.pot, encoding="utf-8") as f:
            return [x["pot"] for x in json.load(f)["datoteke"]]

    def test_presledek_na_koncu_imena_je_del_imena(self):
        pot = self.dat("porocilo ")
        self.p.preklopi("datoteka", pot, True)
        self.assertEqual([d["pot"] for d in self.p.stanje()["datoteke"]], [pot])

    def test_premik_v_premaknjeni_mapi_sledi_najbolj_natancnemu_paru(self):
        a = self.dat("mapa/pod/a.txt")
        self.p.preklopi("datoteka", a, True)
        self.p.premaknjeno([[os.path.join(self.mapa, "mapa"), "/x/mapa"], [os.path.dirname(a), "/y/pod"]])
        self.assertEqual(self.poti(), ["/y/pod/a.txt"])

    def test_neberljiv_zapis_se_ne_prepise_s_praznim(self):
        a, b = self.dat("a.txt"), self.dat("b.txt")
        self.p.preklopi("datoteka", a, True)
        pravi = open

        def odpri(pot, *arg, **kw):
            if pot == self.p.pot and (arg[:1] or ("r",))[0].startswith("r"):
                raise OSError(errno.EIO, "disk")
            return pravi(pot, *arg, **kw)
        with mock.patch("builtins.open", odpri):
            with self.assertRaises(OSError):
                self.p.preklopi("datoteka", b, True)
            self.assertEqual(self.p.stanje()["datoteke"], [])      # namizje dela naprej
        self.assertEqual(self.poti(), [a])

    def test_ime_ki_ni_utf8(self):
        ime = os.fsdecode(b"slika-\xe8.jpg")
        pot = self.dat(ime)
        self.p.preklopi("datoteka", pot, True)
        self.assertEqual([d["pot"] for d in self.p.stanje()["datoteke"]], [pot])


class _Obravnava:
    def __init__(self, obseg=None, telo=None):
        self.headers = {"Range": obseg} if obseg else {}
        self.wfile, self.koda, self.glave, self.close_connection = io.BytesIO(), None, {}, False
        self.rfile, self.connection = telo, mock.Mock()

    def send_response(self, koda):
        self.koda = koda

    def send_header(self, k, v):
        self.glave[k] = v

    def end_headers(self):
        pass


class Posiljanje(_Mapa):
    def test_skrajsana_datoteka_zapre_povezavo(self):
        """Naprava je dobila obljubljeno dolzino, bajtov pa ni vec: brez zaprtja bi cakala do roka in naslednji odgovor
        na isti povezavi vzela za konec te datoteke."""
        pot = self.dat("film.bin", b"a" * 10)
        o = _Obravnava()
        pravi = os.fstat

        def vecja(fd):
            s = pravi(fd)
            return types.SimpleNamespace(st_size=s.st_size + 90, st_mode=s.st_mode)
        with mock.patch.object(link_datoteke.os, "fstat", vecja):
            link_datoteke._poslji_datoteko(o, pot, False)
        self.assertEqual(o.glave["Content-Length"], "100")
        self.assertTrue(o.close_connection)

    def test_izginula_datoteka_je_404_in_ne_pol_odgovora(self):
        o = _Obravnava()
        link_datoteke._poslji_datoteko(o, os.path.join(self.mapa, "ni.bin"), False)
        self.assertEqual(o.koda, 404)

    def test_neberljiva_datoteka_ni_ista_kot_manjkajoca(self):
        """Naprava pri 404 napise »Datoteke na napravi ni več«; datoteka brez pravice branja pa je se tam."""
        pot = self.dat("film.bin", b"0123456789")
        o = _Obravnava()
        with mock.patch("builtins.open", side_effect=PermissionError(13, "ni pravic")):
            link_datoteke._poslji_datoteko(o, pot, False)
        self.assertEqual(o.koda, 403)

    def test_celotna_in_delna(self):
        pot = self.dat("film.bin", b"0123456789")
        for obseg, koda, telo in ((None, 200, b"0123456789"), ("bytes=2-4", 206, b"234"), ("bytes=-3", 206, b"789")):
            o = _Obravnava(obseg)
            link_datoteke._poslji_datoteko(o, pot, False)
            self.assertEqual((o.koda, o.wfile.getvalue(), o.close_connection), (koda, telo, False))

    def test_urejanje_ima_rok_za_telo(self):
        class Obstane:
            def read(self, _n):
                raise TimeoutError("naprava je izginila")
        o = _Obravnava(telo=Obstane())
        o.headers = {"X-Safeer-Token": "z", "Content-Length": "20"}
        s = mock.Mock()
        s.zeton_velja.return_value = True
        link_datoteke.uredi_pot(o, s, "/d/abc")
        o.connection.settimeout.assert_called_with(link_datoteke.ROK_BRANJA_POPRAVKA_S)
        self.assertTrue(o.close_connection)
        s.uredi.assert_not_called()

    def test_rok_za_telo_ne_ostane_na_povezavi(self):
        """Film na isti povezavi sme v premoru cakati dlje kot branje telesa ukaza."""
        o = _Obravnava(telo=io.BytesIO(b"[]"))
        o.headers = {"X-Safeer-Token": "z", "Content-Length": "2"}
        s = mock.Mock()
        s.zeton_velja.return_value = True
        link_datoteke.uredi_pot(o, s, "/d/abc")
        self.assertEqual(o.koda, 400)
        self.assertIs(o.connection.settimeout.call_args.args[0], o.connection.gettimeout.return_value)


@unittest.skipUnless(shutil.which("ffmpeg"), "ni ffmpeg")
class Slicica(_Mapa):
    def test_seznam_s_koncnico_mp4_ne_pokaze_druge_datoteke(self):
        skrit = os.path.join(self.mapa, "zunaj.mp4")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=red:s=320x240:d=4", "-c:v",
                        "mpeg4", skrit], check=True, timeout=60, stdin=subprocess.DEVNULL)
        self.assertTrue(link_datoteke._slicica_videa(skrit, 200))
        self.assertIsNone(link_datoteke._slicica_videa(self.dat("p.mp4", b"ffconcat version 1.0\nfile zunaj.mp4\n"), 200))


class Lupina(_Mapa):
    def test_prekinjen_zapis_ikone_ne_ostane(self):
        import base64
        import pathlib
        slika = "data:image/png;base64," + base64.b64encode(b"cela slika").decode()
        pravi = pathlib.Path.write_bytes

        def pol(pot, b):
            pravi(pot, b[:3])
            raise OSError(errno.ENOSPC, "poln disk")
        with mock.patch.object(os_lupina, "_mapa_ikon", return_value=pathlib.Path(self.mapa)):
            with mock.patch.object(pathlib.Path, "write_bytes", pol):
                self.assertEqual(os_lupina.ikona_v_url(slika), "")
            url = os_lupina.ikona_v_url(slika)
        imena = [i for i in os.listdir(self.mapa) if i.endswith(".png")]
        self.assertEqual(len(imena), 1)
        with open(os.path.join(self.mapa, imena[0]), "rb") as f:
            self.assertEqual(f.read(), b"cela slika")
        self.assertTrue(url.endswith(imena[0]))


class PrenosiNaprav(_Mapa):
    HASH = "ab" * 20

    def bkod(self, x):
        if isinstance(x, int):
            return b"i%de" % x
        if isinstance(x, bytes):
            return b"%d:%s" % (len(x), x)
        if isinstance(x, list):
            return b"l" + b"".join(map(self.bkod, x)) + b"e"
        return b"d" + b"".join(self.bkod(k) + self.bkod(x[k]) for k in sorted(x)) + b"e"

    def seja(self, ime="film.mkv", kos=4):
        izhod, stanje = os.path.join(self.mapa, "izhod"), os.path.join(self.mapa, "stanje")
        self.dat("izhod/" + ime, b"12345678")
        self.dat("stanje/session.json", json.dumps({"torrents": {"0": {"info_hash": self.HASH, "output_folder": izhod}}}).encode())
        self.dat("stanje/%s.torrent" % self.HASH, self.bkod({b"info": {b"length": 8, b"name": ime.encode(), b"piece length": kos}}))
        self.dat("stanje/%s.bitv" % self.HASH, b"\xff")
        return stanje

    def test_neveljavna_dolzina_kosa_ni_preneseno(self):
        self.assertEqual(link_datoteke.ze_preneseno(self.HASH, 0, [self.seja()])[1], 0)
        for kos in (0, -4):
            self.assertEqual(link_datoteke.ze_preneseno(self.HASH, 0, [self.seja(kos=kos)]), ("", -1))

    def test_preneseni_program_ne_gre_napravi_kot_tok(self):
        from core import os_torrent
        d = link_datoteke.Datoteke.__new__(link_datoteke.Datoteke)
        d.streznik = mock.Mock()
        with self.assertRaises(os_torrent.NapakaTorrenta):
            d.tok_torrenta("magnet:?xt=urn:btih:" + self.HASH, "n-1", datoteka=0, mape_stanja=[self.seja("zazeni.desktop")])
        d.streznik.dodaj_datoteko_toka.assert_not_called()

    def test_film_ki_ga_pravkar_hocejo_ciscenje_ne_odstrani(self):
        d = link_datoteke.Datoteke.__new__(link_datoteke.Datoteke)
        d.streznik = mock.Mock()
        t = mock.Mock(mapa_prenosov="", mapa_stanja="")
        t.preberi.return_value = {"datoteke": [{"i": 0, "vrsta": "video", "velikost": 1, "ime": "a.mkv"}]}
        with mock.patch.object(link_datoteke, "pocisti_neuporabljene", return_value=[]) as pocisti, \
                mock.patch.object(link_datoteke, "naslov_do_huba", return_value="x"):
            d.tok_torrenta("magnet:?xt=urn:btih:" + self.HASH, "n-1", hub_url="h", torrenti=t, zmogljivost=lambda *_: "",
                           mape_stanja=[], pot_rabe=os.path.join(self.mapa, "raba.json"))
        self.assertEqual([k.kwargs.get("obdrzi") for k in pocisti.call_args_list], [self.HASH])

    def test_obdrzi_pove_ce_se_ni_zapisalo(self):
        pot = os.path.join(self.mapa, "opisi.json")
        self.assertTrue(link_datoteke.nastavi_obdrzi(pot, self.HASH, True))
        from core import shramba_json
        with mock.patch.object(shramba_json, "atomsko_odpri", side_effect=OSError(errno.ENOSPC, "poln disk")):
            self.assertFalse(link_datoteke.nastavi_obdrzi(pot, self.HASH, True))

    def test_neberljiva_seja_ne_izbrise_opisov(self):
        t = types.SimpleNamespace(mapa_stanja=os.path.join(self.mapa, "m"))
        self.assertFalse(link_datoteke.v_seji_motorja(t, self.HASH))     # seje ni: torrenta ni
        self.dat("m/session.json", b"{\"torrents\": {")                  # motor jo ravno pise
        self.assertTrue(link_datoteke.v_seji_motorja(t, self.HASH))

    def test_neznan_prostor_ni_dovolj_prostora(self):
        with mock.patch.object(link_datoteke.shutil, "disk_usage", side_effect=OSError(errno.EIO, "disk")), \
                mock.patch.object(link_datoteke, "prosti_pomnilnik", return_value=-1):
            self.assertEqual(link_datoteke.prosta_zmogljivost(self.mapa, 1, procesor=False), "ni_prostora")

    def test_naslov_filma_ne_pokaze_poznejse_datoteke_z_istim_imenom(self):
        """Film je bil izbrisan (rocno ali s samodejnim ciscenjem), na isti poti je zdaj druga datoteka."""
        import threading
        s = link_datoteke.StreznikDatotek.__new__(link_datoteke.StreznikDatotek)
        s._kljucavnica = threading.RLock()
        s._tokovi, s._tokovi_torrentov, s._datoteke_tokov = {}, {}, {}
        s.zeton_velja = lambda *_a, **_k: True
        pot = self.dat("film.mkv", b"film")
        def koda(skrivnost):
            o = _Obravnava()
            o.headers = {"X-Safeer-Token": "z"}
            link_datoteke.posreduj_tok(o, s, skrivnost, False)
            return o.koda
        film, lasten = (s.dodaj_datoteko_toka(pot, z).split("/")[2] for z in ("predvajalnik", None))
        self.assertEqual((koda(film), koda(lasten)), (200, 200))
        os.rename(self.dat("zasebno", b"drugo"), pot)
        self.assertEqual((koda(film), koda(lasten)), (404, 200))

    def test_odstranitev_prenosa_pusti_tokove_drugih(self):
        s = link_datoteke.StreznikDatotek.__new__(link_datoteke.StreznikDatotek)
        import threading
        s._kljucavnica = threading.RLock()
        s._tokovi, s._tokovi_torrentov = {}, {}
        s.dodaj_tok("http://127.0.0.1:1/t/a/film.mkv", None, 7)
        s.dodaj_tok("http://127.0.0.1:1/t/b/film.mkv", None, 71)
        s.pozabi_tokove(7)
        self.assertEqual([naslov for naslov, _z in s._tokovi.values()], ["http://127.0.0.1:1/t/b/film.mkv"])


class PremikZNaprave(_Mapa):
    def test_prekinjen_premik_na_drug_disk_ne_pusti_pol_datoteke(self):
        from core import link_urejanje
        vir = self.dat("a/film.bin", b"x" * 1000)
        os.mkdir(os.path.join(self.mapa, "b"))

        def poln(*_a, **_k):
            raise OSError(errno.ENOSPC, "poln disk")
        with mock.patch.object(os_datoteke, "_preimenuj_brez_prepisa", side_effect=OSError(errno.EXDEV, "drug disk")), \
                mock.patch.object(os_datoteke, "_kopiraj", side_effect=poln):
            with self.assertRaises(link_urejanje.NapakaUrejanja):
                link_urejanje.premakni(vir, os.path.join(self.mapa, "b"))
        self.assertTrue(os.path.exists(vir))
        self.assertEqual(os.listdir(os.path.join(self.mapa, "b")), [])

    def test_delni_premik_ni_uspeh(self):
        """Povezava, ki je disk (FAT) ne sprejme, ostane na starem mestu: naprava mora izvedeti, da premik ni popoln."""
        from core import link_urejanje
        vir, cilj = os.path.join(self.mapa, "a/album"), os.path.join(self.mapa, "b")
        self.dat("a/album/f")
        os.symlink("f", os.path.join(vir, "l"))
        os.mkdir(cilj)
        pravi = os_datoteke._preimenuj_brez_prepisa

        def drug_disk(a, b):
            if a == vir:
                raise OSError(errno.EXDEV, "drug disk")
            return pravi(a, b)
        with mock.patch.object(os_datoteke, "_preimenuj_brez_prepisa", drug_disk), \
                mock.patch.object(os_datoteke.os, "symlink", side_effect=PermissionError(errno.EPERM, "FAT")):
            with self.assertRaisesRegex(link_urejanje.NapakaUrejanja, "delno"):
                link_urejanje.premakni(vir, cilj)
        self.assertTrue(os.path.islink(os.path.join(vir, "l")))
        self.assertTrue(os.path.exists(os.path.join(cilj, "album/f")))

    def test_vir_ki_izgine_pred_preverbo_prostora_ne_podre_ostalih(self):
        a, b, cilj = self.dat("a.txt"), self.dat("b.txt"), os.path.join(self.mapa, "cilj")
        os.mkdir(cilj)
        prava = os_datoteke._zmanjka_prostora

        def izgine(viri, kam):
            os.unlink(a)
            return prava(viri, kam)
        with mock.patch.object(os_datoteke, "_zmanjka_prostora", izgine):
            r = os_datoteke.prilepi([a, b], cilj)
        self.assertEqual((os.listdir(cilj), [n["pot"] for n in r["napake"]]), (["b.txt"], [a]))

    def test_rocni_premik_v_smeti_zmore_ime_ki_ni_utf8(self):
        from core import gostitelj, link_urejanje
        vir = self.dat(os.fsdecode(b"caf\xe8.txt"))
        with mock.patch.object(gostitelj, "podatki_gostitelja", return_value=self.mapa):
            link_urejanje._v_smeti_rocno(vir)
        with open(os.path.join(self.mapa, "Trash/info", os.path.basename(vir) + ".trashinfo"), encoding="utf-8") as f:
            self.assertIn("caf%E8.txt", f.read())
        self.assertFalse(os.path.exists(vir))

    def test_delna_obnova_iz_smeti_ni_cist_uspeh(self):
        """Na drugem disku je kopija, v Smeteh pa se ostanek: »obnovljeno« bi uporabnika zavedlo, da Smeti izprazni."""
        smeti = os.path.join(self.mapa, "Trash")
        self.dat("Trash/files/x")
        os.mkdir(os.path.join(smeti, "info"))
        opis = os.path.join(smeti, "info/x.trashinfo")
        with open(opis, "w") as f:
            f.write("[Trash Info]\nPath=%s/nazaj.txt\n" % self.mapa)
        for klic in (lambda: os_datoteke.obnovi_iz_smeti("x"),
                     lambda: os_datoteke.razveljavi({"vrsta": "smeti", "idji": ["x"]})["napake"][0]):
            with mock.patch.object(os_datoteke, "_mapa_smeti", return_value=smeti), \
                    mock.patch.object(os_datoteke, "_prestavi", return_value=False):
                self.assertEqual(klic()["napaka"], "delno")
                self.assertEqual(os_datoteke.razveljavi({"vrsta": "smeti", "idji": ["x"]})["narejeno"], 1)
        self.assertTrue(os.path.exists(opis))

    def test_datoteke_ki_nastane_vmes_ne_prepise(self):
        from core import link_urejanje
        vir, cilj = self.dat("a/x.txt", b"nova"), self.dat("a/y.txt", b"tuja")
        for dejanje in (lambda: link_urejanje.preimenuj(vir, "y.txt"),
                        lambda: link_urejanje.premakni(self.dat("c/y.txt", b"nova"), os.path.dirname(cilj))):
            with mock.patch.object(link_urejanje.os.path, "lexists", return_value=False):
                with self.assertRaisesRegex(link_urejanje.NapakaUrejanja, "obstaja"):
                    dejanje()
            with open(cilj, "rb") as f:
                self.assertEqual(f.read(), b"tuja")


class UstvariNaPolnemDisku(_Mapa):
    POLN = OSError(errno.ENOSPC, "poln disk")

    def test_nova_mapa_pove_da_ni_prostora(self):
        with mock.patch.object(os_datoteke.os, "mkdir", side_effect=self.POLN):
            self.assertEqual(os_datoteke.ustvari_mapo(self.mapa, "a")["napaka"], "ni_prostora")

    def test_prekinjena_predloga_ne_pusti_polovicne_datoteke(self):
        predloga, cilj = self.dat("predloge/dopis.odt", b"abcdef"), os.path.join(self.mapa, "cilj")
        os.mkdir(cilj)

        def pol(_vir, c):
            c.write(b"abc")
            raise self.POLN
        with mock.patch.object(os_datoteke, "predloge", return_value=[{"pot": predloga}]), \
                mock.patch.object(os_datoteke.shutil, "copyfileobj", pol):
            r = os_datoteke.ustvari_datoteko(cilj, "dopis", predloga=predloga)
        self.assertEqual((r["napaka"], os.listdir(cilj)), ("ni_prostora", []))


class OznakaGledanja(unittest.TestCase):
    def test_dvoumna_oznaka_ne_odstrani_napacnega_filma(self):
        d = link_datoteke.Datoteke.__new__(link_datoteke.Datoteke)
        a, b = "abcdef0" + "1" * 33, "abcdef0" + "2" * 33
        d.gledanje, d.odstrani_gledanje = lambda: [{"hash": a}, {"hash": b}], mock.Mock(return_value=True)
        self.assertFalse(d.odstrani_prenos(link_datoteke.oznaka_gledanja(b)))
        d.odstrani_gledanje.assert_not_called()


class Namizje(_Mapa):
    def test_zaznamek_drugega_racunalnika_ni_domaca_mapa(self):
        os.makedirs(os.path.join(self.mapa, ".config/gtk-3.0"))
        a, b = os.path.join(self.mapa, "moja"), os.path.join(self.mapa, "caf\udce8")
        os.mkdir(a)
        os.mkdir(b)
        self.dat(".config/gtk-3.0/bookmarks", os.fsencode("file://drug-racunalnik%s Tuja\nfile://%s Ime \udce8\nfile://%s/caf%%E8 Kava\n" % (a, a, self.mapa)))
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": os.path.join(self.mapa, ".config")}):
            z = os_datoteke.zaznamki(self.mapa)
        self.assertEqual([x["pot"] for x in z], [a, b])
        self.assertNotIn("Tuja", [x["ime"] for x in z])

    def test_slicica_datoteke_ki_ni_utf8_ne_podre_ostalih(self):
        a, b = self.dat(os.fsdecode(b"a-\xe8.txt")), self.dat("b.txt")
        self.assertEqual(os_datoteke.slicice([a, b]), {})

    def test_slicica_je_zasebna(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("ni Pillow")
        pot = os.path.join(self.mapa, "s.png")
        Image.new("RGB", (900, 900)).save(pot)
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": os.path.join(self.mapa, "cache")}):
            s = os_datoteke.slicica(pot)
        self.assertTrue(s)
        self.assertEqual(os.stat(os.path.dirname(s)).st_mode & 0o077, 0)

    def test_surov_seznam_naslovov_ohrani_bajte_imena(self):
        a, b = self.dat(os.fsdecode(b"a-\xe8.txt")), self.dat(os.fsdecode(b"b-\xe8.txt"))
        surovo = b"file://" + os.fsencode(a) + b"\r\n" + os.fsencode(b) + b"\r\n"
        self.assertEqual(sorted(os_datoteke.poti_iz_seznama_naslovov(surovo)), sorted([a, b]))

    def test_razveljavi_najde_ime_ki_ni_utf8(self):
        self.dat("Trash/info/x.trashinfo", b"[Trash Info]\nPath=/a/slika-%E8.jpg\n")
        with mock.patch.object(os_datoteke, "_mapa_smeti", return_value=os.path.join(self.mapa, "Trash")):
            self.assertEqual(os_datoteke._id_po_izbrisu(os.fsdecode(b"/a/slika-\xe8.jpg"), 0), "x")

    def test_ozadje_ki_se_ni_nastavilo_ni_uspeh(self):
        shramba = mock.Mock()
        shramba.get.return_value = {}
        slika = self.dat("o.png")
        self.assertRaises(OSError, os_lupina.nastavi_videz, shramba, {"ozadje": slika}, lambda _p: False)
        os_lupina.nastavi_videz(shramba, {"ozadje": slika}, lambda _p: True)


class Naslovi(_Mapa):
    def test_naslov_datoteke_ki_ni_utf8(self):
        pot = self.dat(os.fsdecode(b"slika-\xe8.jpg"))
        naslov = "file://" + self.mapa + "/slika-%E8.jpg"
        self.assertEqual(os_datoteke.poti_iz_naslovov([naslov]), [pot])


if __name__ == "__main__":
    unittest.main()
