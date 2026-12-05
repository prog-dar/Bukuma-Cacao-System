import http.server
import os
import queue
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from bukuma_control_center.model import Service
from bukuma_control_center.runtime import ServiceManager, port_open, web_health
from bukuma_control_center.dependencies import requirements


class RuntimeTests(unittest.TestCase):
    def test_port_checks_and_conflict(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            sock.listen()
            port = sock.getsockname()[1]
            self.assertTrue(port_open('127.0.0.1', port))
            with tempfile.TemporaryDirectory() as root:
                s = Service('server','Server','flask',Path(root), [sys.executable, '-c', 'print("should not launch")'], port=port)
                manager = ServiceManager([s], queue.Queue())
                self.assertFalse(manager.start_service('server'))
                self.assertFalse(manager.owned_running())

    def test_lifecycle_logs_and_shutdown(self):
        with tempfile.TemporaryDirectory() as root:
            s = Service('server','Server','flask',Path(root),
                        [sys.executable, '-u', '-c', 'import time;print("LIVE TEST LOG",flush=True);time.sleep(60)'])
            events = queue.Queue()
            manager = ServiceManager([s], events)
            self.assertTrue(manager.start_service('server'))
            self.assertEqual(manager.status(s).state, 'Running')
            self.assertTrue(manager.stop_service('server'))
            self.assertEqual(manager.owned_running(), [])
            text = []
            while not events.empty():
                message = events.get_nowait()
                if message[0] == 'log':
                    text.append(message[2])
            self.assertTrue(any('Launching' in item for item in text))

    def test_external_process_never_stopped(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            sock.listen()
            port = sock.getsockname()[1]
            s = Service('database','Database','mysql',Path('.'),port=port)
            manager = ServiceManager([s], queue.Queue())
            self.assertEqual(manager.status(s).state, 'External')
            self.assertTrue(manager.stop_service('database'))
            self.assertTrue(port_open('127.0.0.1', port))

    def test_requirements_reader(self):
        with tempfile.TemporaryDirectory() as root:
            p = Path(root) / 'requirements.txt'
            p.write_text('#comment\nFlask>=3,<4\nqrcode[pil]>=7.4,<9\n')
            self.assertEqual(requirements(p), [('Flask','>=3,<4'),('qrcode','>=7.4,<9')])

    def test_http_health_status(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(503 if self.path == '/fail' else 200)
                self.end_headers()
            def log_message(self, *args):
                pass
        httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            port = httpd.server_port
            self.assertEqual(web_health('127.0.0.1', port, '/health'), (True,'HTTP 200'))
            self.assertEqual(web_health('127.0.0.1', port, '/fail'), (False,'HTTP 503'))
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == '__main__':
    unittest.main()
