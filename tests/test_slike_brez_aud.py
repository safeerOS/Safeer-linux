"""Delitev toka na slike brez AUD (core/link_zaslon._slike).

wf-recorder s kodirnikom VAAPI ob `-p aud=1` izpusti vse nekljucne slike (izmerjeno 18. 12. 2026, iHD 24.1.0,
wf-recorder 0.4.1): zato AUD tam ne dodajamo in _slike meje najde sam iz enot NAL. Prej je delil samo po AUD in
telefon (razmik kljucnih slik 10 s) je pri programih na locenem zaslonu dobil eno sliko na 10 s - crn zaslon."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import link_zaslon  # noqa: E402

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

    def test_ffmpeg_bsf(self):
        u = link_zaslon._meje_slik(["ffmpeg", "-c:v", "hevc_vaapi", "-f", "hevc", "-"], "hevc")
        self.assertEqual(u[-3:-1], ["-bsf:v", "hevc_metadata=aud=insert"])


if __name__ == "__main__":
    unittest.main()
