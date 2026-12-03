"""Тесты создания и инициализации PostgreSQL."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call

import pytest
from psycopg2 import sql
from psycopg2.extensions import adapt

from src import database as database_module
from src.database import DBProcessing, DBSettings

ENV_TEXT = """\
DB_HOST=localhost
DB_PORT=5432
DB_NAME=postgres
DB_USER=test_user
DB_PASSWORD=test_password
"""

STRUCTURE_TEXT = """\
[database]
name = "aircraft_test"
schema = "test_schema"
encoding = "UTF8"
"""


@pytest.fixture
def processor(tmp_path: Path) -> DBProcessing:
    """Создать обработчик с изолированными файлами конфигурации."""

    env_path = tmp_path / ".env"
    env_path.write_text(ENV_TEXT, encoding="utf-8")
    structure_path = tmp_path / "db_structure.toml"
    structure_path.write_text(STRUCTURE_TEXT, encoding="utf-8")
    return DBProcessing(env_path, structure_path)


def mock_connection(fetchone: object = None) -> tuple[MagicMock, MagicMock]:
    """Создать соединение и курсор с поддержкой контекстного менеджера."""

    connection = MagicMock()
    cursor = MagicMock()
    cursor.fetchone.return_value = fetchone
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


def test_initialization(processor: DBProcessing) -> None:
    """Конструктор загружает параметры подключения и целевой базы."""

    assert processor.settings == DBSettings("localhost", 5432, "postgres", "test_user", "test_password")
    assert processor.database_name == "aircraft_test"
    assert processor.schema == "test_schema"
    assert processor.encoding == "UTF8"


def test_connect_to_existing_database(processor: DBProcessing, monkeypatch: pytest.MonkeyPatch) -> None:
    """Существующая база возвращается без повторной инициализации."""

    admin, _ = mock_connection()
    target, _ = mock_connection()
    open_connection = MagicMock(side_effect=[admin, target])
    create_database = MagicMock()
    create_structure = MagicMock()
    populate_countries = MagicMock()
    monkeypatch.setattr(processor, "_open_connection", open_connection)
    monkeypatch.setattr(processor, "database_exists", MagicMock(return_value=True))
    monkeypatch.setattr(processor, "create_database", create_database)
    monkeypatch.setattr(processor, "create_structure", create_structure)
    monkeypatch.setattr(processor, "populate_countries", populate_countries)

    assert processor.connect() is target
    assert open_connection.call_args_list == [call("postgres", autocommit=True), call("aircraft_test")]
    admin.close.assert_called_once_with()
    create_database.assert_not_called()
    create_structure.assert_not_called()
    populate_countries.assert_not_called()
    target.commit.assert_not_called()


def test_connect_creates_database(processor: DBProcessing, monkeypatch: pytest.MonkeyPatch) -> None:
    """Отсутствующая база создаётся, заполняется и фиксируется."""

    admin, _ = mock_connection()
    target, _ = mock_connection()
    open_connection = MagicMock(side_effect=[admin, target])
    create_database = MagicMock()
    create_structure = MagicMock()
    populate_countries = MagicMock()
    monkeypatch.setattr(processor, "_open_connection", open_connection)
    monkeypatch.setattr(processor, "database_exists", MagicMock(return_value=False))
    monkeypatch.setattr(processor, "create_database", create_database)
    monkeypatch.setattr(processor, "create_structure", create_structure)
    monkeypatch.setattr(processor, "populate_countries", populate_countries)

    assert processor.connect() is target
    create_database.assert_called_once_with(admin)
    create_structure.assert_called_once_with(target)
    populate_countries.assert_called_once_with(target)
    target.commit.assert_called_once_with()


def test_connect_rolls_back_failed_initialization(processor: DBProcessing, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ошибка инициализации откатывает и закрывает целевое соединение."""

    admin, _ = mock_connection()
    target, _ = mock_connection()
    monkeypatch.setattr(processor, "_open_connection", MagicMock(side_effect=[admin, target]))
    monkeypatch.setattr(processor, "database_exists", MagicMock(return_value=False))
    monkeypatch.setattr(processor, "create_database", MagicMock())
    monkeypatch.setattr(processor, "create_structure", MagicMock(side_effect=RuntimeError("failure")))
    populate_countries = MagicMock()
    monkeypatch.setattr(processor, "populate_countries", populate_countries)

    with pytest.raises(RuntimeError, match="failure"):
        processor.connect()

    target.rollback.assert_called_once_with()
    target.close.assert_called_once_with()
    populate_countries.assert_not_called()


