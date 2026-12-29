"""API REST de JINCHO Sport EPG (Roku + panel de administracion)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException

from database import db as store
from scheduler import refresh as refresh_mod

ROOT = Path(__file__).resolve().parent.parent
LOCAL_TZ = ZoneInfo("America/Managua")
router = APIRouter()


def _cfg() -> dict:
    return refresh_mod.load_config()


def _conn():
    return store.connect(str(ROOT / _cfg().get("database", "database/epg.sqlite")))


def _dt(iso: str) -> datetime:
    return datetime.strptime(iso, store.ISO).replace(tzinfo=timezone.utc).astimezone(LOCAL_TZ)


def _prog(p: dict, now_iso: str) -> dict:
    start, stop = _dt(p["start_utc"]), _dt(p["stop_utc"])
    return {
        "title": p.get("title") or "", "desc": p.get("desc") or "", "category": p.get("category") or "",
        "start_utc": p["start_utc"], "stop_utc": p["stop_utc"],
        "start_local": start.strftime("%Y-%m-%d %H:%M"), "stop_local": stop.strftime("%Y-%m-%d %H:%M"),
        "start_hm": start.strftime("%H:%M"), "stop_hm": stop.strftime("%H:%M"),
        "duration_min": int((stop - start).total_seconds() // 60),
        "live": p["start_utc"] <= now_iso < p["stop_utc"],
        "source": p.get("source") or "",
    }


def _day_bounds(day: str | None):
    if day:
        d = datetime.strptime(day, "%Y-%m-%d").date()
    else:
        d = datetime.now(LOCAL_TZ).date()
    start = datetime(d.year, d.month, d.day, tzinfo=LOCAL_TZ)
    return start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc), d


@router.get("/api/health")
def health():
    return {"status": "ok", "name": "JINCHO Sport EPG", "tz": "America/Managua"}


@router.get("/api/roku/channels")
def roku_channels(q: str = "", group: str = ""):
    conn = _conn()
    try:
        rows = conn.execute("SELECT * FROM channels ORDER BY order_no").fetchall()
        mapped = {r["channel_id"]: r["epg_id"] for r in conn.execute("SELECT channel_id, epg_id FROM mapping").fetchall()}
    finally:
        conn.close()
    out = []
    for r in rows:
        if group and r["group_name"] != group:
            continue
        if q and q.lower() not in (r["name"] or "").lower():
            continue
        out.append({"id": r["id"], "name": r["name"], "group": r["group_name"], "logo": r["logo"], "url": r["url"],
                    "servers": r["servers"], "epg": bool(mapped.get(r["id"]))})
    return {"count": len(out), "channels": out}


@router.get("/api/roku/now")
def roku_now(limit: int = 200):
    conn = _conn()
    try:
        now_iso = store.iso(datetime.now(timezone.utc))
        cur = store.all_current(conn, now_iso, limit)
        out = []
        for p in cur:
            nxt = store.next_programme(conn, p["channel_id"], now_iso)
            out.append({"channel_id": p["channel_id"], "channel_name": p["channel_name"],
                        "current": _prog(p, now_iso), "next": _prog(nxt, now_iso) if nxt else None})
    finally:
        conn.close()
    return {"count": len(out), "items": out}


@router.get("/api/roku/channels/{channel_id}/now")
def roku_channel_now(channel_id: str):
    conn = _conn()
    try:
        ch = conn.execute("SELECT * FROM channels WHERE id=?", (channel_id,)).fetchone()
        if ch is None:
            raise HTTPException(status_code=404, detail="canal no encontrado")
        now_iso = store.iso(datetime.now(timezone.utc))
        cur = store.current_programme(conn, channel_id, now_iso)
        nxt = store.next_programme(conn, channel_id, cur["stop_utc"] if cur else now_iso)
        later = conn.execute(
            "SELECT * FROM programmes WHERE channel_id=? AND start_utc>? ORDER BY start_utc LIMIT 8",
            (channel_id, cur["stop_utc"] if cur else now_iso)).fetchall()
    finally:
        conn.close()
    return {"channel": {"id": ch["id"], "name": ch["name"], "group": ch["group_name"]},
            "now": _prog(cur, now_iso) if cur else None,
            "next": _prog(nxt, now_iso) if nxt else None,
            "later": [_prog(dict(r), now_iso) for r in later]}


@router.get("/api/roku/guide")
def roku_guide(channel_id: str = "", day: str = ""):
    try:
        start, end, d = _day_bounds(day or None)
    except ValueError:
        raise HTTPException(status_code=400, detail="day debe ser YYYY-MM-DD")
    conn = _conn()
    try:
        now_iso = store.iso(datetime.now(timezone.utc))
        if channel_id:
            out = [{"channel_id": channel_id, "programmes": [_prog(p, now_iso) for p in store.guide(conn, channel_id, store.iso(start), store.iso(end))]}]
        else:
            rows = conn.execute(
                "SELECT p.*, c.name AS channel_name, c.order_no FROM programmes p JOIN channels c ON c.id = p.channel_id "
                "WHERE p.stop_utc>? AND p.start_utc<? ORDER BY c.order_no, p.start_utc",
                (store.iso(start), store.iso(end))).fetchall()
            groups: dict[str, dict] = {}
            for r in rows:
                g = groups.setdefault(r["channel_id"], {"channel_id": r["channel_id"], "channel_name": r["channel_name"], "programmes": []})
                g["programmes"].append(_prog(dict(r), now_iso))
            out = list(groups.values())
    finally:
        conn.close()
    return {"day": d.strftime("%Y-%m-%d"), "tz": "America/Managua", "channels": out}


@router.get("/api/roku/sports")
def roku_sports(day: str = ""):
    try:
        start, end, d = _day_bounds(day or None)
    except ValueError:
        raise HTTPException(status_code=400, detail="day debe ser YYYY-MM-DD")
    conn = _conn()
    try:
        now_iso = store.iso(datetime.now(timezone.utc))
        rows = conn.execute(
            "SELECT p.*, c.name AS channel_name, c.group_name FROM programmes p JOIN channels c ON c.id = p.channel_id "
            "WHERE p.stop_utc>? AND p.start_utc<? ORDER BY p.start_utc", (store.iso(start), store.iso(end))).fetchall()
    finally:
        conn.close()
    keys = ("deport", "sport", "futbol", "football", "soccer", "ufc", "box", "tenis", "tennis", "nba", "nfl", "mlb", "formula", "motogp", "ciclismo")
    items = []
    for r in rows:
        txt = f"{r['title']} {r['category']} {r['channel_name']}".lower()
        if any(k in txt for k in keys):
            item = _prog(dict(r), now_iso)
            item.update({"channel_id": r["channel_id"], "channel_name": r["channel_name"], "group": r["group_name"]})
            items.append(item)
    return {"day": d.strftime("%Y-%m-%d"), "tz": "America/Managua", "count": len(items), "items": items}


@router.get("/api/admin/stats")
def admin_stats():
    conn = _conn()
    try:
        data = store.stats(conn)
        log = [dict(r) for r in conn.execute("SELECT ts, ok, detail FROM refresh_log ORDER BY id DESC LIMIT 10").fetchall()]
    finally:
        conn.close()
    prov = {}
    pfile = ROOT / _cfg().get("output_dir", "output") / "providers_status.json"
    if pfile.exists():
        prov = json.loads(pfile.read_text(encoding="utf-8"))
    return {"stats": data, "providers": prov, "history": log}


@router.get("/api/admin/mapping")
def admin_mapping():
    pfile = ROOT / _cfg().get("output_dir", "output") / "channel_mapping.json"
    if not pfile.exists():
        return {"mapping": {}}
    return {"mapping": json.loads(pfile.read_text(encoding="utf-8"))}


@router.post("/api/admin/refresh")
def admin_refresh():
    return refresh_mod.refresh()


# ---------------------------------------------------------------------------
#  Busqueda por equipos: que canal esta transmitiendo el partido (EPG)
# ---------------------------------------------------------------------------
import re as _re
import unicodedata as _ud

_STOP = {"fc", "cf", "cd", "sc", "ac", "afc", "de", "del", "la", "el", "los", "las", "the", "and", "y",
         "vs", "club", "clube", "sport", "sporting", "team", "equipo", "futbol", "football"}


def _tokens(name: str) -> list[str]:
    txt = _ud.normalize("NFKD", name or "")
    txt = "".join(c for c in txt if not _ud.combining(c)).lower()
    words = _re.findall(r"[a-z0-9]+", txt)
    return [w for w in words if len(w) >= 3 and w not in _STOP]


@router.get("/api/roku/match")
def roku_match(home: str = "", away: str = "", hours: int = 8):
    ht, at = _tokens(home), _tokens(away)
    if not ht or not at:
        return {"count": 0, "items": []}
    now = datetime.now(timezone.utc)
    begin = now - timedelta(hours=2)
    end = now + timedelta(hours=max(1, min(hours, 48)))
    conn = _conn()
    try:
        now_iso = store.iso(now)
        rows = conn.execute(
            "SELECT p.*, c.name AS channel_name FROM programmes p JOIN channels c ON c.id = p.channel_id "
            "WHERE p.stop_utc>? AND p.start_utc<?", (store.iso(begin), store.iso(end))).fetchall()
    finally:
        conn.close()
    items = []
    for r in rows:
        tt = set(_tokens(r["title"] or ""))
        hh = sum(1 for w in set(ht) if w in tt)
        aa = sum(1 for w in set(at) if w in tt)
        if hh >= 1 and aa >= 1:
            item = _prog(dict(r), now_iso)
            item.update({"channel_id": r["channel_id"], "channel_name": r["channel_name"], "score": hh + aa})
            items.append(item)
    items.sort(key=lambda x: (not x["live"], -x["score"], x["start_utc"]))
    return {"home": home, "away": away, "count": len(items), "items": items}