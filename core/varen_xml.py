"""Varno razclenjevanje XML iz omrezja in uporabniskih datotek (DLNA, Plex, RSS, OOXML).

Notranji DTD in deklaracije entitet zavrnemo na ravni expat, ne z iskanjem po besedilu: deluje za vsako kodiranje
(UTF-16 ...) in zaustavi eksplozijo entitet. Zunanjih DTD expat ne nalaga. Napaka je ET.ParseError, kot pri
ET.fromstring, zato klici ostanejo enaki.
"""
import xml.etree.ElementTree as ET
from xml.parsers import expat


def _zavrni(*_args):
    raise ET.ParseError("DTD ali entitete v XML niso dovoljeni")


def fromstring(data):
    gradnik = ET.TreeBuilder()
    p = expat.ParserCreate(None, "}")  # imenski prostori kot {uri}ime, enako kot ET
    p.buffer_text = True
    p.StartDoctypeDeclHandler = lambda ime, sistem, javni, notranji: _zavrni() if notranji else None
    p.EntityDeclHandler = _zavrni
    p.StartElementHandler = lambda ime, atributi: gradnik.start(_ime(ime), {_ime(k): v for k, v in atributi.items()})
    p.EndElementHandler = lambda ime: gradnik.end(_ime(ime))
    p.CharacterDataHandler = gradnik.data
    try:
        p.Parse(data, True)
    except expat.ExpatError as napaka:
        raise ET.ParseError(str(napaka)) from napaka
    return gradnik.close()


def _ime(ime):
    return "{" + ime if "}" in ime else ime
