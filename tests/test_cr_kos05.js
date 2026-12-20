/* Najdbe pregleda CodeRabbit, kos 05 (20. 12. 2026): vedenjski preizkusi v node (vm) brez Qt in brez Electrona.
 * - assets/safeer_drm/main.js: prave funkcije prikljuciCdp in nastaviSejo z laznim oknom, razhroscevalnikom in sejo;
 * - PretvoriZaTv.qml, PonudnikiProgramov.qml: JavaScript iz datoteke QML (funkcije in rokovalniki) tece nad laznimi
 *   lastnostmi okna - QML tu ne tece, zato se lastnosti (property ...) preberejo iz izvorne kode.
 * Pozene ga tests/test_cr_kos05.py; izpise JSON z izidi. KOS05_KOREN: koren drevesa (dokaz »pade brez popravka«). */
"use strict";
var fs = require("fs"), path = require("path"), vm = require("vm");
var KOREN = process.env.KOS05_KOREN || path.join(__dirname, "..");
function beri() { return fs.readFileSync(path.join.apply(path, [KOREN].concat([].slice.call(arguments))), "utf8"); }
function tik() { return new Promise(function (r) { setImmediate(r); }); }
function med(niz, zacetek, konec, odKod) {
  var a = niz.indexOf(zacetek, odKod || 0);
  if (a < 0) throw new Error("ni zacetka: " + zacetek);
  var b = niz.indexOf(konec, a + zacetek.length);
  if (b < 0) throw new Error("ni konca: " + konec);
  return niz.slice(a + zacetek.length, b);
}

// ------------------------------------------------------------------ Safeer DRM (main.js)
var MAIN = beri("assets", "safeer_drm", "main.js");
function funkcijaMain(ime) {
  var a = MAIN.indexOf("\nfunction " + ime + "(");
  if (a < 0) throw new Error("ni funkcije " + ime);
  return MAIN.slice(a + 1, MAIN.indexOf("\n}\n", a) + 3);
}

async function uporabniskaSkripta() {
  var poslano = [];
  var dbg = { isAttached: function () { return false; }, attach: function () {}, on: function () {},
              sendCommand: function (m, p) { poslano.push([m, p]); return Promise.resolve(); } };
  var k = vm.createContext({ spotify: true, pravila: null, SPOTIFY_ZACETEK: "", SPOTIFY_SCIT: "", zapisi: function () {},
    okno: { loadURL: function () { return Promise.resolve(); }, webContents: { debugger: dbg } },
    uporabniskeSkripte: [{ ime: "oznaka", koda: "globalThis.oznaka = (globalThis.oznaka || 0) + 1;" }],
    setTimeout: setTimeout, Promise: Promise });
  vm.runInContext(funkcijaMain("prikljuciCdp"), k);
  await vm.runInContext("prikljuciCdp()", k);
  var vir = poslano.filter(function (x) { return x[0] === "Page.addScriptToEvaluateOnNewDocument"; }).pop()[1].source;
  function tece(izvor) {
    var stran = vm.createContext({ location: { origin: izvor } });
    vm.runInContext(vir, stran);
    return stran.oznaka || 0;
  }
  return { spotify: tece("https://open.spotify.com"), prijavaGoogle: tece("https://accounts.google.com"),
           okvir: tece("https://www.recaptcha.net"), ponaredek: tece("https://open.spotify.com.zlo.example") };
}

