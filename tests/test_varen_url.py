"""core/varen_url: dinamicen urlopen sprejme samo http(s); file:, ftp:, data: se zavrnejo v vsaki poti (Suricode)."""
import base64
import http.server
import threading

import pytest

from core import filter_lists, link_neposredno, link_rele, varen_url
from core.sporocila import telegram_bot

SLABI = ["file:///etc/passwd", "ftp://example.test/x", "data:text/plain,x", "http:///x", ""]


@pytest.mark.parametrize("url", SLABI)
def test_odpri_zavrne(url):
    with pytest.raises(ValueError):
        varen_url.odpri(url)


def test_odpri_http_dela():
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.end_headers(); self.wfile.write(b"ok")

        def log_message(self, *a):
            pass
    s = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        with varen_url.odpri("http://127.0.0.1:%d/" % s.server_port, timeout=5) as r:
            assert r.read() == b"ok"
    finally:
        s.shutdown(); s.server_close()


@pytest.mark.parametrize("url", SLABI[:3])
def test_filter_lists_zavrne(url):
    with pytest.raises(ValueError):
        filter_lists.default_fetch(url, "", "")


@pytest.mark.parametrize("api", ["file:///etc", "ftp://example.test", "data:text/plain,"])
def test_telegram_zavrne(api, monkeypatch):
    monkeypatch.setattr(telegram_bot.TelegramBotAdapter, "API", api)
    with pytest.raises(ValueError):
        telegram_bot.TelegramBotAdapter("k", "1:A")._api("getMe")


class _Odg:
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self, n=-1): return b"{}"


def test_link_poti_gredo_skozi_varen_url(monkeypatch):
    klici = []
    monkeypatch.setattr(varen_url, "odpri", lambda z, **k: klici.append(z.full_url) or _Odg())
    monkeypatch.setattr(link_rele, "podpisane_glave", lambda *a, **k: {})
    from core import link_krog
    monkeypatch.setattr(link_krog, "javni_kljuc_b64", lambda: base64.b64encode(b"k" * 91).decode())
    link_neposredno.poisci_oglas("h" * 8, "AAAA")
    link_rele.AgentHuba(vrata=lambda: 1, vklopljen=lambda: True, krog_json=lambda: {}, namigi=lambda: []).objavi()
    from core import link_hub_streznik
    link_hub_streznik._na_privzetih_vratih_ze_tece_hub()
    assert len(klici) == 3, klici


# --- ECC pregled 13. 12. 2026: preusmeritev se preveri ponovno ---------------------------------------------------
def _streznik_preusmeritev(cilj):
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302); self.send_header("Location", cilj); self.end_headers()

        def log_message(self, *a):
            pass
    s = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


@pytest.mark.parametrize("cilj,napaka", [("ftp://127.0.0.1:1/x", ValueError),    # urllib sam sledi na ftp:
                                         ("file:///etc/passwd", OSError), ("http:///x", OSError)])  # HTTPError (URLError)
def test_odpri_zavrne_preusmeritev_na_drugo_shemo(cilj, napaka):
    s = _streznik_preusmeritev(cilj)
    try:
        with pytest.raises(napaka):
            varen_url.odpri("http://127.0.0.1:%d/" % s.server_port, timeout=5)
    finally:
        s.shutdown(); s.server_close()


def test_odpri_sledi_preusmeritvi_na_http():
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.end_headers(); self.wfile.write(b"cilj")

        def log_message(self, *a):
            pass
    cilj = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=cilj.serve_forever, daemon=True).start()
    s = _streznik_preusmeritev("http://127.0.0.1:%d/" % cilj.server_port)
    try:
        with varen_url.odpri("http://127.0.0.1:%d/" % s.server_port, timeout=5) as r:
            assert r.read() == b"cilj"
    finally:
        for x in (s, cilj):
            x.shutdown(); x.server_close()
