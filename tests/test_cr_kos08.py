"""Najdbe pregleda CodeRabbit, kos 08 (20. 12. 2026): Safeer Link - potrdilo naprave z dolgim imenom, naslov soseda
(Mesh), zajem KMS po menjavi uporabnika, ciscenje kopij »Nadaljuj tukaj«, shranjena vrsta posiljanja, programi za
televizor (skriti vnosi, dolge oznake, ujemanje procesov pred SIGTERM), izbira naprave za shrambo, skupina pretvorb,
Teamwork (stanje, odrezan popravek, naslov okna) in deveti sprotni tok.

Brez omrezja in brez naprav: lazni predmeti, zacasne mape, /proc in os.kill sta nadomescena (noben pravi proces ne dobi
signala), loginctl je nadomescen s funkcijo."""
import os
import sys
import threading
import time
import types
from unittest import mock

import pytest

from core import (link_delta, link_kms_pomocnik, link_kripto, link_mesh, link_nadaljuj, link_posiljanje,
                  link_pretok, link_pretvorba, link_programi, link_shramba, link_sprotno, link_teamwork)

ROK = 4.0


def _zapisi(pot, vsebina):
    os.makedirs(os.path.dirname(pot), exist_ok=True)
    with open(pot, "w", encoding="utf-8") as d:
        d.write(vsebina)
    return pot


# ---------------------------------------------------------------- potrdilo naprave: CN najvec 64 znakov (link_kripto)

def test_dolgo_ime_racunalnika_dobi_kljuc_in_potrdilo(tmp_path):
    # Ime racunalnika ima do 63 znakov; s predpono "Safeer Control " je CN presegel 64 in potrdilo ni nastalo.
    kljuc, potrdilo = str(tmp_path / "kljuc.pem"), str(tmp_path / "potrdilo.pem")
    link_kripto.ustvari_kljuc_in_potrdilo(kljuc, potrdilo, "r" * 63)
    assert os.path.getsize(kljuc) > 0 and os.path.getsize(potrdilo) > 0


def test_ime_za_openssl_ne_preseze_meje_cn():
    assert len("Safeer Control " + link_kripto._ime_za_subj("r" * 80)) <= 64


def test_kratko_ime_ostane_v_cn_nespremenjeno(tmp_path):
    # Ze izdana potrdila in imena do 49 znakov: CN je tak kot prej (identitete naprav se ne spremenijo).
    x509 = pytest.importorskip("cryptography.x509")
    ime = "pisarna-" + "a" * 41                      # 49 znakov: zadnja dolzina, ki je delovala ze prej
    potrdilo = str(tmp_path / "potrdilo.pem")
    link_kripto.ustvari_kljuc_in_potrdilo(str(tmp_path / "kljuc.pem"), potrdilo, ime)
    with open(potrdilo, "rb") as d:
        subjekt = x509.load_pem_x509_certificate(d.read()).subject.rfc4514_string()
    assert subjekt == "CN=Safeer Control " + ime
    assert link_kripto._ime_za_subj("Moj racunalnik") == "Moj racunalnik"


# ---------------------------------------------------------------- Mesh: naslov soseda iz dohodne povezave (link_mesh)

def _mesh(znan):
    m = object.__new__(link_mesh.MeshPovezovalec)
    m._zaklep = threading.Lock()
    m._znani = {"sosed": {"naslov": znan}}
    m.zapomnjeno = []
    m.zapomni = lambda hid, naslov: m.zapomnjeno.append((hid, naslov))
    return m


def test_nov_naslov_soseda_ki_je_podniz_starega_se_zapomni():
    m = _mesh("wss://10.0.0.12:8990/cast/ws")
    m._ob_sosedu("sosed", "10.0.0.1")
    assert m.zapomnjeno == [("sosed", "10.0.0.1")], "star naslov 10.0.0.12 bi ostal zapomnjen"


