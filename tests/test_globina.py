"""Premik v globino ozadja junaka (core/globina.py, os.js globinaJunaka, os.css globina-premik)."""

import re
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")

from core import globina, os_katalog  # noqa: E402

KOREN = Path(__file__).resolve().parent.parent


def _slika(pot, s=320, v=180):
    a = np.zeros((v, s, 3), dtype=np.uint8)
    a[:, :, 0] = np.linspace(0, 255, s, dtype=np.uint8)[None, :]
    a[v // 3: 2 * v // 3, s // 3: 2 * s // 3] = (250, 250, 40)     # »predmet« spredaj
    Image.fromarray(a).save(pot, "JPEG")
    return pot


def _oceni(slika):
    """Lazni model: sredina slike je blizu (1), rob dalec (0)."""
    g = np.zeros((slika.height, slika.width), dtype=np.float32)
    g[slika.height // 3: 2 * slika.height // 3, slika.width // 3: 2 * slika.width // 3] = 1.0
    return g


def test_tri_plasti_iste_velikosti_sprednja_samo_pri_predmetu(tmp_path):
    poti = globina.plasti(str(_slika(tmp_path / "a.jpg")), oceni=_oceni, mapa=tmp_path / "izhod")
    assert poti and len(poti) == 3
    slike = [Image.open(p) for p in poti]
    assert {s.size for s in slike} == {(320, 180)}
    alfa = np.asarray(slike[2].convert("RGBA"))[..., 3]
    assert alfa[90, 160] > 240 and alfa[5, 5] < 10
    # Ozadje: na mestu predmeta je barva okolice, ne rumen predmet (brez dvojnika ob premiku).
    ozadje = np.asarray(slike[0].convert("RGB")).astype(int)
    assert ozadje[90, 160, 1] < 100          # predmet ima zeleno 250, okolica 0


def test_drugic_iz_predpomnilnika_brez_modela(tmp_path):
    pot = str(_slika(tmp_path / "a.jpg"))
    prvic = globina.plasti(pot, oceni=_oceni, mapa=tmp_path / "izhod")

    def ne_klici(_slika):
        raise AssertionError("model ne sme teci znova")
    assert prvic and globina.plasti(pot, oceni=ne_klici, mapa=tmp_path / "izhod") == prvic


def test_brez_modela_ni_ucinka(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "podatki"))
    monkeypatch.setattr(globina, "_ocenjevalnik", None)
    assert globina.ocenjevalnik() is None
    assert globina.plasti(str(_slika(tmp_path / "a.jpg")), mapa=tmp_path / "izhod") is None


class _LazniOrt:
    """Namesto onnxruntime: preizkus preverja samo, ali se model sploh nalozi (SHA-256), ne same mreze."""
    nalozeni = []

    class SessionOptions:
        intra_op_num_threads = 0

    class InferenceSession:
        def __init__(self, pot, *_a, **_k):
            _LazniOrt.nalozeni.append(pot)

        def get_inputs(self):
            return [type("Vhod", (), {"name": "pixel_values"})()]


@pytest.mark.parametrize("pravi", [True, False])
def test_model_se_nalozi_samo_s_pravim_sha256(tmp_path, monkeypatch, pravi):
    import hashlib
    import sys
    monkeypatch.setitem(sys.modules, "onnxruntime", _LazniOrt)
    _LazniOrt.nalozeni = []
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(globina, "_ocenjevalnik", None)
    model = globina.pot_modela()
    model.parent.mkdir(parents=True)
    model.write_bytes(b"ni model")
    monkeypatch.setattr(globina, "SHA256_MODELA", hashlib.sha256(b"ni model" if pravi else b"drug").hexdigest())
    assert (globina.ocenjevalnik() is not None) is pravi
    assert bool(_LazniOrt.nalozeni) is pravi


def test_model_prenesen_pozneje_se_upostevan_brez_ponovnega_zagona(tmp_path, monkeypatch):
    import hashlib
    import sys
    monkeypatch.setitem(sys.modules, "onnxruntime", _LazniOrt)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(globina, "_ocenjevalnik", None)
    assert globina.ocenjevalnik() is None
    model = globina.pot_modela()
    model.parent.mkdir(parents=True)
    model.write_bytes(b"model")
    monkeypatch.setattr(globina, "SHA256_MODELA", hashlib.sha256(b"model").hexdigest())
    assert globina.ocenjevalnik() is not None


def test_predpomnilnik_plasti_je_omejen(tmp_path, monkeypatch):
    import os
    import time
    monkeypatch.setattr(globina, "NAJVEC_SLIK", 2)
    koren = tmp_path / "izhod"
    mape = []
    for i in range(3):
        pot = _slika(tmp_path / ("%d.jpg" % i), s=320 + i * 16)
        mape.append(Path(globina.plasti(str(pot), oceni=_oceni, mapa=koren)[0]).parent)
        t = time.time() - 100 + i
        os.utime(mape[-1], (t, t))
    globina._poscisti(koren)
    assert sorted(p.name for p in koren.iterdir()) == sorted(m.name for m in mape[1:])


def test_visoka_slika_pomanjsana_po_daljsi_stranici(tmp_path):
    poti = globina.plasti(str(_slika(tmp_path / "visoka.jpg", s=200, v=3000)), oceni=_oceni, mapa=tmp_path / "izhod")
    assert poti and max(Image.open(poti[0]).size) == globina.NAJVEC_STRANICA


def test_zameglitev_ohrani_obliko_in_vrednost():
    a = np.zeros((40, 30, 3))
    a[20, 15] = 9.0
    b = globina._zameglji(a, 3, np)
    assert b.shape == a.shape
    assert abs(b.sum() - a.sum()) < 1e-6 and b.max() < 9.0


@pytest.mark.parametrize("vsebina", [b"\xff\xd8\xff pokvarjeno", b"%!PS-Adobe-3.0 EPSF"])
def test_pokvarjena_ali_tuja_slika_brez_napake(tmp_path, vsebina):
    pot = tmp_path / "slab.jpg"
    pot.write_bytes(vsebina)
    assert globina.plasti(str(pot), oceni=_oceni, mapa=tmp_path / "izhod") is None


def test_prevelika_slika_se_ne_dekodira(tmp_path, monkeypatch):
    monkeypatch.setattr(globina, "NAJVEC_PIK", 1000)
    klici = []
    assert globina.plasti(str(_slika(tmp_path / "a.jpg")), oceni=klici.append, mapa=tmp_path / "izhod") is None
    assert klici == []


def test_ravna_globina_ni_ucinka(tmp_path):
    def ravna(s):
        return np.ones((s.height, s.width), dtype=np.float32)
    assert globina.plasti(str(_slika(tmp_path / "a.jpg")), oceni=ravna, mapa=tmp_path / "izhod") is None


def test_most_ima_klic_globine():
    assert os_katalog.Katalog.METODE["mediaGlobina"] == "_globina"
    assert callable(getattr(os_katalog.Katalog, "_globina"))


def test_gibanje_samo_brez_zmanjsanega_gibanja_in_ustavljeno_v_skritem_oknu():
    css = (KOREN / "assets" / "os" / "os.css").read_text(encoding="utf-8")
    blok = re.search(r"@media \(prefers-reduced-motion: no-preference\) \{\s*\.media-junak-ozadje\.globina.*?\n\}\n", css,
                     re.DOTALL)
    assert blok and "animation: globina-premik" in blok.group(0)
    assert "animation-play-state: paused" in blok.group(0)
    assert "animation: globina-premik" not in css.replace(blok.group(0), "")
    js = (KOREN / "assets" / "os" / "os.js").read_text(encoding="utf-8")
    assert 'classList.toggle("okno-skrito"' in js and 'klic("mediaGlobina"' in js


class _Odziv:
    """Namesto odpri_varno: kontekstni upravitelj z read() kot urlopen."""
    klici = []

    def __init__(self, vsebina):
        self._b = __import__("io").BytesIO(vsebina)

    def __call__(self, url, **k):
        _Odziv.klici.append((url, k))
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def read(self, n):
        return self._b.read(n)


@pytest.fixture
def prenos(tmp_path, monkeypatch):
    """Model iz »izdaje«: 1000 bajtov s pripetim SHA-256; vsak preizkus brez starega neuspeha."""
    import hashlib
    vsebina = b"m" * 1000
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "podatki"))
    monkeypatch.setattr(globina, "SHA256_MODELA", hashlib.sha256(vsebina).hexdigest())
    monkeypatch.setattr(globina, "VELIKOST_MODELA", len(vsebina))
    monkeypatch.setattr(globina, "_zadnji_neuspeh", [0.0])
    _Odziv.klici = []
    return vsebina


