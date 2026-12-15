"""Varen ponovni zagon Cinnamona s Ctrl+Alt+Esc (14. 12. 2026).

Mintov cinnamon-killer-daemon ob vsakem pritisku zazene nov cinnamon-launcher. Ko namizje zamrzne, uporabnik tipko
pritisne veckrat: na prenosniku 7 zagonov v 2 s, ki so se izrinili, Cinnamon pa je padel v rezervno namizje.
Safeer Cinnamon ob vklopu zamenja demon (uporabniska preglasitev .desktop v ~/.local/share/applications, ki jo
cinnamon-session najde pred sistemsko) z razlicico, ki dovoli en ponovni zagon na 20 s; izklop jo odstrani.
safeer-cinnamon tece v laznem okolju iz test_delovna: nic se ne dotakne nastavitev tega racunalnika."""
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _pot in (KOREN, os.path.dirname(os.path.abspath(__file__))):
    if _pot not in sys.path:
        sys.path.insert(0, _pot)

import test_delovna  # noqa: E402 - isto lazno okolje za safeer-cinnamon

TEMA = test_delovna.TEMA
DEMON = os.path.join(TEMA, "varen-ponovni-zagon")
PREGLASITEV = os.path.join(".local", "share", "applications", "cinnamon-killer-daemon.desktop")


def _nalozi_demon():
    """Demon brez Keybinderja in GTK: preizkus potrebuje samo odziv na pritisk."""
    gi = types.ModuleType("gi")
    gi.require_version = lambda *a: None
    repo = types.ModuleType("gi.repository")
    for ime in ("Keybinder", "Gtk", "Gio"):
        setattr(repo, ime, types.SimpleNamespace())
    gi.repository = repo
    stari = {k: sys.modules.get(k) for k in ("gi", "gi.repository", "setproctitle")}
    sys.modules.update({"gi": gi, "gi.repository": repo,
                        "setproctitle": types.SimpleNamespace(setproctitle=lambda *a: None)})
    try:
        nalagalnik = importlib.machinery.SourceFileLoader("varen_ponovni_zagon", DEMON)
        modul = importlib.util.module_from_spec(importlib.util.spec_from_loader(nalagalnik.name, nalagalnik))
        nalagalnik.exec_module(modul)
        return modul
    finally:
        for k, v in stari.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


class Demon(unittest.TestCase):
    def setUp(self):
        self.m = _nalozi_demon()
        self.zagoni = []
        self.m.subprocess = types.SimpleNamespace(Popen=lambda args, **kw: self.zagoni.append(list(args)))
        self.m.os = types.SimpleNamespace(system=lambda ukaz: self.zagoni.append([ukaz]))
        self.cas = [100.0]
        self.m.time = types.SimpleNamespace(monotonic=lambda: self.cas[0])
        self.d = object.__new__(self.m.KillerDaemon)
        self.d.zadnji_zagon = None

    def _launcherji(self):
        return sum("cinnamon-launcher" in " ".join(z) for z in self.zagoni)

    def test_sedem_hitrih_pritiskov_en_zagon(self):
        for _ in range(7):
            self.d.restart_cinnamon("<Control><Alt>Escape", None)
            self.cas[0] += 0.3
        self.assertEqual(self._launcherji(), 1)

    def test_pritisk_po_razmiku_spet_zazene(self):
        self.d.restart_cinnamon("<Control><Alt>Escape", None)
        self.cas[0] += self.m.RAZMIK_ZAGONOV
        self.d.restart_cinnamon("<Control><Alt>Escape", None)
        self.assertEqual(self._launcherji(), 2)

    def test_zaganjalnik_z_absolutno_potjo(self):
        # Demon ne sme zaupati PATH seje: program z absolutno potjo.
        self.d.restart_cinnamon("<Control><Alt>Escape", None)
        self.assertIn(["/usr/bin/cinnamon-launcher"], self.zagoni)

    def test_neuspel_nemo_ne_ustavi_launcherja(self):
        # Pregled agy 1.0.142: OSError pri nemo je prekinil zagon cinnamon-launcher, razmik 20 s pa je ze tekel.
        def popen(args, **kw):
            if args[0] == "/usr/bin/nemo":
                raise OSError("ni nema")
            self.zagoni.append(list(args))
        self.m.subprocess = types.SimpleNamespace(Popen=popen)
        self.m.syslog = types.SimpleNamespace(syslog=lambda s: self.assertIsInstance(s, str))
        self.d.restart_cinnamon("<Control><Alt>Escape", None)
        self.assertEqual(self._launcherji(), 1)

    def test_neuspel_launcher_ne_zaklene_razmika(self):
        def popen(args, **kw):
            raise OSError("ni launcherja")
        self.m.subprocess = types.SimpleNamespace(Popen=popen)
        self.m.syslog = types.SimpleNamespace(syslog=lambda s: self.assertIsInstance(s, str))
        self.d.restart_cinnamon("<Control><Alt>Escape", None)
        self.assertIsNone(self.d.zadnji_zagon)

    def test_neuspel_launcher_ne_zazene_nema(self):
        # Pregled agy 1.0.142, 2. krog: pri neuspelem launcherju se je nemo zagnal ob vsakem pritisku (razmik ne velja).
        def popen(args, **kw):
            self.zagoni.append(list(args))
            if args[0] == "/usr/bin/cinnamon-launcher":
                raise OSError("ni launcherja")
        self.m.subprocess = types.SimpleNamespace(Popen=popen)
        self.m.syslog = types.SimpleNamespace(syslog=lambda s: None)
        for _ in range(5):
            self.d.restart_cinnamon("<Control><Alt>Escape", None)
        self.assertNotIn(["/usr/bin/nemo", "-n"], self.zagoni)

    def test_napaka_vezave_v_syslog_kot_besedilo(self):
        # Pregled agy 1.0.142: syslog.syslog(izjema) v Pythonu 3 sprozi TypeError in demon pade.
        zapisi = []
        self.m.syslog = types.SimpleNamespace(syslog=lambda s: (self.assertIsInstance(s, str), zapisi.append(s)))
        def napaka(*a):
            raise RuntimeError("vezava")
        self.m.Keybinder = types.SimpleNamespace(unbind=napaka, bind=napaka)
        self.d.bindings = ["<Control><Alt>Escape"]
        self.d.settings = types.SimpleNamespace(get_strv=lambda k: ["<Control><Alt>Escape"])
        self.d.apply_bindings()
        self.assertEqual(len(zapisi), 2)