async function zetonPoNalaganju() {
  // nastaviSejo z morebitno spremenljivko zetona tik pred njo (od konca prejsnje funkcije).
  var a = MAIN.indexOf("\nfunction nastaviSejo(");
  var odsek = MAIN.slice(MAIN.lastIndexOf("\n}\n", a) + 3, MAIN.indexOf("\n}\n", a) + 3);
  var dano = [], glave = null;
  var ses = { webRequest: { onBeforeRequest: function () {}, onCompleted: function () {},
                            onBeforeSendHeaders: function (_f, cb) { glave = cb; } },
              setPermissionRequestHandler: function () {}, setPermissionCheckHandler: function () {}, on: function () {} };
  var k = vm.createContext({ spotify: true, zapisi: function () {}, pravila: null, Promise: Promise, JSON: JSON,
    okno: { webContents: { executeJavaScript: function (s) { dano.push(s); return Promise.resolve(); } } } });
  vm.runInContext(odsek, k);
  vm.runInContext("nastaviSejo", k)(ses);
  function zahteva(vrsta) {
    glave({ url: "https://api.spotify.com/v1/me", resourceType: vrsta,
            requestHeaders: { Authorization: "Bearer zetonzetonzetonzetonzeton" } }, function () {});
  }
  zahteva("xhr");
  var prvic = dano.length;
  zahteva("xhr");                                  // isti zeton, ista stran: ni ga treba dati znova
  var istaStran = dano.length;
  // Ponovno nalaganje: glavni okvir dobi nov dokument (webContents did-navigate), pomocnik v strani je brez zetona.
  var rokovalniki = MAIN.match(/wc\.on\('did-navigate',\s*([^\n]*)\);\n/g) || [];
  rokovalniki.forEach(function (r) { vm.runInContext("(" + /wc\.on\('did-navigate',\s*([^\n]*)\);\n/.exec(r)[1] + ")()", k); });
  zahteva("xhr");                                  // delavec poslje ISTI zeton
  return { prvic: prvic, istaStran: istaStran, poNalaganju: dano.length };
}

// ------------------------------------------------------------------ QML: lastnosti in JavaScript iz izvorne kode
function lastnosti(qml, zamik) {
  var o = {};
  qml.split("\n").forEach(function (v) {
    var m = new RegExp("^ {" + zamik + "}property (\\w+) (\\w+):\\s*(.*)$").exec(v);
    if (!m) return;
    var zac = m[3].replace(/\s*\/\/.*$/, "");
    o[m[2]] = m[1] === "bool" ? zac === "true" : m[1] === "int" ? Number(zac) || 0 : m[1] === "string" ? JSON.parse(zac) : m[1] === "var" && zac[0] === "[" ? [] : {};
  });
  return o;
}
function predmet(kontekst) {       // id predmeta QML: bere in pise lastnosti (in klice funkcije) istega konteksta
  return new Proxy({}, { get: function (_t, i) { return kontekst[i]; }, set: function (_t, i, v) { kontekst[i] = v; return true; } });
}

function oknoPretvorbe() {
  var Q = beri("assets", "os", "qml", "PretvoriZaTv.qml");
  var o = { klici: [], tece: false };
  var g = lastnosti(Q, 4);
  g.koren = { t: function (kljuc) { return kljuc; }, velikost: function () { return ""; },
              klic: function (m, a, ok, napaka) { o.klici.push({ m: m, a: a, ok: ok, napaka: napaka }); } };
  g.casovnik = { restart: function () { o.tece = true; }, stop: function () { o.tece = false; } };
  g.zapri = g.prenesi = { forceActiveFocus: function () {} };
  g.contentItem = { forceActiveFocus: function () {} };
  g.open = function () {}; g.spremenjeno = function () {}; g.Qt = { callLater: function () {} };
  var k = vm.createContext(g);
  g.okno = predmet(k);
  vm.runInContext(Q.slice(Q.indexOf("    function zacni("), Q.indexOf("    onClosed:")), k);
  vm.runInContext("function __zaprto() { " + med(Q, "    onClosed:", "\n") + " }", k);
  vm.runInContext("function __tik() { " + med(Q, "onTriggered:", "\n    }\n", Q.indexOf("id: casovnik")) + " }", k);
  var pusti = Q.lastIndexOf("onKlik:", Q.indexOf("\"pretvorbaPusti\""));
  vm.runInContext("function __pusti() { " + med(Q, "onKlik:", "\n            }\n", pusti) + " }", k);
  vm.runInContext("function __prenesi() { " + med(Q, "onKlik:", "\n            }\n", Q.indexOf("id: prenesi")) + " }", k);
  o.k = k;
  o.zadnji = function (m) { return o.klici.filter(function (x) { return x.m === m; }).pop(); };
  return o;
}

