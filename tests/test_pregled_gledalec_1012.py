"""Pregled 3.1-3.3 (11. 12. 2026): vrata 0 prek Huba, zaprtje TLS ob slabi glavi, tekme okna gledalca."""
import json
import threading
import types
import unittest
from unittest import mock

import safeer_control
from core import link_gledalec

SEJA = {"ok": True, "data": {"port": 40123, "fp": "ab" * 32, "token": "zeton-zeton"}}


class VrataInVticnica(unittest.TestCase):
    def test_vrata_huba_nic_ne_gredo_na_vrata_seje(self):
        g = link_gledalec.Gledalec("", SEJA, vrata_huba=lambda: 0)
        with mock.patch.object(link_gledalec.socket, "create_connection", side_effect=OSError) as povezi:
            with self.assertRaises(link_gledalec.NapakaGledalca):
                g._odpri_prek_huba(g.vrata_huba)
        povezi.assert_not_called()


if __name__ == "__main__":
    unittest.main()
