"""1.0.149: drugi disk v Datotekah - nepriklopljeni diski v stranski vrstici (klik priklopi) in »Kopiraj/Premakni na disk«."""
import json
import os
import re
import unittest
from unittest import mock

from core import sistem_podatki

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
G = 1024 ** 3


def _beri(*pot):
    with open(os.path.join(KOREN, *pot), encoding="utf-8") as f:
        return f.read()


def _lsblk():
    def p(ime, vel, fs, tocka=None, oznaka=None, tip="part", **o):
        d = {"name": ime, "path": "/dev/" + ime, "label": oznaka, "size": vel, "type": tip, "rm": False, "hotplug": False,
             "mountpoint": tocka, "fstype": fs, "model": None}
        d.update(o)
        return d
    return json.dumps({"blockdevices": [
        p("sda", 500 * G, None, tip="disk", model="SSD", children=[
            p("sda3", 300 * G, "ntfs", oznaka="Windows"),            # nepriklopljen, velik
            p("sda4", 1 * G, "ntfs", oznaka="Recovery"),             # premajhen
            p("sda5", 150 * G, "ext4", tocka="/")]),                 # sistemski
        p("sdb", 900 * G, None, tip="disk", children=[
            p("sdb4", 900 * G, "ntfs", tocka="/mnt/podatki"),        # priklopljen
            p("sdb6", 100 * G, "swap")]),                            # swap
        p("sdc", 32 * G, None, tip="disk", rm=True, children=[p("sdc1", 32 * G, "exfat", oznaka="USB")]),
    ]})


