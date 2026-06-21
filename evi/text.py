"""Примитивы нормализации и сопоставления (без БД). См. SPEC.md §5, §6, §8."""
from __future__ import annotations

import re

_TO_WORDS = re.compile(r"[^0-9a-z]+")       # нижний регистр: всё не-alnum → разделитель слов
_NON_ALNUM = re.compile(r"[^0-9A-Z]+")      # верхний регистр: удалить всё не-alnum


def words(text: str) -> list[str]:
    """Текст → список слов: нижний регистр, все не-буквенно-цифровые символы — разделители (§5)."""
    return _TO_WORDS.sub(" ", text.lower()).split()


def article_norm(token: str) -> str:
    """Нормализация артикула: верхний регистр + удалить все не-буквенно-цифровые (§6.2)."""
    return _NON_ALNUM.sub("", token.upper())


def _contains_subsequence(haystack: list[str], needle: list[str]) -> bool:
    """needle встречается как непрерывная подпоследовательность слов в haystack."""
    n, m = len(haystack), len(needle)
    if m == 0 or m > n:
        return False
    for i in range(n - m + 1):
        if haystack[i:i + m] == needle:
            return True
    return False


def resolve_alias(aliases_sorted: list[tuple[list[str], str]], text: str) -> str | None:
    """Распознать бренд по списку алиасов (§5): словесный матч, длиннейший алиас первым.

    aliases_sorted — список (слова_алиаса, canonical), уже отсортированный по убыванию длины.
    """
    text_words = words(text)
    for alias_words, canonical in aliases_sorted:
        if _contains_subsequence(text_words, alias_words):
            return canonical
    return None


def article_candidates(
    rules: dict[str, list[re.Pattern]],
    expected_brands: set[str],
    article_text: str,
) -> set[str]:
    """Кандидаты-артикулы из текста (§6.2): regex-правила брендов запчасти + все слова текста.

    Контракт правила: кандидат = конкатенация захваченных групп по порядку
    (префикс/мусор автор оставляет вне групп); если групп нет — весь матч.
    """
    upper = article_text.upper()  # правила написаны в верхнем регистре (классы [A-Z0-9])
    candidates: set[str] = set()
    for brand in expected_brands:
        for rx in rules.get(brand, ()):
            for match in rx.finditer(upper):
                groups = match.groups()
                raw = "".join(g for g in groups if g) if groups else match.group(0)
                candidates.add(article_norm(raw))
    # Страховка: все слова текста как кандидаты (для брендов без правил). В отчёт не идут.
    for token in article_text.split():
        candidates.add(article_norm(token))
    candidates.discard("")
    return candidates


def stop_word_hit(text: str, entries: list[tuple[str, str]]) -> str | None:
    """Первое сработавшее стоп-слово (§8). entries — список (word, match_mode), регистронезависимо."""
    lowered = text.lower()
    text_words = words(text)
    for word, mode in entries:
        if mode == "substring":
            if word.lower() in lowered:
                return word
        elif mode == "regex":
            if re.search(word, text, re.IGNORECASE):
                return word
        else:  # word (по умолчанию)
            if _contains_subsequence(text_words, words(word)):
                return word
    return None
