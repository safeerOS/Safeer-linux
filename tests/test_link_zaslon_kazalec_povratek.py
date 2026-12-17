"""Povratek na kazalec v sliki, ko kazalec kot podatek ne dela (lastnik 17. 12. 2026: trajni kazalec na TV).

Gledalec s caps "kazalec" dobi zajem brez kazalca (-draw_mouse 0). Ce nit kazalca ne poslje prvega sporocila v
PRVI_KAZALEC_S ali pade (ni knjiznic X11/XFixes, ni zaslona, XFixes vedno NULL, pisanje obtici), se zajem znova
zazene s kazalcem v sliki in gledalec dobi {"kazalec_v_sliki": true}; nit potem ne poslje nobenega kazalca vec.
"""
import threading
import time

from core import link_kazalec
from core import link_zaslon as lz


class _Kazalec:
    def __init__(self, display, stanje=None):
        self._stanje = stanje if stanje is not None else {"x": 1, "y": 2}
        self.zaprt = False

    def stanje(self):
        return self._stanje() if callable(self._stanje) else self._stanje

    def zapri(self):
        self.zaprt = True


class _Sprememba:
    def naslednje(self, *a):
        return {"kazalec": [1, 2], "oblika": "default", "viden": True}


def _zaslon(monkeypatch, kazalec, obvesti):
    monkeypatch.setattr(link_kazalec, "KazalecX11", kazalec)
    monkeypatch.setattr(link_kazalec, "Sprememba", _Sprememba)
    monkeypatch.setattr(link_kazalec, "RAZMIK_S", 0.001)
    monkeypatch.setattr(lz, "PRVI_KAZALEC_S", 0.2)
    monkeypatch.setattr(lz, "POVRATEK_PREMOR_S", 0.01)
    z = lz.Zaslon()
    odjemalec = object()
    z._odjemalec = odjemalec
    z._kazalec_x11 = (":0", (0, 0))
    z._slika = {"width": 1920, "height": 1080, "fps": 60}
    z._izvor = (1920, 1080)
    monkeypatch.setattr(z, "_obvesti", obvesti)
    return z, odjemalec


def _pozeni(z, odjemalec, povratek, konec):
    nit = threading.Thread(target=z._posiljaj_kazalec, args=(odjemalec, konec), kwargs={"povratek": povratek},
                           daemon=True)
    nit.start()
    return nit


def _pocakaj(pogoj, rok=3.0):
    konec = time.monotonic() + rok
    while time.monotonic() < konec:
        if pogoj():
            return True
        time.sleep(0.01)
    return pogoj()


class _Povratek:
    def __init__(self, izid=True):
        self.izid = izid
        self.klicev = 0

    def __call__(self):
        self.klicev += 1
        return self.izid


def _obvestila():
    poslano = []

    def obvesti(o, sporocilo, prednost=False):
        poslano.append(sporocilo)
        return True
    return poslano, obvesti


def test_ukaz_s_kazalcem_zamenja_draw_mouse():
    ukaz = ["ffmpeg", "-f", "x11grab", "-draw_mouse", "0", "-i", ":0"]
    assert lz.ukaz_s_kazalcem(ukaz) == ["ffmpeg", "-f", "x11grab", "-draw_mouse", "1", "-i", ":0"]
    assert ukaz[4] == "0"                       # izvirnik ostane
    assert lz.ukaz_s_kazalcem(["ffmpeg", "-f", "kmsgrab"]) is None


def test_ukaz_s_kazalcem_za_oba_graditelja():
    navaden = lz.ukaz_ffmpeg(":0", 1920, 1080, 1920, 1080, 60, "8M", None, "ffmpeg", 20, kazalec_v_sliki=False)
    from core import link_zaslon_profil
    brezizgubni = link_zaslon_profil.ukaz_brezizgubno("ffmpeg", ":0", 1920, 1080, 60, (0, 0), False)
    for ukaz in (navaden, brezizgubni):
        nov = lz.ukaz_s_kazalcem(ukaz)
        i = nov.index("-draw_mouse")
        assert nov[i + 1] == "1"


def test_povrni_kazalec_v_sliko_zamenja_ukaz_in_proces():
    celica = [["ffmpeg", "-draw_mouse", "0"]]
    zagnani = []

    class _Slika:
        def preklopi(self, zazeni, zavrzi=False):
            zagnani.append(list(celica[0]))
            return True
    assert lz.povrni_kazalec_v_sliko(celica, _Slika(), lambda: None)
    assert zagnani == [["ffmpeg", "-draw_mouse", "1"]]
    assert celica[0] == ["ffmpeg", "-draw_mouse", "1"]     # tudi poznejsi znova()/strazi_kms ostane s kazalcem


