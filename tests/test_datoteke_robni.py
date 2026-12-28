"""Robni primeri kopiranja, premika in Smeti (najdbe pregledov 1.0.150, ki so bile do dvajsetega kroga odprte)."""
import errno
import hashlib
import os
import stat
import random
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

from core import (link_deljenje, link_nadaljuj, link_pretvorba, link_teamwork, link_urejanje, os_github_programi,
                  os_predogled, os_pretvorba_datotek, os_sporocila, os_torrent)
from core import os_datoteke as D

KOS = 1 << 20


def odtis(pot):
    with open(pot, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class Osnova(unittest.TestCase):
    def setUp(self):
        self.dom = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dom, True)
        self.a, self.b = os.path.join(self.dom, "a"), os.path.join(self.dom, "b")
        os.mkdir(self.a)
        os.mkdir(self.b)

    def redka(self, ime, velikost, kosi):
        """Datoteka z luknjami; [kosi]: (odmik, bajti)."""
        pot = os.path.join(self.a, ime)
        with open(pot, "wb") as f:
            for odmik, podatki in kosi:
                f.seek(odmik)
                f.write(podatki)
            f.truncate(velikost)
            f.flush()
            os.fsync(f.fileno())
        return pot


class TestRedkeDatoteke(Osnova):
    def _drug_disk(self):
        if not os.path.isdir("/dev/shm") or os.stat("/dev/shm").st_dev == os.stat(self.dom).st_dev:
            self.skipTest("ni drugega diska")
        m = tempfile.mkdtemp(dir="/dev/shm")
        self.addCleanup(shutil.rmtree, m, True)
        return m

    def test_nakljucne_luknje_ista_vsebina_na_istem_in_drugem_disku(self):
        """Premik na drug disk izvirnik izbrise: vsebina kopije mora biti enaka pri vsaki razporeditvi lukenj."""
        nakljucje = random.Random(150)
        cilji = [self.b, self._drug_disk()]
        for i in range(60):
            velikost = nakljucje.choice([4096, KOS - 1, KOS, KOS + 1, 3 * KOS + 777, nakljucje.randrange(1, 5 * KOS)])
            kosi = []
            for _ in range(nakljucje.randrange(0, 5)):
                odmik = nakljucje.randrange(velikost)
                kosi.append((odmik, nakljucje.randbytes(min(velikost - odmik, nakljucje.choice([1, 100, 4096, 70000])))))
            vir = self.redka("r%d" % i, velikost, kosi)
            prej = odtis(vir)
            for cilj in cilji:
                with self.subTest(i=i, cilj=cilj):
                    r = D.prilepi([vir], cilj)
                    self.assertEqual(r["napake"], [])
                    self.assertEqual((os.path.getsize(r["narejeno"][0]), odtis(r["narejeno"][0])), (velikost, prej))
            r = D.prilepi([vir], cilji[1], premakni=True)
            self.assertEqual((r["napake"], odtis(r["narejeno"][0]), os.path.exists(vir)), ([], prej, False))

    def test_kopija_ostane_redka(self):
        vir = self.redka("disk.img", 64 * KOS, [(0, b"glava"), (40 * KOS + 5, b"sredina")])
        if os.stat(vir).st_blocks * 512 > KOS:
            self.skipTest("disk lukenj ne zna")
        kopija = D.prilepi([vir], self.b)["narejeno"][0]
        self.assertEqual(odtis(kopija), odtis(vir))
        self.assertLess(os.stat(kopija).st_blocks * 512, KOS)

    def test_disk_ki_ne_zna_pisati_z_odmikom_dobi_polno_kopijo(self):
        vir = self.redka("disk.img", 3 * KOS, [(2 * KOS, b"konec")])
        with mock.patch.object(D.os, "pwrite", side_effect=OSError(errno.EOPNOTSUPP, "ni podprto")):
            r = D.prilepi([vir], self.b)
        self.assertEqual((r["napake"], odtis(r["narejeno"][0])), ([], odtis(vir)))

    def test_za_luknje_ni_treba_prostora(self):
        vir = self.redka("disk.img", 64 * KOS, [(0, b"glava")])
        if os.stat(vir).st_blocks * 512 > KOS:
            self.skipTest("disk lukenj ne zna")
        with mock.patch.object(D.shutil, "disk_usage", return_value=mock.Mock(total=99 * KOS, free=2 * KOS)):
            self.assertEqual(D.prilepi([vir], self.b)["napake"], [])


    def test_disk_brez_lukenj_potrebuje_vso_velikost(self):
        vir = self.redka("disk.img", 64 * KOS, [(0, b"glava")])
        with mock.patch.object(D.shutil, "disk_usage", return_value=mock.Mock(total=99 * KOS, free=2 * KOS)), \
                mock.patch.object(D, "_zna_luknje", return_value=False):
            self.assertEqual([n["napaka"] for n in D.prilepi([vir], self.b)["napake"]], ["ni_prostora"])


class TestKopijaBrezProstora(Osnova):
    """btrfs in xfs podatke na istem disku samo delita (FICLONE): poln disk kopije ne ustavi."""

    def setUp(self):
        super().setUp()
        self.vir = self.redka("film.mkv", 3 * KOS, [(0, os.urandom(3 * KOS))])
        self.poln = mock.patch.object(D.shutil, "disk_usage", return_value=mock.Mock(total=99 * KOS, free=KOS))

    def test_disk_ki_deli_podatke_dovoli_kopijo(self):
        def deli(do, ukaz, od):
            if ukaz == 0x80086601:                  # vprasanje po oznakah datoteke: brez posebnosti
                return 0
            self.assertEqual(ukaz, 0x40049409)
            with open("/proc/self/fd/%d" % od, "rb") as f:
                os.pwrite(do, f.read(), 0)
            return 0
        with self.poln, mock.patch.object(D.fcntl, "ioctl", side_effect=deli):
            r = D.prilepi([self.vir], self.b)
        self.assertEqual((r["napake"], odtis(r["narejeno"][0])), ([], odtis(self.vir)))
        self.assertEqual(os.listdir(self.b), ["film.mkv"])

    def test_datoteka_brez_enega_zapisanega_bloka_ne_potrebuje_prostora(self):
        """Sama luknja (npr. sveza slika diska): na disku, ki luknje pozna, kopija ne zasede nic."""
        prazna = self.redka("slika.img", 64 * KOS, [])
        if os.stat(prazna).st_blocks or not D._zna_luknje(self.b):
            self.skipTest("disk lukenj ne pozna")
        with self.poln, mock.patch.object(D.fcntl, "ioctl", side_effect=OSError(errno.EOPNOTSUPP, "ni podprto")):
            r = D.prilepi([prazna], self.b)
        self.assertEqual((r["napake"], os.listdir(self.b)), ([], ["slika.img"]))

    def test_delitev_podatkov_se_preveri_za_vsak_disk_v_mapi(self):
        """V mapi je priklopljen drug disk: njegove datoteke prostor potrebujejo, cetudi ga prva datoteka ne."""
        os.mkdir(os.path.join(self.a, "album"))
        self.redka("album/a", KOS, [(0, os.urandom(KOS))])
        os.mkdir(os.path.join(self.a, "album", "usb"))
        self.redka("album/usb/b", 2 * KOS, [(0, os.urandom(2 * KOS))])
        pravi = os.lstat

        def lstat(pot, *a, **k):
            st = pravi(pot, *a, **k)
            if os.sep + "usb" + os.sep not in str(pot):
                return st
            return mock.Mock(st_dev=st.st_dev + 1, st_mode=st.st_mode, st_size=st.st_size, st_blocks=st.st_blocks)
        with mock.patch.object(D.os, "lstat", side_effect=lstat), \
                mock.patch.object(D, "_deli_datoteko", side_effect=lambda pot, cilj: "usb" not in pot):
            self.assertEqual(D._nedeljeni_bajti(os.path.join(self.a, "album"), self.b), 2 * KOS)

    def test_datoteka_ki_podatkov_ne_deli_se_preveri_sama(self):
        """btrfs: datoteka z oznako »brez kopije ob pisanju« (navidezni disk) podatkov ne deli, cetudi jih sosednja."""
        os.mkdir(os.path.join(self.a, "album"))
        self.redka("album/a", KOS, [(0, os.urandom(KOS))])
        self.redka("album/disk.img", 2 * KOS, [(0, os.urandom(2 * KOS))])
        poti = [os.path.join(self.a, "album", ime) for ime in ("a", "disk.img")]
        for vrsta in (poti, poti[::-1]):             # vrstni red na disku ne sme odlocati
            with self.subTest(vrsta[0]), mock.patch.object(D, "_datoteke_drevesa", return_value=vrsta), \
                    mock.patch.object(D, "_brez_kopije_ob_pisanju", side_effect=lambda pot: pot.endswith(".img")), \
                    mock.patch.object(D, "_deli_datoteko", side_effect=lambda pot, cilj: not pot.endswith(".img")):
                self.assertEqual(D._nedeljeni_bajti(os.path.join(self.a, "album"), self.b), 2 * KOS)

    def test_disk_ki_podatkov_ne_deli_kopijo_zavrne(self):
        with self.poln, mock.patch.object(D.fcntl, "ioctl", side_effect=OSError(errno.EOPNOTSUPP, "ni podprto")):
            r = D.prilepi([self.vir], self.b)
        self.assertEqual(([n["napaka"] for n in r["napake"]], os.listdir(self.b)), (["ni_prostora"], []))


