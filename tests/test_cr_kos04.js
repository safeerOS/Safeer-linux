/* Najdbe pregleda CodeRabbit, kos 04 (20. 12. 2026): vedenjski preizkusi pravih funkcij iz assets/os/os.js v node (vm)
 * z laznim DOM-om in mostom. Pozene ga tests/test_cr_kos04.py; izpise JSON z izidi (vsak scenarij zase, izjema ostane
 * v svojem izidu). KOS04_KOREN: koren drevesa, iz katerega beremo os.js - za dokaz »pade brez popravka«. */
"use strict";
var fs = require("fs"), path = require("path"), vm = require("vm");
var KOREN = process.env.KOS04_KOREN || path.join(__dirname, "..");
var OS = fs.readFileSync(path.join(KOREN, "assets", "os", "os.js"), "utf8");

function stej(niz, znak) { return niz.split(znak).length - 1; }
// Funkcija na prvi ravni ovoja (zamik 2): enovrsticna ali do prve vrstice "  }".
function funkcija(ime, neobvezna) {
  var a = OS.indexOf("\n  function " + ime + "(");
  if (a < 0) { if (neobvezna) return ""; throw new Error("ni funkcije " + ime); }
  var vrstica = OS.slice(a + 1, OS.indexOf("\n", a + 1));
  if (/\}\s*$/.test(vrstica) && stej(vrstica, "{") === stej(vrstica, "}")) return vrstica + "\n";
  return OS.slice(a + 1, OS.indexOf("\n  }\n", a) + 5);
}
function tik() { return new Promise(function (r) { setImmediate(r); }); }

function El(oznaka) {
  this.oznaka = oznaka; this.textContent = ""; this.value = ""; this.children = []; this.poslusalci = {}; this.atr = {};
  this.hidden = false; this.disabled = false; this.gumb = null;
  this.classList = { toggle: function () {}, add: function () {}, remove: function () {} };
}
El.prototype.setAttribute = function (k, v) { this.atr[k] = v; };
El.prototype.addEventListener = function (v, f) { (this.poslusalci[v] = this.poslusalci[v] || []).push(f); };
El.prototype.appendChild = function (o) { this.children.push(o); return o; };
El.prototype.querySelector = function () { return this.gumb || (this.gumb = new El("button")); };
El.prototype.focus = function () {};
El.prototype.setSelectionRange = function (a) { this.selectionStart = a; };
Object.defineProperty(El.prototype, "innerHTML", { get: function () { return ""; }, set: function () { this.children = []; } });

function okolje(dodatki) {
  var o = { klici: [], idji: {}, obvestila: [] };
  o.kontekst = {
    el: function (a) { return new El(a); },
    $: function (id) { return o.idji[id] || (o.idji[id] = new El("div")); },
    t: function (k) { return k; }, ubezi: function (x) { return x; }, svg: function () { return ""; },
    klic: function (m, a) { return new Promise(function (res, rej) { o.klici.push({ m: m, a: a, res: res, rej: rej }); }); },
    obvesti: function (b) { o.obvestila.push(b); }, console: console
  };
  Object.keys(dodatki || {}).forEach(function (k) { o.kontekst[k] = dodatki[k]; });
  vm.createContext(o.kontekst);
  o.nalozi = function (koda) { vm.runInContext(koda, o.kontekst); };
  // Odgovori na i-ti (privzeto prvi) se neodgovorjeni klic metode m.
  o.odgovori = function (m, v, i) {
    var k = o.klici.filter(function (x) { return x.m === m && !x.konec; })[i || 0];
    if (!k) throw new Error("ni cakajocega klica " + m + " (klici: " + o.klici.map(function (x) { return x.m; }).join(",") + ")");
    k.konec = true; k.res(v);
    return tik();
  };
  return o;
}

var izidi = {};

// ---- 1. gumbi »Predvajaj na« v sezoni: po odkritju naprave se osvezijo vsi, ne samo prvi stirje
async function gumbiTv() {
  var o = okolje({ PNT: { naprave: [], cas: 0, nalagam: false, cakajo: [] }, osvezeni: 0 });
  o.nalozi(funkcija("naloziNapraveZaPredvajanje"));
  for (var i = 0; i < 12; i++) o.kontekst.naloziNapraveZaPredvajanje(function () { o.kontekst.osvezeni++; });
  await o.odgovori("napraveZaPredvajanje", [{ id: "tv", ime: "TV" }]);
  return { osvezeni: o.kontekst.osvezeni, zahtev: o.klici.length, cakajoPoKoncu: o.kontekst.PNT.cakajo.length };
}

