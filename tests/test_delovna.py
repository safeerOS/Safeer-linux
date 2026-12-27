"""Delovna povrsina Safeer Cinnamon (assets/os/delovna.*) in tema (packaging/tema-cinnamon).

Varovala iz izkusenj: (1) koda ne sme naslavljati id-ja, ki ga ni v HTML (StreamNexus, SAFEER-ZNANJE §19);
(2) stran klice samo metode mostu, ki jih Safeer OS res ima - nic izmisljenega; (3) paket teme
vsebuje, kar zahteva skripta, in ukaz safeer-cinnamon vrne nastavitve tocno take, kot so bile.
"""
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from besedila_namizja import besedila, stevilo  # noqa: E402 - skupni slovar namizja

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OS = os.path.join(KOREN, "assets", "os")
TEMA = os.path.join(KOREN, "packaging", "tema-cinnamon")


def beri(*pot):
    with open(os.path.join(KOREN, *pot), encoding="utf-8") as f:
        return f.read()


class TestDelovnaStran(unittest.TestCase):
    def setUp(self):
        self.html = beri("assets", "os", "delovna.html")
        self.js = beri("assets", "os", "delovna.js")

    def test_vsi_idji_obstajajo(self):
        idji = set(re.findall(r'id="([^"]+)"', self.html))
        klicani = set(re.findall(r'\$\("([A-Za-z0-9_-]+)"\)', self.js))
        klicani |= set(re.findall(r'getElementById\("([A-Za-z0-9_-]+)"\)', self.js))
        manjka = sorted(klicani - idji)
        self.assertEqual(manjka, [], "delovna.js naslavlja id-je, ki jih ni v delovna.html: %s" % manjka)

    def test_samo_obstojece_metode_mostu(self):
        py = beri("safeer_os.py")
        metode = set(re.findall(r'klic\("([A-Za-z]+)"', self.js))
        self.assertTrue(metode, "ni najdenih klicev mostu")
        # Klici kataloga Medijskega centra gredo skozi os_katalog.Katalog.METODE (most jih preda katalogu).
        katalog = beri("core", "os_katalog.py")
        manjka = sorted(m for m in metode if '"%s":' % m not in py and '"%s":' % m not in katalog)
        self.assertEqual(manjka, [], "delovna.js klice metode, ki jih safeer_os.py nima: %s" % manjka)

    def test_brez_demonstracijskih_podatkov(self):
        # Demo podatki so samo v tests/fixtures/delovna_mock.js (za preizkus postavitve), nikoli v strani.
        for ime in ("delovna.html", "delovna.js", "delovna.css"):
            vsebina = beri("assets", "os", ime).lower()
            self.assertNotIn("(demo)", vsebina, ime)
            self.assertNotIn("delovna_mock", vsebina, ime)

    def test_ascii_identifikatorji(self):
        # Nevidne tuje crke v imenih funkcij (npr. cirilicni "е") zlomijo klic brez opozorila.
        for vrstica in self.js.splitlines():
            koda = re.sub(r'"(?:\\.|[^"\\])*"', '""', vrstica.split("//")[0])
            self.assertIsNone(re.search(r"[^\x00-\x7f]", koda), vrstica.strip()[:80])

    def test_programi_tega_racunalnika_in_priljubljeni(self):
        # Lastnik, 3. 10. 2026: v Programih ni bilo tega racunalnika, zavihek Priljubljeni pa je bil skrit, dokler je
        # bil prazen (zato ga uporabnik ni nasel), in »V brskalniku« je bil nastet med napravami.
        js = self.js
        self.assertIn('klic("programi")', js)
        self.assertIn('naprava: "ta", imeNaprave: p.oblak ? oznakaOblaka(String(p.oblak)) : t("taRacunalnik")', js)
        self.assertIn('ta.value = "ta"', js, "Ta racunalnik mora biti v izbiri naprav")
        self.assertNotIn('w.value = "splet"', js, "spletne bliznjice niso naprava")
        self.assertNotIn('k === "priljubljeni" && !N.priljubljeniPrg.length) return;', js,
                         "zavihek Priljubljeni mora biti viden tudi prazen")
        self.assertLess(js.index('"priljubljeni", "vse"'), js.index('"pisarna", "ustvarjanje"'))
        self.assertIn("niPriljubljenihPrg", js)
        self.assertEqual(stevilo("niPriljubljenihPrg"), 6, "navodilo mora biti v vseh jezikih")
        # Zvezdica na ploscici doda program z enim klikom in ne sprozi zagona.
        self.assertIn("e.stopPropagation(); preklopiPriljubljen(p);", js)
        # Program tega racunalnika se zazene takoj (brez menija) in v iskanju ni podvojen.
        self.assertIn("if (p.lokalni) { zazeniLokalni(p); return; }", js)
        self.assertIn("return !p.lokalni && ujemaZadetek(p.ime", js)
        self.assertIn(".program .zvezda.je", beri("assets", "os", "delovna.css"))

    def test_plosca_programi_se_osvezi_ob_namestitvi(self):
        """Program, namescen ob odprti delovni povrsini, se mora pokazati brez ponovnega zagona (4. 10. 2026)."""
        py = beri("safeer_os.py")
        self.assertIn('"programi": self._seznam_programov', py)
        # Nadzor dobi kandidate kot funkcijo: tudi mapo z zaganjalniki, ki je ob zagonu se ni (prvi program Flatpak).
        self.assertIn('os_programi.NadzorProgramov(self.programi.kandidati, lambda: self._dogodek("programi", None))', py)
        # Obe strani, ki kazeta seznam programov, se odzoveta na dogodek.
        self.assertIn('vrsta === "programi") naloziLokalnePrograme()', self.js)
        self.assertIn('if (vrsta === "programi") nalozPrograme();', beri("assets", "os", "os.js"))
        # Rezerva brez dogodka (npr. peskovnik): iskanje v plosci prebere seznam znova, a ne ob vsaki crki.
        polje = self.js.split('$("prgFilter").addEventListener("input"', 1)[1].split("});", 1)[0]
        self.assertIn("naloziLokalnePrograme()", polje)
        self.assertIn("lokalniOb > 5000", polje)
        # Osvezitev programov tega racunalnika ne sprasuje naprav znova.
        lokalni = self.js.split("function naloziLokalnePrograme()", 1)[1].split("function naloziProgrameNaprav()", 1)[0]
        self.assertNotIn("napraveSProgrami", lokalni)
        self.assertNotIn("programiNaprave", lokalni)

    def test_datoteke_se_osvezijo_ob_spremembi_drugega_programa(self):
        """Mapa, nedavne in Smeti se preberejo znova, ko jih spremeni drug program (lastnik, 4. 10. 2026)."""
        py = beri("safeer_os.py")
        self.assertIn('"spremljajMapo": lambda: self._spremljaj_mapo(pogled, str(a[0]) if a else "")', py)
        self.assertIn('self._dogodek("datoteke", {"pot": spremenjen})', py)
        self.assertIn('self._dogodek("nosilci", None)', py)
        self.assertIn("_nedavni().connect(", py)   # seznam racunalnika tudi v Flatpaku (datoteka_nedavnih)
        # Plosca Datoteke na delovni povrsini: pove, kaj kaze, in se na dogodek odzove s tiho osvezitvijo.
        odpri = self.js.split("  function odpriVir(vir) {", 1)[1].split("  function drobtine(", 1)[0]
        self.assertIn("spremljajVir(vir);", odpri)
        self.assertIn('vrsta === "datoteke") { if (arguments[1] && arguments[1].pot === pogledVira(D.vir)) osveziVirTiho(); }', self.js)
        self.assertIn('vrsta === "nosilci") osveziNosilce();', self.js)
        tiho = self.js.split("  function osveziVirTiho() {", 1)[1].split("  function odpriVir(vir) {", 1)[0]
        # Tiha osvezitev ne ponastavi strani in izbire, ne kaze »Nalagam« in brez spremembe nicesar ne prerise.
        for prepovedano in ("D.stran = 0", "pocistiIzbiro()", 't("nalagam")'):
            self.assertNotIn(prepovedano, tiho)
        self.assertIn("odtisVnosov(vnosi) === odtisVnosov(D.vse)", tiho)
        self.assertIn("VL.poti.length", tiho, "med vlecenjem seznama ne prerisemo")
        # Okno Safeer OS: razdelek Datoteke in nedavne na domacem zaslonu.
        os_js = beri("assets", "os", "os.js")
        self.assertIn('if (vrsta === "datoteke" && podatki) datotekeSpremenjene(podatki.pot);', os_js)
        self.assertIn('if (vrsta === "nosilci" && S.razdelek === "datoteke") narisiMape();', os_js)
        self.assertIn('klic("spremljajMapo", [kaj])', os_js)
        # Ze od zagona (domaci zaslon kaze nedavne), ne sele po prvi menjavi razdelka.
        zagon = os_js.split("  function zacni() {", 1)[1]
        self.assertIn("narisiNedavneDomov();\n      spremljajDatoteke();", zagon)
        spremenjene = os_js.split("  function datotekeSpremenjene(pogled) {", 1)[1].split("  function odtisDatotek(", 1)[0]
        self.assertIn("odpriMapo(S.pot, true)", spremenjene)
        self.assertIn("odpriNedavne(true)", spremenjene)
        mapa = os_js.split("  function odpriMapo(pot, tiho) {", 1)[1].split("  function narisiNedavneDomov()", 1)[0]
        self.assertIn("if (tiho && !r.napaka && odtisDatotek(r.elementi) === S.mapaOdtis) return;", mapa)
        self.assertIn("if (prej) poTihiOsvezitvi(prej);", mapa)
        # Datoteka, ki se prenasa: popravi se samo njena vrstica, seznam se ne prerise.
        self.assertIn("if (tiho && !r.napaka && posodobiVrstice(S.mapaElementi, r.elementi)) { S.mapaOdtis = odtisDatotek(r.elementi); return; }", mapa)
        vrstice = os_js.split("  function posodobiVrstice(stari, novi) {", 1)[1].split("  // Po tihi osvezitvi", 1)[0]
        self.assertIn("if (stari[i].pot !== novi[i].pot || stari[i].mapa !== novi[i].mapa) return false;", vrstice)
        self.assertIn('polje.textContent = podatkiDatoteke(d);', vrstice)
        # Iste vrstice ostanejo na istem mestu zaslona: sidro je prva vidna vrstica.
        sidro = os_js.split("  function poTihiOsvezitvi(prej) {", 1)[1].split("  function stanjePredOsvezitvijo() {", 1)[0]
        self.assertIn("drsnik.scrollTop += sidro.getBoundingClientRect().top - prej.sidroVrh;", sidro)

    def test_igre_v_oblaku_so_ponudba_ne_namestitev(self):
        # Ponudnik iger v oblaku je med Igrami kot ploscica; namesti se samo na uporabnikov klik v meniju ploscice.
        js = self.js
        self.assertIn('klic("igreOblak")', js)
        self.assertEqual(js.count('klic("igreOblakNamesti"'), 1)
        self.assertIn("function namestiOblak(o)", js)
        namesti = js[js.index("function namestiOblak(o)"):js.index("function meniPrograma(p, x, y)")]
        self.assertIn('klic("igreOblakNamesti", [o.id])', namesti)
        # Namestitev sprozi samo postavka menija - ne nalaganje strani in ne klik na ploscico.
        self.assertEqual(js.count("namestiOblak(o)"), 2, "definicija in ena sama postavka menija")
        self.assertIn('if (p.ponudnikOblaka) { meniOblaka(p, r.left + 12, r.bottom - 6); return; }', js)
        self.assertIn("function oznakaOblaka(ponudnik)", js)

    def test_enter_v_iskanju_odpre_program(self):
        """Na namizju Enter odpre program, ki se ujema (kot meni Start); splet je Shift+Enter. Hiter Enter pocaka na
        programe (I.poEnter), da ne odpre spleta samo zato, ker zadetki se niso prisli."""
        js, html = beri("assets", "os", "delovna.js"), beri("assets", "os", "delovna.html")
        for niz in ("function ocenaPrograma(p, ql)", "I.poEnter = true", 'e.key === "Enter" && e.shiftKey',
                    'izberiZadetek(programi.length ? { vrsta: "program", p: programi[0] } : nastPoImenu ? { vrsta: "program", p: nastPoImenu } :',
                    'if (!I.rocno) I.izbran = privzetiZadetek(I.zadetki.map(function (b) { return b._v; }), I.zadnji, I.nauceno);'):
            self.assertIn(niz, js)
        self.assertIn("Shift+Enter splet", besedila())
        self.assertIn("Shift+Enter web", besedila())
        self.assertIn("Shift+Enter splet", html)
        self.assertNotIn("Enter = splet", js + html)

    @unittest.skipUnless(shutil.which("node"), "node ni namescen")
    def test_neodziven_disk_ni_izginula_mapa(self):
        """Viseci disk: »Mapa se ne odziva.« s ponovnim poskusom, ne »Mape ni vec.«"""
        with open(os.path.join(KOREN, "assets", "os", "delovna.js"), encoding="utf-8") as f:
            js = f.read()
        def funkcija(ime):
            zacetek = js.index("  function " + ime + "(")
            return js[zacetek:js.index("\n  }\n", zacetek) + 5]
        koda = """
const assert = require("assert");
let D = { zahteva: 0 }, odgovor, izid, klicev = 0, prazenOpis = "", pocisceno = 0;
const t = k => k, $ = () => ({}), nic = () => {}, most = true, VL = { poti: [] };
const pogledVira = () => "x";
const pocistiIzbiro = () => { pocisceno++; }, oznaciVir = nic, spremljajVir = nic, datSporocilo = nic, drobtineLokalno = nic, izrisiDatoteke = nic, odtisVnosov = v => v.join(), document = {};
const klic = () => { klicev++; return Promise.resolve(odgovor); };
const nastaviVnose = (v, opis, napaka, znova) => { izid = [opis, !!napaka, typeof znova]; D.napaka = !!napaka; prazenOpis = opis; };
""" + "".join(map(funkcija, ("mapaNeOdziva", "osveziVirTiho", "odpriVir"))) + """
(async () => {
  for (const [napaka, pricakovano] of [["ne_odziva", ["mapaNeOdziva", true, "function"]], ["ni_mape", ["niMape", true, "undefined"]],
                                       ["ni_dovoljenja", ["niDovoljenja", true, "undefined"]], ["", ["praznaMapa", false, "undefined"]]]) {
    odgovor = { napaka, elementi: [], pot: "/m" };
    odpriVir({ vrsta: "lokalno", pot: "/m" });
    await new Promise(r => setTimeout(r, 5));
    assert.deepStrictEqual(izid, pricakovano);
  }
  // Tiha osvezitev na visecem disku: sporocilo takoj, brez se enega cakanja; ze prikazano (z gumbom) ostane pri miru.
  odgovor = { napaka: "ne_odziva", elementi: [] }; klicev = 0; izid = null; pocisceno = 0;
  osveziVirTiho(); await new Promise(r => setTimeout(r, 5));
  assert.deepStrictEqual([klicev, izid], [1, ["mapaNeOdziva", true, "function"]]);
  izid = null;
  osveziVirTiho(); await new Promise(r => setTimeout(r, 5));
  assert.deepStrictEqual([klicev, izid, pocisceno], [2, null, 1]);
  // Prej »Mape ni vec«, zdaj viseci disk: sporocilo se zamenja in dobi gumb.
  nastaviVnose([], "niMape", true);
  osveziVirTiho(); await new Promise(r => setTimeout(r, 5));
  assert.deepStrictEqual(izid, ["mapaNeOdziva", true, "function"]);
  // Disk okreva s prazno mapo: opis je spet »Mapa je prazna«; ce nato spet obvisi, se sporocilo vrne.
  odgovor = { napaka: "", elementi: [] };
  osveziVirTiho(); await new Promise(r => setTimeout(r, 5));
  assert.deepStrictEqual([D.napaka, prazenOpis], [false, "praznaMapa"]);
  odgovor = { napaka: "ne_odziva", elementi: [] }; izid = null;
  osveziVirTiho(); await new Promise(r => setTimeout(r, 5));
  assert.deepStrictEqual(izid, ["mapaNeOdziva", true, "function"]);
})().catch(e => { console.error(e.message); process.exit(1); });
"""
        subprocess.run(["node", "-e", koda], check=True)

    @unittest.skipUnless(shutil.which("node"), "node ni namescen")
    def test_izbira_vec_datotek(self):
        """Datoteke: klik izbere eno, Ctrl+klik doda ali odvzame, Shift+klik izbere obseg od zadnje izbrane, Ctrl+A vse;
        dejanje na izbrani vrstici velja za vse izbrane, na neizbrani samo zanjo. Logiko pozenemo v node."""
        js = self.js
        pomozne = js[js.index("  function kljucVnosa(e)"):js.index("  function prikaziIzbiro()")]
        dejanje = js[js.index("  function zaDejanje(e)"):js.index("  // Desni klik na izbrano vrstico")]
        spust = js[js.index("  function smiselnSpust(poti, cilj)"):js.index("  function ciljSpusta(element, potCilja)")]
        koda = """
var assert = require("assert");
var jezik = "sl";
var vsi = ["a", "b", "c", "d", "e"].map(function (i) { return { ime: i, pot: "/m/" + i }; });
vsi.push({ ime: "s", smeti: "smet.1" }, { ime: "t", oddaljeno: true, id: "n1" });
var D = { izbrani: {}, sidro: "" };
function filtrirani() { return vsi; }
""" + pomozne + dejanje + spust + """
function izbrana() { return izbraniVnosi().map(function (e) { return e.ime; }).sort().join(""); }
izberiSamo(vsi[1]); assert.strictEqual(izbrana(), "b");
preklopiIzbiro(vsi[3]); assert.strictEqual(izbrana(), "bd");
preklopiIzbiro(vsi[1]); assert.strictEqual(izbrana(), "d");
izberiSamo(vsi[1]); izberiObseg(vsi[3]); assert.strictEqual(izbrana(), "bcd");
izberiObseg(vsi[0]); assert.strictEqual(izbrana(), "ab");
D.sidro = "p:/ni"; izberiObseg(vsi[2]); assert.strictEqual(izbrana(), "c");
izberiVse(); assert.strictEqual(izbraniVnosi().length, 7);
assert.strictEqual(izbraniLokalni().length, 5);
assert.strictEqual(zaDejanje(vsi[0]).length, 5);
izberiSamo(vsi[0]); preklopiIzbiro(vsi[1]);
assert.deepStrictEqual(zaDejanje(vsi[4]), [vsi[4]]);
pocistiIzbiro(); assert.strictEqual(izbraniVnosi().length, 0); assert.strictEqual(D.sidro, "");
assert.deepStrictEqual([1, 2, 3, 4, 5, 11, 101, 102, 104, 105].map(steviloElementov),
  ["1 element", "2 elementa", "3 elementi", "4 elementi", "5 elementov", "11 elementov",
   "101 element", "102 elementa", "104 elementi", "105 elementov"]);
var T = { elem1: "{n} item", elemN: "{n} items" };
function t(k, z) { return T[k].split("{n}").join(z.n); }
jezik = "en"; assert.deepStrictEqual([1, 2].map(steviloElementov), ["1 item", "2 items"]);
assert.strictEqual(smiselnSpust(["/m/a"], "/m"), false);
assert.strictEqual(smiselnSpust(["/m/a"], "/m/a"), false);
assert.strictEqual(smiselnSpust(["/m/a"], "/m/a/b"), false);
assert.strictEqual(smiselnSpust(["/m/a"], "/m/b"), true);
assert.strictEqual(smiselnSpust(["/m/a", "/x/y"], "/m"), true);
"""
        subprocess.run(["node", "-e", koda], check=True)

    @unittest.skipUnless(shutil.which("node"), "node ni namescen")
    def test_iskanje_brez_sumnikov_in_safeer_os(self):
        """Iskanje na delovni povrsini ne gleda na sumnike (kot iskanje datotek), vec besed je lahko v poljubnem
        vrstnem redu, in najde tudi Safeer OS sam: razdelke glavnega okna in Scit."""
        js = self.js
        blok = js[js.index("  function ocenaPrograma(p, ql) {"):js.index("  function isci(q) {")]
        koda = """
var assert = require("assert");
var SafeerIskanje = require(process.argv[1]);
var BES = { ciljMedia: "Medijski center", ciljNaprave: "Naprave (Safeer Link)", ciljScit: "Ščit – zaščita za ves računalnik",
            ciljNastavitve: "Nastavitve Safeer OS", ciljZapiski: "Zapiski", ciljSporocila: "Sporočila", ciljSplet: "Splet v Safeer OS" };
function t(k) { return BES[k] || k; }
var D = { naprave: [{ id: "a", ime: "Dnevna soba", platforma: "tv" }, { id: "b", ime: "Lastnikov telefon", platforma: "phone" }] };
var P = { naprave: [{ id: "b", ime: "Lastnikov telefon", platforma: "phone" }, { id: "c", ime: "Pisarna", platforma: "windows" }] };
""" + blok + """
function b(q) { return besedeIskanja(q); }
// Kratka beseda samo na zacetku besede, daljsa kjerkoli; locila ne stejejo.
assert.deepStrictEqual(besedeIskanja("  Wi-Fi, C++ "), ["wi", "fi", "c"]);
assert.deepStrictEqual(besedeIskanja("++ ?"), []);
assert.ok(!ujemaZadetek("Sistemske nastavitve", b("tv")), "»tv« ni v »nastaviTVe«");
assert.ok(!ujemaZadetek("Razširitve", b("tv")));
assert.ok(ujemaZadetek("TV-Browser", b("tv")));
assert.ok(ujemaZadetek("Moj TV", b("tv")));
assert.ok(ujemaZadetek("LibreOffice Writer", b("office")), "daljsa beseda kjerkoli");
assert.ok(ujemaZadetek("Omrežje Wi-Fi", b("wi-fi")));
assert.ok(ujemaZadetek("Zvočne nastavitve", b("NASTAV zvoč")));
assert.ok(!ujemaZadetek("Karkoli", []), "brez besed ni zadetka");
assert.ok(ujemaZadetek("GIMP", b("g")) && !ujemaZadetek("Slike", b("k")));
assert.ok(ujemaZadetek("Zaslon nastavitve", b("nastavitve zaslona")), "sklon: zaslona -> Zaslon");
assert.ok(ujemaZadetek("Datoteka", b("datoteko")));
assert.ok(!ujemaZadetek("Zasebnost", b("zaslona")), "koren je vsaj »zaslo«");
assert.ok(ujemaZadetek("Zvok", b("zvoka")), "zvoka -> Zvok");
assert.ok(!ujemaZadetek("Zvok", b("zvez")), "pod 5 crk samo cela beseda");
assert.strictEqual(kljucIskanja("Ščit ŽIVJO đak Straße"), "scit zivjo dak strasse");
assert.strictEqual(kljucIskanja("Łódź Søren Æsop"), "lodz soren aesop");
assert.ok(ujemaVse("Zvočne nastavitve", b("zvocne")));
assert.ok(ujemaVse("Zvočne nastavitve", b("NASTAV zvoč")), "vec besed, poljuben vrstni red");
assert.ok(!ujemaVse("Zvočne nastavitve", b("zvocne tiskalnik")), "ujemati se morajo vse besede");
assert.strictEqual(ocenaPrograma({ ime: "Ščitnik" }, "scit"), 3);
assert.strictEqual(ocenaPrograma({ ime: "Moj Ščitnik" }, "scit"), 2);
assert.strictEqual(ocenaPrograma({ ime: "Zaščita" }, "scit"), 1);
assert.strictEqual(ocenaPrograma({ ime: "Urejevalnik" }, "scit"), 0);
// Safeer OS sam
assert.deepStrictEqual(safeerCilji(b("scit")).map(function (c) { return c.cilj; }), ["nastavitve#blokScit"]);
assert.deepStrictEqual(safeerCilji(b("ščit"))[0], { vrsta: "safeer", cilj: "nastavitve#blokScit", ime: "Ščit – zaščita za ves računalnik" });
assert.strictEqual(safeerCilji(b("oglasi"))[0].cilj, "nastavitve#blokScit");
assert.strictEqual(safeerCilji(b("filmi"))[0].cilj, "media");
assert.strictEqual(safeerCilji(b("telefon"))[0].cilj, "naprave");
assert.strictEqual(safeerCilji(b("posodobitve"))[0].cilj, "nastavitve");
assert.strictEqual(safeerCilji(b("shield"))[0].cilj, "nastavitve#blokScit");
assert.deepStrictEqual(safeerCilji(b("xyzq")), []);
assert.deepStrictEqual(safeerCilji(b("tv")).map(function (c) { return c.cilj; }), ["media"], "»tv« ni Nastavitve");
assert.deepStrictEqual(napraveZaIskanje(b("tv")).map(function (v) { return v.n.id; }), ["a"]);
assert.ok(safeerCilji(b("safeer")).length <= 4, "najvec stirje");
// Naprave iz Safeer Linka: po imenu ali po vrsti; naprava z datotekami pokaze datoteke, sicer programe
var n = napraveZaIskanje(b("dnevna"));
assert.deepStrictEqual(n.map(function (v) { return [v.n.id, v.datoteke, v.poImenu]; }), [["a", true, true]]);
n = napraveZaIskanje(b("televizor"));
assert.deepStrictEqual(n.map(function (v) { return [v.n.id, v.poImenu]; }), [["a", false]], "po vrsti naprave");
assert.deepStrictEqual(napraveZaIskanje(b("telefon")).map(function (v) { return v.n.id; }), ["b"], "ista naprava samo enkrat");
assert.strictEqual(napraveZaIskanje(b("telefon"))[0].datoteke, true, "kdor deli datoteke, pokaze datoteke");
assert.strictEqual(napraveZaIskanje(b("pisarna"))[0].datoteke, false, "brez datotek: programi");
assert.strictEqual(napraveZaIskanje(b("racunalnik"))[0].n.id, "c");
assert.deepStrictEqual(napraveZaIskanje(b("xyzq")), []);
assert.deepStrictEqual(napraveZaIskanje(b("dnevna telefon")), [], "vse besede na isti napravi");
// Enter brez izbire: program > Safeer OS > naprava po imenu; sicer prva vrstica (splet)
var splet = { vrsta: "splet" }, prog = { vrsta: "program" }, saf = { vrsta: "safeer" };
assert.strictEqual(privzetiZadetek([splet]), 0);
assert.strictEqual(privzetiZadetek([splet, saf, { vrsta: "naprava", poImenu: true }, prog, prog]), 3, "prvi program");
assert.strictEqual(privzetiZadetek([splet, saf, { vrsta: "naprava", poImenu: true }]), 1);
assert.strictEqual(privzetiZadetek([splet, { vrsta: "naprava", poImenu: true }, { vrsta: "datoteka" }]), 1);
assert.strictEqual(privzetiZadetek([splet, { vrsta: "naprava", poImenu: false }, { vrsta: "datoteka" }, { vrsta: "mediji" }]), 0,
                   "naprava po vrsti, datoteka in pot v Medijski center Enterja ne prevzamejo");
// Namera (lastnik 11. 10. 2026): sistem prepozna, ali uporabnik isce program, datoteko, sliko ali splet.
var dat = function (ime) { return { vrsta: "datoteka", d: { ime: ime, pot: "/h/" + ime } }; };
assert.strictEqual(privzetiZadetek([splet, dat("Dopust 2024.jpg")], "dopust"), 1, "ime slike se zacne z nizom");
assert.strictEqual(privzetiZadetek([splet, dat("Porocilo.pdf")], "porocilo.pdf"), 1, "datoteka s koncnico");
assert.strictEqual(privzetiZadetek([splet, dat("Recept za vreme.txt")], "vreme"), 0, "beseda sredi imena: splet");
assert.strictEqual(privzetiZadetek([splet, dat("vreme.txt")], "vreme"), 1);
assert.strictEqual(privzetiZadetek([splet, dat("rtvslo.si.txt"), prog], "rtvslo.si"), 0, "spletni naslov: splet");
assert.strictEqual(privzetiZadetek([splet, dat("Gimp navodila.pdf"), prog], "gimp"), 2, "program pred datoteko");
assert.strictEqual(privzetiZadetek([splet, { vrsta: "medij", d: { naslov: "Bohemian Rhapsody" } }], "bohemian"), 1);
assert.strictEqual(privzetiZadetek([splet, { vrsta: "zapisek", z: { naslov: "Nakupi" } }], "nakupi"), 1);
"""
        subprocess.run(["node", "-e", koda, os.path.join(KOREN, "assets", "os", "iskanje.js")], check=True)
        # Cilji so razdelki, ki jih glavno okno pozna; sidro bloka mora na strani obstajati.
        html = beri("assets", "os", "index.html")
        import re
        for cilj in re.findall(r'\["([a-z]+(?:#blok[A-Za-z]+)?)", "cilj[A-Za-z]+",', js):
            razdelek, _, sidro = cilj.partition("#")
            self.assertIn('data-razdelek="%s"' % razdelek, html, cilj)
            if sidro:
                self.assertIn('id="%s"' % sidro, html, cilj)
        self.assertIn('else if (v.vrsta === "safeer") klic("odpriRazdelek", [v.cilj]);', js)
        # Zapiski: zadetek odpre Zapiske pri tem zapisku.
        self.assertIn('klic("zapiskiSeznam", [q])', js)
        self.assertIn('else if (v.vrsta === "zapisek") klic("odpriRazdelek", ["zapisek:" + v.z.id]);', js)
        self.assertIn('if (kam.indexOf("zapisek:") === 0) {', beri("assets", "os", "os.js"))
        self.assertEqual(stevilo("skZapiski"), 6)
        os_js = beri("assets", "os", "os.js")
        self.assertIn('if (/^blok[A-Za-z]+$/.test(sidro)) setTimeout(function () {', os_js)
        for kljuc in ("skSafeer", "ciljMedia", "ciljNaprave", "ciljScit", "ciljNastavitve", "ciljZapiski", "ciljSporocila", "ciljSplet", "odpreSafeerOs",
                      "skNaprave", "napravaDatoteke", "napravaProgrami", "isciVMedijih", "odpreMedijski"):
            self.assertEqual(stevilo(kljuc), 6, kljuc)
        # Naprava odpre svoje datoteke (ali programe) na delovni povrsini; mediji vodijo v Medijski center z iskanim nizom.
        self.assertIn('else if (v.vrsta === "naprava") odpriNapravo(v);', js)
        self.assertIn('odpriVir({ vrsta: "naprava", id: v.n.id, ime: v.n.ime, pot: [] });', js)
        self.assertIn('else if (v.vrsta === "mediji") klic("odpriRazdelek", ["mediji:" + v.q]);', js)
        self.assertIn('if (kam.indexOf("mediji:") === 0) {', os_js)
        # Lastnik, 11. 10. 2026: lupa isce tudi po katalogu Medijskega centra - med tipkanjem samo v predpomnilniku na
        # disku (vsaka crka ne sme iti k virom po omrezju), film/serija odpre Medijski center, glasba/radio se predvaja.
        # Glavna lupa med tipkanjem ne sprasuje virov po omrezju; to sme samo iskanje v predvajalniku (medijIsci), ki
        # isce izrecno po medijih in pocaka, da uporabnik neha tipkati (lastnik, 11. 10. 2026).
        lupa = js.replace(js[js.index("  function medijIsci(q) {"):js.index("  function narisiMedijZadetke(q, seIscem) {")], "")
        self.assertNotIn('klic("mediaKatalog"', lupa)
        self.assertIn('q.length >= 3 ? klic("mediaIsciPredpomnilnik", [q])', js)
        self.assertIn('else if (v.vrsta === "katalog") odpriIzKataloga(v.k);', js)
        self.assertIn('klic("odpriRazdelek", ["mediji:" + (k.naslov || "")]);', js)
        self.assertIn('klic("mediaPredvajaj", [k.id])', js)
        # Lastnik, 11. 10. 2026: lupa najde tudi orodja za nastavitve sistema, v svoji skupini »Nastavitve«.
        self.assertEqual(stevilo("skNastavitve"), 6)
        self.assertIn('programi.nastavitve = vsi.filter(function (p) { return p.nastavitev; }).slice(0, 5);', js)
        self.assertIn('skupine.push({ naslov: t("skNastavitve")', js)
        # Filtra v ploscah uporabljata ista pravila kot iskanje.
        self.assertIn('if (besede.length && !ujemaVse(e.ime, besede)) return false;', js)
        self.assertIn('if (besede.length && !ujemaVse(p.ime + " " + (p.opis || ""), besede)) return false;', js)
        self.assertIn(".v-naprava {", beri("assets", "os", "delovna.css"))

    def test_poslji_na_napravo(self):
        """Datoteke na napravo v Linku: spust na napravo v stranskem seznamu in »Poslji na napravo …« v meniju. Odda jih
        Safeer Control; datoteke ostanejo, kjer so."""
        js = self.js
        # Cilj spusta je samo naprava, ki sprejme datoteko; seznam pride iz Controla.
        self.assertIn('klic("napraveZaPosiljanje")', js)
        self.assertIn('if (D.sprejmejo.some(function (x) { return x.id === n.id; })) ciljPosiljanja(g, n);', js)
        # Vlecenje iz Datotek dovoli samo premik: spust na napravo mora izbrati dovoljen ucinek, a nicesar ne premakne.
        blok = js[js.index("  function ciljPosiljanja(element, naprava) {"):js.index("  // Razlog neuspeha v jeziku strani")]
        self.assertIn('ev.dataTransfer.dropEffect = ev.dataTransfer.effectAllowed === "move" ? "move" : "copy";', blok)
        self.assertIn("posljiNaNapravo(naprava, poti);", blok)
        self.assertNotIn("premakniAliKopiraj", blok)
        self.assertNotIn("prilepiDatoteke", blok)
        # Meni: ena datoteka ali mapa in izbira vec (mape gredo cele, 18. 10. 2026); prve naprave neposredno, samo ko
        # je kaksna naprava, ki sprejme (vedenje preverja test_priljubljeno.MeniDelovnePovrsine).
        self.assertIn('postavkePosiljanja([e.pot]).forEach(function (p) { m.push(p); });', js)
        self.assertIn('postavkePosiljanja(lok.map(function (e) { return e.pot; })).forEach(function (p) { m.push(p); });', js)
        self.assertIn('klic("posljiNapravi", [naprava.id, poti])', js)
        self.assertIn('klic("posljiStanje", [id])', js)
        for kljuc in ("posljiNaNapravo", "posljiNa", "posCaka", "posNiNaprav", "posPosiljam", "posPosiljamN", "posPoslano", "posPoslanoN",
                      "posNapaka", "posN_naprava_ni_povezana", "posN_sredisce_ne_zna", "posN_naprava_pri_drugem_srediscu",
                      "posN_stari_control", "posN_ni_controla", "posN_hub_ni_znan", "posN_prazna_mapa", "posN_prevec_datotek",
                      "posN_prevelika", "posN_ni_prostora", "posN_naprava_zasedena", "posN_ni_datoteke",
                      "posN_naprava_ni_seznanjena", "posN_sredisce_naprave_ni_dosegljivo", "posN_posiljanje_ni_uspelo"):
            self.assertEqual(stevilo(kljuc), 6, kljuc)

    @unittest.skipUnless(shutil.which("node"), "node ni namescen")
    def test_besedilo_posiljanja(self):
        """Napredek, konec in razlog neuspeha: znana koda v jeziku strani, neznana s sporocilom Controla."""
        js = self.js
        blok = js[js.index("  // Razlog neuspeha v jeziku strani"):js.index("  // Datoteke odda Safeer Control")]
        koda = """
var assert = require("assert");
var jezik = "sl";
var BESEDILA = { sl: { posN_naprava_ni_povezana: "naprava ni povezana", posN_prevec_datotek: "prevec ({najvec})" }, en: { posN_stari_control: "restart" } };
function t(k, z) { var b = BESEDILA.sl[k] || BESEDILA.en[k] || k; Object.keys(z || {}).forEach(function (x) { b = b.split("{" + x + "}").join(z[x]); }); return b + (BESEDILA.sl[k] || BESEDILA.en[k] ? "" : JSON.stringify(z || {})); }
function steviloElementov(n) { return n + " el."; }
""" + blok + """
var tv = { id: "tv1", ime: "Televizor" };
assert.strictEqual(razlogPosiljanja({ koda: "naprava_ni_povezana" }), "naprava ni povezana");
assert.strictEqual(razlogPosiljanja({ koda: "prevec_datotek", najvec: 100 }), "prevec (100)");
assert.strictEqual(razlogPosiljanja({ koda: "stari_control" }), "restart", "prevod iz anglescine, ce ga v jeziku ni");
assert.strictEqual(razlogPosiljanja({ koda: "nekaj_novega", sporocilo: "Hub je odgovoril 500" }), "Hub je odgovoril 500");
assert.strictEqual(razlogPosiljanja({ koda: "nekaj_novega" }), "nekaj_novega");
assert.ok(razlogPosiljanja(null).indexOf("niUspelo") === 0);
assert.strictEqual(besediloPosiljanja({ stanje: "posiljam", datotek: 1, ime: "a.txt", odstotek: 42 }, tv),
                   'posPosiljam{"naprava":"Televizor","ime":"a.txt","odst":42}');
assert.strictEqual(besediloPosiljanja({ stanje: "posiljam", datotek: 3, poslanih: 1, ime: "b.txt", odstotek: 50, naprava: "Dnevna" }, tv),
                   'posPosiljamN{"naprava":"Dnevna","k":2,"n":3,"ime":"b.txt","odst":50}');
assert.strictEqual(besediloPosiljanja({ stanje: "posiljam", datotek: 3, poslanih: 3, ime: "c.txt" }, tv).indexOf('"k":3,"n":3') > 0, true);
assert.strictEqual(besediloPosiljanja({ stanje: "poslano", datotek: 1, ime: "a.txt" }, tv), 'posPoslano{"naprava":"Televizor","ime":"a.txt"}');
// Mape gredo zdaj cele (z vso vsebino): ni vec opombe »mape niso poslane«.
assert.strictEqual(besediloPosiljanja({ stanje: "poslano", datotek: 3, mape: 1 }, tv), 'posPoslanoN{"naprava":"Televizor","n":"3 el."}');
assert.strictEqual(besediloPosiljanja({ stanje: "napaka", koda: "naprava_ni_povezana" }, tv),
                   'posNapaka{"naprava":"Televizor","razlog":"naprava ni povezana"}');
"""
        subprocess.run(["node", "-e", koda], check=True)

    @unittest.skipUnless(shutil.which("node"), "node ni namescen")
    def test_tipkanje_skoci_na_ime(self):
        """Tipkanje v seznamu izbere prvo datoteko, ki se zacne z vtipkanim; po premoru se zacne znova."""
        js = self.js
        blok = js[js.index('  var tipkano = "", tipkanoCas = 0;'):js.index("  // Dejanje s tipkovnico velja za vse izbrane")]
        blok = js[js.index("  function kljucIskanja(s) {"):js.index("  function ujemaVse(besedilo, besede) {")] + blok
        koda = """
var assert = require("assert");
var ura = 1000; Date.now = function () { return ura; };
var vsi = ["Mapa", "poročilo.odt", "Pismo.txt", "pisarna", "u1.txt", "u3.txt", "Čaj.txt", "Žaga.txt"].map(function (i) { return { ime: i }; });
var D = { oznaci: "", oznaciVse: ["staro"] }, izrisov = 0;
function filtrirani() { return vsi; }
function izrisiDatoteke() { izrisov++; }
""" + blok + """
assert.strictEqual(skociNaIme("p"), true); assert.strictEqual(D.oznaci, "poročilo.odt"); assert.strictEqual(D.oznaciVse, null);
ura += 300; assert.strictEqual(skociNaIme("I"), true); assert.strictEqual(D.oznaci, "Pismo.txt");
ura += 300; skociNaIme("s"); skociNaIme("a"); assert.strictEqual(D.oznaci, "pisarna");
ura += 300; assert.strictEqual(skociNaIme("q"), false); assert.strictEqual(D.oznaci, "pisarna");
ura += 2000; skociNaIme("u"); assert.strictEqual(D.oznaci, "u1.txt");
ura += 100; skociNaIme("3"); assert.strictEqual(D.oznaci, "u3.txt");
// Brez sumnikov: »c« najde Čaj, »ž« in »z« najdeta Žago.
ura += 2000; skociNaIme("c"); assert.strictEqual(D.oznaci, "Čaj.txt");
ura += 2000; skociNaIme("z"); assert.strictEqual(D.oznaci, "Žaga.txt");
ura += 2000; skociNaIme("Ž"); assert.strictEqual(D.oznaci, "Žaga.txt");
assert.strictEqual(izrisov, 9);
"""
        subprocess.run(["node", "-e", koda], check=True)

    def test_razveljavi_v_datotekah(self):
        """Premik, kopija, v Smeti, preimenovanje in novo se dajo razveljaviti: gumb v obvestilu in Ctrl+Z."""
        js, py, css = self.js, beri("safeer_os.py"), beri("assets", "os", "delovna.css")
        for kljuc in ("razveljavi", "razveljavljeno", "nicZaRazveljaviti", "razveljavitevNiUspela", "preimenovano"):
            self.assertEqual(stevilo(kljuc), 6, "besedilo %s mora biti v vseh jezikih" % kljuc)
        for niz in ('klic("razveljaviDatoteke", [zapis])',
                    'zapomniDejanje({ vrsta: premakni ? "premik" : "kopija", pari: r.pari || [] })',
                    'zapomniDejanje({ vrsta: rezi ? "premik" : "kopija", pari: r.pari || [] })',
                    'zapomniDejanje({ vrsta: "smeti", idji: r.id ? [r.id] : [] })',
                    'zapomniDejanje({ vrsta: "smeti", idji: idji })',
                    'zapomniDejanje({ vrsta: "novo", pari: [["", nova]] })',
                    'zapomniDejanje({ vrsta: "preimenovanje", pari: [[o.pot, nova]] })',
                    '(ev.key === "z" || ev.key === "Z") && !ev.target.closest("input, textarea, select")',
                    'if (RZ.length) { m.push([t("razveljavi"), function () { razveljavi(); }]); m.push(["—"]); }'):
            self.assertIn(niz, js)
        # Obvestilo z gumbom ostane dlje; prazno dejanje (npr. Smeti drugega nosilca brez id-ja) gumba ne dobi.
        self.assertIn("}, dejanje ? 9000 : 4200);", js)
        self.assertIn("if (!zapis || !((zapis.pari && zapis.pari.length) || (zapis.idji && zapis.idji.length))) return null;", js)
        self.assertIn(".obvestilo button {", css)
        self.assertIn('"razveljaviDatoteke": lambda: os_datoteke.razveljavi(a[0] if a and isinstance(a[0], dict) else {})', py)

    def test_izbira_vec_datotek_v_vmesniku(self):
        js, css = self.js, beri("assets", "os", "delovna.css")
        for niz in ("function meniVec(x, y)", "function vOdlozisceVec(vnosi, rezi)", "function vSmetiVec(vnosi)",
                    "function obnoviIzSmetiVec(vnosi)", "ev.preventDefault(); izberiVse(); oznaciIzbrano();",
                    "if (ev.shiftKey) izberiObseg(e); else if (ev.ctrlKey || ev.metaKey) preklopiIzbiro(e); else izberiSamo(e);",
                    'r.setAttribute("aria-selected", D.vidni && D.vidni[j] && jeIzbran(D.vidni[j]) ? "true" : "false");'):
            self.assertIn(niz, js)
        for kljuc in ("kopirajN", "izreziN", "vSmetiN", "obnoviN", "izbranoN", "pocistiIzbiro", "delnoUspelo",
                      "premaknjenoV", "kopiranoV", "vSmetiVecOk", "obnovljenoN"):
            self.assertEqual(stevilo(kljuc), 6, "besedilo %s mora biti v vseh jezikih" % kljuc)
        # Vrstice in naslovi plosc se ne oznacijo kot besedilo (WebKitGTK potrebuje predpono).
        self.assertIn(".seznam tbody tr { cursor: pointer; user-select: none; -webkit-user-select: none; }", css)
        self.assertRegex(css, r"\.glava h2 \{[^}]*-webkit-user-select: none;")
        self.assertIn(".seznam tbody tr.spusti", css)

    def test_vlecenje_datotek_med_programi(self):
        """V Datotekah je spust premik; datoteke iz drugega programa (Nemo) se kopirajo, njihove poti pa pove Safeer OS,
        ker jih WebKitGTK strani ne. Vlecenje ven zacne Safeer OS kot pravo vlecenje namizja: vlecenje strani bi poleg
        seznama naslovov ponudilo _NETSCAPE_URL, iz katerega Nemo naredi bliznjico (.desktop) namesto kopije."""
        js, py = self.js, beri("safeer_os.py")
        vrstica = js[js.index('      tr.addEventListener("dragstart"'):js.index('      if (e.mapa) ciljSpusta(tr')]
        self.assertIn("if (VL.sistemsko) {", vrstica)
        self.assertLess(vrstica.index("ev.preventDefault();"), vrstica.index('klic("zacniVlecenje", [VL.poti])'))
        self.assertNotIn("text/uri-list", vrstica, "vlecenje strani ne sme ponuditi naslovov (Nemo naredi bliznjico)")
        self.assertNotIn("text/plain", vrstica, "vlecenje strani ne sme ponuditi besedila (Nemo naredi datoteko z besedilom)")
        spust = js[js.index("  function ciljSpusta(element, potCilja)"):js.index("  function premakniAliKopiraj(poti, cilj, premakni)")]
        # Iz Datotek: premik; z drzanim Ctrl vir dovoli samo kopiranje (ev.ctrlKey je med vlecenjem vedno true).
        self.assertIn("if (poti.length) premakniAliKopiraj(poti, cilj, !samoKopija(ev));", spust)
        self.assertIn('function samoKopija(ev) { return !!ev.dataTransfer && ev.dataTransfer.effectAllowed === "copy"; }', js)
        self.assertNotIn("ev.ctrlKey", spust)
        self.assertIn('klic("spusceneDatoteke")', spust)
        self.assertIn("if (z.length) premakniAliKopiraj(z, cilj, false);", spust)         # od drugod: kopija
        self.assertIn('else if (vrsta === "vlecenjeKoncano") koncajVlecenje(', js)
        self.assertIn("VL.sistemsko = !!z.vlecenjeDatotek;", js)
        # Stolpec je cilj samo med premikanjem plosce; spust mimo cilja nima ucinka.
        self.assertIn('s.addEventListener("dragover", function (e) { if (!vlecemPlosco) return;', js)
        self.assertIn('e.dataTransfer.dropEffect = "none";', js)
        # Safeer OS: poti si zapomni pogled delovne povrsine in Sporocil (priloge, 15. 10. 2026); ven ponudi samo
        # standardni seznam naslovov.
        self.assertIn('if stran.startswith(("delovna.html", "index.html")):', py)
        # GTK4: poti iz Gdk.Drop ob vstopu (DropControllerMotion spusta ne prevzame - spust ostane WebKitu).
        self.assertIn("vlecenje = Gtk.DropControllerMotion()", py)
        self.assertIn('vlecenje.connect("enter", lambda k, *_a: self._na_vlecene_podatke(pogled, k.get_drop()))', py)
        zacni = py[py.index("    def _zacni_vlecenje(self, pogled, poti)"):py.index("    def _na_vlecenje_ni_uspelo(")]
        self.assertIn('Gdk.ContentProvider.new_for_bytes(\n                "text/uri-list"', zacni)
        self.assertIn("Gdk.DragAction.COPY | Gdk.DragAction.MOVE", zacni)
        self.assertEqual(zacni.count("Gdk.ContentProvider."), 1, "samo text/uri-list - brez posebnih oblik")
        self.assertNotIn('"drag-data-delete"', py, "po spustu ne brisemo nicesar: premik opravi ciljni program")
        self.assertIn('"zacniVlecenje": lambda: self._zacni_vlecenje(pogled, a[0] if a else [])', py)
        self.assertIn('"spusceneDatoteke": self._spuscene_datoteke', py)
        self.assertIn('"vlecenjeDatotek": self._vlecenje_na_voljo()', py)

    def test_most_nima_podvojenih_metod(self):
        # V slovarju metod mostu je bil "splet" zapisan dvakrat (zadnji tiho prepise prvega). Ista metoda na dveh
        # mestih pomeni, da se popravek na enem ne prime - zato vsak slovar v safeer_os.py pregledamo.
        import ast
        drevo = ast.parse(beri("safeer_os.py"))
        podvojeni = []
        for vozel in ast.walk(drevo):
            if isinstance(vozel, ast.Dict):
                kljuci = [k.value for k in vozel.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)]
                podvojeni += sorted({k for k in kljuci if kljuci.count(k) > 1})
        self.assertEqual(podvojeni, [])

    def test_stran_je_v_paketu(self):
        self.assertIn('cp -a "$ROOT/assets/os"', beri("packaging", "install_os_payload.sh"))


