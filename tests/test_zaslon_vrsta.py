import io
import queue
import threading
import time
from types import SimpleNamespace
from unittest import mock

import pytest

from core import link_zaslon as z


def slika(n, kljuc=False, hevc=False):
    aud = b'\x00\x00\x00\x01' + (b'\x46\x01\x50' if hevc else b'\x09\xf0')
    nal = b'\x00\x00\x01' + (b'\x26\x01' if kljuc else b'\x02\x01') if hevc else b'\x00\x00\x01' + (b'\x65' if kljuc else b'\x41')
    return aud + nal + bytes([128 + n])


@pytest.mark.parametrize('hevc', [False, True])
def test_meje_slik_cez_vsak_bajt(hevc):
    slike = [slika(0, True, hevc), slika(1, False, hevc), slika(2, True, hevc)]
    prebrano = [0, False]
    dobljeno = list(z._slike(io.BytesIO(b''.join(slike)), 1, 'hevc' if hevc else 'h264', prebrano))
    assert dobljeno == list(zip(slike, [True, False, True]))
    assert prebrano == [sum(map(len, slike)), True]


@pytest.mark.parametrize('fps', [30, 60])
def test_vrsta_izpusti_odvisne_in_obdrzi_najnovejsi_kljuc(fps):
    opis = {}
    vrsta = z._VrstaSlik(fps, opis)
    for n in range(100):
        vrsta.dodaj(bytes([n]), n % 10 == 0)
        assert len(vrsta.slike) <= vrsta.meja
    vrsta.dodaj(b'nov', True)
    vrsta.zapri()
    assert vrsta.vzemi() == b'nov'
    assert vrsta.vzemi() is None
    assert opis['izpuscene_slike'] == 100
    assert opis['najvec_vrsta_slik'] == vrsta.meja + 1


def test_pocasen_posiljatelj_ne_ustavi_branja_zajema():
    kosi = queue.Queue()
    blokiran, sprosti, prebrano_vse = threading.Event(), threading.Event(), threading.Event()
    poslano = []

    def beri(_):
        kos = kosi.get(timeout=3)
        if not kos:
            prebrano_vse.set()
        return kos

    def poslji(okvir):
        if not poslano:
            blokiran.set()
            assert sprosti.wait(3)
        poslano.append(okvir[5:])

    merilo = z.link_zaslon_meritve.Meritve()
    nit = threading.Thread(target=z.Zaslon(vklopljeno=True)._crpaj,
                           args=(SimpleNamespace(stdout=SimpleNamespace(read=beri)), z.OKVIR_SLIKA,
                                 SimpleNamespace(sendall=poslji), 32768),
                           kwargs=dict(kodek='h264', fps=60, merilo=merilo))
    aud = slika(1)[:6]
    kosi.put(slika(0, True) + aud)
    nit.start()
    try:
        assert blokiran.wait(3)
        kosi.put(slika(1)[6:] + b''.join(slika(n, n == 10) for n in range(2, 13)))
        kosi.put(b'')
        assert prebrano_vse.wait(3)
    finally:
        sprosti.set()
        nit.join(3)
    assert not nit.is_alive()
    assert poslano == [slika(0, True), slika(10, True), slika(11), slika(12)]
    assert merilo.opis['izpuscene_slike'] == 9


def test_seja_ne_nastavi_medpomnilnika():
    seja = z.Zaslon(vklopljeno=True)
    odjemalec = mock.Mock()
    with mock.patch.object(seja, '_sprejmi', return_value=(odjemalec, None)):
        seja._streci(mock.Mock(), None, [], -1)
    odjemalec.setsockopt.assert_not_called()


@pytest.mark.parametrize('kodek', ['h264', 'hevc'])
def test_kodirnik_doda_meje_za_varno_izpuscanje(kodek):
    ukaz = z.ukaz_ffmpeg(':0', 1280, 720, 1280, 720, 60, '8M', '/dev/dri/renderD128', kodek=kodek)
    # Meje (AUD) ostanejo; od 1819a402 isti filter nosi se oznake polnega razpona PC in BT.709 (link_zaslon.BSF_*).
    bsf = ukaz[ukaz.index('-bsf:v') + 1]
    assert bsf == (z.BSF_HEVC if kodek == 'hevc' else z.BSF_H264)
    assert bsf.startswith(kodek + '_metadata=aud=insert:')
    # Izrecno, neodvisno od konstante: brez teh oznak bi test spustil izbrisane barvne oznake (svetovalec 13. 12. 2026).
    for oznaka in ('video_full_range_flag=1', 'colour_primaries=1', 'transfer_characteristics=1', 'matrix_coefficients=1'):
        assert oznaka in bsf


