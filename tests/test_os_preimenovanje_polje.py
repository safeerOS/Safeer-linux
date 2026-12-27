"""Safeer OS, Naprave: polje za ime (assets/os/os.js, narisiSeznamNaprav) prezivi osvezitev seznama in napako.

Seznam se osvezi tudi sam (povezava, iskanje); prej je polje zgradil na novo in vpisano besedilo se je izgubilo."""
import json
import os
import shutil
import subprocess
import unittest

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

OGRODJE = r"""
const vir = require('fs').readFileSync(process.argv[1], 'utf8');
const kos = vir.slice(vir.indexOf('  var preimenujem = null;'), vir.indexOf('  // ------------------------------------------------------------------ stanje sistema'));
let aktiven = null;
function element(oznaka) {
  const e = { oznaka, otroci: [], dataset: {}, na: {}, value: '', selectionStart: 0, selectionEnd: 0, disabled: false,
    addEventListener(d, f) { e.na[d] = f; }, appendChild(o) { e.otroci.push(o); return o; },
    focus() { aktiven = e; }, contains(o) { return e === o || e.vsi().indexOf(o) >= 0; }, select() { e.selectionStart = 0; e.selectionEnd = e.value.length; },
    setSelectionRange(a, b) { e.selectionStart = a; e.selectionEnd = b; },
    querySelectorAll(s) { return e.vsi().filter(function (o) { return s.indexOf(o.oznaka) === 0; }); },
    querySelector(s) { return e.querySelectorAll(s)[0] || (/^(b|small)$/.test(s) ? element(s) : null); },
    vsi() { return e.otroci.reduce(function (a, o) { return a.concat([o], o.vsi()); }, []); } };
  Object.defineProperty(e, 'innerHTML', { set(h) {
    e.otroci = (h.match(/<(input|button)/g) || []).map(function (m) { const o = element(m.slice(1)); o.parentNode = e; return o; }); if (!h) aktiven = null; } });
  return e;
}
const po = {}, $ = function (id) { return po[id] || (po[id] = element('ul')); };
const document = { get activeElement() { return aktiven; } };
const S = {}, el = element, svg = function () { return ''; }, ikonaNaprave = svg, t = function (k) { return k; };
const nalozNaprave = function () {}, obvestila = [], obvesti = function (b) { obvestila.push(b); };
const fokusPrvegaV = function () {}, SafeerIskanje = { oceni(b, i) { return String(b || '').indexOf(i) >= 0 ? 1 : 0; } }, setTimeout = function (f) { f(); };
let izidImena = { ok: false, koda: '' }, cakajoci = null;
const klic = function (m) { return { then(f) { if (cakajoci && m !== 'vseNaprave') { cakajoci.push(f); return; } f(m === 'vseNaprave' ? [{ id: 'n-a', ime: 'lina' }, { id: 'n-b', ime: 'TV' }] : izidImena); } }; };
eval(kos + `
  const ul = $('seznamNaprav'), vnos = function () { return ul.querySelector('input'); }, izid = {};
  const slika = function () { const v = vnos(); return v && [v.value, v.selectionStart, v.selectionEnd, aktiven === v]; };
  preimenujem = 'n-a'; narisiSeznamNaprav(true); izid.odprto = slika();
  vnos().value = 'toshiba'; vnos().setSelectionRange(3, 3); narisiSeznamNaprav(true); izid.osvezeno = slika();
  aktiven = null; narisiSeznamNaprav(true); izid.brezFokusa = slika();
  ul.querySelectorAll('button')[0].focus(); shraniIme('n-a', 'toshiba'); izid.napaka = slika();
  preimenujem = 'n-b'; narisiSeznamNaprav(true); izid.druga = slika();
  const preklici = function () { return vnos().parentNode.querySelectorAll('button')[1]; };
  preklici().focus(); narisiSeznamNaprav(true); izid.preklici = aktiven === preklici();
  vnos().value = 'Osnutek'; S.napraveIskanje = 'lina'; narisiSeznamNaprav(true); izid.skrito = slika();
  S.napraveIskanje = ''; narisiSeznamNaprav(true); izid.spet = slika();
  preimenujem = null; narisiSeznamNaprav(true); preimenujem = 'n-b'; narisiSeznamNaprav(true); izid.poPreklicu = slika();
  cakajoci = []; shraniIme('n-a', 'toshiba'); vnos().value = 'Dnevna'; cakajoci[0]({ ok: true }); izid.dirka = slika();
  shraniIme('n-b', 'Dnevna'); vnos().value = 'Dnevna soba'; cakajoci[1]({ ok: true }); izid.pisanje = slika();
  cakajoci = null; obvestila.length = 1; vnos().value = 'x';
  izidImena = { ok: true }; shraniIme('n-b', 'x'); izid.shranjeno = slika(); izid.obvestila = obvestila;
  console.log(JSON.stringify(izid));`);
"""


@unittest.skipUnless(shutil.which("node"), "node ni namescen")
class PoljeZaIme(unittest.TestCase):
    def test_osvezitev_in_napaka_ohranita_vpisano(self):
        r = subprocess.run([shutil.which("node"), "-e", OGRODJE, os.path.join(KOREN, "assets", "os", "os.js")],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        i = json.loads(r.stdout)
        self.assertEqual(i["odprto"], ["lina", 0, 4, True])
        self.assertEqual(i["osvezeno"], ["toshiba", 3, 3, True])
        self.assertEqual((i["brezFokusa"][0], i["brezFokusa"][3]), ("toshiba", False), "osvezitev ne krade fokusa")
        self.assertEqual((i["napaka"][0], i["napaka"][3]), ("toshiba", True), "po napaki ostane polje, fokus je v njem")
        self.assertEqual(i["dirka"][0], "Dnevna", "odgovor za drugo napravo ne zapre tega polja")
        self.assertEqual(i["pisanje"][0], "Dnevna soba", "besedilo, vpisano po shranjevanju, ostane")
        self.assertTrue(i["preklici"], "Enter po osvezitvi ne sme shraniti, ce je bil fokus na »Preklici«")
        self.assertIsNone(i["skrito"])
        self.assertEqual((i["spet"][0], i["spet"][3]), ("Osnutek", False), "iskanje vrstico skrije, osnutek ostane")
        self.assertEqual(i["poPreklicu"][0], "TV", "preklican osnutek se ne vrne")
        self.assertEqual(i["druga"], ["TV", 0, 2, True])
        self.assertIsNone(i["shranjeno"])
        self.assertEqual(i["obvestila"], ["napPreimenovanje", "preimenovano"])


if __name__ == "__main__":
    unittest.main()
