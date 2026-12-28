"""ECC pregled 13. 12. 2026: gol urlopen v core/ samo z razlogom, dpkg-query le prek core/dpkg_pot."""
import ast
import os

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE = os.path.join(KOREN, "core")

#: Izjeme za gol urlopen (pot relativno na core/ -> razlog). Vsaka mora imeti razlog.
IZJEME_URLOPEN = {
    "varen_url.py": "ovoj sam: shema in vsaka preusmeritev preverjeni pred odpiranjem",
    "uvoz_seznama.py": "vsi klici so fiksni https naslovi (youtube.com, open.spotify.com); koda YouTuba se ne spreminja",
    "izvirni_jezik.py": "fiksen https naslov Wikidata; modul je skupen z Windows in ne sme uvoziti drugih delov Safeerja (test_jezik_vsebine)",
    "youtube_fast.py": "fiksen https naslov YouTube; koda YouTuba se ne spreminja",
}


def _py():
    for koren, _mape, datoteke in os.walk(CORE):
        for d in datoteke:
            if d.endswith(".py"):
                pot = os.path.join(koren, d)
                yield os.path.relpath(pot, CORE), ast.parse(open(pot, encoding="utf-8").read())


def test_ni_golega_urlopen_v_core():
    najdeno = set()
    for rel, drevo in _py():
        for n in ast.walk(drevo):
            if (isinstance(n, ast.Attribute) and n.attr == "urlopen" and isinstance(n.value, ast.Attribute)
                    and n.value.attr == "request") or (isinstance(n, ast.Attribute) and n.attr == "urlopen"
                                                       and isinstance(n.value, ast.Name) and n.value.id in ("urllib", "request")):
                najdeno.add(rel)
            if isinstance(n, ast.ImportFrom) and any(a.name == "urlopen" for a in n.names):
                najdeno.add(rel)
    assert najdeno - set(IZJEME_URLOPEN) == set(), "gol urlopen brez izjeme: %s" % sorted(najdeno - set(IZJEME_URLOPEN))
    assert all(IZJEME_URLOPEN.values())


def test_dpkg_query_ni_klican_po_imenu():
    for rel, drevo in _py():
        for n in ast.walk(drevo):
            if isinstance(n, ast.List) and n.elts and isinstance(n.elts[0], ast.Constant) and n.elts[0].value == "dpkg-query":
                raise AssertionError("%s:%d dpkg-query po imenu" % (rel, n.lineno))
            if isinstance(n, ast.List) and len(n.elts) > 2 and isinstance(n.elts[2], ast.Constant) \
                    and n.elts[2].value == "dpkg-query":     # flatpak-spawn --host dpkg-query
                raise AssertionError("%s:%d dpkg-query po imenu" % (rel, n.lineno))


def test_dpkg_pot_je_v_tovoru():
    for ime in ("install_control_payload.sh", "install_os_payload.sh"):
        besedilo = open(os.path.join(KOREN, "packaging", ime), encoding="utf-8").read()
        assert " dpkg_pot " in besedilo or " dpkg_pot;" in besedilo, ime


def test_dpkg_query_v_flatpaku_najde_ovoj(monkeypatch):
    """V Flatpaku /usr/bin/dpkg-query ni v peskovniku; ovoj v /app/host-bin ga zazene na gostitelju."""
    from core import dpkg_pot
    monkeypatch.setenv("FLATPAK_ID", "si.safeer.os")
    monkeypatch.setattr(dpkg_pot.os.path, "exists", lambda p: p == dpkg_pot.OVOJ_FLATPAK)
    assert dpkg_pot.dpkg_query() == dpkg_pot.OVOJ_FLATPAK


def test_dpkg_query_v_flatpaku_brez_ovoja_ne_isce_po_path(monkeypatch):
    from core import dpkg_pot
    monkeypatch.setenv("FLATPAK_ID", "si.safeer.os")
    monkeypatch.setattr(dpkg_pot.os.path, "exists", lambda p: False)
    monkeypatch.setattr("shutil.which", lambda *a, **k: "/tmp/tuj/dpkg-query")
    assert dpkg_pot.dpkg_query() is None
