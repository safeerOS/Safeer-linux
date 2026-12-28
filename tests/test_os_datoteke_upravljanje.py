"""Upravljanje datotek v Safeer OS (core/os_datoteke.py): kopiraj/premakni, Smeti z obnovitvijo, nosilci, lastnosti, slicice."""
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOREN)
from core import os_datoteke as D  # noqa: E402


class Osnova(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="safeer-dat-")
        self.staro = {k: os.environ.get(k) for k in ("XDG_DATA_HOME", "XDG_CACHE_HOME")}
        os.environ["XDG_DATA_HOME"] = os.path.join(self.tmp, "share")
        os.environ["XDG_CACHE_HOME"] = os.path.join(self.tmp, "cache")
        self.a, self.b = os.path.join(self.tmp, "a"), os.path.join(self.tmp, "b")
        os.makedirs(self.a)
        os.makedirs(self.b)

    def tearDown(self):
        for k, v in self.staro.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def pisi(self, pot, vsebina="x"):
        os.makedirs(os.path.dirname(pot), exist_ok=True)
        with open(pot, "w", encoding="utf-8") as f:
            f.write(vsebina)
        return pot


class TestPrilepi(Osnova):
    def test_kopija_ne_prepise_obstojecega(self):
        vir = self.pisi(os.path.join(self.a, "pismo.txt"), "novo")
        self.pisi(os.path.join(self.b, "pismo.txt"), "staro")
        r = D.prilepi([vir], self.b)
        self.assertTrue(r["ok"])
        self.assertEqual(r["narejeno"], [os.path.join(self.b, "pismo (2).txt")])
        with open(os.path.join(self.b, "pismo.txt")) as f:
            self.assertEqual(f.read(), "staro")
        self.assertTrue(os.path.exists(vir), "kopiranje izvirnika ne odstrani")

    def test_premik_mape_z_vsebino(self):
        self.pisi(os.path.join(self.a, "album", "01.txt"), "ena")
        r = D.prilepi([os.path.join(self.a, "album")], self.b, premakni=True)
        self.assertEqual(r["narejeno"], [os.path.join(self.b, "album")])
        self.assertFalse(os.path.exists(os.path.join(self.a, "album")))
        self.assertTrue(os.path.isfile(os.path.join(self.b, "album", "01.txt")))

    def test_mape_ne_kopira_vase(self):
        self.pisi(os.path.join(self.a, "x.txt"))
        pod = os.path.join(self.a, "pod")
        os.makedirs(pod)
        r = D.prilepi([self.a], pod)
        self.assertEqual(r["napake"], [{"pot": self.a, "napaka": "vase"}])
        self.assertEqual(os.listdir(pod), [])
        self.assertEqual(D.prilepi([self.a], self.a)["napake"][0]["napaka"], "vase")

    def test_premik_v_isto_mapo_ne_naredi_nic(self):
        vir = self.pisi(os.path.join(self.a, "x.txt"))
        r = D.prilepi([vir], self.a, premakni=True)
        self.assertTrue(r["ok"])
        self.assertEqual((r["narejeno"], r["napake"], os.listdir(self.a)), ([], [], ["x.txt"]))

    def test_domace_mape_in_korena_se_ne_dotakne(self):
        r = D.prilepi(["/", os.path.expanduser("~")], self.b, premakni=True)
        self.assertEqual([n["napaka"] for n in r["napake"]], ["ni_dovoljeno", "ni_dovoljeno"])
        self.assertEqual(os.listdir(self.b), [])

    def test_manjkajoc_vir_in_cilj(self):
        self.assertEqual(D.prilepi([os.path.join(self.a, "ni.txt")], self.b)["napake"][0]["napaka"], "ni_datoteke")
        self.assertEqual(D.prilepi([self.a], os.path.join(self.tmp, "ni-mape"))["napaka"], "ni_mape")
        self.assertEqual(D.prilepi([], self.b)["napaka"], "ni_datoteke")

    def test_simbolne_povezave_ne_sledi(self):
        cilj = self.pisi(os.path.join(self.a, "cilj.txt"), "tajno")
        os.symlink(cilj, os.path.join(self.a, "povezava"))
        r = D.prilepi([os.path.join(self.a, "povezava")], self.b)
        self.assertTrue(os.path.islink(r["narejeno"][0]))