def test_prenos_modela_s_pravim_sha_in_samo_z_githuba(prenos, monkeypatch):
    monkeypatch.setattr(globina, "odpri_varno", _Odziv(prenos))
    assert globina.prenesi_model() is True
    assert globina.pot_modela().read_bytes() == prenos
    url, k = _Odziv.klici[0]
    assert url.startswith("https://github.com/safeerOS/") and k["gostitelji"] == (".github.com", ".githubusercontent.com")


@pytest.mark.parametrize("vsebina", [b"x" * 1000, b"m" * 999, b"m" * 5000])
def test_tuj_ali_okrnjen_model_se_zavrze(prenos, monkeypatch, vsebina):
    monkeypatch.setattr(globina, "odpri_varno", _Odziv(vsebina))
    assert globina.prenesi_model() is False
    assert not globina.pot_modela().exists() and not list(globina.pot_modela().parent.glob("*.part"))


def test_po_neuspehu_ni_novega_prenosa_ob_vsakem_junaku(prenos, monkeypatch):
    monkeypatch.setattr(globina, "odpri_varno", _Odziv(b"tuje"))
    assert globina.prenesi_model() is False
    monkeypatch.setattr(globina, "odpri_varno", _Odziv(prenos))
    assert globina.prenesi_model() is False and len(_Odziv.klici) == 1
    monkeypatch.setattr(globina, "_zadnji_neuspeh", [globina.time.monotonic() - globina.PONOVI_PRENOS_S - 1])
    assert globina.prenesi_model() is True


