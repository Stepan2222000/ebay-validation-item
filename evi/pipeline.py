"""Пайплайн проверок: fail-fast + per_brand override. См. SPEC.md §7, §11.

Каждая стадия — функция (PairContext) -> reason|None: None = пройдено, строка = причина отказа.
Бренд резолвится до пайплайна (см. listings.compute_facts), поэтому per_brand-override
вычисляется по уже известному бренду объявления.
"""
from __future__ import annotations

from dataclasses import dataclass

from .config import Config
from .listings import Listing, ListingFacts
from .reference import Reference
from .text import article_candidates, stop_word_hit


@dataclass
class PairContext:
    listing: Listing
    facts: ListingFacts
    smart_id: str
    expected_brands: set[str]
    expected_articles: set[str]
    ref: Reference
    cfg: Config


@dataclass
class Verdict:
    status: str                  # 'pass' | 'fail' | 'error'
    failed_check: str | None
    reason: str | None


# --- стадии (§7) ---

def stage_country_china(ctx: PairContext) -> str | None:
    if ctx.facts.china:
        return "Country of Origin содержит China"
    return None


def stage_brand_resolved(ctx: PairContext) -> str | None:
    if ctx.facts.brand is not None:
        return None
    if ctx.facts.has_brand_field:
        return "бренд-поле заполнено, но значение не распознано как наш бренд"
    return "бренд не распознан в title (бренд-полей нет)"


def stage_brand_match(ctx: PairContext) -> str | None:
    if ctx.facts.brand in ctx.expected_brands:
        return None
    expected = ", ".join(sorted(ctx.expected_brands))
    return f"бренд {ctx.facts.brand} не входит в ожидаемые [{expected}]"


def stage_stop_words(ctx: PairContext) -> str | None:
    entries = ctx.ref.stop_words_for(ctx.facts.brand)
    hit = stop_word_hit(ctx.facts.whole_text, entries)
    if hit is not None:
        return f"найдено стоп-слово «{hit}»"
    return None


def stage_article_present(ctx: PairContext) -> str | None:
    candidates = article_candidates(ctx.ref.rules, ctx.expected_brands, ctx.facts.article_text)
    if candidates & ctx.expected_articles:
        return None
    where = "значениях article-полей" if ctx.facts.has_article_field else "title (article-полей нет)"
    return f"артикул из articles[] не найден в {where}"


STAGES = {
    "country_china": stage_country_china,
    "brand_resolved": stage_brand_resolved,
    "brand_match": stage_brand_match,
    "stop_words": stage_stop_words,
    "article_present": stage_article_present,
}


def effective_pipeline(cfg: Config, brand: str | None) -> list[str]:
    """Глобальный порядок с учётом per_brand-override по резолвнутому бренду (§7.1)."""
    stages = list(cfg.pipeline)
    if brand and brand in cfg.per_brand:
        override = cfg.per_brand[brand]
        disabled = set(override.get("disable", ()))
        stages = [s for s in stages if s not in disabled]
        for added in override.get("add", ()):
            if added not in stages:
                stages.append(added)
    return stages


def evaluate_pair(ctx: PairContext) -> Verdict:
    """Вердикт по паре: сначала data-error (§11), затем fail-fast пайплайн (§7)."""
    if not ctx.expected_brands:
        return Verdict("error", None, "у запчасти нет бренда в part_brands")

    for name in effective_pipeline(ctx.cfg, ctx.facts.brand):
        stage = STAGES.get(name)
        if stage is None:
            raise KeyError(f"неизвестная стадия пайплайна: {name}")
        reason = stage(ctx)
        if reason is not None:
            return Verdict("fail", name, reason)
    return Verdict("pass", None, None)