function pretvorba() {
  var izid = {};
  // 1. Odgovor zacetka pretvorbe A pride, ko je okno ze odprto za pretvorbo B (mapa).
  var o = oknoPretvorbe(), k = o.k;
  k.zacni({ ime: "a.mkv", pot: "/a.mkv" }, false);
  var zacetekA = o.zadnji("pretvoriVideo");
  k.__zaprto();
  k.zacni({ ime: "mapa", pot: "/mapa" }, true);
  o.zadnji("pretvoriVec").ok({ ok: true, id: "B", skupaj: 2, uspesno: 0, opravila: [], po_napravah: {} });
  var besediloB = k.besedilo;
  zacetekA.ok({ ok: true, id: "A", stanje: "pretvarjam", ime: "a.mkv", odstotek: 10 });
  izid.zapoznelZacetek = { id: k.id_, besediloOstane: k.besedilo === besediloB };
  zacetekA.napaka();
  izid.zapoznelaNapakaZacetka = { tece: o.tece, besediloOstane: k.besedilo === besediloB };

  // 2. Odgovor stanja po zaprtju okna ne sme znova zagnati casovnika.
  o = oknoPretvorbe(); k = o.k;
  k.zacni({ ime: "a.mkv", pot: "/a.mkv" }, false);
  o.zadnji("pretvoriVideo").ok({ ok: true, id: "A", stanje: "pretvarjam", ime: "a.mkv" });
  var tekelPrej = o.tece;
  k.__tik();
  k.__zaprto();
  o.zadnji("pretvorbaStanje").ok({ ok: true, id: "A", stanje: "pretvarjam", ime: "a.mkv", odstotek: 50 });
  izid.stanjePoZaprtju = { tekelPrej: tekelPrej, tece: o.tece };

  // 3. Odgovora gumbov »Prenesi sem« in »Pusti na napravi« prejsnje pretvorbe ne smeta risati nove.
  ["__prenesi", "__pusti"].forEach(function (gumb) {
    o = oknoPretvorbe(); k = o.k;
    k.zacni({ ime: "a.mkv", pot: "/a.mkv" }, false);
    o.zadnji("pretvoriVideo").ok({ ok: true, id: "A", stanje: "koncano", ime: "a.mkv" });
    k[gumb]();
    var klicA = o.klici[o.klici.length - 1];
    k.__zaprto();
    k.zacni({ ime: "mapa", pot: "/mapa" }, true);
    o.zadnji("pretvoriVec").ok({ ok: true, id: "B", skupaj: 2, uspesno: 0, opravila: [], po_napravah: {} });
    var prej = k.besedilo;
    klicA.ok({ ok: true, id: "A", stanje: "na_racunalniku", ime: "a.mkv" });
    var poOdgovoru = k.besedilo === prej;
    klicA.napaka();
    izid[gumb] = { metoda: klicA.m, a: klicA.a, poOdgovoru: poOdgovoru, poNapaki: k.besedilo === prej, tece: o.tece, id: k.id_ };
  });

  // 4. Brez zaprtja in novega zacetka vse dela kot prej (ista pretvorba).
  o = oknoPretvorbe(); k = o.k;
  k.zacni({ ime: "a.mkv", pot: "/a.mkv" }, false);
  o.zadnji("pretvoriVideo").ok({ ok: true, id: "A", stanje: "pretvarjam", ime: "a.mkv" });
  k.__tik();
  o.zadnji("pretvorbaStanje").ok({ ok: true, id: "A", stanje: "koncano", ime: "a.mkv" });
  var izbira = k.izbira;
  k.__prenesi();
  o.zadnji("pretvorbaPrenesi").ok({ ok: true, id: "A", stanje: "na_racunalniku", ime: "a.mkv" });
  izid.istaPretvorba = { id: k.id_, izbira: izbira, besedilo: k.besedilo, status: o.zadnji("pretvorbaStanje").a };
  return izid;
}

