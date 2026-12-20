"""Safeer DRM (assets/safeer_drm/main.js): zeton Spotify se da samo strani https://open.spotify.com.

Okno storitve sme na vsak https naslov, SPOTIFY_ZACETEK pa tece v vsakem dokumentu okna (tudi tujem). Zeton iz glave
Authorization zahteve na *.spotify.com se zato ne sme vstaviti v tuj dokument (npr. po navigaciji, ko did-navigate
pozabi zadnji dani zeton). Prava funkcija nastaviSejo tece v node (vm) z laznim oknom; koda, ki jo glavni proces
poslje v executeJavaScript, se izvede v laznem dokumentu z danim izvorom. Brez Electrona in brez omrezja."""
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
var a = MAIN.indexOf("\nfunction nastaviSejo(");
var odsek = MAIN.slice(MAIN.lastIndexOf("\n}\n", a) + 3, MAIN.indexOf("\n}\n", a) + 3);
var izvor = "", prejeto = [], glave = null;
var ses = { webRequest: { onBeforeRequest: function () {}, onCompleted: function () {},
                          onBeforeSendHeaders: function (_f, cb) { glave = cb; } },
            setPermissionRequestHandler: function () {}, setPermissionCheckHandler: function () {}, on: function () {} };
function dokument() {
  var w = { location: { origin: izvor }, __safeerSpotify: { nastavi: function (z) { prejeto.push([izvor, z]); } } };
  w.window = w;
  return vm.createContext(w);
}
var k = vm.createContext({ spotify: true, zapisi: function () {}, pravila: null, Promise: Promise, JSON: JSON,
  okno: { webContents: { executeJavaScript: function (s) { vm.runInContext(s, dokument()); return Promise.resolve(); } } } });
vm.runInContext(odsek, k);
vm.runInContext("nastaviSejo", k)(ses);
var rokovalnik = /wc\.on\('did-navigate',\s*([^\n]*)\);\n/.exec(MAIN);
function zahteva(z) {
  glave({ url: "https://api.spotify.com/v1/me", resourceType: "xhr",
          requestHeaders: { Authorization: "Bearer " + z } }, function () {});
}
izvor = "https://open.spotify.com"; zahteva("zetonAzetonAzetonAzetonA");
// Okno odide na tuj https naslov (did-navigate pozabi zeton); pozna zahteva seje na *.spotify.com nosi Bearer.
izvor = "https://zlo.example"; if (rokovalnik) vm.runInContext("(" + rokovalnik[1] + ")()", k);
zahteva("zetonAzetonAzetonAzetonA");
zahteva("zetonBzetonBzetonBzetonB");        // osvezen zeton, okno se vedno na tujem naslovu
izvor = "https://open.spotify.com.zlo.example"; zahteva("zetonCzetonCzetonCzetonC");
// Nazaj na Spotify: nov dokument dobi zeton znova.
izvor = "https://open.spotify.com"; if (rokovalnik) vm.runInContext("(" + rokovalnik[1] + ")()", k);
zahteva("zetonCzetonCzetonCzetonC");
console.log(JSON.stringify(prejeto));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node ni namescen")
def test_zeton_spotify_samo_strani_open_spotify():
    r = subprocess.run(["node", "-e", NODE, str(TU / "assets" / "safeer_drm" / "main.js")], text=True,
                       capture_output=True, timeout=60, check=False)
    assert r.returncode == 0, r.stderr[-3000:]
    prejeto = json.loads(r.stdout.strip().splitlines()[-1])
    assert [i for i, _ in prejeto if i != "https://open.spotify.com"] == [], prejeto
    assert prejeto == [["https://open.spotify.com", "zetonAzetonAzetonAzetonA"],
                       ["https://open.spotify.com", "zetonCzetonCzetonCzetonC"]], prejeto
