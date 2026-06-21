"""Оркестрация прогонов: full (весь каталог) и incremental (дельта по watermark).
См. SPEC.md §3, §4, §10, §11."""
from __future__ import annotations

import datetime as dt
import logging
from collections import Counter

from .config import Config
from .db import Databases
from .listings import (
    Listing,
    compute_facts,
    eligible_item_ids,
    filter_eligible,
    load_listings,
    pairs_for,
)
from .pipeline import PairContext, Verdict, evaluate_pair
from .reference import Reference, load_reference
from .repo import (
    delta_item_ids,
    finalize_run,
    max_change_ts,
    read_watermark,
    set_watermark,
    start_run,
    write_results,
)

log = logging.getLogger("evi.runner")

_EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)


class PairDataError(RuntimeError):
    """Кривые данные конкретной пары — роняем прогон после сохранения (§11)."""


def _chunks(items: list, size: int):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def _evaluate_listing(item_id, listing: Listing, ref: Reference, cfg: Config) -> list[tuple[int, str, Verdict]]:
    facts = compute_facts(listing, ref, cfg)
    out: list[tuple[int, str, Verdict]] = []
    for smart_id in pairs_for(listing, ref):
        ctx = PairContext(
            listing=listing,
            facts=facts,
            smart_id=smart_id,
            expected_brands=ref.part_brands.get(smart_id, set()),
            expected_articles=ref.part_articles.get(smart_id, set()),
            ref=ref,
            cfg=cfg,
        )
        out.append((item_id, smart_id, evaluate_pair(ctx)))
    return out


async def _process(
    dbs: Databases, cfg: Config, ref: Reference, run_id: int, item_ids: list[int], stats: Counter, label: str
) -> None:
    """Прогнать список item_id батчами: загрузить, оценить пары, записать (коммит до crash, §11)."""
    for batch_no, batch in enumerate(_chunks(item_ids, cfg.batch_size), 1):
        listings = await load_listings(dbs, ref, batch)
        results: list[tuple[int, str, Verdict]] = []
        for item_id in batch:
            listing = listings.get(item_id)
            if listing is None:
                continue
            results.extend(_evaluate_listing(item_id, listing, ref, cfg))

        await write_results(dbs.validation, run_id, results)
        for _, _, verdict in results:
            stats[verdict.status] += 1
        stats["pairs"] += len(results)
        log.info("[%s] batch %d: items=%d pairs=%d (pass=%d fail=%d error=%d)",
                 label, batch_no, len(batch), len(results),
                 stats["pass"], stats["fail"], stats["error"])

        bad = next((r for r in results if r[2].status == "error"), None)
        if bad is not None and cfg.on_pair_error == "crash":
            item_id, smart_id, verdict = bad
            raise PairDataError(
                f"пара ({item_id}, {smart_id}): {verdict.reason}. "
                f"Прогон run_id={run_id} остановлен (результаты сохранены)."
            )


async def run_full(dbs: Databases, cfg: Config, ref: Reference | None = None) -> dict:
    """Полный прогон по всему каталогу (§10, первый старт)."""
    if ref is None:
        ref = await load_reference(dbs)
    item_ids = await eligible_item_ids(dbs)
    cutoff = await max_change_ts(dbs.ebay_data)

    run_id = await start_run(dbs.validation, "full")
    stats: Counter = Counter(eligible_items=len(item_ids))
    log.info("[full] run_id=%d eligible_items=%d batch_size=%d", run_id, len(item_ids), cfg.batch_size)

    await _process(dbs, cfg, ref, run_id, item_ids, stats, "full")

    await set_watermark(dbs.validation, cutoff or _EPOCH)
    await finalize_run(dbs.validation, run_id, dict(stats))
    log.info("[full] done run_id=%d stats=%s watermark=%s", run_id, dict(stats), cutoff)
    return dict(stats)


async def run_incremental(dbs: Databases, cfg: Config, ref: Reference | None = None) -> dict:
    """Инкрементальный прогон: дельта item_id из changes по watermark (§10)."""
    if ref is None:
        ref = await load_reference(dbs)

    watermark = await read_watermark(dbs.validation)
    cutoff = await max_change_ts(dbs.ebay_data)
    if cutoff is None or cutoff <= watermark:
        log.info("[incr] нет дельты (watermark=%s)", watermark)
        return {}

    delta_ids = await delta_item_ids(dbs.ebay_data, watermark, cutoff)
    eligible_ids = await filter_eligible(dbs, delta_ids)

    run_id = await start_run(dbs.validation, "incremental")
    stats: Counter = Counter(delta_items=len(delta_ids), eligible_items=len(eligible_ids))
    log.info("[incr] run_id=%d window=(%s, %s] delta_items=%d eligible=%d",
             run_id, watermark, cutoff, len(delta_ids), len(eligible_ids))

    await _process(dbs, cfg, ref, run_id, eligible_ids, stats, "incr")

    await set_watermark(dbs.validation, cutoff)
    await finalize_run(dbs.validation, run_id, dict(stats))
    log.info("[incr] done run_id=%d stats=%s watermark->%s", run_id, dict(stats), cutoff)
    return dict(stats)