@pytest.mark.parametrize(("row", "expected"), [((1,), True), (None, False)])
def test_database_exists(processor: DBProcessing, row: object, expected: bool) -> None:
    """Проверка базы интерпретирует наличие строки системного каталога."""

    connection, cursor = mock_connection(row)

    assert processor.database_exists(connection) is expected
    cursor.execute.assert_called_once_with(
        "SELECT 1 FROM pg_database WHERE datname = %s",
        ("aircraft_test",),
    )


def test_create_database(processor: DBProcessing) -> None:
    """Имя базы и кодировка безопасно включаются в CREATE DATABASE."""

    connection, cursor = mock_connection()

    processor.create_database(connection)

    query = rendered(cursor.execute.call_args.args[0])
    assert query == "CREATE DATABASE \"aircraft_test\" ENCODING 'UTF8'"


def test_create_structure(processor: DBProcessing, monkeypatch: pytest.MonkeyPatch) -> None:
    """Схема, таблицы, индексы, функции и триггеры выполняются по порядку."""

    table = {"name": "items", "indexes": [{"name": "idx"}]}
    function = {"name": "fn"}
    trigger = {"name": "trg"}
    monkeypatch.setattr(database_module.db_structure, "read_tables", MagicMock(return_value=[table]))
    monkeypatch.setattr(database_module.db_structure, "read_functions", MagicMock(return_value=[function]))
    monkeypatch.setattr(database_module.db_structure, "read_triggers", MagicMock(return_value=[trigger]))
    monkeypatch.setattr(processor, "_create_table_statement", MagicMock(return_value=sql.SQL("TABLE")))
    monkeypatch.setattr(processor, "_table_indexes", MagicMock(return_value=table["indexes"]))
    monkeypatch.setattr(processor, "_create_index_statement", MagicMock(return_value=sql.SQL("INDEX")))
    monkeypatch.setattr(processor, "_create_function_statement", MagicMock(return_value=sql.SQL("FUNCTION")))
    monkeypatch.setattr(
        processor,
        "_create_trigger_statements",
        MagicMock(return_value=[sql.SQL("DROP TRIGGER"), sql.SQL("CREATE TRIGGER")]),
    )
    connection, cursor = mock_connection()

    processor.create_structure(connection)

    assert [rendered(item.args[0]) for item in cursor.execute.call_args_list] == [
        'CREATE SCHEMA IF NOT EXISTS "test_schema"',
        "TABLE",
        "INDEX",
        "FUNCTION",
        "DROP TRIGGER",
        "CREATE TRIGGER",
    ]


def test_populate_countries(processor: DBProcessing, monkeypatch: pytest.MonkeyPatch) -> None:
    """Справочник pycountry преобразуется в строки пакетной вставки."""

    countries = [
        SimpleNamespace(name="France", alpha_2="FR", alpha_3="FRA", numeric="250", flag="FLAG"),
        SimpleNamespace(name="Germany", alpha_2="DE", alpha_3="DEU", numeric="276"),
    ]
    monkeypatch.setattr(database_module.pycountry, "countries", countries)
    connection, cursor = mock_connection()

    processor.populate_countries(connection)

    statement, rows = cursor.executemany.call_args.args
    assert 'INSERT INTO "test_schema"."countries"' in rendered(statement)
    assert rows == [
        ("FR", "FRA", "France", 250, "FLAG", None, None),
        ("DE", "DEU", "Germany", 276, "", None, None),
    ]


