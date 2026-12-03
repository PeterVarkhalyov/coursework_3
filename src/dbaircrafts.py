"""Операции с таблицами воздушных судов."""

from collections.abc import Sequence

from psycopg2 import sql
from psycopg2.extensions import connection as Connection
from psycopg2.extras import Json

from src.dbcommon import DBTableHelpers
from src.models import AircraftState


class AircraftTableOperations(DBTableHelpers):
    """Управлять состояниями самолётов и их привязкой к выбранным странам."""

    def get_aircraft(self, connection: Connection) -> list[AircraftState]:
        """Получить состояния всех самолётов, отсортированные по ``icao24``."""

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

    def clear_aircrafts(self, connection: Connection) -> None:
        """Очистить ``aircrafts`` и зависимую таблицу ``selected_aircrafts``."""

        statement = sql.SQL("TRUNCATE TABLE {} CASCADE").format(sql.Identifier(self.schema, "aircrafts"))
        with connection.cursor() as cursor:
            cursor.execute(statement)

    def add_aircraft(
        self,
        connection: Connection,
        aircrafts: AircraftState | Sequence[AircraftState],
    ) -> None:
        """Добавить или обновить полные состояния самолётов.

        Записи без ``icao24``, ``last_contact``, ``longitude`` или ``latitude``
        пропускаются. Метод не фиксирует транзакцию.
        """

        items = [aircrafts] if isinstance(aircrafts, AircraftState) else list(aircrafts)
        items = [
            aircraft
            for aircraft in items
            if aircraft.icao24
            and aircraft.last_contact is not None
            and aircraft.longitude is not None
            and aircraft.latitude is not None
        ]
        if not items:
            return
        rows = [self._aircraft_to_row(aircraft) for aircraft in items]
        statement = sql.SQL("""INSERT INTO {} (
                icao24, callsign, origin_country, time_position, last_contact,
                longitude, latitude, baro_altitude, on_ground, velocity,
                true_track, vertical_rate, sensors, geo_altitude, squawk,
                spi, position_source
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (icao24) DO UPDATE SET
                callsign = EXCLUDED.callsign,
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

    def clear_selected_aircrafts(self, connection: Connection) -> None:
        """Очистить ``selected_aircrafts`` и обнулить последовательность ``id``."""

        statement = sql.SQL("TRUNCATE TABLE {} RESTART IDENTITY").format(
            sql.Identifier(self.schema, "selected_aircrafts")
        )
        with connection.cursor() as cursor:
            cursor.execute(statement)

    def add_selected_aircraft(self, connection: Connection) -> int:
        """Заново определить самолёты внутри активных выбранных стран.

        Returns:
            Количество записей, добавленных в ``selected_aircrafts``.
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
        """Подготовить состояние самолёта для параметров SQL ``INSERT``.

        Raises:
            ValueError: если отсутствует обязательное поле записи в базе.
        """

        if aircraft.last_contact is None:
            raise ValueError("last_contact обязателен для записи aircrafts")
        if aircraft.longitude is None:
            raise ValueError("longitude обязателен для записи aircrafts")
        if aircraft.latitude is None:
            raise ValueError("latitude обязателен для записи aircrafts")
        return (
            aircraft.icao24,
            aircraft.callsign,
            aircraft.origin_country,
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
            longitude=DBTableHelpers._optional_float(row[5]),
            latitude=DBTableHelpers._optional_float(row[6]),
            baro_altitude=DBTableHelpers._optional_float(row[7]),
            on_ground=bool(row[8]),
            velocity=DBTableHelpers._optional_float(row[9]),
            true_track=DBTableHelpers._optional_float(row[10]),
            vertical_rate=DBTableHelpers._optional_float(row[11]),
            sensors=sensors,
            geo_altitude=DBTableHelpers._optional_float(row[13]),
            squawk=row[14] if isinstance(row[14], str) else None,
            spi=bool(row[15]),
            position_source=row[16] if isinstance(row[16], int) else None,
        )


__all__ = ["AircraftTableOperations"]
