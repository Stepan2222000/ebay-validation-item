# ebay_validation_item

Rule-based сервис валидации объявлений eBay против эталонных запчастей каталога `smart`.
Полная спецификация — в [`SPEC.md`](./SPEC.md); план реализации — в [`PLAN.md`](./PLAN.md).

## Состав

- `config.yaml` — конфиг: списки полей, пайплайн, per_brand, параметры, подключения (§12).
- `sql/001_schema.sql` — схема БД `ebay_validation_item` (§9).
- `sql/010_ebay_notify_trigger.sql` — notify-триггер в `ebay_data` (§10, единственная запись наружу).
- `evi/` — пакет:
  - `config.py`, `db.py` — конфиг и подключения к 4 БД (asyncpg, с переподключением умерших коннектов).
  - `text.py` — нормализация и сопоставление бренда/артикула/стоп-слов (§5, §6, §8).
  - `reference.py` — загрузка справочников (smart, brands_mapping, fields, stop_words).
  - `listings.py` — загрузка объявлений, eligibility (§4), резолв бренда (§5), пары (§3).
  - `pipeline.py` — стадии fail-fast + per_brand override (§7).
  - `repo.py` — запись результатов/прогонов, watermark, выборка дельты (§9, §10).
  - `runner.py` — полный (`full`) и инкрементальный (`incremental`) прогоны (§10).
  - `listener.py` — непрерывная обработка: LISTEN + страховочный поллинг + reconnect (§10).
  - `main.py` — CLI.

## Запуск

DSN 4 БД — в `.env` (скопируй `.env.example` → `.env`, впиши пароль). Рантайм — через mise
(Python 3.12+, asyncpg, PyYAML). Деплой в прод — см. [`DEPLOY.md`](./DEPLOY.md).

```bash
cp .env.example .env                 # и вписать пароль (локально — IP:порт, в проде — имена контейнеров)
python -m evi.main init-schema       # создать схему в ebay_validation_item (идемпотентно)
python -m evi.main install-trigger   # поставить notify-триггер в ebay_data (запись наружу!)
python -m evi.main full              # полный прогон по всему каталогу
python -m evi.main run-once          # один инкрементальный прогон по watermark
python -m evi.main listen            # непрерывная обработка (LISTEN + поллинг), стоп по SIGINT/SIGTERM
```

Результаты — в `ebay_validation_item.validation_results` (одна строка на `(item_id, smart_id)`),
сводка прогонов — в `validation_runs`, курсор непрерывной обработки — в `processing_state`.

### Непрерывная обработка (Этап 2)

`install-trigger` ставит row-level `AFTER INSERT` на `changes` → `pg_notify('ebay_changes', '')`
(пустой payload схлопывает пачку вставок в одно уведомление; триггер клонируется на все партиции).
`listen` слушает канал, по уведомлению/таймауту-страховке выгребает из `changes` `item_id` с
`changed_at > watermark`, перевалидирует их пары и двигает watermark. Потеря уведомлений за простой
догоняется по watermark; разрыв простаивающих соединений лечится переподключением.

## Деплой (Этап 3)

Упаковка в Docker + CI/CD (GitHub Actions → Docker Build Cloud → ghcr.io → SSH) — см.
[`DEPLOY.md`](./DEPLOY.md). Файлы: `Dockerfile`, `docker-compose.yml`, `.github/workflows/deploy.yml`,
`.env.example`. В проде крутится `listen` (`restart: unless-stopped`), `on_pair_error=record_and_continue`.

## Вне v1 (§14)

ИИ-агенты по брендам, forbidden/required по полю, мягкое сопоставление артикулов, наполнение
`stop_words`, доработка `article_match_rules` сидерами — отдельной работой по мере надобности.