// ---- 2. posiljanje sporocila: odgovor pogovora A ne pocisti osnutka pogovora B in ne odpre A
async function posiljanje(drugPogovor, brezOsnutka) {
  var A = { id: "a", kanal_id: "k" }, osebaA = { id: 1, ime: "Ana" };
  var o = okolje({ S: { sporocilaAktivni: A, sporocilaOseba: osebaA, priloge: { odgovor: [] } }, odprti: [], seznam: 0,
                   prilogePrevelike: function () { return false; }, narisiPriloge: function () {}, posodobiPoslji: function () {},
                   napakaSporocil: function (e) { return String(e); } });
  var k = o.kontekst;
  k.odpriPogovor = function (oseba, p) { k.odprti.push(p.id); }; k.naloziSporocila = function () { k.seznam++; };
  var a = OS.indexOf('\n    $("sporocilaVnos").addEventListener("submit", function (e) {');
  if (a < 0) throw new Error("ni obdelovalca sporocilaVnos");
  o.nalozi(OS.slice(a + 1, OS.indexOf("\n    });\n", a) + 9));
  k.$("sporocilaBesedilo").value = "za Ano";
  k.$("sporocilaVnos").poslusalci.submit[0]({ preventDefault: function () {} });
  // Med cakanjem: drug pogovor z osnutkom in prilogo, ali isti pogovor s svezim predmetom (osvezitev seznama).
  k.S.sporocilaAktivni = drugPogovor ? { id: "b", kanal_id: "k" } : { id: "a", kanal_id: "k" };
  if (drugPogovor) { k.S.sporocilaOseba = { id: 2, ime: "Bor" }; k.S.priloge.odgovor = [{ pot: "/p" }]; }
  if (drugPogovor && !brezOsnutka) k.$("sporocilaBesedilo").value = "osnutek za Bora";
  await o.odgovori("sporocilaPoslji", { ok: true });
  return { besedilo: k.$("sporocilaBesedilo").value, priloge: k.S.priloge.odgovor.length, odprti: k.odprti, seznam: k.seznam };
}

// ---- 3. iskanje datotek: zapoznel odgovor iskanja A ni zadetek iskanja B
async function iskanjeDatotek() {
  var o = okolje({ S: {}, spremljajDatoteke: function () {}, narisiMape: function () {}, fokusPrvegaV: function () {},
                   vrsticaDatoteke: function (d) { return d; } });
  var k = o.kontekst;
  o.nalozi(funkcija("prikaziIskanjeDatotek"));
  k.$("datotekeIskanje").value = "ab"; k.prikaziIskanjeDatotek("ab");
  k.$("datotekeIskanje").value = "abc"; k.prikaziIskanjeDatotek("abc");
  await o.odgovori("isciDatoteke", [{ ime: "ab.txt" }]);           // odgovor na »ab« pride po zacetku »abc«
  var poA = (k.S.iskalneDatoteke || []).map(function (d) { return d.ime; });
  await o.odgovori("isciDatoteke", [{ ime: "abc.txt" }]);
  return { poZapoznelemA: poA, poB: (k.S.iskalneDatoteke || []).map(function (d) { return d.ime; }), niz: k.S.datotekeIskanje };
}

// ---- 7. nadaljevanje s podobnim seznamom: po »Ustavi« zapoznel odgovor ne zacne novega seznama
async function nadaljevanje(ustavi) {
  var o = okolje({ kat: { vrsta: ["s1", "s2"], vrstaZeton: 3, aktivni: { id: "s2" }, zahtevaPredvajanja: 0, zahtevaVnosa: 0 },
                   zaceti: 0, skrit: 0, predvajajIzVrste: function () { return false; } });
  var k = o.kontekst;
  k.zacniSeznam = function () { k.zaceti++; return true; }; k.skrijKatTrak = function () { k.skrit++; };
  o.nalozi(funkcija("prekliciKatZahtevo") + funkcija("ustaviKatPredvajanje") + funkcija("nadaljujPodobni"));
  k.nadaljujPodobni(true);
  if (ustavi) k.ustaviKatPredvajanje();
  await o.odgovori("mediaNazadnje", { vnosi: [{ id: "n1" }] });
  return k.zaceti;
}

