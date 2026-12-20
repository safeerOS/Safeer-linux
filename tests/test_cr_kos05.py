"""Najdbe pregleda CodeRabbit, kos 05 (20. 12. 2026): Safeer Agent (naslov modela, seje), Scit (adblock), nastavitve
(selitve), zvocniki DLNA, Safeer DRM (main.js) ter okni PretvoriZaTv in PonudnikiProgramov.

Brez omrezja in brez naprav: vticnice, odgovori HTTP, model in Link so lazni predmeti; nastavitve so v zacasnih mapah.
JavaScript (main.js, QML) tece v node (tests/test_cr_kos05.js) - Qt in Electron tu ne teceta. KOS05_KOREN = koren
drugega drevesa za del v node (dokaz, da brez popravkov pade); Python se uvozi iz drevesa, v katerem tece pytest."""
import functools
import http.client
import io
import json
import os
import pathlib
import shutil
import subprocess
import threading
import types
import urllib.error
import urllib.request

import pytest

from core import adblock, config, dlna_zvocniki as dlna
from core.agent import izvajanje, nastavitve, seja, storitev

TU = pathlib.Path(__file__).resolve().parents[1]
KOREN = pathlib.Path(os.environ.get("KOS05_KOREN") or TU)
potrebuje_node = pytest.mark.skipif(shutil.which("node") is None, reason="node ni namescen")


# ---------------------------------------------------------------- Safeer Agent: naslov modela (core/agent/nastavitve.py)

@pytest.mark.parametrize("gostitelj", ["134744072", "0x8080808", "01002004010", "0", "0x",
                                       "\uff11\uff13\uff14\uff17\uff14\uff14\uff10\uff17\uff12", "example\u3002com"])
def test_stevilski_zapis_javnega_naslova_ni_domace_omrezje(gostitelj):
    # 134744072 = 8.8.8.8: ipaddress ga zavrne, sistem ga razresi - prej je kot »ime brez pike« veljal za domace omrezje.
    # Zadnja dva: stevke polne sirine in ideografska pika, ki ju IDNA ob povezavi pretvori v 134744072 in example.com.
    assert not nastavitve.domace_omrezje(gostitelj)
    with pytest.raises(ValueError, match="http"):
        nastavitve.preveri_naslov("http://%s:8085" % gostitelj)


def test_domaci_naslovi_in_imena_ostanejo_dovoljeni():
    for naslov in ("http://telefon:8085", "http://192.168.1.5:8085", "http://127.0.0.1:8085", "http://nas.local",
                   "http://tv2:8085", "http://[::1]:8085", "https://134744072:8085", "https://model.example"):
        assert nastavitve.preveri_naslov(naslov) == naslov
    assert not nastavitve.domace_omrezje("8.8.8.8") and not nastavitve.domace_omrezje("model.example")


# ---------------------------------------------------------------- Safeer Agent: seje (core/agent/storitev.py)

NAPRAVE = [{"id": "n-tv", "ime": "Dnevna soba", "platforma": "tv", "vrsta": "screen"},
           {"id": "n-tab", "ime": "Tablica", "platforma": "tablet", "vrsta": "screen"},
           {"id": "n-tel", "ime": "Telefon", "platforma": "phone", "vrsta": "screen"}]
ROK = 10


class _Agent:
    """Lazni Link in lazni model: stavek »pocasi ...« caka v razumevanju, dokler ga preizkus ne spusti."""

    def __init__(self):
        self.klici, self.odgovori = [], []
        self.v_modelu, self.spusti = threading.Event(), threading.Event()

    def ukaz(self, nid, dejanje, parametri):
        self.klici.append((nid, dejanje, parametri))
        return {"ok": True}

    def model(self, sporocila, _shema):
        if sporocila[-1]["content"].startswith("pocasi"):
            self.v_modelu.set()
            assert self.spusti.wait(ROK), "preizkus modela ni spustil"
        return {"naloge": [{"dejanje": "pavza", "naprava": "tukaj", "kaj": ""}]}

    def seja(self, **k):
        return seja.Seja(izvajalec=izvajanje.Izvajalec(lambda: NAPRAVE, self.ukaz), klic_modela=self.model, **k)

    def vprasaj(self, parametri):
        konec = threading.Event()

        def koncaj(odgovor):
            self.odgovori.append((parametri.get("text"), odgovor))
            konec.set()
        storitev.vprasaj(parametri, "n-tel", koncaj, lambda ok, besedilo="", data=None, koda="": {
            "ok": ok, "besedilo": besedilo, "data": data or {}}, v_ozadju=True)
        return konec


