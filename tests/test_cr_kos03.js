/* Najdbe pregleda CodeRabbit, kos 03 (20. 12. 2026): vedenjski preizkusi pravih funkcij iz assets/os/delovna.js,
 * izhod.js in kavc.js v node (vm) z laznim DOM-om in mostom. Pozene ga tests/test_cr_kos03.py; izpise JSON z izidi.
 * KOS03_KOREN: koren drevesa, iz katerega beremo skripte (privzeto ta repozitorij) - za dokaz »pade brez popravka«. */
"use strict";
var fs = require("fs"), path = require("path"), vm = require("vm");
var KOREN = process.env.KOS03_KOREN || path.join(__dirname, "..");
function beri(ime) { return fs.readFileSync(path.join(KOREN, "assets", "os", ime), "utf8"); }
var DELOVNA = beri("delovna.js"), IZHOD = beri("izhod.js"), KAVC = beri("kavc.js");

function stej(niz, znak) { return niz.split(znak).length - 1; }
// Funkcija na prvi ravni ovoja (zamik 2): enovrsticna ali do prve vrstice "  }".
function funkcija(js, ime, neobvezna) {
  var a = js.indexOf("\n  function " + ime + "(");
  if (a < 0) { if (neobvezna) return ""; throw new Error("ni funkcije " + ime); }
  var vrstica = js.slice(a + 1, js.indexOf("\n", a + 1));
  if (/\}\s*$/.test(vrstica) && stej(vrstica, "{") === stej(vrstica, "}")) return vrstica + "\n";
  return js.slice(a + 1, js.indexOf("\n  }\n", a) + 5);
}
function tik() { return new Promise(function (r) { setImmediate(r); }); }

// ---- lazni DOM, most in casovniki
function El(oznaka, razred, besedilo) {
  this.oznaka = oznaka; this.className = razred || ""; this.textContent = besedilo == null ? "" : besedilo;
  this.style = {}; this.children = []; this.poslusalci = {}; this.atr = {}; this.hidden = false; this.disabled = false; this.value = "";
}
El.prototype.setAttribute = function (k, v) { this.atr[k] = v; };
El.prototype.getAttribute = function (k) { return k in this.atr ? this.atr[k] : null; };
El.prototype.addEventListener = function (v, f) { (this.poslusalci[v] = this.poslusalci[v] || []).push(f); };
El.prototype.appendChild = function (o) { this.children.push(o); return o; };
El.prototype.insertBefore = function (o) { this.children.push(o); return o; };
El.prototype.remove = function () { this.odstranjen = true; };
El.prototype.contains = function () { return false; };
El.prototype.focus = function () {};
El.prototype.klikni = function () { (this.poslusalci.click || []).forEach(function (f) { f({ preventDefault: function () {} }); }); };
Object.defineProperty(El.prototype, "innerHTML", { get: function () { return ""; }, set: function () { this.children = []; } });

function okolje(dodatki) {
  var o = { klici: [], casi: [], vsi: [], obvestila: [], idji: {} };
  o.kontekst = {
    el: function (a, b, c) { var e = new El(a, b, c); o.vsi.push(e); return e; },
    $: function (id) { return o.idji[id] || (o.idji[id] = new El("div")); },
    t: function (k) { return k; },
    klic: function (m, a) { return new Promise(function (res, rej) { o.klici.push({ m: m, a: a, res: res, rej: rej }); }); },
    obvesti: function (b) { o.obvestila.push(b); },
    setTimeout: function (fn, ms) { o.casi.push({ fn: fn, ms: ms, id: o.casi.length + 1 }); return o.casi.length; },
    clearTimeout: function (id) { var c = o.casi[id - 1]; if (c) c.preklican = true; },
    document: { body: new El("body"), activeElement: null, addEventListener: function () {}, removeEventListener: function () {},
                createElement: function (a) { return new El(a); } },
    velikost: function () { return ""; }, D: { vir: null }, odpriVir: function (v) { o.odprto = (o.odprto || []).concat([v]); },
    console: console
  };
  Object.keys(dodatki || {}).forEach(function (k) { o.kontekst[k] = dodatki[k]; });
  vm.createContext(o.kontekst);
  o.nalozi = function (koda) { vm.runInContext(koda, o.kontekst); };
  // Odgovori na prvi se neodgovorjeni klic metode m.
  o.odgovori = function (m, v, zavrni) {
    var k = o.klici.filter(function (x) { return x.m === m && !x.konec; })[0];
    if (!k) throw new Error("ni cakajocega klica " + m + " (klici: " + o.klici.map(function (x) { return x.m; }).join(",") + ")");
    k.konec = true; if (zavrni) k.rej(v); else k.res(v);
    return tik();
  };
  o.zivi = function () { return o.casi.filter(function (c) { return !c.preklican && !c.sprozen; }); };
  o.sprozi = function () { var c = o.zivi()[0]; if (!c) throw new Error("ni casovnika"); c.sprozen = true; c.fn(); return tik(); };
  return o;
}