def test_stevca_v_obstojeci_vrstici_meritev(capsys):
    merilo = z.link_zaslon_meritve.Meritve()
    merilo.opis.update(izpuscene_slike=17, najvec_vrsta_slik=7)
    konec = mock.Mock()
    konec.wait.side_effect = [False, True]
    with mock.patch.object(z, 'MERITVE_DNEVNIK_S', 0), mock.patch.object(z.link_vticnik, 'tcp_info', return_value={}):
        z.Zaslon(vklopljeno=True)._meri(None, merilo, konec)
    vrstica = capsys.readouterr().out
    assert '[zaslon] meritve:' in vrstica
    assert 'izpuscene_slike=17 najvec_vrsta_slik=7' in vrstica


def test_jedro_zavrze_tudi_stari_kljuc_in_pocaka_novega():
    neposlano = [0]
    opis = {}
    vrsta = z._VrstaSlik(60, opis, lambda: neposlano[0])
    vrsta.dodaj(b'stari kljuc', True)
    neposlano[0] = 1_200_000
    vrsta.dodaj(b'odvisna', False)
    vrsta.dodaj(b'kljuc med zastojem', True)
    assert not vrsta.slike
    neposlano[0] = 0
    vrsta.dodaj(b'odvisna po zastoju', False)
    vrsta.dodaj(b'nov kljuc', True)
    vrsta.zapri()
    assert vrsta.vzemi() == b'nov kljuc'
    assert vrsta.vzemi() is None
    assert opis['izpuscene_slike'] == 4
    assert opis['najvec_neposlanih_bajtov'] == 1_200_000


def test_zastoj_pred_posiljanjem_ne_spusti_ze_zbranega_kljuca():
    neposlano = [0]
    vrsta = z._VrstaSlik(60, {}, lambda: neposlano[0])
    vrsta.dodaj(b'stari kljuc', True)
    neposlano[0] = 1_200_000
    vrsta.zapri()
    assert vrsta.vzemi() is None
    assert vrsta.opis['izpuscene_slike'] == 1


def test_meja_sledi_dvosekundnemu_povprecju_in_ima_spodnjo_mejo():
    with mock.patch.object(z.time, 'monotonic', return_value=0) as ura:
        vrsta = z._VrstaSlik(60, {})
        assert vrsta.meja_bajtov() == z.ZASTOJ_SPODNJA_MEJA
        ura.return_value = 1
        vrsta.poslano(20_000_000)
        assert vrsta.meja_bajtov() == 2_000_000
        ura.return_value = 2
        vrsta.poslano(20_000_000)
        assert vrsta.meja_bajtov() == 2_000_000
        ura.return_value = 3.1
        assert vrsta.meja_bajtov() == z.ZASTOJ_SPODNJA_MEJA
        ura.return_value = 4.1
        assert vrsta.meja_bajtov() == z.ZASTOJ_SPODNJA_MEJA


def test_tiocoutq_prebere_pravo_vrsto_jedra():
    if not z.sys.platform.startswith('linux'):
        pytest.skip('TIOCOUTQ samo na Linuxu')
    prvi, drugi = z.socket.socketpair()
    try:
        assert z._neposlani_bajti(prvi) == 0
        prvi.sendall(bytes(1000))
        assert z._neposlani_bajti(prvi) >= 1000
        assert len(drugi.recv(1000)) == 1000
        assert z._neposlani_bajti(prvi) == 0
    finally:
        prvi.close()
        drugi.close()


@pytest.mark.parametrize('napaka', [OSError, ValueError, TypeError, AttributeError])
def test_nedostopen_ioctl_je_neusodna_meritev(napaka):
    import fcntl
    with mock.patch.object(fcntl, 'ioctl', side_effect=napaka):
        assert z._neposlani_bajti(SimpleNamespace(fileno=lambda: 7)) == 0


