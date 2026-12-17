"""Odjemalec povezave Safeer OS -> Lina, pogodba v1 (ODLOCITVE 17. 12. 2026; lastnik: »povezavo, prek katere Safeer OS
govori z Lino lahko nsredis ce uporabnik nima namescene line se uporabi sedanja rešitev«). Lazni streznik Line v zacasni
mapi XDG_RUNTIME_DIR."""
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

from core import lina_povezava as lp


class _Streznik:
    """Lazen streznik Line: prvi ukaz prebere in vrne odgovor(zahteva) ali nic; prazne povezave (preverba) preskoci."""

    def __init__(self, pot, odgovor):
        self.prejeto, self.povezav = [], 0
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.bind(pot)
        os.chmod(pot, 0o600)
        self.s.listen(1)
        self.odgovor = odgovor
        self.nit = threading.Thread(target=self._tek, daemon=True)
        self.nit.start()

    def _tek(self):
        while self._ena() is False:
            pass

    def _ena(self):
        try:
            c, _ = self.s.accept()
        except OSError:
            return None
        self.povezav += 1
        with c:
            podatki = b""
            while not podatki.endswith(b"\n"):
                kos = c.recv(4096)
                if not kos:
                    break
                podatki += kos
            if not podatki:
                return False
            zahteva = json.loads(podatki)
            self.prejeto.append(zahteva)
            o = self.odgovor(zahteva)
            if o is not None:
                c.sendall((o if isinstance(o, bytes) else json.dumps(o).encode()) + b"\n")
        return True

    def zapri(self):
        self.s.close()


def _ok(z):
    return {"v": 1, "id": z["id"], "ok": True, "koda": "ok", "besedilo": "Luč v dnevni sobi je prižgana.",
            "potrebna_potrditev": False}