class Nepriklopljeni(unittest.TestCase):
    def test_samo_nepriklopljeni_razdelki_z_datotecnim_sistemom(self):
        with mock.patch.object(sistem_podatki, "_lsblk", return_value=_lsblk()), \
                mock.patch.object(sistem_podatki, "_beri", return_value=""), \
                mock.patch.object(sistem_podatki.sys, "platform", "linux"):
            izid = sistem_podatki.nepriklopljeni()
        self.assertEqual(sorted(d["naprava"] for d in izid), ["/dev/sda3", "/dev/sdc1"])
        self.assertTrue(all(not d["priklopljen"] and not d["sistem"] for d in izid))
        self.assertTrue(all(d["ime"] for d in izid))      # ime za stransko vrstico: oznaka ali model + velikost

    def test_brez_lsblk_ni_napake(self):
        with mock.patch.object(sistem_podatki, "_lsblk", return_value=""), mock.patch.object(sistem_podatki, "_beri", return_value=""):
            self.assertEqual(sistem_podatki.nepriklopljeni(), [])

    def test_windows_hitri_zagon_ima_svojo_kodo_napake(self):
        d = {"naprava": "/dev/sdb4", "priklopljen": False, "pot": ""}
        r = mock.Mock(returncode=1, stdout="", stderr="Error mounting /dev/sdb4: The disk contains an unclean file system. "
                                                      "Metadata kept in Windows cache, refused to mount.")
        with mock.patch.object(sistem_podatki, "_diski_linux", return_value=[d]), \
                mock.patch("core.root_ukaz.sistemski_program", return_value="/usr/bin/udisksctl"), \
                mock.patch.object(sistem_podatki.subprocess, "run", return_value=r):
            self.assertEqual(sistem_podatki.priklopi("/dev/sdb4"), {"ok": False, "napaka": "windows"})


    def test_ntfs3_umazan_disk_ima_isto_kodo(self):
        d = {"naprava": "/dev/sdb4", "priklopljen": False, "pot": "", "datotecni_sistem": "ntfs"}
        r = mock.Mock(returncode=1, stdout="", stderr="Error mounting /dev/sdb4: wrong fs type, bad option, bad superblock")
        with mock.patch.object(sistem_podatki, "_diski_linux", return_value=[d]), \
                mock.patch("core.root_ukaz.sistemski_program", return_value="/usr/bin/udisksctl"), \
                mock.patch.object(sistem_podatki.subprocess, "run", return_value=r):
            self.assertEqual(sistem_podatki.priklopi("/dev/sdb4"), {"ok": False, "napaka": "windows"})
        d["datotecni_sistem"] = "ext4"          # drug datotecni sistem: splosna napaka
        with mock.patch.object(sistem_podatki, "_diski_linux", return_value=[d]), \
                mock.patch("core.root_ukaz.sistemski_program", return_value="/usr/bin/udisksctl"), \
                mock.patch.object(sistem_podatki.subprocess, "run", return_value=r):
            self.assertEqual(sistem_podatki.priklopi("/dev/sdb4"), {"ok": False, "napaka": "napaka"})

    def test_ze_priklopljen_disk_se_odpre_brez_napake(self):
        d = {"naprava": "/dev/sdb4", "priklopljen": True, "pot": "/mnt/podatki"}
        with mock.patch.object(sistem_podatki, "_diski_linux", return_value=[d]), \
                mock.patch.object(sistem_podatki.subprocess, "run") as zagon:
            self.assertEqual(sistem_podatki.priklopi("/dev/sdb4"), {"ok": True, "pot": "/mnt/podatki"})
        zagon.assert_not_called()


    def _klic_priklopa(self, fs):
        d = {"naprava": "/dev/sdb4", "priklopljen": False, "pot": "", "datotecni_sistem": fs}
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(sistem_podatki, "_diski_linux", return_value=[d]), \
                mock.patch("core.root_ukaz.sistemski_program", return_value="/usr/bin/udisksctl"), \
                mock.patch.object(sistem_podatki.subprocess, "run", return_value=ok) as zagon:
            sistem_podatki.priklopi("/dev/sdb4")
        return zagon.call_args[0][0]

    def test_ntfs_se_s_klikom_priklopi_samo_za_branje(self):
        self.assertEqual(self._klic_priklopa("ntfs")[-2:], ["-o", "ro"])
        self.assertNotIn("-o", self._klic_priklopa("ext4"))


    def _po_priklopu(self, stdout, naknadni_seznam):
        d = {"naprava": "/dev/sdb4", "priklopljen": False, "pot": "", "datotecni_sistem": "ext4"}
        ok = mock.Mock(returncode=0, stdout=stdout, stderr="")
        with mock.patch.object(sistem_podatki, "_diski_linux", side_effect=[[d], naknadni_seznam]), \
                mock.patch("core.root_ukaz.sistemski_program", return_value="/usr/bin/udisksctl"), \
                mock.patch.object(sistem_podatki.subprocess, "run", return_value=ok):
            return sistem_podatki.priklopi("/dev/sdb4")

    def test_uspesen_priklop_brez_poti_ni_tihi_ok(self):
        # Ponovno branje diska točke ne najde: pot iz izpisa udisksctl; če je ni tudi tam, napaka (ne ok brez poti).
        iz_izpisa = self._po_priklopu("Mounted /dev/sdb4 at /media/u/Podatki.\n", [])
        self.assertEqual(iz_izpisa, {"ok": True, "pot": "/media/u/Podatki"})
        brez = self._po_priklopu("", [])
        self.assertEqual(brez, {"ok": False, "napaka": "napaka"})


class PisljivNosilec(unittest.TestCase):
    def test_nosilec_sporoci_pisljivost(self):
        from core import os_datoteke
        izpis = json.dumps({"blockdevices": [{"name": "sdb4", "path": "/dev/sdb4", "label": "podatki", "size": 5 * G, "type": "part",
                                             "rm": False, "hotplug": False, "mountpoint": "/mnt/podatki", "fstype": "ntfs"}]})
        with mock.patch.object(os_datoteke.shutil, "which", return_value="/usr/bin/lsblk"), \
                mock.patch.object(os_datoteke.subprocess, "run", return_value=mock.Mock(returncode=0, stdout=izpis)), \
                mock.patch.object(os_datoteke.os, "statvfs", return_value=mock.Mock(f_bavail=1, f_frsize=1)), \
                mock.patch.object(os_datoteke.os, "access", return_value=False), \
                mock.patch.object(os_datoteke.os, "listdir", side_effect=OSError):
            n = os_datoteke.nosilci()
        self.assertEqual([(x["pot"], x["pisljivo"]) for x in n], [("/mnt/podatki", False)])

    def test_qml_ne_ponudi_diska_samo_za_branje(self):
        self.assertIn("x.pisljivo !== false", _beri("assets", "os", "qml", "Datoteke.qml"))


