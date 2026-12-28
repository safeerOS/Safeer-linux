"""Gumb »Odstrani« je v vrstici vsake druge naprave (lastnik, 28. 12. 2026), ne sele na plosci po kliku."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

import test_link_stran_dogodki as STRAN

# Lazni DOM iz osnovnega ogrodja poslusalcev ne hrani; tu jih, da preizkus lahko pritisne gumb v vrstici.
OGRODJE = STRAN.OGRODJE.replace(
    "addEventListener() {}, removeEventListener() {}, setAttribute() {}",
    "addEventListener(tip, f) { (stor.__p[tip] = stor.__p[tip] || []).push(f); }, removeEventListener() {}, "
    "setAttribute(k, v) { stor.__a[k] = String(v); }",
).replace("removeAttribute() {},", "removeAttribute(k) { delete stor.__a[k]; },",
).replace("const stor = { id: id,", "const stor = { __p: {}, __a: {}, id: id,"
).replace("getAttribute() { return null; }", "getAttribute(k) { return k in stor.__a ? stor.__a[k] : null; }"
).replace("addEventListener() {}, removeEventListener() {},\n  createElement()",
          "addEventListener(t, f) { this.__sl = this.__sl || {}; (this.__sl[t] = this.__sl[t] || []).push(f); }, removeEventListener() {},\n  createElement()"
).replace("focus() { fokus = id; }", "focus() { fokus = id; document.activeElement = stor; }"
).replace("setTimeout(f) { if (okno.__takoj) f(); return 0; }, clearTimeout() {},",
          "setTimeout(f, ms) { if (okno.__takoj) f(); ure.push([f, ms]); return ure.length; }, "
          "clearTimeout(i) { if (i) ure[i - 1] = [null, 0]; },").replace(
    "  if (korak[0] === '__nastavi') el(korak[1])[korak[2]] = korak[3];",
    "  if (korak[0] === '__nastavi') el(korak[1])[korak[2]] = korak[3];\n"
    "  else if (korak[0] === '__fokus') gumbi()[korak[1]].focus();\n"
    "  else if (korak[0] === '__drugam') el('drugam').focus();\n"
    "  else if (korak[0] === '__ure') ure.filter(u => u[1] === 10000).forEach(u => u[0]());\n"
    "  else if (korak[0] === '__keyup') ((document.__sl || {}).keyup || []).forEach(f => f({}));\n"
    "  else if (korak[0] === '__cas') vm.runInContext('Date.now = function () { return ' + korak[1] + '; }', okno);\n"
    "  else if (korak[0] === '__vrstica') { const g = gumbi()[korak[1]]; "
    "(g.__p.click || []).forEach(f => f({ stopPropagation() { ustavljeno.push('click'); }, preventDefault() {} })); }\n"
    "  else if (korak[0] === '__tipka') { const g = gumbi()[korak[1]]; (g.__p.keydown || []).forEach(f => f({ key: korak[3] || 'Enter', "
    "repeat: korak[2], stopPropagation() { ustavljeno.push('keydown'); }, preventDefault() { preprecene.push(korak[2]); } })); }",
).replace(
    "const slike = [];",
    "const ustavljeno = [], preprecene = [], ure = [];\nfunction gumbi() { return el('seznamNaprav').children.map(li => li.children.find(o => "
    "String(o.className).indexOf('odstraniVrstica') >= 0)).filter(Boolean); }\nconst slike = [];",
).replace(
    "    seznani() { klici.push(['nova koda']); },",
    "    stanje() { return JSON.stringify(okno.__safeerStanje || {}); },\n"
    "    zacniVabilo() { klici.push(['zacniVabilo']); }, prekiniVabilo() { klici.push(['prekiniVabilo']); },\n"
    "    seznani() { klici.push(['nova koda']); },",
).replace(
    "  else if (korak[0] === '__vrstica')",
    "  else if (korak[0] === '__program') okno.__safeerStanje = korak[1];\n  else if (korak[0] === '__vrstica')",
).replace("slika.fokus = fokus;", "slika.gumbi = gumbi().map(g => String(g.textContent)); "
    "slika.oznake = gumbi().map(g => String(g.__a['aria-label'] || '')); slika.ustavljeno = ustavljeno.slice(); "
    "slika.preprecene = preprecene.slice(); "
    "slika.vloge = el('seznamNaprav').children.filter(li => li.children.some(o => String(o.className).indexOf('odstraniVrstica') >= 0))"
    ".map(li => [li.__a.role || '', li.children[1].__a.role || '']); slika.qr = String(el('vabiloQr').textContent || ''); "
    "slika.pin = String(el('vabiloPin').textContent || ''); "
    "slika.aktivni = document.activeElement && document.activeElement.getAttribute ? "
    "document.activeElement.getAttribute('data-fokus') : null; "
    "slika.naNovem = gumbi().findIndex(g => !!document.activeElement && g.__p === document.activeElement.__p); slika.fokus = fokus;")


def _stran(koraki):
    izid = subprocess.run([shutil.which("node"), "-e", OGRODJE, STRAN.STRAN, json.dumps(koraki)],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    if izid.returncode != 0:
        raise AssertionError("stran se ni izvedla: " + izid.stderr[-1500:])
    podatki = json.loads(izid.stdout)
    if podatki.get("ogrodje") or podatki["napake"]:
        raise AssertionError(podatki.get("ogrodje") or podatki["napake"][0][:1500])
    return podatki["slike"]


@unittest.skipUnless(shutil.which("node"), "ni node")
class GumbOdstraniVVrstici(unittest.TestCase):
    def test_vsaka_druga_naprava_ima_gumb(self):
        s = _stran([["__most", {}], ["naprave", STRAN.NAPRAVE]])
        # dve povezani in ena nedosegljiva; »ta naprava« in sredisce gumba nimata
        self.assertEqual(len(s[0]["gumbi"]), 3, s[0]["gumbi"])

    def test_prvi_pritisk_vprasa_drugi_odstrani(self):
        s = _stran([["__most", {}], ["naprave", STRAN.NAPRAVE], ["__cas", 1000], ["__vrstica", 0], ["__cas", 2000],
                    ["__vrstica", 0]])
        self.assertEqual(s[2]["klici"], [], "prvi pritisk samo vprasa")
        self.assertIn("Telefon", s[2]["gumbi"][0])
        self.assertEqual(s[4]["klici"], [["odstrani", "n-tel"]])

    def test_potrditev_prezivi_ponovni_izris(self):
        s = _stran([["__most", {}], ["naprave", STRAN.NAPRAVE], ["__cas", 1000], ["__vrstica", 0],
                    ["naprave", STRAN.NAPRAVE], ["__cas", 2000], ["__vrstica", 0]])
        self.assertEqual(s[-1]["klici"], [["odstrani", "n-tel"]])

    def test_pritisk_na_drugo_napravo_ne_odstrani(self):
        s = _stran([["__most", {}], ["naprave", STRAN.NAPRAVE], ["__vrstica", 0], ["__vrstica", 1]])
        self.assertEqual(s[2]["klici"], [])

    def test_po_odjavi_stran_prebere_stanje_in_zapre_povabilo(self):
        """Prej je stran po odjavi obdrzala sredisce in clanstvo: povabilo je padlo, kode (QR in 6-mestne) ni bilo."""
        clan = {"znan": True, "vKrogu": True, "control": True, "id": "n-jaz", "povezan": True,
                "hub": "wss://127.0.0.1:8990/cast/ws"}
        odjavljen = {"znan": False, "control": True, "id": "n-jaz", "hub": ""}
        s = _stran([["__most", {}], ["__program", clan], ["stanje", None], ["__program", odjavljen],
                    ["pozabljeno", True]])
        self.assertIn("127.0.0.1", s[1]["seznamNaprav"]["vsebina"], "pred odjavo")
        self.assertIn(["zacniVabilo"], s[1]["klici"])
        self.assertNotIn("127.0.0.1", s[3]["seznamNaprav"]["vsebina"], "po odjavi sredisca ni vec")
        self.assertIn(["prekiniVabilo"], s[3]["klici"])

    def test_napaka_na_beli_ploskvi_je_berljiva(self):
        css = (Path(__file__).resolve().parents[1] / "assets" / "link" / "link.css").read_text(encoding="utf-8")
        self.assertIn(".qrOkvir:not(.prazno) { color: #56606b;", css)

    def test_dvoklik_in_drzana_tipka_ne_odstranita(self):
        s = _stran([["__most", {}], ["naprave", STRAN.NAPRAVE], ["__cas", 1000], ["__vrstica", 0], ["__cas", 1150],
                    ["__vrstica", 0], ["__tipka", 0, True], ["__keyup", 0], ["__tipka", 0, False]])
        self.assertEqual(s[-1]["klici"], [])
        self.assertEqual(s[-1]["preprecene"], [True], "samo ponovljena (drzana) tipka se zavrze")

    def test_potrditev_potece(self):
        s = _stran([["__most", {}], ["naprave", STRAN.NAPRAVE], ["__cas", 1000], ["__vrstica", 0], ["__cas", 60000],
                    ["__vrstica", 0]])
        self.assertEqual(s[-1]["klici"], [], "stara potrditev ne velja vec")
        self.assertIn("Telefon", s[-1]["gumbi"][0], "pritisk po poteku znova vprasa")

    def test_vprasa_samo_ena_vrstica(self):
        s = _stran([["__most", {}], ["naprave", STRAN.NAPRAVE], ["__vrstica", 0], ["__vrstica", 1]])
        self.assertNotIn("Telefon", s[-1]["gumbi"][0])
        self.assertIn("Televizor", s[-1]["gumbi"][1])

    def test_po_odjavi_ni_cakajoce_potrditve(self):
        s = _stran([["__most", {}], ["naprave", STRAN.NAPRAVE], ["__cas", 1000], ["__vrstica", 0], ["pozabljeno", True],
                    ["naprave", STRAN.NAPRAVE], ["__cas", 2000], ["__vrstica", 0]])
        self.assertEqual(s[-1]["klici"].count(["odstrani", "n-tel"]), 0)

    def test_gumb_ima_ime_naprave_in_ni_v_gumbu(self):
        s = _stran([["__most", {}], ["naprave", STRAN.NAPRAVE], ["__vrstica", 0], ["__tipka", 1, False]])
        self.assertIn("Televizor", s[1]["oznake"][1])
        self.assertIn("Telefon", s[2]["oznake"][0], "med potrjevanjem oznaka pove vprasanje")
        self.assertEqual(s[1]["vloge"][0], ["", "button"], "vrstica z gumbom sama ni gumb")
        self.assertEqual(s[-1]["ustavljeno"], ["click", "keydown"], "gumb ne sprozi klika vrstice")

    def test_obroc_fokusa_velja_tudi_za_besedilo_vrstice(self):
        css = (Path(__file__).resolve().parents[1] / "assets" / "link" / "link.css").read_text(encoding="utf-8")
        self.assertIn(".seznam li .telo:focus", css)

    def test_ta_racunalnik_nima_gumba(self):
        naprave = [dict(n, jaz=True) for n in STRAN.NAPRAVE]
        s = _stran([["__most", {}], ["naprave", naprave]])
        self.assertEqual(len(s[-1]["gumbi"]), 1, "gumb ima le nedosegljiva naprava, ne ta racunalnik")

    def test_po_odjavi_stara_koda_ne_ostane(self):
        s = _stran([["__most", {}], ["__nastavi", "vabiloQr", "textContent", "STARA"],
                    ["__nastavi", "vabiloPin", "textContent", "123 456"], ["pozabljeno", True]])
        self.assertEqual((s[-1]["qr"], s[-1]["pin"]), ("", ""))

    def test_ponovni_izris_ne_ukrade_fokusa(self):
        s = _stran([["__most", {}], ["naprave", STRAN.NAPRAVE], ["__fokus", 0], ["__vrstica", 0], ["__drugam"],
                    ["naprave", STRAN.NAPRAVE]])
        self.assertIsNone(s[-1]["aktivni"], "fokus je bil drugje in tam ostane")

    def test_ponovni_izris_obnovi_fokus(self):
        s = _stran([["__most", {}], ["naprave", STRAN.NAPRAVE], ["__fokus", 1], ["naprave", STRAN.NAPRAVE]])
        self.assertEqual(s[-1]["aktivni"], "odstrani:n-tv")
        self.assertEqual(s[-1]["naNovem"], 1, "fokus je na na novo narisanem gumbu, ne na starem")

    def test_vprasanje_po_10_s_izgine_tudi_po_izrisu(self):
        s = _stran([["__most", {}], ["naprave", STRAN.NAPRAVE], ["__vrstica", 0], ["naprave", STRAN.NAPRAVE], ["__ure"]])
        self.assertIn("Telefon", s[-2]["gumbi"][0])
        self.assertEqual(s[-1]["gumbi"][0], "Odstrani")

    def test_drzana_tipka_brez_repeat_ne_potrdi(self):
        s = _stran([["__most", {}], ["naprave", STRAN.NAPRAVE], ["__tipka", 0, False], ["__tipka", 0, False],
                    ["__keyup", 0], ["__tipka", 0, False]])
        self.assertEqual(s[-1]["preprecene"], [False], "samo drugi pritisk brez keyup se zavrze")

    def test_drzane_puscice_in_tab_niso_preklicane(self):
        s = _stran([["__most", {}], ["naprave", STRAN.NAPRAVE], ["__tipka", 0, True, "Tab"],
                    ["__tipka", 0, True, "ArrowDown"]])
        self.assertEqual(s[-1]["preprecene"], [])

    def test_zakasnela_koda_po_odjavi_se_ne_narise(self):
        s = _stran([["__most", {}], ["pozabljeno", True], ["vabilo", {"svg": "<svg/>", "pin": "123456"}]])
        self.assertEqual(s[-1]["pin"], "")

    def test_enaki_imeni_se_locita(self):
        enaki = [dict(n, ime="Televizor") for n in STRAN.NAPRAVE]
        s = _stran([["__most", {}], ["naprave", enaki], ["__vrstica", 0]])
        self.assertIn("Televizor · -tel", s[-1]["gumbi"][0])
        self.assertIn("Televizor · n-tv", s[1]["oznake"][1])

    def test_enaka_imena_locimo_po_jedru_ne_po_priponi(self):
        naprave = [dict(n, ime="Prenosnik", id="n-" + c * 12 + z + "-control")
                   for n, c, z in zip(STRAN.NAPRAVE, "ab", ("1111", "2222"))]
        s = _stran([["__most", {}], ["naprave", naprave]])
        self.assertIn("Prenosnik · 1111", s[-1]["oznake"][0])
        self.assertIn("Prenosnik · 2222", s[-1]["oznake"][1])


if __name__ == "__main__":
    unittest.main()
