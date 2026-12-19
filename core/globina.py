"""Premik v globino (2,5D) za ozadje junaka v Medijskem centru.

Ideja iz AnyView (Toyota Research Institute, ECCV 2026: drug pogled istega prizora); njune kode in utezi ne
uporabljamo (CC BY-NC). Lastna izvedba za nase naprave: iz ene slike ocenimo globino (Depth Anything V2 Small,
Apache-2.0, ONNX prek onnxruntime na procesorju; OpenCV 4.6 iz Mintovih paketov
modela ne nalozi - preizkuseno 18. 12. 2026), sliko razdelimo na plasti po globini in stran jih premika z
razlicno hitrostjo (CSS, brez WebGL - ta je v pogledih Safeer OS izklopljen). Brez modela, onnxruntime ali NumPy
ucinka ni: ozadje ostane mirno, nic ne pade (lastnik 18. 12. 2026).
"""

from __future__ import annotations

import hashlib
import os
import sys
import threading
import time
from pathlib import Path
from typing import Callable, List, Optional

from . import plakati_predpomnilnik
from .varen_naslov import odpri_varno

#: Model: onnx-community/depth-anything-v2-small, onnx/model.onnx (Apache-2.0), 99 060 839 B.
IME_MODELA = "depth-anything-v2-small.onnx"
SHA256_MODELA = "afb6a5c28f3b6bf1618c6e43f02073ef9dfdc70e937502d51603e57b0a1df10c"
#: Model prenesemo z nase izdaje (ne s Hugging Face): racunalnik uporabnika ne govori s tretjimi; SHA-256 in velikost
#: sta pripeta, gostitelji (tudi pri preusmeritvi na prenos priloge) samo GitHub.
NASLOV_MODELA = "https://github.com/safeerOS/Safeer-linux/releases/download/modeli-globina-1/" + IME_MODELA
VELIKOST_MODELA = 99_060_839
_GOSTITELJI = (".github.com", ".githubusercontent.com")
#: Po neuspelem prenosu (brez povezave, priloge se ni) ne poskusamo ob vsakem junaku znova.
PONOVI_PRENOS_S = 3600.0
_prenos = threading.Lock()
_zadnji_neuspeh = [0.0]
#: onnxruntime, ki ga prinese paket .deb (build_os_deb.sh -> packaging/pyside6_vendor.py --modul python3-onnxruntime).
VENDOR = Path(__file__).resolve().parents[1] / "vendor"
#: Vhod modela (veckratnik 14, kot pri ucenju).
VHOD = 518
#: Najvecja daljsa stranica plasti: ozadje junaka je sirine okna, vec pik bi le povecalo datoteke in pomnilnik
#: (po stranici, ne po sirini: zelo visoka slika bi sicer v racunanju zasedla vec GB).
NAJVEC_STRANICA = 1280
#: Slike iz kataloga so z interneta: pred dekodiranjem omejimo pike (24 MP je ~100 MB RGBA).
NAJVEC_PIK = 24_000_000
FORMATI = ("JPEG", "PNG", "WEBP")
#: Meje plasti na normirani globini (1 = najblizje). Tri plasti: ozadje, srednja, sprednja.
MEJE = (0.45, 0.72)
#: Sirina mehkega prehoda maske (na lestvici globine); ostra meja bi se med premikom videla kot rob.
MEHKO = 0.08
#: Ena ocena naenkrat: model zasede vec jeder in ~400 MB pomnilnika.
_ENA = threading.BoundedSemaphore(1)
#: Ob listanju junakov ena ocena tece, ostale ne cakajo dolgo (nit mostu): brez ucinka za ta prikaz.
CAKAJ_S = 3.0
#: Predpomnilnik plasti: najvec toliko slik (po 3 datoteke), starejse gredo ven.
NAJVEC_SLIK = 200
#: Razlicica plasti v kljucu: sprememba MEJE, MEHKO ali kakovosti ne vrne starih plasti.
RAZLICICA = "1"
_ocenjevalnik: Optional[list] = None
_zaklep = threading.Lock()

Ocena = Callable[["object"], "object"]


def pot_modela() -> Path:
    osnova = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return Path(osnova) / "safeer-os" / "modeli" / IME_MODELA


def _sha256(pot: Path) -> str:
    h = hashlib.sha256()
    with open(pot, "rb") as f:
        for kos in iter(lambda: f.read(1 << 20), b""):
            h.update(kos)
    return h.hexdigest()