class MeniCilji(unittest.TestCase):
    """Vedenje ciljiNaDisk iz Datoteke.qml, izvedeno v node (funkcije so čist JS)."""

    def _cilji(self, nosilci, dom, poti):
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node ni na voljo")
        qml = _beri("assets", "os", "qml", "Datoteke.qml")
        i = qml.index("function vsebujePot")
        j = qml.index("function naDisk")
        skripta = ("var nosilci = %s, zadnjaNaDisku = {}, koren = {dom: %s, t: function (k) { return k }};\n%s\n"
                   "console.log(JSON.stringify(ciljiNaDisk(%s.map(function (p) { return {pot: p} }))));"
                   % (json.dumps(nosilci), json.dumps(dom), qml[i:j], json.dumps(poti)))
        r = subprocess.run([node, "-e", skripta], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return [c["koren"] for c in json.loads(r.stdout)]

    def test_domaca_mapa_je_vedno_med_tremi_cilji(self):
        tri = [{"ime": "a", "pot": "/mnt/a"}, {"ime": "b", "pot": "/mnt/b"}, {"ime": "c", "pot": "/mnt/c"}]
        self.assertEqual(self._cilji(tri, "/h", ["/h/x"]), ["/mnt/a", "/mnt/b", "/mnt/c"])   # datoteka je že doma: brez domače mape
        cilji = self._cilji(tri, "/h", ["/mnt/zunaj/x"])
        self.assertLessEqual(len(cilji), 3)         # meni ima 3 vnose
        self.assertIn("/h", cilji)

    def test_disk_samo_za_branje_ni_cilj(self):
        n = [{"ime": "a", "pot": "/mnt/a", "pisljivo": False}, {"ime": "b", "pot": "/mnt/b", "pisljivo": True}]
        self.assertEqual(self._cilji(n, "/h", ["/h/x"]), ["/mnt/b"])


class Povezave(unittest.TestCase):
    def test_most_ima_nepriklopljene_diske(self):
        self.assertIn('"nepriklopljeniDiski": sistem_podatki.nepriklopljeni', _beri("safeer_os.py"))

    def test_qml_priklopi_in_kopiraj_na_disk(self):
        qml = _beri("assets", "os", "qml", "Datoteke.qml")
        self.assertIn('"nepriklopljeniDiski"', qml)
        self.assertIn('"priklopiDisk"', qml)
        self.assertIn('m.vir.vrsta === "priklopi"', qml)           # klik na nepriklopljen disk ga priklopi, ne odpre
        self.assertIn("component VnosNaDisk", qml)
        self.assertIn("zadnjaNaDisku = z", qml)                    # nov objekt: vezave menija dobijo spremembo
        self.assertEqual(len(re.findall(r"VnosNaDisk \{", qml)), 12)   # 3 cilji x (kopiraj, premakni) x (en element, vec)

    def test_locnica_pred_premakni_in_daljse_obvestilo(self):
        qml = _beri("assets", "os", "qml", "Datoteke.qml")
        self.assertIn('objectName: "crtaPremakniNaDisk"', qml)
        self.assertIn('objectName: "crtaPremakniNaDiskVec"', qml)
        self.assertIn("dejanje ? 12000 : 6000", _beri("assets", "os", "qml", "Namizje.qml"))   # Razveljavi ostane vidno dlje
        js = _beri("assets", "os", "besedila-namizja.js")
        self.assertNotIn("klikni za priklop)", js)       # kratek napis: ni odrezan v stranski vrstici

    def test_besedila_v_vseh_jezikih(self):
        js = _beri("assets", "os", "besedila-namizja.js")
        for kljuc in ("kopirajNaDisk", "premakniNaDisk", "diskPriklapljam", "diskPriklopNi", "diskPriklopZavrnjen",
                      "diskPriklopWindows", "diskNepriklopljen", "diskDomaca"):
            self.assertEqual(len(re.findall(r"\b" + kljuc + ":", js)), 6, kljuc)


if __name__ == "__main__":
    unittest.main()
