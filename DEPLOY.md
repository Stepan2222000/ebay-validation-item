# Деплой ebay_validation_item

Поток: `git push origin main` → GitHub Actions → Docker Build Cloud → ghcr.io → SSH на сервер →
`docker compose up`. Сервис — один long-running воркер `listen` (по умолчанию). Базы — контейнеры
в сети `db_default`, доступны по именам на порту 5432.

> ⚠️ Перед первым деплоем проверь на сервере имена контейнеров БД:
> `docker network inspect db_default --format '{{range .Containers}}{{.Name}} {{end}}'`
> Ожидаются `ebay_data`, `smart`, `brands_mapping`, `ebay_validation_item`. Если иначе — поправь DSN в `.env`.

## Разовая настройка нового проекта

1. **GitHub-репо** (public) `Stepan2222000/ebay-validation-item`, запушить эту папку в `main`.
2. **Секреты GH** (`gh secret set ...`):
   - `SSH_HOST=194.164.245.107`, `SSH_USER=root`, `SSH_PRIVATE_KEY=<приватный deploy-ключ>`
   - `DOCKERHUB_USERNAME=stepanorlov`, `DOCKERHUB_TOKEN=<Docker Hub PAT>`
   (deploy-ключ — публичную часть положить в `/root/.ssh/authorized_keys` на сервере.)
3. **На сервере**:
   ```sh
   mkdir -p /root/ebay_validation_item_app
   git clone https://github.com/Stepan2222000/ebay-validation-item /root/ebay_validation_item_app
   cd /root/ebay_validation_item_app
   cp .env.example .env      # и раскомментировать ПРОД-блок (имена контейнеров, порт 5432), вписать пароль
   ```
4. **Push в `main`** → GHA соберёт образ (DBC) → ghcr → задеплоит. Следить: `gh run watch <id> --exit-status`.

## Первичная инициализация БД (один раз, с сервера)

После того как образ собрался и подтянулся:
```sh
cd /root/ebay_validation_item_app
docker compose run --rm validator python -m evi.main init-schema       # схема ebay_validation_item
docker compose run --rm validator python -m evi.main install-trigger    # notify-триггер в ebay_data
docker compose run --rm validator python -m evi.main full               # первичный полный прогон (по желанию)
docker compose up -d                                                    # запустить listen
```

## Эксплуатация

```sh
docker compose logs -f --tail=200                                   # логи воркера
docker compose run --rm validator python -m evi.main run-once       # разовый инкремент вручную
docker compose run --rm validator python -m evi.main full           # переосновать всё (после правок smart/brands_mapping)
IMAGE_TAG=<sha> docker compose up -d                                # откат на конкретный образ
```

## Замечания

- Секреты (DSN с паролями) — только в `.env` на сервере, в git не коммитятся.
- В проде `on_pair_error: record_and_continue` (кривая пара → `status=error`, сервис не падает).
- Изменения в `smart`/`brands_mapping`/`config.yaml` не подхватываются автоматически — нужен `full`
  и/или перезапуск контейнера (конфиг читается на старте).
- Правки `brands_mapping` (алиасы, `article_match_rules`) делаются отдельными SQL-сидерами вручную,
  не сервисом.
