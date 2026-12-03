"""Консольное меню приложения."""

from collections.abc import Sequence

import psycopg2
from psycopg2.extensions import connection as Connection

from src.api import APIError, NominatimAPI, OpenSkyAPI
from src.dbmanager import DBManager
from src.interfaces import (
    AircraftAnalytics,
    AircraftProvider,
    AircraftStorage,
    AircraftWorkflowStorage,
    ApplicationStorage,
    CoordinatesStorage,
    CountryProvider,
    CountryStorage,
    CountryWorkflowStorage,
)
from src.models import AircraftState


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


def show_selected_countries(manager: CountryStorage, connection: Connection) -> None:
    """Показать количество и список активных анализируемых стран."""

    total = manager.count_selected_countries(connection)
    print(f"Общее количество анализируемых стран: {total}")
    if total == 0:
        return

    countries = manager.get_selected_countries(connection, active_only=True)
    rows = [
        (
            country["alpha_2"],
            country["country_name"],
            country["status"],
            country["latitude"],
            country["longitude"],
            country["created_at"],
        )
        for country in countries
    ]
    _print_table(("alpha_2", "country_name", "status", "latitude", "longitude", "created_at"), rows)


def add_coordinates(
    manager: CoordinatesStorage,
    connection: Connection,
    alpha_2: str,
    country_provider: CountryProvider,
) -> bool:
    """Получить у переданного поставщика и сохранить отсутствующие координаты."""

    found_coordinates = manager.get_country_coordinates(
        connection,
        [alpha_2],
        active_only=True,
    )
    if found_coordinates:
        return True

    try:
        coordinates = manager.get_api_coordinates(country_provider.get_data(alpha_2), alpha_2)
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


def _read_manual_coordinates() -> tuple[float, float, float, float, float, float] | None:
    """Прочитать шесть координат из консоли."""

    prompts = (
        "Введите latitude: ",
        "Введите longitude: ",
        "Введите south: ",
        "Введите north: ",
        "Введите west: ",
        "Введите east: ",
    )
    try:
        latitude, longitude, south, north, west, east = (
            float(input(prompt).strip().replace(",", ".")) for prompt in prompts
        )
    except ValueError:
        print("Координаты должны быть числами")
        return None

    return latitude, longitude, south, north, west, east


def _manual_coordinates_are_valid(
    coordinates: tuple[float, float, float, float, float, float],
) -> bool:
    """Проверить диапазоны и расположение центральной точки."""

    latitude, longitude, south, north, west, east = coordinates

    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        print("Центральная точка должна находиться в диапазонах latitude [-90, 90], longitude [-180, 180]")
        return False
    if not -90 <= south <= north <= 90:
        print("Границы широты должны удовлетворять условию -90 <= south <= north <= 90")
        return False
    if not -180 <= west <= east <= 180:
        print("Границы долготы должны удовлетворять условию -180 <= west <= east <= 180")
        return False
    if not south <= latitude <= north or not west <= longitude <= east:
        print("Центральная точка должна находиться внутри указанных границ")
        return False

    return True


def add_coordinates_manually(
    manager: CountryWorkflowStorage,
    connection: Connection,
) -> bool:
    """Проверить и сохранить координаты страны, введённые вручную."""

    alpha_2 = input("Введите alpha_2: ").strip().upper()
    try:
        found_countries = manager.get_countries(connection, [alpha_2])
    except (TypeError, ValueError):
        found_countries = []
    if not found_countries:
        print("Страна не найдена")
        return False
    alpha_2 = found_countries[0].alpha_2

    coordinates = _read_manual_coordinates()
    if coordinates is None or not _manual_coordinates_are_valid(coordinates):
        return False
    latitude, longitude, south, north, west, east = coordinates

    try:
        manager.add_country_coordinates_manually(
            connection,
            alpha_2,
            latitude,
            longitude,
            south,
            north,
            west,
            east,
        )
        connection.commit()
    except (psycopg2.Error, ValueError) as error:
        connection.rollback()
        print(f"Ошибка добавления координат страны: {error}")
        return False

    print(f"Координаты страны {alpha_2} добавлены")
    return True


