import argparse
import sys
import time
from http.client import HTTPException, IncompleteRead
from ssl import SSLCertVerificationError
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener


REQUEST_COUNT = 10
CHUNK_SIZE = 64 * 1024
TIMEOUT = 10


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def resource_url(value):
    try:
        parts = urlsplit(value)
        valid = parts.scheme in {"http", "https"} and parts.hostname and parts.port != 0
    except ValueError:
        valid = False
    if not valid:
        raise argparse.ArgumentTypeError("укажите абсолютный HTTP- или HTTPS-адрес с допустимым портом")
    return value


def download(opener, url):
    started = time.perf_counter()
    with opener.open(url, timeout=TIMEOUT) as response:
        # Sized reads can reach EOF early without raising for a known body size.
        expected = response.length
        received = 0
        while chunk := response.read(CHUNK_SIZE):
            received += len(chunk)
        if expected is not None and received < expected:
            raise IncompleteRead(b"", expected - received)
        return received, time.perf_counter() - started


def describe_error(error):
    if isinstance(error, HTTPError):
        with error:
            return f"HTTP {error.code}"
    if isinstance(error, URLError):
        error = error.reason
    if isinstance(error, TimeoutError):
        return "таймаут"
    if isinstance(error, SSLCertVerificationError):
        return "ошибка проверки сертификата TLS"
    if isinstance(error, IncompleteRead):
        return "ответ оборвался до конца тела"
    if isinstance(error, ConnectionError):
        return "ошибка соединения"
    return "ошибка загрузки: " + " ".join(str(error).split())


def calculate_metrics(total_bytes, total_seconds):
    average_seconds = total_seconds / REQUEST_COUNT
    speed_mbps = total_bytes * 8 / total_seconds / 1_000_000
    return average_seconds, speed_mbps


def main():
    parser = argparse.ArgumentParser(description="Измерить скорость скачивания по прямому URL.")
    parser.add_argument("url", metavar="URL", type=resource_url, help="HTTP- или HTTPS-адрес файла")
    url = parser.parse_args().url

    opener = build_opener(NoRedirect())
    total_bytes = 0
    total_seconds = 0.0
    for number in range(1, REQUEST_COUNT + 1):
        try:
            received, seconds = download(opener, url)
        except (OSError, HTTPException, ValueError) as error:
            print(f"Запрос {number}/{REQUEST_COUNT}: {describe_error(error)}", file=sys.stderr)
            return 1
        total_bytes += received
        total_seconds += seconds

    average_seconds, speed_mbps = calculate_metrics(total_bytes, total_seconds)
    print(f"Среднее время запроса: {average_seconds:.3f} с")
    print(f"Общий объём: {total_bytes} байт")
    print(f"Скорость скачивания: {speed_mbps:.3f} Мбит/с")
    return 0


if __name__ == "__main__":
    sys.exit(main())