var izidi = {};

// ---- 1. okno Novo: odgovor preklicane potrditve ne sme v drugo okno
async function oknoNovo(uspeh, lastnik) {
  var o = okolje({ NO: { nastavitve: null, kam: "/d" }, napakaNovo: function (k) { return "napaka:" + k; }, razveljavitve: [] });
  o.kontekst.zapomniDejanje = function (z) { o.kontekst.razveljavitve.push(z); return null; };
  o.nalozi(funkcija(DELOVNA, "zapriOknoNovo") + funkcija(DELOVNA, "potrdiNovo"));
  var k = o.kontekst, A = { nacin: "mapa" }, B = { nacin: "mapa" };
  k.NO.nastavitve = A; k.$("novoIme").value = "a"; k.$("oknoNovo").hidden = false; k.$("novoNapaka").hidden = true;
  k.potrdiNovo();
  if (!lastnik) {                       // Preklici, nato drugo okno (odpriOknoNovo): novo odprtje z drugimi nastavitvami
    k.zapriOknoNovo(); k.NO.nastavitve = B; k.$("oknoNovo").hidden = false; k.$("novoIme").value = "tipkam"; k.$("novoPotrdi").disabled = true;
  }
  await o.odgovori("novaMapa", uspeh ? { ok: true, pot: "/d/a" } : { ok: false, napaka: "obstaja" });
  return { oknoOdprto: !k.$("oknoNovo").hidden, nastavitveDrugega: k.NO.nastavitve === B, napakaVidna: !k.$("novoNapaka").hidden,
           gumbOnemogocen: k.$("novoPotrdi").disabled, razveljavitev: k.razveljavitve.length,
           navigacija: (o.odprto || []).map(function (v) { return v.pot; }) };
}

// ---- 2. iskanje na namizju: zaprtje razveljavi odlozeno iskanje, cakajoce odgovore in Enter
function iskanje() {
  var o = okolje({ I: { st: 5, casovnik: 0, enterCasovnik: 0, poEnter: true, caka: true, zadnji: "fire", zadetki: [1] } });
  var k = o.kontekst;
  k.I.casovnik = k.setTimeout(function () {}, 220); k.I.enterCasovnik = k.setTimeout(function () {}, 1500);
  o.nalozi(funkcija(DELOVNA, "skrijZadetke"));
  var st = k.I.st;
  k.skrijZadetke();
  // Pogoj oddaje obrazca (poveziIskanje): Enter z istim besedilom mora iskati znova ali izbrati, ne cakati v prazno.
  var enterCakaVPrazno = "fire" === k.I.zadnji && k.I.caka;
  return { odgovorVelja: st === k.I.st, ziviCasovniki: o.zivi().length, poEnter: k.I.poEnter, enterCakaVPrazno: enterCakaVPrazno,
           skrito: k.$("zadetki").hidden };
}

