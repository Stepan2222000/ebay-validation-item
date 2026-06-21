"""Загрузка конфиг-файла (§12) и DSN подключений из окружения (.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = _ROOT / "config.yaml"
_DOTENV_PATH = _ROOT / ".env"

# Имя БД (как в коде) -> имя переменной окружения с DSN.
_DSN_ENV = {
    "ebay_data": "EBAY_DATA_DSN",
    "smart": "SMART_DSN",
    "brands_mapping": "BRANDS_MAPPING_DSN",
    "ebay_validation_item": "VALIDATOR_DSN",
}


def _load_dotenv(path: Path = _DOTENV_PATH) -> None:
    """Подгрузить .env в окружение (без перетирания уже заданных переменных).

    В проде переменные приходят из docker-compose `env_file`; .env нужен для локалки.
    Без внешних зависимостей — простой парсер KEY=VALUE.
    """
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = value.strip()


@dataclass
class Config:
    raw: dict[str, Any]

    @property
    def dsns(self) -> dict[str, str]:
        """DSN на каждую БД из окружения (§13). Падаем явно, если переменной нет."""
        out: dict[str, str] = {}
        missing: list[str] = []
        for name, env in _DSN_ENV.items():
            dsn = os.environ.get(env)
            if not dsn:
                missing.append(env)
            else:
                out[name] = dsn
        if missing:
            raise RuntimeError(
                f"не заданы переменные окружения с DSN: {', '.join(missing)} "
                f"(см. .env.example)"
            )
        return out

    @property
    def brand_fields(self) -> set[str]:
        return set(self.raw["brand_fields"])

    @property
    def article_fields(self) -> set[str]:
        return set(self.raw["article_fields"])

    @property
    def brand_stubs(self) -> set[str]:
        return {s.strip().lower() for s in self.raw["matching"]["brand_stubs"]}

    @property
    def article_stubs(self) -> set[str]:
        return {s.strip().lower() for s in self.raw["matching"]["article_stubs"]}

    @property
    def country_field(self) -> str:
        return self.raw["matching"]["country_field"]

    @property
    def china_needles(self) -> list[str]:
        return [s.lower() for s in self.raw["matching"]["china_needles"]]

    @property
    def pipeline(self) -> list[str]:
        return list(self.raw["pipeline"])

    @property
    def per_brand(self) -> dict[str, dict]:
        return self.raw.get("per_brand") or {}

    @property
    def batch_size(self) -> int:
        return int(self.raw["processing"]["batch_size"])

    @property
    def on_pair_error(self) -> str:
        return self.raw["processing"]["on_pair_error"]

    @property
    def notify_channel(self) -> str:
        return self.raw["processing"]["notify_channel"]

    @property
    def poll_interval_seconds(self) -> int:
        return int(self.raw["processing"]["poll_interval_seconds"])


def load_config(path: str | Path | None = None) -> Config:
    _load_dotenv()
    path = Path(path) if path else DEFAULT_CONFIG_PATH
    with open(path, "r", encoding="utf-8") as fh:
        return Config(yaml.safe_load(fh))
