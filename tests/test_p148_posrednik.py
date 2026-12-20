"""1.0.148 (ecc, kos 12): neuspel zapis stanja ob MENJAVI vrat sistemskega posrednika (core/sistemski_posrednik.py).

Posrednik poslusa samo na enih vratih; ko se vrata zamenjajo, stara niso vec nasa (mrtva ali jih je zasedel drug
proces). Ce zapisa novih vrat ni mogoce shraniti, namizje ne sme ostati usmerjeno na stara vrata: vrnejo se
uporabnikove vrednosti po zapisu, ki je ostal na disku (zapis je atomski).

gsettings je slovar (pravega preizkus nikoli ne poklice), datoteke so v tmp_path."""
import contextlib
import json

from core import shramba_json
from core import sistemski_posrednik as sp

UPORABNIKOVI = {
    "org.gnome.system.proxy mode": "'manual'",
    "org.gnome.system.proxy.http host": "'proxy.example'", "org.gnome.system.proxy.http port": "3128",
    "org.gnome.system.proxy.https host": "'proxy.example'", "org.gnome.system.proxy.https port": "3128",
    "org.gnome.system.proxy.socks host": "''", "org.gnome.system.proxy.socks port": "0",
}


class _LazniGsettings:
    def __init__(self, vrednosti):
        self.v, self.klici = dict(vrednosti), []

    def __call__(self, *a):
        self.klici.append(a)
        ime = a[1] + " " + a[2]
        if a[0] == "get":
            return self.v.get(ime)
        self.v[ime] = a[3]
        return ""


@contextlib.contextmanager
def _poln_disk(*_a, **_k):
    raise OSError(28, "No space left on device")
    yield  # pragma: no cover


def _nov(tmp_path):
    g = _LazniGsettings(UPORABNIKOVI)
    return sp.SistemskiPosrednik(str(tmp_path / "stanje" / "sistemski-posrednik.json"), gsettings=g,
                                 okolje={"XDG_CURRENT_DESKTOP": "X-Cinnamon"}), g


def test_neuspel_zapis_ob_menjavi_vrat_ne_pusti_starih_vrat(tmp_path, monkeypatch):
    s, g = _nov(tmp_path)
    assert s.vklopi(8000) is True
    assert g.v["org.gnome.system.proxy.http port"] == "8000"
    monkeypatch.setattr(shramba_json, "atomsko_odpri", _poln_disk)
    assert s.vklopi(9000) is False
    assert "9000" not in g.v.values(), "brez zapisa nova vrata niso nastavljena"
    assert g.v == UPORABNIKOVI, "stara vrata 8000 niso vec nasa: namizje dobi nazaj uporabnikove vrednosti"
    assert s.nastavljen() is False


def test_neuspel_zapis_brez_menjave_vrat_ne_spremeni_nicesar(tmp_path, monkeypatch):
    # Po ponovnem zagonu (zapis 8000 ostal, _vrata = 0) vklop istih vrat ne sme ob neuspelem zapisu nic pospravljati.
    s, g = _nov(tmp_path)
    assert s.vklopi(8000) is True
    s2 = sp.SistemskiPosrednik(s.pot_stanja, gsettings=g, okolje={"XDG_CURRENT_DESKTOP": "X-Cinnamon"})
    pred, klicev = dict(g.v), len(g.klici)
    monkeypatch.setattr(shramba_json, "atomsko_odpri", _poln_disk)
    assert s2.vklopi(8000) is False
    assert g.v == pred and [k for k in g.klici[klicev:] if k[0] == "set"] == []
    with open(s.pot_stanja, encoding="utf-8") as f:
        assert json.load(f)["vrata"] == 8000
