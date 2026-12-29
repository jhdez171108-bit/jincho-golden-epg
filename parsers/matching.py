"""Identificacion de canales M3U contra canales EPG (XMLTV)."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from parsers.m3u import Channel, normalize
from parsers.xmltv import EpgChannel

FUZZY_MIN = 0.86
AMBIGUOUS_DELTA = 0.02
PREFIX_RE = re.compile(r"^[A-Za-z]{2,3}\s*[-–—:|]\s*")
QUALITY_RE = re.compile(r"\b(hd|fhd|uhd|4k|8k|sd|hq|1080p|720p)\b")


def similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def name_variants(raw: str) -> list[str]:
    """Variantes utiles de un nombre: original, sin prefijo de pais ("MX - ESPN") y sin calidad ("ESPN HD")."""
    variants: list[str] = []
    for text in (raw or "", PREFIX_RE.sub("", raw or "")):
        n = normalize(text)
        if n and n not in variants:
            variants.append(n)
        q = QUALITY_RE.sub(" ", n).strip()
        if q and q not in variants:
            variants.append(q)
    return variants


def _pick_by_country(candidates: list[str], pref: tuple[str, ...]) -> str:
    for cc in pref:
        for cid in candidates:
            if cid.lower().endswith("." + cc.lower()):
                return cid
    return ""


def match_channels(m3u_channels: list[Channel], epg_channels: list[EpgChannel], country_preference: tuple[str, ...] = ()) -> dict[str, dict]:
    """Devuelve {channel_id: {epg_id, method, score, candidates}}.

    Orden: tvg-id exacto -> nombre normalizado exacto -> similitud (con revision de ambiguedad).
    """
    by_id: dict[str, str] = {}
    by_name: dict[str, list[str]] = {}
    all_names: list[tuple[str, str]] = []
    for ec in epg_channels:
        by_id.setdefault(ec.id.lower(), ec.id)
        for n in (ec.names or [ec.id]):
            for variant in name_variants(n):
                bucket = by_name.setdefault(variant, [])
                if ec.id not in bucket:
                    bucket.append(ec.id)
                all_names.append((variant, ec.id))

    result: dict[str, dict] = {}
    for ch in m3u_channels:
        key = normalize(ch.tvg_name or ch.name)
        tvg = (ch.tvg_id or "").strip().lower()
        if tvg and tvg in by_id:
            result[ch.id] = {"epg_id": by_id[tvg], "method": "tvg-id", "score": 1.0, "candidates": []}
            continue
        hits = by_name.get(key) or []
        if len(hits) == 1:
            result[ch.id] = {"epg_id": hits[0], "method": "name", "score": 1.0, "candidates": []}
            continue
        if len(hits) > 1:
            result[ch.id] = {"epg_id": _pick_by_country(hits, country_preference), "method": "ambiguous-name", "score": 1.0, "candidates": hits[:8]}
            continue
        scored: dict[str, float] = {}
        for nn, eid in all_names:
            if not nn:
                continue
            sc = similarity(key, nn)
            if sc > scored.get(eid, 0.0):
                scored[eid] = sc
        if not scored:
            continue
        ranked = sorted(scored.items(), key=lambda kv: kv[1], reverse=True)
        best_id, best_sc = ranked[0]
        if best_sc < FUZZY_MIN:
            continue
        second = ranked[1][1] if len(ranked) > 1 else 0.0
        if second >= best_sc - AMBIGUOUS_DELTA:
            cands = [r[0] for r in ranked if r[1] >= best_sc - AMBIGUOUS_DELTA]
            result[ch.id] = {"epg_id": _pick_by_country(cands, country_preference), "method": "ambiguous-fuzzy", "score": round(best_sc, 3),
                             "candidates": [r[0] for r in ranked[:8]]}
        else:
            result[ch.id] = {"epg_id": best_id, "method": "fuzzy", "score": round(best_sc, 3), "candidates": []}
    return result
