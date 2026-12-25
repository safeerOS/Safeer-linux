"""F5.2: premik na drug disk brez prostora se ne zacne. F6.2: nedavne z mapami in do 50."""
import os
import tempfile
import types
import unittest
from unittest import mock

from core import os_datoteke


class Premik(unittest.TestCase):
    def test_na_poln_disk_se_premik_ne_zacne(self):
        with tempfile.TemporaryDirectory() as td:
            vir, cilj = os.path.join(td, "vir"), os.path.join(td, "cilj")
            os.makedirs(os.path.join(vir, "album"))
            os.makedirs(cilj)
            with open(os.path.join(vir, "album", "a"), "wb") as f:
                f.write(b"x" * 1000)
            with mock.patch.object(os_datoteke, "_isti_disk", return_value=False), \
                    mock.patch.object(os_datoteke.shutil, "disk_usage", return_value=types.SimpleNamespace(total=1 << 40, free=10)):
                r = os_datoteke.prilepi([os.path.join(vir, "album")], cilj, True)
            self.assertEqual([n["napaka"] for n in r["napake"]], ["ni_prostora"])
            self.assertEqual(os.listdir(cilj), [])
            self.assertTrue(os.path.exists(os.path.join(vir, "album", "a")))


class Nedavne(unittest.TestCase):
    def test_pokvarjen_vnos_ne_skrije_ostalih(self):
        import safeer_os
        from gi.repository import GLib
        with tempfile.TemporaryDirectory() as td:
            def vnos(uri):
                return types.SimpleNamespace(exists=lambda: True, is_local=lambda: True, get_modified=lambda: 1,
                                             get_uri=lambda: uri, get_display_name=lambda: "x")
            sez = types.SimpleNamespace(get_items=lambda: [vnos("file:///a%00b"), vnos(GLib.filename_to_uri(td, None))])
            with mock.patch.object(safeer_os, "_nedavni", lambda: sez):
                self.assertEqual([v["pot"] for v in safeer_os.SafeerOS._nedavne(mock.Mock())], [td])

    def test_mape_in_do_50(self):
        import safeer_os
        from gi.repository import GLib
        with tempfile.TemporaryDirectory() as td:
            poti = [td] + [os.path.join(td, "f%02d" % i) for i in range(60)]
            for p in poti[1:]:
                open(p, "w").close()

            def vnos(p, i):
                return types.SimpleNamespace(exists=lambda: True, is_local=lambda: True, get_modified=lambda: 1000 - i,
                                             get_uri=lambda: GLib.filename_to_uri(p, None),
                                             get_display_name=lambda: os.path.basename(p))
            sez = types.SimpleNamespace(get_items=lambda: [vnos(p, i) for i, p in enumerate(poti)])
            with mock.patch.object(safeer_os, "_nedavni", return_value=sez):
                r = safeer_os.SafeerOS._nedavne(None)
        self.assertEqual(len(r), 50)
        self.assertTrue(r[0]["mapa"])


if __name__ == "__main__":
    unittest.main()
