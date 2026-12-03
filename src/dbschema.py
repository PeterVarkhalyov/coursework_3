"""Формирование безопасных DDL-выражений по TOML-конфигурации."""

from psycopg2 import sql

from src.dbconfig import DatabaseConfiguration


class DatabaseSchemaBuilder(DatabaseConfiguration):
    """Строить SQL таблиц, индексов, функций и триггеров."""

    schema: str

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


__all__ = ["DatabaseSchemaBuilder"]