class TestSmeti(Osnova):
    def test_v_smeti_seznam_obnovi(self):
        from core import link_urejanje
        pot = self.pisi(os.path.join(self.a, "racun.pdf"), "pdf")
        link_urejanje._v_smeti_rocno(pot)
        s = D.smeti()
        self.assertEqual(s["skupaj"], 1)
        e = s["elementi"][0]
        self.assertEqual((e["ime"], e["izvirna"], e["mapa"]), ("racun.pdf", pot, False))
        self.assertGreater(e["izbrisano"], time.time() - 120)
        # Medtem je na istem mestu nastala druga datoteka: obnovljena dobi novo ime, nic se ne prepise.
        self.pisi(pot, "druga")
        r = D.obnovi_iz_smeti(e["id"])
        self.assertTrue(r["ok"])
        self.assertEqual(r["pot"], os.path.join(self.a, "racun (2).pdf"))
        with open(pot) as f:
            self.assertEqual(f.read(), "druga")
        self.assertEqual(D.smeti()["skupaj"], 0)
        self.assertEqual(os.listdir(os.path.join(D._mapa_smeti(), "info")), [])

    def test_obnovi_ustvari_manjkajoco_mapo(self):
        from core import link_urejanje
        pot = self.pisi(os.path.join(self.a, "globoko", "zapis.txt"))
        link_urejanje._v_smeti_rocno(pot)
        shutil.rmtree(os.path.join(self.a, "globoko"))
        r = D.obnovi_iz_smeti(D.smeti()["elementi"][0]["id"])
        self.assertEqual(r, {"ok": True, "pot": pot})

    def test_id_ne_sme_iz_smeti(self):
        self.pisi(os.path.join(self.tmp, "zunaj.txt"))
        for id_ in ("../zunaj.txt", "../../zunaj.txt", "/etc/passwd", "", ".."):
            self.assertEqual(D.obnovi_iz_smeti(id_)["ok"], False, id_)

    def test_izprazni(self):
        from core import link_urejanje
        link_urejanje._v_smeti_rocno(self.pisi(os.path.join(self.a, "1.txt")))
        self.pisi(os.path.join(self.a, "mapa", "2.txt"))
        link_urejanje._v_smeti_rocno(os.path.join(self.a, "mapa"))
        self.assertEqual(D.izprazni_smeti(), {"ok": True, "izbrisano": 2, "ostalo": 0, "ostaloBajtov": 0})
        self.assertEqual(D.smeti()["skupaj"], 0)

    def v_smeteh(self, *poti):
        for p in poti:
            self.pisi(os.path.join(D._mapa_smeti(), "files", p), "x" * 5000)

    def test_izprazni_izbrise_vse_kar_se_da_in_pove_kaj_ostane(self):
        # Ena datoteka v lasti skrbnika (ostanek gradnje s sudo) ne sme zadrzati ostalih; izid ne sme biti »izpraznjeno«.
        self.v_smeteh("projekt/skrbnik/zaprta", *["projekt/m%d/d" % i for i in range(20)], "prosta.txt")
        pravi = os.unlink

        def unlink(pot, **k):
            if os.path.basename(os.fspath(pot)) == "zaprta":
                raise PermissionError(13, "EACCES", pot)
            return pravi(pot, **k)
        with mock.patch.object(D.os, "unlink", unlink):
            r = D.izprazni_smeti()
        self.assertEqual(os.listdir(os.path.join(D._mapa_smeti(), "files", "projekt")), ["skrbnik"])
        self.assertEqual((r["ok"], r["izbrisano"], r["ostalo"]), (True, 1, 1))
        self.assertGreaterEqual(r["ostaloBajtov"], 5000)

    def test_izprazni_tudi_lastne_mape_samo_za_branje(self):
        # Npr. ~/go/pkg/mod: mape so uporabnikove, le brez pravice pisanja. Cilja simbolne povezave ne spremenimo.
        zunaj = os.path.join(self.tmp, "zunaj")
        self.pisi(os.path.join(zunaj, "dokument.txt"))
        os.chmod(zunaj, 0o500)
        self.v_smeteh("mod/a/b/x")
        mod = os.path.join(D._mapa_smeti(), "files", "mod")
        os.symlink(zunaj, os.path.join(mod, "vez"))
        for m, pravice in (("a/b", 0o000), ("a", 0o555), ("", 0o555)):
            os.chmod(os.path.join(mod, m), pravice)
        try:
            self.assertEqual(D.izprazni_smeti()["ostalo"], 0)
            self.assertFalse(os.path.lexists(mod))
            self.assertEqual(os.stat(zunaj).st_mode & 0o777, 0o500)
            self.assertTrue(os.path.exists(os.path.join(zunaj, "dokument.txt")))
        finally:
            os.chmod(zunaj, 0o700)

    def test_izprazni_mape_s_priklopom_ne_odpre(self):
        # V mapi, ki je sla v Smeti, je lahko priklopljen drug disk ali mapa (sshfs, mount --bind): vsebina ni v Smeteh.
        self.v_smeteh("projekt/disk/dokument", "drugo/a")
        files = os.path.join(D._mapa_smeti(), "files")
        disk = os.path.join(files, "projekt", "disk")
        os.chmod(disk, 0o555)
        try:
            for priklopi in ({"/", os.path.realpath(disk)}, None):
                with mock.patch.object(D, "_priklopi", return_value=priklopi):
                    r = D.izprazni_smeti()
                self.assertTrue(os.path.exists(os.path.join(disk, "dokument")), priklopi)
                self.assertEqual(os.stat(disk).st_mode & 0o777, 0o555)
                # velikosti ne merimo skozi priklop: ni v Smeteh, omrezni disk pa lahko obvisi
                self.assertEqual((sorted(os.listdir(files)), r["ostalo"], r["ostaloBajtov"]), (["projekt"], 1, 0))
        finally:
            os.chmod(disk, 0o755)

    def test_izprazni_poljubno_globoko_drevo(self):
        # Pot je daljsa od PATH_MAX, map je vec kot dovoljenih rekurzij in odprtih datotek.
        self.v_smeteh("globoko/a", "prosto/b")
        mapa = os.open(os.path.join(D._mapa_smeti(), "files", "globoko"), os.O_RDONLY)
        for _i in range(3000):
            os.mkdir("mapa", dir_fd=mapa)
            nova = os.open("mapa", os.O_RDONLY, dir_fd=mapa)
            os.close(mapa)
            mapa = nova
        os.close(mapa)
        try:
            r = D.izprazni_smeti()
        finally:        # ob padcu bi se na ostanku ustavilo pospravljanje vseh naslednjih tekov (shutil.rmtree je rekurziven)
            subprocess.run(["rm", "-rf", os.path.join(D._mapa_smeti(), "files", "globoko")], check=True)
        self.assertEqual((r["izbrisano"], r["ostalo"]), (2, 0))

    def test_priklop_sredi_praznjenja_ostane(self):
        # Disk se priklopi v mapo v Smeteh po preverbi priklopov: prepozna ga odprta mapa sama (mnt_id).
        self.v_smeteh("projekt/disk/dokument", "projekt/a")
        disk = os.path.join(D._mapa_smeti(), "files", "projekt", "disk")
        os.chmod(disk, 0o555)
        st, prava = os.stat(disk), D._id_priklopa
        try:
            with mock.patch.object(D, "_id_priklopa", lambda fd: "drug" if os.path.samestat(os.fstat(fd), st) else prava(fd)):
                r = D.izprazni_smeti()
            self.assertEqual((r["ostalo"], r["ostaloBajtov"]), (1, 0))
            self.assertEqual(os.listdir(os.path.dirname(disk)), ["disk"])
            self.assertEqual((os.listdir(disk), os.stat(disk).st_mode & 0o777), (["dokument"], 0o555))
        finally:
            os.chmod(disk, 0o755)

    def test_mapa_premaknjena_med_praznjenjem(self):
        # Program mapo sredi brisanja premakne iz Smeti: ».." potem ni vec mapa v Smeteh in tam ne brisemo.
        self.v_smeteh("projekt/m/a")
        zunaj = os.path.join(self.tmp, "zunaj")
        self.pisi(os.path.join(zunaj, "projekt", "dokument"))
        projekt, prava = os.path.join(D._mapa_smeti(), "files", "projekt"), D._izprazni_mapo

        def premakni(fd, koren, odtisi=None):
            izid = prava(fd, koren, odtisi)
            if os.path.exists(os.path.join(projekt, "m")) and not izid[0]:
                os.rename(os.path.join(projekt, "m"), os.path.join(zunaj, "m"))
            return izid
        with mock.patch.object(D, "_izprazni_mapo", premakni):
            self.assertEqual(D.izprazni_smeti()["ostalo"], 0)       # kar je ostalo v Smeteh, je izbrisano
        self.assertEqual(sorted(os.listdir(zunaj)), ["m", "projekt"])
        self.assertTrue(os.path.exists(os.path.join(zunaj, "projekt", "dokument")))

    def test_mapa_obnovljena_med_praznjenjem_obdrzi_datoteke_in_pravice(self):
        # Uporabnik obnovi mapo (ali njeno nadrejeno), medtem ko praznjenje v njej ze brise.
        for kaj in ("projekt", "projekt/m"):
            self.v_smeteh("projekt/m/1", "projekt/m/2", "projekt/m/3", "projekt/z/film")
            koren, zunaj, pravi = os.path.join(D._mapa_smeti(), "files"), os.path.join(self.tmp, "z" + str(len(kaj))), os.unlink
            os.chmod(os.path.join(koren, "projekt", "m"), 0o555)
            izbrisane = []

            def unlink(ime, k=kaj, z=zunaj, **kw):
                pravi(ime, **kw)
                if ime in "123":
                    izbrisane.append(ime)
                    if len(izbrisane) == 1:
                        os.rename(os.path.join(koren, k), z)
            with mock.patch.object(D.os, "unlink", unlink):
                r = D.izprazni_smeti()
            m = os.path.join(zunaj, "m") if kaj == "projekt" else zunaj
            self.assertEqual((len(izbrisane), len(os.listdir(m)), os.stat(m).st_mode & 0o777), (1, 2, 0o555), kaj)
            self.assertEqual((r["ostalo"], os.listdir(koren)), (0, []), kaj)
            os.chmod(m, 0o755)

    def test_preostala_mapa_dobi_pravice_nazaj(self):
        self.v_smeteh("mod/zaprta", "mod/prosta")
        mod, pravi = os.path.join(D._mapa_smeti(), "files", "mod"), os.unlink
        os.chmod(mod, 0o555)

        def unlink(pot, **k):
            if pot == "zaprta":
                raise PermissionError(13, "EACCES", pot)
            return pravi(pot, **k)
        with mock.patch.object(D.os, "unlink", unlink):
            self.assertEqual(D.izprazni_smeti()["ostalo"], 1)
        self.assertEqual((os.listdir(mod), os.stat(mod).st_mode & 0o777), (["zaprta"], 0o555))
        os.chmod(mod, 0o755)

    def test_velikost_ostanka_ne_sledi_povezavi(self):
        self.pisi(os.path.join(self.tmp, "zunaj", "velika"), "x" * 500000)
        os.makedirs(os.path.join(D._mapa_smeti(), "files"), exist_ok=True)
        os.symlink(os.path.join(self.tmp, "zunaj"), os.path.join(D._mapa_smeti(), "files", "vez"))
        with mock.patch.object(D.os, "remove", side_effect=PermissionError(13, "EACCES")):
            r = D.izprazni_smeti()
        self.assertEqual(r["ostalo"], 1)
        self.assertLess(r["ostaloBajtov"], 100000)

    def test_izprazni_nedostopno_steje_med_ostalo(self):
        # Ce sistem ne pove, ali datoteka se obstaja (EACCES), ne trdimo, da je izbrisana; njen opis ostane.
        self.v_smeteh("a")
        info = os.path.join(D._mapa_smeti(), "info", "a.trashinfo")
        self.pisi(info)
        a, pravi = os.path.join(D._mapa_smeti(), "files", "a"), os.lstat

        def zaprto(pot, **k):
            if os.fspath(pot) == a:
                raise PermissionError(13, "EACCES", pot)
            return pravi(pot, **k)
        with mock.patch.object(D.os, "lstat", zaprto), mock.patch.object(D.os, "remove", side_effect=PermissionError(13, "EACCES")):
            r = D.izprazni_smeti()
        self.assertEqual((r["izbrisano"], r["ostalo"], os.path.exists(info)), (0, 1, True))

    def test_izprazni_neberljivi_opisi_ne_skrijejo_izida(self):
        self.v_smeteh("a")
        self.pisi(os.path.join(D._mapa_smeti(), "info", "a.trashinfo"))
        pravi = os.listdir

        def listdir(pot="."):
            if os.path.basename(pot) == "info":
                raise PermissionError(13, "EACCES", pot)
            return pravi(pot)
        with mock.patch.object(D.os, "listdir", listdir):
            self.assertEqual(D.izprazni_smeti()["izbrisano"], 1)

    def test_izprazni_neberljivih_smeti_ne_razglasi_za_prazne(self):
        self.v_smeteh("a")
        with mock.patch.object(D.os, "listdir", side_effect=PermissionError(13, "EACCES")):
            self.assertRaises(PermissionError, D.izprazni_smeti)


