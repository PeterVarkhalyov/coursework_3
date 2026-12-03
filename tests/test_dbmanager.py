"""Тесты аналитических запросов DBManager."""

from unittest.mock import MagicMock

import pytest
from psycopg2 import sql
from psycopg2.extensions import adapt

from src.dbmanager import DBManager
from src.dbtables import DBTables
from src.models import AircraftState


@pytest.fixture
def manager() -> DBManager:
    """Создать DBManager без чтения конфигурационных файлов."""

    instance = DBManager.__new__(DBManager)
    instance.schema = "test_schema"
    return instance


def mock_connection(rows: list[tuple[object, ...]]) -> tuple[MagicMock, MagicMock]:
    """Создать соединение с подготовленным результатом fetchall."""

    connection = MagicMock()
    cursor = MagicMock()
    cursor.fetchall.return_value = rows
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


def aeroplane_row() -> tuple[object, ...]:
    """Вернуть строку страны и одного самолёта из аналитического запроса."""

    return (
        "FR",
        "France",
        "abc123",
        "TEST123",
        "France",
        100,
        101,
        "2.0",
        "46.0",
        "1000.0",
        False,
        "250.0",
        "90.0",
        "1.0",
        [1, 2],
        "1100.0",
        "7000",
        False,
        0,
    )


def test_dbmanager_inherits_dbtables(manager: DBManager) -> None:
    """Аналитический менеджер наследует все операции DBTables."""

    assert isinstance(manager, DBTables)


def test_get_countries_and_aeroplanes_count(manager: DBManager) -> None:
    """Количество самолётов возвращается для каждой активной страны."""

    connection, cursor = mock_connection([("FR", "France", 2), ("DE", "Germany", 0)])

    result = manager.get_countries_and_aeroplanes_count(connection)

    assert result == [
        {"alpha_2": "FR", "country_name": "France", "aeroplanes_count": 2},
        {"alpha_2": "DE", "country_name": "Germany", "aeroplanes_count": 0},
    ]
    statement, parameters = cursor.execute.call_args.args
    query = rendered(statement)
    assert 'FROM "test_schema"."selected_countries" AS sc' in query
    assert 'LEFT JOIN "test_schema"."selected_aircrafts" AS sa' in query
    assert "sc.active IS TRUE" in query
    assert "COUNT(sa.icao24)" in query
    assert parameters == ("DONE",)


def test_get_all_aeroplanes(manager: DBManager) -> None:
    """Все самолёты выбранных стран преобразуются в AircraftState."""

    connection, cursor = mock_connection([aeroplane_row()])

    result = manager.get_all_aeroplanes(connection)

    assert result[0]["alpha_2"] == "FR"
    assert result[0]["country_name"] == "France"
    assert isinstance(result[0]["aircraft"], AircraftState)
    aircraft = result[0]["aircraft"]
    assert isinstance(aircraft, AircraftState)
    assert aircraft.icao24 == "abc123"
    assert aircraft.velocity == 250.0
    statement, parameters = cursor.execute.call_args.args
    query = rendered(statement)
    assert 'JOIN "test_schema"."selected_aircrafts" AS sa' in query
    assert query.endswith(" ORDER BY c.country_name, a.icao24")
    assert parameters == ("DONE",)


def test_get_avg_speed(manager: DBManager) -> None:
    """Средняя скорость возвращается отдельно по странам и поддерживает NULL."""

    connection, cursor = mock_connection([("FR", "France", "250.5"), ("DE", "Germany", None)])

    result = manager.get_avg_speed(connection)

    assert result == [
        {"alpha_2": "FR", "country_name": "France", "avg_speed": 250.5},
        {"alpha_2": "DE", "country_name": "Germany", "avg_speed": None},
    ]
    statement, parameters = cursor.execute.call_args.args
    query = rendered(statement)
    assert "AVG(a.velocity)" in query
    assert 'LEFT JOIN "test_schema"."aircrafts" AS a' in query
    assert "a.on_ground IS FALSE" in query
    assert "a.on_group" not in query
    assert parameters == ("DONE",)


def test_get_aeroplanes_with_higher_speed(manager: DBManager) -> None:
    """Самолёты сравниваются со средней скоростью своей страны."""

    connection, cursor = mock_connection([aeroplane_row()])

    result = manager.get_aeroplanes_with_higher_speed(connection)

    assert result[0]["alpha_2"] == "FR"
    statement, parameters = cursor.execute.call_args.args
    query = rendered(statement)
    assert "a.velocity >" in query
    assert "a.velocity IS NOT NULL" in query
    assert query.count("on_ground IS FALSE") == 2
    assert "SELECT AVG(avg_aircraft.velocity)" in query
    assert "avg_selected.alpha_2 = sc.alpha_2" in query
    assert parameters == ("DONE",)


def test_get_aeroplanes_with_keyword(manager: DBManager) -> None:
    """Позывной ищется регистронезависимо по переданной подстроке."""

    connection, cursor = mock_connection([aeroplane_row()])

    result = manager.get_aeroplanes_with_keyword(connection, " test ")

    assert result[0]["country_name"] == "France"
    statement, parameters = cursor.execute.call_args.args
    assert "a.callsign ILIKE %s" in rendered(statement)
    assert parameters == ("DONE", "%test%")


@pytest.mark.parametrize(
    ("keyword", "error"),
    [
        (None, TypeError),
        ("  ", ValueError),
        ("%", ValueError),
        ("_", ValueError),
        ("AB-12", ValueError),
        ("AB 12", ValueError),
    ],
)
def test_get_aeroplanes_with_keyword_rejects_invalid_values(
    manager: DBManager,
    keyword: object,
    error: type[Exception],
) -> None:
    """Поисковая подстрока должна содержать только буквы и цифры."""

    connection, cursor = mock_connection([])

    with pytest.raises(error):
        manager.get_aeroplanes_with_keyword(connection, keyword)  # type: ignore[arg-type]
    cursor.execute.assert_not_called()
