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

    def test_slaba_glava_zapre_tls(self):
        g = link_gledalec.Gledalec("192.0.2.10", SEJA)
        surova, varna = mock.Mock(), mock.Mock()
        with mock.patch.object(g, "_odpri", return_value=(surova, varna)), \
                mock.patch.object(g, "_vrstica", return_value=b"ni json"):
            with self.assertRaises(ValueError):
                g.povezi()
        varna.close.assert_called_once()


def _control():
    c = types.SimpleNamespace(_oddaljeni_gledalec=None, _zaslon_zaklepi={}, _seje_rod={}, _zaslon_zahteva=0,
                              _zaslon_stanje=threading.Lock(), _nova_oddaljena_seja=mock.Mock(),
                              _ustavi_oddaljeno_sejo=mock.Mock(), _odpri_oddaljeni_gledalec=mock.Mock())
    for ime in ("_zaklep_zaslona", "_ustavi_ce_velja", "upravljaj_racunalnik"):
        setattr(c, ime, types.MethodType(getattr(safeer_control.SafeerControl, ime), c))
    return c


def _okno():
    okno = mock.MagicMock()
    okno.zaprto = False
    okno._ponovi_rod = 0
    okno._ponovi_zaklep = threading.Lock()
    return okno


class TekmeOkna(unittest.TestCase):
    def test_zaprto_med_povezovanjem_ne_pusti_zvoka(self):
        okno = _okno()
        zaprt = []

        class _Gledalec:
            def __init__(self, *_a, **_k):
                pass

            def povezi(self):
                okno.zaprto = True                  # uporabnik zapre okno med povezovanjem
                return types.SimpleNamespace(sirina=1, visina=1, podatki={})

            def okvirji(self):
                return iter(())

            def zapri(self):
                zaprt.append(1)

        with mock.patch.object(safeer_control, "Gledalec", _Gledalec), \
                mock.patch.object(safeer_control.threading, "Thread") as nit, \
                mock.patch.object(safeer_control.GLib, "idle_add") as idle:
            safeer_control.OddaljeniGledalec._zacni(okno, {"naslov": "192.0.2.10", "seja": {}})
            nit.call_args.kwargs["target"]()
        okno._pripravi_zvok.assert_not_called()
        idle.assert_not_called()
        self.assertEqual(zaprt, [1])

    def test_povezano_po_zaprtju_ne_naredi_nic(self):
        okno = _okno()
        okno.zaprto = True
        self.assertFalse(safeer_control.OddaljeniGledalec._povezano(okno))
        okno.dogodki.grab_focus.assert_not_called()

    def test_starejse_ponovi_ne_prepise_novejsega(self):
        okno = _okno()
        okno.control._nova_oddaljena_seja.return_value = {"ok": True}
        delavci, klici = [], []
        with mock.patch.object(safeer_control.threading, "Thread") as nit, \
                mock.patch.object(safeer_control.GLib, "idle_add", side_effect=lambda f, *a: klici.append((f, a))):
            for _ in range(2):
                safeer_control.OddaljeniGledalec._ponovi(okno)
                delavci.append(nit.call_args.kwargs["target"])
            delavci[1]()
            delavci[0]()                            # starejsa nit konca zadnja
        for f, a in klici:
            f(*a)
        self.assertEqual(okno.control._nova_oddaljena_seja.call_count, 1)
        self.assertEqual(okno._zacni.call_count, 1)

    def test_neveljavna_glava_ne_pusti_vticnice(self):
        g = link_gledalec.Gledalec("192.0.2.10", SEJA)
        surova, varna = mock.Mock(), mock.Mock()
        with mock.patch.object(g, "_odpri", return_value=(surova, varna)), \
                mock.patch.object(g, "_vrstica", return_value=json.dumps({"w": None}).encode()), \
                mock.patch.object(link_gledalec.link_vticnik, "zavaruj", side_effect=lambda v: v):
            with self.assertRaises(TypeError):
                g.povezi()
        self.assertIsNone(g.vticnica)

    def test_zamenjava_seje_ne_izgubi_novega_zvoka(self):
        okno = _okno()
        okno.zvocna_cev = None
        okno._pretok_zaklep = threading.Lock()
        prvi, drugi, nova_cev = mock.Mock(), mock.Mock(), mock.Mock()
        okno.gledalec = prvi

        def ustavi():
            safeer_control.OddaljeniGledalec._ustavi_pretok(okno)
            okno.gledalec, okno.zvocna_cev = drugi, nova_cev
        nit = threading.Thread(target=ustavi)

        stara = mock.Mock()
        okno.Gst.parse_launch.return_value = stara

        class _Zaklep:
            def __init__(self):
                self.z, self.prvic = threading.Lock(), True
            def __enter__(self):
                self.z.acquire()
                if self.prvic:                 # zamenjava pride, ko delovna nit ze drzi zaklep
                    self.prvic = False
                    nit.start()
            def __exit__(self, *_a):
                self.z.release()

        okno._pretok_zaklep = _Zaklep()
        with mock.patch.object(safeer_control, "niz_zvoka", return_value="x"):
            safeer_control.OddaljeniGledalec._pripravi_zvok(okno, {}, prvi)
        nit.join(5)
        self.assertIs(okno.zvocna_cev, nova_cev)
        nova_cev.set_state.assert_not_called()

    def test_povezano_stare_seje_ne_skrije_stanja(self):
        okno = _okno()
        okno.gledalec = object()
        self.assertFalse(safeer_control.OddaljeniGledalec._povezano(okno, object()))
        okno.stanje.set_visible.assert_not_called()

    def test_zaprto_okno_ne_odpre_nove_seje(self):
        okno = _okno()
        with mock.patch.object(safeer_control.threading, "Thread") as nit:
            safeer_control.OddaljeniGledalec._ponovi(okno)
        okno.zaprto = True
        nit.call_args.kwargs["target"]()
        okno.control._nova_oddaljena_seja.assert_not_called()

    def test_zaprto_med_novo_sejo_jo_ustavi(self):
        okno = _okno()

        def seja(_id):
            okno.zaprto = True
            return {"ok": True}
        okno.control._nova_oddaljena_seja.side_effect = seja
        with mock.patch.object(safeer_control.threading, "Thread") as nit, \
                mock.patch.object(safeer_control.GLib, "idle_add") as idle:
            safeer_control.OddaljeniGledalec._ponovi(okno)
            nit.call_args.kwargs["target"]()
        okno.control._ustavi_oddaljeno_sejo.assert_called_once_with(okno.id_naprave)
        idle.assert_not_called()

    def test_zaprto_med_screen_stop_ne_poslje_start(self):
        okno = _okno()
        okno.control.link.ukaz_pocakaj.side_effect = lambda *a, **k: setattr(okno, "zaprto", True)
        with mock.patch.object(safeer_control.threading, "Thread") as nit:
            safeer_control.OddaljeniGledalec._ponovi(okno)
            nit.call_args.kwargs["target"]()
        okno.control._nova_oddaljena_seja.assert_not_called()

    def test_napaka_stare_seje_ne_prepise_vmesnika(self):
        okno = _okno()
        okno.gledalec = None
        safeer_control.OddaljeniGledalec._pokazi_napako(okno, "stara", True, mock.Mock())
        okno.napis.set_text.assert_not_called()
        okno.obnova.naslednji.assert_not_called()

    def test_kazalec_stare_seje_ne_velja(self):
        okno = _okno()
        okno.gledalec = None
        safeer_control.OddaljeniGledalec._nastavi_kazalec(okno, {"viden": False}, mock.Mock())
        okno.dogodki.set_cursor.assert_not_called()

    def test_zakasnjen_stop_ne_konca_nove_seje(self):
        c = _control()
        c._seje_rod["a"] = 2
        c._ustavi_ce_velja("a", 1)
        c._ustavi_oddaljeno_sejo.assert_not_called()
        c._ustavi_ce_velja("a", 2)
        c._ustavi_oddaljeno_sejo.assert_called_once_with("a")

    def test_ista_naprava_pocaka_druga_ne(self):
        c = _control()
        c._nova_oddaljena_seja.return_value = {"ok": False}
        c._zaklep_zaslona("a").acquire()           # stara nit »Povezi znova« za a se dela
        c.upravljaj_racunalnik("b")
        c._nova_oddaljena_seja.assert_called_once_with("b")
        nit = threading.Thread(target=c.upravljaj_racunalnik, args=("a",), daemon=True)
        nit.start()
        nit.join(0.3)
        self.assertEqual(c._nova_oddaljena_seja.call_count, 1)
        c._zaklep_zaslona("a").release()
        nit.join(5)
        self.assertEqual(c._nova_oddaljena_seja.call_count, 2)

    def test_velja_samo_zadnja_izbira(self):
        c = _control()

        def seja(naprava):
            if naprava == "a":
                c.upravljaj_racunalnik("b")      # drugi klik, medtem ko a se odpira
            return {"ok": True}
        c._nova_oddaljena_seja.side_effect = seja
        with mock.patch.object(safeer_control.GLib, "idle_add") as idle:
            c.upravljaj_racunalnik("a")
        self.assertEqual([k.args[1] for k in idle.call_args_list], ["b"])
        c._ustavi_oddaljeno_sejo.assert_called_once_with("a")


if __name__ == "__main__":
    unittest.main()