// ---- 2b. klik na vrstico, ki jo je novo iskanje ze odstranilo, ni klik zunaj lupe (ne preklice tega iskanja)
function klikZunaj() {
  var k = {}; vm.createContext(k); vm.runInContext(funkcija(DELOVNA, "klikZunajLupe"), k);
  function cilj(vVrhu, povezan, zadetek) {
    return { isConnected: povezan, closest: function (s) { return s === ".vrh" ? (vVrhu ? {} : null) : s === ".zadetek" ? (zadetek ? {} : null) : null; } };
  }
  return { odstranjenaVrstica: k.klikZunajLupe(cilj(false, false, true)), namizje: k.klikZunajLupe(cilj(false, true, false)),
           odstranjenDrugElement: k.klikZunajLupe(cilj(false, false, false)), vLupi: k.klikZunajLupe(cilj(true, true, true)) };
}

// ---- 7. iskanje medijev: pocisti razveljavi odlozeno iskanje in odgovore na poti
async function iskanjeMedijev() {
  var risanj = 0;
  function novo() {
    var o = okolje({ MI: { cas: null, zahteva: 0, zadetki: [] }, jezik: "sl", narisiMedijZadetke: function () { risanj++; } });
    o.nalozi(funkcija(DELOVNA, "medijIsci") + funkcija(DELOVNA, "medijIskanjePocisti"));
    return o;
  }
  var a = novo(); a.kontekst.medijIsci("rock"); a.kontekst.medijIskanjePocisti();
  var odlozenoZivo = a.zivi().length;
  var b = novo(); b.kontekst.medijIsci("rock"); await b.sprozi();
  b.kontekst.medijIskanjePocisti();
  await b.odgovori("knjiznicaMedijev", []); await b.odgovori("mediaIsciPredpomnilnik", []);
  await b.odgovori("mediaKatalog", { vnosi: [] }); await b.odgovori("mediaKatalog", { vnosi: [] });
  await tik();
  return { odlozenoZivo: odlozenoZivo, risanjPoZaprtju: risanj };
}

// ---- 10. programi postaje: velja samo odgovor za zadnjo izbiro
async function tokovi() {
  function novo() {
    var o = okolje({ M: {}, MI: { zadetki: [] }, narisiTokove: function () {}, odpriIzKataloga: function () {},
                     medijOsvezi: function () {}, medijIskanjePocisti: function () {} });
    o.nalozi(funkcija(DELOVNA, "naloziTokove") + funkcija(DELOVNA, "medijIzberi"));
    return o;
  }
  var dva = [{ id: "1", naslov: "a" }, { id: "2", naslov: "b" }];
  var a = novo(), k = a.kontekst;
  k.naloziTokove({ vrsta: "radio", id: "A" }); k.naloziTokove({ vrsta: "radio", id: "B" });
  await a.odgovori("mediaTokovi", dva);                      // pozni odgovor postaje A
  var poA = k.M.tokovi ? k.M.tokovi.postaja : null;
  await a.odgovori("mediaTokovi", dva);
  var poB = k.M.tokovi ? k.M.tokovi.postaja : null;
  var b = novo(); k = b.kontekst;
  k.naloziTokove({ vrsta: "radio", id: "A" });
  k.MI.zadetki = [{ lokalno: true, d: { pot: "/glasba/x.mp3" } }]; k.medijIzberi(0);    // lokalna izbira med cakanjem
  await b.odgovori("mediaTokovi", dva);
  return { poPoznemA: poA, poB: poB, poLokalni: k.M.tokovi ? k.M.tokovi.postaja : null };
}

// ---- 6. razveljavi: zavrnjen klic mostu zapisa ne izgubi (en ponovni poskus)
async function razveljavi() {
  var starejsi = { vrsta: "novo", pari: [["", "/d/s"]] }, zapis = { vrsta: "novo", pari: [["", "/d/n"]] };
  var o = okolje({ RZ: [starejsi, zapis] }), k = o.kontekst;
  o.nalozi(funkcija(DELOVNA, "razveljavi"));
  k.razveljavi(); await o.odgovori("razveljaviDatoteke", "brez mosta", true); await tik();
  var poPrvem = k.RZ.indexOf(zapis) === k.RZ.length - 1 && k.RZ.length === 2;
  k.razveljavi(); var isti = o.klici[1] && o.klici[1].a[0] === zapis;
  if (isti) { await o.odgovori("razveljaviDatoteke", "brez mosta", true); await tik(); }
  return { zapisOstane: poPrvem, drugiPoskusIsti: !!isti, poDrugemSeZatakne: k.RZ.indexOf(zapis) >= 0, starejsiOstane: k.RZ.indexOf(starejsi) >= 0 };
}