def test_povrni_kazalec_v_sliko_neuspeh_vrne_stari_ukaz():
    celica = [["ffmpeg", "-draw_mouse", "0"]]

    class _Slika:
        def preklopi(self, zazeni, zavrzi=False):
            return False
    assert not lz.povrni_kazalec_v_sliko(celica, _Slika(), lambda: None)
    assert celica[0] == ["ffmpeg", "-draw_mouse", "0"]


def test_konstruktor_oserror_sprozi_povratek(monkeypatch):
    poslano, obvesti = _obvestila()

    def kazalec(d):
        raise OSError("ni knjiznic X11/Xfixes")
    z, odjemalec = _zaslon(monkeypatch, kazalec, obvesti)
    povratek, konec = _Povratek(), threading.Event()
    _pozeni(z, odjemalec, povratek, konec).join(3)
    assert _pocakaj(lambda: {"kazalec_v_sliki": True} in poslano)
    assert povratek.klicev == 1
    konec.set()


def test_konstruktor_druga_izjema_sprozi_povratek(monkeypatch):
    poslano, obvesti = _obvestila()

    def kazalec(d):
        raise AttributeError("XFixesGetCursorImage")
    z, odjemalec = _zaslon(monkeypatch, kazalec, obvesti)
    povratek, konec = _Povratek(), threading.Event()
    _pozeni(z, odjemalec, povratek, konec).join(3)
    assert _pocakaj(lambda: {"kazalec_v_sliki": True} in poslano)
    assert povratek.klicev == 1
    konec.set()


def test_stanje_vedno_none_po_roku_povratek(monkeypatch):
    poslano, obvesti = _obvestila()
    z, odjemalec = _zaslon(monkeypatch, lambda d: _Kazalec(d, stanje=lambda: None), obvesti)
    povratek, konec = _Povratek(), threading.Event()
    nit = _pozeni(z, odjemalec, povratek, konec)
    assert _pocakaj(lambda: {"kazalec_v_sliki": True} in poslano)
    nit.join(3)                                  # nit po povratku konca sama
    assert not nit.is_alive()
    assert povratek.klicev == 1
    assert all("kazalec" not in s for s in poslano)
    konec.set()


def test_izjema_med_sejo_sprozi_povratek(monkeypatch):
    poslano, obvesti = _obvestila()
    klici = [0]

    def stanje():
        klici[0] += 1
        if klici[0] > 3:
            raise ValueError("ctypes")
        return {"x": klici[0], "y": 2}
    z, odjemalec = _zaslon(monkeypatch, lambda d: _Kazalec(d, stanje=stanje), obvesti)
    povratek, konec = _Povratek(), threading.Event()
    _pozeni(z, odjemalec, povratek, konec).join(3)
    assert _pocakaj(lambda: {"kazalec_v_sliki": True} in poslano)
    assert povratek.klicev == 1
    konec.set()


def test_obtic_prvega_posiljanja_sprozi_povratek(monkeypatch):
    sprosti, poslano = threading.Event(), []

    def obvesti(o, sporocilo, prednost=False):
        if "kazalec" in sporocilo:
            sprosti.wait(5)                      # pisanje kazalca obtici (zaklep pisanja, 30. 11.)
        poslano.append(sporocilo)
        return True
    z, odjemalec = _zaslon(monkeypatch, lambda d: _Kazalec(d), obvesti)
    povratek, konec = _Povratek(), threading.Event()
    nit = _pozeni(z, odjemalec, povratek, konec)
    assert _pocakaj(lambda: {"kazalec_v_sliki": True} in poslano)
    assert povratek.klicev == 1
    sprosti.set()
    nit.join(3)
    assert not nit.is_alive()
    # Po povratku nit ne poslje nobenega novega kazalca (najvec tistega, ki je ze obtical).
    za = poslano[poslano.index({"kazalec_v_sliki": True}) + 1:]
    assert len([s for s in za if "kazalec" in s]) <= 1
    konec.set()


