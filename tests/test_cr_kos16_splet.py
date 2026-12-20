"""CodeRabbit kos 16 (splet): ui/splet.js vNaslov - neveljaven naslov z uporabniskim delom (geslom) ne sme k iskalniku."""
import json
import os
import shutil
import subprocess
import unittest

KOREN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DDG = "https://duckduckgo.com/?q="


def v_naslov(nizi):
    js = open(os.path.join(KOREN, "ui", "splet.js"), encoding="utf-8").read()
    a, c = js.index("var KONCNICE_NE_DOMENE"), js.index("function crka(")
    skripta = ("var S = {iskalnik: 'duckduckgo'}; var ISKALNIKI = {duckduckgo: " + json.dumps(DDG) + "};\n"
               + js[a:c] + "\nconsole.log(JSON.stringify(" + json.dumps(nizi) + ".map(vNaslov)));")
    izid = subprocess.run([shutil.which("node"), "-e", skripta], capture_output=True, text=True, check=True)
    return dict(zip(nizi, json.loads(izid.stdout)))


@unittest.skipUnless(shutil.which("node"), "ni node")
class TestPoverilniceNeGrejoIskalniku(unittest.TestCase):
    def test_neveljaven_naslov_z_geslom_se_zavrne(self):
        izid = v_naslov(["https://alice:geslo@example.com:65536/", "http://admin:geslo@-x.si/",
                         "admin:geslo@192.168.1.1:0", "ftp://u:p@primer.si:99999",
                         "https://alice:geslo@example.com:99999 /pot"])
        for niz, url in izid.items():
            with self.subTest(niz=niz):
                self.assertEqual(url, "")
                self.assertNotIn("geslo", url)

    def test_veljavno_ostane_enako(self):
        izid = v_naslov(["https://alice:geslo@example.com:8443/", "admin:geslo@192.168.1.1/", "safeer.si",
                         "ime@posta.si", "mailto:a@b.si", "?alice:geslo@example.com:65536", "vreme ljubljana"])
        self.assertEqual(izid["https://alice:geslo@example.com:8443/"], "https://alice:geslo@example.com:8443/")
        self.assertEqual(izid["admin:geslo@192.168.1.1/"], "http://admin:geslo@192.168.1.1/")
        self.assertEqual(izid["safeer.si"], "https://safeer.si")
        for niz in ("ime@posta.si", "mailto:a@b.si", "?alice:geslo@example.com:65536", "vreme ljubljana"):
            with self.subTest(niz=niz):
                self.assertTrue(izid[niz].startswith(DDG), izid[niz])

    def test_uporabnik_brez_gesla_ostane_iskanje(self):
        izid = v_naslov(["ssh://git@github.com/x", "smb://user@nas/share", "ftp://anonymous@ftp.x.si",
                         "kontakt:ana@x.si pomoc", "a:b@c d"])
        for niz, url in izid.items():
            with self.subTest(niz=niz):
                self.assertTrue(url.startswith(DDG), url)


class TestPythonEnakoKotJs(unittest.TestCase):
    """core/config.naslov_ali_iskanje (glavna naslovna vrstica) uporablja isto pravilo kot ui/splet.js."""
    NIZI = ["https://alice:geslo@example.com:65536/", "http://admin:geslo@-x.si/", "admin:geslo@192.168.1.1:0",
            "ftp://u:p@primer.si:99999", "https://alice:geslo@example.com:99999 /pot", "https://alice:geslo@example.com:8443/", "admin:geslo@192.168.1.1/",
            "ssh://git@github.com/x", "ime@posta.si", "mailto:a@b.si", "sip:a:b@c.si",
            "?alice:geslo@example.com:65536", "vreme ljubljana", "safeer.si", "ime:@/", "kontakt:ana@x.si pomoc", "a:b@c d"]

    def test_geslo_ne_gre_k_iskalniku(self):
        import sys
        sys.path.insert(0, os.path.join(KOREN, "core"))
        from config import naslov_ali_iskanje
        for niz in self.NIZI[:5]:
            with self.subTest(niz=niz):
                self.assertEqual(naslov_ali_iskanje(niz, DDG), "")

    @unittest.skipUnless(shutil.which("node"), "ni node")
    def test_enako_kot_js(self):
        import sys
        sys.path.insert(0, os.path.join(KOREN, "core"))
        from config import naslov_ali_iskanje
        js = v_naslov(self.NIZI)
        for niz in self.NIZI:
            with self.subTest(niz=niz):
                self.assertEqual(naslov_ali_iskanje(niz, DDG), js[niz].replace("%20", "+"))


if __name__ == "__main__":
    unittest.main()
