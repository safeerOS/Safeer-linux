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

Klicatelj vstavljene funkcije ni Safeer, ampak GTK 4.14 `gtk_accessible_get_accessible_parent`: ko
`GtkATContext` vticnice nima shranjenega starsa (ali je kazalec na kontekst ze pobrisan), poklice vmesnisko
mesto. To se zgodi iz:
  - gtkatspicomponent.c `find_first_accessible_non_socket` (vsaka metoda org.a11y.atspi.Component na vticnici),
  - `gtk_at_spi_socket_get_bounds` (mere; tudi `accessible_at_point`, ker je prvi otrok WebKitWebView vticnica),
  - `get_parent_context_ref` / `get_index_in_parent` (Cache.GetItems, AddAccessible, lastnost Parent, GetIndexInParent).
Ob unicenju okna (`SafeerOS._koncaj` -> `okno.destroy`) WebKit vticnice v dispose ne odpne; GRefPtr jo spusti sele
v finalize. GTK 4.14 nima atexit, ki bi drevo pregledal po vrnitvi iz Py_Finalize. Nevarnost je drugacna: povratni
klic ctypes ob ciscenju modula sprosti ffi_closure, kazalec v tabeli pa ostane. Zamujena metoda vodila AT-SPI
(povezava GtkAtSpiRoot prezivi okna) ali pozen g_object_unref po sprostitvi zaporke proces podre.
Zato mesto kazalec na strojni ukaz (mmap, ne Python). Stran se ne sprosti: zivi do konca procesa, tudi po
Py_Finalize. Ce skrbnika ni (neznana arhitektura, mprotect), ostanemo pri ctypes — boljse kot prazen kazalec,
a ob izhodu se vedno tvegano; opozorilo gre v stderr.

Klicejo ga vsi trije procesi z WebKitom takoj za uvozom WebKita: safeer_os.py, safeer_brskalnik.py, safeer_control.py.
"""
from __future__ import annotations

import ctypes
import platform
import sys
from typing import Optional

#: Mesto get_accessible_parent v GtkAccessibleInterface (javni gtkaccessible.h): za GTypeInterface (2 GType)
#: sledijo get_at_context, get_platform_state, get_accessible_parent, get_first_accessible_child.
_MESTO_STARSA = 4
_MESTO_PRVEGA_OTROKA = 5   # GtkAtSpiSocket ga nastavi; prazno = postavitev ni taka, kot jo poznamo

_STARS = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p)
#: Naslov strojnega ukaza (int) ali, le ce tega ni, ziv predmet ctypes. Nikoli munmap: tabela GTK kaze sem do konca.
_brez_starsa: Optional[object] = None


def _ni_starsa(_vticnica):
    return None


def _koda_skrbnika() -> Optional[bytes]:
    """Ukaz, ki vrne NULL in takoj izstopi. endbr64 je na starejsih procesorjih prazen ukaz (NOP)."""
    stroj = platform.machine().lower()
    if stroj in ("x86_64", "amd64"):
        return b"\xf3\x0f\x1e\xfa\x31\xc0\xc3"          # endbr64; xor eax, eax; ret
    if stroj in ("i386", "i686"):
        return b"\xf3\x0f\x1e\xfb\x31\xc0\xc3"          # endbr32; xor eax, eax; ret
    # aarch64 namenoma ne: po pisanju kode je treba izprazniti predpomnilnik ukazov (__clear_cache), paketov zanj ne
    # gradimo in ukaza ni kje preizkusiti. Tam ostane ctypes z opozorilom.
    return None


def _naslov_skrbnika() -> Optional[int]:
    """Izvedljiva stran z ukazom, ki vrne NULL. Ni predmet Python: ob Py_Finalize se ne sprosti."""
    koda = _koda_skrbnika()
    if not koda:
        return None
    try:
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        libc.mmap.restype = ctypes.c_void_p
        libc.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_long]
        libc.mprotect.restype = ctypes.c_int
        libc.mprotect.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int]
        libc.munmap.restype = ctypes.c_int
        libc.munmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    except (OSError, AttributeError):
        return None
    # Linux: PROT_* in MAP_* so na x86_64 in aarch64 enaki.
    stran = libc.mmap(None, 4096, 1 | 2, 0x02 | 0x20, -1, 0)   # RW, PRIVATE|ANONYMOUS
    if not stran or stran == ctypes.c_void_p(-1).value:
        return None
    try:
        ctypes.memmove(stran, koda, len(koda))
        if libc.mprotect(stran, 4096, 1 | 4) != 0:             # RX: pisanje in izvajanje nista hkrati
            libc.munmap(stran, 4096)
            return None
    except (OSError, ValueError):
        libc.munmap(stran, 4096)
        return None
    return int(stran)


def _opozorilo(besedilo: str) -> None:
    try:
        print(besedilo, file=sys.stderr, flush=True)
    except (OSError, ValueError):     # zaprt stderr ne sme ustaviti zagona programa
        pass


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
        _opozorilo("gtk_popravki: neznana postavitev GtkAccessibleInterface - vticnica dostopnosti NI popravljena")
        return False
    if _brez_starsa is None:
        _brez_starsa = _naslov_skrbnika()
        if _brez_starsa is None:
            _opozorilo("gtk_popravki: strojni skrbnik ni na voljo - povratni klic je Python (ob izhodu tvegan)")
            _brez_starsa = _STARS(_ni_starsa)
    if isinstance(_brez_starsa, int):
        mesta[_MESTO_STARSA] = _brez_starsa
    else:
        mesta[_MESTO_STARSA] = ctypes.cast(_brez_starsa, ctypes.c_void_p).value
    return True
