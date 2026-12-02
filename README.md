# Замер скорости скачивания

Консольное тестовое задание на Python. Скрипт измеряет скорость скачивания по прямому HTTP- или HTTPS-адресу файла.

## Запуск

Понадобится Python 3.10 или новее. Используется стандартная библиотека Python. Команда измерения станет доступна после реализации скрипта.

```bash
git clone https://github.com/FerrPOINT/download-speed-check.git
cd download-speed-check
python download_speed.py "https://raw.githubusercontent.com/FerrPOINT/download-speed-check/a89381493cfe77c8a02a139052041f5f4eb6aae7/docs/original-specification.md"
```

В примере скачивается фиксированная версия исходного ТЗ. Ожидаемый общий объём за десять запросов — 11 310 байт. Для замера скорости подставьте прямой URL большого файла. Если сервер перенаправляет запрос, укажите конечный URL.

Скрипт выводит среднее время запроса в секундах, общий объём тел ответов в байтах и скорость в Мбит/с (1 Мбит/с = 1 000 000 бит/с).

## Документация

- [Исходное ТЗ](docs/original-specification.md)
- [Требования и критерии приёмки](docs/requirements.md)
- [Архитектура](docs/architecture.md)
- [Роадмап](docs/roadmap.md)
- [Сценарии приёмки](docs/test-cases.md)
- [Текущая стадия](docs/current-stage.md)
