-- Схема БД ebay_validation_item (данные сервиса и результаты). См. SPEC.md §9, §12.
-- Идемпотентно: применяется через `python -m evi.main init-schema`.

create table if not exists validation_runs (
    run_id      bigint generated always as identity primary key,
    kind        text not null check (kind in ('incremental', 'full')),
    started_at  timestamptz not null default now(),
    finished_at timestamptz,
    stats       jsonb
);

-- Одна актуальная строка на (item_id, smart_id). Минимальная модель: вердикт + причина (§9).
create table if not exists validation_results (
    item_id      bigint not null,
    smart_id     text   not null,
    status       text   not null check (status in ('pass', 'fail', 'error')),
    failed_check text,                 -- машинное имя упавшей проверки, NULL для pass
    reason       text,                 -- человекочитаемая причина (рус.), NULL для pass
    run_id       bigint references validation_runs (run_id),
    checked_at   timestamptz not null default now(),
    primary key (item_id, smart_id)
);

create index if not exists validation_results_smart_idx  on validation_results (smart_id);
create index if not exists validation_results_status_idx on validation_results (status);
create index if not exists validation_results_run_idx    on validation_results (run_id);

-- Watermark непрерывной обработки (Этап 2). Единственная строка id=1.
create table if not exists processing_state (
    id         smallint primary key default 1 check (id = 1),
    watermark  timestamptz not null default 'epoch'::timestamptz,
    updated_at timestamptz not null default now()
);
insert into processing_state (id) values (1) on conflict do nothing;

-- Стоп-слова (§8): brand NULL = глобально. Наполняется данными, не кодом.
create table if not exists stop_words (
    id         bigint generated always as identity primary key,
    brand      text,                   -- NULL = глобальное
    word       text not null,
    match_mode text not null default 'word' check (match_mode in ('substring', 'word', 'regex'))
);
create index if not exists stop_words_brand_idx on stop_words (brand);
