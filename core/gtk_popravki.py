"""Popravki napak sistemskega GTK 4, ki jih Safeer OS ne more cakati v distribuciji.

GtkAtSpiSocket (GTK 4.14, Ubuntu 24.04 / Mint 22) v vmesniku GtkAccessible nima get_accessible_parent. WebKitGTK 6.0
z vticnico pripne dostopnost spletnega procesa; ko vticnica nima starsa (spletni pogled odstranjen ali kontekst nov),
gtk_accessible_get_accessible_parent poklice prazen kazalec. Zgodi se ob vsakem odjemalcu AT-SPI, ki zahteva
org.a11y.atspi.Cache GetItems (bralnik zaslona, Lina »varnost«): SIGSEGV glavne niti in Safeer OS z Linkom pade
(prenosnik 19. in 20. 12. 2026, jedro 01:22; ponovljeno v tests/test_gtk_popravki.py).

Popravek: prazno mesto v tabeli vmesnika zapolnimo s funkcijo, ki vrne NULL (»brez starsa«); klicatelji v GTK NULL
ze obravnavajo. Gorvodni GTK (4.18.6 in main, pregled 20. 12. 2026) mesta starsa se vedno ne nastavi, zato popravek
velja tudi tam. Ne dotikamo se nicesar, ce je mesto starsa ze polno ali ce naslednje mesto (prvi otrok, ki ga
vticnica nastavi) ni nastavljeno - to pomeni neznano postavitev tabele.
Izmerjeno 20. 12. 2026 (branje tabele): GTK 4.14.5 (Mint 22), 4.18.6, 4.22.5 (runtime GNOME 50, nas Flatpak) in 4.24.2
imajo vsi mesto starsa prazno in mesto prvega otroka polno - popravek se vstavi tudi v Flatpaku.

Klicejo ga vsi trije procesi z WebKitom takoj za uvozom WebKita: safeer_os.py, safeer_brskalnik.py, safeer_control.py.
"""
from __future__ import annotations

import ctypes
import sys
from typing import Optional

#: Mesto get_accessible_parent v GtkAccessibleInterface (javni gtkaccessible.h): za GTypeInterface (2 GType)
#: sledijo get_at_context, get_platform_state, get_accessible_parent, get_first_accessible_child.
_MESTO_STARSA = 4
_MESTO_PRVEGA_OTROKA = 5   # GtkAtSpiSocket ga nastavi; prazno = postavitev ni taka, kot jo poznamo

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
    mesta = (ctypes.c_void_p * (_MESTO_PRVEGA_OTROKA + 1)).from_address(vmesnik)
    # Varovalo postavitve: GTypeInterface na zacetku nosi tip vmesnika in tip razreda - drugacna zgradba = ne dotikaj se.
    if mesta[_MESTO_STARSA] and mesta[0] == a and mesta[1] == t:
        return False                         # ze polno (drugi klic v procesu ali GTK, ki funkcijo ima)
    # Ce bi GTK pred starsa vrinil novo (prazno) polje, bi pisali na napacno mesto: prvi otrok mora biti nastavljen.
    if mesta[0] != a or mesta[1] != t or not mesta[_MESTO_PRVEGA_OTROKA]:
        # Edini primer, ko proces ostane nezasciten: naj bo viden v dnevniku (sled.log), ne tih.
        try:
            print("gtk_popravki: neznana postavitev GtkAccessibleInterface - vticnica dostopnosti NI popravljena",
                  file=sys.stderr, flush=True)
        except (OSError, ValueError):     # zaprt stderr ne sme ustaviti zagona programa
            pass
        return False
    if _brez_starsa is None:
        _brez_starsa = _STARS(_ni_starsa)
    mesta[_MESTO_STARSA] = ctypes.cast(_brez_starsa, ctypes.c_void_p).value
    return True