@pytest.fixture
def agent(monkeypatch, tmp_path):
    monkeypatch.setattr(nastavitve, "MAPA", str(tmp_path / "safeer-agent"))       # nikoli prave ~/.config
    monkeypatch.delenv("SAFEER_AGENT", raising=False)
    a = _Agent()
    monkeypatch.setattr(storitev, "nova_seja", a.seja)
    monkeypatch.setattr(storitev, "_seje", {})
    monkeypatch.setattr(storitev, "_zadnjic", {})
    yield a
    a.spusti.set()


def test_drugo_narocilo_ne_zamenja_tukaj_narocilu_v_teku(agent):
    # Narocilo A (tukaj = televizor) caka v razumevanju; narocilo B istega posiljatelja ima tukaj = tablica.
    konec_a = agent.vprasaj({"text": "pocasi pavza", "here": "n-tv"})
    assert agent.v_modelu.wait(ROK)
    konec_b = agent.vprasaj({"text": "pavza", "here": "n-tab"})
    agent.spusti.set()
    assert konec_a.wait(ROK) and konec_b.wait(ROK)
    koraki = {besedilo: odgovor["data"]["steps"] for besedilo, odgovor in agent.odgovori}
    assert koraki["pocasi pavza"][0]["task"]["naprava"] == "tukaj" and koraki["pocasi pavza"][0]["ok"]
    # Vsako narocilo je doseglo SVOJO napravo: A televizor (prej tablico, ker je B vmes zamenjal »tukaj«), B tablico.
    assert sorted(k[0] for k in agent.klici) == ["n-tab", "n-tv"], agent.klici
    assert agent.klici[0][0] == "n-tv", "narocili istega posiljatelja teceta po vrsti"


def test_izpodrinjena_seja_je_ustavljena_in_stop_jo_doseze(agent):
    konec_a = agent.vprasaj({"text": "pocasi pavza", "here": "n-tv"})            # neomejena seja caka v razumevanju
    assert agent.v_modelu.wait(ROK)
    stara = storitev._seje["n-tel"]
    konec_b = agent.vprasaj({"text": "pavza", "here": "n-tab", "minutes": 5})    # izrecno trajanje: nova seja
    assert konec_b.wait(ROK)
    assert storitev._seje["n-tel"] is not stara
    konec_stop = agent.vprasaj({"stop": True})
    assert konec_stop.wait(ROK)
    agent.spusti.set()
    assert konec_a.wait(ROK)
    # Staro narocilo po »Agent je ustavljen« ne poslje vec nobenega ukaza napravi.
    assert not stara.tece()
    assert [k[0] for k in agent.klici] == ["n-tab"], agent.klici
    koraki_a = dict(agent.odgovori)["pocasi pavza"]["data"]["steps"]
    assert [(k["ok"], k["text"]) for k in koraki_a] == [(False, "Ustavljeno.")]


def test_seja_brez_izrecnega_trajanja_ostane_ista(agent):
    s = storitev._seja("n-x", None)
    assert storitev._seja("n-x", None) is s and s.tece()
    nova = storitev._seja("n-x", 5)
    assert nova is not s and not s.tece() and nova.tece() and nova.trajanje_min == 5