// ---- 8. zapiski: izbran B, nato C; C se nalozi prvi, zapozneli B ga ne sme prepisati
async function zapiski() {
  var o = okolje({ Z: { aktivni: null, casovnik: 0, pogled: false }, shraniZapisekZdaj: function () {}, narisiViriZapiska: function () {},
                   narisiPogledZapiska: function () {}, naloziZapiske: function () {} });
  var k = o.kontekst;
  o.nalozi(funkcija("odpriZapisek"));
  k.odpriZapisek("B"); k.odpriZapisek("C");
  await o.odgovori("zapisekDobi", { id: "C", naslov: "c", besedilo: "besedilo C" }, 1);
  await o.odgovori("zapisekDobi", { id: "B", naslov: "b", besedilo: "besedilo B" });
  return { aktivni: k.Z.aktivni && k.Z.aktivni.id, polje: k.$("zapisekBesedilo").value };
}

// ---- 9. omemba datoteke: pot z dobesednim »%20«, presledkom in oklepajem se odpre nespremenjena
async function omemba() {
  var pot = "/tmp/a%20b (1).txt";
  var o = okolje({ Z: { aktivni: null, omembe: [], izbranaOmemba: 0 }, S: { programi: [] }, narisiOmembe: function () {},
                   zapriOmembe: function () {}, shraniZapisekKmalu: function () {}, odpriSplet: function () {}, odpriZapisek: function () {},
                   iskanjeOmembe: function () { return { niz: "a%", zacetek: 0 }; } });
  var k = o.kontekst;
  o.nalozi(funkcija("kodirajPotOmembe", true) + funkcija("ponudiOmembe") + funkcija("vstaviOmembo") + funkcija("odpriCiljZapiska"));
  k.ponudiOmembe();
  o.klici.forEach(function (x) { x.konec = true; x.res(x.m === "isciDatoteke" ? [{ ime: "a.txt", pot: pot }] : []); });
  await tik();
  var ta = k.$("zapisekBesedilo"); ta.value = "@a%"; ta.selectionStart = 3;
  k.vstaviOmembo(k.Z.omembe[0]);
  var m = /\[@([^\]]{1,160})\]\(([^)\s]{1,2048})\)/.exec(ta.value);      // OMEMBA_RE: cilj, kot ga prebere pogled zapiska
  if (!m) throw new Error("omemba ni razpoznana: " + ta.value);
  o.klici.length = 0;
  k.odpriCiljZapiska(m[2]);
  k.odpriCiljZapiska("safeer:datoteka:/tmp/stara%20omemba.txt");        // omemba iz starejse razlicice (nekodirana) ostane kot prej
  return { odprto: o.klici.map(function (x) { return x.a[0]; }), pricakovano: pot };
}

// ---- 10. plakati http://: vsak odgovor nastavi svojo sliko (stiri hkrati)
async function plakati() {
  var slike = [0, 1, 2, 3, 4].map(function () { return { src: "" }; });
  var o = okolje({ PLAKATI: { vrsta: slike.map(function (img, i) { return { img: img, url: "http://x/" + i }; }), teko: 0 } });
  o.nalozi(funkcija("plakatPrenesi", true) + funkcija("plakatNaprej"));
  o.kontekst.plakatNaprej();
  var hkrati = o.klici.length;
  for (var i = 0; i < 5; i++) await o.odgovori("mediaPlakat", { pot: "/p/" + o.klici.filter(function (x) { return !x.konec; })[0].a[0].slice(-1) });
  return { hkrati: hkrati, slike: slike.map(function (s) { return s.src; }), teko: o.kontekst.PLAKATI.teko };
}

async function zazeni(ime, fn) {
  try { izidi[ime] = await fn(); } catch (e) { izidi[ime] = { izjema: String(e && e.message || e) }; }
}
(async function () {
  await zazeni("gumbiTv", gumbiTv);
  await zazeni("posiljanjeDrug", function () { return posiljanje(true); });
  await zazeni("posiljanjeDrugBrezOsnutka", function () { return posiljanje(true, true); });
  await zazeni("posiljanjeIsti", function () { return posiljanje(false); });
  await zazeni("iskanjeDatotek", iskanjeDatotek);
  await zazeni("nadaljevanjePoUstavi", function () { return nadaljevanje(true); });
  await zazeni("nadaljevanjeBrezUstavi", function () { return nadaljevanje(false); });
  await zazeni("zapiski", zapiski);
  await zazeni("omemba", omemba);
  await zazeni("plakati", plakati);
  console.log(JSON.stringify(izidi));
})();
