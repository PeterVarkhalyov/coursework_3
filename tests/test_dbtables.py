"""Тесты операций чтения и записи прикладных таблиц."""

from dataclasses import replace
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from psycopg2 import sql
from psycopg2.extensions import adapt

from src.dbtables import DBTables
from src.models import AircraftState, BoundingBox, CountryCoordinates


@pytest.fixture
def tables() -> DBTables:
    """Создать DBTables без чтения файлов конфигурации."""

    instance = DBTables.__new__(DBTables)
    instance.schema = "test_schema"
    return instance


def mock_connection(
    *,
    fetchone: object = None,
    fetchall: list[tuple[object, ...]] | None = None,
) -> tuple[MagicMock, MagicMock]:
    """Создать соединение и курсор с подготовленными результатами."""

    connection = MagicMock()
    cursor = MagicMock()
    cursor.fetchone.return_value = fetchone
    cursor.fetchall.return_value = fetchall or []
    connection.cursor.return_value.__enter__.return_value = cursor
    return connection, cursor


def rendered(statement: sql.Composable) -> str:
    """Преобразовать SQL-композицию в строку без подключения к PostgreSQL."""

    if isinstance(statement, sql.SQL):
        return statement.string
    if isinstance(statement, sql.Identifier):
        return ".".join(f'"{part.replace(chr(34), chr(34) * 2)}"' for part in statement.strings)
    if isinstance(statement, sql.Literal):
        quoted: bytes = adapt(statement.wrapped).getquoted()
        return quoted.decode("utf-8")
    if isinstance(statement, sql.Composed):
        return "".join(rendered(part) for part in statement.seq)
    raise TypeError(type(statement).__name__)


def coordinates(country_code: str | None = "FR") -> CountryCoordinates:
    """Вернуть тестовые координаты страны."""

    return CountryCoordinates(
        name="France",
        country_code=country_code,
        latitude=46.0,
        longitude=2.0,
        bounding_box=BoundingBox(south=41.0, north=51.0, west=-5.0, east=10.0),
    )


def aircraft_state(**changes: object) -> AircraftState:
    """Вернуть валидное состояние самолёта с указанными заменами."""

    values: dict[str, object] = {
        "icao24": "abc123",
        "callsign": "TEST",
        "origin_country": "France",
        "time_position": 100,
        "last_contact": 101,
        "longitude": 2.0,
        "latitude": 46.0,
        "baro_altitude": 1000.0,
        "on_ground": False,
        "velocity": 200.0,
        "true_track": 90.0,
        "vertical_rate": 1.0,
        "sensors": [1, 2],
        "geo_altitude": 1100.0,
        "squawk": "7000",
        "spi": False,
        "position_source": 0,
    }
    values.update(changes)
    return AircraftState(**values)  # type: ignore[arg-type]


@pytest.mark.parametrize("alpha_2", [None, [" fr "]])
def test_get_countries(tables: DBTables, alpha_2: list[str] | None) -> None:
    """Страны возвращаются целиком или фильтруются списком кодов."""

    connection, cursor = mock_connection(fetchall=[("France", "FR", "FRA", 250, "French Republic", None, "FLAG")])

    result = tables.get_countries(connection, alpha_2)

    assert result[0].name == "France"
    assert result[0].numeric == "250"
    statement, parameters = cursor.execute.call_args.args
    query = rendered(statement)
    assert ("WHERE alpha_2 = ANY(%s)" in query) is (alpha_2 is not None)
    assert parameters == ((["FR"],) if alpha_2 is not None else ())


@pytest.mark.parametrize(
    ("country_code", "expected"),
    [(None, None), (" fr ", "same"), ("DE", None)],
)
def test_get_api_coordinates(tables: DBTables, country_code: str | None, expected: str | None) -> None:
    """Координаты принимаются только при совпадении кода страны."""

    value = coordinates(country_code)

    result = tables.get_api_coordinates(value, "FR")

    assert result is value if expected == "same" else result is None