def test_lupa_vsako_narocilo_tece_s_svojim_izvajalcem(agent, monkeypatch):
    # vprasaj_tukaj (iskalna lupa): seja »lupa« je skupna, izvajalec in »tukaj« pa sta od narocila.
    from core import agent as agent_paket
    monkeypatch.setattr(agent_paket, "NA_VOLJO_V_IZDAJI", True)
    nastavitve._pisi("naslov", "http://192.0.2.7:8085")           # zacasna mapa; model je lazen, omrezja ni
    klici = {"a": [], "b": []}

    def izvajalec(ime):
        naprave = [{"id": "pc-" + ime, "ime": "Racunalnik", "platforma": "linux", "vrsta": "control", "ta": True}]
        return izvajanje.Izvajalec(lambda: naprave, lambda nid, d, p: klici[ime].append(nid) or {"ok": True})
    izidi = {}
    nit_a = threading.Thread(target=lambda: izidi.update(a=storitev.vprasaj_tukaj("pocasi pavza", izvajalec("a"))), daemon=True)
    nit_a.start()
    assert agent.v_modelu.wait(ROK)
    nit_b = threading.Thread(target=lambda: izidi.update(b=storitev.vprasaj_tukaj("pavza", izvajalec("b"))), daemon=True)
    nit_b.start()
    nit_b.join(0.3)                                  # staro: B je ta cas ze zamenjal izvajalca in »tukaj« seje
    agent.spusti.set()
    nit_a.join(ROK)
    nit_b.join(ROK)
    assert not nit_a.is_alive() and not nit_b.is_alive()
    assert izidi["a"]["ok"] and izidi["b"]["ok"], izidi
    assert klici == {"a": ["pc-a"], "b": ["pc-b"]}, klici


# ---------------------------------------------------------------- Scit: nevarne strani in lazne banke (core/adblock.py)

@pytest.fixture
def scit():
    dovoljeni = set(adblock._fake_bank_allowed_hosts)
    primerjalniki = list(adblock._extra_threat_matchers)
    adblock._fake_bank_allowed_hosts.clear()
    yield
    adblock._fake_bank_allowed_hosts.clear()
    adblock._fake_bank_allowed_hosts.update(dovoljeni)
    adblock._extra_threat_matchers[:] = primerjalniki


def test_izjema_za_preverjanje_cloudflare_ne_skrije_zlonamerne_kode(scit):
    vrste = {"https://challenges.cloudflare.com/zlo.exe": "malware", "https://cdn.cloudflare.com/c2": "botnet_c2",
             "https://www.cloudflare.com/vaba": "phishing", "https://x.ai/oglas": "ads"}
    adblock.register_threat_matcher(vrste.get)
    assert adblock.is_threat_domain("https://challenges.cloudflare.com/zlo.exe")
    assert adblock.is_threat_domain("https://cdn.cloudflare.com/c2")
    # Izjema ostane za vse, kar ni zlonamerna koda ali C2: preverjanje (Turnstile) in prijava delata naprej.
    assert not adblock.is_threat_domain("https://www.cloudflare.com/vaba")
    assert not adblock.is_threat_domain("https://x.ai/oglas")
    assert not adblock.is_threat_domain("https://challenges.cloudflare.com/turnstile/v0/api.js")
    assert not adblock.is_ad_domain("https://challenges.cloudflare.com/zlo.exe")


def test_nadaljevanje_mimo_opozorila_velja_za_eno_lokalno_datoteko(scit):
    znaki = {"host": "", "scheme": "file", "password": True, "title": "NLB Klik"}
    prva, druga = "file:///home/u/Prejemi/NLB_Klik.html", "file:///home/u/Prejemi/druga_priponka.html"
    assert adblock.fake_bank_page_verdict(prva, znaki).reason == "local"
    adblock.allow_fake_bank_host(prva)
    assert adblock.is_fake_bank_host_allowed(prva) and adblock.is_fake_bank_host_allowed(prva + "#prijava")
    assert adblock.fake_bank_page_verdict(prva, znaki) is None
    # Druga priponka (in strani data:/blob:) opozorilo se vedno dobi.
    assert not adblock.is_fake_bank_host_allowed(druga)
    assert adblock.fake_bank_page_verdict(druga, znaki).bank_id == "nlb"
    blob = "blob:null/3f0c"
    assert not adblock.is_fake_bank_host_allowed(blob)
    assert adblock.fake_bank_page_verdict(blob, dict(znaki, scheme="blob")).bank_id == "nlb"
    # Izbira za gostitelja na spletu ostane, kot je bila.
    adblock.allow_fake_bank_host("https://nlb-klik-varnost.net/x")
    assert adblock.is_fake_bank_host_allowed("nlb-klik-varnost.net") and adblock.fake_bank_verdict("https://nlb-klik-varnost.net/") is None