def test_paketa_prineseta_onnxruntime_iz_istih_koles():
    import sys
    sys.path.insert(0, str(KOREN / "packaging"))
    import pyside6_vendor
    tag = "cp%d%d" % sys.version_info[:2]
    if tag not in ("cp312", "cp313"):
        pytest.skip("kolesa so pripeta za Python 3.12 in 3.13")
    ort = pyside6_vendor.kolesa("python3-onnxruntime")
    assert ort and all(f"-{tag}-{tag}-" in u and u.startswith("https://files.pythonhosted.org/") for u, _ in ort)
    assert pyside6_vendor.kolesa("python3-numpy")                       # Flatpak: runtime NumPy nima
    deb = (KOREN / "build_os_deb.sh").read_text(encoding="utf-8")
    assert "pyside6_vendor.py\" --modul python3-onnxruntime" in deb and "python3-numpy" in deb


def test_prevelik_prenos_se_ustavi_pri_prvem_kosu(prenos, monkeypatch):
    odziv = _Odziv(b"m" * (5 << 20))                                     # tuj streznik posilja brez konca
    monkeypatch.setattr(globina, "odpri_varno", odziv)
    assert globina.prenesi_model() is False
    assert odziv._b.tell() <= 1 << 20 and not globina.pot_modela().exists()


def test_brez_izvajalnika_ni_prenosa(prenos, monkeypatch):
    import importlib.util
    monkeypatch.setattr(importlib.util, "find_spec", lambda ime, *a: None if ime == "onnxruntime" else object())
    monkeypatch.setattr(globina, "prenesi_model", lambda: (_ for _ in ()).throw(AssertionError("ne prenasaj")))
    monkeypatch.setattr(globina.threading, "Thread", lambda **k: (_ for _ in ()).throw(AssertionError("brez niti")))
    globina.zacni_prenos()


def test_pokvarjen_model_se_umakne_in_prenese_znova(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "podatki"))
    monkeypatch.setattr(globina, "_ocenjevalnik", None)
    pot = globina.pot_modela()
    pot.parent.mkdir(parents=True)
    pot.write_bytes(b"pokvarjen")
    assert globina.ocenjevalnik() is None
    assert not pot.exists() and pot.with_suffix(".napacen").read_bytes() == b"pokvarjen"
    assert globina._ocenjevalnik is None                     # brez pomnjenja: nov prenos se uporabi brez ponovnega zagona


@pytest.mark.parametrize("velikost,pricakovano", [((1280, 720), (518, 294)), ((720, 1280), (294, 518)),
                                                 ((300, 300), (518, 518)), ((5000, 10), (518, 14))])
def test_razmerje_stranic_ostane_in_deljivo_s_14(velikost, pricakovano):
    assert globina.vhodna_velikost(*velikost) == pricakovano


def test_plasti_imajo_zacasno_datoteko_procesa_in_varen_naslov():
    vir = (KOREN / "core" / "globina.py").read_text(encoding="utf-8")
    assert 'pot_plasti.with_suffix(".%d.part" % os.getpid())' in vir
    js = (KOREN / "assets" / "os" / "os.js").read_text(encoding="utf-8")
    assert "img.src = datotekaUrl(pot);" in js and 'img.src = "file://" + encodeURI(pot);' not in js
    assert "s.onerror = null; s.remove();" in js        # zamenjava ozadja s plastmi ne sprozi onerror izvirne slike


def test_deb_zahteva_numpy():
    """GDebi Recommends ne namesti; brez NumPy premika v globino ni (Grok 19. 12. 2026), zato je v Depends."""
    deb = (KOREN / "build_os_deb.sh").read_text(encoding="utf-8")
    depends = next(v for v in deb.splitlines() if v.startswith("Depends:"))
    recommends = next(v for v in deb.splitlines() if v.startswith("Recommends:"))
    assert "python3-numpy" in depends and "python3-numpy" not in recommends


def test_neuspel_zapis_plasti_ne_pusti_zacasne_datoteke(tmp_path, monkeypatch):
    from PIL import Image
    vir = str(_slika(tmp_path / "a.jpg"))
    shrani = Image.Image.save

    def poln_disk(self, pot, *a, **k):
        shrani(self, pot, *a, **k)
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Image.Image, "save", poln_disk)
    assert globina.plasti(vir, oceni=_oceni, mapa=tmp_path / "izhod") is None
    assert not list((tmp_path / "izhod").rglob("*.part"))