class TestNosilci(unittest.TestCase):
    IZPIS = json.dumps({"blockdevices": [
        {"name": "nvme0n1", "path": "/dev/nvme0n1", "label": None, "size": 500107862016, "type": "disk", "rm": False, "hotplug": False,
         "mountpoint": None, "children": [
             {"name": "nvme0n1p1", "path": "/dev/nvme0n1p1", "label": None, "size": 536870912, "type": "part", "rm": False, "hotplug": False, "mountpoint": "/boot/efi"},
             {"name": "nvme0n1p2", "path": "/dev/nvme0n1p2", "label": None, "size": 499569942528, "type": "part", "rm": False, "hotplug": False, "mountpoint": "/"}]},
        {"name": "sda", "path": "/dev/sda", "label": None, "size": 31001149440, "type": "disk", "rm": True, "hotplug": True, "mountpoint": None,
         "children": [{"name": "sda1", "path": "/dev/sda1", "label": "KLJUC", "size": 31000100864, "type": "part", "rm": True, "hotplug": True,
                       "mountpoint": "/media/uporabnik/KLJUC"}]},
        {"name": "sdb", "path": "/dev/sdb", "label": None, "size": 1000204886016, "type": "disk", "rm": False, "hotplug": False, "mountpoint": None,
         "children": [{"name": "sdb1", "path": "/dev/sdb1", "label": "Arhiv", "size": 1000203837440, "type": "part", "rm": False, "hotplug": False,
                       "mountpoint": "/mnt/arhiv"},
                      {"name": "sdb2", "path": "/dev/sdb2", "label": None, "size": 1024, "type": "part", "rm": False, "hotplug": False, "mountpoint": "[SWAP]"}]},
        {"name": "loop3", "path": "/dev/loop3", "label": None, "size": 4096, "type": "loop", "rm": False, "hotplug": False, "mountpoint": "/snap/core/1"}]})

    def test_samo_uporabnikovi_nosilci(self):
        n = D._nosilci_lsblk(self.IZPIS, "uporabnik")
        self.assertEqual([(x["ime"], x["pot"], x["odstranljiv"]) for x in n],
                         [("KLJUC", "/media/uporabnik/KLJUC", True), ("Arhiv", "/mnt/arhiv", False)])
        self.assertEqual(n[0]["naprava"], "/dev/sda1")

    def test_pokvarjen_izpis(self):
        self.assertEqual(D._nosilci_lsblk("ni json", "uporabnik"), [])

    def test_izvrzi_samo_nosilec_s_seznama(self):
        self.assertEqual(D.izvrzi("/")["ok"], False)
        self.assertEqual(D.izvrzi(os.path.expanduser("~"))["ok"], False)