class TestPovezaveOstanejo(Osnova):
    def _premakni(self):
        os.mkdir(os.path.join(self.a, "album"))
        self.redka("album/slika", 10, [(0, b"0123456789")])
        os.symlink("slika", os.path.join(self.a, "album", "povezava"))
        pravi = D._preimenuj_brez_prepisa

        def drug_disk(vir, cilj):
            if D.PREDPONA_PRENOSA not in vir:
                raise OSError(errno.EXDEV, "drug disk")
            pravi(vir, cilj)
        with mock.patch.object(D, "_preimenuj_brez_prepisa", side_effect=drug_disk), \
                mock.patch.object(D.os, "symlink", side_effect=PermissionError(1, "ni dovoljeno")):
            return D.prilepi([os.path.join(self.a, "album")], self.b, premakni=True)

    def test_premik_pove_da_disk_povezav_ne_sprejme(self):
        r = self._premakni()
        self.assertEqual(r["napake"], [{"pot": os.path.join(self.a, "album", "povezava"), "napaka": "ni_povezav"}])
        self.assertEqual(os.listdir(os.path.join(self.a, "album")), ["povezava"])

    def test_drug_ostanek_se_pove_posebej(self):
        with mock.patch.object(D, "_izbrisi_mapo", return_value=0):
            r = self._premakni()
        self.assertEqual([n["napaka"] for n in r["napake"]], ["ni_povezav", "ni_dovoljenja"])