def test_open_connection(processor: DBProcessing, monkeypatch: pytest.MonkeyPatch) -> None:
    """Параметры настройки передаются psycopg2, а autocommit устанавливается."""

    connection = MagicMock()
    connect = MagicMock(return_value=connection)
    monkeypatch.setattr(database_module.psycopg2, "connect", connect)

    assert processor._open_connection("target", autocommit=True) is connection
    connect.assert_called_once_with(
        host="localhost",
        port=5432,
        dbname="target",
        user="test_user",
        password="test_password",
    )
    assert connection.autocommit is True


def test_create_table_and_column_definitions(processor: DBProcessing) -> None:
    """CREATE TABLE включает ограничения, default и внешний ключ."""

    table: dict[str, object] = {
        "name": "children",
        "columns": [
            {
                "name": "id",
                "data_type": "INTEGER",
                "nullable": False,
                "primary_key": True,
                "default": "1",
                "references": {"table": "public.parents", "column": "id"},
            },
            {"name": "note", "data_type": "TEXT"},
        ],
    }

    query = rendered(processor._create_table_statement(table))

    assert query == (
        'CREATE TABLE IF NOT EXISTS "test_schema"."children" '
        '("id" INTEGER NOT NULL PRIMARY KEY DEFAULT 1 REFERENCES "public"."parents" ("id"), "note" TEXT)'
    )


@pytest.mark.parametrize("indexes", ["invalid", ["invalid"]])
def test_table_indexes_reject_invalid_values(indexes: object) -> None:
    """Индексы должны быть списком TOML-таблиц."""

    with pytest.raises(ValueError, match="indexes"):
        DBProcessing._table_indexes({"indexes": indexes})


def test_table_indexes_default() -> None:
    """Отсутствующий список индексов интерпретируется как пустой."""

    assert DBProcessing._table_indexes({}) == []
    index = {"name": "idx"}
    assert DBProcessing._table_indexes({"indexes": [index]}) == [index]


@pytest.mark.parametrize(
    ("index", "expected"),
    [
        (
            {"name": "uq_items", "columns": ["code"], "unique": True, "where": "active IS TRUE"},
            'CREATE UNIQUE INDEX IF NOT EXISTS "uq_items" ON "test_schema"."items" ("code") WHERE active IS TRUE',
        ),
        (
            {"name": "idx_items", "columns": ["code"], "unique": False},
            'CREATE INDEX IF NOT EXISTS "idx_items" ON "test_schema"."items" ("code")',
        ),
    ],
)
def test_create_index_statement(processor: DBProcessing, index: dict[str, object], expected: str) -> None:
    """Обычные, уникальные и частичные индексы формируются корректно."""

    assert rendered(processor._create_index_statement({"name": "items"}, index)) == expected


@pytest.mark.parametrize(("replace", "prefix"), [(True, "CREATE OR REPLACE"), (False, "CREATE")])
def test_create_function_statement(processor: DBProcessing, replace: bool, prefix: str) -> None:
    """Функция поддерживает CREATE и CREATE OR REPLACE."""

    query = rendered(
        processor._create_function_statement(
            {
                "name": "touch",
                "returns": "TRIGGER",
                "language": "plpgsql",
                "body": "BEGIN RETURN NEW; END;",
                "replace": replace,
            }
        )
    )

    assert query.startswith(f'{prefix} FUNCTION "test_schema"."touch"()')
    assert "RETURNS TRIGGER LANGUAGE plpgsql" in query


@pytest.mark.parametrize(
    ("extra", "expected_count"),
    [({"when": "NEW.active IS TRUE", "drop_if_exists": True}, 2), ({}, 1)],
)
def test_create_trigger_statements(
    processor: DBProcessing,
    extra: dict[str, object],
    expected_count: int,
) -> None:
    """Триггер поддерживает WHEN и предварительный DROP."""

    trigger: dict[str, object] = {
        "name": "trg_touch",
        "table": "public.items",
        "timing": "BEFORE",
        "events": ["INSERT", "UPDATE"],
        "for_each": "ROW",
        "function": "public.touch()",
        **extra,
    }

    queries = [rendered(item) for item in processor._create_trigger_statements(trigger)]

    assert len(queries) == expected_count
    assert queries[-1].startswith('CREATE TRIGGER "trg_touch" BEFORE INSERT OR UPDATE')
    assert ("WHEN (NEW.active IS TRUE)" in queries[-1]) is ("when" in extra)
    assert (queries[0].startswith("DROP TRIGGER") is True) is ("drop_if_exists" in extra)


