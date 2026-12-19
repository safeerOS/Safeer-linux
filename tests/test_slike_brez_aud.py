"""Delitev toka na slike brez AUD (core/link_zaslon._slike).

wf-recorder s kodirnikom VAAPI ob `-p aud=1` izpusti vse nekljucne slike (izmerjeno 18. 12. 2026, iHD 24.1.0,
wf-recorder 0.4.1): zato AUD tam ne dodajamo in _slike meje najde sam iz enot NAL. Prej je delil samo po AUD in
telefon (razmik kljucnih slik 10 s) je pri programih na locenem zaslonu dobil eno sliko na 10 s - crn zaslon."""
import os
import shutil
import tempfile
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest import mock  # noqa: E402

from core import link_sway, link_zaslon  # noqa: E402

Z = b"\x00\x00\x00\x01"
HEVC_AUD = Z + b"\x46\x01\x50"
HEVC_IDR = Z + b"\x40\x01\x0c\x01" + Z + b"\x42\x01\x01\x01" + Z + b"\x44\x01\xc1\x72" + Z + b"\x26\x01\xaf\x10\x20"
HEVC_P = Z + b"\x02\x01\xd0\x33\x44"
H264_AUD = Z + b"\x09\xf0"
H264_IDR = Z + b"\x67\x64\x00\x28" + Z + b"\x68\xee\x3c\x80" + Z + b"\x65\x88\x84\x00"
H264_P = Z + b"\x41\x9a\x02\x10"


class _Bralnik:
    def __init__(self, kosi):
        self._kosi = list(kosi)

    def read(self, _kos):
        return self._kosi.pop(0) if self._kosi else b""


def _vse(podatki, kodek, kos=4096):
    kosi = [podatki[i:i + kos] for i in range(0, len(podatki), kos)]
    return list(link_zaslon._slike(_Bralnik(kosi), kos, kodek, None))


class BrezAud(unittest.TestCase):
    def _brez_aud(self, kodek, aud, idr, p):
        tok = aud + idr + p + p + p           # AUD samo pred kljucno sliko, kot ga da VAAPI
        for kos in (4096, 1, 3):              # tudi zacetna koda in glava NAL razdeljeni med kosa
            slike = _vse(tok, kodek, kos)
            self.assertEqual([s for s, _ in slike], [aud + idr, aud + p, aud + p, aud + p], kos)
            self.assertEqual([k for _, k in slike], [True, False, False, False])

    def test_hevc(self):
        self._brez_aud("hevc", HEVC_AUD, HEVC_IDR, HEVC_P)

    def test_h264(self):
        self._brez_aud("h264", H264_AUD, H264_IDR, H264_P)

    def test_slika_takoj_ob_naslednji(self):
        # Slika gre naprej, ko se zacne naslednja - ne sele ob naslednji kljucni sliki ali koncu toka.
        it = link_zaslon._slike(_Bralnik([HEVC_AUD + HEVC_IDR + HEVC_P, HEVC_P, HEVC_P]), 4096, "hevc", None)
        self.assertEqual(next(it)[0], HEVC_AUD + HEVC_IDR)
        self.assertEqual(next(it)[0], HEVC_AUD + HEVC_P)


