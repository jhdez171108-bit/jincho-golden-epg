"""Lectura y escritura de XMLTV (EPG). Los horarios internos se guardan en UTC."""
from __future__ import annotations

import gzip
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

TIME_RE = re.compile(r"^(\d{14})(?:\s*([+-])(\d{2})(\d{2}))?$")


@dataclass
class EpgChannel:
    id: str
    names: list[str] = field(default_factory=list)


@dataclass
class Programme:
    channel: str
    start: datetime
    stop: datetime
    title: str = ""
    desc: str = ""
    category: str = ""


def parse_xmltv_time(value: str) -> datetime | None:
    m = TIME_RE.match((value or "").strip())
    if not m:
        return None
    base = datetime.strptime(m.group(1), "%Y%m%d%H%M%S")
    if m.group(2):
        sign = 1 if m.group(2) == "+" else -1
        offset = sign * (int(m.group(3)) * 60 + int(m.group(4)))
        base = base.replace(tzinfo=timezone(timedelta(minutes=offset))).astimezone(timezone.utc)
    else:
        base = base.replace(tzinfo=timezone.utc)
    return base


def format_xmltv_time(dt: datetime, tz: timezone) -> str:
    return dt.astimezone(tz).strftime("%Y%m%d%H%M%S %z")


def parse_xmltv_bytes(data: bytes) -> tuple[list[EpgChannel], list[Programme]]:
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    root = ET.fromstring(data)
    channels: list[EpgChannel] = []
    programmes: list[Programme] = []
    for el in root:
        tag = el.tag.split("}")[-1]
        if tag == "channel":
            cid = (el.get("id") or "").strip()
            if not cid:
                continue
            names = [(x.text or "").strip() for x in el if x.tag.split("}")[-1] == "display-name"]
            channels.append(EpgChannel(id=cid, names=[n for n in names if n]))
        elif tag == "programme":
            ch = (el.get("channel") or "").strip()
            start = parse_xmltv_time(el.get("start") or "")
            stop = parse_xmltv_time(el.get("stop") or "")
            if not ch or not start:
                continue
            title = ""
            desc = ""
            category = ""
            for x in el:
                t = x.tag.split("}")[-1]
                if t == "title" and not title:
                    title = (x.text or "").strip()
                elif t == "desc" and not desc:
                    desc = (x.text or "").strip()
                elif t == "category" and not category:
                    category = (x.text or "").strip()
            if stop is None or stop <= start:
                stop = start + timedelta(hours=1)
            programmes.append(Programme(channel=ch, start=start, stop=stop, title=title, desc=desc, category=category))
    return channels, programmes


def parse_xmltv_file(path: str | Path) -> tuple[list[EpgChannel], list[Programme]]:
    return parse_xmltv_bytes(Path(path).read_bytes())


def build_xmltv(channels: list[EpgChannel], programmes: list[Programme], tz: timezone) -> str:
    root = ET.Element("tv", {"generator-info-name": "JINCHO Sport EPG"})
    for ch in channels:
        node = ET.SubElement(root, "channel", {"id": ch.id})
        for n in (ch.names or [ch.id]):
            ET.SubElement(node, "display-name", {"lang": "es"}).text = n
    for p in sorted(programmes, key=lambda x: (x.channel, x.start)):
        node = ET.SubElement(root, "programme", {
            "start": format_xmltv_time(p.start, tz), "stop": format_xmltv_time(p.stop, tz), "channel": p.channel})
        ET.SubElement(node, "title", {"lang": "es"}).text = p.title or "Sin informacion"
        if p.desc:
            ET.SubElement(node, "desc", {"lang": "es"}).text = p.desc
        if p.category:
            ET.SubElement(node, "category", {"lang": "es"}).text = p.category
    ET.indent(root, space="  ")
    return "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n" + ET.tostring(root, encoding="unicode") + "\n"


def write_xmltv(path: str | Path, text: str) -> None:
    Path(path).write_text(text, encoding="utf-8")


def write_xmltv_gz(path: str | Path, text: str) -> None:
    with gzip.open(path, "wb") as fh:
        fh.write(text.encode("utf-8"))


def parse_xmltv_stream(fileobj, since: datetime | None = None, until: datetime | None = None):
    """Lectura en streaming (iterparse) para XMLTV grandes; filtra programas por ventana [since, until)."""
    channels: list[EpgChannel] = []
    programmes: list[Programme] = []
    it = ET.iterparse(fileobj, events=("start", "end"))
    try:
        _, root = next(it)
    except StopIteration:
        return channels, programmes
    for event, elem in it:
        if event != "end":
            continue
        tag = elem.tag.split("}")[-1]
        if tag == "channel":
            cid = (elem.get("id") or "").strip()
            if cid:
                names = [(x.text or "").strip() for x in elem if x.tag.split("}")[-1] == "display-name"]
                channels.append(EpgChannel(id=cid, names=[n for n in names if n]))
            elem.clear()
            root.clear()
        elif tag == "programme":
            ch = (elem.get("channel") or "").strip()
            start = parse_xmltv_time(elem.get("start") or "")
            stop = parse_xmltv_time(elem.get("stop") or "")
            if ch and start:
                if stop is None or stop <= start:
                    stop = start + timedelta(hours=1)
                if (since is None or stop > since) and (until is None or start < until):
                    title = ""
                    desc = ""
                    category = ""
                    for x in elem:
                        t = x.tag.split("}")[-1]
                        if t == "title" and not title:
                            title = (x.text or "").strip()
                        elif t == "desc" and not desc:
                            desc = (x.text or "").strip()
                        elif t == "category" and not category:
                            category = (x.text or "").strip()
                    programmes.append(Programme(channel=ch, start=start, stop=stop, title=title, desc=desc, category=category))
            elem.clear()
            root.clear()
    return channels, programmes