def test_isti_naslov_soseda_se_ne_zapise_znova():
    m = _mesh("wss://10.0.0.12:8990/cast/ws")
    m._ob_sosedu("sosed", "10.0.0.12")                       # dohodna povezava: samo IP
    m._ob_sosedu("sosed", "wss://10.0.0.12:8990/cast/ws")    # odhodna povezava: cel naslov
    assert m.zapomnjeno == []
    m6 = _mesh("wss://[fd00::12]:8990/cast/ws")
    m6._ob_sosedu("sosed", "fd00::12")
    m6._ob_sosedu("sosed", "fd00::1")
    assert m6.zapomnjeno == [("sosed", "fd00::1")]


# ---------------------------------------------------------------- KMS: seja med zajemom brez predpomnilnika

def test_seja_med_zajemom_ne_vrne_starega_lastnika(monkeypatch):
    # Uporabnik A zajema; aktivna seja je pravkar postala seja uporabnika B. Predpomnjeni A (do 2 s) bi zajem pustil teci.
    monkeypatch.setattr(link_kms_pomocnik, "_seja", (time.monotonic(), 1000, "x11"))
    monkeypatch.setattr(link_kms_pomocnik, "_lastnik_aktivne_seje", lambda: (1001, "x11"))
    assert link_kms_pomocnik._seja_med_zajemom() == (1001, "x11")


def test_ena_neuspela_poizvedba_seje_ne_ustavi_zajema():
    """Pregled 20. 12. 2026: loginctl brez odgovora (obremenjen sistem) ni razlog za crn zaslon."""
    u = link_kms_pomocnik._ustavi_zajem
    assert u(1000, "x11", 1000, 0) == (False, 0)
    assert u(None, "", 1000, 0) == (False, 1)
    assert u(None, "", 1000, 1) == (False, 2)
    assert u(1000, "x11", 1000, 2) == (False, 0)              # uspesna poizvedba stetje ponastavi
    assert u(None, "", 1000, link_kms_pomocnik.NAJVEC_NEUSPEHOV_SEJE - 1)[0] is True
    assert u(1001, "x11", 1000, 0)[0] is True                 # izrecno drug lastnik: takoj
    assert u(1000, "tty", 1000, 0)[0] is True                 # nedovoljen tip seje: takoj
    assert u(None, "x11", 1000, 0)[0] is True                 # seja brez lastnika: takoj


def _loginctl(monkeypatch, koda, izpis=""):
    import subprocess
    monkeypatch.setattr(link_kms_pomocnik.subprocess, "run",
                        lambda ukaz, **k: subprocess.CompletedProcess(ukaz, koda, izpis, ""))


def test_brez_aktivne_seje_zajem_ustavi_takoj(monkeypatch):
    """Najdba S2 (24. 12. 2026): loginctl izrecno pove, da aktivne seje ni - to ni neuspela poizvedba (~3 s zajema)."""
    _loginctl(monkeypatch, 0)
    assert link_kms_pomocnik._ustavi_zajem(*link_kms_pomocnik._lastnik_aktivne_seje(), 1000, 0)[0] is True
    _loginctl(monkeypatch, 1)                                 # loginctl ni odgovoril: se vedno prezivi
    assert link_kms_pomocnik._ustavi_zajem(*link_kms_pomocnik._lastnik_aktivne_seje(), 1000, 0) == (False, 1)


def test_zanka_zajema_uporablja_presojo_z_neuspehi():
    vir = open(link_kms_pomocnik.__file__, encoding="utf-8").read()
    assert "ustavi, neuspehi = _ustavi_zajem(lastnik, tip, uid, neuspehi)" in vir
    assert "if lastnik != uid or tip not in DOVOLJENI_TIPI_SEJE:\n                print(\"kms: zajem ustavljen" not in vir


# ---------------------------------------------------------------- »Nadaljuj tukaj«: ciscenje kopij (link_nadaljuj)

