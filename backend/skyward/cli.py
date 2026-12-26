"""python -m skyward.cli [init-db|serve|demo-check]"""
from __future__ import annotations

import sys
from pathlib import Path


def init_db() -> None:
    from alembic import command
    from alembic.config import Config
    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    command.upgrade(cfg, "head")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "serve"
    if cmd == "init-db":
        init_db()
    elif cmd == "serve":
        import uvicorn
        init_db()
        uvicorn.run("skyward.api:app", host="127.0.0.1", port=int(sys.argv[2]) if len(sys.argv) > 2 else 8000)
    else:
        raise SystemExit(f"unknown command {cmd}")


if __name__ == "__main__":
    main()
