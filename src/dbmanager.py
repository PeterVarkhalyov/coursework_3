"""Аналитические запросы по выбранным странам и воздушным судам."""

from psycopg2 import sql
from psycopg2.extensions import connection as Connection

from src.dbtables import DBTables


class DBManager(DBTables):
    """Выполнять аналитические запросы по выбранным воздушным судам."""

    def get_countries_and_aeroplanes_count(self, connection: Connection) -> list[dict[str, object]]:
        """Получить активные страны и количество выбранных самолётов в каждой.

        Учитываются страны из ``selected_countries`` с ``active = TRUE`` и
        ``status = 'DONE'``. Страны без самолётов также входят в результат.
        """

        statement = sql.SQL("""SELECT sc.alpha_2, c.country_name, COUNT(sa.icao24)
               FROM {} AS sc
               JOIN {} AS c ON c.alpha_2 = sc.alpha_2
               LEFT JOIN {} AS sa ON sa.alpha_2 = sc.alpha_2
               WHERE sc.active IS TRUE
                 AND sc.status = %s
               GROUP BY sc.alpha_2, c.country_name
               ORDER BY c.country_name""").format(
            sql.Identifier(self.schema, "selected_countries"),
            sql.Identifier(self.schema, "countries"),
            sql.Identifier(self.schema, "selected_aircrafts"),
        )
        with connection.cursor() as cursor:
            cursor.execute(statement, ("DONE",))
            rows = cursor.fetchall()
        return [
            {
                "alpha_2": row[0],
                "country_name": row[1],
                "aeroplanes_count": int(row[2]),
            }
            for row in rows
        ]

    def get_all_aeroplanes(self, connection: Connection) -> list[dict[str, object]]:
        """Получить все самолёты активных выбранных стран со статусом ``DONE``."""

        statement = self._selected_aeroplanes_statement()
        with connection.cursor() as cursor:
            cursor.execute(statement, ("DONE",))
            rows = cursor.fetchall()
        return self._aeroplanes_from_rows(rows)

    def get_avg_speed(self, connection: Connection) -> list[dict[str, object]]:
        """Получить среднюю скорость самолётов отдельно для каждой выбранной страны.

        Самолёты с ``velocity = NULL`` не участвуют в среднем. Для страны без
        известных скоростей возвращается ``avg_speed = None``.
        """

        statement = sql.SQL("""SELECT sc.alpha_2, c.country_name, AVG(a.velocity)
               FROM {} AS sc
               JOIN {} AS c ON c.alpha_2 = sc.alpha_2
               LEFT JOIN {} AS sa ON sa.alpha_2 = sc.alpha_2
               LEFT JOIN {} AS a
                 ON a.icao24 = sa.icao24
                AND a.on_ground IS FALSE
               WHERE sc.active IS TRUE
                 AND sc.status = %s
               GROUP BY sc.alpha_2, c.country_name
               ORDER BY c.country_name""").format(
            sql.Identifier(self.schema, "selected_countries"),
            sql.Identifier(self.schema, "countries"),
            sql.Identifier(self.schema, "selected_aircrafts"),
            sql.Identifier(self.schema, "aircrafts"),
        )
        with connection.cursor() as cursor:
            cursor.execute(statement, ("DONE",))
            rows = cursor.fetchall()
        return [
            {
                "alpha_2": row[0],
                "country_name": row[1],
                "avg_speed": self._optional_float(row[2]),
            }
            for row in rows
        ]

    def get_aeroplanes_with_higher_speed(self, connection: Connection) -> list[dict[str, object]]:
        """Получить самолёты, скорость которых выше средней по своей стране."""

        statement = self._selected_aeroplanes_statement(
            sql.SQL(""" AND a.on_ground IS FALSE
                     AND a.velocity IS NOT NULL
                     AND a.velocity > (
                        SELECT AVG(avg_aircraft.velocity)
                        FROM {} AS avg_selected
                        JOIN {} AS avg_aircraft
                          ON avg_aircraft.icao24 = avg_selected.icao24
                        WHERE avg_selected.alpha_2 = sc.alpha_2
                        AND avg_aircraft.on_ground IS FALSE
                    )""").format(
                sql.Identifier(self.schema, "selected_aircrafts"),
                sql.Identifier(self.schema, "aircrafts"),
            )
        )
        with connection.cursor() as cursor:
            cursor.execute(statement, ("DONE",))
            rows = cursor.fetchall()
        return self._aeroplanes_from_rows(rows)

    def get_aeroplanes_with_keyword(
        self,
        connection: Connection,
        keyword: str,
    ) -> list[dict[str, object]]:
        """Получить самолёты, позывной которых содержит буквы и цифры поиска.

        Args:
            connection: открытое соединение psycopg2 с целевой базой данных.
            keyword: непустая последовательность букв и цифр для
                регистронезависимого поиска в ``callsign``. Крайние пробелы
                перед проверкой удаляются.

        Raises:
            TypeError: если ``keyword`` не является строкой.
            ValueError: если ``keyword`` пуст или содержит не буквы и цифры.
        """

        if not isinstance(keyword, str):
            raise TypeError("keyword должен иметь тип str")
        keyword = keyword.strip()
        if not keyword:
            raise ValueError("keyword не может быть пустым")
        if not keyword.isalnum():
            raise ValueError("keyword должен содержать только буквы и цифры")

        statement = self._selected_aeroplanes_statement(sql.SQL(" AND a.callsign ILIKE %s"))
        with connection.cursor() as cursor:
            cursor.execute(statement, ("DONE", f"%{keyword}%"))
            rows = cursor.fetchall()
        return self._aeroplanes_from_rows(rows)

    def _selected_aeroplanes_statement(self, condition: sql.Composable | None = None) -> sql.Composed:
        """Сформировать общий запрос самолётов активных выбранных стран."""

        statement = sql.SQL("""SELECT sc.alpha_2, c.country_name,
                      a.icao24, a.callsign, a.origin_country,
                      a.time_position, a.last_contact, a.longitude, a.latitude,
                      a.baro_altitude, a.on_ground, a.velocity, a.true_track,
                      a.vertical_rate, a.sensors, a.geo_altitude, a.squawk,
                      a.spi, a.position_source
               FROM {} AS sc
               JOIN {} AS c ON c.alpha_2 = sc.alpha_2
               JOIN {} AS sa ON sa.alpha_2 = sc.alpha_2
               JOIN {} AS a ON a.icao24 = sa.icao24
               WHERE sc.active IS TRUE
                 AND sc.status = %s""").format(
            sql.Identifier(self.schema, "selected_countries"),
            sql.Identifier(self.schema, "countries"),
            sql.Identifier(self.schema, "selected_aircrafts"),
            sql.Identifier(self.schema, "aircrafts"),
        )
        if condition is not None:
            statement += condition
        statement += sql.SQL(" ORDER BY c.country_name, a.icao24")
        return statement

    def _aeroplanes_from_rows(self, rows: list[tuple[object, ...]]) -> list[dict[str, object]]:
        """Преобразовать строки аналитического запроса в объекты результата."""

        return [
            {
                "alpha_2": row[0],
                "country_name": row[1],
                "aircraft": self._aircraft_from_row(row[2:]),
            }
            for row in rows
        ]


__all__ = ["DBManager"]