class BrezAudRobovi(unittest.TestCase):
    def test_tok_brez_enega_aud(self):
        # Surovi VAAPI brez aud=1: niti ene oznake; slika iz dveh rezin (druga z bitom prve rezine 0) ostane skupaj.
        p2 = H264_P + b"\x00\x00\x01\x41\x1a\x02"          # trobajtna zacetna koda, nadaljnja rezina
        tok = H264_IDR + p2 + H264_P
        for kos in (4096, 1, 2):
            self.assertEqual([s for s, _ in _vse(tok, "h264", kos)],
                             [H264_AUD + H264_IDR, H264_AUD + p2, H264_AUD + H264_P], kos)

    def test_hevc_slika_iz_dveh_rezin(self):
        p2 = HEVC_P + b"\x00\x00\x01\x02\x01\x50\x11"     # nadaljnja rezina: first_slice_segment_in_pic_flag 0
        self.assertEqual([s for s, _ in _vse(HEVC_IDR + p2 + HEVC_P, "hevc", 3)],
                         [HEVC_AUD + HEVC_IDR, HEVC_AUD + p2, HEVC_AUD + HEVC_P])

    def test_prekinitev_zavrze_nedokoncano_sliko(self):
        class Bralnik(_Bralnik):
            prekinitev = 0

            def read(self, kos):
                podatki = super().read(kos)
                if podatki == b"PREKINI":
                    Bralnik.prekinitev += 1
                    return HEVC_IDR
                return podatki
        # Stari proces konca sredi slike P: njen zacetek se zavrze, nov tok se razdeli od zacetka.
        kosi = [HEVC_IDR + HEVC_P, HEVC_P[:5], b"PREKINI", HEVC_P]
        slike = [s for s, _ in link_zaslon._slike(Bralnik(kosi), 4096, "hevc", None)]
        self.assertEqual(slike, [HEVC_AUD + HEVC_IDR, HEVC_AUD + HEVC_IDR, HEVC_AUD + HEVC_P])


class ZAud(unittest.TestCase):
    def test_enako_kot_prej(self):
        # Tok z AUD pred vsako sliko (pot ffmpeg + bsf) ostane bajtno enak.
        for kodek, aud, idr, p in (("hevc", HEVC_AUD, HEVC_IDR, HEVC_P), ("h264", H264_AUD, H264_IDR, H264_P)):
            slike = [aud + idr, aud + p, aud + p]
            for kos in (4096, 1, 5):
                self.assertEqual([s for s, _ in _vse(b"".join(slike), kodek, kos)], slike, (kodek, kos))