// ---- 5. predogled: vnos iz Smeti (e.pot = izvirna pot) se ne predogleda
function predogled() {
  function odpre(e) {
    var o = okolje({ stranskoBesedilo: function () { return ""; }, cas: function () { return ""; }, odpriVnos: function () {} });
    o.nalozi(funkcija(DELOVNA, "predogled"));
    o.kontekst.predogled(e);
    return o.kontekst.document.body.children.length;
  }
  return { smeti: odpre({ ime: "a.png", pot: "/dom/a.png", vrsta: "slika", smeti: "id1" }),
           navadna: odpre({ ime: "a.png", pot: "/dom/a.png", vrsta: "slika" }) };
}

// ---- 9. okna z napredkom: odgovor po zaprtju ne nastavi novega casovnika
async function poizvedovanje(ime, zacetek, stanje, odgovor, datoteka) {
  var o = okolje(), k = o.kontekst;
  o.nalozi(funkcija(DELOVNA, ime));
  k[ime]({ ime: "a", pot: "/d/a" });
  if (datoteka) {                                            // pretvoriDatoteko: najprej izbira oblike
    await o.odgovori("pretvorbaMoznosti", { cilji: ["png"], orodje: true, skupina: "slika" });
    o.vsi.filter(function (e) { return e.textContent === "PNG"; })[0].klikni();
  }
  await o.odgovori(zacetek, odgovor);
  if (!o.klici.some(function (x) { return x.m === stanje && !x.konec; })) await o.sprozi();    // casovnik -> vprasanje o stanju
  o.vsi.filter(function (e) { return e.textContent === "shrZapri"; })[0].klikni();            // uporabnik zapre okno
  await o.odgovori(stanje, odgovor);                                                         // odgovor, ki je bil na poti
  return o.zivi().length;
}

// ---- 3. »Predvajaj na«: gostitelj delovne povrsine pove, ali tece video
async function videoNaNapravo(vrsta) {
  var o = okolje({ M: { zadnje: { stanje: "predvaja", vrsta: vrsta, naslov: "x" } }, naloziIzhode: function () {}, narisiIzhode: function () {} });
  o.nalozi(IZHOD + "\n" + funkcija(DELOVNA, "izhodGost"));
  var k = o.kontekst;
  vm.runInContext('SafeerIzhod.naNapravo(SafeerIzhod.novoStanje(), { id: "tv", ime: "TV", vrsta: "naprava" }, izhodGost());', k);
  var metoda = o.klici[0].m;
  await o.odgovori(metoda, metoda === "predvajajNaNapravo" ? { ok: true } : true);
  return { metoda: metoda, obvestilo: o.obvestila[0] };
}

// ---- 4. izhod.js: oznako »povezujem« pocisti samo zadnja zahteva
function izhodLastnistvo() {
  var k = {}; vm.createContext(k); vm.runInContext(IZHOD, k);
  var klici = [], gost = { klic: function (m, a, ok, napaka) { klici.push({ m: m, ok: ok, napaka: napaka }); },
    obvesti: function () {}, osvezi: function () {}, narisi: function () {}, pozneje: function () {} };
  var S = vm.runInContext("SafeerIzhod", k), izid = {};
  var A = { id: "a", ime: "A", vrsta: "zvocnik" }, B = { id: "b", ime: "B", vrsta: "zvocnik" }, N = { id: "n", ime: "N", vrsta: "naprava" };
  var st = S.novoStanje();
  S.izberi(st, A, {}, gost); S.izberi(st, B, {}, gost);
  klici[0].ok({ ok: true }); izid.poUspehuA = st.caka;        // B se povezuje
  klici[1].ok({ ok: true }); izid.poUspehuB = st.caka;
  st = S.novoStanje(); klici = [];
  S.izberi(st, N, {}, gost); S.izberi(st, B, {}, gost);
  klici[0].ok(false); izid.poNeuspehuNaprave = st.caka;
  st = S.novoStanje(); klici = [];
  S.izberi(st, A, {}, gost); S.izberi(st, B, {}, gost);
  klici[0].napaka(); izid.poNapakiA = st.caka;
  return izid;
}

