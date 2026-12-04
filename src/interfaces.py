"""Структурные контракты между слоями приложения."""

from collections.abc import Sequence
from typing import Protocol

from psycopg2.extensions import connection as Connection

from src.models import AircraftState, CountryCoordinates, PyCountryData


class CountryProvider(Protocol):
    """Контракт поставщика координат и границ страны."""

    def get_data(self, alpha_2: str) -> CountryCoordinates:
        """Получить координаты и границы страны по коду ISO alpha-2."""


class AircraftProvider(Protocol):
    """Контракт поставщика состояний воздушных судов."""

    def get_data(self) -> tuple[int, list[AircraftState]]:
        """Получить время сервера и все наблюдаемые воздушные суда."""


class CountryStorage(Protocol):
    """Контракт хранения справочника и списка выбранных стран."""

    def get_countries(self, connection: Connection, alpha_2: list[str] | None = None) -> list[PyCountryData]:
        """Получить все страны или страны с переданными кодами."""

    def get_selected_countries(
        self,
        connection: Connection,
        *,
        active_only: bool = True,
    ) -> list[dict[str, object]]:
        """Получить выбранные страны."""

    def count_selected_countries(self, connection: Connection) -> int:
        """Вернуть количество активных выбранных стран."""

    def add_selected_country(self, connection: Connection, alpha_2: str) -> None:
        """Добавить страну в список анализируемых."""

    def clear_selected_countries(self, connection: Connection) -> None:
        """Деактивировать все выбранные страны."""

    def delete_selected_country(self, connection: Connection, alpha_2: str) -> None:
        """Деактивировать выбранную страну."""


class CoordinatesStorage(Protocol):
    """Контракт хранения и проверки координат стран."""

    def get_api_coordinates(
        self,
        coordinates: CountryCoordinates,
        alpha_2: str,
    ) -> CountryCoordinates | None:
        """Проверить соответствие координат ожидаемому коду страны."""

    def add_country_coordinates(self, connection: Connection, coordinates: CountryCoordinates) -> None:
        """Добавить координаты страны."""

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
        """Добавить координаты страны, переданные вручную."""

    def get_country_coordinates(
        self,
        connection: Connection,
        alpha_2: list[str] | None = None,
        *,
        active_only: bool = False,
    ) -> list[CountryCoordinates]:
        """Получить координаты всех или выбранных стран."""


class AircraftSelectionStorage(Protocol):
    """Контракт обновления самолётов выбранных стран."""

    def clear_selected_aircrafts(self, connection: Connection) -> None:
        """Очистить список самолётов выбранных стран."""

    def add_selected_aircraft(self, connection: Connection) -> int:
        """Заново определить самолёты выбранных стран."""


class AircraftStorage(AircraftSelectionStorage, Protocol):
    """Контракт хранения актуальных состояний воздушных судов."""

    def get_aircraft(self, connection: Connection) -> list[AircraftState]:
        """Получить состояния всех самолётов."""

    def clear_aircrafts(self, connection: Connection) -> None:
        """Очистить таблицу самолётов."""

    def add_aircraft(
        self,
        connection: Connection,
        aircrafts: AircraftState | Sequence[AircraftState],
    ) -> None:
        """Добавить или обновить состояния самолётов."""


class AircraftAnalytics(Protocol):
    """Контракт аналитических запросов по выбранным самолётам."""

    def get_countries_and_aeroplanes_count(self, connection: Connection) -> list[dict[str, object]]:
        """Получить выбранные страны и количество самолётов в каждой."""

    def get_all_aeroplanes(self, connection: Connection) -> list[dict[str, object]]:
        """Получить все самолёты выбранных стран."""

    def get_avg_speed(self, connection: Connection) -> list[dict[str, object]]:
        """Получить среднюю скорость самолётов по странам."""

    def get_aeroplanes_with_higher_speed(self, connection: Connection) -> list[dict[str, object]]:
        """Получить самолёты со скоростью выше средней по стране."""

    def get_aeroplanes_with_keyword(
        self,
        connection: Connection,
        keyword: str,
    ) -> list[dict[str, object]]:
        """Получить самолёты, позывной которых содержит заданные буквы и цифры."""


class CountryWorkflowStorage(CountryStorage, CoordinatesStorage, AircraftSelectionStorage, Protocol):
    """Минимальный контракт сценариев управления выбранными странами."""


class AircraftWorkflowStorage(AircraftStorage, AircraftAnalytics, Protocol):
    """Минимальный контракт сценариев загрузки и анализа самолётов."""


class ApplicationStorage(CountryStorage, CoordinatesStorage, AircraftStorage, AircraftAnalytics, Protocol):
    """Полный контракт хранилища, используемый главным меню приложения."""


__all__ = [
    "AircraftAnalytics",
    "AircraftProvider",
    "AircraftSelectionStorage",
    "AircraftStorage",
    "AircraftWorkflowStorage",
    "ApplicationStorage",
    "CoordinatesStorage",
    "CountryProvider",
    "CountryStorage",
    "CountryWorkflowStorage",
]
