"""CLI de JINCHO Sport EPG: refresh | serve | scheduler."""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def cmd_refresh(_args) -> int:
    from scheduler.refresh import refresh
    res = refresh(root=ROOT)
    print(json.dumps({k: v for k, v in res.items() if k != "providers"}, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


def cmd_serve(args) -> int:
    import uvicorn
    uvicorn.run("backend.app:app", host=args.host, port=args.port, reload=False)
    return 0


def cmd_scheduler(_args) -> int:
    from scheduler.refresh import load_config, refresh
    cfg = load_config()
    hours = float(cfg.get("schedule", {}).get("refresh_hours", 6))
    while True:
        try:
            res = refresh(root=ROOT)
            print(time.strftime("%H:%M:%S"), "refresh ok=", res.get("ok"), "programmes=", res.get("programmes"), flush=True)
        except Exception as exc:
            print(time.strftime("%H:%M:%S"), "refresh error:", exc, flush=True)
        time.sleep(max(60.0, hours * 3600))


def main() -> int:
    parser = argparse.ArgumentParser(prog="jincho-epg", description="JINCHO Sport EPG")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("refresh").set_defaults(fn=cmd_refresh)
    s = sub.add_parser("serve")
    s.add_argument("--host", default="0.0.0.0")
    s.add_argument("--port", type=int, default=8090)
    s.set_defaults(fn=cmd_serve)
    sub.add_parser("scheduler").set_defaults(fn=cmd_scheduler)
    args = parser.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