def add_country(
    manager: CountryWorkflowStorage,
    connection: Connection,
    country_provider: CountryProvider,
) -> None:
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

    if not add_coordinates(manager, connection, country.alpha_2, country_provider):
        print("Координаты для страны не найдены")
        return

    try:
        manager.add_selected_country(connection, country.alpha_2)
        manager.clear_selected_aircrafts(connection)
        manager.add_selected_aircraft(connection)
        total = manager.count_selected_countries(connection)
        connection.commit()
    except psycopg2.Error as error:
        connection.rollback()
        print(f"Ошибка добавления страны: {error}")
        return

    print(f"Добавлена новая запись, общее количество наблюдаемых стран составило {total}")


def delete_selected_country(manager: CountryWorkflowStorage, connection: Connection) -> None:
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
        manager.clear_selected_aircrafts(connection)
        manager.add_selected_aircraft(connection)
        total = manager.count_selected_countries(connection)
        connection.commit()
    except psycopg2.Error as error:
        connection.rollback()
        print(f"Ошибка удаления страны {alpha_2} из справочника: {error}")
        return

    print(f"Страна {alpha_2} удалена, общее количество наблюдаемых стран составило {total}")


def clear_selected_countries(manager: CountryWorkflowStorage, connection: Connection) -> None:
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
        manager.clear_selected_aircrafts(connection)
        connection.commit()
    except psycopg2.Error as error:
        connection.rollback()
        print(f"Ошибка очистки справочника: {error}")
        return

    print("Список наблюдаемых стран очищен!")


def countries_menu(
    manager: CountryWorkflowStorage,
    connection: Connection,
    country_provider: CountryProvider,
) -> bool:
    """Показать меню справочника стран; вернуть True для выхода из программы."""

    while True:
        print("\nРабота со справочником стран:")
        print("1. Список анализируемых стран")
        print("2. Добавить страну")
        print("3. Удалить страну")
        print("4. Очистить справочник")
        print("5. Добавить координаты вручную")
        print("6. Вернуться")
        print("0. Выйти")

        choice = input("Выберите пункт меню: ").strip()
        if choice == "1":
            show_selected_countries(manager, connection)
        elif choice == "2":
            add_country(manager, connection, country_provider)
        elif choice == "3":
            delete_selected_country(manager, connection)
        elif choice == "4":
            clear_selected_countries(manager, connection)
        elif choice == "5":
            add_coordinates_manually(manager, connection)
        elif choice == "6":
            return False
        elif choice == "0":
            return True
        else:
            print("Неизвестный пункт меню")


def load_aircrafts(
    manager: AircraftStorage,
    connection: Connection,
    aircraft_provider: AircraftProvider,
) -> None:
    """Загрузить новый список самолётов и определить выбранные воздушные суда."""

    try:
        manager.clear_aircrafts(connection)
        _, aircrafts = aircraft_provider.get_data()
        manager.add_aircraft(connection, aircrafts)
        selected_count = manager.add_selected_aircraft(connection)
        connection.commit()
    except (APIError, psycopg2.Error, ValueError) as error:
        connection.rollback()
        print(f"Ошибка обновления данных о воздушных судах: {error}")
        return

    print(
        f"Загружено воздушных судов: {len(aircrafts)}. " f"В воздушном пространстве выбранных стран: {selected_count}."
    )


def _show_aeroplanes(
    aeroplanes: Sequence[dict[str, object]],
    count_label: str,
) -> None:
    """Показать переданный список воздушных судов в общей таблице."""

    rows: list[tuple[object, ...]] = []
    for item in aeroplanes:
        aircraft = item["aircraft"]
        if not isinstance(aircraft, AircraftState):
            continue
        rows.append(
            (
                item["alpha_2"],
                item["country_name"],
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
                aircraft.sensors,
                aircraft.geo_altitude,
                aircraft.squawk,
                aircraft.spi,
                aircraft.position_source,
            )
        )

    print(f"{count_label}: {len(rows)}")
    if not rows:
        return
    _print_table(
        (
            "alpha_2",
            "country_name",
            "icao24",
            "callsign",
            "origin_country",
            "time_position",
            "last_contact",
            "longitude",
            "latitude",
            "baro_altitude",
            "on_ground",
            "velocity",
            "true_track",
            "vertical_rate",
            "sensors",
            "geo_altitude",
            "squawk",
            "spi",
            "position_source",
        ),
        rows,
    )


