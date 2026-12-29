"""Proveedor EPG: archivos XMLTV por pais de iptv-epg.org (gratuitos y publicos)."""
from __future__ import annotations

import gzip
import tempfile
import time
from datetime import datetime
from pathlib import Path

from parsers.xmltv import EpgChannel, Programme, parse_xmltv_stream
from providers.base import ProviderResult

URL = "https://iptv-epg.org/files/epg-{cc}.xml.gz"
UA = "JinchoGoldenEPG/1.0"


def download(url: str, timeout: int = 90) -> bytes:
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


class IptvEpgProvider:
    name = "iptv-epg.org"

    def __init__(self, countries=("ni", "mx", "es"), timeout: int = 90, cache_dir: str | Path | None = None,
                 cache_hours: float = 6.0, fetcher=download, since: datetime | None = None, until: datetime | None = None):
        self.countries = [c.lower().strip() for c in countries if c]
        self.timeout = timeout
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.cache_hours = cache_hours
        self.fetcher = fetcher
        self.since = since
        self.until = until
        self._tmp = None

    def _path(self, cc: str) -> Path:
        """Ruta local del .xml.gz (usa cache si esta fresco; si no, descarga)."""
        if self.cache_dir is None:
            self._tmp = self._tmp or tempfile.TemporaryDirectory()
            self.cache_dir = Path(self._tmp.name)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cache_file = self.cache_dir / f"epg-{cc}.xml.gz"
        if cache_file.exists() and (time.time() - cache_file.stat().st_mtime) < self.cache_hours * 3600:
            return cache_file
        data = self.fetcher(URL.format(cc=cc), timeout=self.timeout)
        cache_file.write_bytes(data)
        return cache_file

    def fetch(self) -> ProviderResult:
        started = time.time()
        channels: dict[str, EpgChannel] = {}
        programmes: list[Programme] = []
        errors: list[str] = []
        ok_count = 0
        for cc in self.countries:
            try:
                path = self._path(cc)
                with gzip.open(path, "rb") as fh:
                    chans, progs = parse_xmltv_stream(fh, since=self.since, until=self.until)
            except Exception as exc:  # proveedor caido o archivo invalido
                errors.append(f"{cc}: {exc}")
                continue
            ok_count += 1
            for ch in chans:
                cur = channels.get(ch.id)
                if cur is None:
                    channels[ch.id] = ch
                else:
                    for n in ch.names:
                        if n not in cur.names:
                            cur.names.append(n)
            programmes.extend(progs)
        return ProviderResult(name=self.name, ok=ok_count > 0, channels=list(channels.values()),
                              programmes=programmes, error="; ".join(errors),
                              items=len(programmes), duration_ms=int((time.time() - started) * 1000))