# ---------------------------------------------------------------- Nastavitve: selitve pridejo na disk (core/config.py)

def test_selitve_gnezdenih_nastavitev_se_zapisejo_na_disk(tmp_path):
    pot = tmp_path / "settings.json"
    pot.write_text(json.dumps({
        "language": "sl", "default_bookmarks_removed": True,
        "integrations": {"youtube": {"url": "https://www.youtube.com", "enabled": True},
                         "moja": {"url": "https://moja.example", "name": "Moja", "enabled": True}},
        "custom_portals": [{"id": "p9", "title": "Filmi", "url": "https://hydrahd.ws/"}],
        "user_scripts": [{"id": "sample_banner_cleaner", "enabled": True, "code": ""}],
    }), encoding="utf-8")
    prvi = config.ConfigManager(str(tmp_path))
    katalog = prvi.settings["integrations_katalog"]
    ponujene = [k for k in katalog if k in prvi.settings["integrations"]]
    assert ponujene, "storitve, oznacene kot ponujene (integrations_katalog), morajo biti tudi v integrations"
    disk = json.loads(pot.read_text(encoding="utf-8"))
    # Prej: integrations_katalog je bil zapisan, selitve v gnezdenih slovarjih pa ne (deljeni predmeti z »znanim stanjem«).
    assert disk["integrations_katalog"] == katalog
    assert "youtube" not in disk["integrations"] and disk["integrations"]["moja"]["url"] == "https://moja.example"
    assert [k for k in ponujene if k not in disk["integrations"]] == []
    assert disk["custom_portals"][0]["url"] == "https://365.rtvslo.si" and disk["custom_portals"][0]["title"] == "RTV 365"
    assert disk["user_scripts"][0]["enabled"] is False
    # Po ponovnem zagonu so ponujene storitve se vedno tu (prej oznacene kot ponujene, a brez vnosa - niso se vrnile).
    drugi = config.ConfigManager(str(tmp_path))
    assert [k for k in ponujene if k not in drugi.settings["integrations"]] == []
    assert drugi.settings["integrations"] == prvi.settings["integrations"]


# ---------------------------------------------------------------- Zvocniki DLNA (core/dlna_zvocniki.py)

class _Ura:
    def __init__(self):
        self.t = 1000.0

    def monotonic(self):
        return self.t


class _Kaplja:
    """Odgovor naprave, ki poslje en bajt vsake 4 s (vsako branje vticnice je pod rokom 5 s) in nikoli ne konca."""

    def __init__(self, ura):
        self.ura, self.zaprt = ura, False

    def read1(self, n=-1):
        self.ura.t += 4.0
        assert self.ura.t < 1000.0 + 600, "branje odgovora ni casovno omejeno (10 minut navideznega casa)"
        return b"x"

    def read(self, n=-1):
        # http.client: read(n) se vrne sele z n bajti ali ob koncu povezave.
        return b"".join(self.read1() for _ in range(n if n and n > 0 else 1 << 30))

    def close(self):
        self.zaprt = True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


@pytest.fixture
def kaplja(monkeypatch):
    ura = _Ura()
    monkeypatch.setattr(dlna, "time", types.SimpleNamespace(monotonic=ura.monotonic))
    odgovor = _Kaplja(ura)
    stanje = types.SimpleNamespace(ura=ura, odgovor=odgovor, napaka_http=False)

    def odpri(zahteva, timeout=None):
        if stanje.napaka_http:
            raise urllib.error.HTTPError(zahteva.full_url, 500, "napaka", {}, odgovor)
        return odgovor
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a: types.SimpleNamespace(open=odpri))
    return stanje


def _zvocnik():
    return dlna.Zvocnik("Z", "P", "M", "uuid:z", "192.168.1.21", "http://192.168.1.21/d.xml",
                        "http://192.168.1.21/av", "http://192.168.1.21/rc")


