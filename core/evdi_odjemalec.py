"""Odjemalec evdi v Pythonu (ctypes proti libevdi 1.15.x): povezava navideznega monitorja z EDID in neprekinjeno crpanje slicic.

Brez tega X obstane (jedro: flip_done timed out): po vsaki prevzeti slicici takoj nova zahteva (_crpaj). Ob spremembi nacina
najprej evdi_unregister_buffer, sele nato novo pomnenje. Ustavitev: SIGTERM/SIGINT -> evdi_disconnect + evdi_close.
Zagon: python3 -m core.evdi_odjemalec <edid.bin> [sekunde, 0 = do signala]   (libevdi: LD_LIBRARY_PATH ali sistem).
"""
from __future__ import annotations

import ctypes
import ctypes.util
import os
import select
import signal
import sys
import time

AVAILABLE = 0


class Rect(ctypes.Structure):
    _fields_ = [("x1", ctypes.c_int), ("y1", ctypes.c_int), ("x2", ctypes.c_int), ("y2", ctypes.c_int)]


class Mode(ctypes.Structure):
    _fields_ = [("width", ctypes.c_int), ("height", ctypes.c_int), ("refresh_rate", ctypes.c_int),
                ("bits_per_pixel", ctypes.c_int), ("pixel_format", ctypes.c_uint)]


class Buffer(ctypes.Structure):
    _fields_ = [("id", ctypes.c_int), ("buffer", ctypes.c_void_p), ("width", ctypes.c_int), ("height", ctypes.c_int),
                ("stride", ctypes.c_int), ("rects", ctypes.POINTER(Rect)), ("rect_count", ctypes.c_int)]


_VP = ctypes.c_void_p
_H_DPMS = ctypes.CFUNCTYPE(None, ctypes.c_int, _VP)
_H_MODE = ctypes.CFUNCTYPE(None, Mode, _VP)
_H_UPDATE = ctypes.CFUNCTYPE(None, ctypes.c_int, _VP)


class Kontekst(ctypes.Structure):
    _fields_ = [("dpms", _H_DPMS), ("mode", _H_MODE), ("update", _H_UPDATE), ("crtc", _H_DPMS),
                ("cursor_set", _VP), ("cursor_move", _VP), ("ddcci", _VP), ("user_data", _VP)]


def nalozi_knjiznico():
    ime = ctypes.util.find_library("evdi") or "libevdi.so.1"
    L = ctypes.CDLL(ime)
    L.evdi_check_device.argtypes = [ctypes.c_int]
    L.evdi_open.argtypes = [ctypes.c_int]
    L.evdi_open.restype = _VP
    L.evdi_connect.argtypes = [_VP, ctypes.c_char_p, ctypes.c_uint, ctypes.c_uint32]
    L.evdi_disconnect.argtypes = [_VP]
    L.evdi_close.argtypes = [_VP]
    L.evdi_register_buffer.argtypes = [_VP, Buffer]
    L.evdi_unregister_buffer.argtypes = [_VP, ctypes.c_int]
    L.evdi_request_update.argtypes = [_VP, ctypes.c_int]
    L.evdi_request_update.restype = ctypes.c_bool
    L.evdi_grab_pixels.argtypes = [_VP, ctypes.POINTER(Rect), ctypes.POINTER(ctypes.c_int)]
    L.evdi_handle_events.argtypes = [_VP, ctypes.POINTER(Kontekst)]
    L.evdi_get_event_ready.argtypes = [_VP]
    L.evdi_get_event_ready.restype = ctypes.c_int
    return L


