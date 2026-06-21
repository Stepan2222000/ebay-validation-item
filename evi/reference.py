"""Загрузка справочных данных: smart (эталон), brands_mapping (алиасы/правила),
ebay_data.fields, ebay_validation_item.stop_words. См. SPEC.md §2, §8."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .db import Databases
from .text import article_norm, words


@dataclass
class Reference:
    # brands_mapping
    aliases_sorted: list[tuple[list[str], str]]          # (слова_алиаса, canonical), длиннейший первым
    rules: dict[str, list[re.Pattern]]                   # canonical -> compiled regex
    # smart
    article_to_part: dict[str, str]                      # article -> part_id
    part_articles: dict[str, set[str]]                   # part_id -> нормализованные articles[]
    part_brands: dict[str, set[str]]                     # part_id -> canonical-бренды
    # ebay_data
    field_names: dict[int, str]                          # field_id -> name
    # ebay_validation_item
    stop_words_global: list[tuple[str, str]] = field(default_factory=list)
    stop_words_by_brand: dict[str, list[tuple[str, str]]] = field(default_factory=dict)

    def stop_words_for(self, brand: str | None) -> list[tuple[str, str]]:
        entries = list(self.stop_words_global)
        if brand:
            entries.extend(self.stop_words_by_brand.get(brand, ()))
        return entries


async def load_reference(dbs: Databases) -> Reference:
    # --- brands_mapping: алиасы ---
    alias_rows = await dbs.brands_mapping.fetch("select alias, canonical from brand_aliases")
    aliases = [(words(r["alias"]), r["canonical"]) for r in alias_rows]
    aliases = [(w, c) for w, c in aliases if w]                # пустые алиасы отбрасываем
    aliases.sort(key=lambda wc: (-len(wc[0]), -sum(len(t) for t in wc[0])))  # длиннейший первым

    # --- brands_mapping: regex-правила артикулов (битый regex здесь → падаем, §11) ---
    rule_rows = await dbs.brands_mapping.fetch(
        "select canonical, find_regex from article_match_rules where enabled"
    )
    rules: dict[str, list[re.Pattern]] = {}
    for r in rule_rows:
        rules.setdefault(r["canonical"], []).append(re.compile(r["find_regex"]))

    # --- smart: эталон ---
    article_to_part = {
        r["article"]: r["part_id"]
        for r in await dbs.smart.fetch("select article, part_id from part_articles")
    }
    part_articles = {
        r["id"]: {article_norm(a) for a in (r["articles"] or [])} - {""}
        for r in await dbs.smart.fetch("select id, articles from parts")
    }
    part_brands: dict[str, set[str]] = {}
    for r in await dbs.smart.fetch("select part_id, brand from part_brands"):
        part_brands.setdefault(r["part_id"], set()).add(r["brand"])

    # --- ebay_data: словарь полей ---
    field_names = {
        r["field_id"]: r["name"]
        for r in await dbs.ebay_data.fetch("select field_id, name from fields")
    }

    ref = Reference(
        aliases_sorted=aliases,
        rules=rules,
        article_to_part=article_to_part,
        part_articles=part_articles,
        part_brands=part_brands,
        field_names=field_names,
    )

    # --- ebay_validation_item: стоп-слова ---
    for r in await dbs.validation.fetch("select brand, word, match_mode from stop_words"):
        entry = (r["word"], r["match_mode"])
        if r["brand"] is None:
            ref.stop_words_global.append(entry)
        else:
            ref.stop_words_by_brand.setdefault(r["brand"], []).append(entry)

    return ref
