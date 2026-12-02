import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from download_speed import calculate_metrics


SCRIPT = Path(__file__).resolve().parents[1] / "download_speed.py"
METRICS = re.compile(
    r"Среднее время запроса: ([0-9]+\.[0-9]{3}) с\n"
    r"Общий объём: ([0-9]+) байт\n"
    r"Скорость скачивания: ([0-9]+\.[0-9]{3}) Мбит/с\n"
)


@contextmanager
def serve(respond):
    requests = []
    stopping = threading.Event()
    request_lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            with request_lock:
                requests.append((self.command, self.path, time.perf_counter()))
                number = len(requests)
            respond(self, number, stopping)

        def log_message(self, format, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests
        finally:
            stopping.set()
            server.shutdown()
            worker.join()


def send_headers(handler, status=200, headers=None):
    handler.send_response(status)
    handler.send_header("Connection", "close")
    for name, value in (headers or {}).items():
        handler.send_header(name, str(value))
    handler.end_headers()


def send_body(handler, body=b"", status=200):
    send_headers(handler, status, {"Content-Length": len(body)})
    handler.wfile.write(body)


def run_cli(*arguments, cwd=None):
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["no_proxy"] = "127.0.0.1"
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *arguments],
        cwd=cwd,
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=20,
    )


class DownloadSpeedTests(unittest.TestCase):
    def assert_metrics(self, result, volume):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        match = METRICS.fullmatch(result.stdout)
        self.assertIsNotNone(match, result.stdout)
        average, downloaded, speed = match.groups()
        self.assertEqual(int(downloaded), volume)
        return float(average), float(speed)

    def assert_failed_request(self, result, number, detail):
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        lines = result.stderr.splitlines()
        self.assertEqual(len(lines), 1, result.stderr)
        self.assertTrue(lines[0].startswith(f"Запрос {number}/10: "), lines[0])
        self.assertIn(detail, lines[0])

    def test_sequential_requests_measure_headers_and_full_body(self):
        payload = b"x" * 524_288
        releases = []

        def respond(handler, number, stopping):
            time.sleep(0.1)
            send_headers(handler, headers={"Content-Length": len(payload)})
            handler.wfile.write(payload[:1024])
            time.sleep(0.1)
            releases.append(time.perf_counter())
            handler.wfile.write(payload[1024:])

        with serve(respond) as (url, requests):
            start = time.perf_counter()
            result = run_cli(url + "/payload?sample=1")
            duration = time.perf_counter() - start

        self.assertEqual([(method, path) for method, path, _ in requests], [("GET", "/payload?sample=1")] * 10)
        self.assertEqual(len(releases), 10)
        for (_, _, requested), release in zip(requests[1:], releases):
            self.assertGreaterEqual(requested, release)

        average, speed = self.assert_metrics(result, 5_242_880)
        rounding = 0.0005
        self.assertGreaterEqual(average, 0.2 - rounding)
        self.assertLessEqual(average, duration / 10 + rounding)
        self.assertGreater(speed, 0)
        numerator = 5_242_880 * 8 / (10 * 1_000_000)
        self.assertGreaterEqual(speed, numerator / (average + rounding) - rounding)
        self.assertLessEqual(speed, numerator / (average - rounding) + rounding)

    def test_metrics_use_total_time(self):
        sizes = [400_000] * 5 + [600_000] * 5
        durations = [0.1] * 5 + [0.3] * 5
        average, speed = calculate_metrics(sum(sizes), sum(durations))
        self.assertAlmostEqual(average, 0.2)
        self.assertAlmostEqual(speed, 20)

    def test_http_errors_stop_at_the_failed_request(self):
        for failed, status in [(1, 404), (3, 503)]:
            with self.subTest(status=status):
                def respond(handler, number, stopping):
                    send_body(handler, b"example", status if number == failed else 200)

                with serve(respond) as (url, requests):
                    result = run_cli(url)
                self.assertEqual(result.stderr, f"Запрос {failed}/10: HTTP {status}\n")
                self.assert_failed_request(result, failed, f"HTTP {status}")
                self.assertEqual(len(requests), failed)

    def test_arguments_and_help(self):
        with serve(lambda handler, number, stopping: send_body(handler)) as (url, requests):
            for args in [(), (url, url), ("https://",), ("http://127.0.0.1:65536/",), ("file:///example",)]:
                with self.subTest(args=args):
                    result = run_cli(*args)
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(result.stdout, "")
                    self.assertTrue(result.stderr)
            help_result = run_cli("--help")
        self.assertEqual(help_result.returncode, 0)
        self.assertEqual(help_result.stderr, "")
        self.assertIn("Измерить скорость скачивания по прямому URL.", help_result.stdout)
        self.assertIn("URL", help_result.stdout)
        self.assertEqual(requests, [])

    def test_chunked_and_close_delimited_bodies(self):
        payload = b"x" * 1024
        for chunked in [False, True]:
            with self.subTest(chunked=chunked):
                def respond(handler, number, stopping):
                    if chunked:
                        send_headers(handler, headers={"Transfer-Encoding": "chunked"})
                        handler.wfile.write(b"400\r\n" + payload + b"\r\n0\r\n\r\n")
                    else:
                        send_headers(handler)
                        handler.wfile.write(payload)

                with serve(respond) as (url, requests):
                    result = run_cli(url)
                self.assert_metrics(result, 10_240)
                self.assertEqual(len(requests), 10)

    def test_empty_responses_report_zero_speed(self):
        for status in [200, 204]:
            with self.subTest(status=status):
                def respond(handler, number, stopping):
                    if status == 204:
                        send_headers(handler, 204)
                    else:
                        send_body(handler)

                with serve(respond) as (url, requests):
                    result = run_cli(url)
                _, speed = self.assert_metrics(result, 0)
                self.assertEqual(speed, 0)
                self.assertEqual(len(requests), 10)

    def test_truncated_bodies_stop_the_series(self):
        for chunked in [False, True]:
            with self.subTest(chunked=chunked):
                def respond(handler, number, stopping):
                    if number < 3:
                        send_body(handler, b"complete")
                    elif chunked:
                        send_headers(handler, headers={"Transfer-Encoding": "chunked"})
                        handler.wfile.write(b"5\r\nshort\r\n")
                    else:
                        send_headers(handler, headers={"Content-Length": 32})
                        handler.wfile.write(b"short")

                with serve(respond) as (url, requests):
                    result = run_cli(url)
                self.assert_failed_request(result, 3, "ответ оборвался")
                self.assertEqual(len(requests), 3)

    def test_refused_connection(self):
        with socket.socket() as unused:
            unused.bind(("127.0.0.1", 0))
            result = run_cli(f"http://127.0.0.1:{unused.getsockname()[1]}/")
        self.assert_failed_request(result, 1, "ошибка соединения")

    def test_timeouts_waiting_for_headers_and_body(self):
        for body_started in [False, True]:
            with self.subTest(body_started=body_started):
                def respond(handler, number, stopping):
                    if body_started:
                        send_headers(handler, headers={"Content-Length": 10})
                        handler.wfile.write(b"x")
                    stopping.wait(12)

                with serve(respond) as (url, requests):
                    result = run_cli(url)
                self.assert_failed_request(result, 1, "таймаут")
                self.assertEqual(len(requests), 1)

    def test_redirect_is_not_followed(self):
        def respond(handler, number, stopping):
            send_headers(handler, 302, {"Location": "/destination", "Content-Length": 0})

        with serve(respond) as (url, requests):
            result = run_cli(url + "/start")
        self.assert_failed_request(result, 1, "HTTP 302")
        self.assertEqual([(method, path) for method, path, _ in requests], [("GET", "/start")])

    def test_large_bodies_do_not_create_output_files(self):
        part = b"x" * (64 * 1024)

        def respond(handler, number, stopping):
            send_headers(handler, headers={"Content-Length": len(part) * 128})
            for _ in range(128):
                handler.wfile.write(part)

        with tempfile.TemporaryDirectory() as working_directory:
            with serve(respond) as (url, requests):
                result = run_cli(url, cwd=working_directory)
            self.assertEqual(list(Path(working_directory).iterdir()), [])
        self.assert_metrics(result, 83_886_080)
        self.assertEqual(len(requests), 10)
