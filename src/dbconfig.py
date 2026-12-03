"""Загрузка и проверка конфигурации PostgreSQL и TOML-значений."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class DBSettings:
    """Параметры подключения, загруженные из ``.env``."""

    host: str
    port: int
    database: str
    user: str
    password: str


class DatabaseConfiguration:
    """Предоставлять проверенные настройки подключения и TOML-значения."""

    @classmethod
    def _load_settings(cls, path: Path) -> DBSettings:
        """Прочитать обязательные параметры подключения из ``.env``."""

        values = cls._read_env(path)
        host = cls._required_env(values, "DB_HOST")
        port_text = cls._required_env(values, "DB_PORT")
        try:
            port = int(port_text)
        except ValueError as error:
            raise ValueError("DB_PORT должен быть целым числом") from error
        if not 1 <= port <= 65535:
            raise ValueError("DB_PORT должен находиться в диапазоне 1..65535")
        return DBSettings(
            host=host,
            port=port,
            database=cls._required_env(values, "DB_NAME"),
            user=cls._required_env(values, "DB_USER"),
            password=cls._required_env(values, "DB_PASSWORD"),
        )

    @staticmethod
    def _read_env(path: Path) -> dict[str, str]:
        """Разобрать простой dotenv-файл без изменения ``os.environ``."""

        values: dict[str, str] = {}
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].lstrip()
            key, separator, value = line.partition("=")
            if not separator or not key.strip():
                raise ValueError(f"Некорректная строка в {path.name}: {raw_line}")
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            values[key.strip()] = value
        return values

    @staticmethod
    def _required_env(values: dict[str, str], name: str) -> str:
        """Получить обязательную непустую переменную из разобранного ``.env``."""

        value = values.get(name, "").strip()
        if not value:
            raise ValueError(f"В .env отсутствует обязательная переменная {name}")
        return value

    @staticmethod
    def _required_text(data: dict[str, object], key: str, context: str) -> str:
        """Получить обязательное непустое текстовое поле TOML-таблицы."""

        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{context}.{key} должен быть непустой строкой")
        return value.strip()

    @staticmethod
    def _required_string(value: object, context: str) -> str:
        """Проверить, что значение является непустой строкой, и нормализовать его."""

        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{context} должен быть непустой строкой")
        return value.strip()

    @staticmethod
    def _required_list(data: dict[str, object], key: str, context: str) -> list[object]:
        """Получить обязательное поле-список из TOML-таблицы."""

        value = data.get(key)
        if not isinstance(value, list):
            raise ValueError(f"{context}.{key} должен быть списком")
        return value

    @staticmethod
    def _required_mapping(value: object, context: str) -> dict[str, object]:
        """Проверить, что значение является TOML-таблицей."""

        if not isinstance(value, dict):
            raise ValueError(f"{context} должен быть TOML-таблицей")
        return value


__all__ = ["DBSettings", "DatabaseConfiguration"]