def test_tiocoutq_se_ne_uporabi_izven_linuxa():
    import fcntl
    with mock.patch.object(z.sys, 'platform', 'darwin'), mock.patch.object(fcntl, 'ioctl') as klic:
        assert z._neposlani_bajti(None) == 0
        klic.assert_not_called()


def test_meritve_izpisejo_najvec_neposlanih_bajtov(capsys):
    merilo = z.link_zaslon_meritve.Meritve()
    merilo.opis['najvec_neposlanih_bajtov'] = 400_000
    konec = mock.Mock()
    konec.wait.side_effect = [False, True]
    with mock.patch.object(z, 'MERITVE_DNEVNIK_S', 0), mock.patch.object(z.link_vticnik, 'tcp_info', return_value={}):
        z.Zaslon(vklopljeno=True)._meri(None, merilo, konec)
    assert 'najvec_neposlanih_bajtov=400000' in capsys.readouterr().out


def test_crpalka_uporabi_jedrno_vrsto_tudi_brez_merila():
    izhod = io.BytesIO(slika(0, True) + slika(1))
    poslano = []
    with mock.patch.object(z, '_neposlani_bajti', return_value=1_200_000, create=True) as meritev:
        z.Zaslon(vklopljeno=True)._crpaj(SimpleNamespace(stdout=izhod), z.OKVIR_SLIKA,
                                      SimpleNamespace(sendall=poslano.append), 32768, kodek='h264')
    assert not poslano
    assert meritev.call_count >= 2


def test_trajen_zastoj_ohrani_obstojeci_rok_pisanja():
    with mock.patch.object(z.time, 'monotonic', return_value=0) as ura:
        vrsta = z._VrstaSlik(60, {}, lambda: 1_200_000)
        vrsta.dodaj(b'odvisna', False)
        ura.return_value = z.ROK_PISANJA_S + 0.01
        with pytest.raises(TimeoutError):
            vrsta.dodaj(b'kljuc', True)


def test_obstal_pisalec_javi_enkrat_po_roku():
    # 25. 11. 2026 17:43: pisalec slike je obstal (jedro brez neposlanih bajtov, poslano stoji), vrsta je 2 min
    # zavrgla vse slike, seja pa se ni koncala - slika in miska na TV sta zamrznili. Vrsta mora obstanek javiti.
    javljeno = []
    with mock.patch.object(z.time, 'monotonic', return_value=100.0) as ura:
        vrsta = z._VrstaSlik(60, {}, ob_obstanku=lambda: javljeno.append(1))
        vrsta.dodaj(b'kljuc', True)
        assert vrsta.vzemi() == b'kljuc'
        for i in range(20):
            ura.return_value = 100.0 + 0.1 * i
            vrsta.dodaj(b'x', i % 10 == 0)
        assert javljeno == [], 'pred rokom ni obstanka'
        ura.return_value = 100.0 + z.OBSTANEK_PISALCA_S + 0.5
        vrsta.dodaj(b'y', True)
        vrsta.dodaj(b'z', True)
        assert javljeno == [1], 'en klic po roku'


def test_pisalec_ki_jemlje_ni_obstal():
    javljeno = []
    with mock.patch.object(z.time, 'monotonic', return_value=0.0) as ura:
        vrsta = z._VrstaSlik(60, {}, ob_obstanku=lambda: javljeno.append(1))
        for i in range(200):
            ura.return_value = 0.1 * i
            vrsta.dodaj(b'k', True)
            assert vrsta.vzemi() == b'k'
        assert javljeno == []


def test_obstanek_tudi_ko_vrsta_caka_kljuc():
    # 25. 11. 2026 19:07: zastoj ob nalaganju plakatov - vrsta je bila prazna (cakala na kljuc ali zastoj jedra) in je
    # zavrgla vsako sliko; prvi nadzor (samo polna vrsta) se ni sprozil. Javi ga tudi zavracanje brez jemanja.
    javljeno = []
    neposlano = [0]
    opis = {}
    with mock.patch.object(z.time, 'monotonic', return_value=50.0) as ura:
        vrsta = z._VrstaSlik(60, opis, lambda: neposlano[0], ob_obstanku=lambda: javljeno.append(1))
        vrsta.dodaj(b'k', True)
        assert vrsta.vzemi() == b'k'
        neposlano[0] = 1_200_000
        vrsta.dodaj(b'kljuc med zastojem', True)
        neposlano[0] = 0
        for i in range(10):
            ura.return_value = 50.0 + i
            vrsta.dodaj(b'odvisna', False)
        assert javljeno == [1]
        assert opis['izpust_zastoj'] == 1 and opis['izpust_kljuc'] == 10


