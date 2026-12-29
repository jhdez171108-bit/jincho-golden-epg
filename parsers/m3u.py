"""Parser de listas M3U/M3U8 (IPTV). Respeta URLs, tvg-id y grupos originales."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

ATTR_RE = re.compile(r'([A-Za-z0-9_-]+)="([^"]*)"')
SERVER_SUFFIX = re.compile(r'\s*\((?:Servidor|Server|Opci[oó]n|Fuente)\s*\d+\)\s*$', re.IGNORECASE)


def normalize(text: str) -> str:
    """Minusculas, sin acentos, sin signos y con espacios simples."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", normalize(text)).strip("-") or "canal"


@dataclass
class Channel:
    id: str
    name: str
    tvg_id: str
    tvg_name: str
    tvg_logo: str
    group: str
    url: str
    order: int
    servers: int = 1
    extra: dict = field(default_factory=dict)


def clean_name(name: str) -> str:
    return SERVER_SUFFIX.sub("", name or "").strip()


def parse_extinf(line: str) -> dict:
    head, _, label = line[len("#EXTINF:"):].partition(",")
    attrs = {k.lower(): v for k, v in ATTR_RE.findall(head)}
    return {"label": label.strip(), "tvg-id": attrs.get("tvg-id", ""),
            "tvg-name": attrs.get("tvg-name", ""), "tvg-logo": attrs.get("tvg-logo", ""),
            "group-title": attrs.get("group-title", "")}


def parse_m3u(text: str) -> list[Channel]:
    channels: list[Channel] = []
    index: dict[str, Channel] = {}
    pending: dict | None = None
    order = 0
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#EXTINF"):
            pending = parse_extinf(line)
            continue
        if line.startswith("#"):
            continue
        if pending is None:
            continue
        meta = pending
        pending = None
        name = clean_name(meta.get("label") or meta.get("tvg-name") or "")
        if not name:
            name = meta.get("tvg-name") or slug(meta.get("tvg-id") or line)
        base_id = (meta.get("tvg-id") or "").strip() or slug(meta.get("tvg-name") or name)
        ch_id = base_id
        if ch_id in index:
            first = index[ch_id]
            if first.url == line or first.group == meta.get("group-title", ""):
                first.servers += 1
                continue
            n = 2
            while f"{base_id}__{n}" in index:
                n += 1
            ch_id = f"{base_id}__{n}"
        order += 1
        ch = Channel(id=ch_id, name=name, tvg_id=meta.get("tvg-id", ""), tvg_name=meta.get("tvg-name", ""),
                     tvg_logo=meta.get("tvg-logo", ""), group=meta.get("group-title", ""), url=line, order=order)
        index[ch_id] = ch
        channels.append(ch)
    return channels


def parse_m3u_file(path: str | Path) -> list[Channel]:
    return parse_m3u(Path(path).read_text(encoding="utf-8", errors="replace"))
