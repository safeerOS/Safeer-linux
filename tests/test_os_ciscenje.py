"""Ciscenje: samo znani predpomnilniki, programi ki tecejo ostanejo, od podvojenih vedno ostane en izvod."""
import contextlib
import os
import shutil
import sys
import tempfile
import time
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import os_ciscenje as c  # noqa: E402
from core import os_datoteke as o  # noqa: E402


class Osnova(unittest.TestCase):
    def setUp(self):
        self.dom = os.path.realpath(tempfile.mkdtemp(prefix="safeer-ciscenje-"))
        self.addCleanup(shutil.rmtree, self.dom, True)

    def pisi(self, rel, vsebina=b"x", mb=0):
        pot = os.path.join(self.dom, rel)
        os.makedirs(os.path.dirname(pot), exist_ok=True)
        with open(pot, "wb") as d:
            d.write(vsebina * (mb * 1024 * 1024 // len(vsebina)) if mb else vsebina)
        return pot

    def staraj(self, *poti, ur=69):
        for pot in poti:
            os.utime(pot, (time.time() - ur * 3600,) * 2)


class Predpomnilniki(Osnova):
    def test_pocisti_samo_znano_in_netekoce(self):
        chrome = self.pisi(".cache/google-chrome/Default/a", mb=2)
        npm = self.pisi(".npm/_cacache/b", mb=2)
        tuje = self.pisi(".cache/nekaj/c", mb=2)
        self.staraj(chrome, npm, tuje)
        r = c.pocisti(["chrome", "npm", "../nekaj", "nekaj"], self.dom, procesi=lambda: {"chrome"})
        self.assertTrue(os.path.exists(chrome), "brskalnik tece")
        self.assertFalse(os.path.exists(npm))
        self.assertTrue(os.path.isdir(os.path.join(self.dom, ".npm/_cacache")), "mapa sama ostane")
        self.assertTrue(os.path.exists(tuje))
        self.assertEqual(r["preskoceno"], ["chrome", "../nekaj", "nekaj"])
        self.assertGreaterEqual(r["sproscenih"], 2 * 1024 * 1024)

    def test_neznani_procesi_in_simbolne_povezave(self):
        dokument = self.pisi("Documents/pomembno", mb=2)
        os.makedirs(os.path.join(self.dom, ".cache"))
        os.symlink(os.path.join(self.dom, "Documents"), os.path.join(self.dom, ".cache/thumbnails"))
        chrome = self.pisi(".cache/google-chrome/a", mb=2)
        notri = os.path.join(self.dom, ".cache/google-chrome/povezava")
        os.symlink(os.path.join(self.dom, "Documents"), notri)
        self.staraj(chrome, dokument)
        os.utime(notri, (0, 0), follow_symlinks=False)
        c.pocisti(["slicice", "chrome"], self.dom, procesi=lambda: None)
        self.assertTrue(os.path.exists(chrome), "procesov ne poznamo: ne brisemo")
        c.pocisti(["slicice", "chrome"], self.dom, procesi=lambda: set())
        self.assertFalse(os.path.lexists(notri))
        self.assertTrue(os.path.exists(dokument))

    def test_uporabljeno_v_44_urah_ostane(self):
        staro = self.pisi(".cache/pip/x/staro", mb=2)
        brano = self.pisi(".cache/pip/brano", mb=2)
        nedavno = self.pisi(".cache/pip/nedavno", mb=2)
        self.staraj(staro, brano)
        self.staraj(nedavno, ur=67)     # relatime: branje pred 43 urami lahko pusti tak cas dostopa
        os.utime(brano, (time.time(), time.time() - 69 * 3600))      # stara vsebina, danes brana
        p = c.pregled(self.dom, procesi=lambda: set())
        self.assertLess(p["skupine"][0]["velikost"], 3 * 1024 * 1024)
        c.pocisti(["pip"], self.dom, procesi=lambda: set())
        self.assertFalse(os.path.exists(staro))
        self.assertFalse(os.path.isdir(os.path.dirname(staro)))
        self.assertTrue(os.path.exists(brano) and os.path.exists(nedavno))

    def test_drug_disk_v_predpomnilniku_ostane(self):
        tuja = [self.pisi(".cache/pip/priklop/a", mb=1), self.pisi(".cache/uv/priklop/x/a", mb=1),
                self.pisi(".cache/uv/archive-v0/priklop/a", mb=1), self.pisi(".gradle/caches/priklop/a", mb=1)]
        self.staraj(*tuja)
        pravi = os.stat

        def stat_(pot, *a, **k):
            st = pravi(pot, *a, **k)
            if str(pot).endswith("priklop"):
                return mock.Mock(st_dev=st.st_dev + 1, st_mode=st.st_mode)
            return st
        with mock.patch.object(c.os, "stat", stat_):
            c.pocisti(["pip", "uv", "gradle"], self.dom, procesi=lambda: set())
        self.assertEqual([p for p in tuja if not os.path.exists(p)], [])

    def test_vezan_priklop_z_istega_diska_ostane(self):
        # mount --bind istega diska ima isti st_dev; pozna ga samo seznam priklopov.
        tuja = [self.pisi(".cache/pip/http/a", mb=1), self.pisi(".cache/uv/archive-v0/vez/a", mb=1)]
        self.staraj(*tuja)
        vezi = {os.path.dirname(p) for p in tuja}
        with mock.patch.object(c, "_priklopi", lambda: vezi, create=True):
            c.pocisti(["pip", "uv"], self.dom, procesi=lambda: set())
        self.assertEqual([p for p in tuja if not os.path.exists(p)], [])
        with mock.patch.object(c, "_priklopi", lambda: None, create=True):      # seznama ni: ne brisemo
            c.pocisti(["pip"], self.dom, procesi=lambda: set())
        self.assertTrue(os.path.exists(tuja[0]))

    def test_priklopljena_mapa_skupine_ali_njen_stars_ostane(self):
        # mount --bind ~/Dokumenti ~/.cache/pip (ali ~/.cache): otroci niso priklopne tocke, vsebina je pa tuja
        tuja = self.pisi(".cache/pip/http/a", mb=1)
        self.staraj(tuja)
        for vez in (".cache/pip", ".cache"):
            with mock.patch.object(c, "_priklopi", lambda: {os.path.join(os.path.realpath(self.dom), vez)}):
                c.pocisti(["pip"], self.dom, procesi=lambda: set())
            self.assertTrue(os.path.exists(tuja), vez)

    def test_priklopljeno_povemo(self):
        for rel in (".cache/pip/x/a", ".cache/thumbnails/a", ".cache/uv/archive-v0/paket/a"):
            self.pisi(rel)
        pot = lambda *rel: {"/"} | {os.path.join(self.dom, r) for r in rel}  # noqa: E731
        pip, slicice, uv = ({"id": i, "ime": c.IMENA.get(i, "")} for i in ("pip", "slicice", "uv"))
        for priklopi, pricakovano in ((pot(), []), (pot(".cache/pip"), [pip]), (pot(".cache/pip/x"), [pip]),
                                      (pot(".cache/thumbnails"), [slicice]), (pot(".cache/uv/archive-v0"), [uv]),
                                      (pot(".cache"), [{"id": "", "ime": "~/.cache"}])):
            with mock.patch.object(c, "_priklopi", lambda: priklopi):
                p = c.pregled(self.dom, procesi=lambda: set())
            self.assertEqual((p["priklopljeno"], p["zaprto"]), (pricakovano, []), priklopi)

    def test_priklopi_iz_mountinfo(self):
        p = self.pisi("mi", "36 35 98:0 /mnt1 /home/u/.cache/a\\040b rw - ext3 /dev/root rw\n".encode())
        self.assertEqual(c._priklopi(p), {"/home/u/.cache/a b"})
        # jedro ne pobegne \r in \x0b: ime izvorne mape ne sme zamakniti polj
        p = self.pisi("mi2", b"36 35 98:0 /a\rb\x0bc /home/u/.cache/dst\r rw - ext3 /dev/root rw\n")
        self.assertEqual(c._priklopi(p), {"/home/u/.cache/dst\r"})
        self.assertIsNone(c._priklopi(os.path.join(self.dom, "ni")))
        self.assertIsNone(c._priklopi(self.pisi("mi3", b"36 35 98:0\n")))       # okrnjena vrstica: ne vemo

    def test_program_zagnan_med_pregledom(self):
        chrome = self.pisi(".cache/google-chrome/a", mb=2)
        self.staraj(chrome)
        stanja = iter([set(), {"chrome"}])
        r = c.pocisti(["chrome"], self.dom, procesi=lambda: next(stanja, {"chrome"}))
        self.assertTrue(os.path.exists(chrome))
        self.assertEqual(r["preskoceno"], ["chrome"])

    def _pocisti_vmes(self, oznaka, vmes):
        """Ciscenje, pri katerem se `vmes` zgodi po pregledu in pred prvim izbrisom (druga preverba programov)."""
        klici = []

        def procesi():
            klici.append(1)
            if len(klici) == 2:
                vmes()
            return set()
        return c.pocisti([oznaka], self.dom, procesi=procesi)

    def test_mapa_zamenjana_s_povezavo_med_brisanjem(self):
        pip, dokument = self.pisi(".cache/pip/x/a", mb=1), self.pisi("Documents/a", mb=1)
        self.staraj(pip, dokument)

        def vmes():
            shutil.rmtree(os.path.dirname(pip))
            os.symlink(os.path.dirname(dokument), os.path.dirname(pip))
        self._pocisti_vmes("pip", vmes)
        self.assertTrue(os.path.exists(dokument))

    def test_mapa_skupine_zamenjana_s_povezavo_med_brisanjem(self):
        pip, dokument = self.pisi(".cache/pip/a", mb=1), self.pisi("Documents/a", mb=1)
        self.staraj(pip, dokument)

        def vmes():
            shutil.rmtree(os.path.dirname(pip))
            os.symlink(os.path.dirname(dokument), os.path.dirname(pip))
        r = self._pocisti_vmes("pip", vmes)
        self.assertTrue(os.path.exists(dokument))
        self.assertEqual((r["ok"], r["sproscenih"]), (False, 0))

    def test_priklop_po_pregledu_ostane(self):
        # Priklop cez mapo po pregledu pokaze druge datoteke z istimi imeni (druga stevilka vozlisca).
        pip, tuja = self.pisi(".cache/pip/x/a", mb=1), self.pisi("tuje/a", mb=1)
        self.staraj(pip, tuja)

        def vmes():
            os.rename(os.path.dirname(pip), os.path.join(self.dom, "umaknjeno"))
            os.rename(os.path.dirname(tuja), os.path.dirname(pip))
        r = self._pocisti_vmes("pip", vmes)
        self.assertTrue(os.path.exists(pip))
        self.assertEqual(r["sproscenih"], 0)

    def test_priklop_med_pregledom_ostane(self):
        tuja, nasa = self.pisi(".cache/pip/x/a", mb=1), self.pisi(".cache/pip/y/b", mb=1)
        paket = [self.pisi(".cache/uv/archive-v0/paket/a", mb=1), self.pisi(".cache/uv/archive-v0/paket/vez/b", mb=1)]
        self.staraj(tuja, nasa, *paket)
        prava, priklopi = c._vnosi, {"/"}

        def pregledano(*a, **k):
            izid = prava(*a, **k)
            priklopi.update(os.path.dirname(p) for p in (tuja, paket[1]))
            return izid
        with mock.patch.object(c, "_vnosi", pregledano), mock.patch.object(c, "_priklopi", lambda: set(priklopi)):
            c.pocisti(["pip"], self.dom, procesi=lambda: set())
            priklopi.clear()
            priklopi.add("/")
            c.pocisti(["uv"], self.dom, procesi=lambda: set())
        self.assertTrue(os.path.exists(tuja))
        self.assertFalse(os.path.exists(nasa))
        self.assertEqual([p for p in paket if not os.path.exists(p)], [], "paket z novim priklopom ostane cel")

    def test_seznam_priklopov_enkrat_neberljiv_ali_prazen(self):
        for prvi in (None, set()):
            pip = self.pisi(".cache/pip/a", mb=1)
            self.staraj(pip)
            stanja = iter([prvi])
            with mock.patch.object(c, "_priklopi", lambda: next(stanja, {"/"})):
                c.pocisti(["pip"], self.dom, procesi=lambda: set())
            self.assertTrue(os.path.exists(pip), prvi)
        stanja = iter([{"/"}])          # prvo branje uspe, tisto po pregledu ne vec
        with mock.patch.object(c, "_priklopi", lambda: next(stanja, None)):
            c.pocisti(["pip"], self.dom, procesi=lambda: set())
        self.assertTrue(os.path.exists(pip))

    def test_uporabljeno_po_pregledu_ostane(self):
        pip = self.pisi(".cache/pip/a", mb=1)
        paket = [self.pisi(".cache/uv/archive-v0/paket/a", mb=1), self.pisi(".cache/uv/archive-v0/paket/b", mb=1)]
        self.staraj(pip, *paket)
        self._pocisti_vmes("pip", lambda: os.utime(pip, (time.time(), os.stat(pip).st_mtime)))
        self.assertTrue(os.path.exists(pip))
        for v_rabi in paket:
            self.staraj(*paket)
            self._pocisti_vmes("uv", lambda p=v_rabi: os.utime(p, (time.time(), os.stat(p).st_mtime)))
            self.assertEqual([p for p in paket if not os.path.exists(p)], [], "paket ostane cel")

    def test_paket_med_brisanjem_ni_viden_napol(self):
        paket = [self.pisi(".cache/uv/archive-v0/paket/" + ime, mb=1) for ime in ("a", "x/b")]
        self.staraj(*paket)
        mapa, pravi, vidna = os.path.join(self.dom, ".cache/uv/archive-v0/paket"), os.unlink, []

        def unlink(*a, **k):
            vidna.append(os.path.exists(mapa))
            return pravi(*a, **k)
        with mock.patch.object(c.os, "unlink", unlink):
            r = c.pocisti(["uv"], self.dom, procesi=lambda: set())
        self.assertGreaterEqual(r["sproscenih"], 2 * 1024 * 1024)
        self.assertEqual(vidna, [False, False])
        self.assertEqual(os.listdir(os.path.join(self.dom, ".cache/uv")), [], "za seboj ne pusti nicesar")

    @unittest.skipIf(getattr(os, "geteuid", lambda: 0)() == 0, "root bere in pise povsod")
    def test_paket_z_nedostopno_podmapo_ostane_cel(self):
        for pravice in (0o000, 0o555):
            paket = [self.pisi(".cache/uv/archive-v0/paket/" + ime, mb=1) for ime in ("a", "x/b")]
            self.staraj(*paket)
            podmapa = os.path.dirname(paket[1])
            os.chmod(podmapa, pravice)
            try:
                c.pocisti(["uv"], self.dom, procesi=lambda: set())
            finally:
                if os.path.isdir(podmapa):
                    os.chmod(podmapa, 0o755)
            self.assertEqual([p for p in paket if not os.path.exists(p)], [], oct(pravice))

    def test_mapa_skrbnika_ni_v_obljubi_in_jo_povemo(self):
        # Program, zagnan s sudo, pusti v predpomnilniku mapo, iz katere uporabnik ne more brisati.
        for oznaka, moje, tuje in (("uv", ".cache/uv/archive-v0/moj/a", ".cache/uv/archive-v0/sudo/x/a"),
                                   ("pip", ".cache/pip/moj/a", ".cache/pip/sudo/a")):
            moja, tuja = self.pisi(moje, mb=2), self.pisi(tuje, mb=2)
            self.staraj(moja, tuja)
            pravi = os.access
            with mock.patch.object(c.os, "access", lambda p, n: p != os.path.dirname(tuja) and pravi(p, n)):
                p = c.pregled(self.dom, procesi=lambda: set())
                r = c.pocisti([oznaka], self.dom, procesi=lambda: set())
            self.assertEqual([(s["id"], s["velikost"] // 2**20) for s in p["skupine"]], [(oznaka, 2)])
            self.assertEqual(p["zaprto"], [{"id": oznaka, "ime": oznaka}])
            self.assertEqual((os.path.exists(moja), os.path.exists(tuja), r["ostalo"]), (False, True, True))
            shutil.rmtree(os.path.join(self.dom, ".cache"))

    def test_paketa_ki_ga_ne_moremo_preimenovati_ne_obljubimo(self):
        # Paket najprej preimenujemo: za to rabimo pravico v mapi NAD njim, ne le v njem.
        for oznaka, nad in (("uv", ".cache/uv/archive-v0"), ("gradle", ".gradle/caches/modules-2")):
            self.staraj(self.pisi(nad + "/paket/x/a", mb=2))
            pravi, zaprta = os.access, os.path.join(self.dom, nad)
            with mock.patch.object(c.os, "access", lambda p, n: p != zaprta and pravi(p, n)):
                p = c.pregled(self.dom, procesi=lambda: set())
            self.assertEqual((p["skupine"], [z["id"] for z in p["zaprto"]]), ([], [oznaka]))
            self.assertEqual(len(c.pregled(self.dom, procesi=lambda: set())["skupine"]), 1)
            shutil.rmtree(zaprta)

    def test_datoteka_v_korenu_paketnega_predpomnilnika_ni_zaprta(self):
        # uv in gradle imata v korenu CACHEDIR.TAG in .lock: niso v paketu, brisljivi so kot vsaka druga datoteka.
        for oznaka, rel in (("uv", ".cache/uv/CACHEDIR.TAG"), ("uv", ".cache/uv/archive-v0/znak"), ("gradle", ".gradle/caches/CACHEDIR.TAG")):
            pot = self.pisi(rel, mb=2)
            self.staraj(pot)
            p = c.pregled(self.dom, procesi=lambda: set())
            self.assertEqual(([s["id"] for s in p["skupine"]], p["zaprto"]), ([oznaka], []), rel)
            self.assertFalse(c.pocisti([oznaka], self.dom, procesi=lambda: set())["ostalo"])
            self.assertFalse(os.path.exists(pot))

    def test_neberljivo_mapo_povemo(self):
        for oznaka, rel in (("uv", ".cache/uv/archive-v0/sudo/x"), ("uv", ".cache/uv/archive-v0"), ("pip", ".cache/pip/a/sudo")):
            tuja = os.path.dirname(self.pisi(rel + "/a", mb=2))
            pravi, prava_pot, seznam = os.access, os.scandir, os.listdir

            def brez(funkcija):
                def f(pot="."):
                    if pot == tuja:
                        raise PermissionError(13, "EACCES", pot)
                    return funkcija(pot)
                return f
            self.assertEqual(c.pregled(self.dom, procesi=lambda: set())["zaprto"], [], "sicer ni zaprto")
            with mock.patch.object(c.os, "access", lambda p, n: p != tuja and pravi(p, n)), \
                    mock.patch.object(c.os, "scandir", brez(prava_pot)), mock.patch.object(c.os, "listdir", brez(seznam)):
                p = c.pregled(self.dom, procesi=lambda: set())
            self.assertEqual([z["id"] for z in p["zaprto"]], [oznaka], rel)
            shutil.rmtree(os.path.join(self.dom, ".cache"))

    @unittest.skipIf(getattr(os, "geteuid", lambda: 0)() == 0, "root bere povsod")
    def test_mapo_brez_vstopa_povemo(self):
        self.pisi(".cache/uv/archive-v0/paket/a", mb=2)
        for rel in (".cache/uv/archive-v0/paket", ".cache/uv/archive-v0", ".cache/uv"):
            for pravice in (0o000, 0o600):
                m = os.path.join(self.dom, rel)
                os.chmod(m, pravice)
                try:
                    p = c.pregled(self.dom, procesi=lambda: set())
                finally:
                    os.chmod(m, 0o755)
                self.assertEqual([z["id"] for z in p["zaprto"]], ["uv"], (rel, oct(pravice)))

    def test_mape_ki_je_ne_moremo_preveriti_ne_beremo(self):
        # Ce ne vemo, na katerem disku je mapa, vanjo ne gremo (lahko je priklop).
        paket = self.pisi(".cache/uv/archive-v0/paket/a", mb=2)
        self.staraj(paket)
        mapa, pravi = os.path.dirname(paket), os.stat

        def brez(pot, *a, **k):
            if pot == mapa and k.get("follow_symlinks") is False:
                raise OSError(5, "EIO", pot)
            return pravi(pot, *a, **k)
        with mock.patch.object(c.os, "stat", brez):
            self.assertEqual(c.pregled(self.dom, procesi=lambda: set())["skupine"], [])

    @unittest.skipIf(getattr(os, "geteuid", lambda: 0)() == 0, "root bere povsod")
    def test_zaprto_celo_mapo_povemo_enkrat(self):
        self.pisi(".cache/pip/a")
        self.pisi(".npm/_cacache/a")
        for mapa in (".cache", ".npm"):
            os.chmod(os.path.join(self.dom, mapa), 0o000)
        try:
            p = c.pregled(self.dom, procesi=lambda: set())
        finally:
            for mapa in (".cache", ".npm"):
                os.chmod(os.path.join(self.dom, mapa), 0o755)
        self.assertEqual(p["zaprto"], [{"id": "", "ime": "~/.cache"}, {"id": "", "ime": "~/.npm"}])

    def test_po_roku_ne_preverja_neprebranih_map(self):
        for i in range(300):
            self.pisi(".cache/pip/%d/a" % i)
        korakov, klici, prava = iter([False] * 1), [], c._zaprta        # prebran je samo koren
        with mock.patch.object(c, "_zaprta", lambda p: (klici.append(p), prava(p))[1]):
            c._meri("pip", os.path.join(self.dom, ".cache/pip"), time.time(), c._priklopi(), lambda: next(korakov, True))
        self.assertLessEqual(len(klici), 1)

    def test_ostanek_je_izmerjen(self):
        a, b = self.pisi(".cache/pip/a", mb=2), self.pisi(".cache/pip/b", mb=1)
        self.staraj(a, b)
        st = {os.path.basename(p): c._bajtov(os.lstat(p)) for p in (a, b)}
        r = c.pocisti(["pip"], self.dom, procesi=lambda: {"pip"})
        self.assertEqual((r["sproscenih"], r["ostaloBajtov"]), (0, st["a"] + st["b"]))
        pravi = c._izbrisi_datoteko
        with mock.patch.object(c, "_izbrisi_datoteko", lambda k, deli, *x: 0 if deli == ["a"] else pravi(k, deli, *x)):
            r = c.pocisti(["pip"], self.dom, procesi=lambda: set())
        self.assertEqual((r["sproscenih"], r["ostalo"], r["ostaloBajtov"]), (st["b"], True, st["a"]))
        r = c.pocisti(["pip"], self.dom, procesi=lambda: set())
        self.assertEqual((r["ostalo"], r["ostaloBajtov"]), (False, 0))

    def test_neizbrisana_prazna_datoteka_je_ostanek(self):
        self.staraj(self.pisi(".cache/pip/prazna", b""))
        with mock.patch.object(c, "_izbrisi_datoteko", return_value=0):
            self.assertTrue(c.pocisti(["pip"], self.dom, procesi=lambda: set())["ostalo"])
        self.assertFalse(c.pocisti(["pip"], self.dom, procesi=lambda: set())["ostalo"])

    def test_ostanek_prekinjenega_brisanja_pobere_naslednje(self):
        for rel in (".cache/uv/archive-v0/", ".cache/uv/"):
            kos = self.pisi(rel + c.UMIK + "0011/x/a", mb=1)
            self.staraj(kos)
            c.pocisti(["uv"], self.dom, procesi=lambda: set())
            self.assertFalse(os.path.exists(kos), rel)

    def test_priklop_ni_zaprta_mapa(self):
        # Priklopne tocke se niti ne dotaknemo: mrtev omrezni disk bi obvisel.
        for rel in (".cache/pip/vez", ".cache/uv/archive-v0/paket/vez"):
            self.pisi(rel + "/a", mb=2)
            vez, klici = os.path.join(self.dom, rel), []

            def belezi(pravi):
                return lambda pot=".", *a, **k: (klici.append(pot), pravi(pot, *a, **k))[1]
            with contextlib.ExitStack() as s:
                s.enter_context(mock.patch.object(c, "_priklopi", lambda: {"/", vez}))
                for modul, ime in ((c.os.path, "isdir"), (c.os, "scandir"), (c.os, "listdir"), (c.os, "stat"),
                                   (c.os, "lstat"), (c.os, "access")):
                    s.enter_context(mock.patch.object(modul, ime, belezi(getattr(modul, ime))))
                self.assertEqual(c.pregled(self.dom, procesi=lambda: set())["zaprto"], [])
            self.assertIn(os.path.dirname(vez), klici)
            self.assertEqual([p for p in klici if str(p).startswith(vez)], [])

    def test_izid_pove_ali_je_kaj_ostalo(self):
        a = self.pisi(".cache/pip/a", mb=2)
        self.staraj(a)
        with mock.patch.object(c, "_izbrisi_enoto", return_value=0):       # medtem spremenjeno
            self.assertTrue(c.pocisti(["pip"], self.dom, procesi=lambda: set())["ostalo"])
        self.assertTrue(c.pocisti(["pip"], self.dom, procesi=lambda: {"pip"})["ostalo"])
        self.assertTrue(os.path.exists(a), "ob tekocem programu ne brisemo")
        self.assertFalse(c.pocisti(["pip"], self.dom, procesi=lambda: set())["ostalo"])
        self.assertFalse(os.path.exists(a))

    def test_napol_prebranega_paketa_ne_obljubimo(self):
        # Rok pregleda potece sredi paketa: v neprebranem delu je lahko danasnja datoteka.
        self.staraj(self.pisi(".cache/uv/archive-v0/paket/a", mb=2))
        self.pisi(".cache/uv/archive-v0/paket/x/danes")
        korakov = iter([False] * 3)        # archive-v0, paket, koren paketa; nato rok
        izid = c._meri("uv", os.path.join(self.dom, ".cache/uv"), time.time(), c._priklopi(), lambda: next(korakov, True))
        self.assertEqual(izid[:2], ([], 0))
        self.assertGreater(izid[2], 0, "korenska datoteka paketa je bila prebrana")

    def test_prikazane_ure_so_dejanska_meja(self):
        ur = c.pregled(self.dom, procesi=lambda: set())["ur"]
        mlajsa, starejsa = self.pisi(".cache/pip/a"), self.pisi(".cache/pip/b")
        self.staraj(mlajsa, ur=ur - 0.1)
        self.staraj(starejsa, ur=ur + 0.1)
        c.pocisti(["pip"], self.dom, procesi=lambda: set())
        self.assertEqual((os.path.exists(mlajsa), os.path.exists(starejsa)), (True, False))

    def test_paket_z_obstojecim_priklopom_ostane_cel(self):
        paket = [self.pisi(".cache/uv/archive-v0/paket/" + ime, mb=1) for ime in ("a", "vez/b")]
        self.staraj(*paket)
        self.assertEqual(len(c.pregled(self.dom, procesi=lambda: set())["skupine"]), 1)
        with mock.patch.object(c, "_priklopi", lambda: {"/", os.path.dirname(paket[1])}):
            self.assertEqual(c.pregled(self.dom, procesi=lambda: set())["skupine"], [], "ne obljubimo, cesar ne bomo brisali")
            c.pocisti(["uv"], self.dom, procesi=lambda: set())
        self.assertEqual([p for p in paket if not os.path.exists(p)], [])

    def test_po_zacetku_brisanja_paket_ne_dobi_imena_nazaj(self):
        # Prazna podmapa ali datoteka, ki se je ne da izbrisati, ne sme pustiti lupine z imenom pravega paketa.
        nad, pravi = os.path.join(self.dom, ".cache/uv/archive-v0"), os.unlink
        paket = [self.pisi(".cache/uv/archive-v0/paket/" + ime, mb=1) for ime in ("a", "b")]
        os.makedirs(os.path.join(nad, "paket/prazna/globlje"))
        self.staraj(*paket)
        c.pocisti(["uv"], self.dom, procesi=lambda: set())
        self.assertFalse(os.path.exists(nad) and os.listdir(nad))
        paket = [self.pisi(".cache/uv/archive-v0/paket/" + ime, mb=1) for ime in ("a", "b")]
        self.staraj(*paket)

        def unlink(ime, *a, **k):
            if ime == "b":
                raise PermissionError
            return pravi(ime, *a, **k)
        with mock.patch.object(c.os, "unlink", unlink):
            c.pocisti(["uv"], self.dom, procesi=lambda: set())
        self.assertEqual([ime.startswith(c.UMIK) for ime in os.listdir(nad)], [True])
        c.pocisti(["uv"], self.dom, procesi=lambda: set())      # ostanek pobere naslednje ciscenje
        self.assertFalse(os.path.exists(nad) and os.listdir(nad))

    def test_umaknjen_paket_se_izbrise_cel(self):
        # Po umiku ga nihce vec ne najde: branje prek trde povezave ne sme pustiti polovice. Ime je lahko najdaljse mozno.
        paket = [self.pisi(".cache/uv/archive-v0/%s/%s" % ("p" * 250, ime), mb=1) for ime in "abc"]
        povezave = [os.path.join(self.dom, ime) for ime in "abc"]
        [os.link(p, k) for p, k in zip(paket, povezave)]
        self.staraj(*paket)
        pravi = os.unlink

        def unlink(*a, **k):
            pravi(*a, **k)
            [os.utime(p) for p in povezave]
        with mock.patch.object(c.os, "unlink", unlink):
            c.pocisti(["uv"], self.dom, procesi=lambda: set())
        self.assertEqual(os.listdir(os.path.join(self.dom, ".cache/uv")), [])
        self.assertTrue(all(map(os.path.exists, povezave)))

    def test_priklop_na_prazno_podmapo_po_pregledu(self):
        # Priklop gre s paketom pod novo ime; prazne mape v priklopljeni mapi niso nase.
        nad = os.path.join(self.dom, ".cache/uv/archive-v0")
        paket = self.pisi(".cache/uv/archive-v0/paket/a", mb=1)
        tuja = os.path.join(nad, "paket/vez/prazna")
        os.makedirs(tuja)
        self.staraj(paket)
        for novi in (True, False):
            def priklopi(umaknjen=novi):
                umik = [i for i in os.listdir(nad) if i.startswith(c.UMIK)]
                if not umik:
                    return {"/"}
                return {"/", os.path.join(nad, umik[0], "vez")} if umaknjen else None
            with mock.patch.object(c, "_priklopi", priklopi):
                c.pocisti(["uv"], self.dom, procesi=lambda: set())
            self.assertTrue(os.path.exists(tuja) and os.path.exists(paket), novi)

    def test_luknja_velja_samo_za_svoj_paket(self):
        vez, cel = self.pisi(".cache/uv/archive-v0/0/vez/a", mb=1), self.pisi(".cache/uv/archive-v0/1/a", mb=1)
        self.staraj(vez, cel)
        pravi = os.listdir
        with mock.patch.object(c, "_priklopi", lambda: {"/", os.path.dirname(vez)}), \
                mock.patch.object(c.os, "listdir", lambda p: sorted(pravi(p))):
            c.pocisti(["uv"], self.dom, procesi=lambda: set())
        self.assertEqual((os.path.exists(vez), os.path.exists(cel)), (True, False))

    def test_paket_z_luknjo_po_pregledu_ostane_cel(self):
        paket = [self.pisi(".cache/uv/archive-v0/paket/a", mb=1)]
        self.staraj(*paket)
        prava = c._vnosi

        def z_luknjo(pot, naprava, priklopi, ustavi=c._nikoli, luknje=None):
            if luknje is not None and c.UMIK in pot:
                luknje.append(pot)
            return prava(pot, naprava, priklopi, ustavi, luknje)
        with mock.patch.object(c, "_vnosi", z_luknjo):
            c.pocisti(["uv"], self.dom, procesi=lambda: set())
        self.assertTrue(os.path.exists(paket[0]))

    def test_paket_z_novo_datoteko_ostane_cel(self):
        paket = [self.pisi(".cache/uv/archive-v0/paket/" + ime, mb=1) for ime in ("a", "b")]
        self.staraj(*paket)
        self._pocisti_vmes("uv", lambda: paket.append(self.pisi(".cache/uv/archive-v0/paket/nova")))
        self.assertEqual([p for p in paket if not os.path.exists(p)], [])
        self.assertEqual(os.listdir(os.path.join(self.dom, ".cache/uv/archive-v0")), ["paket"])

    def test_program_zagnan_med_brisanjem(self):
        poti = [self.pisi(".cache/google-chrome/%d" % i, mb=1) for i in range(4)]
        self.staraj(*poti)
        with mock.patch.object(c, "PREVERI_PROGRAM_S", 0, create=True):
            r = c.pocisti(["chrome"], self.dom, procesi=lambda: set() if all(map(os.path.exists, poti)) else {"chrome"})
        self.assertEqual(sum(map(os.path.exists, poti)), 3)
        self.assertEqual(r["preskoceno"], ["chrome"])
        self.assertGreaterEqual(r["sproscenih"], 1024 * 1024)

    def test_pregled_ima_rok(self):
        self.staraj(self.pisi(".cache/pip/a", mb=2))
        self.pisi("Trash/files/b", mb=2)
        with mock.patch.object(o, "_mapa_smeti", lambda: os.path.join(self.dom, "Trash")):
            p = c.pregled(self.dom, procesi=lambda: set())
            self.assertEqual((p["popolno"], len(p["skupine"])), (True, 1))
            self.assertGreaterEqual(p["smeti"], 2 * 1024 * 1024)
            p = c.pregled(self.dom, procesi=lambda: set(), rok=-1)
        self.assertEqual((p["popolno"], p["skupine"], p["smeti"]), (False, [], 0))

    def test_smeti_brez_priklopov(self):
        self.pisi("Trash/files/a", mb=1)
        vez = self.pisi("Trash/files/vez/b", mb=4)
        with mock.patch.object(o, "_mapa_smeti", lambda: os.path.join(self.dom, "Trash")), \
                mock.patch.object(c, "_priklopi", lambda: {"/", os.path.dirname(vez)}):
            smeti = c.pregled(self.dom, procesi=lambda: set())["smeti"]
        self.assertTrue(1024 * 1024 <= smeti < 2 * 1024 * 1024, smeti)
        with mock.patch.object(o, "_mapa_smeti", lambda: os.path.join(self.dom, "Trash")), \
                mock.patch.object(c, "_priklopi", lambda: None):        # priklopov ne poznamo: ne ugibamo
            p = c.pregled(self.dom, procesi=lambda: set())
        self.assertEqual((p["smeti"], p["popolno"]), (0, False))

    def test_uv_cel_vnos(self):
        a = self.pisi(".cache/uv/archive-v0/paket/a", mb=1)
        b = self.pisi(".cache/uv/archive-v0/paket/b", mb=1)
        stari = self.pisi(".cache/uv/archive-v0/drug/c", mb=1)
        self.staraj(a, stari)
        c.pocisti(["uv"], self.dom, procesi=lambda: set())
        self.assertTrue(os.path.exists(a) and os.path.exists(b), "en del paketa je v rabi")
        self.assertFalse(os.path.exists(stari))

    def test_tekoci_procesi(self):
        proc = os.path.join(self.dom, "proc")
        self.pisi("proc/12/comm", b"node\n")
        self.pisi("proc/12/cmdline", b"node\0/usr/lib/node_modules/npm/bin/npm-cli.js\0install\0")
        self.assertIn("npm-cli.js", c.tekoci_procesi(proc))
        self.assertIsNone(c.tekoci_procesi(os.path.join(self.dom, "ni")))
        # npm prepise ime procesa; Firefox ESR (Debian, LMDE) ima drugo ime.
        self.pisi("proc/13/comm", b"npm install lef\n")
        self.pisi("proc/13/cmdline", b"npm install left-pad\0")
        self.assertTrue(c._tece("npm", c.tekoci_procesi(proc)))
        self.assertTrue(c._tece("firefox", {"firefox-esr"}))
        self.pisi("proc/14/comm", b"java\n")        # ./gradlew brez daemona
        self.pisi("proc/14/cmdline", b"java\0-classpath\0w.jar\0org.gradle.wrapper.GradleWrapperMain\0build\0")
        self.assertTrue(c._tece("gradle", c.tekoci_procesi(proc)))

    def test_pregled_stari_prenosi(self):
        star = self.pisi("Downloads/star.zip", mb=1)
        self.pisi("Downloads/nov.zip", mb=1)
        os.utime(star, (time.time() - 100 * 86400,) * 2)
        p = c.pregled(self.dom, procesi=lambda: set())
        self.assertEqual((p["prenosi"]["stevilo"], p["prenosi"]["velikost"]), (1, 1024 * 1024))
        self.assertTrue(os.path.exists(star))


class Podvojene(Osnova):
    def setUp(self):
        super().setUp()
        self.a = self.pisi("Documents/a.bin", b"abcd", mb=2)
        self.b = self.pisi("Downloads/b.bin", b"abcd", mb=2)
        self.drug = self.pisi("Downloads/drug.bin", b"abce", mb=2)
        self.pisi("Documents/koda/.git/HEAD")
        self.pisi("Documents/koda/kopija.bin", b"abcd", mb=2)
        os.link(self.a, os.path.join(self.dom, "Documents/trda.bin"))
        self.smeti = mock.patch.object(o, "v_smeti", side_effect=lambda p: (os.remove(p), {"ok": True, "id": "1"})[1])
        self.smeti.start()
        self.addCleanup(self.smeti.stop)

    def poti(self):
        r = c.podvojene(self.dom)
        self.assertTrue(r["popolno"])
        self.assertEqual(len(r["skupine"]), 1)
        return r["skupine"][0]["poti"]

    def test_najde_samo_enake_izven_projektov(self):
        poti = self.poti()
        self.assertEqual(len(poti), 2)
        self.assertIn(self.b, poti)
        self.assertNotIn(self.drug, poti)

    def test_en_izvod_ostane(self):
        poti = self.poti()
        r = c.podvojene_v_smeti(poti)
        self.assertEqual(r["narejeno"], [])
        self.assertTrue(all(os.path.exists(p) for p in poti))
        r = c.podvojene_v_smeti([self.b])
        self.assertEqual(r["narejeno"], [self.b])

    def test_datoteka_spremenjena_med_preverbo_ostane(self):
        """Drug program dopise, ko je vsebina ze prebrana: take datoteke ne sme v Smeti."""
        poti, prava = self.poti(), c._zgoscena

        def dopise(pot, *a):
            r = prava(pot, *a)
            if pot == self.b:
                with open(pot, "ab") as f:
                    f.write(b"novo")
            return r
        with mock.patch.object(c, "_zgoscena", dopise):
            r = c.podvojene_v_smeti([self.b])
        self.assertEqual((r["narejeno"], os.path.exists(self.b)), ([], True))
        self.assertIn(self.b, poti)

    def test_socasna_klica_pustita_en_izvod(self):
        poti = self.poti()
        zid, prava = threading.Barrier(2), c._zgoscena

        def pocasna(*a):
            r = prava(*a)
            try:
                zid.wait(1)         # brez zaklepa oba klica preverita izvod, preden kateri brise
            except threading.BrokenBarrierError:
                pass
            return r
        napake = []

        def klic(p):
            try:
                c.podvojene_v_smeti([p])
            except Exception as e:  # noqa: BLE001
                napake.append(e)
        with mock.patch.object(c, "_zgoscena", pocasna):
            niti = [threading.Thread(target=klic, args=(p,)) for p in poti]
            [n.start() for n in niti]
            [n.join() for n in niti]
        self.assertEqual(napake, [])
        self.assertEqual(sum(os.path.exists(p) for p in poti), 1)

    def test_primerjava_pred_smetmi_se_da_preklicati_in_ima_rok(self):
        poti = self.poti()
        prava = c._zgoscena

        def preklicana(*a):
            c.preklici()
            return prava(*a)
        with mock.patch.object(c, "_zgoscena", preklicana):
            r = c.podvojene_v_smeti([self.b])
        self.assertEqual((r["narejeno"], r["preskoceno"]), ([], [self.b]))
        r = c.podvojene_v_smeti([self.b], rok=-1)
        self.assertEqual((r["ok"], r["narejeno"], r["preskoceno"]), (False, [], [self.b]))
        zacetek = time.monotonic()
        with c._zaklep:         # druga primerjava tece: cakamo najvec do roka
            r = c.podvojene_v_smeti([self.b], rok=0.05)
        self.assertLess(time.monotonic() - zacetek, 3)
        self.assertEqual((r["ok"], r["narejeno"], r["preskoceno"]), (False, [], [self.b]))
        self.assertTrue(all(map(os.path.exists, poti)))
        self.assertEqual(c.podvojene_v_smeti([self.b])["narejeno"], [self.b])

    def test_preklic_sredi_branja_datoteke(self):
        self.pisi("velika", mb=3)
        for meja, izid in ((2, ""), (9, None)):       # prekinjeno med branjem / prebrano do konca
            klici = []
            z = c._zgoscena(os.path.join(self.dom, "velika"), lambda: (klici.append(1), len(klici) > meja)[1])
            self.assertEqual(len(klici), 3 if izid == "" else 4)
            self.assertEqual(z, "" if izid == "" else c.hashlib.sha256(b"x" * 3 * 1024 * 1024).hexdigest())

    def test_izvod_izgine_med_primerjavo(self):
        ostane = next(p for p in self.poti() if p != self.b)
        prava = c._zgoscena

        def med_branjem(pot, *a):
            izid = prava(pot, *a)
            if pot == self.b:
                with open(ostane, "r+b") as d:      # drug program medtem spremeni edini preostali izvod
                    d.write(b"X")
            return izid
        with mock.patch.object(c, "_zgoscena", med_branjem):
            r = c.podvojene_v_smeti([self.b])
        self.assertEqual((r["narejeno"], r["preskoceno"]), ([], [self.b]))
        self.assertTrue(os.path.exists(self.b))

    def test_izvod_ki_je_ista_datoteka(self):
        poti = self.poti()
        ostane = next(p for p in poti if p != self.b)
        shutil.rmtree(os.path.dirname(self.b))
        os.symlink(os.path.dirname(ostane), os.path.dirname(self.b))       # mapa zamenjana po iskanju
        druga = os.path.join(os.path.dirname(self.b), os.path.basename(ostane))
        c._zadnje[0]["poti"] = [ostane, druga]
        self.assertEqual(c.podvojene_v_smeti([druga])["narejeno"], [])
        self.assertTrue(os.path.exists(ostane))

    def test_izginula_datoteka_ne_ustavi_ostalih(self):
        a2, b2 = self.pisi("Documents/x.bin", b"y" * c.NAJMANJ_PODVOJENA), self.pisi("Downloads/x.bin", b"y" * c.NAJMANJ_PODVOJENA)
        self.assertEqual(len(c.podvojene(self.dom)["skupine"]), 2)
        os.remove(self.b)
        with mock.patch.object(c.os_datoteke, "v_smeti", return_value={"ok": True, "idji": []}):
            r = c.podvojene_v_smeti([self.b, b2])
        self.assertEqual((r["narejeno"], r["preskoceno"]), ([b2], [self.b]))

    def test_izginotje_med_primerjavo_ne_sesuje(self):
        poti = self.poti()
        with mock.patch.object(c.os.path, "samefile", side_effect=FileNotFoundError):
            r = c.podvojene_v_smeti([self.b])
        self.assertEqual((r["narejeno"], r["preskoceno"]), ([], [self.b]))
        self.assertTrue(all(map(os.path.exists, poti)))

    def test_spremenjen_izvod_ali_neznana_pot(self):
        poti = self.poti()
        ostane = next(p for p in poti if p != self.b)
        with open(ostane, "ab") as d:
            d.write(b"spremenjeno")
        self.assertEqual(c.podvojene_v_smeti([self.b, self.drug])["narejeno"], [])
        self.assertTrue(os.path.exists(self.b))
        self.assertTrue(os.path.exists(self.drug))


if __name__ == "__main__":
    unittest.main()