def _gledalec_bere():
    """Neposlani bajti padajo s casom (neodvisno od stevila klicev merjenja): ob t=0 zastoj, po ~0.1 s prazno."""
    t0 = time.monotonic()
    return lambda: max(0, 1_200_000 - int(12_000_000 * (time.monotonic() - t0)))


def test_izpust_zahteva_kljucni_okvir_ko_gledalec_bere():
    # 29. 11. 2026: po zastoju se je cakalo do 1 s na naravni IDR (~56 zamrznjenih slik na zastoj); zdaj izpust sam zahteva IDR,
    # a samo ce gledalec bere (neposlani bajti padajo).
    zahteve = threading.Semaphore(0)
    vrsta = z._VrstaSlik(60, {}, _gledalec_bere(), ob_izpustu=zahteve.release)
    vrsta.dodaj(b'x', False)                         # zastoj -> izpust -> zahteva po preverbi branja
    assert zahteve.acquire(timeout=2)
    assert vrsta.caka_kljuc is True


def test_obstal_gledalec_ne_sprozi_zahteve_kljuca():
    zahteve = threading.Semaphore(0)
    vrsta = z._VrstaSlik(60, {}, lambda: 1_200_000, ob_izpustu=zahteve.release)    # neposlani bajti ne padajo
    vrsta.dodaj(b'x', False)
    assert not zahteve.acquire(timeout=0.6)


def test_napaka_zahteve_kljuca_ne_ustavi_vrste():
    def pokvarjeno():
        raise RuntimeError("zagon ni uspel")
    vrsta = z._VrstaSlik(60, {}, _gledalec_bere(), ob_izpustu=pokvarjeno)
    vrsta.dodaj(b'x', False)
    vrsta.dodaj(b'y', False)
    time.sleep(0.5)                                  # zahteva pade, neposlano je medtem 0
    vrsta.dodaj(b'kljuc', True)
    vrsta.zapri()
    assert vrsta.vzemi() == b'kljuc'


def test_kljuc_se_ne_pride_zahteva_se_ponovi():
    # 29. 11. 2026 05:15: izpust, kljuca 6 s ni -> ponovna zahteva namesto 5 s cakanja in smrti seje; gledalec je prazen (0 B).
    zahteve = []
    vrsta = z._VrstaSlik(60, {}, lambda: 0, ob_izpustu=lambda: zahteve.append(time.monotonic()))
    vrsta.dodaj(b'k', True)
    assert vrsta.vzemi() == b'k'
    vrsta._izpusti()                                 # izpust (kot ob prelivu), caka_kljuc
    t0 = time.monotonic()
    while time.monotonic() - t0 < 1.8:
        vrsta.dodaj(b'o', False)
        time.sleep(0.05)
    assert len(zahteve) >= 2, 'zahteva se mora ponoviti, dobljeno %d' % len(zahteve)


def test_stalen_gledalec_ne_sprozi_ponovitve():
    zahteve = []
    vrsta = z._VrstaSlik(60, {}, lambda: 1_200_000, ob_izpustu=lambda: zahteve.append(1))   # neposlano stoji
    vrsta._izpusti()
    t0 = time.monotonic()
    while time.monotonic() - t0 < 1.5:
        vrsta.dodaj(b'o', False)
        time.sleep(0.05)
    assert zahteve == []


def test_kljuc_pride_sam_brez_novega_procesa():
    # 30. 11. 2026: proces slike se je zamenjal ob vsakem izpustu, tudi ce je kljucni okvir takoj prisel sam
    # (test_zaslon_seja::test_konec_stare_seje_ne_podre_nove je na CI padal 2 od 3).
    zahteve = []
    vrsta = z._VrstaSlik(60, {}, lambda: 0, ob_izpustu=lambda: zahteve.append(1))   # gledalec bere, nic neposlanega
    vrsta._izpusti()
    vrsta.dodaj(b'kljuc', True)                      # kljuc pride takoj, pred preverbo branja
    time.sleep(z.KLJUC_PREVERBA_S + 0.4)
    assert zahteve == []
    assert vrsta.vzemi() == b'kljuc'


