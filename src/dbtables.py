"""Совместимый фасад специализированных репозиториев PostgreSQL."""

from collections.abc import Sequence
from datetime import datetime

from psycopg2.extensions import connection as Connection

from src.database import DBProcessing
from src.dbaircrafts import AircraftTableOperations
from src.dbcommon import DBTableHelpers
from src.dbcountries import CountryTableOperations
from src.models import AircraftState, CountryCoordinates, PyCountryData


class DBTables(DBProcessing):
    """Объединять репозитории стран и самолётов через композицию.

    Класс сохраняет прежний публичный интерфейс, но не наследует классы
    прикладных SQL-операций. Каждый вызов делегируется специализированному
    репозиторию, связанному с текущей схемой PostgreSQL.
    """

    @property
    def _countries(self) -> CountryTableOperations:
        """Вернуть репозиторий стран и координат текущей схемы."""

        return CountryTableOperations(self.schema)

    @property
    def _aircraft(self) -> AircraftTableOperations:
        """Вернуть репозиторий воздушных судов текущей схемы."""

        return AircraftTableOperations(self.schema)

    def get_countries(self, connection: Connection, alpha_2: list[str] | None = None) -> list[PyCountryData]:
        """Получить все страны или страны с переданными кодами alpha-2."""

        return self._countries.get_countries(connection, alpha_2)

    @classmethod
    def get_api_coordinates(
        cls,
        coordinates: CountryCoordinates,
        alpha_2: str,
    ) -> CountryCoordinates | None:
        """Проверить соответствие координат ожидаемому коду страны."""

        return CountryTableOperations.get_api_coordinates(coordinates, alpha_2)

    def get_selected_countries(
        self,
        connection: Connection,
        *,
        active_only: bool = True,
    ) -> list[dict[str, object]]:
        """Получить выбранные страны и их активные координаты."""

        return self._countries.get_selected_countries(connection, active_only=active_only)

    def count_selected_countries(self, connection: Connection) -> int:
        """Вернуть количество активных выбранных стран."""

        return self._countries.count_selected_countries(connection)

    def add_selected_country(self, connection: Connection, alpha_2: str) -> None:
        """Добавить страну в список анализируемых."""

        self._countries.add_selected_country(connection, alpha_2)

    def clear_selected_countries(self, connection: Connection) -> None:
        """Деактивировать все выбранные страны."""

        self._countries.clear_selected_countries(connection)

    def delete_selected_country(self, connection: Connection, alpha_2: str) -> None:
        """Деактивировать выбранную страну по коду alpha-2."""

        self._countries.delete_selected_country(connection, alpha_2)

    def add_country_coordinates(self, connection: Connection, coordinates: CountryCoordinates) -> None:
        """Добавить координаты страны."""

        self._countries.add_country_coordinates(connection, coordinates)

    def add_country_coordinates_manually(
        self,
        connection: Connection,
        alpha_2: str,
        latitude: float,
        longitude: float,
        south: float,
        north: float,
        west: float,
        east: float,
    ) -> None:
        """Проверить и добавить координаты, переданные вручную."""

        self._countries.add_country_coordinates_manually(
            connection,
            alpha_2,
            latitude,
            longitude,
            south,
            north,
            west,
            east,
        )

    def get_country_coordinates(
        self,
        connection: Connection,
        alpha_2: list[str] | None = None,
        *,
        active_only: bool = False,
    ) -> list[CountryCoordinates]:
        """Получить координаты всех стран или стран с переданными кодами."""

        return self._countries.get_country_coordinates(connection, alpha_2, active_only=active_only)

    def get_aircraft(self, connection: Connection) -> list[AircraftState]:
        """Получить состояния всех самолётов."""

        return self._aircraft.get_aircraft(connection)

    def clear_aircrafts(self, connection: Connection) -> None:
        """Очистить таблицу самолётов и зависимые записи."""

        self._aircraft.clear_aircrafts(connection)

    def add_aircraft(
        self,
        connection: Connection,
        aircrafts: AircraftState | Sequence[AircraftState],
    ) -> None:
        """Добавить или обновить состояния самолётов."""

        self._aircraft.add_aircraft(connection, aircrafts)

    def clear_selected_aircrafts(self, connection: Connection) -> None:
        """Очистить список самолётов выбранных стран."""

        self._aircraft.clear_selected_aircrafts(connection)

    def add_selected_aircraft(self, connection: Connection) -> int:
        """Заново определить самолёты внутри выбранных стран."""

        return self._aircraft.add_selected_aircraft(connection)

    @classmethod
    def _aircraft_to_row(cls, aircraft: AircraftState) -> tuple[object, ...]:
        """Преобразовать состояние самолёта в параметры SQL ``INSERT``."""

        return AircraftTableOperations._aircraft_to_row(aircraft)

    @staticmethod
    def _aircraft_from_row(row: Sequence[object]) -> AircraftState:
        """Преобразовать строку базы в состояние самолёта."""

        return AircraftTableOperations._aircraft_from_row(row)

    @staticmethod
    def _optional_float(value: object) -> float | None:
        """Преобразовать необязательное числовое значение в ``float``."""

        return DBTableHelpers._optional_float(value)

    @staticmethod
    def _optional_timestamz(value: object) -> datetime | None:
        """Преобразовать значение PostgreSQL ``TIMESTAMPTZ`` в ``datetime``."""

        return DBTableHelpers._optional_timestamz(value)

    @staticmethod
    def _normalize_alpha_2(alpha_2: str) -> str:
        """Нормализовать и проверить код страны alpha-2."""

        return DBTableHelpers._normalize_alpha_2(alpha_2)

    @staticmethod
    def _country_name_to_alpha_2(country_name: str) -> str:
        """Преобразовать название страны в код ISO alpha-2."""

        return CountryTableOperations._country_name_to_alpha_2(country_name)


__all__ = ["DBTables"]