function github() {
  var Q = beri("assets", "os", "qml", "PonudnikiProgramov.qml");
  var blok = Q.slice(Q.indexOf("id: github\n"), Q.indexOf("function ustreza("));
  var g = lastnosti(blok, 20), klici = [];
  g.koren = { klic: function (m, a, ok, napaka) { klici.push({ m: m, a: a, ok: ok, napaka: napaka }); } };
  g.ghPolje = { text: "predvajalnik" };
  var k = vm.createContext(g);
  g.github = predmet(k);
  vm.runInContext(blok.slice(blok.indexOf("function nastaviShr(")), k);
  vm.runInContext("function __nazaj() " + /ppGhNazaj"\); onKlik: (\{[^\n]*?\}) \}\n/.exec(Q)[1], k);
  var izid = {};
  function izdaja(ime) { return { ok: true, izdaje: [{ ime: ime, datum: "", datoteke: [{ ime: ime + ".deb", nas: true }] }] }; }
  function imena() { return k.izdaje.map(function (x) { return x.ime; }); }

  k.odpriIzdaje("a/A"); var klicA = klici[klici.length - 1];
  k.__nazaj();
  k.odpriIzdaje("b/B"); var klicB = klici[klici.length - 1];
  klicB.ok(izdaja("B 1.0"));
  klicA.ok(izdaja("A 9.9"));
  izid.zapozneleIzdaje = { repo: k.repo, izdaje: imena(), stanje: k.stanje };
  klicA.napaka();
  izid.zapoznelaNapaka = { izdaje: imena(), stanje: k.stanje };

  k.__nazaj();
  k.odpriIzdaje("a/A"); klicA = klici[klici.length - 1];
  k.__nazaj();
  klicA.ok(izdaja("A 9.9"));
  izid.poNazaj = { repo: k.repo, izdaje: imena(), stanje: k.stanje };

  k.isci(); var prvo = klici[klici.length - 1];
  k.isci(); var drugo = klici[klici.length - 1];
  drugo.ok({ ok: true, repozitoriji: [{ repo: "novo/novo", zvrst: "x" }] });
  prvo.ok({ ok: true, repozitoriji: [{ repo: "staro/staro", zvrst: "x" }] });
  izid.zapoznelIskanje = { repozitoriji: k.repozitoriji.map(function (x) { return x.repo; }), stanje: k.stanje };

  k.isci(); var iskanje = klici[klici.length - 1];
  k.odpriIzdaje("b/B"); klicB = klici[klici.length - 1];
  iskanje.ok({ ok: true, repozitoriji: [] });       // odgovor iskanja med odpiranjem izdaj: stanje ostane »iscem«
  izid.iskanjeMedIzdajami = { stanje: k.stanje };
  klicB.ok(izdaja("B 1.0"));
  izid.obicajno = { repo: k.repo, izdaje: imena(), stanje: k.stanje, sistem: k.sistem };
  return izid;
}

async function scenarij(f) { try { return await f(); } catch (e) { return { izjema: String(e && e.stack || e).slice(0, 600) }; } }
(async function () {
  var izidi = {};
  izidi.uporabniskaSkripta = await scenarij(uporabniskaSkripta);
  izidi.zetonPoNalaganju = await scenarij(zetonPoNalaganju);
  izidi.pretvorba = await scenarij(pretvorba);
  izidi.github = await scenarij(github);
  await tik();
  console.log(JSON.stringify(izidi));
})();
