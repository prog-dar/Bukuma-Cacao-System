"""Non-blocking, ownership-aware service lifecycle and health probing.

Never terminate a process this control panel did not start. MySQL is always
stopped gracefully via mysqladmin; it is never force-killed.
"""
from __future__ import annotations

import os
import queue
import signal
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .model import Service

CREATE_FLAGS = ((getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
                | getattr(subprocess, 'CREATE_NO_WINDOW', 0)) if os.name == 'nt' else 0)


@dataclass
class Status:
    state: str
    pid: int | None = None
    note: str = ''


def normalized_probe_host(host: str) -> str:
    return '127.0.0.1' if host in ('0.0.0.0', '::', 'localhost', '') else host


def port_open(host: str, port: int | None, timeout: float = .25) -> bool:
    if not port:
        return False
    try:
        with socket.create_connection((normalized_probe_host(host), int(port)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def web_health(host: str, port: int | None, path: str, timeout: float = .65) -> tuple[bool, str]:
    if not port or not path:
        return False, 'No HTTP health route'
    host = normalized_probe_host(host)
    try:
        with urllib.request.urlopen(f'http://{host}:{port}{path}', timeout=timeout) as response:
            return 200 <= response.status < 400, f'HTTP {response.status}'
    except urllib.error.HTTPError as exc:
        return False, f'HTTP {exc.code}'
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return False, type(exc).__name__


class ServiceManager:
    def __init__(self, services: list[Service], events: queue.Queue):
        self.services = {s.id: s for s in services}
        self.events = events
        self.processes: dict[str, subprocess.Popen] = {}
        self.intentional_stops: set[str] = set()
        self.failed: set[str] = set()
        self.statuses: dict[str, Status] = {}
        self.lock = threading.RLock()
        self.busy: set[str] = set()
        self.auxiliary: dict[str, subprocess.Popen] = {}

    def emit(self, event: str, *data):
        self.events.put((event, *data))

    def log(self, ident: str, message: str):
        self.emit('log', ident, str(message).rstrip('\n'))

    def async_action(self, operation: str, ident: str | None = None, on_done: str = ''):
        threading.Thread(target=self._action_worker, args=(operation, ident, on_done), daemon=True).start()

    def _action_worker(self, operation: str, ident: str | None, on_done: str):
        try:
            if ident is None:
                if operation == 'start':
                    for service in self.services.values():
                        self.start_service(service.id)
                elif operation == 'stop':
                    for service in reversed(list(self.services.values())):
                        self.stop_service(service.id)
                elif operation == 'restart':
                    for service in reversed(list(self.services.values())):
                        self.stop_service(service.id)
                    for service in self.services.values():
                        self.start_service(service.id)
            else:
                if operation == 'start':
                    self.start_service(ident)
                elif operation == 'stop':
                    self.stop_service(ident)
                elif operation == 'restart':
                    # Stop is synchronous, but stopping an unowned process is prohibited.
                    if self.stop_service(ident):
                        self.start_service(ident)
        except Exception as exc:
            self.log('panel', f'{operation} action failed: {type(exc).__name__}: {exc}')
        finally:
            if on_done:
                self.emit('action_done', on_done)
            self.emit('refresh')

    def start_service(self, ident: str) -> bool:
        service = self.services[ident]
        with self.lock:
            existing = self.processes.get(ident)
            if existing and existing.poll() is None:
                self.log(ident, f'Already running (PID {existing.pid}); duplicate startup prevented.')
                return True
            if ident in self.busy:
                self.log(ident, 'Another operation is already in progress.')
                return False
            self.busy.add(ident)
        try:
            if service.port and port_open(service.host, service.port):
                self.log(ident, f'{service.host}:{service.port} already accepts connections. Not starting a duplicate or killing its owner.')
                return service.kind == 'mysql'  # Existing XAMPP database satisfies dependency.
            for dep in service.dependencies:
                dependency = self.services.get(dep)
                if dependency and not self.dependency_healthy(dependency):
                    if dependency.command:
                        self.log(ident, f'Starting prerequisite: {dependency.name}')
                        if not self.start_service(dep):
                            self.log(ident, f'Blocked: prerequisite {dependency.name} did not start.')
                            return False
                    else:
                        self.log(ident, f'Blocked: {dependency.name} is unavailable. Start it in XAMPP, then retry.')
                        return False
                    # Wait only in worker thread, never block GUI.
                    for _ in range(30):
                        if self.dependency_healthy(dependency):
                            break
                        time.sleep(.35)
                    if not self.dependency_healthy(dependency):
                        self.log(ident, f'Blocked: {dependency.name} did not become ready.')
                        return False
            if not service.command:
                self.log(ident, 'No verified executable command was discovered. Use your existing tool (e.g. XAMPP).')
                return False
            exe = service.command[0]
            if not Path(exe).exists() and not shutil_which(exe):
                self.log(ident, f'Executable not found: {exe}')
                return False
            env = os.environ.copy()
            env.update(service.env)
            env['PYTHONUNBUFFERED'] = '1'
            flags: dict = {'creationflags': CREATE_FLAGS} if os.name == 'nt' else {'start_new_session': True}
            process = subprocess.Popen(service.command, cwd=str(service.cwd), env=env,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace',
                                       bufsize=1, **flags)
            with self.lock:
                self.processes[ident] = process
                self.intentional_stops.discard(ident)
                self.failed.discard(ident)
            self.log(ident, f'Launching {service.name}; PID {process.pid}; working directory: {service.cwd}')
            threading.Thread(target=self._capture_output, args=(ident, process), daemon=True).start()
            self.emit('refresh')
            if service.kind == 'mysql':
                # Unlike a successful Popen(), an open TCP port confirms readiness.
                # Keep the Tkinter UI responsive; this runs in an action worker.
                for _ in range(60):
                    if port_open(service.host, service.port, timeout=.15):
                        self.log(ident, f'MySQL now accepts connections at {service.host}:{service.port}.')
                        return True
                    exit_code = process.poll()
                    if exit_code is not None:
                        with self.lock:
                            self.failed.add(ident)
                        self.log(ident, f'MySQL exited before becoming ready (exit {exit_code}). '
                                        'Read Live Logs / XAMPP mysql_error.log; no database files were changed.')
                        return False
                    time.sleep(.1)
                self.log(ident, 'MySQL is not accepting TCP connections yet. Check Live Logs and XAMPP configuration; no second server was started.')
                return False
            return True
        except (OSError, ValueError) as exc:
            self.log(ident, f'Start failed: {type(exc).__name__}: {exc}')
            self.failed.add(ident)
            return False
        finally:
            with self.lock:
                self.busy.discard(ident)

    def dependency_healthy(self, service: Service) -> bool:
        if service.kind == 'mysql':
            return port_open(service.host, service.port)
        with self.lock:
            proc = self.processes.get(service.id)
        return bool(proc and proc.poll() is None) or bool(service.port and port_open(service.host, service.port))

    def _capture_output(self, ident: str, process: subprocess.Popen):
        try:
            if process.stdout:
                with process.stdout:
                    for line in process.stdout:
                        self.log(ident, line)
            code = process.wait()
            with self.lock:
                expected = ident in self.intentional_stops
                if not expected and self.processes.get(ident) is process:
                    self.failed.add(ident)
            if expected:
                self.log(ident, f'Stopped (exit code {code}).')
            else:
                self.log(ident, f'Process exited unexpectedly (exit code {code}). Check log above.')
        except (OSError, ValueError) as exc:
            self.log(ident, f'Log reader stopped: {exc}')
        finally:
            self.emit('refresh')

    def stop_service(self, ident: str) -> bool:
        service = self.services[ident]
        with self.lock:
            p = self.processes.get(ident)
            if ident in self.busy:
                self.log(ident, 'Another operation is already in progress.')
                return False
            if not p or p.poll() is not None:
                self.log(ident, 'No running service owned by this panel. External processes cannot be stopped here.')
                return True if not p or p.poll() is not None else False
            self.busy.add(ident)
            self.intentional_stops.add(ident)
        try:
            self.log(ident, f'Stopping managed process PID {p.pid}...')
            if service.kind == 'mysql':
                return self._stop_mysql_gracefully(service, p)
            return self._stop_owned_process(ident, p)
        finally:
            with self.lock:
                self.busy.discard(ident)
            self.emit('refresh')

    def _stop_mysql_gracefully(self, service: Service, p: subprocess.Popen) -> bool:
        # Killing mysqld can corrupt tables. Never use taskkill for it.
        if not service.mysql_admin or not service.mysql_admin.is_file():
            self.log(service.id, 'Cannot stop MySQL safely: mysqladmin.exe was not found. Stop it using XAMPP after closing the web app.')
            self.intentional_stops.discard(service.id)
            return False
        env = os.environ.copy()
        env['MYSQL_PWD'] = service.env.get('DB_PASS', '')
        args = [str(service.mysql_admin), '--protocol=tcp', '-h', normalized_probe_host(service.host),
                '-P', str(service.port or 3306), '-u', service.env.get('DB_USER', 'root'), 'shutdown']
        try:
            result = subprocess.run(args, cwd=str(service.cwd), env=env, capture_output=True,
                                    text=True, encoding='utf-8', errors='replace', timeout=8,
                                    creationflags=CREATE_FLAGS if os.name == 'nt' else 0)
            if result.returncode != 0:
                self.log(service.id, f'Graceful MySQL shutdown failed: {(result.stderr or result.stdout).strip()[:450]}')
                self.intentional_stops.discard(service.id)
                return False
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.log(service.id, 'MySQL shutdown was accepted, but the process is still running. Check XAMPP.')
                self.intentional_stops.discard(service.id)
                return False
            return True
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.log(service.id, f'Graceful MySQL shutdown unavailable: {exc}')
            self.intentional_stops.discard(service.id)
            return False

    def _stop_owned_process(self, ident: str, p: subprocess.Popen) -> bool:
        try:
            if os.name == 'nt':
                # /T includes child processes, /F is only used for *our* web/dev process.
                result = subprocess.run(['taskkill', '/PID', str(p.pid), '/T', '/F'],
                                        capture_output=True, text=True, timeout=10,
                                        creationflags=CREATE_FLAGS)
                if result.returncode and p.poll() is None:
                    self.log(ident, f'Windows taskkill failed: {result.stderr.strip()[:300]}')
                    return False
            else:
                os.killpg(p.pid, signal.SIGTERM)
                try:
                    p.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    os.killpg(p.pid, signal.SIGKILL)
            p.wait(timeout=5)
            return True
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.log(ident, f'Stop failed: {type(exc).__name__}: {exc}')
            return False

    def status(self, service: Service) -> Status:
        with self.lock:
            p = self.processes.get(service.id)
            busy = service.id in self.busy
            was_failed = service.id in self.failed
        if p and p.poll() is None:
            if busy:
                return Status('Starting / stopping', p.pid)
            if service.port and not port_open(service.host, service.port):
                return Status('Starting', p.pid, 'Waiting for local port')
            if service.health_path and service.kind == 'flask':
                ok, note = web_health(service.host, service.port, service.health_path)
                return Status('Running' if ok else 'Degraded', p.pid, note)
            return Status('Running', p.pid)
        if service.port and port_open(service.host, service.port):
            if service.kind == 'flask':
                ok, note = web_health(service.host, service.port, service.health_path)
                return Status('External' if ok else 'Port occupied', None, note)
            return Status('External', None, 'Server is already listening; not owned by control panel')
        if was_failed:
            note = ('The server process exited. Check Live Logs or XAMPP MySQL error log.'
                    if service.kind == 'mysql' else 'Process exited; see Live Logs.')
            return Status('Failed', None, note)
        if not service.command:
            return Status('Unavailable', None, 'No safe start command discovered')
        return Status('Stopped')

    def owned_running(self) -> list[str]:
        with self.lock:
            return [sid for sid, p in self.processes.items() if p.poll() is None]

    def run_maintenance(self, name: str, command: list[str], cwd: Path, env_overrides: dict[str, str] | None = None):
        """A confirmed user operation, never run automatically on startup."""
        threading.Thread(target=self._maintenance_worker, args=(name, command, cwd, env_overrides), daemon=True).start()

    def _maintenance_worker(self, name: str, command: list[str], cwd: Path, env_overrides: dict[str, str] | None):
        self.emit('log', 'panel', f'Running requested task: {name}')
        flags = {'creationflags': CREATE_FLAGS} if os.name == 'nt' else {'start_new_session': True}
        try:
            task_env = os.environ.copy()
            task_env.update(env_overrides or {})
            p = subprocess.Popen(command, cwd=str(cwd), env=task_env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, encoding='utf-8', errors='replace', bufsize=1, **flags)
            with self.lock:
                self.auxiliary[name] = p
            if p.stdout:
                for line in p.stdout:
                    self.log('task', line)
            code = p.wait()
            self.log('panel', f'{name}: {"completed" if code == 0 else "failed"} (exit code {code})')
        except OSError as exc:
            self.log('panel', f'{name} could not start: {exc}')
        finally:
            with self.lock:
                self.auxiliary.pop(name, None)
            self.emit('refresh')

    def has_activity(self) -> bool:
        with self.lock:
            return bool(self.busy) or any(p.poll() is None for p in self.auxiliary.values())

    def auxiliary_running(self) -> bool:
        with self.lock:
            return any(p.poll() is None for p in self.auxiliary.values())


def shutil_which(binary: str) -> str | None:
    import shutil
    return shutil.which(binary)