// ---- 11. igralni plosek na drsniku: levo/desno spremeni vrednost, ne premakne izbora
function plosek() {
  function pozeni(gumb, element) {
    var premiki = [], dogodki = [];
    if (element.type === "range") {
      element.stepUp = function () { this.value = String(Math.min(100, +this.value + 1)); };
      element.stepDown = function () { this.value = String(Math.max(0, +this.value - 1)); };
      element.dispatchEvent = function (e) { dogodki.push(e.type); };
    }
    var gumbi = []; gumbi[gumb] = { pressed: true };
    var k = { document: { activeElement: element, body: {} }, navigator: { getGamepads: function () { return [{ buttons: gumbi, axes: [0, 0] }]; } },
              requestAnimationFrame: function () {}, plosek: { stanje: {}, cas: {} }, nacinTipk: function () {}, nazaj: function () {},
              premakni: function (s) { premiki.push(s); return true; },
              Event: function (vrsta) { this.type = vrsta; }, MouseEvent: function (vrsta) { this.type = vrsta; } };
    vm.createContext(k);
    vm.runInContext(funkcija(KAVC, "gumbPloska") + funkcija(KAVC, "smerPloska", true) + funkcija(KAVC, "beriPlosek"), k);
    k.beriPlosek();
    return { vrednost: element.value, premiki: premiki, dogodki: dogodki };
  }
  return { desnoNaDrsniku: pozeni(15, { type: "range", value: "5" }), levoNaDrsniku: pozeni(14, { type: "range", value: "5" }),
           gorNaDrsniku: pozeni(12, { type: "range", value: "5" }), desnoNaGumbu: pozeni(15, { type: "button", value: "" }) };
}

async function zazeni(ime, fn) {
  try { izidi[ime] = await fn(); } catch (e) { izidi[ime] = { izjema: String(e && e.message || e) }; }
}
(async function () {
  await zazeni("oknoDrugoUspeh", function () { return oknoNovo(true, false); });
  await zazeni("oknoDrugoNapaka", function () { return oknoNovo(false, false); });
  await zazeni("oknoLastnik", function () { return oknoNovo(true, true); });
  await zazeni("iskanje", iskanje);
  await zazeni("klikZunaj", klikZunaj);
  await zazeni("iskanjeMedijev", iskanjeMedijev);
  await zazeni("tokovi", tokovi);
  await zazeni("razveljavi", razveljavi);
  await zazeni("predogled", predogled);
  var tece = { ok: true, id: "1", ime: "a", stanje: "prenasam", velikost: 10 };
  await zazeni("okno_shraniNaNapravo", function () { return poizvedovanje("shraniNaNapravo", "shraniNaNapravo", "shrambaStanje", tece); });
  await zazeni("okno_pretvoriVideo", function () { return poizvedovanje("pretvoriVideo", "pretvoriVideo", "pretvorbaStanje", { ok: true, id: "1", ime: "a", stanje: "pretvarjam" }); });
  await zazeni("okno_pretvoriMapo", function () { return poizvedovanje("pretvoriMapo", "pretvoriVec", "pretvorbaSkupina", { ok: true, id: "1", skupaj: 2, uspesno: 0, opravila: [] }); });
  await zazeni("okno_pretvoriDatoteko", function () { return poizvedovanje("pretvoriDatoteko", "pretvoriDatoteko", "pretvorbaDatotekeStanje", { ok: true, id: "1", stanje: "tece" }, true); });
  await zazeni("videoFilm", function () { return videoNaNapravo("film"); });
  await zazeni("videoGlasba", function () { return videoNaNapravo("glasba"); });
  await zazeni("izhod", izhodLastnistvo);
  await zazeni("plosek", plosek);
  console.log(JSON.stringify(izidi));
})();
