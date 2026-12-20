"""Po uspesni posodobitvi opomba »Na voljo je posodobitev« izgine (lastnik 17. 12. 2026, testni PC: po namestitvi je na
namizju ostal gumb za posodobitev), klik na opombo pa posodobitev zacne, ne le odpre Nastavitev."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import os_posodobitve as op

KOREN = Path(__file__).resolve().parent.parent
NOVA = {"ime": "safeer-os", "razlicica": "0.4.104", "datoteka": "x"}


class PoNamestitvi(unittest.TestCase):
    def setUp(self):
        import safeer_os
        self.so = safeer_os
        self.mapa = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.mapa, True)
        for p in (mock.patch.dict(os.environ, {"SAFEER_POSODOBITVE_STANJE": os.path.join(self.mapa, "p.json"),
                                              "XDG_CACHE_HOME": self.mapa}),
                  mock.patch.object(op, "preveri", return_value={"nove": [NOVA], "nacin": "flatpak", "stran": op.STRAN}),
                  mock.patch.object(op, "opis", return_value="Safeer OS 0.4.104")):
            p.start()
            self.addCleanup(p.stop)
        dogodki = self.dogodki = []

        class Lazni:
            posodobitve = {"izid": None, "cas": 0.0, "napaka": ""}
            posodabljanje = op.Posodabljanje()
            _posodobil_sam = False

            def _posodobitve_razlicice(self):
                return {"safeer-os": "0.4.103"}

            def _flatpak_ponudba(self, izid):
                return None

            def _dogodek(self, vrsta, podatki):
                dogodki.append((vrsta, podatki))
        Lazni._posodobitve_stanje = self.so.SafeerOS._posodobitve_stanje
        Lazni._posodobitve_tiho = self.so.SafeerOS._posodobitve_tiho
        self.lazni = Lazni()

    def _posodobi(self, koda=0):
        with mock.patch.object(op, "datoteke_namestitve", return_value=[{"url": "https://safeer.si/os/a.flatpak",
                                                                          "sha256": "0" * 64, "velikost": 1}]), \
                mock.patch.object(op, "prenesi", return_value=os.path.join(self.mapa, "a.flatpak")), \
                mock.patch.object(op, "namesti_linux",
                                  return_value=subprocess.CompletedProcess([], koda, "", "" if koda == 0 else "ne")):
            self.assertTrue(self.so.SafeerOS._posodobi(self.lazni)["ok"])
            self.lazni.posodabljanje.nit.join(5)

    def test_po_namestitvi_opomba_izgine_in_se_ne_vrne(self):
        self.assertEqual(len(self.lazni._posodobitve_stanje()["nove"]), 1)
        self._posodobi()
        self.assertEqual(self.lazni.posodabljanje.faza, "koncano")
        self.assertIn(("posodobitev", {"nove": [], "opis": ""}), self.dogodki, "namizje mora opombo skriti")
        # Tekoci proces je se stara razlicica: preverba bi spet nasla 0.4.104 in ponudila isto posodobitev znova.
        self.assertEqual(self.lazni._posodobitve_stanje(vsiljeno=True)["nove"], [])

    def test_neuspela_namestitev_opombo_pusti(self):
        self._posodobi(koda=1)
        self.assertEqual(self.lazni.posodabljanje.faza, "napaka")
        self.assertNotIn(("posodobitev", {"nove": [], "opis": ""}), self.dogodki)
        self.assertEqual(len(self.lazni._posodobitve_stanje(vsiljeno=True)["nove"]), 1)

    def test_tiha_preverba_skrije_staro_opombo(self):
        """Posodobitev namescena mimo Safeer OS (Lina, apt): nov proces mora opombo, ki jo je namizje QML (svoj proces,
        tece dalje) dobilo od stare razlicice, skriti (prenosnik 20. 12. 2026: opomba ob najnovejsi razlicici)."""
        class Nit:
            def __init__(self, target, **_k):
                self.target = target

            def start(self):
                self.target()
        with mock.patch.object(op, "preveri", return_value={"nove": [], "nacin": "deb", "stran": op.STRAN}), \
                mock.patch.object(self.so.threading, "Thread", Nit), \
                mock.patch.object(self.so.GLib, "timeout_add_seconds") as cez:
            self.so.SafeerOS._posodobitve_tiho(self.lazni)
        self.assertTrue(any(v == "posodobitev" and p["nove"] == [] for v, p in self.dogodki), "opomba mora izginiti")
        self.assertEqual([k.args[0] for k in cez.call_args_list], [op.PREVERBA_S], "ena veriga, naslednjic cez 6 ur")

    def test_neuspela_preverba_opombe_ne_skrije(self):
        class Nit:
            def __init__(self, target, **_k):
                self.target = target

            def start(self):
                self.target()
        with mock.patch.object(op, "preveri", side_effect=OSError("brez omrezja")), \
                mock.patch.object(self.so.threading, "Thread", Nit), \
                mock.patch.object(self.so.GLib, "timeout_add_seconds") as cez:
            self.so.SafeerOS._posodobitve_tiho(self.lazni)
            self.assertFalse([d for d in self.dogodki if d[0] == "posodobitev"], "brez omrezja opomba ostane")
            # brez omrezja ob zagonu: znova cez 10 minut, ne sele cez 6 ur (pregled 1.0.147)
            self.assertEqual([k.args[0] for k in cez.call_args_list], [600])
            # tudi nepricakovana izjema verige ne pretrga
            cez.reset_mock()
            self.lazni._posodobitve_stanje = mock.Mock(side_effect=RuntimeError("pokvarjeno"))
            with self.assertRaises(RuntimeError):
                self.so.SafeerOS._posodobitve_tiho(self.lazni)
            self.assertEqual([k.args[0] for k in cez.call_args_list], [600])

    def test_rocno_pride_do_vmesnika(self):
        """Nova razlicica brez paketa za ta nacin namestitve: vmesnik mora dobiti rocno=True (prej vedno undefined)."""
        self.assertFalse(self.lazni._posodobitve_stanje()["rocno"])
        brez = {"ime": "safeer-os", "razlicica": "0.4.104"}
        with mock.patch.object(op, "preveri", return_value={"nove": [brez], "nacin": "appimage", "stran": op.STRAN}):
            self.assertTrue(self.lazni._posodobitve_stanje(vsiljeno=True)["rocno"])
        with mock.patch.object(op, "preveri", return_value={"nove": [], "nacin": "deb", "stran": op.STRAN}):
            self.assertFalse(self.lazni._posodobitve_stanje(vsiljeno=True)["rocno"])


class KlikZacnePosodobitev(unittest.TestCase):
    def test_namizje_in_domov_zacneta_posodobitev(self):
        qml = (KOREN / "assets/os/qml/Namizje.qml").read_text(encoding="utf-8")
        # Klik na opombo namizja posodobitev izvede sam, Nastavitve odpre le, ce je ni mogoce namestiti (lastnik 20. 12. 2026).
        self.assertIn('koren.klic("posodobi", []', qml)
        self.assertNotIn('onKlik: koren.klic("odpriRazdelek", ["nastavitve#posodobi"])', qml)
        self.assertIn('if (p.faza === "napaka")', qml)      # neuspela namestitev ni tiha
        js = (KOREN / "assets/os/os.js").read_text(encoding="utf-8")
        self.assertIn('if (sidro === "posodobi")', js)
        self.assertIn("function naPosodobitve(zacni)", js)

    def test_nastavitve_spremljajo_posodobitev_zagnano_drugje(self):
        """Posodobitev z opombe na namizju: Nastavitve so narisale »Prenasam« enkrat in obstale (pregled 1.0.147)."""
        js = (KOREN / "assets" / "os" / "os.js").read_text(encoding="utf-8")
        telo = js[js.index("function narisiPosodobitve"):]
        veja = telo[telo.index("if (p && p.tece) {"):]
        veja = veja[:veja.index("return;")]
        self.assertIn("posodobitveZanka();", veja)


if __name__ == "__main__":
    unittest.main()
