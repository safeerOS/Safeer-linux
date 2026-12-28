"""Stran Safeer Linka (assets/link/link.js) iz dogodkov zaledja naredi napise, ki jih uporabnik vidi.

Preizkus stran ZARES pozene (node, brez brskalnika: elementi strani so preproste nadomestne vrednosti) in ji poslje
dogodke v obliki, ki jo oddajata zaledji za Linux in Windows. Tako se opazi, ce se zaledje in stran razideta ali ce
stran ob dogodku pade:
- 5. 10. 2026 je plosca »Deli z« na Windows po poslani datoteki ostala prazna - zaledje je oddajalo polja, ki jih stran
  ne bere;
- isti dan je ta preizkus pokazal, da se kartice dovoljenj na Windows ne risejo od 26. 9. 2026: funkcija `ubezi` ni
  bila dolocena, napako pa je pogoltnil lovilec odzivov (»stran nikoli ne sme pasti zaradi odziva«).
"""
import json
import os
import shutil
import subprocess
import unittest

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STRAN = os.path.join(KOREN, "assets", "link", "link.js")

OGRODJE = r"""
const vm = require('vm'), fs = require('fs');
// Git na Windows datoteko lahko izpise s CRLF; stran se obnasa enako, sidro lovilca pa je zapisano z LF.
const vir0 = fs.readFileSync(process.argv[1], 'utf8').replace(/\r\n/g, '\n');
const koraki = JSON.parse(process.argv[2]);
const LOVILEC = '} catch (e) {\n      // Stran nikoli ne sme pasti zaradi odziva.\n    }';
if (vir0.split(LOVILEC).length !== 2) { console.log(JSON.stringify({ogrodje: 'lovilca odzivov ni ali ni en sam'})); process.exit(0); }
// Koraki z __ upravljajo stran kot uporabnik: odprta plosca naprave in klik na gumb; most belezi klice.
const SIDRO = '  function shraniIme() {\n';
if (vir0.split(SIDRO).length !== 2) { console.log(JSON.stringify({ogrodje: 'funkcije shraniIme ni ali ni ena sama'})); process.exit(0); }
const vir = vir0.replace(SIDRO, '  window.__tv = function () { stanje.televizor = true; }; window.__stanje = function (s) { for (var k in s) stanje[k] = s[k]; }; window.__odpri = odpriDeljenje; window.__ime = prijaznoIme; window.__vzdevek = typeof vzdevek === "function" ? vzdevek : function (id) { return vzdevki[id]; }; window.__gumb = { gumbOdstrani: odstraniNapravo, gumbPreimenuj: odpriPreimenovanje, gumbShraniIme: shraniIme, poljeZaKodo: function () { zacniKodo(); } };\n' + SIDRO).replace(LOVILEC, '} catch (e) { window.__napake.push(String((e && e.stack) || e)); }');

function karkoli() {
  const f = function () { return karkoli(); };
  return new Proxy(f, {
    get(t, k) {
      if (k === Symbol.toPrimitive) return function () { return ''; };
      if (k === 'toString' || k === 'valueOf') return function () { return ''; };
      if (k === 'length') return 0;
      if (typeof k === 'symbol') return undefined;
      return karkoli();
    },
    set() { return true; }
  });
}
let fokus = '';
function element(id) {
  const stor = { id: id, textContent: '', hidden: false, value: '', innerHTML: '', className: '', title: '', disabled: false,
                 checked: false, children: [], childNodes: [], options: [], style: {}, dataset: {}, parentNode: null,
                 classList: { add() {}, remove() {}, toggle() { return false; }, contains() { return false; } },
                 addEventListener() {}, removeEventListener() {}, setAttribute() {}, removeAttribute() {},
                 getAttribute() { return null; }, appendChild(o) { stor.children.push(o); return o; },
                 removeChild(o) { return o; }, insertBefore(o) { stor.children.push(o); return o; },
                 querySelector() { return null; }, querySelectorAll() { return []; },
                 focus() { fokus = id; }, blur() {}, click() {}, scrollIntoView() {}, contains() { return false; },
                 getBoundingClientRect() { return { left: 0, top: 0, width: 0, height: 0, right: 0, bottom: 0 }; } };
  return new Proxy(stor, {
    get(t, k) { if (k in t) return t[k]; if (typeof k === 'symbol') return undefined; return karkoli(); },
    set(t, k, v) { t[k] = v; if (k === 'innerHTML' && v === '') t.children = []; return true; }
  });
}
const elementi = {};
function el(id) { if (!elementi[id]) elementi[id] = element(id); return elementi[id]; }
const document = {
  documentElement: element('html'), body: element('body'), title: '', hidden: false, visibilityState: 'visible',
  getElementById: el, querySelector() { return null; }, querySelectorAll() { return []; },
  addEventListener() {}, removeEventListener() {},
  createElement() { return element(''); }, createTextNode(b) { return { textContent: b, children: [] }; },
  createDocumentFragment() { return element(''); }
};
const okno = {
  document: document, navigator: { language: 'sl' }, location: { hash: '', search: '', href: '' },
  localStorage: { getItem() { return null; }, setItem() {}, removeItem() {} },
  setTimeout(f) { if (okno.__takoj) f(); return 0; }, clearTimeout() {}, setInterval() { return 0; }, clearInterval() {},
  requestAnimationFrame() { return 0; }, addEventListener() {}, removeEventListener() {},
  matchMedia() { return { matches: false, addEventListener() {}, addListener() {} }; },
  console: { log() {}, warn() {}, error() {} }, __napake: []
};
okno.window = okno;
const klici = [];
let shranjeniVzdevki = {};
if (koraki.length && koraki[0][0] === '__most') {
  const brezPreimenovanja = koraki[0][2];
  shranjeniVzdevki = koraki.shift()[1];
  okno.SafeerLink = new Proxy({
    vzdevki() { return JSON.stringify(shranjeniVzdevki); },
    shraniVzdevek(id, ime) { if (ime) shranjeniVzdevki[id] = ime; else delete shranjeniVzdevki[id]; },
    preimenujNapravo(id, ime) { klici.push([id, ime]); }, posljiBesedilo() {},
    odstraniNapravo(id) { klici.push(['odstrani', id]); },
    krogNedosegljive() { return JSON.stringify([{ id: 'n-izg', ime: 'Izgubljeni', platforma: 'android' }]); },
    seznani() { klici.push(['nova koda']); }, poisciHub() { klici.push(['nova koda']); }
  }, { get(t, k) { return brezPreimenovanja && k === 'preimenujNapravo' ? undefined : t[k]; } });
}
vm.createContext(okno);
vm.runInContext(vir, okno);
function zberi(e) {
  if (!e || typeof e !== 'object') return '';
  const svoje = String(e.innerHTML || e.textContent || '');
  const otroci = Array.isArray(e.children) ? e.children.map(zberi).join('|') : '';
  return svoje + (otroci ? '[' + otroci + ']' : '');
}
const BERI = ['vnosImena', 'gumbPreimenuj', 'seznamGlobalLink', 'opombaDeljenje', 'opombaNaprave', 'panelZaslonTece', 'zaslonTeceBesedilo', 'deljenjeBesedilo', 'preimenujBlok',
              'dovoljenjaNaprav', 'opombaDovoljenja', 'seznamMape', 'opombaPrijavaKoda', 'opombaPozabljeno', 'gumbOdstrani', 'seznamNaprav', 'opombaOdstranjena'];
const slike = [];
for (const korak of koraki) {
  if (korak[0] === '__nastavi') el(korak[1])[korak[2]] = korak[3];
  else if (korak[0] === '__odpriTv') { okno.__tv(); okno.__takoj = true; okno.__odpri(korak[1], true); okno.__takoj = false; }
  else if (korak[0] === '__stanje') okno.__stanje(korak[1]);
  else if (korak[0] === '__odpri') okno.__odpri(korak[1], true);
  else if (korak[0] === '__vzdevek') { /* spodaj: slika.imena */ }
  else if (korak[0] === '__klik') okno.__gumb[korak[1]]();
  else okno.safeerLinkOdziv(korak[0], korak[1]);
  const slika = {};
  for (const id of BERI) {
    slika[id] = { besedilo: String(el(id).textContent), skrit: !!el(id).hidden, vrednost: String(el(id).value),
                  otrok: el(id).children.length, vsebina: zberi(el(id)) };
  }
  slika.fokus = fokus; slika.klici = klici.slice(); slika.vzdevki = Object.assign({}, shranjeniVzdevki);
  slika.imena = korak[0] === 'naprave' ? korak[1].map(okno.__ime) :
    korak[0] === '__vzdevek' ? [okno.__vzdevek(korak[1], korak[2])] : [];
  slike.push(slika);
}
console.log(JSON.stringify({ napake: okno.__napake, slike: slike }));
"""