class _UbitProces:
    """Popen za _ProcesSlike: pretok iz bajtov; returncode je, kot ga vrne jedro procesu, ki ga je signal ubil sredi pisanja."""

    def __init__(self, podatki, koda=None):
        self.stdout = io.BytesIO(podatki)
        self.returncode = koda

    def poll(self):
        return self.returncode

    def terminate(self):
        if self.returncode is None:
            self.returncode = -15

    kill = terminate

    def wait(self, timeout=None):
        if self.returncode is None:
            raise z.subprocess.TimeoutExpired('ubit', timeout)
        return self.returncode


@pytest.mark.parametrize('kos', [3, 7, 64])
def test_zamenjava_procesa_ne_poslje_odrezane_slike(kos):
    # 1. 12. 2026 (test_zaslon_seja::test_konec_stare_seje_ne_podre_nove): stari proces slike je SIGTERM ubil sredi pisanja
    # slike (koda -15), rep je sel televizorju kot slika (»manjka cela slika«) in gledalec je nehal brati.
    stare = [slika(i, True) for i in range(3)]
    nove = [slika(10 + i, True) for i in range(3)]
    stari = _UbitProces(b''.join(stare) + slika(3, True)[:-1])      # zadnja slika odrezana
    procesi = iter([stari, _UbitProces(b''.join(nove))])
    proces = z._ProcesSlike(lambda: next(procesi))
    assert proces.znova() is True
    stari.returncode = -15                           # pospravljanje v ozadju (brez tekme z bralcem)
    dobljeno = [s for s, _ in z._slike(proces.stdout, kos, 'h264', None)]
    assert all(s in stare + nove for s in dobljeno), [s.hex() for s in dobljeno if s not in stare + nove]
    assert dobljeno[-len(nove):] == nove


def test_znova_sredi_branja_ne_poslje_prvega_dela_odrezane_slike():
    # PREGLED-136 #20: znova() med tekom branja, ko je prvi del S1 ze v _slike.zbrano.
    s0 = slika(0, True)
    s1 = slika(1, True)
    n0 = slika(10, True)
    pol_s1 = len(s1) // 2

    class _PrekinjenStdout:
        def __init__(self, prvi, drugi, ob_prvem):
            self._kosi = iter([prvi, drugi, b''])
            self._ob_prvem = ob_prvem
            self._st = 0

        def read(self, _n):
            self._st += 1
            if self._st == 2:
                self._ob_prvem()                     # znova() PO prvem branju, ko je zacetek S1 ze v _slike.zbrano
            return next(self._kosi, b'')

        def close(self):
            pass

    stari = _UbitProces(b'')
    nov = _UbitProces(n0)
    procesi = iter([stari, nov])
    proces = z._ProcesSlike(lambda: next(procesi))

    def preklopi():
        assert proces.znova() is True
        stari.returncode = -15

    stari.stdout = _PrekinjenStdout(s0 + s1[:pol_s1], s1[pol_s1:-1], preklopi)
    dobljeno = [s for s, _ in z._slike(proces.stdout, 64, 'h264', None)]
    assert dobljeno == [s0, n0], [s.hex() for s in dobljeno]


def test_aud_na_meji_kosa_brez_odvecne_nicle():
    # PREGLED-136 #21: 00 00 00 01 | 09 razdeljen med dva kosa ne sme dodati odvecnega bajta 0x00 prejsnji sliki.
    s0 = b'\x00\x00\x00\x01\x09\xf0\x00\x00\x01\x65\x80'
    odrezana = b'\x00\x00\x00\x01\x09\xf0\x00\x00\x01\x65'
    n0 = b'\x00\x00\x00\x01\x09\xf0\x00\x00\x01\x65\x8a'
    # kos = len(s0) + 4: prvi kos se konca z 00 00 00 01, bajt 09 je v naslednjem kosu.
    stari = _UbitProces(s0 + odrezana)
    procesi = iter([stari, _UbitProces(n0)])
    proces = z._ProcesSlike(lambda: next(procesi))
    assert proces.znova() is True
    stari.returncode = -15
    dobljeno = [s for s, _ in z._slike(proces.stdout, len(s0) + 4, 'h264', None)]
    assert all(s in (s0, n0) for s in dobljeno), [s.hex() for s in dobljeno]
    assert dobljeno[-1] == n0


