-- Применяется к БД ebay_data. Единственная запись сервиса во внешнюю БД (SPEC.md §10).
-- Ставится отдельным осознанным шагом: `python -m evi.main install-trigger`.
--
-- Row-level AFTER INSERT на родителе changes: Postgres клонирует триггер на все партиции
-- (и на будущие), поэтому он срабатывает и при вставке напрямую в месячную партицию.
-- pg_notify с пустым payload: одинаковые уведомления в одной транзакции схлопываются в одно,
-- значит пачка вставок скрапера даёт по сути одно уведомление (проверено вживую).

-- Старые notify-триггеры убираем. ВНИМАНИЕ: *_log (items_log/specifics_log/membership_log) —
-- это логгеры скрапера, которые ПИШУТ в changes; их НЕ трогаем.
drop trigger if exists validator_notify_changes  on changes;
drop trigger if exists validator_notify_items    on items;
drop trigger if exists validator_notify_catalog  on catalog_items;
drop trigger if exists validator_notify_shipping on item_shipping;

create or replace function evi_notify_changes() returns trigger
language plpgsql as $$
begin
    perform pg_notify('ebay_changes', '');
    return null;
end$$;

drop trigger if exists evi_changes_notify on changes;
create trigger evi_changes_notify
    after insert on changes
    for each row execute function evi_notify_changes();