NAPRAVE = [{"id": "n-tel", "ime": "Telefon", "vloga": "controller", "povezana": True},
           {"id": "n-tv", "ime": "Televizor", "vloga": "receiver", "povezana": True}]


def _stran(koraki):
    izid = subprocess.run([shutil.which("node"), "-e", OGRODJE, STRAN, json.dumps(koraki)],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    if izid.returncode != 0:
        raise AssertionError("stran se ni izvedla: " + izid.stderr[-1500:])
    podatki = json.loads(izid.stdout)
    if podatki.get("ogrodje"):
        raise AssertionError("ogrodje preizkusa: " + podatki["ogrodje"])
    if podatki["napake"]:
        raise AssertionError("stran je ob dogodku padla: " + podatki["napake"][0][:1500])
    return podatki["slike"]


def _deljenje(vrsta, stanje, cilj="n-tel", ime="", sporocilo="", koda="", zasedena_od="", **dodatno):
    """Dogodek »deljenje« natanko v obliki, ki jo oddajata zaledji (Linux: safeer_link.py; Windows: control_backend.py)."""
    return ["deljenje", dict({"vrsta": vrsta, "stanje": stanje, "cilj": cilj, "ime": ime, "sporocilo": sporocilo,
                              "koda": koda, "zasedenaOd": zasedena_od}, **dodatno)]


def _vir_strani() -> str:
    with open(STRAN, encoding="utf-8") as f:
        return f.read()


@unittest.skipUnless(shutil.which("node"), "node ni namescen")
class DogodkiNaStrani(unittest.TestCase):
    def test_datoteka_napredek_in_izid(self):
        s = _stran([["naprave", NAPRAVE],
                    _deljenje("datoteka", "posiljam", ime="porocilo.pdf", odstotek=0),
                    _deljenje("datoteka", "posiljam", ime="porocilo.pdf", odstotek=40),
                    _deljenje("datoteka", "poslano", ime="porocilo.pdf", odstotek=100)])
        self.assertEqual(s[1]["opombaDeljenje"]["besedilo"], "Pošiljam porocilo.pdf … 0 %")
        self.assertEqual(s[2]["opombaDeljenje"]["besedilo"], "Pošiljam porocilo.pdf … 40 %")
        self.assertEqual(s[3]["opombaDeljenje"]["besedilo"], "Poslano na Telefon.")

    def test_datoteka_napaka_pove_razlog(self):
        s = _stran([["naprave", NAPRAVE],
                    _deljenje("datoteka", "napaka", ime="a.txt", koda="naprava_ni_povezana", sporocilo="Ciljna naprava ni povezana."),
                    _deljenje("datoteka", "napaka", ime="a.txt", koda="dovoljenje_zavrnjeno", sporocilo="Zavrnjeno."),
                    _deljenje("datoteka", "napaka", ime="a.txt", sporocilo="Na disku ni prostora.")])
        besedila = [k["opombaDeljenje"]["besedilo"] for k in s[1:]]
        self.assertTrue(all(besedila), besedila)
        self.assertEqual(len(set(besedila)), 3, "vsaka napaka ima svoj napis: %r" % besedila)
        self.assertIn("Na disku ni prostora.", besedila[2])
        self.assertFalse(any("Pošiljam" in b or "Poslano" in b for b in besedila), besedila)

    def test_prijava_po_manjkajocem_poroku_sama_zahteva_novo_kodo(self):
        """Kodo z zaslona racunalnika dobi naprava v novem poskusu: ta se zacne sam, razlaga ostane na zaslonu."""
        s = _stran([["__most", {}], ["__stanje", {"znan": True, "control": True}], ["kodaNiSprejeta", {"razlog": "id_zaseden"}], ["kodaNiSprejeta", {"razlog": "rabi_poroka"}],
                    ["nacin", {"nacin": "koda_na_gostitelju"}], ["kodaNiSprejeta", {"razlog": "napacna_koda"}],
                    ["nacin", {"nacin": "koda_na_gostitelju"}]])
        s = s[1:]                                     # brez koraka __stanje
        prej, po = s[0]["klici"], s[1]["klici"]
        self.assertEqual(po[len(prej):], [["nova koda"]])
        besedila = [k["opombaPrijavaKoda"]["besedilo"] for k in s]
        self.assertIn("polnim dostopom", besedila[1])
        self.assertEqual(besedila[2], besedila[1])
        self.assertNotIn("polnim dostopom", besedila[3] + besedila[4])

    def test_po_neuspeli_prijavi_polje_zahteva_novo_kodo(self):
        for koda in ("seznanitev_zaprta", "seznanitev_ni_stekla", "hub_star", "id_zaseden"):
            with self.subTest(koda=koda):
                s = _stran([["__most", {}], ["__stanje", {"znan": True, "control": True}], ["__klik", "poljeZaKodo"],
                            ["napaka", {"koda": koda}], ["__klik", "poljeZaKodo"]])
                self.assertEqual(s[-1]["klici"], [["nova koda"], ["nova koda"]])

    def test_po_napaki_nove_prijave_stara_razlaga_ne_ostane(self):
        """Samodejna nova prijava spodleti: naslednja koda ima svoje navodilo, klik na polje pa jo lahko zacne."""
        s = _stran([["__most", {}], ["__stanje", {"znan": True, "control": True}], ["kodaNiSprejeta", {"razlog": "rabi_poroka"}],
                    ["napaka", {"koda": "seznanitev_zaprta"}], ["nacin", {"nacin": "koda_na_gostitelju"}],
                    ["__klik", "poljeZaKodo"], ["kodaNiSprejeta", {"razlog": "rabi_poroka"}]])
        self.assertNotIn("polnim dostopom", s[3]["opombaPrijavaKoda"]["besedilo"])
        self.assertEqual(s[4]["klici"], s[3]["klici"], "koda ze caka: klik na polje je ne zamenja z novo")
        self.assertEqual(s[5]["klici"][len(s[4]["klici"]):], [["nova koda"]])

    def test_besedilo_poslano_izprazni_vnos(self):
        s = _stran([["naprave", NAPRAVE],
                    ["__nastavi", "deljenjeBesedilo", "value", "Kupi mleko"],
                    _deljenje("besedilo", "posiljam"),
                    _deljenje("besedilo", "poslano")])
        self.assertEqual((s[2]["opombaDeljenje"]["besedilo"], s[2]["deljenjeBesedilo"]["vrednost"]), ("Pošiljam …", "Kupi mleko"))
        self.assertEqual((s[3]["opombaDeljenje"]["besedilo"], s[3]["deljenjeBesedilo"]["vrednost"]), ("Poslano na Telefon.", ""))

    def test_besedilo_napaka_pusti_vnos(self):
        s = _stran([["__nastavi", "deljenjeBesedilo", "value", "Kupi mleko"],
                    _deljenje("besedilo", "napaka", koda="naprava_ni_povezana", sporocilo="Ciljna naprava ni povezana.")])
        self.assertTrue(s[1]["opombaDeljenje"]["besedilo"])
        self.assertEqual(s[1]["deljenjeBesedilo"]["vrednost"], "Kupi mleko")

    def test_zaslon_tece_in_konec(self):
        s = _stran([["naprave", NAPRAVE],
                    _deljenje("zaslon", "tece", cilj="n-tv", ime="Televizor", tece=True, napaka=""),
                    _deljenje("zaslon", "koncano", cilj="n-tv", ime="Televizor", tece=False, napaka="")])
        self.assertFalse(s[1]["panelZaslonTece"]["skrit"])
        self.assertIn("Televizor", s[1]["opombaDeljenje"]["besedilo"])
        self.assertIn("Televizor", s[1]["zaslonTeceBesedilo"]["besedilo"])
        self.assertTrue(s[2]["panelZaslonTece"]["skrit"])
        self.assertTrue(s[2]["opombaDeljenje"]["besedilo"])
        self.assertNotEqual(s[2]["opombaDeljenje"]["besedilo"], s[1]["opombaDeljenje"]["besedilo"])

    def test_zaslon_zasedena_naprava(self):
        s = _stran([["naprave", NAPRAVE],
                    _deljenje("zaslon", "koncano", cilj="n-tv", ime="Televizor", sporocilo="Naprava je zasedena.",
                              koda="naprava_zasedena", zasedena_od="Tablica", tece=False, napaka="Naprava je zasedena.")])
        self.assertTrue(s[1]["panelZaslonTece"]["skrit"])
        self.assertIn("Tablica", s[1]["opombaDeljenje"]["besedilo"])

    def test_zaslon_napaka_brez_sredisca(self):
        s = _stran([_deljenje("zaslon", "napaka", cilj="n-tv", ime="Televizor", koda="hub_ni_znan",
                              sporocilo="Zaslon lahko deliš po varni povezavi s Safeer Linkom.", tece=False)])
        self.assertTrue(s[0]["opombaDeljenje"]["besedilo"])
        self.assertTrue(s[0]["panelZaslonTece"]["skrit"])

    def test_zaslon_naprava_ga_se_ne_zna_prikazati(self):
        """Naprava s Safeerjem pred krogom 109 (njeno sredisce zaslona ne posreduje): napis po kodi, v jeziku
        vmesnika - besedila zaledja stran ne pokaze. Zdaj posodobitev pomaga, zato napis to pove."""
        s = _stran([_deljenje("zaslon", "koncano", cilj="n-x", ime="Naprava", koda="zaslon_ni_na_voljo",
                              sporocilo="besedilo zaledja", tece=False)])
        self.assertEqual(s[0]["opombaDeljenje"]["besedilo"], "Ta naprava zaslona še ne zna prikazati. Posodobi Safeer na njej.")
        self.assertTrue(s[0]["panelZaslonTece"]["skrit"])
        self.assertEqual(_vir_strani().count("      napZaslonNiNaVoljo: "), 6, "napis v vseh sestih jezikih")

    def test_zaslon_konec_ker_naprava_ne_gleda_vec(self):
        """Sredisce je deljenje koncalo, ker ga nihce vec ne gleda (okno gledalca zaprto): to ni »Deljenje ni
        uspelo: ...« - plosca pove, kaj se je zgodilo, in gumb »Prekini deljenje« izgine."""
        konec = "Naprava zaslona ne prikazuje več, zato se je deljenje končalo."
        s = _stran([["naprave", NAPRAVE],
                    _deljenje("zaslon", "tece", cilj="n-tv", ime="Televizor", tece=True, napaka=""),
                    _deljenje("zaslon", "koncano", cilj="n-tv", ime="Televizor", koda="konec_pri_napravi",
                              sporocilo="besedilo zaledja", tece=False, napaka="besedilo zaledja")])
        self.assertFalse(s[1]["panelZaslonTece"]["skrit"])
        self.assertTrue(s[2]["panelZaslonTece"]["skrit"])
        self.assertEqual(s[2]["opombaDeljenje"]["besedilo"], konec)
        self.assertEqual(_vir_strani().count("      zaslonKonecPriNapravi: "), 6, "napis v vseh sestih jezikih")

    def test_zaslon_naprava_ni_dosegljiva(self):
        s = _stran([_deljenje("zaslon", "koncano", cilj="n-tv", ime="Televizor", koda="sredisce_naprave_ni_dosegljivo",
                              sporocilo="Naprava v tem omrežju ni dosegljiva.", tece=False)])
        self.assertIn("Naprava v tem omrežju ni dosegljiva.", s[0]["opombaDeljenje"]["besedilo"])

    def test_preimenovano(self):
        s = _stran([["__nastavi", "opombaDeljenje", "textContent", "Pošiljam …"],
                    ["__nastavi", "preimenujBlok", "hidden", False],
                    ["preimenovano", {"id": "n-moj-control", "ime": "Pisarna"}]])
        self.assertEqual(s[2]["opombaDeljenje"]["besedilo"], "Ime je shranjeno.")
        self.assertTrue(s[2]["preimenujBlok"]["skrit"])

    def test_neuspelo_preimenovanje_se_pokaze_na_plosci(self):
        """Uporabnik je ime shranjeval na plosci »Deli z« (tam pise »Pošiljam …«): razlog mora priti tja, ne le k seznamu."""
        s = _stran([["__nastavi", "opombaDeljenje", "textContent", "Pošiljam …"],
                    ["napaka", {"koda": "preimenovanje_ni_uspelo", "sporocilo": "Naprava ni v krogu zaupanja."}]])
        self.assertEqual(s[1]["opombaDeljenje"]["besedilo"], "Imena ni bilo mogoče shraniti.")
        self.assertEqual(s[1]["opombaNaprave"]["besedilo"], "Imena ni bilo mogoče shraniti.")

    def test_ime_druge_naprave_velja_za_vse(self):
        """Lastnik, 26. 12. 2026: Toshiba je bila preimenovana samo na prenosniku, okno pa je napisalo »Ime je shranjeno«."""
        tv = dict(NAPRAVE[1], id="n-tv-os")
        s = _stran([["__most", {"n-tv": "Staro", "n-tel": "Moj"}], ["naprave", NAPRAVE], ["__odpri", tv],
                    ["__klik", "gumbPreimenuj"], ["__nastavi", "vnosImena", "value", " Dnevna soba "],
                    ["__klik", "gumbShraniIme"],
                    ["preimenovano", {"id": "n-tv-os", "ime": "Dnevna soba"}]])
        self.assertEqual(s[4]["klici"], [["n-tv-os", "Dnevna soba"]])
        self.assertEqual(s[4]["opombaDeljenje"]["besedilo"], "Pošiljam …", "shranjeno sele, ko sredisce potrdi")
        self.assertFalse(s[4]["preimenujBlok"]["skrit"])
        self.assertEqual(s[5]["opombaDeljenje"]["besedilo"], "Ime je shranjeno.")
        self.assertTrue(s[5]["preimenujBlok"]["skrit"])
        self.assertNotIn("n-tv", s[5]["vzdevki"], "krajevno ime bi zakrilo novo")
        self.assertEqual(s[5]["vzdevki"]["n-tel"], "Moj")

    def test_staro_krajevno_ime_ne_zakrije_novejsega(self):
        def naprave(ime):
            return ["naprave", [dict(NAPRAVE[0], ime=ime)]]
        s = _stran([["__most", {"n-tel": "Moj"}], naprave("Telefon"), naprave("Telefon"), naprave("Mamin")])
        self.assertEqual([k["imena"] for k in s], [["Moj"], ["Moj"], ["Mamin"]])
        self.assertEqual(s[2]["vzdevki"]["n-tel"], "Moj", "skrito, ne izbrisano: seznam drugega sredisca ima lahko staro ime")
        s = _stran([["__most", {"n-tel": "Telefon"}], naprave("Telefon")])
        self.assertEqual(s[0]["vzdevki"], {}, "enako ime ni vec krajevno")

    def test_neuspelo_preimenovanje_pove_razlog_in_pusti_polje(self):
        s = _stran([["__nastavi", "preimenujBlok", "hidden", False]] + [
            ["napaka", {"koda": "preimenovanje_ni_uspelo", "razlog": r, "sporocilo": "x"}]
            for r in ("sredisce_ne_zna", "naprava_ni_v_krogu", "hub_ni_znan", "", "tuja_naprava", "naprava_ni_povezana",
                      "ime_ni_shranjeno", "neznano")])
        besedila = [k["opombaDeljenje"]["besedilo"] for k in s[1:]]
        self.assertTrue(all(b.startswith("Imena ni bilo mogoče shraniti.") for b in besedila), besedila)
        self.assertEqual(len(set(besedila)), 8, besedila)
        self.assertEqual(besedila[6], "Imena ni bilo mogoče shraniti. Poskusi znova.")
        self.assertEqual(besedila[7], "Imena ni bilo mogoče shraniti.")
        self.assertFalse(s[-1]["preimenujBlok"]["skrit"], "vpisano ime ostane za nov poskus")

    def _shranjeno_nato(self, *koraki):
        tel, tv = NAPRAVE
        return _stran([["__most", {}], ["naprave", NAPRAVE], ["__odpri", tel], ["__klik", "gumbPreimenuj"],
                       ["__nastavi", "vnosImena", "value", "Moj telefon"], ["__klik", "gumbShraniIme"], *koraki])[-1]

    def test_pozen_odgovor_ne_poseze_v_drugo_napravo(self):
        """Odgovor za telefon pride, ko uporabnik ze pise ime televizorja: njegovo polje in sporocilo ostaneta."""
        druga = [["__odpri", NAPRAVE[1]], ["__klik", "gumbPreimenuj"], ["__nastavi", "vnosImena", "value", "Dnevna"]]
        for odgovor in (["preimenovano", {"id": "n-tel", "ime": "Moj telefon"}],
                        ["napaka", {"koda": "preimenovanje_ni_uspelo", "razlog": "", "id": "n-tel", "sporocilo": "x"}]):
            s = self._shranjeno_nato(*druga, odgovor)
            self.assertEqual((s["preimenujBlok"]["skrit"], s["vnosImena"]["vrednost"], s["opombaDeljenje"]["besedilo"]),
                             (False, "Dnevna", ""), odgovor[0])

    def test_dve_shranjevanji_zapored(self):
        """Odgovor za prvo ime ne razglasi za shranjeno drugega, ki se caka; drugo gre na pot sele po prvem."""
        drugo = [["__nastavi", "vnosImena", "value", "Moj telefon 2"], ["__klik", "gumbShraniIme"]]
        for prvi in (["preimenovano", {"id": "n-tel", "ime": "Moj telefon"}],
                     ["napaka", {"koda": "preimenovanje_ni_uspelo", "razlog": "", "id": "n-tel"}]):
            s = self._shranjeno_nato(*drugo)
            self.assertEqual(s["klici"], [["n-tel", "Moj telefon"]])
            s = self._shranjeno_nato(*drugo, prvi)
            self.assertEqual(s["klici"], [["n-tel", "Moj telefon"], ["n-tel", "Moj telefon 2"]])
            self.assertEqual((s["preimenujBlok"]["skrit"], s["opombaDeljenje"]["besedilo"]), (False, "Pošiljam …"), prvi[0])
            s = self._shranjeno_nato(*drugo, prvi, ["preimenovano", {"id": "n-tel", "ime": "Moj telefon 2"}])
            self.assertEqual((s["preimenujBlok"]["skrit"], s["opombaDeljenje"]["besedilo"]), (True, "Ime je shranjeno."))

    def test_nadaljnje_pisanje_iste_naprave_ostane(self):
        ok = ["preimenovano", {"id": "n-tel", "ime": "Moj telefon"}]
        self.assertTrue(self._shranjeno_nato(ok)["preimenujBlok"]["skrit"])
        s = self._shranjeno_nato(["__nastavi", "vnosImena", "value", "Moj telefon 2"], ok)
        self.assertEqual((s["preimenujBlok"]["skrit"], s["vnosImena"]["vrednost"]), (False, "Moj telefon 2"))
        s = self._shranjeno_nato(["napaka", {"koda": "preimenovanje_ni_uspelo", "razlog": "", "id": "n-tel"}])
        self.assertEqual((s["preimenujBlok"]["skrit"], s["vnosImena"]["vrednost"]), (False, "Moj telefon"))
        self.assertTrue(s["opombaDeljenje"]["besedilo"].startswith("Imena ni bilo"))

    def test_polje_ne_ponudi_krajevnega_ali_nadomestnega_imena(self):
        """En klik na »Shrani ime« ne sme vsem objaviti zasebnega vzdevka ali besede »Televizor«."""
        s = _stran([["__most", {"n-tel": "Zasebno"}], ["__odpri", NAPRAVE[0]], ["__klik", "gumbPreimenuj"],
                    ["__odpri", dict(NAPRAVE[1], ime="n-0123456789abcdef")], ["__klik", "gumbPreimenuj"]])
        self.assertEqual((s[1]["vnosImena"]["vrednost"], s[3]["vnosImena"]["vrednost"]), ("Telefon", ""))

    def test_krajevno_ime_tehnicni_id_in_global_link(self):
        def naprave(ime):
            return ["naprave", [dict(NAPRAVE[0], ime=ime)]]
        s = _stran([["__most", {"n-tel": "Moj"}], naprave("n-0123456789abcdef"), naprave("Telefon")])
        self.assertEqual(s[1]["imena"], ["Moj"], "zacasni tehnicni id ni novo ime")
        s = _stran([["__most", {"n-tel": "Moj", "ime:n-tel": "Telefon"}], ["__vzdevek", "n-tel", "Telefon"],
                    ["__vzdevek", "n-tel", "Mamin"]])
        self.assertEqual([k["imena"] for k in s], [["Moj"], ["Mamin"]], "seznam Global Link in sredisca")
        self.assertEqual(s[1]["vzdevki"]["n-tel"], "Moj")
        self.assertEqual(_vir_strani().count(" uskladiVzdevke("), 2, "izhodisce zapise samo glavni seznam naprav")

    def test_enter_shrani_in_brez_mostu_ni_gumba(self):
        self.assertRegex(_vir_strani(), r'vnosImena\.addEventListener\("keydown", function \(e\) \{ if \(e\.key === "Enter"\) \{[^}]*shraniIme\(\)')
        s = _stran([["__most", {}, True], ["__odpri", NAPRAVE[0]]])
        self.assertTrue(s[0]["gumbPreimenuj"]["skrit"], "gumb, ki ne bi naredil nicesar")

    def test_televizor_dobi_fokus_na_vidnem_gumbu(self):
        for brez, gumb in ((False, "gumbPreimenuj"), (True, "gumbDeljenjeZapri")):
            s = _stran([["__most", {}, brez], ["__odpriTv", NAPRAVE[0]]])
            self.assertEqual(s[0]["fokus"], gumb)

    def test_gumb_za_shranjevanje_je_poudarjen(self):
        with open(os.path.join(KOREN, "assets", "link", "index.html"), encoding="utf-8") as f:
            self.assertIn('<button class="glavni" id="gumbShraniIme"', f.read())

    def test_neuspelo_preimenovanje_ni_tezava_povezave(self):
        vir = _vir_strani()
        mehke = vir[vir.index("var MEHKE_NAPAKE = {"):]
        self.assertIn("preimenovanje_ni_uspelo: 1", mehke[:mehke.index("};")])

    def test_druga_napaka_plosce_ne_prepise(self):
        s = _stran([["__nastavi", "opombaDeljenje", "textContent", "Poslano na Telefon."],
                    ["napaka", {"koda": "ukaz_ni_uspel", "sporocilo": "Ukaz ni uspel."}]])
        self.assertEqual(s[1]["opombaDeljenje"]["besedilo"], "Poslano na Telefon.")

    def test_prejeto(self):
        s = _stran([["prejeto", {"vrsta": "besedilo", "od": "Telefon", "besedilo": "Kupi mleko"}],
                    ["prejeto", {"vrsta": "datoteka", "od": "Telefon", "ime": "slika.jpg", "mapa": "Prenosi"}]])
        self.assertIn("Telefon", s[0]["opombaNaprave"]["besedilo"])
        self.assertNotIn("Kupi mleko", s[0]["opombaNaprave"]["besedilo"], "vsebina besedila ne gre v vrstico stanja")
        self.assertIn("slika.jpg", s[1]["opombaNaprave"]["besedilo"])
        self.assertIn("Prenosi", s[1]["opombaNaprave"]["besedilo"])

    def test_stara_oblika_dogodka_ne_pove_nicesar(self):
        """Zakaj je ta preizkus tu: dogodek brez polj vrsta in stanje (kot ga je oddajal Windows) plosce ne spremeni."""
        s = _stran([["deljenje", {"tece": False, "cilj": "n-tel", "ime": "a.txt", "odstotek": 100, "uspeh": True, "napaka": ""}]])
        self.assertEqual(s[0]["opombaDeljenje"]["besedilo"], "")

    def test_seznam_naprav_se_narise_brez_napake(self):
        """Vsak dogodek, ki ga stran dobi ob zagonu, se mora izvesti do konca (napako bi lovilec odzivov sicer skril)."""
        _stran([["naprave", NAPRAVE], ["naprave", []], ["povezava", True], ["povezava", False],
                ["deljeneMape", {"mape": [{"ime": "Videi", "pot": "/home/ana/Videi"}], "standardne": True}],
                ["dovoljenja", {"n-tel": "polno"}], ["naprave", NAPRAVE]])


@unittest.skipUnless(shutil.which("node"), "node ni namescen")
@unittest.skipUnless("function narisiDovoljenja(" in _vir_strani(), "ta stran nima kartic dovoljenj (Safeer Control za Linux)")
class KarticeDovoljenj(unittest.TestCase):
    """Razdelek »Dostop do tega racunalnika«: ena kartica na fizicno napravo, trije profili."""

    DVOJNA = [{"id": "n-1111111111111111", "ime": "Tablica", "vloga": "receiver", "zmoznosti": ["zaslon", "predvajanje"]},
              {"id": "n-1111111111111111-os", "ime": "Safeer OS (Tablica)", "vloga": "controller", "zmoznosti": []},
              {"id": "n-tel", "ime": "Telefon", "vloga": "controller"}]

    def test_ena_kartica_na_fizicno_napravo(self):
        s = _stran([["naprave", self.DVOJNA]])
        d = s[0]["dovoljenjaNaprav"]
        self.assertEqual(d["otrok"], 2, d["vsebina"])
        self.assertIn("<b>Tablica</b>", d["vsebina"])
        self.assertIn("<b>Telefon</b>", d["vsebina"])
        self.assertNotIn("Safeer OS (Tablica)", d["vsebina"], "kartica nosi ime identitete z vec zmoznostmi")
        self.assertTrue(s[0]["opombaDovoljenja"]["skrit"])

    def test_vsaka_kartica_ima_tri_profile(self):
        s = _stran([["naprave", [self.DVOJNA[2]]]])
        vsebina = s[0]["dovoljenjaNaprav"]["vsebina"]
        self.assertEqual(vsebina.count("<small>"), 3, vsebina)

    def test_brez_naprav_ni_kartic_je_pa_navodilo(self):
        s = _stran([["naprave", []]])
        self.assertEqual(s[0]["dovoljenjaNaprav"]["otrok"], 0)
        self.assertFalse(s[0]["opombaDovoljenja"]["skrit"])

    def test_ime_naprave_ni_html(self):
        """Ime doloci druga naprava; v kartico gre kot besedilo."""
        s = _stran([["naprave", [{"id": "n-x", "ime": "<img src=x onerror=alert(1)>", "vloga": "controller"}]]])
        vsebina = s[0]["dovoljenjaNaprav"]["vsebina"]
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", vsebina)
        self.assertNotIn("<img", vsebina)

    def test_izbrani_profil_je_oznacen(self):
        s = _stran([["naprave", [self.DVOJNA[2]]], ["dovoljenja", {"n-tel": "polno"}]])
        self.assertIn("✓", s[1]["dovoljenjaNaprav"]["vsebina"])
        self.assertNotIn("✓", s[0]["dovoljenjaNaprav"]["vsebina"])

    def test_deljene_mape_se_narisejo_tudi_ko_so_naprave(self):
        s = _stran([["naprave", self.DVOJNA],
                    ["deljeneMape", {"mape": [{"ime": "Videi", "pot": "C:\\Users\\Ana\\Videos"},
                                              {"ime": "Slike", "pot": "C:\\Users\\Ana\\Pictures"}], "standardne": True}]])
        self.assertEqual(s[1]["seznamMape"]["otrok"], 2, s[1]["seznamMape"]["vsebina"])
        self.assertIn("Videi", s[1]["seznamMape"]["vsebina"])

    def test_zahteva_za_dovoljenje_se_pokaze(self):
        s = _stran([["naprave", self.DVOJNA], ["dovoljenjeZahtevano", {"id": "n-tel", "ime": "Telefon"}]])
        self.assertIn("Telefon", s[1]["opombaDovoljenja"]["besedilo"])
        self.assertFalse(s[1]["opombaDovoljenja"]["skrit"])
        self.assertEqual(s[1]["dovoljenjaNaprav"]["otrok"], 2)


if __name__ == "__main__":
    unittest.main()