def test_qualified_and_function_identifiers(processor: DBProcessing) -> None:
    """Квалифицированные имена дополняются схемой и проверяются."""

    assert rendered(processor._qualified_identifier("items")) == '"test_schema"."items"'
    assert rendered(processor._qualified_identifier("public.items")) == '"public"."items"'
    assert rendered(processor._function_identifier("public.touch()")) == '"public"."touch"'


@pytest.mark.parametrize("value", ["a.b.c", "a."])
def test_qualified_identifier_rejects_invalid_values(processor: DBProcessing, value: str) -> None:
    """Некорректные квалифицированные имена отклоняются."""

    with pytest.raises(ValueError, match="квалифицированное имя"):
        processor._qualified_identifier(value)


def test_function_identifier_requires_parentheses(processor: DBProcessing) -> None:
    """Имя триггерной функции должно заканчиваться скобками."""

    with pytest.raises(ValueError, match="имя функции"):
        processor._function_identifier("public.touch")


def test_read_env_supports_comments_export_and_quotes(tmp_path: Path) -> None:
    """Парсер dotenv обрабатывает служебные строки и варианты значений."""

    path = tmp_path / ".env"
    path.write_text(
        "\n# comment\nexport A = 'one'\nB=two\nC=aa\nD=\"four\"\nE=\n",
        encoding="utf-8",
    )

    assert DBProcessing._read_env(path) == {"A": "one", "B": "two", "C": "aa", "D": "four", "E": ""}


@pytest.mark.parametrize("line", ["INVALID", "=value"])
def test_read_env_rejects_invalid_lines(tmp_path: Path, line: str) -> None:
    """Строка без ключа или разделителя отклоняется."""

    path = tmp_path / ".env"
    path.write_text(line, encoding="utf-8")

    with pytest.raises(ValueError, match="Некорректная строка"):
        DBProcessing._read_env(path)


@pytest.mark.parametrize(
    ("port", "message"),
    [("text", "целым числом"), ("0", "диапазоне"), ("65536", "диапазоне")],
)
def test_load_settings_rejects_invalid_port(tmp_path: Path, port: str, message: str) -> None:
    """Порт должен быть целым числом допустимого диапазона."""

    path = tmp_path / ".env"
    path.write_text(ENV_TEXT.replace("5432", port), encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        DBProcessing._load_settings(path)


def test_required_env() -> None:
    """Обязательная переменная возвращается очищенной или вызывает ошибку."""

    assert DBProcessing._required_env({"VALUE": " ok "}, "VALUE") == "ok"
    with pytest.raises(ValueError, match="VALUE"):
        DBProcessing._required_env({"VALUE": " "}, "VALUE")


@pytest.mark.parametrize("value", [None, " "])
def test_required_text_rejects_invalid_values(value: object) -> None:
    """Обязательное текстовое поле должно быть непустой строкой."""

    with pytest.raises(ValueError, match="context.name"):
        DBProcessing._required_text({"name": value}, "name", "context")
    assert DBProcessing._required_text({"name": " value "}, "name", "context") == "value"


@pytest.mark.parametrize("value", [None, " "])
def test_required_string_rejects_invalid_values(value: object) -> None:
    """Отдельное строковое значение проверяется аналогично полю."""

    with pytest.raises(ValueError, match="context"):
        DBProcessing._required_string(value, "context")
    assert DBProcessing._required_string(" value ", "context") == "value"


def test_required_list_and_mapping() -> None:
    """Вспомогательные проверки принимают только ожидаемые контейнеры."""

    values = [1]
    mapping = {"name": "value"}
    assert DBProcessing._required_list({"items": values}, "items", "context") is values
    assert DBProcessing._required_mapping(mapping, "context") is mapping
    with pytest.raises(ValueError, match="списком"):
        DBProcessing._required_list({"items": ()}, "items", "context")
    with pytest.raises(ValueError, match="TOML-таблицей"):
        DBProcessing._required_mapping([], "context")
