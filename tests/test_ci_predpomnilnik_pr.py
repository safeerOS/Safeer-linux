"""Suricode (high): predpomnilnike skupnih gradenj (WebKit, PGO, dav1d, ...) zapisuje samo tek izven pull_request;
restore ostane povsod. Izjema: seznam padlih preizkusov (padli.json) - kljuc je po veji, tek PR ga vidi samo sam."""
import os
import unittest

import yaml

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POGOJ = "github.event_name != 'pull_request'"
IZJEMA = "build/padli.json"


class PredpomnilnikPR(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(KOREN, ".github/workflows/linux-packages.yml"), encoding="utf-8") as f:
            self.posli = yaml.safe_load(f)["jobs"]

    def koraki(self, uses):
        return [(j, s) for j, p in self.posli.items() for s in p.get("steps", []) if s.get("uses", "").startswith(uses)]

    def test_save_samo_zunaj_pr(self):
        save = [(j, s) for j, s in self.koraki("actions/cache/save") if s["with"]["path"] != IZJEMA]
        self.assertGreaterEqual(len(save), 9)
        for j, s in save:
            self.assertIn(POGOJ, s.get("if", ""), f"{j}: {s.get('name')}")

    def test_restore_nedotaknjen(self):
        restore = self.koraki("actions/cache/restore")
        self.assertGreaterEqual(len(restore), 8)
        for j, s in restore:
            self.assertNotIn("pull_request", s.get("if", ""), f"{j}: {s.get('name')}")


if __name__ == "__main__":
    unittest.main()