class TestTemaCinnamon(unittest.TestCase):
    def test_datoteke_teme(self):
        for pot in ("Safeer-Cinnamon/index.theme", "Safeer-Cinnamon/cinnamon/cinnamon.css",
                    "Safeer-Cinnamon/cinnamon/theme.json", "Safeer-Cinnamon/gtk-3.0/gtk.css",
                    "Safeer-Cinnamon/gtk-4.0/gtk.css", "Safeer-Cinnamon-Kontrast/cinnamon/cinnamon.css",
                    "Safeer-Cinnamon-Kontrast/gtk-3.0/gtk.css", "Safeer-Cinnamon-Kontrast/gtk-4.0/gtk.css",
                    "Safeer-Cinnamon/cinnamon/sredstva/stikalo-vklopljeno.svg", "Safeer-Cinnamon/cinnamon/sredstva/polje-izbrano.svg",
                    "plank/dock.theme", "ozadje/safeer-gore-3840x2160.png", "ozadje/safeer-gore-16-9.svg",
                    "COPYING", "safeer-cinnamon", "izbira"):
            self.assertTrue(os.path.isfile(os.path.join(TEMA, pot)), pot)
        # Temna razlicica je ista datoteka (tema je samo temna): GTK jo izbere, ko program zahteva temno.
        for tema in ("Safeer-Cinnamon", "Safeer-Cinnamon-Kontrast"):
            for gtk in ("gtk-3.0", "gtk-4.0"):
                self.assertEqual(beri("packaging", "tema-cinnamon", tema, gtk, "gtk.css"),
                                 beri("packaging", "tema-cinnamon", tema, gtk, "gtk-dark.css"), "%s/%s" % (tema, gtk))

    def test_licenca_navaja_izvor(self):
        c = beri("packaging", "tema-cinnamon", "COPYING")
        for niz in ("GPL-3.0", "CBlue", "Bundy01", "cloweling", "Mint-Y"):
            self.assertIn(niz, c)

    def test_uvozi_obstojeco_osnovo(self):
        css = beri("packaging", "tema-cinnamon", "Safeer-Cinnamon", "cinnamon", "cinnamon.css")
        self.assertIn('@import url("/usr/share/themes/Mint-Y-Dark-Blue/cinnamon/cinnamon.css")', css)
        for gtk in ("gtk-3.0", "gtk-4.0"):
            self.assertIn("Mint-Y-Dark-Blue/%s/gtk.css" % gtk, beri("packaging", "tema-cinnamon", "Safeer-Cinnamon", gtk, "gtk.css"))
            # Kontrast je Safeer Cinnamon z dopolnitvami, ne locena tema.
            self.assertIn('@import url("/usr/share/themes/Safeer-Cinnamon/%s/gtk.css")' % gtk,
                          beri("packaging", "tema-cinnamon", "Safeer-Cinnamon-Kontrast", gtk, "gtk.css"))

    def test_gtk3_brez_focus_visible(self):
        # GTK 3 ne pozna :focus-visible; neznana psevdo-razred bi razveljavil celo pravilo.
        self.assertNotIn(":focus-visible", beri("packaging", "tema-cinnamon", "Safeer-Cinnamon", "gtk-3.0", "gtk.css"))

    def test_slike_lupine_obstajajo(self):
        # Slika, ki je ni, v lupini pusti prazno stikalo ali polje (brez napake).
        for tema in ("Safeer-Cinnamon", "Safeer-Cinnamon-Kontrast"):
            css = beri("packaging", "tema-cinnamon", tema, "cinnamon", "cinnamon.css")
            for slika in re.findall(r'url\("(sredstva/[^"]+)"\)', css):
                self.assertTrue(os.path.isfile(os.path.join(TEMA, tema, "cinnamon", slika)), slika)

    def test_obrobe_oken_v_paleti(self):
        # Obrobe oken rise Mint-Y (metacity), barve pa vzame iz teme GTK po teh imenih - brez njih ostanejo Mintove.
        css = beri("packaging", "tema-cinnamon", "Safeer-Cinnamon", "gtk-3.0", "gtk.css")
        for ime in ("wm_bg", "wm_title", "wm_border", "wm_icon_bg", "wm_icon_close_bg", "wm_button_hover_bg", "selected_bg_color"):
            self.assertRegex(css, r"@define-color %s #[0-9a-f]{6};" % ime)

    # ------------------------------------------------------------------ ukaz safeer-cinnamon v laznem okolju
    APPLETI = ("['panel1:left:0:menu@cinnamon.org:0', 'panel1:left:2:grouped-window-list@cinnamon.org:2', "
               "'panel1:right:5:calendar@cinnamon.org:13']")
    ZACETNO = ("org.cinnamon.desktop.interface gtk-theme 'Mint-Y-Dark-Aqua'\n"
               "org.cinnamon.desktop.interface icon-theme 'Mint-Y-Aqua'\n"
               "org.cinnamon.desktop.interface text-scaling-factor 1.0\n"
               "org.cinnamon.desktop.wm.preferences theme 'Mint-Y'\n"
               "org.cinnamon.theme name 'Mint-Y-Dark-Aqua'\n"
               "org.cinnamon.desktop.background picture-uri 'file:///home/u/moje.jpg'\n"
               "org.cinnamon.desktop.background picture-options 'zoom'\n"
               "org.cinnamon.desktop.background.slideshow slideshow-enabled true\n"
               "org.cinnamon panels-enabled ['1:0:bottom']\n"
               "org.cinnamon enabled-applets " + APPLETI + "\n"
               "org.gnome.desktop.interface color-scheme 'default'\n")
    DOCK = "/net/launchpad/plank/docks/dock1/"

    def _okolje(self, tmp):
        """Lazni gsettings/dconf/plank ... in zacasni koren sistema (SAFEER_CINNAMON_KOREN), da je izid enak na vsakem
        racunalniku. Vrne slovar: env, db (gsettings), dconf, dom, koren, mapa (nastavitve ukaza), spices."""
        bin_, dom, koren = os.path.join(tmp, "bin"), os.path.join(tmp, "dom"), os.path.join(tmp, "koren")
        db, dconf = os.path.join(tmp, "db"), os.path.join(tmp, "dconf.json")
        os.makedirs(bin_)
        os.makedirs(os.path.join(dom, ".config", "autostart"))
        with open(db, "w") as f:
            f.write(self.ZACETNO)
        lazno = {
            "gsettings": '#!/usr/bin/env bash\nDB="%s"\ncase "$1" in\n list-keys) grep "^$2 " "$DB" | awk \'{print $2}\';;\n'
                         ' get) grep "^$2 $3 " "$DB" | cut -d" " -f3-;;\n set) grep -v "^$2 $3 " "$DB" > "$DB.t"; '
                         'echo "$2 $3 $4" >> "$DB.t"; mv "$DB.t" "$DB";;\nesac\n' % db,
            # dconf z zapisom v datoteko: write/read/dump/load/reset kot pravi (dovolj za nastavitve docka).
            "dconf": '#!/usr/bin/env python3\nimport json, os, sys\nDB = %r\n'
                     'd = json.load(open(DB)) if os.path.exists(DB) else {}\nu, a = sys.argv[1], sys.argv[2:]\n'
                     'if u == "write": d[a[0]] = a[1]\nelif u == "read": print(d.get(a[0], ""))\n'
                     'elif u == "reset": d = {k: v for k, v in d.items() if not k.startswith(a[-1])}\n'
                     'elif u == "dump":\n    print("[/]")\n    for k, v in sorted(d.items()):\n'
                     '        if k.startswith(a[0]): print("%%s=%%s" %% (k[len(a[0]):], v))\n'
                     'elif u == "load":\n    for v in sys.stdin:\n'
                     '        if "=" in v and not v.startswith("["):\n'
                     '            k, x = v.rstrip("\\n").split("=", 1)\n            d[a[0] + k] = x\n'
                     'json.dump(d, open(DB, "w"))\n' % dconf,
            "pgrep": "#!/bin/sh\nexit 1\n", "pkill": "#!/bin/sh\nexit 0\n", "setsid": "#!/bin/sh\nexit 0\n",
            "safeer-os": "#!/bin/sh\nexit 0\n", "plank": "#!/bin/sh\nexit 0\n", "xev": "#!/bin/sh\nexit 0\n",
            "notify-send": "#!/bin/sh\nexit 0\n", "sleep": "#!/bin/sh\nexit 0\n",
            "xrandr": "#!/bin/sh\necho \"Screen 0: minimum 320 x 200, current 1920 x 1080, maximum 16384 x 16384\"\n",
        }
        for ime, vsebina in lazno.items():
            p = os.path.join(bin_, ime)
            with open(p, "w") as f:
                f.write(vsebina)
            os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
        # Koren sistema: ozadja, tema docka, tema Kontrast za GTK, ikone Papirus in nekaj programov.
        os.makedirs(os.path.join(koren, "usr", "share", "backgrounds", "safeer"))
        for ime in ("safeer-jezero.jpg", "safeer-aurora.jpg", "safeer-zora.jpg"):
            shutil.copyfile(os.path.join(TEMA, "ozadje", ime), os.path.join(koren, "usr", "share", "backgrounds", "safeer", ime))
        os.makedirs(os.path.join(koren, "usr", "share", "safeer-cinnamon", "plank"))
        shutil.copyfile(os.path.join(TEMA, "plank", "dock.theme"), os.path.join(koren, "usr", "share", "safeer-cinnamon", "plank", "dock.theme"))
        os.makedirs(os.path.join(koren, "usr", "share", "themes", "Safeer-Cinnamon-Kontrast", "gtk-3.0"))
        os.makedirs(os.path.join(koren, "usr", "share", "icons", "Papirus-Dark"))
        apps = os.path.join(koren, "usr", "share", "applications")
        os.makedirs(apps)
        for ime in ("nemo", "firefox", "gimp", "safeer-os", "org.gnome.Terminal"):
            with open(os.path.join(apps, ime + ".desktop"), "w") as f:
                f.write("[Desktop Entry]\nName=%s\nExec=%s\n" % (ime, ime))
        # Uporabnik je imel pred vklopom svoj nabor v Planku, zagon Safeer OS ob prijavi in starejso temo Safeer OS.
        star = os.path.join(dom, ".config", "plank", "dock1", "launchers")
        os.makedirs(star)
        with open(os.path.join(star, "star.dockitem"), "w") as f:
            f.write("[PlankDockItemPreferences]\nLauncher=file:///usr/share/applications/x.desktop\n")
        for ime, vsebina in (("safeer-os.desktop", "[Desktop Entry]\nName=Safeer OS\nExec=safeer-os\n"),
                             ("safeer-tema.desktop", "[Desktop Entry]\nName=Safeer OS Tema\nExec=safeer-uveljavi-temo\n")):
            with open(os.path.join(dom, ".config", "autostart", ime), "w") as f:
                f.write(vsebina)
        # Seznam oken na pultu ima pripete programe (nastavitve appleta, ki jih Cinnamon ob odstranitvi appleta izbrise).
        spices = os.path.join(dom, ".config", "cinnamon", "spices", "grouped-window-list@cinnamon.org")
        os.makedirs(spices)
        with open(os.path.join(spices, "2.json"), "w") as f:
            f.write('{"pinned-apps": {"type": "generic", "value": ["nemo.desktop", "gimp.desktop"]}}')
        env = dict(os.environ, PATH=bin_ + os.pathsep + os.environ.get("PATH", ""), HOME=dom, XDG_CONFIG_HOME="",
                   XDG_DATA_HOME="", SAFEER_CINNAMON_BREZ_SISTEMA="1", SAFEER_CINNAMON_KOREN=koren)
        return {"env": env, "db": db, "dconf": dconf, "dom": dom, "koren": koren, "spices": os.path.join(spices, "2.json"),
                "mapa": os.path.join(dom, ".config", "safeer-cinnamon"), "avto": os.path.join(dom, ".config", "autostart"),
                "launcherji": star}

    def _ukaz(self, o, *argumenti):
        return subprocess.run(["bash", os.path.join(TEMA, "safeer-cinnamon"), *argumenti], env=o["env"], check=True,
                              capture_output=True, text=True).stdout

    @staticmethod
    def _vrednost(o, shema, kljuc):
        with open(o["db"]) as f:
            for vrstica in f:
                if vrstica.startswith("%s %s " % (shema, kljuc)):
                    return vrstica.split(" ", 2)[2].strip()
        return None

    @staticmethod
    def _dconf(o, kljuc):
        import json
        if not os.path.exists(o["dconf"]):
            return None
        with open(o["dconf"]) as f:
            return json.load(f).get(TestTemaCinnamon.DOCK + kljuc)

    def _kot_na_zacetku(self, o):
        with open(o["db"]) as f:
            self.assertEqual(sorted(f.read().splitlines()), sorted(self.ZACETNO.splitlines()))
        self.assertEqual(os.listdir(o["launcherji"]), ["star.dockitem"])
        self.assertEqual(sorted(os.listdir(o["avto"])), ["safeer-os.desktop", "safeer-tema.desktop"])
        with open(os.path.join(o["avto"], "safeer-os.desktop")) as f:
            self.assertEqual(f.read(), "[Desktop Entry]\nName=Safeer OS\nExec=safeer-os\n")
        with open(o["spices"]) as f:
            self.assertIn("gimp.desktop", f.read())
        # Ostane samo spomin na zadnje ozadje (za naslednji vklop).
        self.assertEqual(os.listdir(o["mapa"]), ["zadnje-ozadje"])

    def test_ikone_posodobitev_niso_scit(self):
        """Lastnik, 17. 10. 2026: Papirusovo ikono posodobitev (scit) je uporabnik imel za Safeer Scit. Ob vklopu dobi temo
        Safeer-Papirus-Dark (Papirus z nasimi ikonami posodobitev), ze vklopljena postavitev enkrat ob prijavi; izklop
        vrne prejsnje ikone. Brez nase teme ostane Papirus-Dark."""
        tmp = tempfile.mkdtemp()
        try:
            o = self._okolje(tmp)
            ikone = lambda: self._vrednost(o, "org.cinnamon.desktop.interface", "icon-theme")  # noqa: E731
            self._ukaz(o, "--profil", "delovna", "--ozadje", "ohrani")
            self.assertEqual(ikone(), "'Papirus-Dark'")
            nasa = os.path.join(o["koren"], "usr", "share", "icons", "Safeer-Papirus-Dark")
            os.makedirs(nasa)
            shutil.copyfile(os.path.join(TEMA, "ikone", "Safeer-Papirus-Dark", "index.theme"), os.path.join(nasa, "index.theme"))
            # Postavitev iz starejse razlicice (Papirus-Dark): prva prijava po nadgradnji preklopi, druga nic vec.
            self._ukaz(o, "--seja")
            self.assertEqual(ikone(), "'Safeer-Papirus-Dark'")
            subprocess.run(["gsettings", "set", "org.cinnamon.desktop.interface", "icon-theme", "'Papirus-Dark'"],
                           env=o["env"], check=True)
            self._ukaz(o, "--seja")
            self.assertEqual(ikone(), "'Papirus-Dark'")          # uporabnik je sam izbral Papirus-Dark
            self._ukaz(o, "--izklopi")
            self._kot_na_zacetku(o)
            self._ukaz(o)
            self.assertEqual(ikone(), "'Safeer-Papirus-Dark'")
            self._ukaz(o, "--izklopi")
            self.assertEqual(ikone(), "'Mint-Y-Aqua'")
            # Tudi postavitev z dockom (brez delovne povrsine) dobi nase ikone ob prvi prijavi po nadgradnji.
            self._ukaz(o, "--profil", "dock", "--ozadje", "ohrani")
            subprocess.run(["gsettings", "set", "org.cinnamon.desktop.interface", "icon-theme", "'Papirus-Dark'"],
                           env=o["env"], check=True)
            self._ukaz(o, "--dock")
            self.assertEqual(ikone(), "'Safeer-Papirus-Dark'")
            self._ukaz(o, "--izklopi")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_videz_pusti_pult_in_seznam_oken(self):
        """Privzeta postavitev (ukaz brez moznosti): tema, ikone in ozadje - pult, appleti, dock in zagoni ostanejo."""
        tmp = tempfile.mkdtemp()
        try:
            o = self._okolje(tmp)
            self._ukaz(o)
            self.assertEqual(self._vrednost(o, "org.cinnamon.theme", "name"), "'Safeer-Cinnamon'")
            self.assertEqual(self._vrednost(o, "org.cinnamon.desktop.interface", "gtk-theme"), "'Safeer-Cinnamon'")
            self.assertEqual(self._vrednost(o, "org.cinnamon.desktop.interface", "icon-theme"), "'Papirus-Dark'")
            self.assertEqual(self._vrednost(o, "org.cinnamon", "panels-enabled"), "['1:0:bottom']")
            self.assertEqual(self._vrednost(o, "org.cinnamon", "enabled-applets"), self.APPLETI)
            self.assertIn("safeer-jezero.jpg", self._vrednost(o, "org.cinnamon.desktop.background", "picture-uri"))
            # Diaprojekcija bi ozadje takoj zamenjala.
            self.assertEqual(self._vrednost(o, "org.cinnamon.desktop.background.slideshow", "slideshow-enabled"), "false")
            self.assertEqual(sorted(os.listdir(o["avto"])), ["safeer-os.desktop", "safeer-tema.desktop"])
            with open(os.path.join(o["avto"], "safeer-os.desktop")) as f:
                self.assertNotIn("Hidden=true", f.read())
            self.assertEqual(os.listdir(o["launcherji"]), ["star.dockitem"])
            self.assertIn("postavitev:   videz", self._ukaz(o, "--stanje"))
            # Uporabnik izbere drugo ozadje; po izklopu in ponovnem vklopu ga dobi nazaj (ne spet privzetega).
            self._ukaz(o, "--ozadje", "zora")
            self.assertIn("postavitev:   videz", self._ukaz(o, "--stanje"))
            self._ukaz(o, "--izklopi")
            self._kot_na_zacetku(o)
            self._ukaz(o)
            self.assertIn("safeer-zora.jpg", self._vrednost(o, "org.cinnamon.desktop.background", "picture-uri"))
            # "Moje ozadje" ostane na izbiro tudi po vklopu.
            self._ukaz(o, "--ozadje", "prejsnje")
            self.assertEqual(self._vrednost(o, "org.cinnamon.desktop.background", "picture-uri"), "'file:///home/u/moje.jpg'")
            self.assertEqual(self._vrednost(o, "org.cinnamon.desktop.background.slideshow", "slideshow-enabled"), "true")
            self._ukaz(o, "--izklopi")
            self._kot_na_zacetku(o)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_mintovi_privzeti_pripeti_niso_izbira_uporabnika(self):
        """Lastnik 17. 10. 2026: Mintovi privzeti pripeti programi (Firefox, Datoteke, Terminal) ne dolocijo docka -
        dock dobi nabor Safeer z nasim brskalnikom, Firefoxa ne vsilimo (trije brskalniki zmedejo)."""
        tmp = tempfile.mkdtemp()
        try:
            o = self._okolje(tmp)
            with open(o["spices"], "w") as f:
                f.write('{"pinned-apps": {"type": "generic", "value": ["nemo.desktop", "firefox.desktop", "org.gnome.Terminal.desktop"]}}')
            self._ukaz(o, "--profil", "dock")
            dock = sorted(os.listdir(o["launcherji"]))
            self.assertNotIn("firefox.dockitem", dock)
            self.assertIn("safeer-os.dockitem", dock)
            self.assertIn("nemo.dockitem", dock)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_obstojeci_dock_z_mintovimi_programi_dobi_nabor_safeer(self):
        """Dock, ki je pred 1.0.127 dobil Mintove privzete programe (Firefox, Datoteke, Terminal), ob nadgradnji enkrat
        dobi nabor Safeer; dock, ki ga je uporabnik prilagodil, ostane nespremenjen."""
        tmp = tempfile.mkdtemp()
        try:
            o = self._okolje(tmp)
            self._ukaz(o, "--profil", "dock")
            def mint(imena):
                for f in os.listdir(o["launcherji"]):
                    os.remove(os.path.join(o["launcherji"], f))
                for ime in imena:
                    with open(os.path.join(o["launcherji"], ime + ".dockitem"), "w") as f:
                        f.write("[PlankDockItemPreferences]\nLauncher=file:///usr/share/applications/%s.desktop\n" % ime)
            os.remove(os.path.join(o["mapa"], "dock-mint-preverjen"))   # dock iz casa pred 1.0.127
            mint(["firefox", "nemo", "org.gnome.Terminal"])
            self._ukaz(o, "--profil", "dock")
            dock = sorted(os.listdir(o["launcherji"]))
            self.assertNotIn("firefox.dockitem", dock)
            self.assertIn("safeer-os.dockitem", dock)
            # Samo enkrat: ce si uporabnik Firefox potem doda nazaj, ostane.
            mint(["firefox", "nemo"])
            self._ukaz(o, "--profil", "dock")
            self.assertIn("firefox.dockitem", os.listdir(o["launcherji"]))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        tmp = tempfile.mkdtemp()
        try:
            o = self._okolje(tmp)
            self._ukaz(o, "--profil", "dock")
            for f in os.listdir(o["launcherji"]):
                os.remove(os.path.join(o["launcherji"], f))
            os.remove(os.path.join(o["mapa"], "dock-mint-preverjen"))
            for ime in ("firefox", "gimp"):
                with open(os.path.join(o["launcherji"], ime + ".dockitem"), "w") as f:
                    f.write("[PlankDockItemPreferences]\nLauncher=file:///usr/share/applications/%s.desktop\n" % ime)
            self._ukaz(o, "--profil", "dock")
            self.assertEqual(sorted(os.listdir(o["launcherji"])), ["firefox.dockitem", "gimp.dockitem"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_dock_en_sam_seznam_oken(self):
        """Postavitev dock: pult gre na vrh, seznam oken z njega v dock (pripeti programi postanejo zacetni nabor);
        zamenjava postavitve in izklop vrneta pult, applet in njegove nastavitve."""
        tmp = tempfile.mkdtemp()
        try:
            o = self._okolje(tmp)
            self._ukaz(o, "--profil", "dock")
            self.assertEqual(self._vrednost(o, "org.cinnamon", "panels-enabled"), "['1:0:top']")
            appleti = self._vrednost(o, "org.cinnamon", "enabled-applets")
            self.assertNotIn("window-list", appleti)
            self.assertIn("menu@cinnamon.org", appleti)
            self.assertIn("calendar@cinnamon.org", appleti)
            # Nabor docka: programi, ki jih je imel uporabnik pripete na pultu, in Safeer OS; Plankov stari nabor caka.
            self.assertEqual(sorted(os.listdir(o["launcherji"])), ["gimp.dockitem", "nemo.dockitem", "safeer-os.dockitem"])
            self.assertEqual(self._dconf(o, "dock-items"), "['nemo.dockitem', 'gimp.dockitem', 'safeer-os.dockitem']")
            self.assertEqual(self._dconf(o, "pinned-only"), "false")
            # Privzeto kot pri lastniku (11. 10. 2026): desni rob, prozorna tema (brez sivega traku), skrivanje vklopljeno.
            self.assertEqual(self._dconf(o, "theme"), "'Transparent'")
            self.assertEqual(self._dconf(o, "position"), "'right'")
            # Velikost ikon po zaslonu (lazni zaslon 1920 x 1080): 44 px.
            self.assertEqual(self._dconf(o, "icon-size"), "44")
            self.assertEqual(self._dconf(o, "hide-mode"), "'intelligent'")
            # Dock se ob prijavi zazene prek safeer-cinnamon --dock (pocaka na ustaljen zaslon), ne neposredno.
            with open(os.path.join(o["avto"], "safeer-cinnamon-dock.desktop")) as f:
                self.assertIn("Exec=safeer-cinnamon --dock", f.read())
            self.assertFalse(os.path.exists(os.path.join(o["avto"], "safeer-cinnamon.desktop")), "delovna povrsina ni del postavitve dock")
            with open(os.path.join(o["avto"], "safeer-os.desktop")) as f:
                self.assertNotIn("Hidden=true", f.read())
            self.assertIn("postavitev:   dock", self._ukaz(o, "--stanje"))
            # Vecje besedilo poveca tudi ikone docka; kar uporabnik nastavi sam, ostane.
            self._ukaz(o, "--vecji-tekst", "150")
            self.assertEqual(self._vrednost(o, "org.cinnamon.desktop.interface", "text-scaling-factor"), "1.5")
            self.assertEqual(self._dconf(o, "icon-size"), "44", "lazni pgrep: dock ne tece, zato se ne prilagaja")
            self._ukaz(o, "--obicajen-tekst")
            self.assertEqual(self._vrednost(o, "org.cinnamon.desktop.interface", "text-scaling-factor"), "1.0")
            # Cinnamon ob odstranitvi appleta izbrise njegove nastavitve; uporabnik si dock prilagodi.
            os.remove(o["spices"])
            subprocess.run(["dconf", "write", self.DOCK + "icon-size", "52"], env=o["env"], check=True)
            os.remove(os.path.join(o["launcherji"], "gimp.dockitem"))          # uporabnik Firefox povlece iz docka
            # Nazaj na "samo videz": pult dol, seznam oken s pripetimi programi nazaj, dock ugasnjen, a zapomnjen.
            self._ukaz(o, "--profil", "videz")
            self.assertEqual(self._vrednost(o, "org.cinnamon", "panels-enabled"), "['1:0:bottom']")
            self.assertEqual(self._vrednost(o, "org.cinnamon", "enabled-applets"), self.APPLETI)
            with open(o["spices"]) as f:
                self.assertIn("gimp.desktop", f.read())
            self.assertFalse(os.path.exists(os.path.join(o["avto"], "safeer-cinnamon-dock.desktop")))
            self.assertEqual(os.listdir(o["launcherji"]), ["star.dockitem"])
            self.assertTrue(os.path.isdir(os.path.join(o["mapa"], "dock-nas", "launchers")))
            # Spet dock: tak, kot ga je uporabnik pustil (52 px ostane njegovih, Firefoxa mu ne vsilimo nazaj).
            self._ukaz(o, "--profil", "dock")
            self.assertEqual(sorted(os.listdir(o["launcherji"])), ["nemo.dockitem", "safeer-os.dockitem"])
            self.assertEqual(self._dconf(o, "icon-size"), "52")
            with open(os.path.join(o["mapa"], "dock-nastavljeno")) as f:
                self.assertIn("ikone=uporabnik", f.read())
            self.assertNotIn("window-list", self._vrednost(o, "org.cinnamon", "enabled-applets"))
            self._ukaz(o, "--izklopi")
            self._kot_na_zacetku(o)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_gumb_pokazi_namizje_v_kotu_pulta(self):
        """Postavitvi z dockom dodata gumb Pokazi namizje skrajno desno na pult; videz in izklop ga odstranita, uporabnikov
        obstojeci gumb se ne podvoji (lastnik, 14. 10. 2026)."""
        tmp = tempfile.mkdtemp()
        try:
            o = self._okolje(tmp)
            for profil in ("dock", "delovna"):
                self._ukaz(o, "--profil", profil)
                appleti = self._vrednost(o, "org.cinnamon", "enabled-applets")
                self.assertEqual(appleti.count("show-desktop@cinnamon.org"), 1, profil)
                vnos = [a for a in appleti.strip("[]").split(", ") if "show-desktop" in a][0].strip("'")
                pult, stran, mesto = vnos.split(":")[:3]
                desno = [int(a.strip("'").split(":")[2]) for a in appleti.strip("[]").split(", ")
                         if a.strip("'").split(":")[:2] == [pult, "right"]]
                self.assertEqual((stran, int(mesto)), ("right", max(desno)))       # skrajno desno
            self._ukaz(o, "--profil", "videz")
            self.assertNotIn("show-desktop", self._vrednost(o, "org.cinnamon", "enabled-applets"))
            self._ukaz(o, "--profil", "dock")
            self._ukaz(o, "--izklopi")
            self._kot_na_zacetku(o)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _z_appleti(self, appleti, preizkus):
        """Pozene preizkus(o) v laznem okolju z drugacnim zacetnim seznamom appletov pulta."""
        tmp = tempfile.mkdtemp()
        try:
            self.APPLETI = appleti
            self.ZACETNO = TestTemaCinnamon.ZACETNO.replace(TestTemaCinnamon.APPLETI, appleti)
            preizkus(self._okolje(tmp))
        finally:
            self.APPLETI, self.ZACETNO = TestTemaCinnamon.APPLETI, TestTemaCinnamon.ZACETNO
            shutil.rmtree(tmp, ignore_errors=True)

    def _appleti(self, o):
        return [a.strip("'") for a in self._vrednost(o, "org.cinnamon", "enabled-applets").strip("[]").split(", ")]

    def _desno(self, o):
        """{uuid: mesto} desnega dela pulta panel1."""
        return {a.split(":")[3]: int(a.split(":")[2]) for a in self._appleti(o) if a.split(":")[:2] == ["panel1", "right"]}

    def _pisi_appleti(self, o, appleti):
        subprocess.run(["gsettings", "set", "org.cinnamon", "enabled-applets", repr(appleti)], env=o["env"], check=True)

    def test_gumb_pokazi_namizje_namesto_cornerbar(self):
        """Mintov tanek trak »cornerbar« v kotu prav tako pokaze namizje: postavitev z dockom ga skrije, nas gumb je edini
        in skrajno desno (za uro), desni del pulta brez luknje; izklop vrne seznam appletov in nastavitve traku bajt za
        bajtom (lastnik, 16. 10. 2026: obdrzimo samo nasega)."""
        trak = "panel1:right:4:cornerbar@cinnamon.org:14"
        appleti = TestTemaCinnamon.APPLETI.replace("'panel1:right:5:calendar", "'%s', 'panel1:right:5:calendar" % trak)

        def preizkus(o):
            nast = os.path.join(o["dom"], ".config", "cinnamon", "spices", "cornerbar@cinnamon.org", "14.json")
            os.makedirs(os.path.dirname(nast))
            with open(nast, "w") as f:
                f.write('{"action": {"type": "combobox", "value": "show-desktop"}}')
            for profil in ("dock", "delovna", "delovna"):          # tudi menjava in ponoven vklop
                self._ukaz(o, "--profil", profil)
                vrednost = self._vrednost(o, "org.cinnamon", "enabled-applets")
                self.assertNotIn("cornerbar", vrednost, profil)
                self.assertEqual(vrednost.count("show-desktop@cinnamon.org"), 1, profil)
                desno = self._desno(o)
                self.assertEqual(desno["calendar@cinnamon.org"], 4, profil)          # luknjo za trakom zapre
                self.assertEqual(desno["show-desktop@cinnamon.org"], 5, profil)      # za uro, v kotu
                self.assertEqual(max(desno.values()), 5, profil)
                with open(os.path.join(o["mapa"], "cornerbar-skrit")) as f:
                    self.assertEqual(f.read().split("\t")[0], trak)
            os.remove(nast)                       # Cinnamon ob odstranitvi appleta izbrise njegove nastavitve
            self._ukaz(o, "--izklopi")
            self.assertEqual(self._vrednost(o, "org.cinnamon", "enabled-applets"), appleti)
            with open(nast) as f:
                self.assertEqual(f.read(), '{"action": {"type": "combobox", "value": "show-desktop"}}')
            self._kot_na_zacetku(o)
        self._z_appleti(appleti, preizkus)

    def test_cornerbar_v_kotu_videz_vrne_na_mesto(self):
        """Trak skrajno desno (za uro): videz ga vrne na isto mesto in na isto mesto v seznamu, dvakratni dodaj nicesar ne
        spremeni (testni PC, 14. 10. 2026: trak v samem kotu)."""
        appleti = TestTemaCinnamon.APPLETI[:-1] + ", 'panel1:right:6:cornerbar@cinnamon.org:14']"

        def preizkus(o):
            self._ukaz(o, "--profil", "dock")
            po_dodaj = self._vrednost(o, "org.cinnamon", "enabled-applets")
            self.assertNotIn("cornerbar", po_dodaj)
            self.assertEqual(self._desno(o), {"calendar@cinnamon.org": 5, "show-desktop@cinnamon.org": 6})
            gumb = [a for a in self._appleti(o) if "show-desktop" in a][0]
            self.assertNotEqual(gumb.split(":")[4], "14")                 # ne dobi stevilke skritega traku
            self._ukaz(o, "--profil", "dock")
            self.assertEqual(self._vrednost(o, "org.cinnamon", "enabled-applets"), po_dodaj)   # idempotentno
            self._ukaz(o, "--profil", "videz")
            self.assertNotIn("show-desktop", self._vrednost(o, "org.cinnamon", "enabled-applets"))
            self.assertIn("'panel1:right:6:cornerbar@cinnamon.org:14'", self._vrednost(o, "org.cinnamon", "enabled-applets"))
            self.assertFalse(os.path.exists(os.path.join(o["mapa"], "cornerbar-skrit")))
            self._ukaz(o, "--izklopi")
            self.assertEqual(self._vrednost(o, "org.cinnamon", "enabled-applets"), appleti)
            self._kot_na_zacetku(o)
        self._z_appleti(appleti, preizkus)

    def test_uporabnikov_gumb_cornerbar_vseeno_skrit(self):
        """Uporabnik ima nas gumb ze sam: ne podvojimo ga, trak pa vseeno skrijemo (dva gumba ne ostaneta); izklop vrne
        oba tocno tako, kot sta bila."""
        appleti = TestTemaCinnamon.APPLETI[:-1] + (", 'panel1:right:6:show-desktop@cinnamon.org:15', "
                                                   "'panel1:right:7:cornerbar@cinnamon.org:14', "
                                                   "'panel2:right:0:cornerbar@cinnamon.org:16']")   # drug pult ostane

        def preizkus(o):
            self._ukaz(o, "--profil", "dock")
            self.assertEqual(self._desno(o), {"calendar@cinnamon.org": 5, "show-desktop@cinnamon.org": 6})
            self.assertIn("'panel1:right:6:show-desktop@cinnamon.org:15'", self._vrednost(o, "org.cinnamon", "enabled-applets"))
            self.assertTrue(os.path.exists(os.path.join(o["mapa"], "cornerbar-skrit")))
            self.assertIn("'panel2:right:0:cornerbar@cinnamon.org:16'", self._vrednost(o, "org.cinnamon", "enabled-applets"))
            self._ukaz(o, "--izklopi")
            self.assertEqual(self._vrednost(o, "org.cinnamon", "enabled-applets"), appleti)
            self._kot_na_zacetku(o)
        self._z_appleti(appleti, preizkus)

    def test_uporabnikov_cornerbar_po_izklopu(self):
        """Trak, ki ga uporabnik doda sam med vklopom, po izklopu ostane - enkrat, tudi ce smo prvotnega skrili mi."""
        for s_trakom in (False, True):
            appleti = TestTemaCinnamon.APPLETI[:-1] + (", 'panel1:right:6:cornerbar@cinnamon.org:14']" if s_trakom else "]")

            def preizkus(o):
                self._ukaz(o, "--profil", "delovna")
                zdaj = self._appleti(o)
                self.assertNotIn("cornerbar@cinnamon.org", ":".join(zdaj))
                self._pisi_appleti(o, zdaj + ["panel1:right:9:cornerbar@cinnamon.org:40"])
                self._ukaz(o, "--izklopi")
                uuid = [a.split(":")[3] for a in self._appleti(o)]
                self.assertEqual(uuid.count("cornerbar@cinnamon.org"), 1, s_trakom)
                self.assertNotIn("show-desktop@cinnamon.org", uuid)
                self.assertIn("panel1:right:8:cornerbar@cinnamon.org:40", self._appleti(o))   # nas gumb pred njim je sel
                self.assertEqual(os.listdir(o["mapa"]), ["zadnje-ozadje"])
            self._z_appleti(appleti, preizkus)

    def test_miska_namesto_porabe_na_namiznem_racunalniku(self):
        """Applet Safeer Miska: na racunalniku brez baterije nadomesti Mintov applet porabe (ta je kazal le baterijo
        miske kot baterijo), na prenosniku gre pred njega; izklop vrne pult kot je bil (lastnik, 14. 10. 2026)."""
        prej = self.APPLETI
        try:
            self.APPLETI = prej[:-1] + ", 'panel1:right:4:power@cinnamon.org:12']"
            self.ZACETNO = TestTemaCinnamon.ZACETNO.replace(prej, self.APPLETI)
            for prenosnik in (False, True):
                tmp = tempfile.mkdtemp()
                try:
                    o = self._okolje(tmp)
                    os.makedirs(os.path.join(o["koren"], "usr", "share", "cinnamon", "applets", "miska@safeer.si"))
                    napajanje = os.path.join(tmp, "napajanje")
                    for ime, vrsta, obseg in (("hidpp_battery_0", "Battery", "Device"),) + (
                            (("BAT0", "Battery", "System"),) if prenosnik else ()):
                        os.makedirs(os.path.join(napajanje, ime))
                        with open(os.path.join(napajanje, ime, "type"), "w") as f:
                            f.write(vrsta + "\n")
                        with open(os.path.join(napajanje, ime, "scope"), "w") as f:
                            f.write(obseg + "\n")
                    o["env"]["SAFEER_NAPAJANJE"] = napajanje
                    self._ukaz(o, "--profil", "dock")
                    appleti = [a.strip("'") for a in
                               self._vrednost(o, "org.cinnamon", "enabled-applets").strip("[]").split(", ")]
                    uuid = [a.split(":")[3] for a in appleti]
                    self.assertEqual(uuid.count("miska@safeer.si"), 1)
                    if prenosnik:
                        self.assertIn("power@cinnamon.org", uuid)
                        self.assertEqual(uuid.index("miska@safeer.si") + 1, uuid.index("power@cinnamon.org"))
                    else:
                        self.assertNotIn("power@cinnamon.org", uuid)
                    self._ukaz(o, "--profil", "dock")          # ponoven vklop je ne podvoji
                    self.assertEqual(self._vrednost(o, "org.cinnamon", "enabled-applets").count("miska@safeer.si"), 1)
                    self._ukaz(o, "--izklopi")
                    self._kot_na_zacetku(o)
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
        finally:
            self.APPLETI = prej
            self.ZACETNO = TestTemaCinnamon.ZACETNO

    def test_obvestila_safeer_namesto_mintovih_in_nazaj(self):
        """Applet obvestil Cinnamona 6.6.9 po preureditvi pulta kaze stevilo brez seznama (testni PC 20. 10. 2026,
        ponovljeno s --izklopi). Vklop postavi nas popravljeni obvestila@safeer.si na isto mesto, ponovni vklop ga ne
        podvoji, --izklopi vrne Mintovega; ce applet ni namescen, se nic ne zgodi."""
        prej = self.APPLETI
        try:
            self.APPLETI = prej[:-1] + ", 'panel1:right:3:notifications@cinnamon.org:7']"
            self.ZACETNO = TestTemaCinnamon.ZACETNO.replace(prej, self.APPLETI)
            for namescen in (True, False):
                tmp = tempfile.mkdtemp()
                try:
                    o = self._okolje(tmp)
                    if namescen:
                        os.makedirs(os.path.join(o["koren"], "usr", "share", "cinnamon", "applets", "obvestila@safeer.si"))
                    self._ukaz(o, "--profil", "dock")
                    appleti = self._vrednost(o, "org.cinnamon", "enabled-applets")
                    if namescen:
                        self.assertIn("panel1:right:3:obvestila@safeer.si:7", appleti)
                        self.assertNotIn("notifications@cinnamon.org", appleti)
                    else:
                        self.assertIn("panel1:right:3:notifications@cinnamon.org:7", appleti)
                    self._ukaz(o, "--profil", "delovna")
                    self.assertEqual(self._vrednost(o, "org.cinnamon", "enabled-applets").count("obvestila@safeer.si"),
                                     1 if namescen else 0)
                    self._ukaz(o, "--izklopi")
                    self._kot_na_zacetku(o)
                    if namescen:
                        # Premaknjen nas applet (pomocnik, pregled 1.0.129): --izklopi vrne Mintovega na NOVO mesto.
                        self._ukaz(o, "--profil", "dock")
                        with open(o["db"]) as f:
                            db = f.read()
                        with open(o["db"], "w") as f:
                            f.write(db.replace("panel1:right:3:obvestila@safeer.si:7", "panel1:right:5:obvestila@safeer.si:7"))
                        self._ukaz(o, "--izklopi")
                        appleti = self._vrednost(o, "org.cinnamon", "enabled-applets")
                        self.assertIn("panel1:right:5:notifications@cinnamon.org:7", appleti)
                        self.assertNotIn("obvestila@safeer.si", appleti)
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
        finally:
            self.APPLETI = prej
            self.ZACETNO = TestTemaCinnamon.ZACETNO

    def test_popravljena_poraba_samo_ob_znanem_izvirniku(self):
        """Popravljen Mintov applet porabe je povezava v domaci mapi: velja samo ob izvirniku, na katerem popravek temelji.
        Ko Mint applet posodobi ali uporabnik temo izklopi, povezave ni; uporabnikove kopije se ne dotaknemo."""
        import hashlib
        tmp = tempfile.mkdtemp()
        try:
            o = self._okolje(tmp)
            sistem = os.path.join(o["koren"], "usr", "share", "cinnamon", "applets", "power@cinnamon.org", "applet.js")
            popravki = os.path.join(o["koren"], "usr", "share", "safeer-cinnamon", "popravki")
            nas = os.path.join(popravki, "power@cinnamon.org")
            os.makedirs(os.path.dirname(sistem))
            os.makedirs(nas)
            with open(sistem, "w") as f:
                f.write("izvirnik")
            with open(nas + ".sha256", "w") as f:
                f.write(hashlib.sha256(b"izvirnik").hexdigest() + "\n")
            cilj = os.path.join(o["env"].get("XDG_DATA_HOME") or os.path.join(o["env"]["HOME"], ".local", "share"),
                                "cinnamon", "applets", "power@cinnamon.org")
            self._ukaz(o, "--profil", "dock")
            self.assertEqual(os.readlink(cilj), nas)
            self._ukaz(o, "--profil", "dock")
            self.assertEqual(os.readlink(cilj), nas)
            self.assertEqual(os.listdir(nas), [])           # ponovni vklop ne naredi povezave v mapi paketa
            with open(sistem, "w") as f:
                f.write("novejsi Mint")
            self._ukaz(o, "--poraba")                       # ob prijavi
            self.assertFalse(os.path.lexists(cilj))
            with open(sistem, "w") as f:
                f.write("izvirnik")
            self._ukaz(o, "--profil", "videz")              # brez docka in seje: ostane samo prijavni ukaz
            self.assertTrue(os.path.islink(cilj))
            os.remove(cilj)
            self._ukaz(o, "--poraba")                       # ze vklopljena postavitev po posodobitvi paketa
            self.assertEqual(os.readlink(cilj), nas)
            self._ukaz(o, "--izklopi")
            self.assertFalse(os.path.lexists(cilj))
            self._ukaz(o, "--poraba")                       # Safeer Cinnamon ni vklopljen
            self.assertFalse(os.path.lexists(cilj))
            os.makedirs(cilj)                               # uporabnikova kopija
            for ukaz in (("--profil", "dock"), ("--izklopi",)):
                self._ukaz(o, *ukaz)
                self.assertTrue(os.path.isdir(cilj) and not os.path.islink(cilj))
            os.rmdir(cilj)
            os.symlink(tmp, cilj)                           # uporabnikova povezava
            for ukaz in (("--profil", "dock"), ("--izklopi",)):
                self._ukaz(o, *ukaz)
                self.assertEqual(os.readlink(cilj), tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_applet_porabe_v_paketu(self):
        """Paket nosi vse tri datoteke in vsoto izvirnika; vedenje appleta preveri test_applet_porabe.js."""
        mapa = os.path.join(TEMA, "popravki", "power@cinnamon.org")
        self.assertEqual(sorted(os.listdir(mapa)), ["applet.js", "metadata.json", "settings-schema.json"])
        self.assertRegex(beri("packaging", "tema-cinnamon", "popravki", "power@cinnamon.org.sha256"), r"\A[0-9a-f]{64}\n\Z")
        self.assertIn('cp -a "$T/popravki" "$ROOT/usr/share/safeer-cinnamon/"',
                      beri("packaging", "install_cinnamon_payload.sh"))
        # Pred Cinnamonom (X11 WindowManager, Wayland DisplayServer), sicer bi prva seja po Mintovi posodobitvi nalozila star applet.
        samozagon = beri("packaging", "tema-cinnamon", "safeer-cinnamon-poraba.desktop")
        for vrstica in ("Exec=safeer-cinnamon --poraba", "OnlyShowIn=X-Cinnamon;", "X-GNOME-Autostart-Phase=PreDisplayServer"):
            self.assertIn(vrstica + "\n", samozagon)
        self.assertIn('"$ROOT/etc/xdg/autostart/safeer-cinnamon-poraba.desktop"',
                      beri("packaging", "install_cinnamon_payload.sh"))
        node = shutil.which("node")
        if not node:
            self.skipTest("brez node")
        r = subprocess.run([node, os.path.join(KOREN, "tests", "test_applet_porabe.js"), os.path.join(mapa, "applet.js")],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_applet_obvestila_odklopi_signal_in_prevzame_obvestila(self):
        """Kopija appleta obvestil: odstranjen applet odklopi 'notify-applet-update' (prej je obvestila kradel v mapo,
        ki ni vec na zaslonu) in razvrscanje prevzame obvestilo, ki ga drzi drug vsebnik."""
        js = open(os.path.join(TEMA, "appleti", "obvestila@safeer.si", "applet.js"), encoding="utf-8").read()
        self.assertIn("this._trayHandler = Main.messageTray.connect('notify-applet-update'", js)
        odstranitev = js.split("on_applet_removed_from_panel ()", 1)[1].split("\n    }\n", 1)[0]
        self.assertIn("Main.messageTray.disconnect(this._trayHandler)", odstranitev)
        razvrsti = js.split("_reorderNotifications() {", 1)[1].split("\n    }\n", 1)[0]
        self.assertIn("parent.remove_child(actor)", razvrsti)
        import json
        meta = json.load(open(os.path.join(TEMA, "appleti", "obvestila@safeer.si", "metadata.json"), encoding="utf-8"))
        self.assertEqual(meta["uuid"], "obvestila@safeer.si")
        node = shutil.which("node")
        if node:
            subprocess.run([node, "-e", "new Function(require('fs').readFileSync(process.argv[1],'utf8'))",
                            os.path.join(TEMA, "appleti", "obvestila@safeer.si", "applet.js")], check=True)

    def test_applet_miska_starejsa_shema_in_odstranitev(self):
        """Applet v Node z laznim Cinnamonom: kljuca, ki ju starejsa shema nima, se ne bereta (get_boolean bi prekinil
        Cinnamon); po odstranitvi iz pulta je meni unicen, odgovori D-Bus ne sprozijo novih klicev (pregled 14. 10.)."""
        import json
        node = shutil.which("node")
        if not node:
            self.skipTest("node ni namescen")
        applet = os.path.join(TEMA, "appleti", "miska@safeer.si", "applet.js")
        stub = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_miska_applet.js")
        izid = json.loads(subprocess.run([node, stub, applet], check=True, capture_output=True, text=True).stdout)
        self.assertEqual(izid["napaka"], "")
        self.assertNotIn("locate-pointer", izid["prebrani"])
        self.assertNotIn("middle-click-emulation", izid["prebrani"])
        self.assertEqual(len(izid["stikala"]), 2)
        self.assertTrue(izid["meni_unicen"])
        self.assertEqual(izid["dbus_po_odstranitvi"], 0)

    def test_odstranjena_miska_ostane_odstranjena_poraba_se_vrne(self):
        """Uporabnik odstrani Misko: menjava postavitve je ne vrne, --izklopi pa vrne Mintov applet porabe, tudi ce je
        bila Miska vmes ponovno dodana (prej se je zapis prepisal s praznim »odstranjen«; pregled 14. 10. 2026)."""
        prej = self.APPLETI
        tmp = tempfile.mkdtemp()
        try:
            self.APPLETI = prej[:-1] + ", 'panel1:right:4:power@cinnamon.org:12']"
            self.ZACETNO = TestTemaCinnamon.ZACETNO.replace(prej, self.APPLETI)
            o = self._okolje(tmp)
            os.makedirs(os.path.join(o["koren"], "usr", "share", "cinnamon", "applets", "miska@safeer.si"))
            o["env"]["SAFEER_NAPAJANJE"] = os.path.join(tmp, "brez-baterije")     # namizni racunalnik

            def appleti():
                return [a.strip("'") for a in self._vrednost(o, "org.cinnamon", "enabled-applets").strip("[]").split(", ")]

            def brez_miske():
                novi = "[%s]" % ", ".join("'%s'" % a for a in appleti() if ":miska@safeer.si:" not in a)
                with open(o["db"]) as f:
                    vrstice = [v for v in f if not v.startswith("org.cinnamon enabled-applets ")]
                with open(o["db"], "w") as f:
                    f.writelines(vrstice + ["org.cinnamon enabled-applets %s\n" % novi])

            self._ukaz(o, "--profil", "dock")
            self.assertTrue(any(":miska@safeer.si:" in a for a in appleti()))
            self.assertFalse(any(":power@cinnamon.org:" in a for a in appleti()))
            brez_miske()
            self._ukaz(o, "--profil", "videz")
            self._ukaz(o, "--profil", "dock")
            self.assertFalse(any(":miska@safeer.si:" in a for a in appleti()), "menjava postavitve vrne Misko")
            # Starejsa razlicica brez oznake »ponujena«: Miska se doda znova, zapis o porabi mora ostati.
            os.remove(os.path.join(o["mapa"], "miska-ponujena"))
            self._ukaz(o, "--profil", "dock")
            self.assertTrue(any(":miska@safeer.si:" in a for a in appleti()))
            self._ukaz(o, "--izklopi")
            self.assertFalse(any(":miska@safeer.si:" in a for a in appleti()))
            self.assertEqual(sum(":power@cinnamon.org:" in a for a in appleti()), 1, "--izklopi ne vrne porabe")
        finally:
            self.APPLETI = prej
            self.ZACETNO = TestTemaCinnamon.ZACETNO
            shutil.rmtree(tmp, ignore_errors=True)

    def test_delovna_in_izklop_vrneta_nastavitve(self):
        """Postavitev delovna: dock + delovna povrsina Safeer OS; po --izklopi so nastavitve in zagoni kot prej."""
        tmp = tempfile.mkdtemp()
        try:
            o = self._okolje(tmp)
            self._ukaz(o, "--profil", "delovna", "--ozadje", "ohrani")
            self.assertEqual(self._vrednost(o, "org.cinnamon.theme", "name"), "'Safeer-Cinnamon'")
            self.assertEqual(self._vrednost(o, "org.cinnamon", "panels-enabled"), "['1:0:top']")
            # Uporabnikov seznam oken (s pripetimi) gre s pulta, na sredini so samo tekoci programi (test spodaj).
            self.assertNotIn("grouped-window-list@cinnamon.org:2'", self._vrednost(o, "org.cinnamon", "enabled-applets"))
            self.assertEqual(self._vrednost(o, "org.cinnamon.desktop.background", "picture-uri"), "'file:///home/u/moje.jpg'",
                             "ozadje 'ohrani' pusti uporabnikovo")
            # Samozagon Safeer OS (cel zaslon) in starejsa tema Safeer OS bi se tepla z delovno povrsino; samozagon
            # Safeer Control bi prehitel vgradnjo v proces delovne povrsine (dva procesa, pregled 15. 10. 2026).
            for ime in ("safeer-os.desktop", "safeer-tema.desktop", "safeer-control.desktop"):
                with open(os.path.join(o["avto"], ime)) as f:
                    self.assertIn("Hidden=true", f.read())
            with open(os.path.join(o["avto"], "safeer-cinnamon.desktop")) as f:
                self.assertIn("Exec=safeer-cinnamon --seja", f.read())
            with open(os.path.join(o["avto"], "safeer-cinnamon-dock.desktop")) as f:
                self.assertIn("Exec=safeer-cinnamon --dock", f.read())
            self.assertIn("postavitev:   delovna", self._ukaz(o, "--stanje"))
            # Kontrast zamenja lupino IN programe (GTK); zamenjava postavitve ga ohrani.
            self._ukaz(o, "--kontrast")
            self.assertEqual(self._vrednost(o, "org.cinnamon.theme", "name"), "'Safeer-Cinnamon-Kontrast'")
            self.assertEqual(self._vrednost(o, "org.cinnamon.desktop.interface", "gtk-theme"), "'Safeer-Cinnamon-Kontrast'")
            self._ukaz(o, "--profil", "dock")
            self.assertEqual(self._vrednost(o, "org.cinnamon.theme", "name"), "'Safeer-Cinnamon-Kontrast'")
            self.assertFalse(os.path.exists(os.path.join(o["avto"], "safeer-cinnamon.desktop")))
            with open(os.path.join(o["avto"], "safeer-os.desktop")) as f:
                self.assertNotIn("Hidden=true", f.read())
            self._ukaz(o, "--prosojno")
            self.assertEqual(self._vrednost(o, "org.cinnamon.desktop.interface", "gtk-theme"), "'Safeer-Cinnamon'")
            self._ukaz(o, "--profil", "delovna")
            self._ukaz(o, "--vecji-tekst")
            self.assertEqual(self._vrednost(o, "org.cinnamon.desktop.interface", "text-scaling-factor"), "1.25")
            self._ukaz(o, "--izklopi")
            self._kot_na_zacetku(o)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _appleti(self, o):
        return [a.strip("'") for a in self._vrednost(o, "org.cinnamon", "enabled-applets").strip("[]").split(", ")]

    def _sredina(self, o):
        return [a for a in self._appleti(o) if a.split(":")[1:2] == ["center"] and "grouped-window-list" in a]

    def test_delovna_tekoci_programi_na_sredini_pulta(self):
        """Delovna: tekoci programi na sredini vrhnjega pulta (seznam brez pripetih), dock samo pripeti - isti program
        ni na dveh mestih (lastnik, 16. 10. 2026). Ponovni vklop ne podvaja in ne povozi uporabnikovih sprememb,
        druga postavitev in izklop vrneta tocno prejsnje stanje."""
        import json
        tmp = tempfile.mkdtemp()
        try:
            o = self._okolje(tmp)
            mapa_spices = os.path.dirname(o["spices"])
            self._ukaz(o, "--profil", "delovna", "--ozadje", "ohrani")
            sredina = self._sredina(o)
            self.assertEqual(len(sredina), 1, sredina)
            pult, _, mesto, _, st = sredina[0].split(":")
            self.assertEqual((pult, mesto), ("panel1", "0"))
            self.assertNotEqual(st, "2", "stevilka skritega uporabnikovega seznama (nastavitve cakajo v hrambi)")
            self.assertNotIn("panel1:left:2:grouped-window-list@cinnamon.org:2", self._appleti(o))
            with open(os.path.join(mapa_spices, st + ".json")) as f:
                nast = json.load(f)
            self.assertEqual(nast["pinned-apps"]["value"], [])
            self.assertEqual(nast["title-display"]["value"], 1)                  # samo ikone
            self.assertEqual(self._dconf(o, "pinned-only"), "true")
            # Ponovni vklop: en sam seznam, ista stevilka.
            self._ukaz(o, "--profil", "delovna")
            self.assertEqual(self._sredina(o), sredina)
            # Uporabnik v docku spet vklopi odprte programe: ponovni vklop tega ne povozi, druga postavitev ne vrne.
            subprocess.run(["dconf", "write", self.DOCK + "pinned-only", "false"], env=o["env"], check=True)
            self._ukaz(o, "--profil", "delovna")
            self.assertEqual(self._dconf(o, "pinned-only"), "false")
            # Postavitev dock: seznama na sredini ni vec (dock kaze tekoce kot doslej), dock spet tudi odprte programe.
            subprocess.run(["dconf", "write", self.DOCK + "pinned-only", "true"], env=o["env"], check=True)
            self._ukaz(o, "--profil", "dock")
            self.assertEqual(self._sredina(o), [])
            self.assertNotIn("window-list", self._vrednost(o, "org.cinnamon", "enabled-applets"))
            self.assertFalse(os.path.exists(os.path.join(mapa_spices, st + ".json")))
            self._ukaz(o, "--profil", "delovna")
            self.assertEqual(len(self._sredina(o)), 1)
            self.assertEqual(self._dconf(o, "pinned-only"), "true")
            self.assertEqual(self._dconf(o, "position"), "'right'", "lega docka ostane")
            # Samo videz: pult in uporabnikov seznam oken (s pripetimi) tocno kot prej.
            self._ukaz(o, "--profil", "videz")
            self.assertEqual(self._vrednost(o, "org.cinnamon", "enabled-applets"), self.APPLETI)
            self._ukaz(o, "--profil", "delovna")
            self._ukaz(o, "--izklopi")
            self._kot_na_zacetku(o)
            self.assertIsNone(self._dconf(o, "pinned-only"))
            self.assertEqual(sorted(os.listdir(mapa_spices)), ["2.json"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_delovna_uporabnikov_seznam_oken_ostane(self):
        """Uporabnik je nas seznam s sredine odstranil in dodal svojega: ponovni vklop ga ne skrije in nasega ne vrne."""
        tmp = tempfile.mkdtemp()
        try:
            o = self._okolje(tmp)
            self._ukaz(o, "--profil", "delovna", "--ozadje", "ohrani")
            nas = self._sredina(o)[0]
            svoj = "panel1:left:1:grouped-window-list@cinnamon.org:30"
            appleti = [a for a in self._appleti(o) if a != nas] + [svoj]
            subprocess.run(["gsettings", "set", "org.cinnamon", "enabled-applets", repr(appleti)], env=o["env"], check=True)
            self._ukaz(o, "--profil", "delovna")
            self.assertEqual(self._appleti(o), appleti)
            self._ukaz(o, "--izklopi")
            # Uporabnikov seznam ostane (pult ima seznam oken), skritega izvirnika ne podvajamo.
            ostali = self._appleti(o)
            self.assertIn(svoj, ostali)
            self.assertEqual(sum("grouped-window-list" in a for a in ostali), 1)
            self.assertEqual(os.listdir(o["mapa"]), ["zadnje-ozadje"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_delovna_iz_starejse_razlicice_dobi_seznam_na_sredini(self):
        """Delovna, vklopljena s starejso razlicico (seznam oken skrit v seznam-oken.txt, dock kaze tudi tekoce): prva
        prijava po posodobitvi enkrat doda tekoce programe na sredino pulta in docku pusti samo pripete."""
        tmp = tempfile.mkdtemp()
        try:
            o = self._okolje(tmp)
            self._ukaz(o, "--profil", "delovna", "--ozadje", "ohrani")
            # Stanje starejse razlicice: brez nasega seznama in njegovih zapisov, dock kaze tudi odprte programe.
            nas = self._sredina(o)[0]
            subprocess.run(["gsettings", "set", "org.cinnamon", "enabled-applets",
                            repr([a for a in self._appleti(o) if a != nas])], env=o["env"], check=True)
            os.remove(os.path.join(os.path.dirname(o["spices"]), nas.split(":")[4] + ".json"))
            for ime in ("seznam-sredina-dodan", "seznam-sredina-ponujeno", "dock-samo-pripeti-prej"):
                os.remove(os.path.join(o["mapa"], ime))
            subprocess.run(["dconf", "write", self.DOCK + "pinned-only", "false"], env=o["env"], check=True)
            with open(os.path.join(o["mapa"], "seznam-oken.txt")) as f:
                self.assertIn("grouped-window-list@cinnamon.org:2", f.read())
            for _ in range(2):                                   # dve prijavi: brez podvajanja
                self._ukaz(o, "--seja")
                self.assertEqual(len(self._sredina(o)), 1)
                self.assertEqual(self._dconf(o, "pinned-only"), "true")
            self._ukaz(o, "--izklopi")
            self._kot_na_zacetku(o)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_delovna_preda_safeer_os_ki_ze_tece(self):
        """Safeer OS ze tece (Safeer Player, okno iz menija): vklop delovne povrsine vseeno pozene safeer-os --delovna,
        ki tekocemu preda dejanje »delovna« - prej je bil zagon preskocen in namizja ni bilo do naslednje prijave."""
        tmp = tempfile.mkdtemp()
        try:
            o = self._okolje(tmp)
            dnevnik = os.path.join(tmp, "setsid.log")
            for ime, vsebina in (("pgrep", "#!/bin/sh\nexit 0\n"),                 # Safeer OS tece
                                 ("setsid", '#!/bin/sh\necho "$@" >> "%s"\n' % dnevnik)):
                p = os.path.join(tmp, "bin", ime)
                with open(p, "w") as f:
                    f.write(vsebina)
            self._ukaz(o, "--profil", "delovna", "--ozadje", "ohrani")
            import time
            vsebina, konec = "", time.monotonic() + 10     # zagon tece v ozadju (setsid ... &)
            while "safeer-os --delovna" not in vsebina and time.monotonic() < konec:
                time.sleep(0.05)
                vsebina = open(dnevnik).read() if os.path.exists(dnevnik) else ""
            self.assertIn("safeer-os --delovna", vsebina)
            with open(os.path.join(TEMA, "safeer-cinnamon"), encoding="utf-8") as f:
                vir = f.read()
            # Izklop konca tudi proces, ki mu je bila delovna povrsina predana (brez --delovna v ukazni vrstici).
            self.assertIn("delovna-izklopi", vir[vir.index("delovna_izklopi() {"):])
            seja = vir[vir.index("    --seja)"):]
            self.assertLess(seja.index("zagoni_izklopi"), seja.index("exec safeer-os --delovna"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_nadgradnja_z_razlicice_1_1(self):
        """Vklop z razlicico 1.1 (brez zapisane postavitve, seznam oken se na pultu): prva prijava po nadgradnji umakne
        seznam oken, velikost ikon docka pusti uporabniku, "samo videz" in izklop pa vrneta pult dol."""
        tmp = tempfile.mkdtemp()
        try:
            o = self._okolje(tmp)
            os.makedirs(o["mapa"])
            with open(os.path.join(o["mapa"], "prej.txt"), "w") as f:
                f.write("".join("%s:%s=%s\n" % tuple(v.split(" ", 2)) for v in self.ZACETNO.splitlines()
                                if "enabled-applets" not in v))
            for ime in ("vklopljeno", "dock-nabor", "plank-prej.ini"):
                open(os.path.join(o["mapa"], ime), "w").close()
            shutil.copytree(o["launcherji"], os.path.join(o["mapa"], "plank-launcherji-prej"))
            # Dock iz 1.1: uporabnikov nabor (tu samo Nemo); na pultu ima pripeta Nemo in Firefox.
            os.remove(os.path.join(o["launcherji"], "star.dockitem"))
            with open(os.path.join(o["launcherji"], "nemo.dockitem"), "w") as f:
                f.write("[PlankDockItemPreferences]\nLauncher=file://%s/usr/share/applications/nemo.desktop\n" % o["koren"])
            subprocess.run(["dconf", "write", self.DOCK + "dock-items", "['nemo.dockitem']"], env=o["env"], check=True)
            for ime in ("safeer-cinnamon-dock.desktop", "safeer-cinnamon.desktop"):
                with open(os.path.join(o["avto"], ime), "w") as f:
                    f.write("[Desktop Entry]\nType=Application\nName=Safeer Cinnamon\n")
            for nastavitev in (("org.cinnamon.theme", "name", "'Safeer-Cinnamon'"), ("org.cinnamon", "panels-enabled", "['1:0:top']")):
                subprocess.run(["gsettings", "set", *nastavitev], env=o["env"], check=True)
            subprocess.run(["dconf", "write", self.DOCK + "icon-size", "48"], env=o["env"], check=True)
            self.assertIn("postavitev:   delovna", self._ukaz(o, "--stanje"))
            subprocess.run(["bash", os.path.join(TEMA, "safeer-cinnamon"), "--dock"], env=o["env"], capture_output=True)
            with open(os.path.join(o["mapa"], "profil")) as f:
                self.assertEqual(f.read().strip(), "delovna")
            self.assertNotIn("window-list", self._vrednost(o, "org.cinnamon", "enabled-applets"))
            self.assertEqual(self._dconf(o, "icon-size"), "48", "dock iz 1.1 obdrzi uporabnikovo velikost")
            # Programi, pripeti na pultu, gredo s seznamom oken v dock - brez podvajanja tistih, ki so ze tam.
            self.assertEqual(sorted(os.listdir(o["launcherji"])), ["gimp.dockitem", "nemo.dockitem"])
            self.assertEqual(self._dconf(o, "dock-items"), "['nemo.dockitem', 'gimp.dockitem']")
            # Uporabnik Firefox odstrani iz docka; ponovna prijava ga ne vsili nazaj.
            os.remove(os.path.join(o["launcherji"], "gimp.dockitem"))
            subprocess.run(["bash", os.path.join(TEMA, "safeer-cinnamon"), "--dock"], env=o["env"], capture_output=True)
            self.assertEqual(os.listdir(o["launcherji"]), ["nemo.dockitem"])
            self._ukaz(o, "--profil", "videz")
            self.assertEqual(self._vrednost(o, "org.cinnamon", "panels-enabled"), "['1:0:bottom']")
            self.assertEqual(self._vrednost(o, "org.cinnamon", "enabled-applets"), self.APPLETI)
            self.assertEqual(sorted(os.listdir(o["avto"])), ["safeer-os.desktop", "safeer-tema.desktop"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_vecje_besedilo_vrne_uporabnikovo_velikost(self):
        """Kdor je imel ze pred vklopom 150 % (TV), mu stikalo "Vecje besedilo" ne sme dati 125 %: izklop stikala da
        100 %, vklop vrne njegovih 150 %; izklop Safeer Cinnamon vrne velikost izpred vklopa."""
        tmp = tempfile.mkdtemp()
        try:
            o = self._okolje(tmp)
            subprocess.run(["gsettings", "set", "org.cinnamon.desktop.interface", "text-scaling-factor", "1.5"], env=o["env"], check=True)
            self._ukaz(o, "--profil", "videz", "--ozadje", "ohrani")
            self.assertEqual(self._vrednost(o, "org.cinnamon.desktop.interface", "text-scaling-factor"), "1.5")
            self._ukaz(o, "--obicajen-tekst")
            self.assertEqual(self._vrednost(o, "org.cinnamon.desktop.interface", "text-scaling-factor"), "1.0")
            self._ukaz(o, "--vecji-tekst")
            self.assertEqual(self._vrednost(o, "org.cinnamon.desktop.interface", "text-scaling-factor"), "1.5")
            self._ukaz(o, "--vecji-tekst", "125")
            self.assertEqual(self._vrednost(o, "org.cinnamon.desktop.interface", "text-scaling-factor"), "1.25")
            self._ukaz(o, "--obicajen-tekst")
            self._ukaz(o, "--izklopi")
            self.assertEqual(self._vrednost(o, "org.cinnamon.desktop.interface", "text-scaling-factor"), "1.5")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_napacna_postavitev_nicesar_ne_spremeni(self):
        tmp = tempfile.mkdtemp()
        try:
            o = self._okolje(tmp)
            r = subprocess.run(["bash", os.path.join(TEMA, "safeer-cinnamon"), "--profil", "karkoli"], env=o["env"],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 2)
            with open(o["db"]) as f:
                self.assertEqual(f.read(), self.ZACETNO)
            self.assertFalse(os.path.exists(os.path.join(o["mapa"], "vklopljeno")))
            pomoc = self._ukaz(o, "--help")
            for niz in ("--izberi", "--profil", "videz", "dock", "delovna", "--izklopi", "--kontrast"):
                self.assertIn(niz, pomoc)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_okno_z_izbiro(self):
        """Vnos v meniju odpre okno z izbiro (nic se ne spremeni, dokler uporabnik ne potrdi); oba jezika sta popolna."""
        import ast
        self.assertIn("Exec=safeer-cinnamon --izberi", beri("packaging", "tema-cinnamon", "safeer-cinnamon-vklopi.desktop"))
        vir = beri("packaging", "tema-cinnamon", "izbira")
        drevo = ast.parse(vir)
        besedila = next(ast.literal_eval(v.value) for v in drevo.body
                        if isinstance(v, ast.Assign) and getattr(v.targets[0], "id", "") == "BESEDILA")
        self.assertEqual(sorted(besedila["sl"]), sorted(besedila["en"]))
        for profil in ("videz", "dock", "delovna"):
            self.assertIn(profil, besedila["sl"])
            self.assertIn(profil + "_opis", besedila["sl"])
        # Okno samo nicesar ne nastavlja: poklice ukaz (ena pot za meni, terminal in Safeer OS).
        self.assertNotIn("Gio.Settings.new(shema).set", vir)
        self.assertIn('"--profil", profil, "--ozadje", ozadje', vir)

    @unittest.skipUnless(os.path.isdir("/usr/share/themes/Mint-Y-Dark-Blue"), "ni Linux Mint")
    def test_povezave_na_mint_obstajajo(self):
        # Mint-Y-Dark-Blue nima metacity-1 (Mint za obrobe vseh tem uporablja Mint-Y); povezava v prazno
        # bi pokvarila obrobe oken.
        skripta = beri("packaging", "install_cinnamon_payload.sh")
        cilji = re.findall(r"ln -s (/\S+) ", skripta)
        self.assertTrue(cilji)
        for c in cilji:
            self.assertTrue(os.path.isdir(c), c)
        self.assertTrue(os.path.isfile("/usr/share/themes/Mint-Y/metacity-1/metacity-theme-3.xml"))

    @unittest.skipUnless(shutil.which("dpkg-deb"), "dpkg-deb ni namescen")
    def test_paket(self):
        # Safeer Cinnamon je od 12. 10. 2026 v enem paketu safeer-os (build_os_deb.sh).
        r = subprocess.run(["bash", os.path.join(KOREN, "build_os_deb.sh")], cwd=KOREN,
                           capture_output=True, text=True,
                           env=dict(os.environ, SAFEER_DEB_BREZ_QT="1"))
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(KOREN, "packaging", "VERSION_OS")) as f:
            deb = os.path.join(KOREN, "safeer-os_%s_all.deb" % f.read().strip())
        try:
            vsebina = subprocess.run(["dpkg-deb", "-c", deb], capture_output=True, text=True).stdout
            for pot in ("./usr/bin/safeer-cinnamon", "./usr/lib/safeer-cinnamon/izbira",
                        "./usr/share/themes/Safeer-Cinnamon/cinnamon/cinnamon.css",
                        "./usr/share/themes/Safeer-Cinnamon/cinnamon/prebarvano.css",
                        "./usr/share/themes/Safeer-Cinnamon/cinnamon/sredstva/stikalo-vklopljeno.svg",
                        "./usr/share/themes/Safeer-Cinnamon/gtk-3.0/prebarvano.css",
                        "./usr/share/themes/Safeer-Cinnamon-Kontrast/gtk-3.0/gtk.css",
                        "./usr/share/themes/Safeer-Cinnamon-Kontrast/gtk-4.0/gtk.css",
                        "./usr/share/safeer-cinnamon/plank/dock.theme", "./usr/share/backgrounds/safeer/safeer-gore-3840x2160.png",
                        "./usr/share/doc/safeer-cinnamon/copyright"):
                self.assertIn(pot, vsebina)
            for tema in ("Safeer-Cinnamon", "Safeer-Cinnamon-Kontrast"):
                self.assertIn("./usr/share/themes/%s/metacity-1 -> /usr/share/themes/Mint-Y/metacity-1" % tema, vsebina)
            polja = subprocess.run(["dpkg-deb", "-f", deb, "Depends", "Recommends"], capture_output=True, text=True).stdout
            odvisnosti = polja.split("Recommends:")[0]
            # GDebi priporocenih paketov ne namesti: dock in okno z izbiro morata delovati tudi tako.
            for paket in ("plank", "dconf-cli", "python3-gi", "gir1.2-gtk-4.0"):
                self.assertIn(paket, odvisnosti)
            # mint-themes obstaja samo v Linux Mintu: priporocilo, da se en paket namesti tudi na Ubuntu in Debianu.
            self.assertNotIn("mint-themes", odvisnosti)
            self.assertIn("mint-themes", polja.split("Recommends:")[1])
            self.assertNotIn("papirus", odvisnosti, "200 MB ikon ostane priporocilo (tema ima nadomestne)")
            prerm = subprocess.run(["dpkg-deb", "-I", deb, "prerm"], capture_output=True, text=True).stdout
            self.assertIn("safeer-cinnamon --izklopi", prerm)
            self.assertIn('[ "${1:-}" = "remove" ]', prerm)
        finally:
            os.remove(deb)


if __name__ == "__main__":
    unittest.main()
