"""Создание и инициализация базы данных."""

from dataclasses import dataclass
from pathlib import Path

import psycopg2
import pycountry
from psycopg2 import sql
from psycopg2.extensions import connection as Connection

from src import db_structure
from src.models import PyCountryData

DEFAULT_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


@dataclass(frozen=True, slots=True)
class DBSettings:
    """Параметры подключения, загруженные из ``.env``."""

    host: str
    port: int
    database: str
    user: str
    password: str


class DBProcessing:
    """Проверить наличие базы данных и при необходимости создать её структуру.

    ``DB_NAME`` из ``.env`` используется как существующая служебная база для
    проверки каталога. Имя целевой базы берётся из раздела
    ``[database]`` файла ``db_structure.toml``.
    """

    def __init__(
        self,
        env_path: str | Path = DEFAULT_ENV_PATH,
        structure_path: str | Path = db_structure.DEFAULT_CONFIG_PATH,
    ) -> None:
        self.env_path = Path(env_path)
        self.structure_path = Path(structure_path)
        self.settings = self._load_settings(self.env_path)
        database = db_structure.read_database(self.structure_path)
        self.database_name = self._required_text(database, "name", "database")
        self.schema = self._required_text(database, "schema", "database")
        self.encoding = self._required_text(database, "encoding", "database")

    def connect(self) -> Connection:
        """Вернуть подключение к целевой базе, создав и заполнив её при отсутствии."""

        created = False
        admin_connection = self._open_connection(self.settings.database, autocommit=True)
        try:
            if not self.database_exists(admin_connection):
                self.create_database(admin_connection)
                created = True
        finally:
            admin_connection.close()

        connection = self._open_connection(self.database_name)
        if not created:
            return connection

        try:
            self.create_structure(connection)
            self.populate_countries(connection)
            connection.commit()
        except Exception:
            connection.rollback()
            connection.close()
            raise
        return connection

    def database_exists(self, connection: Connection) -> bool:
        """Проверить наличие целевой базы данных в системном каталоге."""

        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", (self.database_name,))
            return cursor.fetchone() is not None

    def create_database(self, connection: Connection) -> None:
        """Создать целевую базу данных вне транзакции."""

        statement = sql.SQL("CREATE DATABASE {} ENCODING {}").format(
            sql.Identifier(self.database_name),
            sql.Literal(self.encoding),
        )
        with connection.cursor() as cursor:
            cursor.execute(statement)

    def create_structure(self, connection: Connection) -> None:
        """Создать схему, таблицы, индексы, функции и триггеры из TOML."""

        tables = db_structure.read_tables(self.structure_path)
        functions = db_structure.read_functions(self.structure_path)
        triggers = db_structure.read_triggers(self.structure_path)

        with connection.cursor() as cursor:
            cursor.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(self.schema)))
            for table in tables:
                cursor.execute(self._create_table_statement(table))
                for index in self._table_indexes(table):
                    cursor.execute(self._create_index_statement(table, index))
            for function in functions:
                cursor.execute(self._create_function_statement(function))
            for trigger in triggers:
                for statement in self._create_trigger_statements(trigger):
                    cursor.execute(statement)

    def populate_countries(self, connection: Connection) -> None:
        """Заполнить таблицу ``countries`` справочником ``pycountry``."""

        countries = [PyCountryData.from_pycountry(country) for country in pycountry.countries]
        rows = [
            (
                country.alpha_2,
                country.alpha_3,
                country.name,
                int(country.numeric),
                country.flag or "",
                country.official_name,
                country.common_name,
            )
            for country in countries
        ]
        statement = sql.SQL("""INSERT INTO {} (
                alpha_2, alpha_3, country_name, country_code,
                country_flag, official_name, common_name
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (alpha_2) DO NOTHING""").format(sql.Identifier(self.schema, "countries"))
        with connection.cursor() as cursor:
            cursor.executemany(statement, rows)

    def _open_connection(self, database: str, *, autocommit: bool = False) -> Connection:
        """Открыть соединение с одной из баз текущего сервера."""

        connection = psycopg2.connect(
            host=self.settings.host,
            port=self.settings.port,
            dbname=database,
            user=self.settings.user,
            password=self.settings.password,
        )
        connection.autocommit = autocommit
        return connection

    def _create_table_statement(self, table: dict[str, object]) -> sql.Composed:
        """Сформировать CREATE TABLE для одной TOML-таблицы."""

        table_name = self._required_text(table, "name", "table")
        columns = self._required_list(table, "columns", table_name)
        column_statements = [self._column_definition(self._required_mapping(column, "column")) for column in columns]
        return sql.SQL("CREATE TABLE IF NOT EXISTS {} ({})").format(
            sql.Identifier(self.schema, table_name),
            sql.SQL(", ").join(column_statements),
        )

    def _column_definition(self, column: dict[str, object]) -> sql.Composed:
        """Сформировать SQL-описание столбца."""

        name = self._required_text(column, "name", "column")
        data_type = self._required_text(column, "data_type", name)
        parts: list[sql.Composable] = [sql.Identifier(name), sql.SQL(" "), sql.SQL(data_type)]

        if column.get("nullable", True) is False:
            parts.append(sql.SQL(" NOT NULL"))
        if column.get("primary_key", False) is True:
            parts.append(sql.SQL(" PRIMARY KEY"))
        if "default" in column:
            parts.extend((sql.SQL(" DEFAULT "), sql.SQL(str(column["default"]))))

        references = column.get("references")
        if references is not None:
            reference = self._required_mapping(references, f"references for {name}")
            reference_table = self._required_text(reference, "table", f"references for {name}")
            reference_column = self._required_text(reference, "column", f"references for {name}")
            parts.extend(
                (
                    sql.SQL(" REFERENCES "),
                    self._qualified_identifier(reference_table),
                    sql.SQL(" ("),
                    sql.Identifier(reference_column),
                    sql.SQL(")"),
                )
            )
        return sql.Composed(parts)

    @staticmethod
    def _table_indexes(table: dict[str, object]) -> list[dict[str, object]]:
        """Получить проверенный список индексов таблицы."""

        indexes = table.get("indexes", [])
        if not isinstance(indexes, list) or any(not isinstance(index, dict) for index in indexes):
            raise ValueError("indexes должен быть списком TOML-таблиц")
        return indexes

    def _create_index_statement(self, table: dict[str, object], index: dict[str, object]) -> sql.Composed:
        """Сформировать CREATE INDEX."""

        table_name = self._required_text(table, "name", "table")
        index_name = self._required_text(index, "name", f"index for {table_name}")
        columns = self._required_list(index, "columns", index_name)
        identifiers = [sql.Identifier(self._required_string(column, f"column in {index_name}")) for column in columns]
        unique = sql.SQL("UNIQUE ") if index.get("unique", False) is True else sql.SQL("")
        statement = sql.SQL("CREATE {}INDEX IF NOT EXISTS {} ON {} ({})").format(
            unique,
            sql.Identifier(index_name),
            sql.Identifier(self.schema, table_name),
            sql.SQL(", ").join(identifiers),
        )
        where = index.get("where")
        if where is not None:
            statement += sql.SQL(" WHERE ") + sql.SQL(self._required_string(where, f"where for {index_name}"))
        return statement

    def _create_function_statement(self, function: dict[str, object]) -> sql.Composed:
        """Сформировать CREATE FUNCTION."""

        name = self._required_text(function, "name", "function")
        returns = self._required_text(function, "returns", name)
        language = self._required_text(function, "language", name)
        body = self._required_text(function, "body", name)
        create = sql.SQL("CREATE OR REPLACE") if function.get("replace", False) is True else sql.SQL("CREATE")
        return sql.SQL("{} FUNCTION {}() RETURNS {} LANGUAGE {} AS {}").format(
            create,
            sql.Identifier(self.schema, name),
            sql.SQL(returns),
            sql.SQL(language),
            sql.Literal(body),
        )

    def _create_trigger_statements(self, trigger: dict[str, object]) -> list[sql.Composed]:
        """Сформировать необязательный DROP и обязательный CREATE TRIGGER."""

        name = self._required_text(trigger, "name", "trigger")
        table = self._required_text(trigger, "table", name)
        timing = self._required_text(trigger, "timing", name)
        events = self._required_list(trigger, "events", name)
        event_sql = sql.SQL(" OR ").join(
            sql.SQL(self._required_string(event, f"event for {name}")) for event in events
        )
        for_each = self._required_text(trigger, "for_each", name)
        function = self._required_text(trigger, "function", name)

        create = sql.SQL("CREATE TRIGGER {} {} {} ON {} FOR EACH {}").format(
            sql.Identifier(name),
            sql.SQL(timing),
            event_sql,
            self._qualified_identifier(table),
            sql.SQL(for_each),
        )
        when = trigger.get("when")
        if when is not None:
            create += sql.SQL(" WHEN ({})").format(sql.SQL(self._required_string(when, f"when for {name}")))
        create += sql.SQL(" EXECUTE FUNCTION {}()").format(self._function_identifier(function))

        statements = [create]
        if trigger.get("drop_if_exists", False) is True:
            statements.insert(
                0,
                sql.SQL("DROP TRIGGER IF EXISTS {} ON {}").format(
                    sql.Identifier(name),
                    self._qualified_identifier(table),
                ),
            )
        return statements

    def _qualified_identifier(self, value: str) -> sql.Identifier:
        """Преобразовать ``schema.name`` в безопасный SQL-идентификатор."""

        parts = value.split(".")
        if len(parts) == 1:
            parts.insert(0, self.schema)
        if len(parts) != 2 or any(not part for part in parts):
            raise ValueError(f"Некорректное квалифицированное имя: {value}")
        return sql.Identifier(*parts)

    def _function_identifier(self, value: str) -> sql.Identifier:
        """Преобразовать ``schema.function()`` в идентификатор функции."""

        if not value.endswith("()"):
            raise ValueError(f"Некорректное имя функции: {value}")
        return self._qualified_identifier(value[:-2])

    @classmethod
    def _load_settings(cls, path: Path) -> DBSettings:
        """Прочитать обязательные параметры подключения из ``.env``."""

        values = cls._read_env(path)
        host = cls._required_env(values, "DB_HOST")
        port_text = cls._required_env(values, "DB_PORT")
        try:
            port = int(port_text)
        except ValueError as error:
            raise ValueError("DB_PORT должен быть целым числом") from error
        if not 1 <= port <= 65535:
            raise ValueError("DB_PORT должен находиться в диапазоне 1..65535")
        return DBSettings(
            host=host,
            port=port,
            database=cls._required_env(values, "DB_NAME"),
            user=cls._required_env(values, "DB_USER"),
            password=cls._required_env(values, "DB_PASSWORD"),
        )

    @staticmethod
    def _read_env(path: Path) -> dict[str, str]:
        """Разобрать простой dotenv-файл без изменения ``os.environ``."""

        values: dict[str, str] = {}
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].lstrip()
            key, separator, value = line.partition("=")
            if not separator or not key.strip():
                raise ValueError(f"Некорректная строка в {path.name}: {raw_line}")
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            values[key.strip()] = value
        return values

    @staticmethod
    def _required_env(values: dict[str, str], name: str) -> str:
        value = values.get(name, "").strip()
        if not value:
            raise ValueError(f"В .env отсутствует обязательная переменная {name}")
        return value

    @staticmethod
    def _required_text(data: dict[str, object], key: str, context: str) -> str:
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{context}.{key} должен быть непустой строкой")
        return value.strip()

    @staticmethod
    def _required_string(value: object, context: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{context} должен быть непустой строкой")
        return value.strip()

    @staticmethod
    def _required_list(data: dict[str, object], key: str, context: str) -> list[object]:
        value = data.get(key)
        if not isinstance(value, list):
            raise ValueError(f"{context}.{key} должен быть списком")
        return value

    @staticmethod
    def _required_mapping(value: object, context: str) -> dict[str, object]:
        if not isinstance(value, dict):
            raise ValueError(f"{context} должен быть TOML-таблицей")
        return value