def test_ciscenje_ne_izbrise_mape_ki_jo_drug_prenos_sestavlja(tmp_path):
    mapa = str(tmp_path / "pp")
    v_delu = os.path.join(mapa, "naprava", "a" * 32)
    prosta = os.path.join(mapa, "naprava", "b" * 32)
    for m in (v_delu, prosta):
        _zapisi(os.path.join(m, "kopija"), "x" * 1000)
    zaklep = link_nadaljuj._zaklep(v_delu)                   # tako mapo drzi nadaljuj_tukaj med prenosom
    assert zaklep.acquire(blocking=False)
    try:
        link_nadaljuj.pocisti_predpomnilnik(mapa, najvec=0)
    finally:
        zaklep.release()
    assert os.path.isfile(os.path.join(v_delu, "kopija")), "mapa tekocega prenosa je bila izbrisana"
    assert not os.path.exists(prosta), "neuporabljena kopija nad mejo mora iti"
    link_nadaljuj.pocisti_predpomnilnik(mapa, najvec=0)      # po koncu prenosa je mapa spet navaden kandidat
    assert not os.path.exists(v_delu)


# ---------------------------------------------------------------- vrsta posiljanja: posnetek in zapis (link_posiljanje)

def test_star_posnetek_vrste_ne_prepise_novejsega(tmp_path):
    datoteka = _zapisi(str(tmp_path / "film.mkv"), "x" * 10)
    shramba = str(tmp_path / "vrsta.json")
    p = link_posiljanje.Posiljanje(lambda *a: (True, {}), shramba=shramba)
    posiljka = link_posiljanje.Posiljka("tv-1", "TV", [datoteka], 0)
    p._posiljke[posiljka.id] = posiljka
    pravi = p._zaklep_shrambe

    class Zaklep:
        """Tik preden prva nit dobi zaklep shrambe, posiljka konca in druga shranitev zapise vrsto brez nje."""
        prvic = True

        def __enter__(self):
            if Zaklep.prvic:
                Zaklep.prvic = False
                posiljka.stanje = "poslano"
                p._shrani()
            return pravi.__enter__()

        def __exit__(self, *a):
            return pravi.__exit__(*a)

    p._zaklep_shrambe = Zaklep()
    p._shrani()
    assert not os.path.exists(shramba), "koncana posiljka se je vrnila v shranjeno vrsto: " + open(shramba).read()


# ---------------------------------------------------------------- programi za televizor (link_programi)

VNOS = "[Desktop Entry]\nType=Application\nName=%s\nExec=%s\n"


def test_skrit_uporabnikov_vnos_zasenci_sistemskega(tmp_path):
    uporabnik, sistem = str(tmp_path / "uporabnik"), str(tmp_path / "sistem")
    _zapisi(os.path.join(uporabnik, "igra.desktop"), VNOS % ("Igra", "igra") + "NoDisplay=true\n")
    _zapisi(os.path.join(sistem, "igra.desktop"), VNOS % ("Igra", "igra"))
    _zapisi(os.path.join(sistem, "urejevalnik.desktop"), VNOS % ("Urejevalnik", "urejevalnik"))
    p = link_programi.Programi(True, mape=[uporabnik, sistem])
    assert [e["id"] for e in p.seznam(z_ikonami=False)["items"]] == ["app:urejevalnik.desktop"]
    with mock.patch.object(link_programi.shutil, "which", return_value=None):      # nic se ne zazene niti ob napaki
        assert p.zazeni("app:igra.desktop") is False


def test_pokvarjen_uporabnikov_vnos_ne_skrije_delujocega_sistemskega(tmp_path):
    uporabnik, sistem = str(tmp_path / "uporabnik"), str(tmp_path / "sistem")
    _zapisi(os.path.join(uporabnik, "igra.desktop"), VNOS % ("Igra", "igra") + "TryExec=/ni/tega/programa-123\n")
    _zapisi(os.path.join(uporabnik, "risar.desktop"), "to ni vnos namizja\n")
    _zapisi(os.path.join(sistem, "igra.desktop"), VNOS % ("Igra", "igra"))
    _zapisi(os.path.join(sistem, "risar.desktop"), VNOS % ("Risar", "risar"))
    p = link_programi.Programi(True, mape=[uporabnik, sistem])
    assert sorted(e["id"] for e in p.seznam(z_ikonami=False)["items"]) == ["app:igra.desktop", "app:risar.desktop"]


