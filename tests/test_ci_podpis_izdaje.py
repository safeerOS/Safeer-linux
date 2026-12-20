"""Lina posodobi Safeer OS z GitHuba samo, ce ima izdaja SHA256SUMS.sig (Ed25519, kljuc izdaj Safeer). Tok podpisa v tem
repozitoriju do 19. 12. 2026 ni obstajal, zato Lina ni namestila nobene izdaje (»Izdaja ni podpisana s kljucem Safeer«)."""
import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest

import yaml

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POT = os.path.join(KOREN, ".github", "workflows", "podpis-izdaje.yml")
# SHA-256 oblike DER javnega kljuca izdaj (enako JAVNI_KLJUC_IZDAJ v Lini, src/lib/lina/posodobitev.server.ts)
ODTIS = "a3ae3bcb5b6de559199ee5212bf04d9b25c9e45ea499b635f7869821971a0b56"


class PodpisIzdaje(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.isfile(POT), "manjka .github/workflows/podpis-izdaje.yml: izdaje ostanejo nepodpisane")
        with open(POT, encoding="utf-8") as f:
            self.besedilo = f.read()
        self.potek = yaml.safe_load(self.besedilo)

    def test_tece_ob_objavi_in_v_okolju_s_kljucem(self):
        na = self.potek[True]  # YAML 1.1: kljuc »on« se prebere kot True
        self.assertEqual(na["release"]["types"], ["published"])
        posel = self.potek["jobs"]["podpis"]
        self.assertEqual(posel["environment"], "podpis-izdaj")
        self.assertEqual(posel["if"], "startsWith(github.event.release.tag_name || inputs.oznaka, 'v')")
        self.assertEqual(self.potek["env"]["ODTIS_KLJUCA"], ODTIS)

    def test_brez_kode_repozitorija_in_tujih_akcij(self):
        # v poslu s kljucem ne tece koda iz repozitorija
        koraki = self.potek["jobs"]["podpis"]["steps"]
        self.assertFalse([k for k in koraki if "uses" in k])
        self.assertIn("sha256sum --check --strict SHA256SUMS", self.besedilo)
        self.assertIn("openssl pkeyutl -sign -rawin", self.besedilo)
        self.assertIn('gh release upload "$OZNAKA" "$IZDAJA/SHA256SUMS.sig"', self.besedilo)


