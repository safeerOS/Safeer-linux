#!/usr/bin/env python3
"""
Safeer Edge Strut
Zagotavlja varen rob (strut) na desni strani (15 px) in zgornjem robu (48 px),
tako da Plank dock in Safeer OS namizje (iskalna lupa) nista prekrita s pulti.
"""

import sys
import time
import os
import signal
import fcntl
from Xlib import X, display, Xatom

LOCK_FILE = os.path.expanduser("~/.config/safeer-cinnamon/safeer-edge-strut.lock")
STRUT_RIGHT = 15
STRUT_TOP = 48

def main():
    os.makedirs(os.path.dirname(LOCK_FILE), exist_ok=True)
    lock_fd = open(LOCK_FILE, "w")
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit(0)

    try:
        d = display.Display()
    except Exception as e:
        print(f"Napaka pri povezavi z X11: {e}", file=sys.stderr)
        sys.exit(1)

    screen = d.screen()
    root = screen.root
    width = screen.width_in_pixels
    height = screen.height_in_pixels

    w = root.create_window(
        width - 1, 0, 1, height, 0,
        screen.root_depth,
        X.InputOutput,
        X.CopyFromParent,
        override_redirect=False
    )

    atom_strut = d.intern_atom("_NET_WM_STRUT")
    atom_strut_partial = d.intern_atom("_NET_WM_STRUT_PARTIAL")
    atom_cardinal = d.intern_atom("CARDINAL")
    atom_type = d.intern_atom("_NET_WM_WINDOW_TYPE")
    atom_dock = d.intern_atom("_NET_WM_WINDOW_TYPE_DOCK")
    atom_state = d.intern_atom("_NET_WM_STATE")
    atom_skip_taskbar = d.intern_atom("_NET_WM_STATE_SKIP_TASKBAR")
    atom_skip_pager = d.intern_atom("_NET_WM_STATE_SKIP_PAGER")
    atom_name = d.intern_atom("_NET_WM_NAME")
    atom_utf8 = d.intern_atom("UTF8_STRING")

    w.change_property(atom_name, atom_utf8, 8, b"safeer-edge-strut")
    w.change_property(atom_type, Xatom.ATOM, 32, [atom_dock])
    w.change_property(atom_state, Xatom.ATOM, 32, [atom_skip_taskbar, atom_skip_pager])

    strut_data = [0, STRUT_RIGHT, STRUT_TOP, 0]
    strut_partial_data = [0, STRUT_RIGHT, STRUT_TOP, 0, 0, 0, 0, height, 0, width, 0, 0]

    w.change_property(atom_strut, atom_cardinal, 32, strut_data)
    w.change_property(atom_strut_partial, atom_cardinal, 32, strut_partial_data)

    w.map()
    d.sync()

    def cleanup(signum, frame):
        try:
            w.destroy()
            d.sync()
        except Exception:
            pass
        sys.exit(0)

    signal.signal(signal.SIGTERM, cleanup)
    signal.signal(signal.SIGINT, cleanup)

    while True:
        try:
            d.next_event()
        except Exception:
            time.sleep(1)

if __name__ == "__main__":
    main()
