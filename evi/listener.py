"""Непрерывная обработка: LISTEN ebay_changes + страховочный поллинг. См. SPEC.md §10."""
from __future__ import annotations

import asyncio
import logging

from .config import Config
from .db import Databases, _connect
from .reference import load_reference
from .runner import run_incremental

log = logging.getLogger("evi.listener")


async def _open_listener(cfg: Config, on_notify):  # noqa: ANN001
    conn = await _connect(cfg.dsns["ebay_data"])
    await conn.add_listener(cfg.notify_channel, on_notify)
    return conn


async def listen_loop(dbs: Databases, cfg: Config, stop: asyncio.Event | None = None) -> None:
    """Слушать ebay_changes и по уведомлению/таймауту выгребать дельту по watermark.

    Перед каждым drain'ом чиним умершие соединения (сеть до БД нестабильна), так что
    разрыв простаивающего коннекта не роняет сервис. stop — корректная остановка.
    """
    # Справочники грузим один раз (изменения smart/brands_mapping требуют full-прогона, §10).
    ref = await load_reference(dbs)

    wake = asyncio.Event()

    async def on_notify(conn, pid, channel, payload):  # noqa: ANN001
        log.info("notify получен (channel=%s, pid=%s)", channel, pid)
        wake.set()

    # Отдельное соединение под LISTEN: канал живёт в БД ebay_data, где и changes.
    listen_conn = await _open_listener(cfg, on_notify)
    log.info("LISTEN %s; страховочный поллинг каждые %ss", cfg.notify_channel,
             cfg.poll_interval_seconds)

    # Будилка: когда просят остановиться — взводим wake, чтобы цикл вышел из ожидания сразу.
    stop_waker: asyncio.Task | None = None
    if stop is not None:
        async def _waker() -> None:
            await stop.wait()
            wake.set()
        stop_waker = asyncio.ensure_future(_waker())

    def stopping() -> bool:
        return stop is not None and stop.is_set()

    try:
        await dbs.ensure_alive()
        await run_incremental(dbs, cfg, ref)  # стартовый догон по watermark
        while not stopping():
            try:
                await asyncio.wait_for(wake.wait(), timeout=cfg.poll_interval_seconds)
                source = "notify"
            except asyncio.TimeoutError:
                source = "poll"
            wake.clear()
            if stopping():
                break
            # Чиним соединения перед прогоном (рабочие + LISTEN).
            if listen_conn.is_closed():
                log.warning("LISTEN-соединение упало — переподключаюсь")
                listen_conn = await _open_listener(cfg, on_notify)
            await dbs.ensure_alive()
            log.info("wake (%s) → drain", source)
            await run_incremental(dbs, cfg, ref)
    finally:
        if stop_waker is not None and not stop_waker.done():
            stop_waker.cancel()
        if not listen_conn.is_closed():
            await listen_conn.remove_listener(cfg.notify_channel, on_notify)
            await listen_conn.close()
        log.info("остановлен")