class VsotePokrijejoPakete(unittest.TestCase):
    """Korak vsot tece zares (bash): paket zunaj SHA256SUMS ustavi podpis (pregled 1.0.147: .flatpak ni bil preverjen)."""

    def setUp(self):
        with open(POT, encoding="utf-8") as f:
            koraki = yaml.safe_load(f)["jobs"]["podpis"]["steps"]
        self.ukaz = [k for k in koraki if k.get("name", "").startswith("Vsote pokrijejo")][0]["run"]
        if not (shutil.which("bash") and shutil.which("sha256sum")):
            self.skipTest("ni bash ali sha256sum")

    def _pozeni(self, datoteke, v_vsotah):
        with tempfile.TemporaryDirectory() as mapa:
            for ime in datoteke:
                with open(os.path.join(mapa, ime), "wb") as f:
                    f.write(ime.encode())
            with open(os.path.join(mapa, "SHA256SUMS"), "w", encoding="utf-8") as f:
                for ime in v_vsotah:
                    f.write("%s  %s\n" % (hashlib.sha256(ime.encode()).hexdigest(), ime))
            return subprocess.run(["bash", "-c", self.ukaz], env={"PATH": os.environ["PATH"], "IZDAJA": mapa},
                                  capture_output=True, text=True, timeout=30)

    def test_vsi_paketi_v_vsotah_gre_skozi(self):
        d = ["a_1_amd64.deb", "A-1-x86_64.flatpak"]
        r = self._pozeni(d, d)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_paket_zunaj_vsot_ustavi(self):
        for manjka in ("A-1-x86_64.flatpak", "A-1-x86_64.AppImage", "a.apk", "a.exe", "b_1_amd64.deb"):
            with self.subTest(manjka):
                r = self._pozeni(["a_1_amd64.deb", manjka], ["a_1_amd64.deb"])
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("ni v SHA256SUMS natanko enkrat", r.stdout + r.stderr)

    def test_druga_priloga_ni_obvezna_in_brez_paketov_ustavi(self):
        r = self._pozeni(["a_1_amd64.deb", "opombe.txt"], ["a_1_amd64.deb"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotEqual(self._pozeni(["opombe.txt"], []).returncode, 0)

    def test_dvojni_vnos_ali_spremenjen_paket_ustavi(self):
        self.assertNotEqual(self._pozeni(["a_1_amd64.deb"], ["a_1_amd64.deb", "a_1_amd64.deb"]).returncode, 0)
        with tempfile.TemporaryDirectory() as mapa:
            with open(os.path.join(mapa, "a.flatpak"), "wb") as f:
                f.write(b"drugo")
            with open(os.path.join(mapa, "SHA256SUMS"), "w", encoding="utf-8") as f:
                f.write("%s  a.flatpak\n" % hashlib.sha256(b"prvo").hexdigest())
            r = subprocess.run(["bash", "-c", self.ukaz], env={"PATH": os.environ["PATH"], "IZDAJA": mapa},
                               capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r.returncode, 0)


class NalaganjeNePobriseVeljavnegaPodpisa(unittest.TestCase):
    """gh release upload --clobber za hip zbriše ze objavljen SHA256SUMS.sig. Ce podpis ze velja, korak ne nalaga."""

    def setUp(self):
        with open(POT, encoding="utf-8") as f:
            koraki = yaml.safe_load(f)["jobs"]["podpis"]["steps"]
        self.ukaz = [k for k in koraki if k.get("name") == "Nalaganje SHA256SUMS.sig"][0]["run"]
        if not shutil.which("bash"):
            self.skipTest("ni bash")

    def _pozeni(self, obstojeci, veljaven, dolzina=64):
        with tempfile.TemporaryDirectory() as root:
            bin_dir = os.path.join(root, "bin")
            os.mkdir(bin_dir)
            log = os.path.join(root, "klici.log")
            gh = os.path.join(bin_dir, "gh")
            with open(gh, "w", encoding="utf-8") as f:
                f.write(
                    "#!/bin/sh\n"
                    "printf '%s\\n' \"$*\" >> \"$KLICI\"\n"
                    "if [ \"$1 $2\" = \"release download\" ]; then\n"
                    "  if [ \"$OBSTOJECI\" = 1 ]; then\n"
                    "    : > \"$RUNNER_TEMP/star-sig/SHA256SUMS.sig\"\n"
                    "    i=0\n"
                    "    while [ \"$i\" -lt \"$DOLZINA\" ]; do printf x >> \"$RUNNER_TEMP/star-sig/SHA256SUMS.sig\"; i=$((i+1)); done\n"
                    "    exit 0\n"
                    "  fi\n"
                    "  exit 1\n"
                    "fi\n"
                    "if [ \"$1 $2\" = \"release upload\" ]; then exit 0; fi\n"
                    "exit 1\n"
                )
            openssl = os.path.join(bin_dir, "openssl")
            with open(openssl, "w", encoding="utf-8") as f:
                f.write(
                    "#!/bin/sh\n"
                    "printf '%s\\n' \"$*\" >> \"$KLICI\"\n"
                    "if [ \"$VELJAVEN\" = 1 ]; then exit 0; fi\n"
                    "exit 1\n"
                )
            os.chmod(gh, 0o755)
            os.chmod(openssl, 0o755)
            izdaja = os.path.join(root, "izdaja")
            os.mkdir(izdaja)
            with open(os.path.join(izdaja, "SHA256SUMS"), "w", encoding="utf-8") as f:
                f.write("vsota\n")
            with open(os.path.join(izdaja, "SHA256SUMS.sig"), "wb") as f:
                f.write(b"N" * 64)
            runner = os.path.join(root, "runner")
            os.mkdir(runner)
            with open(os.path.join(runner, "javni.pem"), "w", encoding="utf-8") as f:
                f.write("pem\n")
            r = subprocess.run(
                ["bash", "-c", self.ukaz],
                env={
                    "PATH": bin_dir + os.pathsep + "/usr/bin:/bin",
                    "KLICI": log,
                    "OBSTOJECI": "1" if obstojeci else "0",
                    "VELJAVEN": "1" if veljaven else "0",
                    "DOLZINA": str(dolzina),
                    "RUNNER_TEMP": runner,
                    "OZNAKA": "v1.0.147",
                    "IZDAJA": izdaja,
                },
                capture_output=True, text=True, timeout=30)
            with open(log, encoding="utf-8") as f:
                klici = f.read()
            return r, klici

    def test_veljaven_podpis_se_ne_naloze_znova(self):
        r, klici = self._pozeni(obstojeci=True, veljaven=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("podpis ze velja", r.stdout)
        self.assertNotIn("release upload", klici)

    def test_neveljaven_ali_manjkajoc_podpis_se_nadomesti(self):
        for obstojeci, veljaven, dolzina in ((False, False, 64), (True, False, 64), (True, True, 3)):
            with self.subTest(obstojeci=obstojeci, veljaven=veljaven, dolzina=dolzina):
                r, klici = self._pozeni(obstojeci, veljaven, dolzina)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr + klici)
                self.assertIn("release upload v1.0.147", klici)
                self.assertIn("--clobber", klici)


if __name__ == "__main__":
    unittest.main()
