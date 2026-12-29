"""Contrato comun de proveedores de EPG."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ProviderResult:
    name: str
    ok: bool = False
    channels: list = field(default_factory=list)     # list[EpgChannel]
    programmes: list = field(default_factory=list)   # list[Programme]
    error: str = ""
    items: int = 0
    duration_ms: int = 0