class TestOstanekPrekinjenegaKopiranja(Osnova):
    def _ostanek(self, starost, oznaka=None):
        m = os.path.join(self.b, D.PREDPONA_PRENOSA + (D._oznaka_racunalnika() if oznaka is None else oznaka) + "x")
        os.mkdir(m)
        with open(os.path.join(m, "pol"), "w") as f:
            f.write("pol")
        os.utime(m, (time.time() - starost,) * 2)
        return m

    def _pospravi(self):
        """Dva pogleda brez cakanja: kar po drugem ostane, ostane zaradi pravila, ne zato, ker je bil pogled prvi."""
        with mock.patch.object(D, "_MED_POGLEDOMA_S", 0):
            D._pospravi_prekinjene(self.b)
            D._pospravi_prekinjene(self.b)

    def test_na_krajevnem_disku_ga_pobere_naslednje_kopiranje(self):
        m = self._ostanek(120)
        self._pospravi()
        self.assertFalse(os.path.exists(m))

    def test_pobrise_sele_ko_med_dvema_pogledoma_ni_znaka_zivljenja(self):
        """Ura drugega racunalnika je lahko zamaknjena: odloca, ali se je cas mape med pogledoma premaknil, ne njena starost."""
        m = self._ostanek(7200)                              # znova=False: casovnik bi dodal svoj pogled med koraka
        with mock.patch.object(D, "_MED_POGLEDOMA_S", 0):
            D._pospravi_prekinjene(self.b, znova=False)
            self.assertTrue(os.path.exists(m), "prvi pogled samo zapise")
            os.utime(m, (time.time() - 3600,) * 2)           # utrip zivega kopiranja z uro, ki zaostaja
            D._pospravi_prekinjene(self.b, znova=False)
            self.assertTrue(os.path.exists(m))
            D._pospravi_prekinjene(self.b, znova=False)
        self.assertFalse(os.path.exists(m))

    def test_ostanek_se_pospravi_sam_brez_novega_kopiranja(self):
        m = self._ostanek(120)
        with mock.patch.object(D, "_MED_POGLEDOMA_S", 0.05):
            D._pospravi_prekinjene(self.b)
            for _ in range(100):
                if not os.path.exists(m):
                    break
                time.sleep(0.05)
        self.assertFalse(os.path.exists(m))

    def test_mapa_ki_je_sele_nastala_ostane(self):
        """Med ustvarjanjem mape in zaklepom je kratek hip: drugo kopiranje je takrat se zivo."""
        m = self._ostanek(5)
        self._pospravi()
        self.assertTrue(os.path.exists(m))

    def test_zaklenjena_ostane(self):
        m = self._ostanek(120)
        fd = os.open(m, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, fd)
        D.fcntl.flock(fd, D.fcntl.LOCK_EX)
        self._pospravi()
        self.assertTrue(os.path.exists(m))

    def test_prenos_drugega_racunalnika_ostane(self):
        """Isti disk, priklopljen tudi na drugem racunalniku: njegovega zaklepa ne vidimo, prenos pa lahko se tece.
        Pobrisana zacasna mapa bi ob premiku pomenila izgubo obeh izvodov."""
        for oznaka in ("0123456789ab-", ""):
            m = self._ostanek(3600, oznaka)
            self._pospravi()
            self.assertTrue(os.path.exists(m), oznaka)
        with mock.patch.object(D, "_oznaka_racunalnika", return_value=""):
            self._pospravi()
        self.assertTrue(os.path.exists(m))

    def test_tekoce_kopiranje_sproti_potrjuje_da_je_zivo(self):
        """Klon z isto oznako racunalnika nasega zaklepa na deljenem disku ne vidi: ziva zacasna mapa zato nikoli ni stara."""
        self.redka("film", 10, [(0, b"0123456789")])
        pravi, casi = D._kopiraj_drevo, []

        def pocasi(vir, cilj, zacasna):
            os.utime(zacasna, (time.time() - 3600,) * 2)
            for _ in range(100):
                if os.stat(zacasna).st_mtime > time.time() - 60:
                    break
                time.sleep(0.02)
            casi.append(os.stat(zacasna).st_mtime)
            return pravi(vir, cilj, zacasna)
        with mock.patch.object(D, "UTRIP_S", 0.02), mock.patch.object(D, "_kopiraj_drevo", side_effect=pocasi):
            D._kopiraj(os.path.join(self.a, "film"), os.path.join(self.b, "film"))
        self.assertGreater(casi[0], time.time() - 60)
        self.assertEqual(os.listdir(self.b), ["film"])

    def test_premik_ne_izbrise_izvirnika_ce_kopija_ni_cela(self):
        """Tuj program (ali klon) je med premikom pobrisal del kopije: izvirnik mora ostati cel, napaka se pove."""
        os.mkdir(os.path.join(self.a, "album"))
        for ime in ("ena", "dve", "tri"):
            self.redka("album/" + ime, 10, [(0, b"0123456789")])
        os.symlink("ena", os.path.join(self.a, "album", "povezava"))
        pravi, drevo = D._preimenuj_brez_prepisa, D._kopiraj_drevo

        def drug_disk(vir, cilj):
            if D.PREDPONA_PRENOSA not in vir + cilj:
                raise OSError(errno.EXDEV, "drug disk")
            pravi(vir, cilj)
        for zrtev, okrni in (("dve", os.remove), ("povezava", os.remove), ("tri", lambda p: os.truncate(p, 3))):
            def okrnjeno(vir, cilj, zacasna, zrtev=zrtev, okrni=okrni):
                izid = drevo(vir, cilj, zacasna)
                okrni(os.path.join(cilj, zrtev))
                return izid
            with self.subTest(zrtev), mock.patch.object(D, "_preimenuj_brez_prepisa", side_effect=drug_disk), \
                    mock.patch.object(D, "_kopiraj_drevo", side_effect=okrnjeno):
                r = D.prilepi([os.path.join(self.a, "album")], self.b, premakni=True)
            self.assertEqual(sorted(os.listdir(os.path.join(self.a, "album"))), ["dve", "ena", "povezava", "tri"])
            self.assertEqual([n["pot"] for n in r["napake"]], [os.path.join(self.a, "album")])
            with self.subTest(zrtev, kopija=True), mock.patch.object(D, "_kopiraj_drevo", side_effect=okrnjeno):
                r = D.prilepi([os.path.join(self.a, "album")], self.b)
            self.assertEqual(([n["pot"] for n in r["napake"]], r["narejeno"]), ([os.path.join(self.a, "album")], []))
            self.assertEqual(os.listdir(self.b), [], "okrnjena kopija ne ostane pod pravim imenom")

    def test_kar_uporabnik_naredi_v_novi_mapi_med_premikom_ostane(self):
        """Kopija, ki je ze vidna, je uporabnikova: preverba je ne sme vec pobrisati, tudi ce izvirnika ne potrdi."""
        pravi = D._preimenuj_brez_prepisa

        def drug_disk(vir, cilj):
            if D.PREDPONA_PRENOSA not in vir + cilj:
                raise OSError(errno.EXDEV, "drug disk")
            pravi(vir, cilj)
        for skrajsa in (False, True):
            izvor, cilj = os.path.join(self.a, "album%d" % skrajsa), os.path.join(self.b, "album%d" % skrajsa)
            os.mkdir(izvor)
            self.redka(os.path.relpath(os.path.join(izvor, "zapiski.txt"), self.a), 10, [(0, b"0123456789")])
            vidna = []

            def uporabnik(izvor_, kopija, odtisi, cilj=cilj, skrajsa=skrajsa, vidna=vidna):
                vidna.append(os.path.isdir(cilj))
                if vidna[-1]:
                    with open(os.path.join(cilj, "fotografija.jpg"), "w") as f:
                        f.write("nova")
                    if skrajsa:
                        os.truncate(os.path.join(cilj, "zapiski.txt"), 3)
                return D_kopija_cela(izvor_, kopija, odtisi)
            D_kopija_cela = D._kopija_cela
            with self.subTest(skrajsa=skrajsa), mock.patch.object(D, "_preimenuj_brez_prepisa", side_effect=drug_disk), \
                    mock.patch.object(D, "_kopija_cela", side_effect=uporabnik):
                r = D.prilepi([izvor], self.b, premakni=True)
            self.assertIn(True, vidna, "preverba pred brisanjem izvirnika")
            self.assertTrue(os.path.exists(os.path.join(cilj, "fotografija.jpg")), skrajsa)
            self.assertEqual((os.path.exists(os.path.join(izvor, "zapiski.txt")), bool(r["napake"])), (skrajsa, skrajsa))

    def test_zapis_novega_imena_na_disk(self):
        """Disk, ki zapisa mape ne pozna, premika ne ustavi; ob napaki diska izvirnik ostane, vidna mapa ima svoje pravice."""
        pravi, zapis = D._preimenuj_brez_prepisa, os.fsync

        def drug_disk(vir, cilj):
            if D.PREDPONA_PRENOSA not in vir + cilj:
                raise OSError(errno.EXDEV, "drug disk")
            pravi(vir, cilj)
        for koda, ostane in ((errno.EINVAL, False), (errno.EOPNOTSUPP, False), (errno.EIO, True)):
            ime = "album%d" % koda
            os.mkdir(os.path.join(self.a, ime))
            self.redka(ime + "/ena", 10, [(0, b"0123456789")])
            os.chmod(os.path.join(self.a, ime), 0o755)

            def fsync(fd, koda=koda):
                if stat.S_ISDIR(os.fstat(fd).st_mode):
                    raise OSError(koda, os.strerror(koda))
                return zapis(fd)
            with self.subTest(koda), mock.patch.object(D, "_preimenuj_brez_prepisa", side_effect=drug_disk), \
                    mock.patch.object(D.os, "fsync", side_effect=fsync):
                r = D.prilepi([os.path.join(self.a, ime)], self.b, premakni=True)
            self.assertEqual((os.path.exists(os.path.join(self.a, ime)), bool(r["napake"])), (ostane, ostane), koda)
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.b, ime)).st_mode), 0o755, koda)

    def test_premik_v_mapo_brez_pravice_branja(self):
        """V mapo se sme pisati, brati pa ne: zapisa njenih vnosov ne moremo zahtevati, premik vseeno uspe."""
        vir = self.redka("porocilo.txt", 10, [(0, b"0123456789")])
        pravi, odpri = D._preimenuj_brez_prepisa, os.open

        def drug_disk(v, cilj):
            if D.PREDPONA_PRENOSA not in v + cilj:
                raise OSError(errno.EXDEV, "drug disk")
            pravi(v, cilj)

        zavrnjeno = []

        def brez_branja(pot, zastavice, *a, **k):
            if pot == self.b and not zavrnjeno and os.path.exists(os.path.join(self.b, "porocilo.txt")):
                zavrnjeno.append(pot)               # samo odprtje za zapis vnosov, tik po preimenovanju
                raise OSError(errno.EACCES, os.strerror(errno.EACCES), pot)
            return odpri(pot, zastavice, *a, **k)
        with mock.patch.object(D, "_preimenuj_brez_prepisa", side_effect=drug_disk), \
                mock.patch.object(D.os, "open", side_effect=brez_branja):
            r = D.prilepi([vir], self.b, premakni=True)
        self.assertEqual((r["napake"], os.path.exists(vir), os.listdir(self.b)), ([], False, ["porocilo.txt"]))
        self.assertEqual(zavrnjeno, [self.b])

    def test_vir_ki_pove_premajhno_velikost_se_kopira(self):
        vir = self.redka("porocilo.txt", 10, [(0, b"0123456789")])
        pravi = D._kopiraj_drevo

        def vec(v, cilj, zacasna):
            izid = pravi(v, cilj, zacasna)
            with open(cilj, "ab") as f:
                f.write(b"se nekaj")                 # vir (npr. /proc, oblak) je dal vec, kot je napovedal
            return izid
        with mock.patch.object(D, "_kopiraj_drevo", side_effect=vec):
            r = D.prilepi([vir], self.b)
        self.assertEqual((r["napake"], os.listdir(self.b)), ([], ["porocilo.txt"]))

    def test_utrip_deluje_tudi_ce_disk_ne_dovoli_nastaviti_casa(self):
        os.mkdir(os.path.join(self.a, "album"))
        casi, nastavi = [], os.utime

        def pocasi(vir, cilj, zacasna):
            nastavi(zacasna, (time.time() - 500,) * 2)
            time.sleep(0.3)
            casi.append(os.stat(zacasna).st_mtime)
            os.mkdir(cilj)
            return set(), []
        with mock.patch.object(D, "UTRIP_S", 0.05), mock.patch.object(D, "_kopiraj_drevo", side_effect=pocasi), \
                mock.patch.object(D.os, "utime", side_effect=OSError(errno.EPERM, "ni dovoljeno")):
            D._kopiraj(os.path.join(self.a, "album"), os.path.join(self.b, "album"))
        self.assertGreater(casi[0], time.time() - 60)

    def test_kopija_nosi_oznako_racunalnika(self):
        imena, prava = [], D._kopiraj_drevo

        def kopiraj(vir, kopija, zacasna):
            imena.append(os.path.basename(zacasna))
            return prava(vir, kopija, zacasna)
        with mock.patch.object(D, "_kopiraj_drevo", side_effect=kopiraj):
            D.prilepi([self.redka("a", 3, [(0, b"abc")])], self.b)
        self.assertRegex(imena[0], r"^\.safeer-prenos-[0-9a-f]{12}-")