def test_katalog_nima_skrajsane_oznake(tmp_path):
    dolgo = "org.primer." + "zelodolgoime" * 5 + ".desktop"          # oznaka "app:<ime>" ima vec kot 64 znakov
    _zapisi(str(tmp_path / dolgo), VNOS % ("Dolgi", "dolgi"))
    _zapisi(str(tmp_path / "kratek.desktop"), VNOS % ("Kratek", "kratek"))
    katalog = link_programi.Programi(True, mape=[str(tmp_path)]).katalog_v1()
    assert "app:kratek.desktop" in katalog
    assert all(k.endswith(".desktop") and len(k) <= 64 for k in katalog), sorted(katalog)


def _lazni_proc(ukazne_vrstice):
    """Nadomestki za /proc tega uporabnika: {pid: [argumenti]}."""
    prava_listdir, pravi_stat, pravi_open = os.listdir, os.stat, open

    def listdir(pot="."):
        return [str(pid) for pid in ukazne_vrstice] if pot == "/proc" else prava_listdir(pot)

    def stat(pot, *a, **k):
        if str(pot).startswith("/proc/"):
            return types.SimpleNamespace(st_uid=os.getuid())
        return pravi_stat(pot, *a, **k)

    def odpri(pot, *a, **k):
        if str(pot).startswith("/proc/"):
            import io
            return io.BytesIO("\0".join(ukazne_vrstice[int(str(pot).split("/")[2])]).encode() + b"\0")
        return pravi_open(pot, *a, **k)

    return (mock.patch.object(link_programi.os, "listdir", listdir), mock.patch.object(link_programi.os, "stat", stat),
            mock.patch.object(link_programi, "open", odpri, create=True))


def test_zapri_ne_poslje_sigterm_programu_z_daljsim_id(tmp_path):
    _zapisi(str(tmp_path / "org.gnome.Text.desktop"), VNOS % ("Besedilo", "/usr/bin/flatpak run org.gnome.Text"))
    p = link_programi.Programi(True, mape=[str(tmp_path)])
    procesi = {
        900001: ["/app/bin/text", "--gapplication-app-id", "org.gnome.Text"],                 # ta program
        # Id kot del poti se se ujema (tako se prepozna program Flatpak brez id v argumentih); to ostaja tudi pri tujem
        # programu, ki ima odprto pot z istim id - ta del najdbe NI odpravljen (glej porocilo).
        900002: ["/app/bin/x", "--user-data-dir=/home/u/.var/app/org.gnome.Text/config"],
        900003: ["/app/bin/gnome-text-editor", "--class=org.gnome.TextEditor"],               # drug program
        900004: ["/app/bin/devel", "org.gnome.Text.Devel"],                                   # drug program
        900005: ["/usr/bin/nekaj", "moj-org.gnome.Text"],                                     # drug program
    }
    ubiti = []
    l, s, o = _lazni_proc(procesi)
    with l, s, o, mock.patch.object(link_programi.os, "kill", lambda pid, sig: ubiti.append(pid)):
        assert p.zapri("app:org.gnome.Text.desktop") == 2
    assert sorted(ubiti) == [900001, 900002], "SIGTERM je dobil proces drugega programa"


# ---------------------------------------------------------------- pot do naprave: napaka preverbe potrdila (link_pretok)

def _napacna_preverba(naslov, rok):
    raise ValueError("Port could not be cast to integer value as ':12:8991'")      # tako pade link_tls pri IPv6


def test_napaka_preverbe_potrdila_ne_prepreci_poti_prek_releja():
    rele = types.SimpleNamespace(vrata=45001)
    preverbe = []

    def potrdilo(naslov, rok):
        preverbe.append(naslov)
        if "127.0.0.1" in naslov:
            return "f" * 64, "kljuc-naprave"
        return _napacna_preverba(naslov, rok)

    p = link_pretok.LokalniPretok(rele_za=lambda cilj: rele, potrdilo=potrdilo)
    vir = link_pretok.Vir("https://[fd00::12]:8991", "a" * 64, "zeton", "share:0:film.mkv", "kljuc-naprave")
    with mock.patch("core.link_rele.id_iz_kljuca", return_value="naprava"), \
            mock.patch.dict(os.environ, {"SAFEER_GLOBAL_LINK": "1"}):
        pot = p.pot(vir, zdaj=1000.0)
    assert preverbe == ["wss://fd00::12:8991/", "wss://127.0.0.1:45001/"]
    assert (pot.gostitelj, pot.vrata, pot.odtis) == ("127.0.0.1", 45001, "f" * 64)