def test_opis_naprave_ima_skupni_rok_branja(kaplja):
    with pytest.raises(dlna.DlnaNapaka):
        dlna._get("http://192.168.1.21/d.xml")
    assert 0 < kaplja.ura.t - 1000.0 <= dlna.ROK_ODGOVORA_S + 5.0 and kaplja.odgovor.zaprt


@pytest.mark.parametrize("napaka_http", [False, True])
def test_odgovor_soap_ima_skupni_rok_branja(kaplja, napaka_http):
    kaplja.napaka_http = napaka_http                 # True: telo napake HTTP 500 (urllib.error.HTTPError)
    with pytest.raises(dlna.DlnaNapaka):
        _zvocnik().stanje()
    assert 0 < kaplja.ura.t - 1000.0 <= dlna.ROK_ODGOVORA_S + 5.0


def test_obicajen_odgovor_se_prebere_do_konca(monkeypatch):
    telo = b"<root>" + b"a" * 200000 + b"</root>"
    monkeypatch.setattr(urllib.request, "build_opener",
                        lambda *a: types.SimpleNamespace(open=lambda z, timeout=None: io.BytesIO(telo)))
    assert dlna._get("http://192.168.1.21/d.xml") == telo
    monkeypatch.setattr(urllib.request, "build_opener",
                        lambda *a: types.SimpleNamespace(open=lambda z, timeout=None: io.BytesIO(b"a" * 262145)))
    with pytest.raises(dlna.DlnaNapaka, match="256 KB"):
        dlna._get("http://192.168.1.21/d.xml")


def test_ssdp_lokacija_z_neveljavnimi_vrati_je_zavrnjena():
    odgovor = b"HTTP/1.1 200 OK\r\nST: x\r\nLOCATION: http://192.168.1.20:%s/device.xml\r\n\r\n"
    assert dlna.razcleni_ssdp(odgovor % b"bad", "192.168.1.20") is None
    assert dlna.razcleni_ssdp(odgovor % b"99999", "192.168.1.20") is None
    assert dlna.razcleni_ssdp(odgovor % b"8080", "192.168.1.20") == "http://192.168.1.20:8080/device.xml"


OPIS = ('<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0"><device><friendlyName>Kuhinja</friendlyName>'
        "<manufacturer>P</manufacturer><modelName>M</modelName><UDN>uuid:kuhinja</UDN><serviceList>"
        "<service><serviceType>urn:schemas-upnp-org:service:AVTransport:1</serviceType><controlURL>/av</controlURL></service>"
        "<service><serviceType>urn:schemas-upnp-org:service:RenderingControl:1</serviceType><controlURL>/rc</controlURL></service>"
        "</serviceList></device></root>").encode()


class _Vticnica:
    """Lazna vticnica UDP: brez omrezja, odgovore SSDP vrne iz vrste."""
    cakajoci = []

    def __init__(self, *_):
        pass

    def sendto(self, *_):
        pass

    def setblocking(self, *_):
        pass

    def recvfrom(self, _n):
        if not _Vticnica.cakajoci:
            raise BlockingIOError
        return _Vticnica.cakajoci.pop(0)

    def close(self):
        pass


@pytest.mark.parametrize("napaka", [http.client.InvalidURL("nonnumeric port: 'bad'"), http.client.BadStatusLine("x"),
                                    http.client.IncompleteRead(b"")])
def test_napaka_http_ene_naprave_ne_ustavi_iskanja_zvocnikov(monkeypatch, napaka):
    def ssdp(ip):
        return (("HTTP/1.1 200 OK\r\nST: x\r\nLOCATION: http://%s:80/d.xml\r\n\r\n" % ip).encode(), (ip, 1900))
    _Vticnica.cakajoci = [ssdp("192.168.1.20"), ssdp("192.168.1.21")]
    monkeypatch.setattr(dlna, "socket", types.SimpleNamespace(socket=_Vticnica, AF_INET=2, SOCK_DGRAM=2, IPPROTO_UDP=17))
    monkeypatch.setattr(dlna, "lokalni_vmesniki", lambda: [])
    monkeypatch.setattr(dlna.os_deskriptorji, "berljivi", lambda vticnice, cas: vticnice if _Vticnica.cakajoci else [])

    def opis(url, *_a, **_k):
        if "192.168.1.20" in url:
            raise napaka
        return OPIS
    monkeypatch.setattr(dlna, "_get", opis)
    najdeni = dlna.najdi(cas=0.05)
    assert [(z.ime, z.naslov) for z in najdeni] == [("Kuhinja", "192.168.1.21")]