class TestSmeti(Osnova):
    def setUp(self):
        super().setUp()
        self.kos = os.path.join(self.dom, "Trash")
        for m in ("files", "info"):
            os.makedirs(os.path.join(self.kos, m))
        for p in (mock.patch.object(D, "_mapa_smeti", return_value=self.kos),
                  mock.patch("core.gostitelj.podatki_gostitelja", return_value=self.dom)):
            p.start()
            self.addCleanup(p.stop)

    def test_neuspel_premik_v_smeti_ne_pusti_opisa(self):
        vir = self.redka("pismo", 3, [(0, b"abc")])
        with mock.patch.object(link_urejanje.shutil, "move", side_effect=PermissionError(13, "ni dovoljeno")), \
                self.assertRaises(link_urejanje.NapakaUrejanja):
            link_urejanje._v_smeti_rocno(vir)
        self.assertEqual((os.listdir(os.path.join(self.kos, "info")), os.path.exists(vir)), ([], True))

    def test_delni_premik_v_smeti_opis_obdrzi(self):
        """Kar je ze v Smeteh, se brez opisa ne bi dalo obnoviti."""
        vir = self.redka("pismo", 3, [(0, b"abc")])

        def delno(a, b):
            shutil.copyfile(a, b)
            raise PermissionError(13, "ni dovoljeno")
        with mock.patch.object(link_urejanje.shutil, "move", side_effect=delno), \
                self.assertRaises(link_urejanje.NapakaUrejanja):
            link_urejanje._v_smeti_rocno(vir)
        self.assertEqual(os.listdir(os.path.join(self.kos, "info")), ["pismo.trashinfo"])

    @unittest.skipIf(os.getuid() == 0, "root pravic nima omejenih")
    def test_pravice_nadrejene_mape_ob_premiku_med_praznjenjem(self):
        """Podmapo med praznjenjem nekdo obnovi: mapa nad njo, ki je ni mogoce izbrisati, dobi nazaj svoje pravice."""
        vrh = os.path.join(self.kos, "files", "vrh")
        globoka = os.path.join(vrh, "a", "b")
        os.makedirs(globoka)
        for mapa in (globoka, vrh):
            with open(os.path.join(mapa, "x" if mapa == globoka else "tuja"), "w") as f:
                f.write("x")
        os.chmod(vrh, 0o500)
        self.addCleanup(lambda: os.path.isdir(vrh) and os.chmod(vrh, 0o700))
        prava, premaknjeno, pravi_unlink = D._izprazni_mapo, [], os.unlink

        def med_brisanjem(mapa, koren, odtisi=None):
            if not premaknjeno and os.readlink("/proc/self/fd/%d" % mapa).endswith("/a/b"):
                premaknjeno.append(1)
                os.rename(os.path.join(vrh, "a"), os.path.join(self.b, "a"))
            return prava(mapa, koren, odtisi)

        def unlink(ime, **k):
            if ime == "tuja":
                raise PermissionError(1, "ni dovoljeno")
            pravi_unlink(ime, **k)
        with mock.patch.object(D, "_izprazni_mapo", side_effect=med_brisanjem), \
                mock.patch.object(D.os, "unlink", side_effect=unlink):
            D._izbrisi_mapo(vrh)
        self.assertEqual(premaknjeno, [1])
        self.assertEqual(os.stat(vrh).st_mode & 0o777, 0o500)
        self.assertTrue(os.path.exists(os.path.join(self.b, "a", "b", "x")))


