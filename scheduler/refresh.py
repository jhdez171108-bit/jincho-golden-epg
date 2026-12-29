"""Actualizacion del EPG: M3U -> proveedores -> identificacion -> SQLite -> XMLTV / JSON."""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from database import db as store
from parsers.m3u import parse_m3u
from parsers.matching import match_channels
from parsers.xmltv import EpgChannel, Programme, build_xmltv, write_xmltv, write_xmltv_gz
from providers.iptv_epg import IptvEpgProvider
from providers.manager import ProviderManager

ROOT = Path(__file__).resolve().parent.parent
LOCAL_TZ = ZoneInfo("America/Managua")
DEFAULT_CONFIG = ROOT / "config" / "sources.json"


def load_config(path: str | Path | None = None) -> dict:
    cfg_path = Path(path) if path else DEFAULT_CONFIG
    return json.loads(cfg_path.read_text(encoding="utf-8-sig"))


def build_providers(cfg: dict, root: Path, now: datetime | None = None) -> list:
    out = []
    for item in cfg.get("providers", []):
        if not item.get("enabled", True):
            continue
        kind = item.get("type", "iptv-epg")
        if kind == "iptv-epg":
            cache = (root / item.get("cache_dir", "data/cache")) if item.get("cache_dir") else None
            out.append(IptvEpgProvider(countries=item.get("countries", ["ni", "mx", "es"]),
                                       timeout=int(item.get("timeout", 90)), cache_dir=cache,
                                       cache_hours=float(item.get("cache_hours", 6))))
    return out


def refresh(config_path: str | Path | None = None, root: str | Path | None = None, providers: list | None = None,
            now: datetime | None = None) -> dict:
    t0 = time.time()
    root = Path(root) if root else ROOT
    cfg = load_config(config_path)
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    m3u_path = root / cfg.get("m3u", "m3u/lista.m3u")
    text = m3u_path.read_text(encoding="utf-8", errors="replace") if m3u_path.exists() else ""
    channels = parse_m3u(text)

    provs = providers if providers is not None else build_providers(cfg, root, now)
    manager = ProviderManager(provs)
    epg_channels, programmes, results = manager.fetch_all()

    pref = tuple(cfg.get("country_preference", ["ni", "mx", "es", "ar", "co", "cl", "pe", "ve", "br", "sv", "gt", "hn", "cr", "pa", "do"]))
    mapping = match_channels(channels, epg_channels, pref)
    by_channel: dict[str, list[Programme]] = {}
    for p in programmes:
        by_channel.setdefault(p.channel, []).append(p)

    win_from = now - timedelta(days=1)
    win_to = now + timedelta(days=8)
    rows: list[tuple] = []
    matched_epg: dict[str, EpgChannel] = {c.id: c for c in epg_channels}
    used_channels: dict[str, str] = {}
    stamps = store.iso(now)
    for ch in channels:
        m = mapping.get(ch.id) or {}
        eid = m.get("epg_id") or ""
        if not eid:
            continue
        for p in by_channel.get(eid, []):
            if p.stop <= win_from or p.start >= win_to:
                continue
            rows.append((ch.id, eid, store.iso(p.start), store.iso(p.stop), p.title, p.desc, p.category, "iptv-epg.org", stamps))
        used_channels[ch.id] = ch.name

    ok = any(r.ok for r in results)
    output_dir = root / cfg.get("output_dir", "output")
    output_dir.mkdir(parents=True, exist_ok=True)
    db_path = root / cfg.get("database", "database/epg.sqlite")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = store.connect(str(db_path))
    roku_items: list[dict] = []
    detail = {"channels": len(channels), "epg_channels": len(epg_channels), "programmes": len(rows),
              "matched": sum(1 for v in mapping.values() if v.get("epg_id")), "providers": manager.status}
    try:
        store.save_channels(conn, channels)
        store.save_mapping(conn, mapping)
        if rows:
            store.save_programmes(conn, rows)
        store.save_provider_status(conn, manager.status)
        detail["stats"] = store.stats(conn)
        store.log_refresh(conn, ok and bool(rows), detail)
        wa = store.iso(now - timedelta(hours=1))
        wb = store.iso(now + timedelta(hours=10))
        rrows = conn.execute(
            "SELECT p.*, c.name AS channel_name FROM programmes p JOIN channels c ON c.id = p.channel_id "
            "WHERE p.stop_utc>? AND p.start_utc<? ORDER BY c.order_no, p.start_utc", (wa, wb)).fetchall()
        for r in rrows:
            sd = datetime.strptime(r["start_utc"], store.ISO).replace(tzinfo=timezone.utc).astimezone(LOCAL_TZ)
            ed = datetime.strptime(r["stop_utc"], store.ISO).replace(tzinfo=timezone.utc).astimezone(LOCAL_TZ)
            roku_items.append({"c": r["channel_name"], "t": r["title"] or "", "s": sd.strftime("%H:%M"),
                               "e": ed.strftime("%H:%M"), "su": r["start_utc"], "eu": r["stop_utc"], "cat": r["category"] or ""})
    finally:
        conn.close()

    # ---- salidas XMLTV / JSON ----
    export_channels = [EpgChannel(id=cid, names=[nm]) for cid, nm in used_channels.items()]
    export_progs = [Programme(channel=cid, start=datetime.strptime(r[2], store.ISO).replace(tzinfo=timezone.utc),
                              stop=datetime.strptime(r[3], store.ISO).replace(tzinfo=timezone.utc),
                              title=r[4], desc=r[5], category=r[6]) for r in rows for cid in [r[0]]]
    xml = build_xmltv(export_channels, export_progs, timezone(timedelta(hours=-6)))
    write_xmltv(output_dir / "epg.xml", xml)
    write_xmltv_gz(output_dir / "epg.xml.gz", xml)
    write_xmltv(output_dir / "channels.xml", build_xmltv(export_channels, [], timezone(timedelta(hours=-6))))
    (output_dir / "channel_mapping.json").write_text(json.dumps(mapping, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "providers_status.json").write_text(json.dumps(manager.status, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "roku").mkdir(exist_ok=True)
    (output_dir / "roku" / "programmes.json").write_text(
        json.dumps({"generated": store.iso(now), "tz": "America/Managua", "count": len(roku_items), "items": roku_items}, ensure_ascii=False),
        encoding="utf-8")
    detail["ok"] = ok and bool(rows)
    detail["duration_ms"] = int((time.time() - t0) * 1000)
    return detail
