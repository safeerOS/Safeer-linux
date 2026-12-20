"""Safeer DRM (assets/safeer_drm/main.js): SPOTIFY_ZACETEK deluje samo v dokumentu https://open.spotify.com.

Skripta je prijavljena prek Page.addScriptToEvaluateOnNewDocument in zato tece v VSAKEM dokumentu okna (okvirji,
navigacija na tuj https naslov). V tujem dokumentu ne sme ovijati fetch/XHR/play in ne sme ponuditi
window.__safeerSpotify (klic API Spotify s tujim zetonom). Medijski center (core/spotify_racun.py) jo klice samo v
glavnem okvirju strani open.spotify.com (Runtime.evaluate). Skripta tece v node (vm) z laznim oknom; brez Electrona."""
import json
import pathlib
import shutil
import subprocess

import pytest

TU = pathlib.Path(__file__).resolve().parents[1]

NODE = r"""
"use strict";
var fs = require("fs"), vm = require("vm");
var MAIN = fs.readFileSync(process.argv[1], "utf8");
var a = MAIN.indexOf("const SPOTIFY_ZACETEK = `"), b = MAIN.indexOf("})();`;", a) + 7;
var koda = eval(MAIN.slice(a + "const SPOTIFY_ZACETEK = ".length, b));
function dokument(izvor) {
  var izvFetch = function () { return Promise.resolve({ status: 200, text: function () { return Promise.resolve(""); } }); };
  function XHR() {}
  XHR.prototype.open = function () {}; XHR.prototype.setRequestHeader = function () {}; XHR.prototype.send = function () {};
  function Medij() {}
  Medij.prototype.play = function () {};
  var w = { location: { origin: izvor }, fetch: izvFetch, XMLHttpRequest: XHR, HTMLMediaElement: Medij,
            Object: Object, Array: Array, Set: Set, JSON: JSON, URL: URL, Promise: Promise, Boolean: Boolean, String: String };
  w.window = w;
  var k = vm.createContext(w);
  vm.runInContext(koda, k);
  return [izvor, typeof w.__safeerSpotify, w.fetch === izvFetch];
}
var izid = ["https://open.spotify.com", "https://zlo.example", "https://open.spotify.com.zlo.example",
            "https://accounts.spotify.com", "null"].map(dokument);
console.log(JSON.stringify(izid));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node ni namescen")
def test_spotify_zacetek_samo_v_open_spotify():
    r = subprocess.run(["node", "-e", NODE, str(TU / "assets" / "safeer_drm" / "main.js")], text=True,
                       capture_output=True, timeout=60, check=False)
    assert r.returncode == 0, r.stderr[-3000:]
    izid = {i: (tip, fetch_nedotaknjen) for i, tip, fetch_nedotaknjen in json.loads(r.stdout.strip().splitlines()[-1])}
    # Stran Spotify: most in ovoj fetch (zajem zetona strani) ostaneta.
    assert izid["https://open.spotify.com"] == ("object", False), izid
    # Tuj dokument (tudi podobno ime, prijava drugega okvirja, sandbox »null«): nic.
    for izvor in ("https://zlo.example", "https://open.spotify.com.zlo.example", "https://accounts.spotify.com", "null"):
        assert izid[izvor] == ("undefined", True), (izvor, izid)