class SafeerCinnamon(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.o = test_delovna.TestTemaCinnamon._okolje(test_delovna.TestTemaCinnamon(), self.tmp.name)
        self.pot = os.path.join(self.o["dom"], PREGLASITEV)
        self.demon = os.path.join(self.o["koren"], "usr", "lib", "safeer-cinnamon", "varen-ponovni-zagon")
        os.makedirs(os.path.dirname(self.demon))
        with open(self.demon, "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(self.demon, 0o755)

    def tearDown(self):
        self.tmp.cleanup()

    def _ukaz(self, *argumenti):
        subprocess.run(["bash", os.path.join(TEMA, "safeer-cinnamon"), *argumenti], env=self.o["env"], check=True,
                       capture_output=True, text=True)

    def _vsebina(self):
        with open(self.pot) as f:
            return f.read()

    def test_vklop_doda_preglasitev_z_rezervo(self):
        self._ukaz("--profil", "videz")
        v = self._vsebina()
        self.assertIn("X-Safeer-Cinnamon=varen-ponovni-zagon", v)
        self.assertIn(self.demon, v)
        # Ce paket nasega demona ne vsebuje vec ali ta ob zagonu pade, se zazene Mintov.
        self.assertIn("exec /usr/bin/cinnamon-killer-daemon", v)
        self.assertIn("NoDisplay=true", v)

    @unittest.skipUnless(shutil.which("desktop-file-validate"), "ni desktop-file-validate")
    def test_preglasitev_je_veljavna(self):
        self._ukaz("--profil", "videz")
        r = subprocess.run(["desktop-file-validate", self.pot], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_izklop_odstrani_preglasitev(self):
        self._ukaz("--profil", "videz")
        self._ukaz("--izklopi")
        self.assertFalse(os.path.exists(self.pot))

    def test_tuje_preglasitve_ne_prepise_in_ne_odstrani(self):
        os.makedirs(os.path.dirname(self.pot))
        with open(self.pot, "w") as f:
            f.write("[Desktop Entry]\nName=Moj\nExec=moj-demon\n")
        self._ukaz("--profil", "videz")
        self.assertIn("Exec=moj-demon", self._vsebina())
        self._ukaz("--izklopi")
        self.assertIn("Exec=moj-demon", self._vsebina())

    def test_simbolne_povezave_ne_prepise(self):
        # Pregled agy 1.0.142: pokvarjeno simbolno povezavo je [ -e ] spregledal in mv jo je prepisal.
        os.makedirs(os.path.dirname(self.pot))
        os.symlink(os.path.join(self.tmp.name, "ne-obstaja.desktop"), self.pot)
        self._ukaz("--profil", "videz")
        self.assertTrue(os.path.islink(self.pot))

    def test_brez_demona_v_paketu_nic(self):
        os.remove(self.demon)
        self._ukaz("--profil", "videz")
        self.assertFalse(os.path.exists(self.pot))

    def test_paket_namesti_demon(self):
        with open(os.path.join(KOREN, "packaging", "install_cinnamon_payload.sh")) as f:
            self.assertIn('"$T/varen-ponovni-zagon" "$ROOT/usr/lib/safeer-cinnamon/varen-ponovni-zagon"', f.read())


if __name__ == "__main__":
    unittest.main()