class Odjemalec:
    def __init__(self, edid: bytes, lib=None):
        if len(edid) < 128:
            raise ValueError("EDID mora imeti vsaj 128 bajtov")
        self.L = lib or nalozi_knjiznico()
        self.edid = edid[:128]
        self.card = None
        self.pomnilnik = None
        self.rects = (Rect * 16)()
        self.slicic = 0
        self._ustavi = False
        # reference na povratne klice morajo zivet, dokler tece evdi_handle_events
        self._mode = _H_MODE(self._nacin)
        self._update = _H_UPDATE(self._pripravljeno)
        self._nic = _H_DPMS(lambda a, b: None)

    def _crpaj(self):
        # vse pripravljene slicice; ko request_update vrne False, caka na dogodek update_ready
        while self.L.evdi_request_update(self.card, 0):
            self._prevzemi()

    def _prevzemi(self):
        n = ctypes.c_int(16)
        self.L.evdi_grab_pixels(self.card, self.rects, ctypes.byref(n))
        self.slicic += 1

    def _nacin(self, mode, _u):
        if self.pomnilnik is not None:
            self.L.evdi_unregister_buffer(self.card, 0)
        self.pomnilnik = ctypes.create_string_buffer(mode.width * mode.height * 4)
        buf = Buffer(0, ctypes.cast(self.pomnilnik, _VP), mode.width, mode.height, mode.width * 4,
                     ctypes.cast(self.rects, ctypes.POINTER(Rect)), 16)
        self.L.evdi_register_buffer(self.card, buf)
        self._crpaj()

    def _pripravljeno(self, _id, _u):
        self._prevzemi()
        self._crpaj()

    def zazeni(self, sekunde: int = 0) -> int:
        naprava = next((i for i in range(8) if self.L.evdi_check_device(i) == AVAILABLE), -1)
        if naprava < 0:
            return 2
        self.card = self.L.evdi_open(naprava)
        if not self.card:
            return 3
        self.L.evdi_connect(self.card, self.edid, 128, 1920 * 1080)
        ctx = Kontekst(self._nic, self._mode, self._update, self._nic, None, None, None, None)
        fd = self.L.evdi_get_event_ready(self.card)
        konec = time.monotonic() + sekunde if sekunde else None
        try:
            while not self._ustavi and (konec is None or time.monotonic() < konec):
                if select.select([fd], [], [], 0.2)[0]:
                    self.L.evdi_handle_events(self.card, ctypes.byref(ctx))
        finally:
            self.L.evdi_disconnect(self.card)
            self.L.evdi_close(self.card)
        return 0

    def ustavi(self, *_):
        self._ustavi = True


def edid_privzet() -> bytes:
    """Navaden EDID 1.3 za 1920x1080@60 (brez serijske stevilke in drugih podatkov o napravi)."""
    e = bytearray(128)
    e[0:8] = bytes([0x00, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00])
    e[8:10] = bytes([0x4C, 0x26])            # proizvajalec »SAF«
    e[10:12] = bytes([0x01, 0x00])           # koda izdelka
    e[16], e[17] = 1, 36                     # teden 1, leto 2026
    e[18], e[19] = 1, 3                      # EDID 1.3
    e[20], e[21], e[22], e[23], e[24] = 0x80, 53, 30, 0x78, 0x0A
    e[25:35] = bytes([0xEE, 0x91, 0xA3, 0x54, 0x4C, 0x99, 0x26, 0x0F, 0x50, 0x54])
    for i in range(8):
        e[38 + 2 * i], e[39 + 2 * i] = 0x01, 0x01
    e[54:72] = bytes([0x02, 0x3A, 0x80, 0x18, 0x71, 0x38, 0x2D, 0x40, 0x58, 0x2C, 0x45, 0x00, 0x13, 0x2B, 0x21,
                      0x00, 0x00, 0x1E])
    e[72:90] = bytes([0, 0, 0, 0xFC, 0]) + b"Safeer\n      "
    e[90:108] = bytes([0, 0, 0, 0xFD, 0, 0x32, 0x4B, 0x1E, 0x53, 0x10, 0, 0x0A, 0x20, 0x20, 0x20, 0x20, 0x20, 0x20])
    e[108:113] = bytes([0, 0, 0, 0x10, 0])
    e[127] = (-sum(e[:127])) & 0xFF
    return bytes(e)


def main(argv) -> int:
    if len(argv) < 2:
        print("uporaba: evdi_odjemalec <edid.bin | -> [sekunde]", file=sys.stderr)
        return 64
    if argv[1] == "-":
        edid = edid_privzet()
    else:
        with open(argv[1], "rb") as f:
            edid = f.read(128)
    o = Odjemalec(edid)
    signal.signal(signal.SIGTERM, o.ustavi)
    signal.signal(signal.SIGINT, o.ustavi)
    izid = o.zazeni(int(argv[2]) if len(argv) > 2 else 0)
    print("slicic=%d" % o.slicic, flush=True)
    return izid


if __name__ == "__main__":
    sys.exit(main(sys.argv))