def test_napaka_preverbe_potrdila_nikoli_ne_da_zaupanja():
    # Zaprto ob napaki: ne neposredna pot ne rele ne dobita poti, ce potrdila ni bilo mogoce preveriti.
    p = link_pretok.LokalniPretok(rele_za=lambda cilj: types.SimpleNamespace(vrata=45001), potrdilo=_napacna_preverba)
    vir = link_pretok.Vir("https://[fd00::12]:8991", "a" * 64, "zeton", "share:0:film.mkv", "kljuc-naprave")
    with mock.patch("core.link_rele.id_iz_kljuca", return_value="naprava"), \
            mock.patch.dict(os.environ, {"SAFEER_GLOBAL_LINK": "1"}):
        assert p.pot(vir, zdaj=1000.0) is None
    assert p._odtisi_releja == {}


# ---------------------------------------------------------------- shramba: izbira naprave (link_shramba)

def test_naprava_ki_ne_odgovori_ne_ustavi_izbire_cilja():
    naprave = [{"id": "pade", "zmoznosti": ["files"], "platforma": "android"},
               {"id": "cudna", "zmoznosti": ["files"], "platforma": "android"},
               {"id": "zdrava", "zmoznosti": ["files"], "platforma": "android"}]

    def vprasaj(nid, dejanje, parametri):
        if nid == "pade":
            raise TimeoutError("naprava ne odgovori")
        return {"ok": True, "data": {"disk": {"prosto": None if nid == "cudna" else 10 ** 12}}}

    assert link_shramba.izberi_cilj(naprave, vprasaj, 1000)["id"] == "zdrava"


# ---------------------------------------------------------------- pretvorba: skupina se vedno zakljuci (link_pretvorba)

def test_skupina_se_zakljuci_tudi_ce_razporejanje_pade(tmp_path):
    video = _zapisi(str(tmp_path / "a.mkv"), "x" * 100)

    def naprave():
        raise RuntimeError("seznam naprav ni na voljo")

    p = link_pretvorba.Pretvorba(naprave, lambda *a: {"ok": False}, None, cakaj=0.01, sonda=lambda pot: None, ffmpeg="")
    g = link_pretvorba.Skupina([link_pretvorba.Opravilo(video)])
    nit = threading.Thread(target=p._razdeli, args=(g,), daemon=True)
    with mock.patch.object(threading, "excepthook", lambda *a: None):     # stara koda: izjema niti ni del izpisa
        nit.start()
        nit.join(ROK)
    assert not nit.is_alive()
    assert g.koncana, "skupina je ostala za vedno nedokoncana"
    assert [(o.stanje, o.napaka) for o in g.opravila] == [("napaka", "seznam naprav ni na voljo")]


# ---------------------------------------------------------------- Teamwork (link_teamwork)

def test_stanje_prezivi_prijavo_naprave_med_branjem():
    tw = object.__new__(link_teamwork.Teamwork)
    tw._zaklep = threading.Lock()
    tw._udelezbe = {}
    tw.zdaj = lambda: 100.0
    seja = link_teamwork._Seja("oznaka", "/tmp/ni-datoteke/porocilo.odt")

    class Zapis(dict):
        """Med branjem udelezencev se prijavi nova naprava (prijava tece pod zaklepom seje, stanje() ga nima)."""

        def get(self, kljuc, privzeto=None):
            seja.udelezenci.setdefault("tablica", {"ime": "Tablica", "odprto": True, "cas": 100.0})
            return dict.get(self, kljuc, privzeto)

    seja.udelezenci["telefon"] = Zapis(ime="Telefon", odprto=True, cas=100.0)
    tw._seje = {"oznaka": seja}
    izid = tw.stanje()
    assert izid["ok"] and izid["datoteke"][0]["ime"] == "porocilo.odt"
    assert "Telefon" in izid["datoteke"][0]["drugi"]