def ocenjevalnik() -> Optional[Ocena]:
    """Funkcija slika (PIL RGB) -> globina (NumPy, velikost slike, vecje = blize) ali None, ce je ni.

    Model se nalozi samo, ce ima datoteka pravi SHA-256 (pokvarjen ali podtaknjen model = brez ucinka)."""
    global _ocenjevalnik
    with _zaklep:
        if _ocenjevalnik is not None:
            return _ocenjevalnik[0]
        pot = pot_modela()
        if not pot.is_file():
            return None             # model se lahko prenese pozneje: brez pomnjenja, preverimo ob naslednji sliki
        izid = None
        try:
            if _sha256(pot) != SHA256_MODELA:
                # Pokvarjen ali tuj model: umakni ga (ne brisi), da ga zacni_prenos prenese znova; brez pomnjenja.
                os.replace(pot, pot.with_suffix(".napacen"))
                return None
            _dodaj_vendor()
            import numpy as np
            import onnxruntime as ort
            from PIL import Image
            moznosti = ort.SessionOptions()
            moznosti.intra_op_num_threads = 2   # ne vseh jeder: Safeer OS mora med oceno ostati odziven
            seja = ort.InferenceSession(str(pot), moznosti, providers=["CPUExecutionProvider"])
            vhod = seja.get_inputs()[0].name

            def oceni(slika):
                rgb = np.asarray(slika.convert("RGB").resize(vhodna_velikost(*slika.size)), dtype=np.float32) / 255.0
                rgb = (rgb - (0.485, 0.456, 0.406)) / (0.229, 0.224, 0.225)
                izhod = np.squeeze(seja.run(None, {vhod: rgb.transpose(2, 0, 1)[None].astype(np.float32)})[0])
                return np.asarray(Image.fromarray(izhod.astype(np.float32)).resize(slika.size, Image.BILINEAR))

            izid = oceni
        except Exception:  # noqa: BLE001 - brez onnxruntime ali z neberljivim modelom ucinka ni
            izid = None
        _ocenjevalnik = [izid]
        return izid


def vhodna_velikost(sirina: int, visina: int) -> tuple:
    """Razmerje stranic ostane (model je ucen tako), daljsa stranica VHOD, obe deljivi s 14 (velikost krpe ViT)."""
    k = VHOD / max(sirina, visina)
    return tuple(max(14, round(x * k / 14) * 14) for x in (sirina, visina))


def prenesi_model() -> bool:
    """Prenese model z NASLOV_MODELA v pot_modela(); True, ce je model na mestu. Ena nit naenkrat."""
    if not _prenos.acquire(blocking=False):
        return False
    pot = pot_modela()
    zacasna = pot.with_suffix(".%d.part" % os.getpid())   # dva procesa Safeer OS ne piseta v isto datoteko
    try:
        if pot.is_file():
            return True
        if time.monotonic() - _zadnji_neuspeh[0] < PONOVI_PRENOS_S and _zadnji_neuspeh[0]:
            return False
        pot.parent.mkdir(parents=True, exist_ok=True)
        h, prejeto = hashlib.sha256(), 0
        with odpri_varno(NASLOV_MODELA, glave={"User-Agent": "SafeerOS"}, timeout=60, gostitelji=_GOSTITELJI) as odziv, \
                open(zacasna, "wb") as f:
            for kos in iter(lambda: odziv.read(1 << 20), b""):
                prejeto += len(kos)
                if prejeto > VELIKOST_MODELA:
                    raise ValueError("model je vecji od pricakovanega")
                h.update(kos)
                f.write(kos)
        if prejeto != VELIKOST_MODELA or h.hexdigest() != SHA256_MODELA:
            raise ValueError("model ni pravi")
        os.replace(zacasna, pot)
        return True
    except Exception:  # noqa: BLE001 - brez povezave ali s tujo datoteko: brez ucinka, poskus cez uro
        _zadnji_neuspeh[0] = time.monotonic()
        zacasna.unlink(missing_ok=True)
        return False
    finally:
        _prenos.release()


def _dodaj_vendor() -> None:
    """Mapa vendor paketa .deb (onnxruntime); os_lupina jo doda ze sama, ce tece lupina QML."""
    if VENDOR.is_dir() and str(VENDOR) not in sys.path:
        sys.path.append(str(VENDOR))


def zacni_prenos() -> None:
    """Prenos modela v ozadju, ce ga se ni (klic mostu ne caka na 99 MB)."""
    _dodaj_vendor()
    from importlib.util import find_spec
    if find_spec("numpy") is None or find_spec("onnxruntime") is None:
        return      # brez izvajalnika (AppImage, deb brez python3-numpy) 99 MB nima smisla prenasati
    if not pot_modela().is_file() and not _prenos.locked():
        threading.Thread(target=prenesi_model, name="safeer-globina-model", daemon=True).start()


def _normiraj(globina, np):
    nizko, visoko = np.percentile(globina, (2, 98))
    if not np.isfinite(nizko) or not np.isfinite(visoko) or visoko - nizko < 1e-6:
        return None
    return np.clip((globina - nizko) / (visoko - nizko), 0.0, 1.0)


def _zameglji(a, r: int, np):
    """Skatlasta zameglitev (trikrat = skoraj Gauss) brez OpenCV: kumulativne vsote po obeh oseh slike."""
    for _ in range(3):
        for os_ in (0, 1):
            sirine = [(r + 1, r) if o == os_ else (0, 0) for o in range(a.ndim)]
            p = np.cumsum(np.pad(a, sirine, mode="edge"), axis=os_, dtype=np.float64)
            n = p.shape[os_]
            a = (np.take(p, range(2 * r + 1, n), axis=os_) - np.take(p, range(0, n - 2 * r - 1), axis=os_)) / (2 * r + 1)
    return a


