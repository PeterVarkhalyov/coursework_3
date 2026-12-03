"""Операции с таблицами стран и географических координат."""

import pycountry
from psycopg2 import sql
from psycopg2.extensions import connection as Connection

from src.dbcommon import DBTableHelpers
from src.models import BoundingBox, CountryCoordinates, PyCountryData


class CountryTableOperations(DBTableHelpers):
    """Управлять странами, выбранными странами и их координатами."""

    def get_countries(self, connection: Connection, alpha_2: list[str] | None = None) -> list[PyCountryData]:
        """Получить все страны или отфильтровать их по двухбуквенному коду.

        Args:
            connection: открытое соединение psycopg2 с целевой базой данных.
            alpha_2: список двузначных кодов стран или пустое значение.

        Returns:
            Список всех стран либо стран с переданными кодами.
        """

        statement = sql.SQL("""SELECT country_name, alpha_2, alpha_3, country_code,
            official_name, common_name, country_flag
            FROM {}""").format(sql.Identifier(self.schema, "countries"))
        parameters: tuple[object, ...] = ()
        if alpha_2 is not None:
            country_codes = [self._normalize_alpha_2(country_code) for country_code in alpha_2]
            statement += sql.SQL(" WHERE alpha_2 = ANY(%s)")
            parameters = (country_codes,)
        statement += sql.SQL(" ORDER BY country_name")

        with connection.cursor() as cursor:
            cursor.execute(statement, parameters)
            rows = cursor.fetchall()

        return [
            PyCountryData(
                name=row[0],
                alpha_2=row[1],
                alpha_3=row[2],
                numeric=str(row[3]).zfill(3),
                official_name=row[4],
                common_name=row[5],
                flag=row[6],
            )
            for row in rows
        ]

    @classmethod
    def get_api_coordinates(
        cls,
        coordinates: CountryCoordinates,
        alpha_2: str,
    ) -> CountryCoordinates | None:
        """Вернуть координаты, если ``country_code`` совпадает с ``alpha_2``.

        Args:
            cls: класс операций, используемый для нормализации кода страны.
            coordinates: координаты и границы, полученные от географического API.
            alpha_2: ожидаемый двухбуквенный код страны ISO 3166-1.

        Returns:
            Переданный объект при совпадении кода страны; иначе ``None``.
        """

        country_code = cls._normalize_alpha_2(alpha_2)
        if coordinates.country_code is None:
            return None
        return coordinates if coordinates.country_code.strip().upper() == country_code else None

    def get_selected_countries(
        self,
        connection: Connection,
        *,
        active_only: bool = True,
    ) -> list[dict[str, object]]:
        """Получить записи из ``selected_countries``.

        Args:
            connection: открытое соединение psycopg2 с целевой базой данных.
            active_only: вернуть только записи с ``active = TRUE``.

        Returns:
            Страны вместе с названием, статусом и активными координатами.
        """

        statement = sql.SQL("""SELECT sc.id, sc.alpha_2, c.country_name,
                      sc.active, sc.status, sc.created_at,
                      cc.latitude, cc.longitude
               FROM {} AS sc
               JOIN {} AS c ON c.alpha_2 = sc.alpha_2
               LEFT JOIN {} AS cc
                 ON cc.alpha_2 = sc.alpha_2
                AND cc.active IS TRUE""").format(
            sql.Identifier(self.schema, "selected_countries"),
            sql.Identifier(self.schema, "countries"),
            sql.Identifier(self.schema, "country_coordinates"),
        )
        if active_only:
            statement += sql.SQL(" WHERE sc.active IS TRUE")
        statement += sql.SQL(" ORDER BY sc.id")
        with connection.cursor() as cursor:
            cursor.execute(statement)
            rows = cursor.fetchall()
        return [
            {
                "id": row[0],
                "alpha_2": row[1],
                "country_name": row[2],
                "active": row[3],
                "status": row[4],
                "created_at": self._optional_timestamz(row[5]),
                "latitude": self._optional_float(row[6]),
                "longitude": self._optional_float(row[7]),
            }
            for row in rows
        ]

    def count_selected_countries(self, connection: Connection) -> int:
        """Вернуть количество активных анализируемых стран."""

        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM public.selected_countries WHERE active = TRUE")
            row = cursor.fetchone()
        return int(row[0]) if row is not None else 0

    def add_selected_country(self, connection: Connection, alpha_2: str) -> None:
        """Добавить страну в таблицу ``selected_countries`` без фиксации транзакции."""

        country_code = self._normalize_alpha_2(alpha_2)
        statement = sql.SQL("INSERT INTO {} (alpha_2) VALUES (%s)").format(
            sql.Identifier(self.schema, "selected_countries")
        )
        with connection.cursor() as cursor:
            cursor.execute(statement, (country_code,))

    def clear_selected_countries(self, connection: Connection) -> None:
        """Деактивировать все записи таблицы ``selected_countries``."""

        statement = sql.SQL("UPDATE {} SET active = FALSE").format(sql.Identifier(self.schema, "selected_countries"))
        with connection.cursor() as cursor:
            cursor.execute(statement)

    def delete_selected_country(self, connection: Connection, alpha_2: str) -> None:
        """Деактивировать выбранную страну по коду ISO alpha-2."""

        country_code = self._normalize_alpha_2(alpha_2)
        statement = sql.SQL("UPDATE {} SET active = FALSE WHERE alpha_2 = %s AND active IS TRUE").format(
            sql.Identifier(self.schema, "selected_countries")
        )
        with connection.cursor() as cursor:
            cursor.execute(statement, (country_code,))

    def add_country_coordinates(
        self,
        connection: Connection,
        coordinates: CountryCoordinates,
    ) -> None:
        """Добавить координаты страны без фиксации транзакции."""

        if coordinates.country_code is None:
            raise ValueError("CountryCoordinates.country_code не может быть None")
        country_code = self._normalize_alpha_2(coordinates.country_code)
        box = coordinates.bounding_box
        statement = sql.SQL("""INSERT INTO {} (
                alpha_2, latitude, longitude, north, south, east, west
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)""").format(sql.Identifier(self.schema, "country_coordinates"))
        with connection.cursor() as cursor:
            cursor.execute(
                statement,
                (
                    country_code,
                    coordinates.latitude,
                    coordinates.longitude,
                    box.north,
                    box.south,
                    box.east,
                    box.west,
                ),
            )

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
        """Проверить и добавить координаты страны, переданные вручную."""

        coordinates = CountryCoordinates(
            name=alpha_2,
            country_code=alpha_2,
            latitude=latitude,
            longitude=longitude,
            bounding_box=BoundingBox(
                south=south,
                north=north,
                west=west,
                east=east,
            ),
        )
        self.add_country_coordinates(connection, coordinates)

    def get_country_coordinates(
        self,
        connection: Connection,
        alpha_2: list[str] | None = None,
        *,
        active_only: bool = False,
    ) -> list[CountryCoordinates]:
        """Получить координаты всех стран или стран с переданными кодами.

        Args:
            connection: открытое соединение psycopg2 с целевой базой данных.
            alpha_2: необязательный список кодов стран ISO 3166-1 alpha-2.
            active_only: вернуть только активные версии координат.

        Returns:
            Список моделей координат стран.
        """

        statement = sql.SQL("""SELECT c.country_name, sc.alpha_2, sc.latitude, sc.longitude,
                      sc.south, sc.north, sc.west, sc.east
               FROM {} AS sc
               JOIN {} AS c ON c.alpha_2 = sc.alpha_2""").format(
            sql.Identifier(self.schema, "country_coordinates"),
            sql.Identifier(self.schema, "countries"),
        )
        conditions: list[sql.SQL] = []
        parameters: list[object] = []
        if alpha_2 is not None:
            country_codes = [self._normalize_alpha_2(country_code) for country_code in alpha_2]
            conditions.append(sql.SQL("sc.alpha_2 = ANY(%s)"))
            parameters.append(country_codes)
        if active_only:
            conditions.append(sql.SQL("sc.active IS TRUE"))
        if conditions:
            statement += sql.SQL(" WHERE ") + sql.SQL(" AND ").join(conditions)
        statement += sql.SQL(" ORDER BY sc.alpha_2, sc.id")

        with connection.cursor() as cursor:
            cursor.execute(statement, parameters)
            rows = cursor.fetchall()
        return [
            CountryCoordinates(
                name=row[0],
                country_code=row[1],
                latitude=float(row[2]),
                longitude=float(row[3]),
                bounding_box=BoundingBox(
                    south=float(row[4]),
                    north=float(row[5]),
                    west=float(row[6]),
                    east=float(row[7]),
                ),
            )
            for row in rows
        ]

    @staticmethod
    def _country_name_to_alpha_2(country_name: str) -> str:
        """Преобразовать название страны OpenSky в код ISO 3166-1 alpha-2."""

        try:
            country = pycountry.countries.lookup(country_name)
        except LookupError as error:
            raise ValueError(f"Неизвестная страна происхождения: {country_name}") from error
        return PyCountryData.from_pycountry(country).alpha_2


__all__ = ["CountryTableOperations"]
