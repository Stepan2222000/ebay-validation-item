"""Загрузка объявлений и вычисление их «фактов» для пайплайна. См. SPEC.md §3, §4, §5, §6, §8."""
from __future__ import annotations

from dataclasses import dataclass

from .config import Config
from .db import Databases
from .reference import Reference
from .text import resolve_alias


@dataclass
class Listing:
    item_id: int
    title: str
    description: str
    specifics: list[tuple[str, str]]   # (field_name, value)
    catalog_articles: set[str]         # по каким артикулам объявление найдено


@dataclass
class ListingFacts:
    """Производные данные объявления, не зависящие от конкретной пары."""
    whole_text: str                    # title + specifics + description (для стоп-слов, §8)
    article_text: str                  # текст-источник артикула (§6.1)
    has_article_field: bool
    has_brand_field: bool
    brand: str | None                  # резолвнутый canonical-бренд объявления (§5)
    brand_from: str | None             # 'brand_field' | 'title' | None
    china: bool                        # Country of Origin содержит China (§7 п.1)


async def eligible_item_ids(dbs: Databases) -> list[int]:
    """Живые объявления с хотя бы одной строкой item_specifics (§4)."""
    rows = await dbs.ebay_data.fetch(
        """
        select i.item_id
        from items i
        where i.is_dead = false
          and exists (select 1 from item_specifics s where s.item_id = i.item_id)
        order by i.item_id
        """
    )
    return [r["item_id"] for r in rows]


async def filter_eligible(dbs: Databases, item_ids: list[int]) -> list[int]:
    """Из произвольного списка оставить только eligible: живые + с item_specifics (§4).

    Нужно для инкремента: item_id из дельты changes могут быть мёртвыми или без specifics —
    их пропускаем, существующий результат не трогаем.
    """
    rows = await dbs.ebay_data.fetch(
        """
        select i.item_id
        from items i
        where i.item_id = any($1::bigint[])
          and i.is_dead = false
          and exists (select 1 from item_specifics s where s.item_id = i.item_id)
        """,
        item_ids,
    )
    return [r["item_id"] for r in rows]


async def load_listings(
    dbs: Databases, ref: Reference, item_ids: list[int]
) -> dict[int, Listing]:
    ed = dbs.ebay_data
    items = await ed.fetch(
        "select item_id, title, description_hash from items where item_id = any($1::bigint[])",
        item_ids,
    )
    specs = await ed.fetch(
        "select item_id, field_id, value from item_specifics where item_id = any($1::bigint[])",
        item_ids,
    )
    cat = await ed.fetch(
        "select item_id, article from catalog_items where item_id = any($1::bigint[])",
        item_ids,
    )

    hashes = [bytes(r["description_hash"]) for r in items if r["description_hash"]]
    blobs: dict[bytes, str] = {}
    if hashes:
        for r in await ed.fetch("select hash, content from blobs where hash = any($1::bytea[])", hashes):
            blobs[bytes(r["hash"])] = r["content"]

    specifics_by_item: dict[int, list[tuple[str, str]]] = {}
    for r in specs:
        name = ref.field_names.get(r["field_id"], "")
        specifics_by_item.setdefault(r["item_id"], []).append((name, r["value"]))

    catalog_by_item: dict[int, set[str]] = {}
    for r in cat:
        catalog_by_item.setdefault(r["item_id"], set()).add(r["article"])

    listings: dict[int, Listing] = {}
    for r in items:
        item_id = r["item_id"]
        desc = blobs.get(bytes(r["description_hash"]), "") if r["description_hash"] else ""
        listings[item_id] = Listing(
            item_id=item_id,
            title=r["title"] or "",
            description=desc,
            specifics=specifics_by_item.get(item_id, []),
            catalog_articles=catalog_by_item.get(item_id, set()),
        )
    return listings


def compute_facts(listing: Listing, ref: Reference, cfg: Config) -> ListingFacts:
    spec_values = [v for _, v in listing.specifics]
    whole_text = " ".join([listing.title, *spec_values, listing.description])

    # --- бренд (§5): наличие бренд-поля запрещает fallback в title ---
    brand_values = [v for n, v in listing.specifics if n in cfg.brand_fields]
    has_brand_field = len(brand_values) > 0
    brand: str | None = None
    brand_from: str | None = None
    if has_brand_field:
        brand_from = "brand_field"
        for value in brand_values:
            if value.strip().lower() in cfg.brand_stubs:
                continue
            resolved = resolve_alias(ref.aliases_sorted, value)
            if resolved:
                brand = resolved
                break
    else:
        brand_from = "title"
        brand = resolve_alias(ref.aliases_sorted, listing.title)
    if brand is None:
        brand_from = None

    # --- источник артикула (§6.1): симметрично бренду ---
    article_values = [v for n, v in listing.specifics if n in cfg.article_fields]
    has_article_field = len(article_values) > 0
    article_text = " ".join(article_values) if has_article_field else listing.title

    # --- Country of Origin содержит China (§7 п.1) ---
    china = False
    for name, value in listing.specifics:
        if name == cfg.country_field:
            low = value.lower()
            if any(needle in low for needle in cfg.china_needles):
                china = True
                break

    return ListingFacts(
        whole_text=whole_text,
        article_text=article_text,
        has_article_field=has_article_field,
        has_brand_field=has_brand_field,
        brand=brand,
        brand_from=brand_from,
        china=china,
    )


def pairs_for(listing: Listing, ref: Reference) -> set[str]:
    """smart_id-ы, к которым привязано объявление (§3): article → part_articles → part_id."""
    parts: set[str] = set()
    for article in listing.catalog_articles:
        part_id = ref.article_to_part.get(article)
        if part_id is not None:
            parts.add(part_id)
    return parts