@pytest.mark.parametrize("active_only", [True, False])
def test_get_selected_countries(tables: DBTables, active_only: bool) -> None:
    """Список выбранных стран поддерживает фильтр и преобразование времени."""

    created_at = datetime(2026, 12, 3, 10, 30, tzinfo=timezone.utc)
    connection, cursor = mock_connection(fetchall=[(1, "FR", "France", True, "DONE", created_at, "46.0", "2.0")])

    result = tables.get_selected_countries(connection, active_only=active_only)

    assert result == [
        {
            "id": 1,
            "alpha_2": "FR",
            "country_name": "France",
            "active": True,
            "status": "DONE",
            "created_at": created_at,
            "latitude": 46.0,
            "longitude": 2.0,
        }
    ]
    query = rendered(cursor.execute.call_args.args[0])
    assert 'LEFT JOIN "test_schema"."country_coordinates" AS cc' in query
    assert "cc.active IS TRUE" in query
    assert ("WHERE sc.active IS TRUE" in query) is active_only


@pytest.mark.parametrize(("row", "expected"), [((3,), 3), (None, 0)])
def test_count_selected_countries(tables: DBTables, row: object, expected: int) -> None:
    """Количество активных стран учитывает пустой ответ курсора."""

    connection, cursor = mock_connection(fetchone=row)

    assert tables.count_selected_countries(connection) == expected
    cursor.execute.assert_called_once_with("SELECT COUNT(*) FROM public.selected_countries WHERE active = TRUE")


def test_add_selected_country(tables: DBTables) -> None:
    """Код страны нормализуется перед добавлением."""

    connection, cursor = mock_connection()

    tables.add_selected_country(connection, " fr ")

    statement, parameters = cursor.execute.call_args.args
    assert rendered(statement) == 'INSERT INTO "test_schema"."selected_countries" (alpha_2) VALUES (%s)'
    assert parameters == ("FR",)


def test_clear_selected_countries(tables: DBTables) -> None:
    """Очистка логически деактивирует все записи."""

    connection, cursor = mock_connection()

    tables.clear_selected_countries(connection)

    assert rendered(cursor.execute.call_args.args[0]) == (
        'UPDATE "test_schema"."selected_countries" SET active = FALSE'
    )


def test_delete_selected_country(tables: DBTables) -> None:
    """Удаление логически деактивирует выбранный код страны."""

    connection, cursor = mock_connection()

    tables.delete_selected_country(connection, " fr ")

    statement, parameters = cursor.execute.call_args.args
    assert rendered(statement) == (
        'UPDATE "test_schema"."selected_countries" ' "SET active = FALSE WHERE alpha_2 = %s AND active IS TRUE"
    )
    assert parameters == ("FR",)


def test_add_country_coordinates(tables: DBTables) -> None:
    """Координаты и прямоугольные границы записываются в правильном порядке."""

    connection, cursor = mock_connection()

    tables.add_country_coordinates(connection, coordinates(" fr "))

    statement, parameters = cursor.execute.call_args.args
    assert 'INSERT INTO "test_schema"."country_coordinates"' in rendered(statement)
    assert parameters == ("FR", 46.0, 2.0, 51.0, 41.0, 10.0, -5.0)


def test_add_country_coordinates_requires_code(tables: DBTables) -> None:
    """Координаты без country_code не могут быть записаны."""

    connection, cursor = mock_connection()

    with pytest.raises(ValueError, match="country_code"):
        tables.add_country_coordinates(connection, coordinates(None))
    cursor.execute.assert_not_called()


def test_add_country_coordinates_manually(tables: DBTables) -> None:
    """Ручные координаты преобразуются в модель и записываются в таблицу."""

    connection, cursor = mock_connection()

    tables.add_country_coordinates_manually(
        connection,
        " fr ",
        46.0,
        2.0,
        41.0,
        51.0,
        -5.0,
        10.0,
    )

    statement, parameters = cursor.execute.call_args.args
    assert 'INSERT INTO "test_schema"."country_coordinates"' in rendered(statement)
    assert parameters == ("FR", 46.0, 2.0, 51.0, 41.0, 10.0, -5.0)


