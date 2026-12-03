"""Операции чтения и записи прикладных данных."""

from collections.abc import Sequence
from datetime import datetime

import pycountry
from psycopg2 import sql
from psycopg2.extensions import connection as Connection
from psycopg2.extras import Json

from src.database import DBProcessing
from src.models import AircraftState, BoundingBox, CountryCoordinates, PyCountryData


class DBTables(DBProcessing):
    """Управлять странами, координатами и состояниями воздушных судов."""

    def get_countries(self, connection: Connection, alpha_2: list[str] | None = None) -> list[PyCountryData]:
        """Получить все страны или отфильтровать их по двухбуквенному коду.

        Args:
            connection: открытое соединение psycopg2 с целевой базой данных.
            alpha_2: список двузначных кодов стран или пустое значение

        Returns:
            возвращает список всех стран (если не задан alpha_2) или список выбранных стран
                в формате PyCountryData из таблицы countries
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
            cls: класс ``DBManager``, используемый для нормализации кода страны.
            coordinates: объект ``CountryCoordinates`` с координатами, границами
                и кодом страны, полученными от географического API.
            alpha_2: ожидаемый двухбуквенный код страны ISO 3166-1.

        Returns:
            Переданный объект ``CountryCoordinates``, если его ``country_code``
            совпадает с ``alpha_2``; иначе ``None``.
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
            active_only: если ``True``, вернуть только записи, у которых
                ``active = TRUE``; если ``False``, вернуть все записи.

        Returns:
            Список словарей с полями ``id``, ``alpha_2``, ``country_name``,
            ``active`` и ``created_at``. Если записи не найдены, возвращается
            пустой список.
        """

        statement = sql.SQL("""SELECT sc.id, sc.alpha_2, c.country_name, sc.active, sc.created_at
               FROM {} AS sc
               JOIN {} AS c ON c.alpha_2 = sc.alpha_2""").format(
            sql.Identifier(self.schema, "selected_countries"),
            sql.Identifier(self.schema, "countries"),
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
                "created_at": self._optional_timestamz(row[4]),
            }
            for row in rows
        ]

    def count_selected_countries(self, connection: Connection) -> int:
        """Вернуть количество активных анализируемых стран."""

        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM public.selected_countries WHERE active = TRUE")
            row = cursor.fetchone()
        return int(row[0]) if row is not None else 0

    def add_selected_country(
        self,
        connection: Connection,
        alpha_2: str,
    ) -> None:
        """Добавить запись в таблицу ``selected_countries``.

        Args:
            connection: открытое соединение psycopg2 с целевой базой данных.
            alpha_2: двухбуквенный код страны ISO 3166-1, добавляемой в список
                анализируемых стран.

        Note:
            Метод не фиксирует транзакцию. После успешного вызова необходимо
            вызвать ``connection.commit()`` либо управлять транзакцией снаружи.
        """

        country_code = self._normalize_alpha_2(alpha_2)
        statement = sql.SQL("INSERT INTO {} (alpha_2) VALUES (%s)").format(
            sql.Identifier(self.schema, "selected_countries")
        )
        with connection.cursor() as cursor:
            cursor.execute(statement, (country_code,))

    def clear_selected_countries(self, connection: Connection) -> None:
        """Деактивировать все записи таблицы ``selected_countries``.

        Args:
            connection: открытое соединение psycopg2 с целевой базой данных.

        Note:
            Метод не фиксирует транзакцию. После успешного вызова необходимо
            вызвать ``connection.commit()`` либо управлять транзакцией снаружи.
        """

        statement = sql.SQL("UPDATE {} SET active = FALSE").format(sql.Identifier(self.schema, "selected_countries"))
        with connection.cursor() as cursor:
            cursor.execute(statement)

    def delete_selected_country(self, connection: Connection, alpha_2: str) -> None:
        """Деактивировать запись страны в таблице ``selected_countries``.

        Args:
            connection: открытое соединение psycopg2 с целевой базой данных.
            alpha_2: двухбуквенный код страны ISO 3166-1. Для активной записи
                с этим кодом значение ``active`` изменяется на ``FALSE``.

        Note:
            Метод не фиксирует транзакцию. После успешного вызова необходимо
            вызвать ``connection.commit()`` либо управлять транзакцией снаружи.
        """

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
        """Добавить координаты страны в таблицу ``country_coordinates``.

        Args:
            connection: открытое соединение psycopg2 с целевой базой данных.
            coordinates: объект ``CountryCoordinates`` с кодом страны,
                центральной точкой и прямоугольными географическими границами.

        Raises:
            ValueError: если в ``coordinates`` отсутствует ``country_code`` или
                код не соответствует формату ISO 3166-1 alpha-2.

        Note:
            Метод не фиксирует транзакцию. После успешного вызова необходимо
            вызвать ``connection.commit()`` либо управлять транзакцией снаружи.
        """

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

    def get_country_coordinates(
        self,
        connection: Connection,
        alpha_2: list[str] | None = None,
        *,
        active_only: bool = False,
    ) -> list[CountryCoordinates]:
        """Получить координаты стран из ``country_coordinates``.

        Args:
            connection: открытое соединение psycopg2 с целевой базой данных.
            alpha_2: необязательный список двухбуквенных кодов стран ISO 3166-1.
                Если список не задан, координаты возвращаются для всех стран.
            active_only: если ``True``, вернуть только записи, у которых
                ``active = TRUE``; если ``False``, вернуть все версии координат.

        Returns:
            Список объектов ``CountryCoordinates``. Если подходящие записи не
            найдены, возвращается пустой список.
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

    def get_aircraft(
        self,
        connection: Connection,
    ) -> list[AircraftState]:
        """Получить состояния всех самолётов из таблицы ``aircrafts``.

        Args:
            connection: открытое соединение psycopg2 с целевой базой данных.

        Returns:
            Список объектов ``AircraftState``, отсортированный по ``icao24``.
            Если таблица не содержит записей, возвращается пустой список.
        """

        statement = sql.SQL("""SELECT icao24, callsign, origin_country, time_position, last_contact,
                      longitude, latitude, baro_altitude, on_ground, velocity,
                      true_track, vertical_rate, sensors, geo_altitude, squawk,
                      spi, position_source
               FROM {}""").format(sql.Identifier(self.schema, "aircrafts"))
        statement += sql.SQL(" ORDER BY icao24")

        with connection.cursor() as cursor:
            cursor.execute(statement)
            rows = cursor.fetchall()
        return [self._aircraft_from_row(row) for row in rows]

    def add_aircraft(
        self,
        connection: Connection,
        aircrafts: AircraftState | Sequence[AircraftState],
    ) -> None:
        """Добавить или обновить состояния самолётов в таблицу ``aircrafts``.

        Args:
            connection: открытое соединение psycopg2 с целевой базой данных.
            aircrafts: один объект ``AircraftState`` или последовательность
                объектов для пакетной записи через ``executemany``.

        Raises:
            ValueError: если у самолёта отсутствует обязательное для таблицы
                значение или не удалось определить код страны происхождения.

        Note:
            При совпадении ``icao24`` существующая запись обновляется. Метод не
            фиксирует транзакцию: необходимо вызвать ``connection.commit()``
            либо управлять транзакцией снаружи.
        """

        items = [aircrafts] if isinstance(aircrafts, AircraftState) else list(aircrafts)
        rows = [self._aircraft_to_row(aircraft) for aircraft in items]
        statement = sql.SQL("""INSERT INTO {} (
                icao24, callsign, country, origin_country, time_position,
                last_contact, longitude, latitude, baro_altitude, on_ground,
                velocity, true_track, vertical_rate, sensors, geo_altitude,
                squawk, spi, position_source
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (icao24) DO UPDATE SET
                callsign = EXCLUDED.callsign,
                country = EXCLUDED.country,
                origin_country = EXCLUDED.origin_country,
                time_position = EXCLUDED.time_position,
                last_contact = EXCLUDED.last_contact,
                longitude = EXCLUDED.longitude,
                latitude = EXCLUDED.latitude,
                baro_altitude = EXCLUDED.baro_altitude,
                on_ground = EXCLUDED.on_ground,
                velocity = EXCLUDED.velocity,
                true_track = EXCLUDED.true_track,
                vertical_rate = EXCLUDED.vertical_rate,
                sensors = EXCLUDED.sensors,
                geo_altitude = EXCLUDED.geo_altitude,
                squawk = EXCLUDED.squawk,
                spi = EXCLUDED.spi,
                position_source = EXCLUDED.position_source""").format(sql.Identifier(self.schema, "aircrafts"))
        with connection.cursor() as cursor:
            cursor.executemany(statement, rows)

    def add_selected_aircraft(self, connection: Connection) -> int:
        """Обновить список самолётов в анализируемых странах.

        Таблица ``selected_aircrafts`` очищается, после чего в неё добавляются
        самолёты, находящиеся внутри границ активных координат стран, у которых
        запись в ``selected_countries`` активна и имеет статус ``DONE``.

        Args:
            connection: открытое соединение psycopg2 с целевой базой данных.

        Returns:
            Количество записей, добавленных в ``selected_aircrafts``.

        Note:
            Метод не фиксирует транзакцию. Для сохранения результата необходимо
            вызвать ``connection.commit()`` либо управлять транзакцией снаружи.
            При ошибке следует вызвать ``connection.rollback()`` — тогда
            очистка таблицы также будет отменена.
        """

        selected_aircrafts = sql.Identifier(self.schema, "selected_aircrafts")
        truncate_statement = sql.SQL("TRUNCATE TABLE {}").format(selected_aircrafts)
        insert_statement = sql.SQL("""INSERT INTO {} (icao24, alpha_2)
               SELECT DISTINCT a.icao24, sc.alpha_2
               FROM {} AS sc
               JOIN {} AS cc
                 ON cc.alpha_2 = sc.alpha_2
                AND cc.active IS TRUE
               JOIN {} AS a
                 ON a.latitude BETWEEN LEAST(cc.south, cc.north)
                                   AND GREATEST(cc.south, cc.north)
                AND (
                    (cc.west <= cc.east
                     AND a.longitude BETWEEN cc.west AND cc.east)
                    OR
                    (cc.west > cc.east
                     AND (a.longitude >= cc.west OR a.longitude <= cc.east))
                )
               WHERE sc.active IS TRUE
                 AND sc.status = %s
               ON CONFLICT (icao24, alpha_2) DO NOTHING""").format(
            selected_aircrafts,
            sql.Identifier(self.schema, "selected_countries"),
            sql.Identifier(self.schema, "country_coordinates"),
            sql.Identifier(self.schema, "aircrafts"),
        )

        with connection.cursor() as cursor:
            cursor.execute(truncate_statement)
            cursor.execute(insert_statement, ("DONE",))
            return cursor.rowcount

    @classmethod
    def _aircraft_to_row(cls, aircraft: AircraftState) -> tuple[object, ...]:
        """Подготовить состояние самолёта для записи в базу данных.

        Args:
            cls: класс ``DBManager``, используемый для преобразования названия
                страны происхождения в код ISO 3166-1 alpha-2.
            aircraft: объект ``AircraftState``, значения которого преобразуются
                в последовательность параметров SQL-запроса.

        Returns:
            Кортеж значений полей самолёта в порядке, ожидаемом оператором
            ``INSERT`` метода ``add_aircraft``.

        Raises:
            ValueError: если отсутствуют обязательные значения ``last_contact``,
                ``longitude`` или ``latitude``, либо страна происхождения
                отсутствует в справочнике ``pycountry``.
        """

        if aircraft.last_contact is None:
            raise ValueError("last_contact обязателен для записи aircrafts")
        if aircraft.longitude is None:
            raise ValueError("longitude обязателен для записи aircrafts")
        if aircraft.latitude is None:
            raise ValueError("latitude обязателен для записи aircrafts")
        origin_country = cls._country_name_to_alpha_2(aircraft.origin_country)
        return (
            aircraft.icao24,
            aircraft.callsign,
            origin_country,
            aircraft.time_position,
            aircraft.last_contact,
            aircraft.longitude,
            aircraft.latitude,
            aircraft.baro_altitude,
            aircraft.on_ground,
            aircraft.velocity,
            aircraft.true_track,
            aircraft.vertical_rate,
            Json(list(aircraft.sensors)) if aircraft.sensors is not None else None,
            aircraft.geo_altitude,
            aircraft.squawk,
            aircraft.spi,
            aircraft.position_source,
        )

    @staticmethod
    def _aircraft_from_row(row: Sequence[object]) -> AircraftState:
        """Преобразовать строку ``aircrafts`` в модель ``AircraftState``."""

        sensors = row[12] if isinstance(row[12], list) else None
        return AircraftState(
            icao24=str(row[0]),
            callsign=row[1] if isinstance(row[1], str) else None,
            origin_country=str(row[2]),
            time_position=row[3] if isinstance(row[3], int) else None,
            last_contact=row[4] if isinstance(row[4], int) else None,
            longitude=DBTables._optional_float(row[5]),
            latitude=DBTables._optional_float(row[6]),
            baro_altitude=DBTables._optional_float(row[7]),
            on_ground=bool(row[8]),
            velocity=DBTables._optional_float(row[9]),
            true_track=DBTables._optional_float(row[10]),
            vertical_rate=DBTables._optional_float(row[11]),
            sensors=sensors,
            geo_altitude=DBTables._optional_float(row[13]),
            squawk=row[14] if isinstance(row[14], str) else None,
            spi=bool(row[15]),
            position_source=row[16] if isinstance(row[16], int) else None,
        )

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

    @staticmethod
    def _country_name_to_alpha_2(country_name: str) -> str:
        """Преобразовать название страны OpenSky в код ISO 3166-1 alpha-2."""

        try:
            country = pycountry.countries.lookup(country_name)
        except LookupError as error:
            raise ValueError(f"Неизвестная страна происхождения: {country_name}") from error
        return PyCountryData.from_pycountry(country).alpha_2


__all__ = ["DBTables"]
