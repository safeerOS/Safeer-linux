"""Suricode 13. 12. 2026: nastavitve CI (checkout brez shranjenih poverilnic, cooldown, predpomnilnik PR)."""
import pathlib
import re
import unittest

import yaml

KOREN = pathlib.Path(__file__).resolve().parent.parent
DELOVNI = sorted(f for f in (KOREN / ".github" / "workflows").iterdir() if f.suffix in (".yml", ".yaml"))

ST_SHRANJEVANJ = 11


class _BrezPodvojenih(yaml.SafeLoader):
    pass


def _mapiranje(nalagalnik, vozlisce, deep=False):
    kljuci = [nalagalnik.construct_object(k, deep=True) for k, _ in vozlisce.value]
    if len(kljuci) != len(set(kljuci)):
        raise ValueError(f"podvojen kljuc YAML: {kljuci}")
    return yaml.SafeLoader.construct_mapping(nalagalnik, vozlisce, deep)


_BrezPodvojenih.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapiranje)


class CiVarnost(unittest.TestCase):
    def test_vsak_checkout_brez_shranjenih_poverilnic(self):
        n = 0
        for f in DELOVNI:
            for ime, posel in yaml.safe_load(f.read_text())["jobs"].items():
                for k in posel.get("steps", []):
                    if str(k.get("uses", "")).startswith("actions/checkout@"):
                        n += 1
                        self.assertIs((k.get("with") or {}).get("persist-credentials"), False, f"{f.name}:{ime}")
        self.assertGreater(n, 0)

    def test_dependabot_ima_zamik(self):
        d = yaml.load((KOREN / ".github" / "dependabot.yml").read_text(), Loader=_BrezPodvojenih)
        for u in d["updates"]:
            self.assertEqual(u["cooldown"]["default-days"], 7, u["package-ecosystem"])

    def test_pull_request_ne_zapisuje_predpomnilnika(self):
        """Svetovalec 13. 12. 2026: pogoj mora biti veriga z && od PR-ja naprej (ne podniz: `... || true` bi prestal), kombinirani
        actions/cache@ (restore + post-save v enem) ne sme obstajati, tudi ne lokalna akcija ali ponovna uporaba toka."""
        n = 0
        for f in DELOVNI:
            for ime, posel in yaml.safe_load(f.read_text())["jobs"].items():
                self.assertNotIn("uses", posel, f"{f.name}:{ime} ponovna uporaba toka ni pregledana")
                for k in posel.get("steps", []):
                    uses = str(k.get("uses", ""))
                    self.assertFalse(uses.startswith("./"), f"{f.name}:{ime} lokalna akcija ni pregledana")
                    self.assertFalse(uses.startswith("actions/cache@"), f"{f.name}:{ime} kombiniran cache zapisuje v PR")
                    if uses.startswith("actions/cache/save@"):
                        n += 1
                        pogoj = str(k.get("if", "")).strip()
                        self.assertTrue(pogoj.startswith("github.event_name != 'pull_request' &&"), f"{f.name}:{ime}")
                        self.assertNotIn("||", pogoj, f"{f.name}:{ime}")
        # Zaklenjeno stevilo (svetovalec 13. 12. 2026): nov ali odstranjen cache/save zahteva zavestno spremembo tega stevila.
        self.assertEqual(n, ST_SHRANJEVANJ, f"stevilo actions/cache/save je {n}, pricakovano {ST_SHRANJEVANJ}: preveri nov ali "
                         "odstranjen korak (pogoj != pull_request) in popravi ST_SHRANJEVANJ")

    def test_kljuc_predpomnilnika_brez_surovega_imena_veje(self):
        for f in DELOVNI:
            for ime, posel in yaml.safe_load(f.read_text())["jobs"].items():
                for k in posel.get("steps", []):
                    if str(k.get("uses", "")).startswith("actions/cache/"):
                        w = k.get("with") or {}
                        self.assertIsNone(re.search(r"github\.(ref_name|head_ref|ref)\b", str(w.get("key", "")) + str(w.get("restore-keys", ""))),
                                          f"{f.name}:{ime}")

    def test_vsak_posel_ima_casovno_omejitev_in_izrecna_dovoljenja(self):
        for f in DELOVNI:
            for ime, posel in yaml.safe_load(f.read_text())["jobs"].items():
                self.assertIn("timeout-minutes", posel, f"{f.name}:{ime}")
                self.assertIn("permissions", posel, f"{f.name}:{ime}")

if __name__ == "__main__":
    unittest.main()