@pytest.mark.parametrize(
    ("alpha_2", "active_only", "where"),
    [
        (None, False, ""),
        (None, True, "WHERE sc.active IS TRUE"),
        ([" fr "], False, "WHERE sc.alpha_2 = ANY(%s)"),
        ([" fr "], True, "WHERE sc.alpha_2 = ANY(%s) AND sc.active IS TRUE"),
    ],
)
def test_get_country_coordinates(
    tables: DBTables,
    alpha_2: list[str] | None,
    active_only: bool,
    where: str,
) -> None:
    """Координаты поддерживают оба независимых фильтра."""

    connection, cursor = mock_connection(fetchall=[("France", "FR", "46", "2", "41", "51", "-5", "10")])

    result = tables.get_country_coordinates(connection, alpha_2, active_only=active_only)

    assert result == [coordinates()]
    statement, parameters = cursor.execute.call_args.args
    query = rendered(statement)
    assert where in query
    if where:
        assert " WHERE " in query
    else:
        assert " WHERE " not in query
    assert parameters == ([["FR"]] if alpha_2 is not None else [])


def test_get_aircraft(tables: DBTables) -> None:
    """Строки aircrafts преобразуются в модели со всеми optional-ветвями."""

    rows: list[tuple[object, ...]] = [
        (
            "abc123",
            "CALL",
            "France",
            100,
            101,
            "2.0",
            "46.0",
            "1000",
            False,
            "200",
            "90",
            "1",
            [1, 2],
            "1100",
            "7000",
            True,
            0,
        ),
        (
            "def456",
            object(),
            "Germany",
            "invalid",
            None,
            None,
            None,
            None,
            1,
            None,
            None,
            None,
            {},
            None,
            7000,
            0,
            "invalid",
        ),
    ]
    connection, cursor = mock_connection(fetchall=rows)

    result = tables.get_aircraft(connection)

    assert result[0].sensors == (1, 2)
    assert result[0].longitude == 2.0
    assert result[1].sensors is None
    assert result[1].callsign is None
    assert result[1].time_position is None
    assert result[1].position_source is None
    assert rendered(cursor.execute.call_args.args[0]).endswith(" ORDER BY icao24")


def test_clear_aircrafts(tables: DBTables) -> None:
    """Очистка aircrafts использует CASCADE для зависимой таблицы."""

    connection, cursor = mock_connection()

    tables.clear_aircrafts(connection)

    assert rendered(cursor.execute.call_args.args[0]) == ('TRUNCATE TABLE "test_schema"."aircrafts" CASCADE')


def test_add_single_aircraft(tables: DBTables) -> None:
    """Один самолёт записывается с JSON-представлением сенсоров."""

    connection, cursor = mock_connection()

    tables.add_aircraft(connection, aircraft_state())

    statement, rows = cursor.executemany.call_args.args
    assert 'INSERT INTO "test_schema"."aircrafts"' in rendered(statement)
    assert "ON CONFLICT (icao24) DO UPDATE" in rendered(statement)
    assert len(rows) == 1
    assert rows[0][2] == "France"
    assert rows[0][12].adapted == [1, 2]


def test_add_aircraft_sequence_without_sensors(tables: DBTables) -> None:
    """Последовательность самолётов записывается одним executemany."""

    connection, cursor = mock_connection()

    tables.add_aircraft(connection, [aircraft_state(sensors=None)])

    _, rows = cursor.executemany.call_args.args
    assert len(rows) == 1
    assert rows[0][12] is None


@pytest.mark.parametrize("missing_field", ["icao24", "last_contact", "longitude", "latitude"])
def test_add_aircraft_skips_incomplete_records(tables: DBTables, missing_field: str) -> None:
    """Самолёты без обязательных полей не передаются в PostgreSQL."""

    aircraft = aircraft_state()
    object.__setattr__(aircraft, missing_field, "" if missing_field == "icao24" else None)
    connection, cursor = mock_connection()

    tables.add_aircraft(connection, aircraft)

    cursor.executemany.assert_not_called()


def test_add_aircraft_keeps_complete_records(tables: DBTables) -> None:
    """Неполные записи не мешают загрузке остальных самолётов."""

    incomplete = replace(aircraft_state(), longitude=None)
    complete = aircraft_state(icao24="def456", origin_country="Germany")
    connection, cursor = mock_connection()

    tables.add_aircraft(connection, [incomplete, complete])

    _, rows = cursor.executemany.call_args.args
    assert len(rows) == 1
    assert rows[0][0] == "def456"


