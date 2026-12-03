"""Общие преобразования для операций с прикладными таблицами."""

from datetime import datetime


class DBTableHelpers:
    """Предоставлять общие проверки и преобразования значений таблиц."""

    def __init__(self, schema: str) -> None:
        """Связать набор операций с конкретной схемой PostgreSQL."""

        self.schema = schema

    @staticmethod
    def _optional_float(value: object) -> float | None:
        """Преобразовать числовое значение базы данных в ``float``."""

        return None if value is None else float(str(value))

    @staticmethod
    def _optional_timestamz(value: object) -> datetime | None:
        """Преобразовать значение ``TIMESTAMPTZ`` в ``datetime``.

        Args:
            value: объект ``datetime``, ISO-строка базы данных, строка формата
                ``DD.MM.YYYY HH:mm:SS`` или ``None``.

        Returns:
            Объект ``datetime`` либо ``None``. Для отображения результата в
            требуемом формате используется ``strftime("%d.%m.%Y %H:%M:%S")``.

        Raises:
            TypeError: если передано значение неподдерживаемого типа.
            ValueError: если строку невозможно преобразовать в дату и время.
        """

        if value is None:
            return None
        if isinstance(value, datetime):
            return value
        if not isinstance(value, str):
            raise TypeError("TIMESTAMPTZ должен иметь тип datetime, str или None")

        text = value.strip()
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            try:
                return datetime.strptime(text, "%d.%m.%Y %H:%M:%S")
            except ValueError as error:
                raise ValueError("Некорректное значение TIMESTAMPTZ") from error

    @staticmethod
    def _normalize_alpha_2(alpha_2: str) -> str:
        """Нормализовать и проверить двухбуквенный код страны."""

        if not isinstance(alpha_2, str):
            raise TypeError("alpha_2 должен иметь тип str")
        country_code = alpha_2.strip().upper()
        if len(country_code) != 2 or not country_code.isalpha() or not country_code.isascii():
            raise ValueError("alpha_2 должен содержать две латинские буквы")
        return country_code


__all__ = ["DBTableHelpers"]
