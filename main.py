"""Консольное меню приложения."""

from collections.abc import Sequence

import psycopg2
from psycopg2.extensions import connection as Connection

from src.api import APIError, NominatimAPI
from src.dbtables import DBTables


def _print_table(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> None:
    """Вывести данные в виде простой консольной таблицы."""

    text_rows = [[str(value) for value in row] for row in rows]
    widths = [max([len(header), *(len(row[index]) for row in text_rows)]) for index, header in enumerate(headers)]
    separator = "+-" + "-+-".join("-" * width for width in widths) + "-+"

    print(separator)
    print("| " + " | ".join(header.ljust(widths[index]) for index, header in enumerate(headers)) + " |")
    print(separator)
    for row in text_rows:
        print("| " + " | ".join(value.ljust(widths[index]) for index, value in enumerate(row)) + " |")
    print(separator)


def show_selected_countries(manager: DBTables, connection: Connection) -> None:
    """Показать количество и список активных анализируемых стран."""

    total = manager.count_selected_countries(connection)
    print(f"Общее количество анализируемых стран: {total}")
    if total == 0:
        return

    countries = manager.get_selected_countries(connection, active_only=True)
    rows = [(country["alpha_2"], country["country_name"], country["created_at"]) for country in countries]
    _print_table(("alpha_2", "country_name", "created_at"), rows)


def add_coordinates(
    manager: DBTables,
    connection: Connection,
    country_name: str,
    alpha_2: str,
) -> bool:
    """Получить и сохранить координаты страны, если их ещё нет в базе."""

    found_coordinates = manager.get_country_coordinates(
        connection,
        [alpha_2],
        active_only=True,
    )
    if found_coordinates:
        return True

    try:
        coordinates = manager.get_api_coordinates(NominatimAPI().get_data(country_name), alpha_2)
    except (APIError, ValueError) as error:
        print(f"Ошибка определения координат страны: {error}")
        return False

    if coordinates is None:
        print("Координаты не соответствуют выбранной стране")
        return False

    try:
        manager.add_country_coordinates(connection, coordinates)
        connection.commit()
    except psycopg2.Error as error:
        connection.rollback()
        print(f"Ошибка добавления координат страны: {error}")
        return False

    return True


def add_country(manager: DBTables, connection: Connection) -> None:
    """Показать справочник и добавить выбранную страну в анализируемые."""

    countries = manager.get_countries(connection)
    _print_table(("alpha_2", "country_name"), [(country.alpha_2, country.name) for country in countries])
    alpha_2 = input("Введите alpha_2: ").strip().upper()

    try:
        found_countries = manager.get_countries(connection, [alpha_2])
    except (TypeError, ValueError):
        found_countries = []
    if not found_countries:
        print("Страна не найдена")
        return
    country = found_countries[0]

    if not add_coordinates(manager, connection, country.name, country.alpha_2):
        print("Координаты для страны не найдены!!!")
        print("Можете добавить вручную!!!")
        return

    try:
        manager.add_selected_country(connection, country.alpha_2)
        total = manager.count_selected_countries(connection)
        connection.commit()
    except psycopg2.Error as error:
        connection.rollback()
        print(f"Ошибка добавления страны: {error}")
        return

    print(f"Добавлена новая запись, общее количество наблюдаемых стран составило {total}")


def delete_selected_country(manager: DBTables, connection: Connection) -> None:
    """После подтверждения удалить страну из справочника анализируемых стран."""

    alpha_2 = input("Введите alpha_2: ").strip().upper()

    while True:
        confirmation = input("Подтвердите очистку справочника (Y/N): ").strip().upper()
        if confirmation == "N":
            return
        if confirmation == "Y":
            break
        print("Введите Y или N")

    try:
        manager.delete_selected_country(connection, alpha_2)
        total = manager.count_selected_countries(connection)
        connection.commit()
    except psycopg2.Error as error:
        connection.rollback()
        print(f"Ошибка удаления страны {alpha_2} из справочника: {error}")
        return

    print(f"Страна {alpha_2} удалена, общее количество наблюдаемых стран составило {total}")


def clear_selected_countries(manager: DBTables, connection: Connection) -> None:
    """После подтверждения очистить справочник анализируемых стран."""

    while True:
        confirmation = input("Подтвердите очистку справочника (Y/N): ").strip().upper()
        if confirmation == "N":
            return
        if confirmation == "Y":
            break
        print("Введите Y или N")

    try:
        manager.clear_selected_countries(connection)
        connection.commit()
    except psycopg2.Error as error:
        connection.rollback()
        print(f"Ошибка очистки справочника: {error}")
        return

    print("Список наблюдаемых стран очищен!")


def countries_menu(manager: DBTables, connection: Connection) -> bool:
    """Показать меню справочника стран; вернуть True для выхода из программы."""

    while True:
        print("\nРабота со справочником стран:")
        print("1. Список анализируемых стран")
        print("2. Добавить страну")
        print("3. Удалить страну")
        print("4. Очистить справочник")
        print("5. Вернуться")
        print("0. Выйти")

        choice = input("Выберите пункт меню: ").strip()
        if choice == "1":
            show_selected_countries(manager, connection)
        elif choice == "2":
            add_country(manager, connection)
        elif choice == "3":
            delete_selected_country(manager, connection)
        elif choice == "4":
            clear_selected_countries(manager, connection)
        elif choice == "5":
            return False
        elif choice == "0":
            return True
        else:
            print("Неизвестный пункт меню")


def aircrafts_menu(manager: DBTables, connection: Connection) -> bool:
    """Показать меню справочника воздушных судов; вернуть True для выхода из программы."""

    while True:
        print("\nРабота со справочником воздушных судов:")
        print("1. Обновить данные о воздушных судах")
        print("2. Просмотреть список всех воздушных судов")
        print("3. Просмотреть список всех стран и количество самолетов в их воздушных пространствах")
        print("4. Просмотреть среднюю скорость по самолетам")
        print("5. Просмотреть список всех самолетов, у которых скорость выше средней")
        print("6. Просмотреть список всех самолетов, в позывном которых содержатся переданные в метод символы")
        print("7. Вернуться")
        print("0. Выйти")

        choice = input("Выберите пункт меню: ").strip()
        if choice == "1":
            continue
        elif choice == "2":
            continue
        elif choice == "3":
            continue
        elif choice == "4":
            continue
        elif choice == "5":
            continue
        elif choice == "6":
            continue
        elif choice == "7":
            return False
        elif choice == "0":
            return True
        else:
            print("Неизвестный пункт меню")


def run_console_menu(manager: DBTables, connection: Connection) -> None:
    """Отобразить главное меню и обрабатывать команды пользователя."""

    print("Данные о воздушных судах.")
    while True:
        print("\n Основное меню:")
        print("1. Анализируемые страны")
        print("2. Воздушные суда")
        print("0. Выйти")

        choice = input("Выберите пункт меню: ").strip()
        if choice == "1":
            if countries_menu(manager, connection):
                return
        elif choice == "2":
            if aircrafts_menu(manager, connection):
                return
        elif choice == "0":
            return
        else:
            print("Неизвестный пункт меню")


def main() -> None:
    """Подготовить базу данных и запустить консольное меню."""

    manager = DBTables()
    connection = manager.connect()
    try:
        run_console_menu(manager, connection)
    finally:
        connection.close()


if __name__ == "__main__":
    main()