class Povezava(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": self.tmp.name})
        p.start()
        self.addCleanup(p.stop)
        self.mapa = os.path.join(self.tmp.name, "lina")
        self.pot = os.path.join(self.mapa, "ukazi.sock")

    def _streznik(self, odgovor=_ok, dovoljenja=0o700):
        os.mkdir(self.mapa, dovoljenja)
        os.chmod(self.mapa, dovoljenja)
        s = _Streznik(self.pot, odgovor)
        self.addCleanup(s.zapri)
        return s

    def test_brez_line_ni_line_in_ni_na_voljo(self):
        self.assertFalse(lp.na_voljo())
        self.assertEqual(lp.poslji("prizgi luc", "glas", "sl")["koda"], "ni_line")

    def test_brez_xdg_runtime_dir(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(lp.na_voljo())
            self.assertEqual(lp.poslji("prizgi luc", "glas", "sl")["koda"], "ni_line")

    def test_uspeh(self):
        s = self._streznik()
        self.assertTrue(lp.na_voljo())
        r = lp.poslji("  prižgi luč v dnevni sobi ", "glas", "sl")
        self.assertEqual(r, {"ok": True, "koda": "ok", "besedilo": "Luč v dnevni sobi je prižgana.",
                             "potrebna_potrditev": False})
        z = s.prejeto[0]
        self.assertEqual({k: z[k] for k in ("v", "vrsta", "besedilo", "vir", "jezik")},
                         {"v": 1, "vrsta": "ukaz", "besedilo": "prižgi luč v dnevni sobi", "vir": "glas", "jezik": "sl"})
        self.assertRegex(z["id"], r"^[A-Za-z0-9_-]{1,64}$")

    def test_tuj_jezik_je_en(self):
        s = self._streznik()
        lp.poslji("turn on the light", "tipkovnica", "de")
        self.assertEqual(s.prejeto[0]["jezik"], "en")

    def test_caka_potrditev(self):
        self._streznik(lambda z: {"v": 1, "id": z["id"], "ok": False, "koda": "caka_potrditev",
                                  "besedilo": "Potrdi v Lini", "potrebna_potrditev": True})
        r = lp.poslji("odkleni vrata", "glas", "sl")
        self.assertEqual((r["ok"], r["koda"], r["potrebna_potrditev"]), (False, "caka_potrditev", True))

    def test_predolgo_se_ne_reze_in_ne_poslje(self):
        # Skupni vektorji v1: 2001 znakov = neveljavno; 2000 stiribajtnih znakov preseze 8192 bajtov vrstice = prevelik.
        s = self._streznik()
        self.assertEqual(lp.poslji("a" * 2001, "glas", "sl")["koda"], "neveljavno")
        with mock.patch.object(lp, "NAJVEC_ZAHTEVA", 200):
            self.assertEqual(lp.poslji("ž" * 100, "glas", "sl")["koda"], "prevelik")
        self.assertEqual(s.povezav, 0)

    def test_2000_stiribajtnih_znakov_je_pod_8192_bajti(self):
        # UTF-8 brez \u ubezanja: 2000 x 4 B + ovojnica < 8192, torej streznik tega ne sme zavrniti kot prevelik.
        s = self._streznik()
        self.assertTrue(lp.poslji("😀" * 2000, "glas", "sl")["ok"])
        self.assertEqual(s.prejeto[0]["besedilo"], "😀" * 2000)

    def test_2000_znakov_in_1001_emoji_sta_veljavna(self):
        s = self._streznik()
        self.assertTrue(lp.poslji("š" * 2000, "glas", "sl")["ok"])
        self.assertEqual(len(s.prejeto[0]["besedilo"]), 2000)

    def test_neveljavno_se_ne_poslje(self):
        s = self._streznik()
        for b in ("", "   ", "luč\x00", "a\nb", "a\x1bb", "a b"):
            self.assertEqual(lp.poslji(b, "glas", "sl")["koda"], "neveljavno", repr(b))
        self.assertEqual(lp.poslji("luč", "nekaj", "sl")["koda"], "neveljavno")
        self.assertEqual(s.povezav, 0)

    def test_mapa_z_dovoljenji_za_druge_se_ne_uporabi(self):
        s = self._streznik(dovoljenja=0o755)
        self.assertFalse(lp.na_voljo())
        self.assertEqual(lp.poslji("prizgi luc", "glas", "sl")["koda"], "napaka")
        self.assertEqual(s.povezav, 0)

    def test_vticnica_ni_vticnica(self):
        os.mkdir(self.mapa, 0o700)
        with open(self.pot, "w") as f:
            f.write("x")
        self.assertFalse(lp.na_voljo())
        self.assertEqual(lp.poslji("prizgi luc", "glas", "sl")["koda"], "napaka")

    def test_vticnica_brez_poslusalca_je_ni_line(self):
        os.mkdir(self.mapa, 0o700)
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.bind(self.pot)
        s.close()
        self.assertEqual(lp.poslji("prizgi luc", "glas", "sl")["koda"], "ni_line")
        self.assertFalse(lp.na_voljo())      # ostanek po sesutju Line: vrstice »Povej Lini« ni

    def test_drugi_ukaz_med_cakanjem_je_zasedeno(self):
        prejel, spusti = threading.Event(), threading.Event()

        def pocakaj(z):
            prejel.set()
            spusti.wait(5)
            return _ok(z)
        s = self._streznik(pocakaj)
        izidi = []
        nit = threading.Thread(target=lambda: izidi.append(lp.poslji("poslji sporocilo", "tipkovnica", "sl")))
        nit.start()
        self.assertTrue(prejel.wait(5))
        self.assertEqual(lp.poslji("poslji sporocilo", "tipkovnica", "sl")["koda"], "zasedeno")
        spusti.set()
        nit.join(5)
        self.assertEqual(izidi[0]["koda"], "ok")
        self.assertEqual(len(s.prejeto), 1)
        self.assertFalse(lp._v_teku.locked())

    def test_napacen_odgovor_je_napaka(self):
        for odgovor in (lambda z: dict(_ok(z), id="drug"), lambda z: dict(_ok(z), v=2),
                        lambda z: dict(_ok(z), koda="izmisljena"), lambda z: dict(_ok(z), ok="da"),
                        lambda z: dict(_ok(z), besedilo="x" * 4001), lambda z: b"ni json",
                        lambda z: dict(_ok(z), koda=[]), lambda z: dict(_ok(z), koda={}),
                        lambda z: b"[" * 60000,
                        lambda z: None):
            with self.subTest():
                tmp = tempfile.TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": tmp.name}):
                    os.mkdir(os.path.join(tmp.name, "lina"), 0o700)
                    s = _Streznik(os.path.join(tmp.name, "lina", "ukazi.sock"), odgovor)
                    self.addCleanup(s.zapri)
                    r = lp.poslji("prizgi luc", "glas", "sl")
                self.assertEqual((r["ok"], r["koda"]), (False, "napaka"))

    def test_cas(self):
        dogodek = threading.Event()
        self.addCleanup(dogodek.set)
        self._streznik(lambda z: dogodek.wait(5) and None)
        with mock.patch.object(lp, "CAS_ODGOVORA", 0.3):
            self.assertEqual(lp.poslji("prizgi luc", "glas", "sl")["koda"], "cas")

    def test_tuj_lastnik_streznika(self):
        self._streznik()
        with mock.patch.object(lp.os, "getuid", return_value=os.getuid() + 1):
            self.assertFalse(lp.na_voljo())
            self.assertEqual(lp.poslji("prizgi luc", "glas", "sl")["koda"], "napaka")


VEKTORJI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "lina_povezava_vektorji.json")


def _vektorji_besedila():
    """Vektorji streznika (Lina, safeerOS/Lina 20d16060, src/lib/lina/povezava-os.vektorji.json), pri katerih izid
    doloci samo besedilo: ostala polja (v, vrsta, vir, jezik, id) so taka, kot jih odjemalec sestavi sam."""
    import re
    with open(VEKTORJI, encoding="utf-8") as f:
        vektorji = json.load(f)
    izbrani = []
    for x in vektorji:
        if x.get("priprava") or not isinstance(x.get("zahteva"), str):
            continue
        try:
            z = json.loads(x["zahteva"])
        except ValueError:
            continue
        if not (isinstance(z, dict) and z.get("v") == 1 and z.get("vrsta") == "ukaz" and isinstance(z.get("besedilo"), str)
                and z.get("vir") in ("glas", "tipkovnica") and z.get("jezik") in ("sl", "en")
                and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", str(z.get("id", "x")))):
            continue
        izbrani.append((x["ime"], z, x["pricakovano"]))
    return izbrani


class Vektorji(unittest.TestCase):
    """Odjemalec in streznik Line se pri istem besedilu ne smeta razlikovati: kar streznik zavrne (neveljavno,
    prevelik), odjemalec zavrne sam z isto kodo; kar streznik sprejme, odjemalec poslje nespremenjeno."""

    def test_odjemalec_kot_streznik(self):
        izbrani = _vektorji_besedila()
        self.assertGreaterEqual(len(izbrani), 10)
        for ime, z, pricakovano in izbrani:
            with self.subTest(ime):
                tmp = tempfile.TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": tmp.name}):
                    os.mkdir(os.path.join(tmp.name, "lina"), 0o700)
                    s = _Streznik(os.path.join(tmp.name, "lina", "ukazi.sock"), lambda q, p=pricakovano: dict(
                        p, v=1, id=q["id"], besedilo=""))
                    self.addCleanup(s.zapri)
                    r = lp.poslji(z["besedilo"], z["vir"], z["jezik"])
                if pricakovano["koda"] in ("neveljavno", "prevelik"):
                    self.assertEqual(r["koda"], pricakovano["koda"])
                    self.assertEqual(s.povezav, 0, "zavrnjeno besedilo ne sme do Line")
                else:
                    self.assertEqual(s.prejeto[0]["besedilo"], z["besedilo"].strip())
                    self.assertEqual((r["ok"], r["koda"], r["potrebna_potrditev"]),
                                     (pricakovano["ok"], pricakovano["koda"], pricakovano["potrebna_potrditev"]))



class VrsticaPovejLini(unittest.TestCase):
    """delovna.js: ukaz gre Lini le po izrecni izbiri in samo enkrat naenkrat."""

    def setUp(self):
        koren = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(koren, "assets", "os", "delovna.js"), encoding="utf-8") as f:
            self.js = f.read()

    def test_miska_je_ne_izbere_za_enter(self):
        self.assertIn('if (v.vrsta !== "lina") b.addEventListener("mouseenter"', self.js)
        self.assertEqual(self.js.count('b.addEventListener("mouseenter", function () { I.izbran'), 1)

    @unittest.skipUnless(shutil.which("node"), "node ni namescen")
    def test_dvojni_klik_poslje_enkrat(self):
        a = self.js.index("  function povejLini(")
        koda = """
var I = {}, klici = 0, sprosti, obvestila = [];
function t(k) { return k; }
function obvesti(b) { obvestila.push(b); }
function klic() { klici++; return new Promise(function (ok, ne) { sprosti = klici === 1 ? ok : ne; }); }
""" + self.js[a:self.js.index("  /* Vsebina iz kataloga", a)] + """
var assert = require("assert");
(async function () {
  povejLini("x", false); povejLini("x", false);
  assert.strictEqual(klici, 1);
  assert.strictEqual(obvestila[obvestila.length - 1], "linaZasedena");
  sprosti({ ok: true, koda: "ok", besedilo: "Narejeno" });
  await new Promise(setImmediate);
  assert.ok(obvestila.indexOf("Narejeno") >= 0);
  povejLini("x", false); assert.strictEqual(klici, 2);
  sprosti(new Error("most")); await new Promise(setImmediate);
  assert.strictEqual(obvestila[obvestila.length - 1], "linaBrezOdgovora");
  povejLini("x", false); assert.strictEqual(klici, 3);
})().catch(function (e) { console.error(e); process.exit(1); });
"""
        subprocess.run(["node", "-e", koda], check=True, timeout=20)

    @unittest.skipUnless(shutil.which("node"), "node ni namescen")
    def test_zastarel_ukaz_se_ne_poslje(self):
        a = self.js.index("  function izberiZadetek(v) {")
        koda = """
var polje = { value: "ugasni luc" }, poslano = [], iskano = [];
function $() { return polje; }
function zapomniIzbiro() {}
function skrijZadetke() {}
function isci(q) { iskano.push(q); }
function povejLini(q) { poslano.push(q); }
""" + self.js[a:self.js.index('    else if (v.vrsta === "spletNaslov")', a)] + """
}
var assert = require("assert");
izberiZadetek({ vrsta: "lina", q: "prizgi luc" });
assert.deepStrictEqual([poslano, iskano], [[], ["ugasni luc"]]);
izberiZadetek({ vrsta: "lina", q: "ugasni luc" });
assert.deepStrictEqual(poslano, ["ugasni luc"]);
"""
        subprocess.run(["node", "-e", koda], check=True, timeout=20)


if __name__ == "__main__":
    unittest.main()
