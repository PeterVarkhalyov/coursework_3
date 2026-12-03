"""Создание, инициализация и подключение к базе данных."""

from pathlib import Path

import psycopg2
import pycountry
from psycopg2 import sql
from psycopg2.extensions import connection as Connection

from src import db_structure
from src.dbconfig import DBSettings
from src.dbschema import DatabaseSchemaBuilder
from src.models import PyCountryData

DEFAULT_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


class DBProcessing(DatabaseSchemaBuilder):
    """Проверять наличие базы и координировать её первичную инициализацию.

    Чтение и проверка конфигурации делегированы ``DatabaseConfiguration``, а
    построение DDL — ``DatabaseSchemaBuilder``. Класс отвечает только за
    жизненный цикл соединения и порядок создания объектов базы.
    """

    def __init__(
        self,
        env_path: str | Path = DEFAULT_ENV_PATH,
        structure_path: str | Path = db_structure.DEFAULT_CONFIG_PATH,
    ) -> None:
        """Загрузить настройки подключения и параметры структуры базы данных."""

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


__all__ = ["DBProcessing", "DBSettings"]
