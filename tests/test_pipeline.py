"""Pruebas del pipeline de JINCHO Sport EPG."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from database import db as store
from parsers.m3u import parse_m3u
from parsers.matching import match_channels
from parsers.xmltv import EpgChannel, Programme, build_xmltv, parse_xmltv_bytes, parse_xmltv_time
from providers.base import ProviderResult
from providers.manager import ProviderManager
from scheduler.refresh import refresh

SAMPLE_M3U = """#EXTM3U
#EXTINF:-1 tvg-id="espn.us" tvg-name="ESPN" tvg-logo="x.png" group-title="DEPORTES",ESPN (Servidor 1)
http://srv1/espn.m3u8
#EXTINF:-1 tvg-id="espn.us" tvg-name="ESPN" group-title="DEPORTES",ESPN (Servidor 2)
http://srv2/espn.m3u8
#EXTINF:-1 tvg-name="TUDN" group-title="DEPORTES",TUDN (Servidor 1)
http://srv1/tudn.m3u8
#EXTINF:-1 group-title="DEPORTES",ESPN 2 (Servidor 1)
http://srv1/espn2.m3u8
#EXTINF:-1 group-title="DEPORTES",TyC Sport (Servidor 1)
http://srv1/tyc.m3u8
"""


def test_parse_m3u_keeps_original_urls_and_groups():
    chans = parse_m3u(SAMPLE_M3U)
    assert [c.name for c in chans] == ["ESPN", "TUDN", "ESPN 2", "TyC Sport"]
    assert chans[0].url == "http://srv1/espn.m3u8"
    assert chans[0].servers == 2
    assert chans[2].group == "DEPORTES"


def test_xmltv_roundtrip_and_timezone():
    tz = timezone(timedelta(hours=-6))
    start = datetime(2026, 12, 29, 18, 0, tzinfo=timezone.utc)
    progs = [Programme(channel="espn.us", start=start, stop=start + timedelta(hours=2), title="Futbol", desc="En vivo", category="Deportes")]
    xml = build_xmltv([EpgChannel("espn.us", ["ESPN"])], progs, tz)
    assert "20261229120000 -0600" in xml
    chans2, progs2 = parse_xmltv_bytes(xml.encode("utf-8"))
    assert chans2[0].id == "espn.us" and chans2[0].names == ["ESPN"]
    assert len(progs2) == 1
    assert progs2[0].start == start and progs2[0].stop == start + timedelta(hours=2)
    assert progs2[0].title == "Futbol"
    assert parse_xmltv_time("20261229180000 +0000") == start


def test_matching_exact_fuzzy_and_ambiguous():
    m3u = parse_m3u(SAMPLE_M3U)
    epg = [EpgChannel("espn.us", ["ESPN", "ESPN HD"]), EpgChannel("tudn.mx", ["TUDN"]),
           EpgChannel("espn2.us", ["ESPN 2"]), EpgChannel("tyc.ar", ["TyC Sports"]),
           EpgChannel("dup.a", ["Canal X"]), EpgChannel("dup.b", ["Canal X"])]
    res = match_channels(m3u, epg)
    assert res["espn.us"]["method"] == "tvg-id" and res["espn.us"]["epg_id"] == "espn.us"
    assert res["tudn"]["method"] == "name" and res["tudn"]["epg_id"] == "tudn.mx"
    assert res["espn-2"]["epg_id"] == "espn2.us"
    assert res["tyc-sport"]["method"] == "fuzzy" and res["tyc-sport"]["epg_id"] == "tyc.ar"
    amb = parse_m3u("#EXTM3U\n#EXTINF:-1 group-title=\"X\",Canal X (Servidor 1)\nhttp://x/a.m3u8\n")
    assert match_channels(amb, epg)["canal-x"]["method"] == "ambiguous-name"


class FakeProvider:
    def __init__(self, name, ok=True, channels=None, programmes=None):
        self.name = name
        self.ok = ok
        self.channels = channels or []
        self.programmes = programmes or []
        self.calls = 0

    def fetch(self):
        self.calls += 1
        if not self.ok:
            return ProviderResult(name=self.name, ok=False, error="caido")
        return ProviderResult(name=self.name, ok=True, channels=self.channels, programmes=self.programmes,
                              items=len(self.programmes), duration_ms=5)


def test_manager_fallback_and_dedupe():
    now = datetime.now(timezone.utc)
    good = FakeProvider("good", channels=[EpgChannel("espn.us", ["ESPN"])],
                        programmes=[Programme("espn.us", now, now + timedelta(hours=1), "A"), Programme("espn.us", now, now + timedelta(hours=1), "A")])
    bad = FakeProvider("bad", ok=False)
    pm = ProviderManager([bad, good])
    chans, progs, results = pm.fetch_all()
    assert len(chans) == 1 and len(progs) == 1
    assert pm.status["bad"]["ok"] is False and pm.status["good"]["ok"] is True
    assert [r.ok for r in results] == [False, True]


def test_db_now_next_and_guide(tmp_path):
    conn = store.connect(str(tmp_path / "t.sqlite"))
    now = datetime.now(timezone.utc).replace(microsecond=0)
    store.save_programmes(conn, [
        ("c1", "e1", store.iso(now - timedelta(hours=1)), store.iso(now + timedelta(hours=1)), "Ahora", "", "Deportes", "test", store.iso(now)),
        ("c1", "e1", store.iso(now + timedelta(hours=1)), store.iso(now + timedelta(hours=2)), "Siguiente", "", "", "test", store.iso(now)),
    ])
    now_iso = store.iso(now)
    cur = store.current_programme(conn, "c1", now_iso)
    assert cur["title"] == "Ahora"
    nxt = store.next_programme(conn, "c1", now_iso)
    assert nxt["title"] == "Siguiente"
    g = store.guide(conn, "c1", store.iso(now - timedelta(days=1)), store.iso(now + timedelta(days=1)))
    assert [p["title"] for p in g] == ["Ahora", "Siguiente"]
    conn.close()


def test_refresh_end_to_end_and_keeps_data_on_failure(tmp_path):
    (tmp_path / "lista.m3u").write_text(SAMPLE_M3U, encoding="utf-8")
    (tmp_path / "sources.json").write_text(json.dumps({"m3u": "lista.m3u", "database": "db/epg.sqlite", "output_dir": "out"}),
                                           encoding="utf-8")
    now = datetime.now(timezone.utc).replace(microsecond=0)
    epg_ch = [EpgChannel("espn.us", ["ESPN"]), EpgChannel("tudn.mx", ["TUDN"])]
    progs = [Programme("espn.us", now - timedelta(hours=1), now + timedelta(hours=1), "ESPN Ahora"),
             Programme("tudn.mx", now + timedelta(hours=2), now + timedelta(hours=3), "TUDN Evento")]
    ok_prov = FakeProvider("fake", channels=epg_ch, programmes=progs)
    res = refresh(config_path=tmp_path / "sources.json", root=tmp_path, providers=[ok_prov], now=now)
    assert res["ok"] is True and res["programmes"] == 2
    for name in ("epg.xml", "epg.xml.gz", "channels.xml", "channel_mapping.json", "providers_status.json"):
        assert (tmp_path / "out" / name).exists()
    mapping = json.loads((tmp_path / "out" / "channel_mapping.json").read_text(encoding="utf-8"))
    assert mapping["espn.us"]["epg_id"] == "espn.us"
    assert (tmp_path / "db" / "epg.sqlite").exists()

    # proveedor caido: se conservan los programas validos anteriores
    res2 = refresh(config_path=tmp_path / "sources.json", root=tmp_path, providers=[FakeProvider("fake", ok=False)], now=now)
    assert res2["ok"] is False
    conn = store.connect(str(tmp_path / "db" / "epg.sqlite"))
    assert conn.execute("SELECT COUNT(*) FROM programmes").fetchone()[0] == 2
    conn.close()


def test_api_health():
    try:
        from fastapi.testclient import TestClient
    except Exception:
        return
    from backend.app import app
    client = TestClient(app)
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
