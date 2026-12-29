"""Base de datos SQLite de JINCHO Sport EPG (horarios guardados en UTC)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS channels (
  id TEXT PRIMARY KEY, name TEXT, tvg_id TEXT, tvg_name TEXT, group_name TEXT,
  logo TEXT, url TEXT, order_no INTEGER, servers INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS mapping (
  channel_id TEXT PRIMARY KEY, epg_id TEXT, method TEXT, score REAL, candidates TEXT
);
CREATE TABLE IF NOT EXISTS programmes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, channel_id TEXT, epg_id TEXT,
  start_utc TEXT, stop_utc TEXT, title TEXT, desc TEXT, category TEXT, source TEXT, updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_prog_channel_start ON programmes(channel_id, start_utc);
CREATE TABLE IF NOT EXISTS providers_status (
  name TEXT PRIMARY KEY, ok INTEGER, items INTEGER, error TEXT, checked_at TEXT, last_ok TEXT
);
CREATE TABLE IF NOT EXISTS refresh_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, ok INTEGER, detail TEXT
);
"""

ISO = "%Y-%m-%dT%H:%M:%SZ"


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime(ISO)


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def save_channels(conn: sqlite3.Connection, channels: list) -> None:
    conn.execute("DELETE FROM channels")
    conn.executemany(
        "INSERT INTO channels(id, name, tvg_id, tvg_name, group_name, logo, url, order_no, servers) VALUES (?,?,?,?,?,?,?,?,?)",
        [(c.id, c.name, c.tvg_id, c.tvg_name, c.group, c.tvg_logo, c.url, c.order, c.servers) for c in channels])
    conn.commit()


def save_mapping(conn: sqlite3.Connection, mapping: dict) -> None:
    conn.execute("DELETE FROM mapping")
    conn.executemany(
        "INSERT INTO mapping(channel_id, epg_id, method, score, candidates) VALUES (?,?,?,?,?)",
        [(cid, m.get("epg_id", ""), m.get("method", ""), float(m.get("score", 0) or 0), json.dumps(m.get("candidates", [])))
         for cid, m in mapping.items()])
    conn.commit()


def save_programmes(conn: sqlite3.Connection, rows: list[tuple]) -> None:
    """rows: (channel_id, epg_id, start_utc, stop_utc, title, desc, category, source, updated_at)."""
    conn.execute("DELETE FROM programmes")
    conn.executemany(
        "INSERT INTO programmes(channel_id, epg_id, start_utc, stop_utc, title, desc, category, source, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)", rows)
    conn.commit()


def save_provider_status(conn: sqlite3.Connection, status: dict) -> None:
    conn.execute("DELETE FROM providers_status")
    conn.executemany(
        "INSERT INTO providers_status(name, ok, items, error, checked_at, last_ok) VALUES (?,?,?,?,?,?)",
        [(name, 1 if s.get("ok") else 0, int(s.get("items", 0)), s.get("error", ""), s.get("checked_at", ""), s.get("last_ok", ""))
         for name, s in status.items()])
    conn.commit()


def log_refresh(conn: sqlite3.Connection, ok: bool, detail: dict) -> None:
    conn.execute("INSERT INTO refresh_log(ts, ok, detail) VALUES (?,?,?)",
                 (datetime.now(timezone.utc).strftime(ISO), 1 if ok else 0, json.dumps(detail, ensure_ascii=False)))
    conn.commit()


def stats(conn: sqlite3.Connection) -> dict:
    one = lambda q: conn.execute(q).fetchone()[0]
    total = one("SELECT COUNT(*) FROM channels")
    mapped = one("SELECT COUNT(*) FROM mapping WHERE epg_id <> ''")
    with_epg = one("SELECT COUNT(DISTINCT channel_id) FROM programmes")
    progs = one("SELECT COUNT(*) FROM programmes")
    ambiguous = one("SELECT COUNT(*) FROM mapping WHERE epg_id = ''")
    row = conn.execute("SELECT ts, ok FROM refresh_log ORDER BY id DESC LIMIT 1").fetchone()
    return {
        "channels_total": total, "channels_mapped": mapped, "channels_with_epg": with_epg,
        "channels_without_epg": total - with_epg, "channels_unmatched": ambiguous,
        "programmes": progs, "last_refresh": row["ts"] if row else "", "last_refresh_ok": bool(row["ok"]) if row else False,
    }


def _prog_dict(row: sqlite3.Row) -> dict:
    return {k: row[k] for k in ("channel_id", "epg_id", "start_utc", "stop_utc", "title", "desc", "category", "source")}


def current_programme(conn: sqlite3.Connection, channel_id: str, now_iso: str):
    row = conn.execute(
        "SELECT * FROM programmes WHERE channel_id=? AND start_utc<=? AND stop_utc>? ORDER BY start_utc DESC LIMIT 1",
        (channel_id, now_iso, now_iso)).fetchone()
    return _prog_dict(row) if row else None


def next_programme(conn: sqlite3.Connection, channel_id: str, after_iso: str):
    row = conn.execute(
        "SELECT * FROM programmes WHERE channel_id=? AND start_utc>? ORDER BY start_utc ASC LIMIT 1",
        (channel_id, after_iso)).fetchone()
    return _prog_dict(row) if row else None


def guide(conn: sqlite3.Connection, channel_id: str, start_iso: str, end_iso: str) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM programmes WHERE channel_id=? AND stop_utc>? AND start_utc<? ORDER BY start_utc ASC",
        (channel_id, start_iso, end_iso)).fetchall()
    return [_prog_dict(r) for r in rows]


def all_current(conn: sqlite3.Connection, now_iso: str, limit: int = 500) -> list[dict]:
    rows = conn.execute(
        "SELECT p.*, c.name AS channel_name FROM programmes p JOIN channels c ON c.id = p.channel_id "
        "WHERE p.start_utc<=? AND p.stop_utc>? ORDER BY c.order_no LIMIT ?",
        (now_iso, now_iso, limit)).fetchall()
    out = []
    for r in rows:
        d = _prog_dict(r)
        d["channel_name"] = r["channel_name"]
        out.append(d)
    return out
