"""Odjemalec povezave Safeer OS -> Lina, pogodba v1 (ODLOCITVE 17. 12. 2026).

Vticnica $XDG_RUNTIME_DIR/lina/ukazi.sock (AF_UNIX, mapa 0700, vticnica 0600, oboje nase). Ena vrstica JSON na povezavo:
zahteva {"v":1,"vrsta":"ukaz","besedilo","vir","jezik","id"}, odgovor {"v":1,"id","ok","koda","besedilo",
"potrebna_potrditev"}. Potrditev nevarnih dejanj je samo v Lini; OS ob "caka_potrditev" pokaze le besedilo Line.
Brez Line (ni vticnice): na_voljo() je False in Safeer OS dela kot doslej (lastnik 17. 12. 2026: »ce uporabnik nima
namescene line se uporabi sedanja rešitev«). poslji() blokira do CAS_ODGOVORA: klicatelj jo poklice v svoji niti."""
import errno
import json
import os
import secrets
import socket
import stat
import struct
import threading
import time
import unicodedata

NAJVEC_ZNAKOV = 2000            # kodne tocke, kot streznik (vektor »1001 emoji je veljavno«)
NAJVEC_ZAHTEVA = 8192          # bajtov vrstice skupaj z ovojnico JSON (streznik: vec = prevelik)
NAJVEC_ODGOVOR = 64 * 1024
CAS_ODGOVORA = 130.0
KODE = frozenset({"ok", "caka_potrditev", "ni_line", "ni_dovoljeno", "zavrnjeno", "zasedeno", "neveljavno", "prevelik",
                  "cas", "napaka"})


def _izid(koda: str, besedilo: str = "", ok: bool = False, potrditev: bool = False) -> dict:
    return {"ok": ok, "koda": koda, "besedilo": besedilo, "potrebna_potrditev": potrditev}


def pot() -> str:
    koren = os.environ.get("XDG_RUNTIME_DIR") or ""
    return os.path.join(koren, "lina", "ukazi.sock") if os.path.isabs(koren) else ""


def _preveri() -> str:
    """"" = vticnica je nasa in varna; sicer koda (ni_line: je ni, napaka: obstaja, a ni varna)."""
    p = pot()
    if not p:
        return "ni_line"
    uid = os.getuid()
    try:
        m = os.lstat(os.path.dirname(p))
    except OSError:
        return "ni_line"
    if not stat.S_ISDIR(m.st_mode) or m.st_uid != uid or m.st_mode & 0o077:
        return "napaka"
    try:
        v = os.lstat(p)
    except OSError:
        return "ni_line"
    if not stat.S_ISSOCK(v.st_mode) or v.st_uid != uid:
        return "napaka"
    return ""


#: En ukaz naenkrat: dvojni klik ali druga lupina med cakanjem ne sme istega dejanja sproziti dvakrat.
_v_teku = threading.Lock()


def na_voljo() -> bool:
    """Lina posluša (vticnica je varna in sprejme povezavo; po sesutju Line datoteka vticnice ostane). Ne pove, ali bo
    Lina ukaz sprejela."""
    if _preveri():
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            s.connect(pot())
        return True
    except OSError:
        return False


def _neveljavno(besedilo: str) -> bool:
    return not besedilo or any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp", "Cs") for c in besedilo)


def _beri_vrstico(s: socket.socket, rok: float) -> bytes:
    podatki = b""
    while b"\n" not in podatki:
        ostane = rok - time.monotonic()
        if ostane <= 0:
            raise socket.timeout
        s.settimeout(ostane)
        kos = s.recv(4096)
        if not kos:
            break
        podatki += kos
        if len(podatki) > NAJVEC_ODGOVOR:
            return b""
    return podatki.split(b"\n", 1)[0] if b"\n" in podatki else b""


def _odgovor(vrstica: bytes, ident: str) -> dict:
    try:
        o = json.loads(vrstica.decode("utf-8"))
    except (ValueError, RecursionError):      # UnicodeDecodeError je ValueError; globoko gnezden JSON
        return _izid("napaka")
    if not (isinstance(o, dict) and o.get("v") == 1 and o.get("id") == ident and isinstance(o.get("ok"), bool)
            and isinstance(o.get("koda"), str) and o["koda"] in KODE and isinstance(o.get("besedilo", ""), str) and len(o.get("besedilo", "")) <= 4000
            and isinstance(o.get("potrebna_potrditev", False), bool)):
        return _izid("napaka")
    return _izid(o["koda"], o.get("besedilo", ""), o["ok"], o.get("potrebna_potrditev", False))


def poslji(besedilo: str, vir: str, jezik: str) -> dict:
    """Ukaz Lini; vrne {"ok", "koda", "besedilo", "potrebna_potrditev"}. Predolgo se zavrne, nikoli odreze: nad 2000
    znakov neveljavno, vrstica nad 8192 bajti prevelik (enako kot streznik Line, skupni vektorji pogodbe v1)."""
    besedilo = (besedilo or "").strip()
    if vir not in ("glas", "tipkovnica") or _neveljavno(besedilo) or len(besedilo) > NAJVEC_ZNAKOV:
        return _izid("neveljavno")
    napaka = _preveri()
    if napaka:
        return _izid(napaka)
    ident = secrets.token_urlsafe(12)
    zahteva = {"v": 1, "vrsta": "ukaz", "besedilo": besedilo, "vir": vir,
               "jezik": "sl" if (jezik or "")[:2].lower() == "sl" else "en", "id": ident}
    vrstica = json.dumps(zahteva, ensure_ascii=False).encode("utf-8") + b"\n"
    if len(vrstica) > NAJVEC_ZAHTEVA:
        return _izid("prevelik")
    if not _v_teku.acquire(blocking=False):
        return _izid("zasedeno")
    try:
        return _izmenjaj(vrstica, ident)
    finally:
        _v_teku.release()


def _izmenjaj(vrstica: bytes, ident: str) -> dict:
    rok = time.monotonic() + CAS_ODGOVORA
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(10)
            s.connect(pot())
            _pid, uid, _gid = struct.unpack("3i", s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED,
                                                                struct.calcsize("3i")))
            if uid != os.getuid():
                return _izid("napaka")
            s.sendall(vrstica)
            return _odgovor(_beri_vrstico(s, rok), ident)
    except socket.timeout:
        return _izid("cas")
    except OSError as e:
        return _izid("ni_line" if e.errno in (errno.ENOENT, errno.ECONNREFUSED) else "napaka")
