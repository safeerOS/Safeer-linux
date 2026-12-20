"""Popravki napak sistemskega GTK 4, ki jih Safeer OS ne more cakati v distribuciji.

GtkAtSpiSocket (GTK 4.14, Ubuntu 24.04 / Mint 22) v vmesniku GtkAccessible nima get_accessible_parent. WebKitGTK 6.0
z vticnico pripne dostopnost spletnega procesa; ko vticnica nima starsa (spletni pogled odstranjen ali kontekst nov),
gtk_accessible_get_accessible_parent poklice prazen kazalec. Zgodi se ob vsakem odjemalcu AT-SPI, ki zahteva
org.a11y.atspi.Cache GetItems (bralnik zaslona, Lina »varnost«): SIGSEGV glavne niti in Safeer OS z Linkom pade
(prenosnik 19. in 20. 12. 2026, jedro 01:22; ponovljeno v tests/test_gtk_popravki.py).

Popravek: prazno mesto v tabeli vmesnika zapolnimo s funkcijo, ki vrne NULL (»brez starsa«); klicatelji v GTK NULL
ze obravnavajo. Novejsi GTK ima funkcijo sam - takrat ne spremenimo nicesar.
"""
from __future__ import annotations

import ctypes
from typing import Optional

#: Mesto get_accessible_parent v GtkAccessibleInterface (javni gtkaccessible.h): za GTypeInterface (2 GType)
#: sledijo get_at_context, get_platform_state, get_accessible_parent.
_MESTO_STARSA = 4

_STARS = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p)
_brez_starsa: Optional[object] = None   # povratni klic mora ziveti, dokler zivi proces


def _ni_starsa(_vticnica):
    return None


def vticnica_dostopnosti(knjiznica: str = "libgtk-4.so.1") -> bool:
    """Zapolni manjkajoci get_accessible_parent v GtkAtSpiSocket. True, ce je bil popravek potreben in vstavljen."""
    global _brez_starsa
    try:
        gtk = ctypes.CDLL(knjiznica)
        gobj = ctypes.CDLL("libgobject-2.0.so.0")
        tip_vticnice = gtk.gtk_at_spi_socket_get_type     # GTK < 4.14 vticnice nima: ni kaj popraviti
        tip_dostopnosti = gtk.gtk_accessible_get_type
    except (OSError, AttributeError):
        return False
    tip_vticnice.restype = tip_dostopnosti.restype = ctypes.c_size_t
    gobj.g_type_class_ref.restype = ctypes.c_void_p
    gobj.g_type_class_ref.argtypes = [ctypes.c_size_t]
    gobj.g_type_interface_peek.restype = ctypes.c_void_p
    gobj.g_type_interface_peek.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    t, a = tip_vticnice(), tip_dostopnosti()
    razred = gobj.g_type_class_ref(t)       # razred ostane do konca procesa (GTK ga ne sprosti)
    vmesnik = gobj.g_type_interface_peek(razred, a) if razred else None
    if not vmesnik:
        return False
    mesta = (ctypes.c_void_p * (_MESTO_STARSA + 1)).from_address(vmesnik)
    # Varovalo postavitve: GTypeInterface na zacetku nosi tip vmesnika in tip razreda - drugacna zgradba = ne dotikaj se.
    if mesta[0] != a or mesta[1] != t or mesta[_MESTO_STARSA]:
        return False
    if _brez_starsa is None:
        _brez_starsa = _STARS(_ni_starsa)
    mesta[_MESTO_STARSA] = ctypes.cast(_brez_starsa, ctypes.c_void_p).value
    return True