class UkazWfRecorder(unittest.TestCase):
    def test_vaapi_brez_aud(self):
        self.assertNotIn("aud=1", link_zaslon._meje_slik(["wf-recorder", "-c", "hevc_vaapi", "-p", "g=600"], "hevc"))
        self.assertNotIn("aud=1", link_zaslon._meje_slik(["wf-recorder", "-c", "h264_vaapi"], "h264"))

    def test_procesor_z_aud(self):
        self.assertIn("aud=1", link_zaslon._meje_slik(["wf-recorder", "-c", "libx264", "-p", "g=600"], "h264"))

    def test_kodirnik_samo_za_c(self):
        # VAAPI se prepozna po kodirniku za -c, ne po kateremkoli argumentu (Grok, 18. 12. 2026).
        self.assertIn("aud=1", link_zaslon._meje_slik(
            ["wf-recorder", "-o", "IZHOD_vaapi", "-c", "libx264", "-p", "g=60"], "h264"))

    def test_star_wf_recorder_brez_p(self):
        # wf-recorder brez --codec-param (ukaz brez -p) zastavice -p ne pozna: zajem bi padel (ecc, 18. 12. 2026).
        self.assertNotIn("-p", link_zaslon._meje_slik(["wf-recorder", "-c", "libx264"], "h264"))

    def test_ukaz_drugega_zaslona(self):
        # Pravi ukaz iz link_sway.DrugiZaslon.ukaz_zajema za VAAPI, procesor in zicni LAN (libx264rgb).
        drugi = object.__new__(link_sway.DrugiZaslon)
        zmoznosti = {"muxer": True, "no_damage": True, "codec_param": True, "framerate": True}
        with mock.patch.object(link_sway, "wf_zmoznosti", return_value=zmoznosti), \
                mock.patch.object(link_sway, "va_gonilnik", return_value="iHD"):
            for gpu, kodek, aud in (("/dev/dri/renderD128", "hevc", False), ("/dev/dri/renderD128", "h264", False),
                                    (None, "h264", True), ("/dev/dri/renderD128", "h264rgb", True)):
                with mock.patch.object(link_sway.DrugiZaslon, "graficna", return_value=gpu):
                    ukaz = link_zaslon._meje_slik(drugi.ukaz_zajema(60, 24, "8M", kodek=kodek, gop=600), kodek)
                self.assertEqual("aud=1" in ukaz, aud, (gpu, kodek, ukaz))

    def test_i965_kodira_procesor(self):
        # Intel i965 (Haswell, 19. 12. 2026): h264_vaapi brez aud=1 na locenem zaslonu odda vsako drugo sliko crno.
        drugi = object.__new__(link_sway.DrugiZaslon)
        zmoznosti = {"muxer": True, "no_damage": True, "codec_param": True, "framerate": True}
        with mock.patch.object(link_sway, "wf_zmoznosti", return_value=zmoznosti), \
                mock.patch.object(link_sway.DrugiZaslon, "graficna", return_value="/dev/dri/renderD128"):
            for gonilnik, vaapi in (("i965", False), ("iHD", True), ("", True)):
                with mock.patch.object(link_sway, "va_gonilnik", return_value=gonilnik):
                    ukaz = link_zaslon._meje_slik(drugi.ukaz_zajema(60, 24, "8M", kodek="hevc", gop=600), "h264")
                    self.assertEqual(drugi.kodirna(), "/dev/dri/renderD128" if vaapi else None)
                self.assertEqual(any(str(a).endswith("_vaapi") for a in ukaz), vaapi, (gonilnik, ukaz))
                self.assertEqual("libx264" in ukaz, not vaapi, (gonilnik, ukaz))
                self.assertEqual("aud=1" in ukaz, not vaapi, (gonilnik, ukaz))   # libx264: meje slik z AUD

    def _sysfs(self, proizvajalec, oznaka):
        mapa = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, mapa)
        os.makedirs(os.path.join(mapa, "renderD128", "device"))
        for ime, vrednost in (("vendor", proizvajalec), ("device", oznaka)):
            with open(os.path.join(mapa, "renderD128", "device", ime), "w") as f:
                f.write(vrednost + "\n")
        return mapa

    def _gonilnik(self, sysfs, which="/usr/bin/vainfo", **run):
        link_sway._VA_GONILNIK.clear()
        self.addCleanup(link_sway._VA_GONILNIK.clear)
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch.object(link_sway, "_SYS_DRM", sysfs), \
                mock.patch.object(link_sway.shutil, "which", return_value=which), \
                mock.patch.object(link_sway.subprocess, "run", **run) as klic:
            os.environ.pop("LIBVA_DRIVER_NAME", None)
            return link_sway.va_gonilnik("/dev/dri/renderD128"), klic

    def test_va_gonilnik_iz_vainfo(self):
        nov = self._sysfs("0x8086", "0x9a49")      # Tiger Lake: po PCI ni i965
        for vrstica, pricakovano in (("Intel i965 driver for Intel(R) Haswell Desktop - 2.4.1", "i965"),
                                     ("Intel iHD driver for Intel(R) Gen Graphics - 24.1.0 ()", "iHD"),
                                     ("Mesa Gallium driver 24.0.9", "")):
            izid, klic = self._gonilnik(nov, return_value=mock.Mock(
                returncode=0, stdout="libva info: x\nvainfo: Driver version: %s\n" % vrstica))
            self.assertEqual(izid, pricakovano, vrstica)
            self.assertEqual(klic.call_args[0][0], ["/usr/bin/vainfo", "--display", "drm", "--device",
                                                     "/dev/dri/renderD128"])
        with mock.patch.dict(os.environ, {"LIBVA_DRIVER_NAME": "i965"}):
            self.assertEqual(link_sway.va_gonilnik("/dev/dri/renderD128"), "i965")

    def test_va_gonilnik_brez_odgovora_po_pci(self):
        # vainfo manjka, konca z 1 (izpis je takrat nezanesljiv) ali poteče: odloci oznaka PCI (Grok, 19. 12. 2026).
        haswell, nov, amd = self._sysfs("0x8086", "0x0412"), self._sysfs("0x8086", "0x9a49"), self._sysfs("0x1002", "0x0412")
        i965 = mock.Mock(returncode=1, stdout="vainfo: Driver version: Intel iHD driver\n")
        for nacin in ({"which": None, "return_value": i965}, {"return_value": i965},
                      {"side_effect": link_sway.subprocess.TimeoutExpired("vainfo", 10)}):
            for sysfs, pricakovano in ((haswell, "i965"), (nov, ""), (amd, ""), ("/ni/take/mape", "")):
                izid, _ = self._gonilnik(sysfs, **nacin)
                self.assertEqual(izid, pricakovano, (nacin, sysfs))
        # Meje razponov: Haswell ULT 0x0a2e da, Apollo Lake 0x0a84 (iHD) in Broadwell 0x1616 ne.
        for oznaka, pricakovano in (("0x0a2e", "i965"), ("0x0a84", ""), ("0x0166", "i965"), ("0x0d26", "i965"),
                                    ("0x0f31", "i965"), ("0x1616", ""), ("0x0433", ""),
                                    ("0x22b0", "i965"), ("0x22b4", "")):
            izid, _ = self._gonilnik(self._sysfs("0x8086", oznaka), which=None)
            self.assertEqual(izid, pricakovano, oznaka)
        # Izid velja za ves proces: drugi klic ne pozene vainfo znova (zajem in izbira kodeka dobita isto).
        izid, klic = self._gonilnik(haswell, side_effect=link_sway.subprocess.TimeoutExpired("vainfo", 10))
        with mock.patch.object(link_sway.subprocess, "run", side_effect=AssertionError("vainfo znova")), \
                mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("LIBVA_DRIVER_NAME", None)
            self.assertEqual(link_sway.va_gonilnik("/dev/dri/renderD128"), izid)

    def test_va_gonilnik_socasno(self):
        # Druga nit med tekom vainfo ne sme dobiti drugega izida in vainfo ne tece dvakrat.
        link_sway._VA_GONILNIK.clear()
        self.addCleanup(link_sway._VA_GONILNIK.clear)
        tece, izidi = threading.Event(), []

        def pocasi(*a, **k):
            tece.set()
            time.sleep(0.3)
            return mock.Mock(returncode=0,
                             stdout="vainfo: Driver version: Intel i965 driver for Intel(R) Haswell Desktop - 2.4.1")

        with mock.patch.object(link_sway.shutil, "which", return_value="/usr/bin/vainfo"), \
                mock.patch.object(link_sway.subprocess, "run", side_effect=pocasi) as klic, \
                mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("LIBVA_DRIVER_NAME", None)
            prva = threading.Thread(target=lambda: izidi.append(link_sway.va_gonilnik("/dev/dri/renderD128")))
            prva.start()
            tece.wait(2)
            izidi.append(link_sway.va_gonilnik("/dev/dri/renderD128"))
            prva.join(2)
        self.assertEqual(izidi, ["i965", "i965"])
        self.assertEqual(klic.call_count, 1)

    def test_ffmpeg_ze_ima_bsf(self):
        u = ["ffmpeg", "-c:v", "h264_vaapi", "-bsf:v", "h264_metadata=aud=insert", "-f", "h264", "-"]
        self.assertEqual(link_zaslon._meje_slik(u, "h264"), u)

    def test_ffmpeg_bsf(self):
        u = link_zaslon._meje_slik(["ffmpeg", "-c:v", "hevc_vaapi", "-f", "hevc", "-"], "hevc")
        self.assertEqual(u[-3:-1], ["-bsf:v", "hevc_metadata=aud=insert"])


if __name__ == "__main__":
    unittest.main()
