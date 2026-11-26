"""SafeerOS._ikona si zapomni samo najdeno ikono. Testni PC 26. 11. 2026 (Lina 0.2.12): prvo branje seznama ob
namestitvi ikone se ni naslo (stara icon-theme.cache), prazen izid je ostal v spominu in Programi so kazali crko »L«
tudi po vsakem naslednjem branju - do ponovnega zagona Safeer OS."""
import os
import sys
import types
import unittest
from unittest import mock

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if KOREN not in sys.path:
    sys.path.insert(0, KOREN)

import safeer_os  # noqa: E402


class IkonaProgramaSpomin(unittest.TestCase):
    def test_prazen_izid_se_ne_zapomni(self):
        os_ = types.SimpleNamespace(_ikone={})
        with mock.patch.object(safeer_os.os_programi, "pot_ikone", side_effect=["", "/tmp/ikone/lina.png"]) as pot:
            self.assertEqual(safeer_os.SafeerOS._ikona(os_, "lina-lupina"), "")
            self.assertEqual(safeer_os.SafeerOS._ikona(os_, "lina-lupina"), "file:///tmp/ikone/lina.png",
                             "ko ikona v temi nastane, jo naslednje branje seznama najde")
            # Najdena se zapomni: tretje branje ne isce znova.
            self.assertEqual(safeer_os.SafeerOS._ikona(os_, "lina-lupina"), "file:///tmp/ikone/lina.png")
        self.assertEqual(pot.call_count, 2)


if __name__ == "__main__":
    unittest.main()