@pytest.mark.parametrize("ostanek", [b"\x00", b"\x00\x00", b"\x00\x00\x01"])
def test_odrezano_polje_dolzine_je_napaka_popravka(tmp_path, ostanek):
    telo = tmp_path / "telo"
    telo.write_bytes(link_teamwork.MAGIJA + ostanek)
    with pytest.raises(link_delta.NapakaDelte) as napaka:
        link_teamwork.preberi_glavo(str(telo))
    assert str(napaka.value) == "napacna_glava"


def test_prazno_polje_dolzine_ostane_napacna_glava(tmp_path):
    telo = tmp_path / "telo"
    telo.write_bytes(link_teamwork.MAGIJA)
    with pytest.raises(link_delta.NapakaDelte) as napaka:
        link_teamwork.preberi_glavo(str(telo))
    assert str(napaka.value) == "napacna_glava"


def test_ime_datoteke_v_naslovu_okna_samo_kot_cela_beseda():
    okno = lambda naslov: [{"ime": naslov, "program": "Gedit"}]      # noqa: E731
    assert link_teamwork.program_okna("/d/a.txt", okno("data.txt - gedit")) is None
    assert link_teamwork.program_okna("/d/ata.txt", okno("podata.txt - gedit")) is None
    for naslov in ("a.txt - gedit", "*a.txt (~/d) - gedit", "/d/a.txt", "gedit: a.txt"):
        assert link_teamwork.program_okna("/d/a.txt", okno(naslov)) == "Gedit", naslov


# ---------------------------------------------------------------- sprotni tok: deveti tok (link_sprotno)

def test_deveti_tok_ne_ustavi_storitve(tmp_path):
    s = link_sprotno.Sprotno(mapa=str(tmp_path / "pretok"), ffmpeg=sys.executable, vaapi=lambda: None)
    s._zazeni_posrednik = lambda: 1
    s._pretvarjaj = lambda *a, **k: None
    s._zazeni_strazo = lambda: None
    stari = []
    for i in range(link_sprotno.NAJVEC_TOKOV):
        t = link_sprotno.Tok("star-%d" % i, str(tmp_path / ("star-%d.mp4" % i)))
        t.koncano = True                                    # koncan tok ostane v seznamu, dokler ga naprava ne ustavi
        s.tokovi[t.id] = t
        stari.append(t)
    streznik = types.SimpleNamespace(sprotno=None, zazeni=lambda: None, osnova=lambda naslov: "https://127.0.0.1:1",
                                     odtis="0" * 64, zeton_za=lambda kdo: "zeton")
    izid = {}

    def zacni():
        # Prostor na disku ni predmet preizkusa: na polnem racunalniku bi zacni() pravilno javil »ni_prostora«.
        with mock.patch.object(link_sprotno, "dovoljeni_naslovi", return_value=["127.0.0.1"]), \
                mock.patch.object(link_sprotno, "prosto", return_value=1 << 50):
            izid["o"] = s.zacni({"url": "http://127.0.0.1:9/film.mkv", "name": "film.mkv", "duration_ms": 1000}, "tv-1",
                                streznik)

    nit = threading.Thread(target=zacni, daemon=True)
    nit.start()
    nit.join(ROK)
    assert not nit.is_alive(), "zacni() je obvisel v zaklepu tokov (ustavi() znotraj zaklepa)"
    assert len(s.tokovi) == link_sprotno.NAJVEC_TOKOV and izid["o"]["id"] in s.tokovi
    assert stari[0].id not in s.tokovi and stari[1].id in s.tokovi, "umakne se najstarejsi tok"
    assert s._kljucavnica.acquire(timeout=1), "zaklep tokov je ostal zaseden"
    s._kljucavnica.release()