class TestLastnostiInSlicice(Osnova):
    def test_lastnosti(self):
        pot = self.pisi(os.path.join(self.a, "zapis.txt"), "12345")
        l = D.lastnosti(pot)
        self.assertEqual((l["ok"], l["ime"], l["velikost"], l["mapa"], l["mime"]), (True, "zapis.txt", 5, False, "text/plain"))
        self.assertTrue(l["pravice"].startswith("-rw"))
        m = D.lastnosti(self.a)
        self.assertEqual((m["mapa"], m["vsebuje"], m["velikost"]), (True, 1, 5))
        self.assertEqual(D.lastnosti(os.path.join(self.a, "ni"))["ok"], False)

    def test_slicica_slike(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("ni Pillow")
        pot = os.path.join(self.a, "foto.png")
        Image.new("RGBA", (1200, 800), (200, 30, 30, 128)).save(pot)
        s = D.slicica(pot)
        self.assertTrue(s.startswith(os.path.join(self.tmp, "cache", "safeer-os", "slicice")), s)
        with Image.open(s) as i:
            self.assertEqual(max(i.size), D.SLICICA_VELIKOST)
        self.assertEqual(D.slicica(pot), s, "drugic iz predpomnilnika")
        self.assertEqual(D.slicice([pot, os.path.join(self.a, "ni.png")]), {pot: s})

    def test_slicica_ni_za_besedilo_in_pokvarjeno(self):
        self.assertEqual(D.slicica(self.pisi(os.path.join(self.a, "a.txt"))), "")
        self.assertEqual(D.slicica(self.pisi(os.path.join(self.a, "pokvarjena.jpg"), "ni slika")), "")
        self.assertEqual(os.listdir(self.a).count("pokvarjena.jpg"), 1)


class TestPremikNaDrugDisk(Osnova):
    """Premik na drug disk je kopija in izbris: izvirnik gre sele, ko je cela kopija na mestu in zapisana na disk."""

    def setUp(self):
        if os.stat("/dev/shm").st_dev == os.stat(tempfile.gettempdir()).st_dev:   # pred Osnova: preskok ne pusti okolja
            self.skipTest("ni drugega diska")
        super().setUp()
        self.drug = tempfile.mkdtemp(prefix="safeer-dat-", dir="/dev/shm")
        self.addCleanup(shutil.rmtree, self.drug, True)
        self.vir = os.path.join(self.a, "album")
        self.pisi(os.path.join(self.vir, "pod", "slika.txt"), "slika")
        os.symlink("pod", os.path.join(self.vir, "povezava"))

    def _izvirnik_cel(self):
        with open(os.path.join(self.vir, "pod", "slika.txt")) as f:
            self.assertEqual(f.read(), "slika")
        self.assertEqual(os.listdir(self.drug), [], "polovicna kopija ne ostane")

    def test_tja_in_nazaj(self):
        r = D.prilepi([self.vir], self.drug, premakni=True)
        self.assertEqual((r["ok"], r["napake"], os.listdir(self.drug)), (True, [], ["album"]))
        self.assertFalse(os.path.exists(self.vir))
        self.assertEqual(os.readlink(os.path.join(self.drug, "album", "povezava")), "pod")
        self.assertTrue(D.razveljavi({"vrsta": "premik", "pari": r["pari"]})["ok"])
        self._izvirnik_cel()

    def test_neuspela_kopija_ne_ostane(self):
        os.mkfifo(os.path.join(self.vir, "cev"))            # cevi ni mogoce kopirati
        r = D.prilepi([self.vir], self.drug, premakni=True)
        self.assertEqual((r["narejeno"], len(r["napake"])), ([], 1))
        self._izvirnik_cel()

    def test_brez_potrjenega_zapisa_izvirnik_ostane(self):
        with mock.patch.object(D, "_zapisi_na_disk", side_effect=OSError(5, "napaka diska")):
            r = D.prilepi([self.vir], self.drug, premakni=True)
        self.assertEqual((r["narejeno"], len(r["napake"])), ([], 1))
        self._izvirnik_cel()

    def test_mapa_s_priklopljenim_diskom_ostane(self):
        priklop = os.path.join(os.path.realpath(self.vir), "pod")
        with mock.patch.object(D, "_priklopi", return_value={"/", priklop}):
            r = D.prilepi([self.vir], self.drug, premakni=True)
        self.assertEqual([n["napaka"] for n in r["napake"]], ["ni_dovoljeno"])
        self._izvirnik_cel()

    def test_izvirnik_ki_ga_ni_mogoce_izbrisati_se_pove(self):
        with mock.patch.object(D, "_izbrisi_mapo", return_value=0):
            r = D.prilepi([self.vir], self.drug, premakni=True)
        self.assertEqual([n["napaka"] for n in r["napake"]], ["ni_dovoljenja"])
        self.assertTrue(os.path.exists(os.path.join(self.drug, "album", "pod", "slika.txt")))
        self.assertEqual(r["narejeno"], [os.path.join(self.drug, "album")])

    def test_med_premikom_dodana_in_spremenjena_datoteka_ostaneta(self):
        """Kar drug program med kopiranjem doda ali spremeni v izvirni mapi, na drugem disku ni: ne sme izginiti."""
        self.pisi(os.path.join(self.vir, "dnevnik.txt"), "staro")
        pravi = D._zapisi_na_disk

        def drug_program(mapa):
            self.pisi(os.path.join(self.vir, "pod", "nova.txt"), "nova")
            self.pisi(os.path.join(self.vir, "dnevnik.txt"), "staro in novo")
            pravi(mapa)
        with mock.patch.object(D, "_zapisi_na_disk", side_effect=drug_program):
            r = D.prilepi([self.vir], self.drug, premakni=True)
        self.assertEqual(r["narejeno"], [os.path.join(self.drug, "album")])
        self.assertEqual(len(r["napake"]), 1, "ostanek na starem mestu se pove")
        self.assertEqual(sorted(os.listdir(self.vir)), ["dnevnik.txt", "pod"])
        self.assertEqual(os.listdir(os.path.join(self.vir, "pod")), ["nova.txt"])
        with open(os.path.join(self.vir, "dnevnik.txt")) as f:
            self.assertEqual(f.read(), "staro in novo")

    def test_med_premikom_spremenjena_posamezna_datoteka_ostane(self):
        vir = self.pisi(os.path.join(self.a, "zapis.txt"), "staro")
        with mock.patch.object(D, "_zapisi_na_disk", side_effect=lambda _m: self.pisi(vir, "staro in novo")):
            r = D.prilepi([vir], self.drug, premakni=True)
        self.assertEqual(len(r["napake"]), 1)
        with open(vir) as f:
            self.assertEqual(f.read(), "staro in novo")

    def test_povezava_na_priklopljen_disk_gre_na_drug_disk(self):
        """Premakne se povezava, ne disk za njo."""
        pot, cilj = os.path.join(os.path.dirname(self.vir), "povezava"), os.path.join(self.drug, "povezava")
        os.symlink("/proc", pot)
        self.assertTrue(D._prestavi(pot, cilj))
        self.assertEqual(os.readlink(cilj), "/proc")
        self.assertFalse(os.path.lexists(pot))

    def test_mapa_samo_za_branje_gre_na_drug_disk(self):
        os.chmod(os.path.join(self.vir, "pod"), 0o555)
        os.chmod(self.vir, 0o555)
        r = D.prilepi([self.vir], self.drug, premakni=True)
        kopija = os.path.join(self.drug, "album")
        self.addCleanup(lambda: [os.chmod(m, 0o755) for m in (kopija, os.path.join(kopija, "pod")) if os.path.isdir(m)])
        self.assertEqual((r["napake"], os.path.exists(self.vir)), ([], False))
        self.assertEqual([os.stat(m).st_mode & 0o777 for m in (kopija, os.path.join(kopija, "pod"))], [0o555, 0o555])


class TestKopiranje(Osnova):
    """Zgled KIO (KDE): kopija nastane pod zacasnim imenom, prostor se preveri prej, omejitve diska ne podrejo kopije."""

    def test_tuja_datoteka_nastala_med_kopiranjem_ostane(self):
        vir = self.pisi(os.path.join(self.a, "pismo.txt"), "moje")
        cilj = self.pisi(os.path.join(self.b, "pismo.txt"), "tuje")
        with mock.patch.object(D, "_prosto_ime", side_effect=lambda _m, ime: ime):
            r = D.prilepi([vir], self.b)
        self.assertEqual((r["narejeno"], [n["napaka"] for n in r["napake"]]), ([], ["obstaja"]))
        with open(cilj) as f:
            self.assertEqual(f.read(), "tuje")
        self.assertEqual(os.listdir(self.b), ["pismo.txt"])

    def test_dokler_kopija_ni_cela_koncnega_imena_ni(self):
        """Ob izpadu elektrike sredi kopiranja ne sme ostati okrnjena datoteka s pravim imenom."""
        vir = self.pisi(os.path.join(self.a, "film.mkv"), "x" * 1000)
        videno = []
        prava = D._prenesi_lastnosti
        with mock.patch.object(D, "_prenesi_lastnosti", side_effect=lambda a, b: (videno.append(
                os.path.lexists(os.path.join(self.b, "film.mkv"))), prava(a, b))):
            r = D.prilepi([vir], self.b)
        self.assertEqual((r["ok"], videno, os.listdir(self.b)), (True, [False], ["film.mkv"]))

    def test_brez_prostora_se_kopiranje_ne_zacne(self):
        viri = [self.pisi(os.path.join(self.a, ime), "x" * 600) for ime in ("ena", "dve")]
        with mock.patch.object(D.shutil, "disk_usage", return_value=mock.Mock(total=5000, free=1000)):
            r = D.prilepi(viri, self.b)
        self.assertEqual([n["napaka"] for n in r["napake"]], ["ni_prostora"] * 2, "vsaka zase gre, obe skupaj ne")
        self.assertEqual(os.listdir(self.b), [])

    def test_neznan_prostor_ne_ustavi_kopiranja(self):
        vir = self.pisi(os.path.join(self.a, "ena"))
        for prostor in ({"return_value": mock.Mock(total=0, free=0)}, {"side_effect": OSError(38, "ni podprto")}):
            with mock.patch.object(D.shutil, "disk_usage", **prostor):
                self.assertTrue(D.prilepi([vir], self.b)["ok"])

    def test_disk_brez_pravic_ne_podre_kopije(self):
        """USB kljuc ali omrezna mapa pravic pogosto ne sprejme: vsebina je vazna, kopija ostane."""
        self.pisi(os.path.join(self.a, "album", "slika.txt"), "slika")
        with mock.patch.object(D.shutil, "copystat", side_effect=PermissionError(1, "ni dovoljeno")):
            r = D.prilepi([os.path.join(self.a, "album")], self.b)
        self.assertEqual(r["napake"], [])
        with open(os.path.join(self.b, "album", "slika.txt")) as f:
            self.assertEqual(f.read(), "slika")

    def test_povezava_na_disku_brez_povezav_se_izpusti_in_pove(self):
        mapa = os.path.join(self.a, "album")
        self.pisi(os.path.join(mapa, "slika.txt"), "slika")
        os.symlink("slika.txt", os.path.join(mapa, "povezava"))
        with mock.patch.object(D.os, "symlink", side_effect=PermissionError(1, "ni dovoljeno")):
            r = D.prilepi([mapa], self.b)
        self.assertEqual(r["narejeno"], [os.path.join(self.b, "album")])
        self.assertEqual(r["napake"], [{"pot": os.path.join(mapa, "povezava"), "napaka": "ni_povezav"}])
        self.assertEqual(os.listdir(os.path.join(self.b, "album")), ["slika.txt"])

    def test_naprava_ali_cev_se_ne_bere(self):
        """/dev/zero bi se bral v neskoncnost in napolnil disk."""
        mapa = os.path.join(self.a, "album")
        os.makedirs(mapa)
        os.mkfifo(os.path.join(mapa, "cev"))
        for vir in ("/dev/null", mapa):
            r = D.prilepi([vir], self.b)
            self.assertEqual((r["narejeno"], [n["napaka"] for n in r["napake"]]), ([], ["ni_dovoljeno"]))
        self.assertEqual(os.listdir(self.b), [])

    def test_datoteka_prevelika_za_disk(self):
        vir = self.pisi(os.path.join(self.a, "film.mkv"), "x" * 5000)
        with mock.patch.object(D.os, "copy_file_range", side_effect=OSError(27, "prevelika")):
            r = D.prilepi([vir], self.b)
        self.assertEqual([n["napaka"] for n in r["napake"]], ["prevelika"])
        self.assertEqual(os.listdir(self.b), [])

    def test_brez_hitrega_kopiranja_je_vsebina_enaka(self):
        vir = os.path.join(self.a, "podatki.bin")
        vsebina = os.urandom(3 * 1024 * 1024 + 7)
        with open(vir, "wb") as f:
            f.write(vsebina)
        os.utime(vir, (1_600_000_000, 1_600_000_000))
        with mock.patch.object(D.os, "copy_file_range", side_effect=OSError(18, "drug disk")):
            self.assertTrue(D.prilepi([vir], self.b)["ok"])
        with open(os.path.join(self.b, "podatki.bin"), "rb") as f:
            self.assertEqual(f.read(), vsebina)
        self.assertEqual(os.stat(os.path.join(self.b, "podatki.bin")).st_mtime, 1_600_000_000)

    def test_mapa_v_sebe_po_drugi_poti_se_ustavi(self):
        """mount --bind: cilj je ista mapa pod drugo potjo; kopija bi kopirala samo sebe v neskoncnost."""
        mapa = os.path.join(self.a, "album")
        self.pisi(os.path.join(mapa, "slika.txt"))
        with self.assertRaises(OSError):
            D._kopiraj(mapa, os.path.join(mapa, "kopija"))
        self.assertEqual(os.listdir(mapa), ["slika.txt"])

    def test_ostanek_prekinjenega_kopiranja_se_pospravi_tekoce_pa_ne(self):
        vir = self.pisi(os.path.join(self.a, "ena"))
        ostanek, sveza = (os.path.join(self.b, D.PREDPONA_PRENOSA + i) for i in ("star", "svez"))
        for m in (ostanek, sveza):
            self.pisi(os.path.join(m, "del"))
        os.utime(ostanek, (time.time() - 3 * 86400,) * 2)
        import fcntl
        zaklep = os.open(ostanek, os.O_RDONLY)
        fcntl.flock(zaklep, fcntl.LOCK_EX)
        with mock.patch.object(D, "_MED_POGLEDOMA_S", 0):
            D.prilepi([vir], self.b)
            D.prilepi([vir], self.b)
            self.assertTrue(os.path.exists(ostanek), "kopiranje, ki se tece, je zaklenjeno")
            os.close(zaklep)
            D.prilepi([vir], self.b)
        self.assertEqual((os.path.exists(ostanek), os.path.exists(sveza)), (False, True))


class TestBrezPrepisa(Osnova):
    def test_windows_mapa_na_drug_disk(self):
        """Windows za mapo na drugem disku lahko javi »dostop zavrnjen« namesto EXDEV: premik mora vseeno uspeti."""
        from core import link_urejanje as U
        self.pisi(os.path.join(self.a, "album", "x.txt"), "moje")
        cilj = os.path.join(self.b, "album")
        with mock.patch.object(U.os, "name", "nt"), mock.patch.object(U.os, "rename", side_effect=PermissionError(13, "ne")), \
                mock.patch.object(U.shutil, "move") as premik:
            with self.assertRaises(U.NapakaUrejanja):     # isti disk: zaklenjene mape ne kopiramo po delih
                U._prestavi(os.path.join(self.a, "album"), cilj)
            premik.assert_not_called()
            with mock.patch("ntpath.splitdrive", side_effect=lambda p: ("D:" if p.startswith(self.a) else "E:", p)):
                U._prestavi(os.path.join(self.a, "album"), cilj)
        premik.assert_called_once_with(os.path.join(self.a, "album"), cilj)

    def test_windows_preimenovanje_ne_prepise(self):
        """Windows: os.rename na obstojecem cilju pade; shutil.move bi ga nato prepisal s kopijo."""
        from core import link_urejanje as U
        vir = self.pisi(os.path.join(self.a, "a.txt"), "moje")
        cilj = self.pisi(os.path.join(self.a, "b.txt"), "tuje")
        with mock.patch.object(U.os, "name", "nt"), mock.patch.object(U.os, "rename", side_effect=FileExistsError):
            with self.assertRaises(U.NapakaUrejanja) as n:
                U._prestavi(vir, cilj)
        self.assertEqual(str(n.exception), "obstaja")
        with open(cilj) as f:
            self.assertEqual(f.read(), "tuje")

    def test_datoteka_ki_nastane_tik_pred_premikom_ostane(self):
        """Med preverbo in premikom nastane datoteka z istim imenom: os.rename bi jo zamenjal."""
        vir = self.pisi(os.path.join(self.a, "pismo.txt"), "moje")
        cilj = self.pisi(os.path.join(self.b, "pismo.txt"), "tuje")
        with mock.patch.object(D, "_prosto_ime", side_effect=lambda _m, ime: ime):
            r = D.prilepi([vir], self.b, premakni=True)
        self.assertEqual((r["narejeno"], [n["napaka"] for n in r["napake"]]), ([], ["obstaja"]))
        for pot, vsebina in ((vir, "moje"), (cilj, "tuje")):
            with open(pot) as f:
                self.assertEqual(f.read(), vsebina)

    def test_disk_brez_te_moznosti(self):
        class Star:
            def renameat2(self, *_a):
                ctypes.set_errno(22)
                return -1
        vir, cilj = self.pisi(os.path.join(self.a, "x")), os.path.join(self.b, "x")
        with mock.patch.object(ctypes, "CDLL", return_value=Star()):
            D._preimenuj_brez_prepisa(vir, cilj)
            self.pisi(vir, "drugi")
            self.assertRaises(FileExistsError, D._preimenuj_brez_prepisa, vir, cilj)

    def test_domaca_mapa_pod_drugo_potjo(self):
        """mount --bind domace mape: druga pot, ista mapa (isti inode)."""
        dom = os.path.join(self.tmp, "dom")
        os.makedirs(dom)
        prava = os.path.samestat
        with mock.patch.dict(os.environ, HOME=dom), \
                mock.patch.object(os.path, "samestat", side_effect=lambda x, y: prava(x, y) or prava(y, os.stat(dom))):
            r = D.prilepi([self.a], self.b, premakni=True)
        self.assertEqual([n["napaka"] for n in r["napake"]], ["ni_dovoljeno"])
        self.assertTrue(os.path.isdir(self.a))


class TestObnovaNavadnihImen(Osnova):
    def test_ime_ki_ni_utf8(self):
        """Path=%F6 v .trashinfo je bajt, ne znak: obnova ga je zamenjala z U+FFFD in datoteko dala v drugo mapo."""
        smeti = os.path.join(self.tmp, "share", "Trash")
        self.pisi(os.path.join(smeti, "files", "x"), "vsebina")
        mapa = os.fsencode(self.a) + b"/k\xf6ln"
        self.pisi(os.path.join(smeti, "info", "x.trashinfo"),
                  "[Trash Info]\nPath=%s/k%%F6ln/pismo.txt\nDeletionDate=2026-12-25T10:00:00\n" % self.a)
        json.dumps(D.smeti())
        self.assertTrue(D.obnovi_iz_smeti("x")["ok"])
        self.assertTrue(os.path.exists(mapa + b"/pismo.txt"))

    def test_pokvarjena_pot(self):
        smeti = os.path.join(self.tmp, "share", "Trash")
        self.pisi(os.path.join(smeti, "files", "x"))
        self.pisi(os.path.join(smeti, "info", "x.trashinfo"), "[Trash Info]\nPath=/a%00b\n")
        self.assertEqual(D.obnovi_iz_smeti("x"), {"ok": False, "napaka": "ni_izvirne_poti"})
        self.assertTrue(os.path.exists(os.path.join(smeti, "files", "x")))


class TestRazveljavi(Osnova):
    """Razveljavi v Datotekah: vsako dejanje vrne, kar je potrebno za pot nazaj; nazaj nikoli nicesar ne prepise."""

    def test_premik_gre_nazaj(self):
        vir = self.pisi(os.path.join(self.a, "pismo.txt"), "vsebina")
        r = D.prilepi([vir], self.b, True)
        nova = os.path.join(self.b, "pismo.txt")
        self.assertEqual(r["pari"], [[vir, nova]])
        self.assertFalse(os.path.exists(vir))
        nazaj = D.razveljavi({"vrsta": "premik", "pari": r["pari"]})
        self.assertEqual((nazaj["ok"], nazaj["narejeno"], nazaj["napake"]), (True, 1, []))
        self.assertTrue(os.path.exists(vir))
        self.assertFalse(os.path.exists(nova))

    def test_premik_nazaj_ne_prepise(self):
        vir = self.pisi(os.path.join(self.a, "pismo.txt"), "staro")
        r = D.prilepi([vir], self.b, True)
        self.pisi(vir, "novo na starem mestu")
        nazaj = D.razveljavi({"vrsta": "premik", "pari": r["pari"]})
        self.assertFalse(nazaj["ok"])
        self.assertEqual(nazaj["napake"], [{"pot": vir, "napaka": "obstaja"}])
        with open(vir) as f:
            self.assertEqual(f.read(), "novo na starem mestu")
        with open(os.path.join(self.b, "pismo.txt")) as f:
            self.assertEqual(f.read(), "staro")

    def test_premik_nazaj_brez_datoteke_ali_mape(self):
        vir = self.pisi(os.path.join(self.a, "pod", "pismo.txt"))
        r = D.prilepi([vir], self.b, True)
        shutil.rmtree(os.path.join(self.a, "pod"))
        self.assertEqual(D.razveljavi({"vrsta": "premik", "pari": r["pari"]})["napake"], [{"pot": vir, "napaka": "ni_mape"}])
        os.remove(os.path.join(self.b, "pismo.txt"))
        self.assertEqual(D.razveljavi({"vrsta": "premik", "pari": r["pari"]})["napake"],
                         [{"pot": os.path.join(self.b, "pismo.txt"), "napaka": "ni_datoteke"}])

    def test_kopija_gre_v_smeti_izvirnik_ostane(self):
        vir = self.pisi(os.path.join(self.a, "pismo.txt"))
        mapa = os.path.join(self.a, "mapa")
        self.pisi(os.path.join(mapa, "notri.txt"))
        r = D.prilepi([vir, mapa], self.b)
        self.assertEqual(len(r["pari"]), 2)
        nazaj = D.razveljavi({"vrsta": "kopija", "pari": r["pari"]})
        self.assertEqual((nazaj["ok"], nazaj["narejeno"]), (True, 2))
        self.assertEqual(os.listdir(self.b), [])
        self.assertTrue(os.path.exists(vir) and os.path.exists(os.path.join(mapa, "notri.txt")))
        self.assertEqual(sorted(e["ime"] for e in D.smeti()["elementi"]), ["mapa", "pismo.txt"], "kopije so v Smeteh, ne izbrisane")

    def test_v_smeti_vrne_id_in_obnovitev(self):
        ena, dve = self.pisi(os.path.join(self.a, "ena.txt")), self.pisi(os.path.join(self.b, "ena.txt"), "druga")
        idji = [D.v_smeti(ena)["id"], D.v_smeti(dve)["id"]]
        self.assertTrue(all(idji) and idji[0] != idji[1], idji)
        nazaj = D.razveljavi({"vrsta": "smeti", "idji": idji})
        self.assertEqual((nazaj["ok"], nazaj["narejeno"]), (True, 2))
        with open(dve) as f:
            self.assertEqual(f.read(), "druga", "vsaka gre v svojo mapo")
        self.assertTrue(os.path.exists(ena))
        self.assertEqual(D.razveljavi({"vrsta": "smeti", "idji": idji})["narejeno"], 0, "drugic ni vec cesa obnoviti")

    def test_preimenovanje_in_novo(self):
        stara = self.pisi(os.path.join(self.a, "staro.txt"))
        nova = D.preimenuj(stara, "novo.txt")["pot"]
        self.assertTrue(D.razveljavi({"vrsta": "preimenovanje", "pari": [[stara, nova]]})["ok"])
        self.assertEqual(os.listdir(self.a), ["staro.txt"])
        mapa = D.ustvari_mapo(self.a, "Nova mapa")["pot"]
        self.assertTrue(D.razveljavi({"vrsta": "novo", "pari": [["", mapa]]})["ok"])
        self.assertEqual(os.listdir(self.a), ["staro.txt"])
        self.assertEqual([e["ime"] for e in D.smeti()["elementi"]], ["Nova mapa"])

    def test_napacen_zapis(self):
        for zapis in (None, "premik", {}, {"vrsta": "izbrisi", "pari": [["/a", "/b"]]}):
            self.assertEqual(D.razveljavi(zapis)["napaka"], "ni_zapisa")
        dom = os.path.expanduser("~")
        r = D.razveljavi({"vrsta": "premik", "pari": [[os.path.join(self.a, "x"), dom], ["", self.b], ["samo-eno"], 7]})
        self.assertEqual((r["ok"], r["narejeno"]), (False, 0))
        self.assertEqual([n["napaka"] for n in r["napake"]], ["ni_dovoljeno", "ni_dovoljeno"])
        self.assertTrue(os.path.isdir(self.b))


class TestVlecenje(Osnova):
    """Seznam naslovov (text/uri-list) ob vlecenju datotek med programi."""

    def test_poti_iz_naslovov(self):
        naslovi = ["file:///tmp/a%20b.txt", "http://primer.si/x", "file://drug-racunalnik/x", "file://localhost/etc/hosts",
                   "file:///home/u/%C4%8Dopi%C4%8D%20%231%3F.txt", "file:///tmp/a%20b.txt", "file:///tmp/../etc/./passwd",
                   "ni naslov", "", None, "file:relativna"]
        self.assertEqual(D.poti_iz_naslovov(naslovi),
                         ["/tmp/a b.txt", "/etc/hosts", "/home/u/čopič #1?.txt", "/etc/passwd"])
        self.assertEqual(D.poti_iz_naslovov(None), [])
        self.assertEqual(len(D.poti_iz_naslovov(["file:///m/%d" % i for i in range(D.NAJVEC_NAENKRAT + 50)])),
                         D.NAJVEC_NAENKRAT)

    def test_naslovi_iz_poti(self):
        pot = self.pisi(os.path.join(self.a, "čopič #1?.txt"))
        naslovi = D.naslovi_iz_poti([pot, self.b, os.path.join(self.a, "ni-je"), "relativna.txt", ""])
        self.assertEqual(naslovi, ["file://" + self.a + "/%C4%8Dopi%C4%8D%20%231%3F.txt", "file://" + self.b])
        self.assertEqual(D.poti_iz_naslovov(naslovi), [pot, self.b], "tja in nazaj mora dati iste poti")
        self.assertEqual(D.naslovi_iz_poti(None), [])


class TestVelikaMapa(Osnova):
    def test_mapa_z_vec_kot_600_vnosi(self):
        for i in range(700):
            open(os.path.join(self.a, "d%04d.txt" % i), "w").close()
        r = D.preglej(self.a)
        self.assertEqual((r["skupaj"], len(r["elementi"])), (700, 700))


if __name__ == "__main__":
    unittest.main()
