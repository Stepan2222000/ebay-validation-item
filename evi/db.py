"""Подключения к 4 БД через asyncpg по DSN из окружения. Внешние — read-only,
ebay_validation_item — rw (§2, §13). С ретраями коннекта и переподключением умерших."""
from __future__ import annotations

import asyncio
import logging

import asyncpg

from .config import Config

log = logging.getLogger("evi.db")

_CONNECT_TIMEOUT = 15      # сек на попытку (быстро ловим сетевые заминки вместо зависания)
_CONNECT_RETRIES = 3       # ретраи только на этапе установления соединения


class Databases:
    """Держит по одному соединению на каждую БД на время работы процесса."""

    def __init__(self, config: Config) -> None:
        self._dsns = config.dsns
        self.ebay_data: asyncpg.Connection | None = None
        self.smart: asyncpg.Connection | None = None
        self.brands_mapping: asyncpg.Connection | None = None
        self.validation: asyncpg.Connection | None = None

    async def connect(self) -> None:
        self.ebay_data = await _connect(self._dsns["ebay_data"])
        self.smart = await _connect(self._dsns["smart"])
        self.brands_mapping = await _connect(self._dsns["brands_mapping"])
        self.validation = await _connect(self._dsns["ebay_validation_item"])

    async def ensure_alive(self) -> None:
        """Проверить живость рабочих соединений и переподключить умершие.

        Нужно для долгоживущего listen-сервиса: простаивающее соединение может быть
        разорвано сетью/файрволом, и тогда следующий запрос упал бы (§10, надёжность).
        """
        self.ebay_data = await _ensure_alive(self.ebay_data, self._dsns["ebay_data"])
        self.smart = await _ensure_alive(self.smart, self._dsns["smart"])
        self.brands_mapping = await _ensure_alive(self.brands_mapping, self._dsns["brands_mapping"])
        self.validation = await _ensure_alive(self.validation, self._dsns["ebay_validation_item"])

    async def close(self) -> None:
        for conn in (self.ebay_data, self.smart, self.brands_mapping, self.validation):
            if conn is not None:
                await conn.close()


async def _connect(dsn: str) -> asyncpg.Connection:
    last: Exception | None = None
    for attempt in range(1, _CONNECT_RETRIES + 1):
        try:
            return await asyncpg.connect(dsn=dsn, timeout=_CONNECT_TIMEOUT)
        except (OSError, asyncio.TimeoutError) as exc:
            last = exc
            log.warning("коннект попытка %d/%d не удалась: %r", attempt, _CONNECT_RETRIES, exc)
            if attempt < _CONNECT_RETRIES:
                await asyncio.sleep(2)
    raise last  # type: ignore[misc]


async def _ensure_alive(conn: asyncpg.Connection | None, dsn: str) -> asyncpg.Connection:
    if conn is not None and not conn.is_closed():
        try:
            await conn.fetchval("select 1")
            return conn
        except Exception as exc:  # соединение «битое» (half-open и т.п.) — пересоздаём
            log.warning("соединение не отвечает (%r), переподключаюсь", exc)
            try:
                await conn.close()
            except Exception:
                pass
    return await _connect(dsn)