def test_h264_sei_0x46_ni_hevc_aud():
    # PREGLED-136 #22: v H.264 je 0x46 veljaven SEI, ne HEVC AUD; ne sme oddati golega AUD brez rezine.
    s0 = b'\x00\x00\x00\x01\x09\xf0\x00\x00\x01\x46\x01\x02\x00\x00\x01\x65\x80'
    n0 = b'\x00\x00\x00\x01\x09\xf0\x00\x00\x01\x65\x8a'
    stari = _UbitProces(s0[:-1])
    procesi = iter([stari, _UbitProces(n0)])
    proces = z._ProcesSlike(lambda: next(procesi))
    assert proces.znova() is True
    stari.returncode = -15
    dobljeno = [s for s, _ in z._slike(proces.stdout, 64, 'h264', None)]
    assert dobljeno == [n0], [s.hex() for s in dobljeno]


@pytest.mark.parametrize('koda', [1, None])
def test_napacna_izhodna_koda_ali_rok_zavrze_odrezan_rep(koda):
    # PREGLED-136 #23: koda=1 (napaka) in koda=None (TimeoutExpired) zavrzeta odrezan rep.
    s0 = slika(0, True, 'hevc')
    odrezana = slika(1, True, 'hevc')[:-2]
    n0 = slika(10, True, 'hevc')
    stari = _UbitProces(s0 + odrezana)
    procesi = iter([stari, _UbitProces(n0)])
    proces = z._ProcesSlike(lambda: next(procesi))
    assert proces.znova() is True
    stari.returncode = koda
    dobljeno = [s for s, _ in z._slike(proces.stdout, 64, 'hevc', None)]
    assert all(s in (s0, n0) for s in dobljeno), [s.hex() for s in dobljeno]
    assert dobljeno[-1] == n0


def test_sunek_po_znova_ne_zavrze_svezega_kljuca():
    # 2. 12. 2026: sunek 15 slik iz cevi novega ffmpeg po znova() je napolnil vrsto (meja=6) v 0.2 ms in zavrgel svezi IDR,
    # kar je sprozilo zanko izpust_meja <-> znova(). Ko pisalec aktivno jemlje (~2 ms/sliko), vrsta pocaka do 20 ms.
    opis = {}
    vrsta = z._VrstaSlik(60, opis)
    # Simuliraj, da je pisalec ze vzel vsaj eno sliko pred znova().
    vrsta.dodaj(b'pred', True)
    assert vrsta.vzemi() == b'pred'
    dobljeno = []

    def pisalec():
        while True:
            s = vrsta.vzemi()
            if s is None:
                return
            dobljeno.append(s)
            time.sleep(0.002)

    nit = threading.Thread(target=pisalec)
    nit.start()
    try:
        sunek = [(f's{i}'.encode(), i == 0) for i in range(15)]
        for podatki, kljuc in sunek:
            vrsta.dodaj(podatki, kljuc)
        vrsta.zapri()
        nit.join(3)
    finally:
        vrsta.zapri()
        nit.join(3)
    assert not nit.is_alive()
    assert dobljeno == [p for p, _ in sunek]
    assert opis.get('izpust_meja', 0) == 0
    assert opis['izpuscene_slike'] == 0


def test_sunek_1080p60_idr_ne_sprozi_laznega_zastoja():
    # 2. 12. 2026 (sled.log): 1080p60 h264_vaapi IDR (165 KiB) + P-okvirji (do 322 KiB v TIOCOUTQ na 1 Gb/s LAN)
    # ne smejo sproziti izpust_zastoj, ker na 1 Gb/s LAN odtecejo v ~2.6 ms.
    opis = {}
    vrsta = z._VrstaSlik(60, opis, lambda: 322_000)
    vrsta.dodaj(b'idr', True)
    vrsta.dodaj(b'p1', False)
    vrsta.zapri()
    assert vrsta.vzemi() == b'idr'
    assert vrsta.vzemi() == b'p1'
    assert opis.get('izpust_zastoj', 0) == 0
    assert opis['izpuscene_slike'] == 0
