"""Запись результатов/прогонов в ebay_validation_item и чтение служебных данных. SPEC.md §9, §10."""
from __future__ import annotations

import datetime as dt
import json

import asyncpg

from .pipeline import Verdict

_UPSERT_RESULT = """
insert into validation_results (item_id, smart_id, status, failed_check, reason, run_id, checked_at)
values ($1, $2, $3, $4, $5, $6, now())
on conflict (item_id, smart_id) do update set
    status       = excluded.status,
    failed_check = excluded.failed_check,
    reason       = excluded.reason,
    run_id       = excluded.run_id,
    checked_at   = excluded.checked_at
"""


async def start_run(conn: asyncpg.Connection, kind: str) -> int:
    return await conn.fetchval(
        "insert into validation_runs (kind, started_at) values ($1, now()) returning run_id",
        kind,
    )


async def finalize_run(conn: asyncpg.Connection, run_id: int, stats: dict) -> None:
    await conn.execute(
        "update validation_runs set finished_at = now(), stats = $2 where run_id = $1",
        run_id,
        json.dumps(stats),
    )


async def write_results(
    conn: asyncpg.Connection,
    run_id: int,
    results: list[tuple[int, str, Verdict]],
) -> None:
    """Upsert батча результатов в одной транзакции (crash-safety, §11)."""
    rows = [
        (item_id, smart_id, v.status, v.failed_check, v.reason, run_id)
        for item_id, smart_id, v in results
    ]
    async with conn.transaction():
        await conn.executemany(_UPSERT_RESULT, rows)


async def max_change_ts(ed: asyncpg.Connection) -> dt.datetime | None:
    """Максимальный changes.changed_at — точка отсечки watermark (§10)."""
    return await ed.fetchval("select max(changed_at) from changes")


async def read_watermark(conn: asyncpg.Connection) -> dt.datetime:
    return await conn.fetchval("select watermark from processing_state where id = 1")


async def delta_item_ids(
    ed: asyncpg.Connection, watermark: dt.datetime, cutoff: dt.datetime
) -> list[int]:
    """Уникальные item_id из changes в окне (watermark, cutoff] (§10).

    Окно закрыто сверху фиксированным cutoff, чтобы строки, прилетевшие во время
    выборки, не были «проскочены» при сдвиге watermark.
    """
    rows = await ed.fetch(
        "select distinct item_id from changes where changed_at > $1 and changed_at <= $2",
        watermark,
        cutoff,
    )
    return [r["item_id"] for r in rows]


async def set_watermark(conn: asyncpg.Connection, watermark: dt.datetime) -> None:
    await conn.execute(
        "update processing_state set watermark = $1, updated_at = now() where id = 1",
        watermark,
    )