@pytest.mark.parametrize(
    ("aircraft", "message"),
    [
        (replace(aircraft_state(), last_contact=None), "last_contact"),
        (replace(aircraft_state(), longitude=None), "longitude"),
        (replace(aircraft_state(), latitude=None), "latitude"),
    ],
)
def test_aircraft_to_row_requires_database_fields(
    aircraft: AircraftState,
    message: str,
) -> None:
    """Обязательные для базы поля проверяются до вставки."""

    with pytest.raises(ValueError, match=message):
        DBTables._aircraft_to_row(aircraft)


def test_aircraft_to_row_keeps_origin_country() -> None:
    """Название страны происхождения сохраняется без преобразования."""

    row = DBTables._aircraft_to_row(aircraft_state(origin_country="Unknownland"))

    assert row[2] == "Unknownland"


def test_clear_selected_aircrafts(tables: DBTables) -> None:
    """Таблица выбранных самолётов очищается отдельным методом."""

    connection, cursor = mock_connection()

    tables.clear_selected_aircrafts(connection)

    assert rendered(cursor.execute.call_args.args[0]) == (
        'TRUNCATE TABLE "test_schema"."selected_aircrafts" RESTART IDENTITY'
    )


def test_add_selected_aircraft(tables: DBTables) -> None:
    """Список самолётов очищается и пересобирается пространственным запросом."""

    connection, cursor = mock_connection()
    cursor.rowcount = 4

    assert tables.add_selected_aircraft(connection) == 4

    assert cursor.execute.call_count == 2
    truncate = rendered(cursor.execute.call_args_list[0].args[0])
    statement, parameters = cursor.execute.call_args_list[1].args
    query = rendered(statement)
    assert truncate == 'TRUNCATE TABLE "test_schema"."selected_aircrafts"'
    assert 'FROM "test_schema"."selected_countries" AS sc' in query
    assert 'JOIN "test_schema"."country_coordinates" AS cc' in query
    assert 'JOIN "test_schema"."aircrafts" AS a' in query
    assert "a.longitude >= cc.west OR a.longitude <= cc.east" in query
    assert parameters == ("DONE",)


def test_optional_float() -> None:
    """Числовые значения преобразуются во float с поддержкой None."""

    assert DBTables._optional_float(None) is None
    assert DBTables._optional_float("1.5") == 1.5


def test_optional_timestamz() -> None:
    """TIMESTAMPTZ поддерживает None, datetime и два строковых формата."""

    value = datetime(2026, 12, 3, 12, 34, 56, tzinfo=timezone.utc)
    assert DBTables._optional_timestamz(None) is None
    assert DBTables._optional_timestamz(value) is value
    assert DBTables._optional_timestamz("2026-12-03T12:34:56Z") == value
    assert DBTables._optional_timestamz("03.12.2026 12:34:56") == datetime(2026, 12, 3, 12, 34, 56)


@pytest.mark.parametrize(("value", "error"), [(object(), TypeError), ("invalid", ValueError)])
def test_optional_timestamz_rejects_invalid_values(value: object, error: type[Exception]) -> None:
    """Неподдерживаемый тип и неверная строка отклоняются."""

    with pytest.raises(error):
        DBTables._optional_timestamz(value)


@pytest.mark.parametrize(
    ("value", "error"),
    [(None, TypeError), ("F", ValueError), ("F1", ValueError), ("ЯЯ", ValueError)],
)
def test_normalize_alpha_2_rejects_invalid_values(value: object, error: type[Exception]) -> None:
    """Код страны должен состоять из двух ASCII-букв."""

    with pytest.raises(error):
        DBTables._normalize_alpha_2(value)  # type: ignore[arg-type]


def test_country_name_to_alpha_2() -> None:
    """Название страны преобразуется в ISO alpha-2."""

    assert DBTables._country_name_to_alpha_2("France") == "FR"
    with pytest.raises(ValueError, match="Неизвестная страна"):
        DBTables._country_name_to_alpha_2("Unknownland")
