"""Motor multifuente: consulta proveedores en orden de prioridad, une y elimina duplicados."""
from __future__ import annotations

from datetime import datetime, timezone

from providers.base import ProviderResult


def merge_results(results: list[ProviderResult]):
    channels: dict = {}
    programmes = {}
    for res in results:
        if not res.ok:
            continue
        for ch in res.channels:
            cur = channels.get(ch.id)
            if cur is None:
                channels[ch.id] = ch
            else:
                for n in ch.names:
                    if n not in cur.names:
                        cur.names.append(n)
        for p in res.programmes:
            key = (p.channel, p.start, p.stop)
            if key not in programmes:
                programmes[key] = p
    ordered = sorted(programmes.values(), key=lambda x: (x.channel, x.start))
    return list(channels.values()), ordered


class ProviderManager:
    def __init__(self, providers: list):
        self.providers = list(providers)
        self.status: dict[str, dict] = {}

    def fetch_all(self) -> tuple[list, list, list[ProviderResult]]:
        results: list[ProviderResult] = []
        for prov in self.providers:
            try:
                res = prov.fetch()
            except Exception as exc:
                res = ProviderResult(name=getattr(prov, "name", prov.__class__.__name__), ok=False, error=str(exc))
            results.append(res)
            self.status[res.name] = {
                "ok": res.ok, "items": res.items, "error": res.error, "duration_ms": res.duration_ms,
                "checked_at": datetime.now(timezone.utc).isoformat(),
                "last_ok": datetime.now(timezone.utc).isoformat() if res.ok else self.status.get(res.name, {}).get("last_ok", ""),
            }
        channels, programmes = merge_results(results)
        return channels, programmes, results
