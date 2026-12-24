"""Ciscenje: samo znani predpomnilniki, programi ki tecejo ostanejo, od podvojenih vedno ostane en izvod."""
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
        with mock.patch.object(c, "_zgoscena", pocasna):
            niti = [threading.Thread(target=c.podvojene_v_smeti, args=([p],)) for p in poti]
            [n.start() for n in niti]
            [n.join() for n in niti]
        self.assertEqual(sum(os.path.exists(p) for p in poti), 1)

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
