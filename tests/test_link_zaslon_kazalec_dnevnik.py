"""Diagnostika poti kazalca kot podatka (TV 30. 11. 2026 ni prejel nobenega sporocila): zagon niti in stevilo."""
import threading

from core import link_kazalec
from core import link_zaslon as lz


class _Kazalec:
    def __init__(self, display):
        self.zaprt = False

    def stanje(self):
        return {"x": 1, "y": 2}

    def zapri(self):
        self.zaprt = True


class _Sprememba:
    def naslednje(self, *a):
        return {"kazalec": [1, 2]}


def test_nit_kazalca_izpise_zagon_in_stevilo(monkeypatch, capsys):
    ustvarjeni = []
    monkeypatch.setattr(link_kazalec, "KazalecX11", lambda d: ustvarjeni.append(_Kazalec(d)) or ustvarjeni[-1])
    monkeypatch.setattr(link_kazalec, "Sprememba", _Sprememba)
    monkeypatch.setattr(link_kazalec, "RAZMIK_S", 0.0)
    z = lz.Zaslon()
    odjemalec = object()
    z._odjemalec = odjemalec
    z._kazalec_x11 = (":0", (0, 0))
    z._slika = {"width": 1920, "height": 1080, "fps": 60}
    z._izvor = (1920, 1080)
    konec = threading.Event()
    poslano = []

    def obvesti(o, sporocilo, prednost=False):
        poslano.append(sporocilo)
        if len(poslano) == 3:
            konec.set()
        return True
    monkeypatch.setattr(z, "_obvesti", obvesti)
    z._posiljaj_kazalec(odjemalec, konec)
    izpis = capsys.readouterr().out
    assert "[zaslon] kazalec: nit tece (display :0, odmik (0, 0))" in izpis
    assert "[zaslon] kazalec: konec, poslanih sporocil 3" in izpis
    assert ustvarjeni and ustvarjeni[0].zaprt