# ---------------------------------------------------------------- JavaScript: Safeer DRM in okni QML (node)

@functools.lru_cache(maxsize=1)
def _izidi():
    r = subprocess.run(["node", "tests/test_cr_kos05.js"], cwd=TU, text=True, capture_output=True, timeout=60,
                       check=False, env=dict(os.environ, KOS05_KOREN=str(KOREN)))
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-3000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


@potrebuje_node
def test_uporabniska_skripta_tece_samo_v_strani_spotify():
    # Page.addScriptToEvaluateOnNewDocument velja za vsak nov dokument okna: prijava drugega ponudnika, okvirji.
    assert _izidi()["uporabniskaSkripta"] == {"spotify": 1, "prijavaGoogle": 0, "okvir": 0, "ponaredek": 0}


@potrebuje_node
def test_zeton_spotify_se_po_ponovnem_nalaganju_da_znova():
    assert _izidi()["zetonPoNalaganju"] == {"prvic": 1, "istaStran": 1, "poNalaganju": 2}


@potrebuje_node
def test_pretvori_za_tv_zapoznel_odgovor_ne_spremeni_nove_pretvorbe():
    i = _izidi()["pretvorba"]
    assert i["zapoznelZacetek"] == {"id": "B", "besediloOstane": True}, i
    assert i["zapoznelaNapakaZacetka"] == {"tece": True, "besediloOstane": True}, i
    assert i["stanjePoZaprtju"] == {"tekelPrej": True, "tece": False}, i


@potrebuje_node
def test_pretvori_za_tv_gumba_prejsnje_pretvorbe_ne_riseta_nove():
    i = _izidi()["pretvorba"]
    for gumb, metoda in (("__prenesi", "pretvorbaPrenesi"), ("__pusti", "pretvorbaPusti")):
        assert i[gumb] == {"metoda": metoda, "a": ["A"], "poOdgovoru": True, "poNapaki": True, "tece": True, "id": "B"}, i[gumb]
    # Ista pretvorba brez zaprtja dela kot prej.
    assert i["istaPretvorba"] == {"id": "A", "izbira": True, "besedilo": "prvNaRacunalniku", "status": ["A"]}, i


@potrebuje_node
def test_github_zapoznel_odgovor_ne_prepise_drugega_repozitorija():
    i = _izidi()["github"]
    assert i["zapozneleIzdaje"] == {"repo": "b/B", "izdaje": ["B 1.0"], "stanje": ""}, i
    assert i["zapoznelaNapaka"] == {"izdaje": ["B 1.0"], "stanje": ""}, i
    assert i["poNazaj"] == {"repo": "", "izdaje": [], "stanje": ""}, i
    assert i["zapoznelIskanje"] == {"repozitoriji": ["novo/novo"], "stanje": ""}, i
    assert i["obicajno"] == {"repo": "b/B", "izdaje": ["B 1.0"], "stanje": "", "sistem": "nas"}, i


def test_okni_qml_preverita_rod_v_vseh_odgovorih():
    # Preizkus izvorne kode (dopolnilo k vedenju v node): vsak klic mostu v oknu ima preverbo rodu v obeh povratnih klicih.
    q = (KOREN / "assets" / "os" / "qml" / "PretvoriZaTv.qml").read_text(encoding="utf-8")
    assert q.count("koren.klic(") == 4 and q.count("=== okno.rod") + q.count("!== okno.rod") == 8
    assert "onClosed: { casovnik.stop(); rod += 1 }" in q
    g = (KOREN / "assets" / "os" / "qml" / "PonudnikiProgramov.qml").read_text(encoding="utf-8")
    blok = g[g.index("function isci()"):g.index("function ustreza(")]
    assert blok.count("koren.klic(") == 2 and blok.count("=== github.zahteva") + blok.count("!== github.zahteva") == 4