def test_neuspel_povratek_brez_obvestila(monkeypatch):
    poslano, obvesti = _obvestila()

    def kazalec(d):
        raise OSError("ni zaslona")
    z, odjemalec = _zaslon(monkeypatch, kazalec, obvesti)
    povratek, konec = _Povratek(izid=False), threading.Event()
    _pozeni(z, odjemalec, povratek, konec).join(3)
    assert _pocakaj(lambda: povratek.klicev == lz.POVRATEK_POSKUSOV)
    time.sleep(0.3)
    assert povratek.klicev == lz.POVRATEK_POSKUSOV
    assert {"kazalec_v_sliki": True} not in poslano
    konec.set()


def test_povratek_ponovi_po_neuspelem_preklopu(monkeypatch):
    poslano, obvesti = _obvestila()

    def kazalec(d):
        raise OSError("ni zaslona")
    z, odjemalec = _zaslon(monkeypatch, kazalec, obvesti)
    izidi = [False, True]

    class _Dvakrat(_Povratek):
        def __call__(self):
            self.klicev += 1
            return izidi[min(self.klicev - 1, 1)]
    povratek, konec = _Dvakrat(), threading.Event()
    _pozeni(z, odjemalec, povratek, konec).join(3)
    assert _pocakaj(lambda: {"kazalec_v_sliki": True} in poslano)
    assert povratek.klicev == 2
    konec.set()


def test_zdrav_kazalec_brez_povratka(monkeypatch):
    poslano, obvesti = _obvestila()
    z, odjemalec = _zaslon(monkeypatch, lambda d: _Kazalec(d), obvesti)
    povratek, konec = _Povratek(), threading.Event()
    nit = _pozeni(z, odjemalec, povratek, konec)
    assert _pocakaj(lambda: len(poslano) >= 1)
    time.sleep(0.4)                              # dlje od PRVI_KAZALEC_S
    konec.set()
    nit.join(3)
    assert povratek.klicev == 0
    assert {"kazalec_v_sliki": True} not in poslano


def test_neuspelo_posiljanje_konca_sejo_brez_povratka(monkeypatch):
    poslano = []

    def obvesti(o, sporocilo, prednost=False):
        poslano.append(sporocilo)
        return False                             # gledalec je odsel
    z, odjemalec = _zaslon(monkeypatch, lambda d: _Kazalec(d), obvesti)
    povratek, konec = _Povratek(), threading.Event()
    _pozeni(z, odjemalec, povratek, konec).join(3)
    time.sleep(0.4)
    assert povratek.klicev == 0
    assert {"kazalec_v_sliki": True} not in poslano
    konec.set()


def test_konec_seje_pred_rokom_brez_povratka(monkeypatch):
    poslano, obvesti = _obvestila()
    z, odjemalec = _zaslon(monkeypatch, lambda d: _Kazalec(d, stanje=lambda: None), obvesti)
    povratek, konec = _Povratek(), threading.Event()
    nit = _pozeni(z, odjemalec, povratek, konec)
    konec.set()
    nit.join(3)
    time.sleep(0.4)
    assert povratek.klicev == 0


def test_zmoznost_screen_cursor_oglasena_in_v_registru():
    import os
    from core import link_zmoznosti
    koren = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(koren, "core", "safeer_link.py"), encoding="utf-8") as f:
        assert '+ (["screen.cursor"] if self.zaslon is not None else [])' in f.read()
    assert "screen.cursor" in link_zmoznosti.ZMOZNOSTI


def test_konec_seje_med_poskusi_ustavi_povratek(monkeypatch, capsys):
    poslano, obvesti = _obvestila()

    def kazalec(d):
        raise OSError("ni zaslona")
    z, odjemalec = _zaslon(monkeypatch, kazalec, obvesti)
    monkeypatch.setattr(lz, "POVRATEK_PREMOR_S", 0.3)
    konec = threading.Event()

    class _KoncaSejo(_Povratek):
        def __call__(self):
            self.klicev += 1
            konec.set()                          # seja se konca med prvim poskusom
            return False
    povratek = _KoncaSejo()
    _pozeni(z, odjemalec, povratek, konec).join(3)
    assert povratek.klicev == 1
    assert "ni uspel" not in capsys.readouterr().out


def test_cursor_v_na_voljo_samo_na_x11(monkeypatch):
    from unittest import mock
    z = lz.Zaslon()
    monkeypatch.setattr(z, "_zmore_portal", lambda: {})
    for wayland, pricakovano in ((False, True), (True, False)):
        with mock.patch("core.seja_prikaza.je_wayland", return_value=wayland):
            assert z.na_voljo()["cursor"] is pricakovano