def show_all_aeroplanes(manager: AircraftAnalytics, connection: Connection) -> None:
    """Показать все воздушные суда анализируемых стран."""

    _show_aeroplanes(
        manager.get_all_aeroplanes(connection),
        "Общее количество воздушных судов",
    )


def show_aeroplanes_with_higher_speed(manager: AircraftAnalytics, connection: Connection) -> None:
    """Показать самолёты со скоростью выше средней по своей стране."""

    _show_aeroplanes(
        manager.get_aeroplanes_with_higher_speed(connection),
        "Количество воздушных судов со скоростью выше средней",
    )


def show_aeroplanes_with_keyword(manager: AircraftAnalytics, connection: Connection) -> None:
    """Показать самолёты, позывной которых содержит заданные буквы и цифры."""

    keyword = input("Введите буквы и цифры позывного: ").strip()
    try:
        aeroplanes = manager.get_aeroplanes_with_keyword(connection, keyword)
    except (TypeError, ValueError) as error:
        print(f"Ошибка поиска воздушных судов: {error}")
        return

    _show_aeroplanes(
        aeroplanes,
        f"Количество воздушных судов, содержащих в позывном '{keyword}'",
    )


def show_countries_and_aeroplanes_count(manager: AircraftAnalytics, connection: Connection) -> None:
    """Показать анализируемые страны и количество самолётов в каждой."""

    countries = manager.get_countries_and_aeroplanes_count(connection)
    rows = [
        (
            country["alpha_2"],
            country["country_name"],
            country["aeroplanes_count"],
        )
        for country in countries
    ]
    print(f"Общее количество анализируемых стран: {len(rows)}")
    if not rows:
        return
    _print_table(
        ("alpha_2", "country_name", "aeroplanes_count"),
        rows,
    )


def show_avg_speed(manager: AircraftAnalytics, connection: Connection) -> None:
    """Показать среднюю скорость самолётов по анализируемым странам."""

    countries = manager.get_avg_speed(connection)
    rows = [
        (
            country["alpha_2"],
            country["country_name"],
            country["avg_speed"],
        )
        for country in countries
    ]
    if not rows:
        print("Данные о средней скорости отсутствуют")
        return
    _print_table(
        ("alpha_2", "country_name", "avg_speed"),
        rows,
    )


def aircrafts_menu(
    manager: AircraftWorkflowStorage,
    connection: Connection,
    aircraft_provider: AircraftProvider,
) -> bool:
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
            load_aircrafts(manager, connection, aircraft_provider)
        elif choice == "2":
            show_all_aeroplanes(manager, connection)
        elif choice == "3":
            show_countries_and_aeroplanes_count(manager, connection)
        elif choice == "4":
            show_avg_speed(manager, connection)
        elif choice == "5":
            show_aeroplanes_with_higher_speed(manager, connection)
        elif choice == "6":
            show_aeroplanes_with_keyword(manager, connection)
        elif choice == "7":
            return False
        elif choice == "0":
            return True
        else:
            print("Неизвестный пункт меню")


def run_console_menu(
    manager: ApplicationStorage,
    connection: Connection,
    country_provider: CountryProvider,
    aircraft_provider: AircraftProvider,
) -> None:
    """Отобразить главное меню и обрабатывать команды пользователя."""

    print("Данные о воздушных судах.")
    while True:
        print("\n Основное меню:")
        print("1. Анализируемые страны")
        print("2. Воздушные суда")
        print("0. Выйти")

        choice = input("Выберите пункт меню: ").strip()
        if choice == "1":
            if countries_menu(manager, connection, country_provider):
                return
        elif choice == "2":
            if aircrafts_menu(manager, connection, aircraft_provider):
                return
        elif choice == "0":
            return
        else:
            print("Неизвестный пункт меню")


def main() -> None:
    """Подготовить базу данных и запустить консольное меню."""

    manager = DBManager()
    country_provider: CountryProvider = NominatimAPI()
    aircraft_provider: AircraftProvider = OpenSkyAPI()
    connection = manager.connect()
    try:
        run_console_menu(manager, connection, country_provider, aircraft_provider)
    finally:
        connection.close()


if __name__ == "__main__":
    main()