def _poscisti(koren: Path) -> None:
    """Obdrzi NAJVEC_SLIK najnovejsih map plasti (core/plakati_predpomnilnik cisti samo svoje datoteke)."""
    import shutil
    try:
        mape = sorted((p for p in koren.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)
    except OSError:
        return
    for p in mape[:max(0, len(mape) - NAJVEC_SLIK)]:
        shutil.rmtree(p, ignore_errors=True)


def plasti(pot: str, oceni: Optional[Ocena] = None, mapa: Optional[Path] = None) -> Optional[List[str]]:
    """Poti do plasti (ozadje, srednja, sprednja) za sliko `pot` ali None, ce ucinka ni."""
    try:
        import numpy as np
        from PIL import Image
    except Exception:  # noqa: BLE001
        return None
    oceni = oceni or ocenjevalnik()
    if oceni is None:
        return None
    try:
        with open(pot, "rb") as f:
            kljuc = hashlib.sha256(RAZLICICA.encode() + f.read(plakati_predpomnilnik.NAJVEC_BAJTOV + 1)).hexdigest()[:32]
    except OSError:
        return None
    koren = mapa or plakati_predpomnilnik.mapa() / "globina"
    izhod = koren / kljuc
    imena = [izhod / ("%d.webp" % i) for i in range(len(MEJE) + 1)]
    if all(p.is_file() for p in imena):
        return [str(p) for p in imena]
    if not _ENA.acquire(timeout=CAKAJ_S):
        return None
    try:
        if all(p.is_file() for p in imena):     # medtem jo je ocenila druga nit
            return [str(p) for p in imena]
        Image.init()
        with Image.open(pot, formats=[f for f in FORMATI if f in Image.OPEN]) as im:
            if im.size[0] * im.size[1] > NAJVEC_PIK:
                return None
            slika = im.convert("RGB")
        if max(slika.size) > NAJVEC_STRANICA:
            slika.thumbnail((NAJVEC_STRANICA, NAJVEC_STRANICA), Image.LANCZOS)
        g = _normiraj(np.asarray(oceni(slika), dtype=np.float32), np)
        if g is None or g.shape != (slika.height, slika.width):
            return None
        rgb = np.asarray(slika, dtype=np.float32)
        r = max(2, slika.width // 160)
        # Ozadje brez sprednjih predmetov: njihove pike zapolnimo z barvo okolice (normirana konvolucija), da se ob
        # premiku sprednje plasti za njo ne vidi dvojnik istega predmeta.
        # Velik sprednji predmet (npr. tla ob spodnjem robu) majhen polmer ne zapolni: vecji polmeri pridejo na vrsto
        # samo tam, kjer manjsi ni nasel dovolj okolice; na koncu povprecna barva ozadja (sicer crna lisa).
        spredaj = np.clip((g - MEJE[0]) / MEHKO + 0.5, 0.0, 1.0)
        zadaj = 1.0 - spredaj
        zapolnjeno = np.broadcast_to((rgb * zadaj[..., None]).sum((0, 1)) / max(float(zadaj.sum()), 1e-3),
                                     rgb.shape).copy()
        for polmer in (r * 16, r * 4):
            utez = _zameglji(zadaj, min(polmer, min(g.shape) // 2), np)
            barva = _zameglji(rgb * zadaj[..., None], min(polmer, min(g.shape) // 2), np)
            dovolj = utez > 0.05
            zapolnjeno[dovolj] = barva[dovolj] / utez[dovolj][..., None]
        ozadje = rgb * zadaj[..., None] + zapolnjeno * spredaj[..., None]
        datoteke = [Image.fromarray(np.clip(ozadje, 0, 255).astype(np.uint8), "RGB")]
        for meja in MEJE:
            alfa = _zameglji(np.clip((g - meja) / MEHKO + 0.5, 0.0, 1.0), r, np)
            datoteke.append(Image.fromarray(np.dstack([rgb, alfa * 255.0]).clip(0, 255).astype(np.uint8), "RGBA"))
        izhod.mkdir(parents=True, exist_ok=True)
        for slika_plasti, pot_plasti in zip(datoteke, imena):
            zacasna = pot_plasti.with_suffix(".%d.part" % os.getpid())   # namizje in okno piseta v isto mapo
            try:
                slika_plasti.save(zacasna, "WEBP", quality=82)
                os.replace(zacasna, pot_plasti)
            except Exception:
                zacasna.unlink(missing_ok=True)     # poln disk ali prekinjen zapis: brez ostanka (Grok 19. 12. 2026)
                raise
        _poscisti(koren)
        return [str(p) for p in imena]
    except Exception:  # noqa: BLE001 - slika z interneta je lahko pokvarjena: brez ucinka, brez napake
        return None
    finally:
        _ENA.release()
