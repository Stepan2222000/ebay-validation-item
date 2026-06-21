"""CLI. См. SPEC.md §10, §12, §13.

    python -m evi.main init-schema       # создать схему в ebay_validation_item
    python -m evi.main install-trigger   # поставить notify-триггер в ebay_data (запись наружу!)
    python -m evi.main full              # полный прогон по всему каталогу
    python -m evi.main run-once          # один инкрементальный прогон по watermark
    python -m evi.main listen            # непрерывная обработка (LISTEN + поллинг)
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import signal
from pathlib import Path

from .config import load_config
from .db import Databases
from .listener import listen_loop
from .runner import run_full, run_incremental

log = logging.getLogger("evi.main")
_SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


async def _apply_sql(conn, filename: str) -> None:
    path = _SQL_DIR / filename
    await conn.execute(path.read_text(encoding="utf-8"))
    log.info("применён %s", filename)


async def _main() -> None:
    parser = argparse.ArgumentParser(prog="evi")
    parser.add_argument(
        "command",
        choices=["init-schema", "install-trigger", "full", "run-once", "listen"],
    )
    parser.add_argument("--config", default=None, help="путь к config.yaml")
    args = parser.parse_args()

    cfg = load_config(args.config)
    dbs = Databases(cfg)
    await dbs.connect()
    try:
        if args.command == "init-schema":
            await _apply_sql(dbs.validation, "001_schema.sql")
        elif args.command == "install-trigger":
            await _apply_sql(dbs.ebay_data, "010_ebay_notify_trigger.sql")
        elif args.command == "full":
            await run_full(dbs, cfg)
        elif args.command == "run-once":
            await run_incremental(dbs, cfg)
        elif args.command == "listen":
            stop = asyncio.Event()
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    loop.add_signal_handler(sig, stop.set)
                except NotImplementedError:  # на некоторых платформах недоступно
                    pass
            await listen_loop(dbs, cfg, stop)
    finally:
        await dbs.close()


if __name__ == "__main__":
    _setup_logging()
    asyncio.run(_main())
