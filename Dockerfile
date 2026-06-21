FROM python:3.13-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY config.yaml .
COPY sql ./sql
COPY evi ./evi

ENV PYTHONUNBUFFERED=1

# По умолчанию — непрерывная обработка. Разовые команды (init-schema, install-trigger,
# full, run-once) запускаются через `docker compose run validator python -m evi.main <cmd>`.
CMD ["python", "-m", "evi.main", "listen"]