class TestNeodzivnaMapa(Osnova):
    def setUp(self):
        super().setUp()
        D._zastala_branja.clear()
        D._zadnji_odgovori.clear()

    def test_vsak_disk_ima_rok(self):
        """NFS, sshfs ali izpuljen disk: prej je imel rok samo gvfs."""
        spusti = threading.Event()
        self.addCleanup(spusti.set)
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), \
                mock.patch.object(D, "_preglej", side_effect=lambda *a: (spusti.wait(5), {"elementi": []})[1]):
            zacetek = time.monotonic()
            self.assertEqual((D.preglej(self.a) or {}).get("napaka"), "ne_odziva")
        self.assertLess(time.monotonic() - zacetek, 2)

    def test_ponovni_poskus_ne_doda_niti_in_dobi_odgovor(self):
        spusti, branja = threading.Event(), []

        def beri(*_a):
            branja.append(1)
            spusti.wait(5)
            return {"elementi": []}
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(D, "_preglej", side_effect=beri):
            self.assertEqual([D.preglej(self.a)["napaka"] for _ in range(3)], ["ne_odziva"] * 3)
            self.assertEqual(len(branja), 1)
            spusti.set()
            time.sleep(0.05)
            self.assertNotIn("napaka", D.preglej(self.a))
            D.preglej(self.a)
        self.assertEqual(len(branja), 2)                 # naslednje branje je spet sveze

    def test_zapoznel_odgovor_ni_star_seznam(self):
        """Mapa je odgovorila po roku, uporabnik pa jo odpre sele pozneje: videti mora sedanjo vsebino."""
        spusti = threading.Event()

        def beri(*_a):
            spusti.wait(5)
            return {"elementi": ["staro"]}
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(D, "_preglej", side_effect=beri):
            D.preglej(self.a)
        spusti.set()
        time.sleep(0.05)
        with mock.patch.object(D, "_ZAPOZNELO_VELJA_S", 0.01), mock.patch.object(D, "_preglej", return_value={"elementi": ["novo"]}):
            self.assertEqual(D.preglej(self.b)["elementi"], ["novo"])
            self.assertEqual(D._zastala_branja, {})             # tudi mape, ki je nihce vec ne odpre, ne hranimo
            self.assertEqual(D.preglej(self.a)["elementi"], ["novo"])

    def test_zapoznel_odgovor_ne_velja_ce_je_mapo_medtem_spremenil_drug_program(self):
        """Uporabnik pocasno mapo zapusti in se kmalu vrne; vmes je drug program vanjo nekaj dodal."""
        spusti = threading.Event()

        def beri(*_a):
            spusti.wait(5)
            return {"elementi": ["staro"]}
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(D, "_preglej", side_effect=beri):
            D.preglej(self.a)
        spusti.set()
        time.sleep(0.05)
        with open(os.path.join(self.a, "od drugod.txt"), "w"):
            pass
        os.utime(self.a, ns=(1, 1))                          # disk z grobo uro: cas mape se mora razlikovati
        with mock.patch.object(D, "_preglej", return_value={"elementi": ["novo"]}):
            self.assertEqual(D.preglej(self.a)["elementi"], ["novo"])

    def test_zapoznel_odgovor_velja_le_nekaj_sekund(self):
        """Prepis datoteke na mestu casa mape ne premakne: starega zapoznelega odgovora zato ne drzimo dolgo."""
        spusti = threading.Event()

        def beri(*_a):
            spusti.wait(5)
            return {"elementi": ["staro"]}
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(D, "_preglej", side_effect=beri):
            D.preglej(self.a)
        spusti.set()
        D._zastala_branja[(self.a, False)].result(5)
        D._zastala_branja[(self.a, False)].koncano -= 10
        with mock.patch.object(D, "_preglej", return_value={"elementi": ["novo"]}):
            self.assertEqual(D.preglej(self.a)["elementi"], ["novo"])

    def test_hkratna_klica_ob_zastarelem_odgovoru_zazeneta_eno_branje(self):
        spusti, naprej, branja, oba = threading.Event(), threading.Event(), [], threading.Barrier(2)

        def beri(*_a):
            branja.append(1)
            (spusti if len(branja) == 1 else naprej).wait(5)
            return {"elementi": []}

        def drug_cas(*_a):
            oba.wait(5)                                      # oba klica vidita isti zastareli odgovor
            return -1
        with mock.patch.object(D, "_preglej", side_effect=beri):
            with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05):
                D.preglej(self.a)
            spusti.set()
            time.sleep(0.05)
            with mock.patch.object(D, "_cas_mape", side_effect=drug_cas):
                niti = [threading.Thread(target=D.preglej, args=(self.a,)) for _ in range(2)]
                for n in niti:
                    n.start()
                time.sleep(0.2)
                naprej.set()
                for n in niti:
                    n.join()
        self.assertEqual(len(branja), 2)

    def test_lastna_sprememba_zavrze_zapoznel_seznam(self):
        """Mapa je odgovorila po roku, nato je uporabnik v njej nekaj naredil: starega seznama ne sme vec videti."""
        spusti = threading.Event()

        def beri(*_a):
            spusti.wait(5)
            return {"elementi": ["staro"]}
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(D, "_preglej", side_effect=beri):
            D.preglej(self.a)
        spusti.set()
        time.sleep(0.05)
        for i, sprememba in enumerate((lambda: D.ustvari_mapo(self.a, "nova"), lambda: link_urejanje.preimenuj(
                os.path.join(self.a, "nova"), "druga"))):
            with self.subTest(i), mock.patch.object(D, "_preglej", return_value={"elementi": ["staro"]}):
                D._zastala_branja[(self.a, False)] = D._beri_v_niti(self.a, False)
                time.sleep(0.05)
                sprememba()
                with mock.patch.object(D, "_preglej", return_value={"elementi": ["novo"]}):
                    self.assertEqual(D.preglej(self.a)["elementi"], ["novo"])

    def test_sprememba_drugega_programa_ne_dobi_branja_zacetega_pred_njo(self):
        """Nadzor mape javi spremembo, medtem ko prejsnje branje se tece: stran mora dobiti nov seznam."""
        spusti, izidi, klici = threading.Event(), [], []
        self.addCleanup(spusti.set)

        def beri(*_a):
            klici.append(1)
            if len(klici) == 1:
                spusti.wait(5)
                return {"elementi": ["staro"]}
            return {"elementi": ["novo"]}
        nadzor = mock.Mock(_casovniki={}, _zadnje={}, _pogledi={1: self.a}, _NOSILCI="nosilci", SMETI="smeti",
                           _ob_spremembi=lambda pogled: izidi.append(D.preglej(pogled)))
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 1.0), mock.patch.object(D, "_preglej", side_effect=beri):
            prva = threading.Thread(target=D.preglej, args=(self.a,))
            prva.start()
            time.sleep(0.05)
            druga = threading.Thread(target=D.NadzorMap._poslji, args=(nadzor, self.a))
            druga.start()
            time.sleep(0.1)
            self.assertEqual(len(klici), 1)          # viseco branje: sprememba ne doda niti
            spusti.set()
            prva.join()
            druga.join()
        self.assertEqual([i.get("elementi") for i in izidi], [["novo"]])
        self.assertGreaterEqual(len(klici), 2)
        self.assertLessEqual(len(klici), 3)         # oba cakalca lahko osvezita; tretja nit ni kopica

    def test_cakalec_po_spremembi_ne_dobi_starega_seznama(self):
        """Klic, ki je cakal na viseco branje, po spremembi ne sme dobiti seznama izpred nje."""
        spusti, klici, izid = threading.Event(), [], []
        self.addCleanup(spusti.set)

        def beri(*_a):
            klici.append(1)
            if len(klici) == 1:
                spusti.wait(5)
                return {"elementi": ["staro"]}
            return {"elementi": ["novo"]}
        D._zastala_branja.clear()
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 1.0), mock.patch.object(D, "_preglej", side_effect=beri):
            nit = threading.Thread(target=lambda: izid.append(D.preglej(self.a)))
            nit.start()
            time.sleep(0.05)
            D._spremenjeno()
            spusti.set()
            nit.join()
        self.assertEqual(izid[0].get("elementi"), ["novo"])

    def test_socasna_branja_iste_mape_imajo_eno_nit(self):
        spusti, branja = threading.Event(), []

        def beri(*_a):
            branja.append(1)
            spusti.wait(5)
            return {"elementi": []}
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.3), mock.patch.object(D, "_preglej", side_effect=beri):
            niti = [threading.Thread(target=D.preglej, args=(self.a,)) for _ in range(4)]
            for n in niti:
                n.start()
            for n in niti:
                n.join()
            spusti.set()
        self.assertEqual(len(branja), 1)

    def test_sprememba_med_visecim_branjem_ne_doda_niti(self):
        """Mrtva mapa ob pogostih dogodkih: dokler prejsnje branje visi, nova sprememba ne sme zagnati nove niti."""
        spusti, branja = threading.Event(), []
        self.addCleanup(spusti.set)

        def beri(*_a):
            branja.append(1)
            spusti.wait(5)
            return {"elementi": []}
        D._zastala_branja.clear()
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(D, "_preglej", side_effect=beri):
            for _ in range(5):
                D._spremenjeno()
                self.assertEqual(D.preglej(self.a).get("napaka"), "ne_odziva")
            self.assertEqual(len(branja), 1)
            spusti.set()

    def test_osvezitev_po_spremembi_dobi_svoj_rok(self):
        """Pocasna mapa: sprememba med branjem ne sme pojesti roka osvezitve, sicer ziva mapa javi ne_odziva."""
        prva_spusti, klici = threading.Event(), []
        self.addCleanup(prva_spusti.set)

        def beri(*_a):
            klici.append(1)
            if len(klici) == 1:
                prva_spusti.wait(5)
                return {"elementi": ["staro"]}
            time.sleep(0.1)
            return {"elementi": ["novo"]}
        D._zastala_branja.clear()
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.2), mock.patch.object(D, "_preglej", side_effect=beri):
            prva = threading.Thread(target=D.preglej, args=(self.a,))
            prva.start()
            time.sleep(0.05)
            D._spremenjeno()
            drugi = []
            druga = threading.Thread(target=lambda: drugi.append(D.preglej(self.a)))
            druga.start()
            time.sleep(0.12)
            prva_spusti.set()
            prva.join()
            druga.join()
        self.assertEqual(drugi[0].get("elementi"), ["novo"])
        self.assertNotIn("napaka", drugi[0])

    def test_koncano_branje_velja_tudi_ce_je_rok_potekel_med_casom_mape(self):
        """Zapoznel odgovor je ze tu: pocasno vprasanje casa mape ga ne sme zavreci kot ne_odziva."""
        spusti = threading.Event()
        self.addCleanup(spusti.set)

        def beri(*_a):
            spusti.wait(5)
            return {"elementi": ["ok"]}
        D._zastala_branja.clear()
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(D, "_preglej", side_effect=beri):
            self.assertEqual(D.preglej(self.a).get("napaka"), "ne_odziva")
        spusti.set()
        time.sleep(0.05)
        cas = D._zastala_branja[(os.path.abspath(self.a), False)].cas_mape

        def pocasi(*_a):
            time.sleep(0.1)
            return cas
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(D, "_cas_mape", side_effect=pocasi):
            izid = D.preglej(self.a)
        self.assertEqual(izid.get("elementi"), ["ok"])
        self.assertNotIn("napaka", izid)

    def test_pogoste_spremembe_ne_podaljsajo_cakanja_v_nedogled(self):
        """Dokler se mapa spreminja, osvezitev ne sme vsakic dobiti novega roka: klic mora odgovoriti."""
        stop = threading.Event()
        self.addCleanup(stop.set)

        def beri(*_a):
            time.sleep(0.03)
            return {"elementi": ["x"]}

        def spreminjaj():
            while not stop.wait(0.02):
                D._spremenjeno()

        D._zastala_branja.clear()
        nit = threading.Thread(target=spreminjaj)
        nit.start()
        konec = []
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.15), mock.patch.object(D, "_preglej", side_effect=beri):
            klic = threading.Thread(target=lambda: konec.append(D.preglej(self.a)))
            klic.start()
            klic.join(1.2)
            zivo = klic.is_alive()
            izid = konec[0] if konec else None
        stop.set()
        nit.join()
        self.assertFalse(zivo, "preglej ni odgovoril, dokler so se spremembe ponavljale")
        self.assertIsNotNone(izid)
        self.assertNotIn("napaka", izid)
        self.assertEqual(izid.get("elementi"), ["x"])

    def test_osvezitev_po_casu_mape_ob_roku_vrne_zadnji_seznam(self):
        """Zapoznel seznam je ze tu, mapa se je spremenila, osvezitev pa visi: prazen ne_odziva bi skril, kar je disk ze dal."""
        spusti, osvezitev = threading.Event(), threading.Event()
        self.addCleanup(spusti.set)
        self.addCleanup(osvezitev.set)

        def beri(*_a):
            if not spusti.is_set():
                spusti.wait(5)
                return {"napaka": "", "elementi": ["staro"]}
            osvezitev.wait(5)
            return {"napaka": "", "elementi": ["novo"]}
        D._zastala_branja.clear()
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(D, "_preglej", side_effect=beri):
            self.assertEqual(D.preglej(self.a).get("napaka"), "ne_odziva")
        spusti.set()
        time.sleep(0.05)
        with open(os.path.join(self.a, "od drugod.txt"), "w"):
            pass
        os.utime(self.a, ns=(1, 1))
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(D, "_preglej", side_effect=beri):
            izid = D.preglej(self.a)
            self.assertEqual(izid.get("elementi"), ["staro"])
            self.assertFalse(izid.get("napaka"))
            znova = D.preglej(self.a)
        self.assertEqual(znova.get("elementi"), ["staro"])
        self.assertFalse(znova.get("napaka"))

    def test_cas_mape_cez_rok_ne_zavrze_zapoznelega_seznama(self):
        """Vprasanje casa mape ni odgovorilo: to ni dokaz, da se je mapa spremenila."""
        spusti = threading.Event()
        self.addCleanup(spusti.set)

        def beri(*_a):
            spusti.wait(5)
            return {"elementi": ["ok"]}
        D._zastala_branja.clear()
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(D, "_preglej", side_effect=beri):
            self.assertEqual(D.preglej(self.a).get("napaka"), "ne_odziva")
        spusti.set()
        time.sleep(0.05)

        pravi_stat = os.stat

        def stat_visi(pot, *a, **k):
            if os.path.abspath(str(pot)) == os.path.abspath(self.a):
                time.sleep(1.2)
            return pravi_stat(pot, *a, **k)
        with mock.patch.object(D, "_preglej", side_effect=AssertionError("ni treba brati znova")), mock.patch.object(
                D.os, "stat", side_effect=stat_visi):
            izid = D.preglej(self.a)
        self.assertEqual(izid.get("elementi"), ["ok"])
        self.assertNotIn("napaka", izid)

    def test_izginula_mapa_ne_obudi_starega_seznama(self):
        """Ko mapa izgine, poznejsi viseci poskus ne sme vrniti prejsnjih datotek."""
        with mock.patch.object(D, "_preglej", return_value={"napaka": "", "elementi": ["staro"]}):
            self.assertEqual(D.preglej(self.a).get("elementi"), ["staro"])
        with mock.patch.object(D, "_preglej", return_value={"napaka": "ni_mape", "elementi": []}):
            self.assertEqual(D.preglej(self.a).get("napaka"), "ni_mape")
        spusti = threading.Event()
        self.addCleanup(spusti.set)
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(
                D, "_preglej", side_effect=lambda *_a: spusti.wait(5) or {"napaka": "", "elementi": ["novo"]}):
            izid = D.preglej(self.a)
        self.assertEqual(izid.get("napaka"), "ne_odziva")
        self.assertEqual(izid.get("elementi"), [])

    def test_neprebran_ni_mape_zbrise_predpomnilnik(self):
        """Koncan ni_mape, ki ga vzemi() zavrze ob spremembi _rod ali po roku, ne sme pustiti starega seznama."""
        for nacin in ("rod", "cas"):
            with self.subTest(nacin=nacin):
                D._zastala_branja.clear()
                D._zadnji_odgovori.clear()
                with mock.patch.object(D, "_preglej", return_value={"napaka": "", "elementi": ["staro"]}):
                    self.assertEqual(D.preglej(self.a).get("elementi"), ["staro"])

                spusti_ni = threading.Event()
                self.addCleanup(spusti_ni.set)

                def beri_ni(*_a):
                    spusti_ni.wait(5)
                    return {"napaka": "ni_mape", "elementi": []}

                with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(D, "_preglej", side_effect=beri_ni):
                    self.assertEqual(D.preglej(self.a).get("elementi"), ["staro"])
                f_ni = D._zastala_branja[(os.path.abspath(self.a), False)]
                spusti_ni.set()
                self.assertEqual(f_ni.result(5).get("napaka"), "ni_mape")

                if nacin == "rod":
                    D._spremenjeno(lastna=False)
                else:
                    f_ni.koncano -= D._ZAPOZNELO_VELJA_S + 1

                visi = threading.Event()
                self.addCleanup(visi.set)
                with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(
                        D, "_preglej", side_effect=lambda *_a: visi.wait(5) or {"napaka": "", "elementi": ["novo"]}):
                    izid = D.preglej(self.a)
                self.assertEqual(izid.get("napaka"), "ne_odziva")
                self.assertEqual(izid.get("elementi"), [])

    def test_starejsi_uspeh_ne_povozi_novejsega_ni_mape(self):
        """Starejsi uspeh, ki konca po novejsem ni_mape, ne sme znova zapisati starega seznama v predpomnilnik."""
        D._zastala_branja.clear()
        D._zadnji_odgovori.clear()
        zacel_staro = threading.Event()
        spusti_staro = threading.Event()
        self.addCleanup(spusti_staro.set)

        def beri_staro(*_a):
            zacel_staro.set()
            spusti_staro.wait(5)
            return {"napaka": "", "elementi": ["staro"]}

        with mock.patch.object(D, "_preglej", side_effect=beri_staro):
            f_staro = D._beri_v_niti(self.a, False)
            self.assertTrue(zacel_staro.wait(5))

        with mock.patch.object(D, "_preglej", return_value={"napaka": "ni_mape", "elementi": []}):
            self.assertEqual(D.preglej(self.a).get("napaka"), "ni_mape")

        spusti_staro.set()
        self.assertEqual(f_staro.result(5).get("elementi"), ["staro"])
        # Tudi ce bi starejsi Future se obstajal in bi ga klicatelj prebral (npr. prek zadnji), predpomnilnik ostane prazen.
        visi = threading.Event()
        self.addCleanup(visi.set)
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(
                D, "_preglej", side_effect=lambda *_a: visi.wait(5) or {"napaka": "", "elementi": ["novo"]}):
            izid = D.preglej(self.a)
        self.assertEqual(izid.get("napaka"), "ne_odziva")
        self.assertEqual(izid.get("elementi"), [])

    def test_starejsi_klicatelj_ne_povozi_novejsega_ni_mape(self):
        """Klicatelj, ki vrne starejsi uspeh (zadnji), ne sme povoziti novejsega ni_mape v predpomnilniku."""
        D._zastala_branja.clear()
        D._zadnji_odgovori.clear()
        spusti_drugega = threading.Event()
        self.addCleanup(spusti_drugega.set)
        klicev = [0]
        pravi_beri_v_niti = D._beri_v_niti
        drugi_odgovor = []

        def beri(*_a):
            klicev[0] += 1
            if klicev[0] == 1:
                D._spremenjeno(lastna=False)        # med branjem se mapa spremeni -> preglej shrani zadnji in zazene osvezitev
                return {"napaka": "", "elementi": ["staro"]}
            spusti_drugega.wait(5)
            return {"napaka": "ni_mape", "elementi": []}

        def ovoj_beri(pot, skrite):
            f = pravi_beri_v_niti(pot, skrite)
            if klicev[0] <= 1 and not drugi_odgovor:
                pravi_result = f.result
                vmes = [False]

                def result_z_novejsim(*a, **k):
                    if not vmes[0]:
                        vmes[0] = True
                        spusti_drugega.set()        # novejsi ni_mape konca in se prebere PREDEN starejsi zakljuci preglej()
                        drugi_odgovor.append(D.preglej(self.a))
                    return pravi_result(*a, **k)

                f.result = result_z_novejsim
            return f

        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(
                D, "_preglej", side_effect=beri), mock.patch.object(D, "_beri_v_niti", side_effect=ovoj_beri):
            izid1 = D.preglej(self.a)               # osvezitev visi cez rok -> vrne zadnji (["staro"])
        self.assertEqual(izid1.get("elementi"), ["staro"])
        self.assertEqual(drugi_odgovor[0].get("napaka"), "ni_mape")

        visi = threading.Event()
        self.addCleanup(visi.set)
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(
                D, "_preglej", side_effect=lambda *_a: visi.wait(5) or {"napaka": "", "elementi": ["novo"]}):
            izid2 = D.preglej(self.a)
        self.assertEqual(izid2.get("napaka"), "ne_odziva")
        self.assertEqual(izid2.get("elementi"), [])

    def _visi(self):
        """Branje mape, ki do konca preizkusa ne odgovori."""
        spusti = threading.Event()
        self.addCleanup(spusti.set)
        return mock.patch.object(D, "_preglej", side_effect=lambda *_a: spusti.wait(5) or {"napaka": "", "elementi": []})

    def _cakaj_branj(self, branje, n):
        konec = time.monotonic() + 5
        while branje.call_count < n and time.monotonic() < konec:
            time.sleep(0.005)
        self.assertEqual(branje.call_count, n)

    def test_po_lastni_spremembi_visec_disk_ne_pokaze_seznama_izpred_nje(self):
        """Uporabnik izbrise datoteko, osvezitev visi: izbrisana datoteka se ne sme vrniti kot veljaven seznam."""
        pot = os.path.join(self.a, "x.txt")
        with open(pot, "w"):
            pass
        self.assertEqual([e["ime"] for e in D.preglej(self.a)["elementi"]], ["x.txt"])
        self.assertFalse(link_urejanje.preimenuj(pot, "y.txt") is None)
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), self._visi():
            for _ in range(2):
                izid = D.preglej(self.a)
                self.assertEqual((izid["napaka"], izid["elementi"]), ("ne_odziva", []))

    def test_lastna_sprememba_med_branjem_in_viseca_osvezitev_ne_vrneta_starega(self):
        """Branje se konca po lastni spremembi, osvezitev pa visi: prvo branje kaze stanje izpred spremembe."""
        klici, spusti = [], threading.Event()
        self.addCleanup(spusti.set)

        def beri(*_a):
            klici.append(1)
            if len(klici) == 1:
                D._spremenjeno()
                return {"napaka": "", "elementi": ["staro"]}
            spusti.wait(5)
            return {"napaka": "", "elementi": ["novo"]}
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 1.0), mock.patch.object(D, "_preglej", side_effect=beri):
            self.assertEqual(D.preglej(self.a)["napaka"], "ne_odziva")
        self.assertEqual(len(klici), 2)

    def test_sprememba_drugega_programa_in_visec_disk_obdrzita_zadnji_seznam(self):
        """Dogodek nadzora ni lastno dejanje: zadnji znani seznam ostane, dokler disk ne odgovori."""
        izidi = []
        nadzor = mock.Mock(_casovniki={}, _zadnje={}, _pogledi={1: self.a}, _NOSILCI="nosilci", SMETI="smeti",
                           _ob_spremembi=lambda pogled: izidi.append(D.preglej(pogled)))
        with mock.patch.object(D, "_preglej", return_value={"napaka": "", "elementi": ["zadnji"]}):
            D.preglej(self.a)
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), self._visi():
            D.NadzorMap._poslji(nadzor, self.a)
        self.assertEqual([i["elementi"] for i in izidi], [["zadnji"]])

    def test_dogodki_drugje_ne_podaljsujejo_branja_pocasne_mape(self):
        """V drugi mapi raste prenos: vsak dogodek ne sme zahtevati novega branja pocasne mape do dvojnega roka."""
        branja = []

        def beri(*_a):
            branja.append(1)
            time.sleep(0.03)
            D._spremenjeno(lastna=False)
            return {"napaka": "", "elementi": ["x"]}
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 1.0), mock.patch.object(D, "_preglej", side_effect=beri):
            zacetek = time.monotonic()
            self.assertEqual(D.preglej(self.a)["elementi"], ["x"])
        self.assertEqual(len(branja), 2)                 # branje in najvec ena osvezitev
        self.assertLess(time.monotonic() - zacetek, 0.9)

    def test_zadnjih_seznamov_je_omejeno_stevilo(self):
        with mock.patch.object(D, "_preglej", return_value={"napaka": "", "elementi": ["x"]}):
            for i in range(20):
                D.preglej(os.path.join(self.a, str(i)))
        self.assertLess(len(D._zadnji_odgovori), 10)
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), self._visi():
            self.assertEqual(D.preglej(os.path.join(self.a, "19"))["elementi"], ["x"])      # zadnja mapa ostane

    def test_izrinjen_seznam_ne_odpre_poti_starejsemu(self):
        """Seznam mape izrinejo druge mape, nato konca se starejse branje iste mape: ne sme se zapisati kot zadnji."""
        spusti = threading.Event()
        self.addCleanup(spusti.set)
        zacelo = threading.Event()

        def beri(*_a):
            zacelo.set()
            spusti.wait(5)
            return {"napaka": "", "elementi": ["staro"]}
        with mock.patch.object(D, "_preglej", side_effect=beri):
            star = D._beri_v_niti(self.a, False)
            self.assertTrue(zacelo.wait(5))
        with mock.patch.object(D, "_preglej", return_value={"napaka": "", "elementi": ["novo"]}):
            D.preglej(self.a)
            for i in range(20):
                D.preglej(os.path.join(self.a, str(i)))
        spusti.set()
        self.assertEqual(star.result(5)["elementi"], ["staro"])
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), self._visi():
            self.assertNotEqual(D.preglej(self.a)["elementi"], ["staro"])

    def test_starejse_branje_ne_vpliva_na_novejsi_seznam(self):
        """Opusceno branje se po ponovnem priklopu vrne s seznamom ali napako: novejsi seznam mora ostati zadnji znani."""
        for pozno in ({"napaka": "", "elementi": ["staro"]}, {"napaka": "ni_mape", "elementi": []}):
            with self.subTest(pozno["napaka"]):
                spusti, zacelo = threading.Event(), threading.Event()
                self.addCleanup(spusti.set)

                def beri(*_a):
                    zacelo.set()
                    spusti.wait(5)
                    return pozno
                with mock.patch.object(D, "_preglej", side_effect=beri):
                    star = D._beri_v_niti(self.a, False)
                    self.assertTrue(zacelo.wait(5))
                with mock.patch.object(D, "_preglej", return_value={"napaka": "", "elementi": ["novo"]}):
                    D.preglej(self.a)
                spusti.set()
                star.result(5)
                with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), self._visi():
                    self.assertEqual(D.preglej(self.a)["elementi"], ["novo"])
                D._zastala_branja.clear()

    def test_izginula_mapa_pobrise_tudi_seznam_s_skritimi(self):
        with mock.patch.object(D, "_preglej", return_value={"napaka": "", "elementi": [".skrito"]}):
            D.preglej(self.a, True)
        with mock.patch.object(D, "_preglej", return_value={"napaka": "ni_mape", "elementi": []}):
            D.preglej(self.a, False)
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), self._visi():
            self.assertEqual(D.preglej(self.a, True)["elementi"], [])

    def test_ponovno_priklopljen_disk_odgovori_brez_ponovnega_zagona(self):
        """Prvo branje se ne vrne nikoli, disk pa je spet priklopljen: po premoru stece novo branje."""
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(D, "_NOVO_BRANJE_PO_S", 0.1, create=True):
            with self._visi() as branje:
                self.assertEqual(D.preglej(self.a)["napaka"], "ne_odziva")
                self._cakaj_branj(branje, 1)
            time.sleep(0.1)
            with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 5), \
                    mock.patch.object(D, "_preglej", return_value={"napaka": "", "elementi": ["ziv"]}):
                self.assertEqual(D.preglej(self.a)["elementi"], ["ziv"])

    def _nadzor(self):
        return mock.Mock(_casovniki={}, _zadnje={}, _pogledi={}, _NOSILCI="nosilci", SMETI="smeti", _ob_nosilcih=None)

    def test_priklop_nosilca_takoj_dovoli_novo_branje(self):
        """Po dolgem izpadu bi bil naslednji poskus sele cez vec minut: priklop diska ga mora dovoliti takoj, a samo enega."""
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), self._visi() as branje:
            for _ in range(2):
                self.assertEqual(D.preglej(self.a)["napaka"], "ne_odziva")
            self._cakaj_branj(branje, 1)
            D.NadzorMap._poslji(self._nadzor(), "nosilci")
            for _ in range(3):
                self.assertEqual(D.preglej(self.a)["napaka"], "ne_odziva")
            self._cakaj_branj(branje, 2)

    def test_priklop_tik_po_zacetku_branja_velja_ko_branje_zamudi_rok(self):
        """»Poskusi znova« in takoj nato priklop diska: branje na starem priklopu visi, po roku sme steci novo."""
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.3), self._visi() as branje:
            nit = threading.Thread(target=D.preglej, args=(self.a,))
            nit.start()
            self._cakaj_branj(branje, 1)
            D.NadzorMap._poslji(self._nadzor(), "nosilci")
            nit.join()
            D.preglej(self.a)
            self._cakaj_branj(branje, 2)

    def test_razmik_novih_branj_ima_zgornjo_mejo(self):
        """Disk brez dogodka priklopa (sshfs): tudi po dolgem izpadu ne sme cakati ure."""
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.01), self._visi():
            for _ in range(12):
                D.preglej(self.a)
                D._zastala_branja[(self.a, False)].zaceto = float("-inf")       # ta poskus visi ze dovolj dolgo
            self.assertLessEqual(D._zastala_branja[(self.a, False)].potrpi, 600)

    def test_lastna_sprememba_med_osvezitvijo_dobi_novo_branje(self):
        """Uporabnik brise, medtem ko osvezitev ze bere: odgovor ne sme biti seznam izpred brisanja."""
        klici = []

        def beri(*_a):
            klici.append(1)
            if len(klici) < 3:
                D._spremenjeno()
                return {"napaka": "", "elementi": ["staro"]}
            return {"napaka": "", "elementi": ["novo"]}
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 5), mock.patch.object(D, "_preglej", side_effect=beri):
            self.assertEqual(D.preglej(self.a)["elementi"], ["novo"])

    def test_napaka_druge_mape_ne_zavrze_seznama_pocasne(self):
        spusti, zacelo = threading.Event(), threading.Event()
        self.addCleanup(spusti.set)

        def beri(*_a):
            zacelo.set()
            spusti.wait(5)
            return {"napaka": "", "elementi": ["pocasna"]}
        with mock.patch.object(D, "_preglej", side_effect=beri):
            pocasna = D._beri_v_niti(self.a, False)
            self.assertTrue(zacelo.wait(5))
        with mock.patch.object(D, "_preglej", return_value={"napaka": "ni_mape", "elementi": []}):
            D.preglej(self.b)
        spusti.set()
        pocasna.result(5)
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), self._visi():
            self.assertEqual(D.preglej(self.a)["elementi"], ["pocasna"])

    def _zadrzano(self, skrite, odgovor):
        """Branje, ki se je ze zacelo in caka; vrne (branje, dogodek, ki ga spusti)."""
        spusti, zacelo = threading.Event(), threading.Event()
        self.addCleanup(spusti.set)

        def beri(*_a):
            zacelo.set()
            spusti.wait(5)
            return odgovor
        with mock.patch.object(D, "_preglej", side_effect=beri):
            branje = D._beri_v_niti(self.a, skrite)
            self.assertTrue(zacelo.wait(5))
        return branje, spusti

    def test_nepretrgane_lastne_spremembe_ne_berejo_mape_brez_konca(self):
        """Skupinsko brisanje javi vsako datoteko posebej: klic ne sme do izteka roka brati iste mape."""
        branja = []

        def beri(*_a):
            branja.append(1)
            D._spremenjeno()
            return {"napaka": "", "elementi": ["x"]}
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 1.0), mock.patch.object(D, "_preglej", side_effect=beri):
            D.preglej(self.a)
        self.assertLessEqual(len(branja), 4)

    def test_ponovitev_po_lastni_spremembi_se_ne_zacne_po_roku(self):
        """Pocasna mapa med brisanjem: branje in osvezitev porabita prvi rok, tretjega branja klic ne caka vec."""
        branja = []

        def beri(*_a):
            branja.append(1)
            time.sleep(0.6)
            D._spremenjeno()
            return {"napaka": "", "elementi": ["x"]}
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 1.0), mock.patch.object(D, "_preglej", side_effect=beri):
            D.preglej(self.a)
        self.assertEqual(len(branja), 2)

    def test_priklop_drugega_diska_ne_podvoji_zdravega_branja(self):
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 2.0), self._visi() as branje:
            niti = [threading.Thread(target=D.preglej, args=(self.a,)) for _ in range(2)]
            niti[0].start()
            self._cakaj_branj(branje, 1)
            D.NadzorMap._poslji(self._nadzor(), "nosilci")
            niti[1].start()
            for n in niti:
                n.join()
            self.assertEqual(branje.call_count, 1)

    def test_branje_s_skritimi_ne_zavrze_seznama_brez_njih(self):
        star, spusti = self._zadrzano(False, {"napaka": "", "elementi": ["brez skritih"]})
        with mock.patch.object(D, "_preglej", return_value={"napaka": "", "elementi": ["s skritimi"]}):
            D.preglej(self.a, True)
        spusti.set()
        star.result(5)
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), self._visi():
            self.assertEqual(D.preglej(self.a, False)["elementi"], ["brez skritih"])

    def test_pozna_napaka_ne_pobrise_novejsega_seznama_s_skritimi(self):
        star, spusti = self._zadrzano(False, {"napaka": "ni_mape", "elementi": []})
        with mock.patch.object(D, "_preglej", return_value={"napaka": "", "elementi": ["s skritimi"]}):
            D.preglej(self.a, True)
        spusti.set()
        star.result(5)
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), self._visi():
            self.assertEqual(D.preglej(self.a, True)["elementi"], ["s skritimi"])

    def test_vsak_safeerjev_zapis_v_uporabnikovo_mapo_zavrze_prejsnje_sezname(self):
        """Prejem, »Nadaljuj tukaj«, pretvorba, priponka, prenos ...: seznam brez pravkar shranjene datoteke ne velja vec."""
        prenos = mock.Mock()
        os_predogled.OknoPredogleda._na_prenos(None, None, prenos)
        konec_predogleda = {k.args[0]: k.args[1] for k in prenos.connect.call_args_list}["finished"]
        sporocila = mock.Mock()
        sporocila._najdi_priponko.side_effect = ValueError
        pretvorbe = os_pretvorba_datotek.Pretvorbe()
        dejanja = {
            "nadaljuj": lambda: link_nadaljuj._nadaljuj(None, os.path.join(self.a, "x"), os.path.join(self.b, "kopija")),
            "prejem": lambda: link_deljenje._prevzemi("wss://127.0.0.1:1", "o", "/p", "x", "", self.a, velikost=1 << 60),
            "priponka": lambda: os_sporocila.SporocilaOS.priponka_prenesi(sporocila, "k", "s", "p"),
            "pretvorba": lambda: pretvorbe._teci({}, "x", "pdf", "dokument", "x"),
            "skupno delo": lambda: link_teamwork._namesti(os.path.join(self.a, "ni"), os.path.join(self.a, "x"), self.a),
            "video": lambda: link_pretvorba.Pretvorba._lokalno(mock.Mock(_ffmpeg=lambda: ""), None),
            "z naprave": lambda: link_pretvorba.prenesi_z_naprave({"base_url": "http://x"}, "o", os.path.join(self.a, "x"), None),
            "github": lambda: os_github_programi.Prenosi(mock.Mock(side_effect=ValueError))._teci({"sha256": ""}, "https://x"),
            "predogled": konec_predogleda,
            "izbris torrenta": lambda: os_torrent.Torrenti.odstrani(mock.MagicMock(), 1, True),
        }
        for ime, dejanje in dejanja.items():
            with self.subTest(ime), mock.patch.object(os_pretvorba_datotek, "_zacasna_mapa", side_effect=OSError):
                prej = D._pred_lastno = -1
                try:
                    dejanje()
                except (AttributeError, ValueError, OSError, link_pretvorba._Napaka):
                    pass
                self.assertNotEqual(D._pred_lastno, prej)

    def test_davno_prebran_seznam_ne_velja_za_sedanjega(self):
        with mock.patch.object(D, "_preglej", return_value={"napaka": "", "elementi": ["vceraj"]}):
            D.preglej(self.a)
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.05), mock.patch.object(D, "_ZADNJI_VELJA_S", 0, create=True), self._visi():
            self.assertEqual(D.preglej(self.a)["napaka"], "ne_odziva")

    def test_mrtev_disk_dobi_vse_redkejsa_nova_branja(self):
        with mock.patch.object(D, "ROK_OMREZNE_MAPE_S", 0.01), mock.patch.object(D, "_NOVO_BRANJE_PO_S", 0.05, create=True), \
                self._visi() as branje:
            konec = time.monotonic() + 1.0
            while time.monotonic() < konec:
                D.preglej(self.a)
        self.assertGreaterEqual(branje.call_count, 3)
        self.assertLessEqual(branje.call_count, 5)       # 0, 0,05, 0,15, 0,35 in 0,75 s

    def test_napaka_branja_ne_postane_neodzivnost(self):
        with mock.patch.object(D, "_preglej", side_effect=RuntimeError("napaka")), self.assertRaises(RuntimeError):
            D.preglej(self.a)


if __name__ == "__main__":
    unittest.main()
