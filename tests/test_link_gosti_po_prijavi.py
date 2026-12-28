"""Po prijavi s kodo krog zaupanja pride sele po povezavi: racunalnik mora svoj Hub zagnati sam, ne sele ob ponovnem zagonu."""
import pytest

from core import link_hub_streznik, safeer_link


def _link(clan, odjav=0, gostitelj=None):
    o = safeer_link.SafeerLink.__new__(safeer_link.SafeerLink)
    o._clan_kroga = lambda: clan
    o._odjav = odjav
    o._gosti_vpisan = -1
    o._hub_gostitelj = gostitelj
    o.klici = []
    o._v_ozadju = o.klici.append
    return o


@pytest.fixture(autouse=True)
def mesh(monkeypatch):
    monkeypatch.setattr(link_hub_streznik, "mesh_vklopljen", lambda: True)


def test_clan_brez_huba_ga_zazene_enkrat():
    o = _link(True)
    o._gosti_po_vpisu()
    o._gosti_po_vpisu()
    assert o.klici == [o._na_lastni_hub]


def test_neclan_in_ze_ustvarjen_hub_nic():
    for o in (_link(False), _link(True, gostitelj=object())):
        o._gosti_po_vpisu()
        assert o.klici == []


def test_po_novi_prijavi_spet_poskusi():
    o = _link(True)
    o._gosti_po_vpisu()
    o._odjav += 1
    o._gosti_po_vpisu()
    assert len(o.klici) == 2


def test_seznam_naprav_sprozi_preverbo():
    o = _link(True)
    o._gosti_po_vpisu = lambda: o.klici.append("preverba")

    def ustavi(*_a):
        raise StopIteration
    o._hub = ustavi
    with pytest.raises(StopIteration):
        o._na_sporocilo_huba({"type": "cast.devices", "devices": [{"id": "x"}]})
    assert o.klici == ["preverba"]


def test_prejet_krog_javi_klicatelju(monkeypatch):
    """Seznam naprav lahko pride PRED krogom: sprozilec mora biti tudi ob prejemu kroga."""
    import json
    from core import link_hub, link_krog

    class Lazni:
        def __init__(self, sporocila):
            self.sporocila = list(sporocila)

        def prejmi(self):
            return self.sporocila.pop(0) if self.sporocila else None

        def zapri(self):
            pass
    redosled = []
    monkeypatch.setattr(link_krog, "sprejmi", lambda *a: redosled.append("krog"))
    p = link_hub.Povezava("wss://x:1/cast/ws", "z", "id", "ime", odtis="ab")
    p.ob_krogu = lambda: redosled.append("javljeno")
    p.tece = True
    p.odjemalec = Lazni([json.dumps({"type": "trust.update", "payload": {}})])
    p._poslusaj()
    assert redosled == ["krog", "javljeno"]


def test_en_sam_gostitelj_ob_socasnih_klicih(monkeypatch):
    import threading
    import time
    ustvarjeni = []

    class G:
        def __init__(self, **_k):
            time.sleep(0.05)
            ustvarjeni.append(self)
            self.streznik = type("S", (), {})()
    monkeypatch.setattr(link_hub_streznik, "HubGostitelj", G)
    monkeypatch.setattr(link_hub_streznik, "PreverjeniHubi", lambda *_a: None)
    monkeypatch.setattr(link_hub_streznik, "id_za_oglas", lambda: "n")
    o = safeer_link.SafeerLink.__new__(safeer_link.SafeerLink)
    niti = [threading.Thread(target=o._gostitelj) for _ in range(4)]
    [n.start() for n in niti]
    [n.join() for n in niti]
    assert len(ustvarjeni) == 1


def test_ustavljen_gostitelj_ne_ostane():
    """Odjava med zagonom: ustavljen gostitelj nima vec nadzora, zato ga naslednja prijava ne sme ponovno uporabiti."""
    from unittest import mock
    m = mock.MagicMock(_odjav=0)
    g = m._hub_gostitelj = m._gostitelj.return_value

    def preveri():
        m._odjav += 1
        return True
    g.preveri.side_effect = preveri
    g.streznik.vrata, g.streznik.odtis = 1, "ab" * 32
    assert not safeer_link.SafeerLink._prevzemi_gostovanje(m)
    g.koncaj.assert_called_once()
    assert m._hub_gostitelj is None


def test_napaka_po_prejetem_krogu_pusti_sled(monkeypatch, capsys):
    import json
    from core import link_hub, link_krog

    class Lazni:
        def __init__(self, sporocila):
            self.sporocila = list(sporocila)

        def prejmi(self):
            return self.sporocila.pop(0) if self.sporocila else None

        def zapri(self):
            pass

    def pade():
        raise RuntimeError("zagon Huba")
    monkeypatch.setattr(link_krog, "sprejmi", lambda *a: None)
    p = link_hub.Povezava("wss://x:1/cast/ws", "z", "id", "ime", odtis="ab")
    p.ob_krogu = pade
    p.tece = True
    p.odjemalec = Lazni([json.dumps({"type": "trust.update", "payload": {}})])
    p._poslusaj()
    assert "RuntimeError: zagon Huba" in capsys.readouterr().out
