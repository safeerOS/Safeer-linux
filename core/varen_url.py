"""urlopen s preverjeno shemo: dinamicen naslov ne sme odpreti file:, ftp: ali data: (Suricode, urllib)."""
from __future__ import annotations

import urllib.parse
import urllib.request


def odpri(zahteva, data=None, timeout=None, *, dovoljene=("http", "https"), **kw):
    """Kot urllib.request.urlopen, a zavrne drugo shemo in prazen gostitelj (ValueError) se pred povezavo."""
    url = zahteva.full_url if isinstance(zahteva, urllib.request.Request) else str(zahteva)
    deli = urllib.parse.urlsplit(url)
    if deli.scheme.lower() not in dovoljene or not deli.hostname:
        raise ValueError("naslov ni dovoljen: shema %r, gostitelj %r" % (deli.scheme, deli.hostname or ""))
    if data is not None:
        kw["data"] = data
    if timeout is not None:
        kw["timeout"] = timeout
    return urllib.request.urlopen(zahteva, **kw)  # nosec B310 - shema preverjena zgoraj
