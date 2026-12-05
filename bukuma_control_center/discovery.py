"""Read-only project discovery; never import/execute scanned application code."""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import sys
from pathlib import Path

from .model import ProjectMap, Service

EXCLUDED = {'.git', '.venv', 'venv', 'node_modules', '__pycache__', '.pytest_cache',
            'dist', 'build', '.next', '.idea', '.vscode', 'instance', 'static', 'templates'}
ALLOWED_CONFIG = {'XAMPP_DIR', 'DB_HOST', 'DB_PORT', 'DB_NAME', 'DB_USER', 'DB_PASS',
                  'FLASK_HOST', 'FLASK_PORT', 'PORT', 'MYSQL_PORT', 'MYSQL_HOST'}
BATCH_SET = re.compile(r'^\s*@?set\s+"?([A-Za-z_][A-Za-z_0-9]*)=(.*?)"?\s*$', re.I)


def iter_sources(root: Path, max_depth: int = 4):
    """Traverse shallow project files; skip huge/generated directories."""
    root = root.resolve()
    for current, dirs, files in os.walk(root):
        current_path = Path(current)
        depth = len(current_path.relative_to(root).parts)
        dirs[:] = sorted(d for d in dirs if d.lower() not in EXCLUDED and not d.startswith('.')) if depth < max_depth else []
        for filename in sorted(files):
            file = current_path / filename
            if file.is_symlink():
                continue
            yield file


def read_text(path: Path, limit: int = 512_000) -> str:
    try:
        if path.stat().st_size > limit:
            return ''
        return path.read_text(encoding='utf-8-sig', errors='replace')
    except OSError:
        return ''


def load_configuration(root: Path) -> tuple[dict[str, str], list[str]]:
    """Parse simple assignments, without calling BAT files or evaluating secrets."""
    found: dict[str, str] = {}
    files: list[str] = []
    for name in ('db_config.bat', 'control_panel.bat', '.env', '.env.local'):
        path = root / name
        if not path.is_file():
            continue
        files.append(name)
        for line in read_text(path).splitlines():
            if name.endswith('.bat'):
                m = BATCH_SET.match(line)
                if not m:
                    continue
                k, v = m.group(1).upper(), m.group(2).strip().strip('"')
            else:
                if '=' not in line or line.lstrip().startswith('#'):
                    continue
                k, v = line.split('=', 1)
                k, v = k.strip().upper(), v.strip().strip('"').strip("'")
            if k not in ALLOWED_CONFIG or '%' in v or '$' in v:
                continue
            # dedicated config and .env override legacy control_panel.bat.
            if name == 'control_panel.bat' and (root / 'db_config.bat').exists():
                continue
            found[k] = v
    # Shell-provided configuration wins. Do not print secrets in logs/UI.
    for k in ALLOWED_CONFIG:
        if k in os.environ:
            found[k] = os.environ[k]
    return found, files


def is_flask_source(path: Path) -> tuple[bool, bool]:
    text = read_text(path)
    if not text:
        return False, False
    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError:
        return False, False
    flask = False
    health = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'Flask':
            flask = True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'route':
            if node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == '/health':
                health = True
    return flask, health


def select_python(path: Path) -> str:
    venv = path / '.venv'
    candidates = ([venv / 'Scripts' / 'python.exe', venv / 'bin' / 'python'])
    for entry in candidates:
        if entry.is_file():
            return str(entry)
    current = Path(sys.executable)
    if current.name.lower() == 'pythonw.exe' and (current.parent / 'python.exe').is_file():
        return str(current.parent / 'python.exe')
    return str(current)


def int_port(value: str | int | None, default: int) -> int:
    try:
        port = int(value)
        return port if 1 <= port <= 65535 else default
    except (TypeError, ValueError):
        return default


def flask_values(path: Path, cfg: dict[str, str]) -> tuple[str, int]:
    text = read_text(path)
    host_default = re.search(r'os\.getenv\(\s*[\'\"]FLASK_HOST[\'\"]\s*,\s*[\'\"]([^\'\"]+)', text)
    port_default = re.search(r'os\.getenv\(\s*[\'\"]FLASK_PORT[\'\"]\s*,\s*[\'\"](\d+)', text)
    host = cfg.get('FLASK_HOST') or (host_default.group(1) if host_default else '127.0.0.1')
    port = int_port(cfg.get('FLASK_PORT') or cfg.get('PORT'), int(port_default.group(1)) if port_default else 5000)
    return host, port


def read_package_manifest(path: Path) -> dict:
    try:
        data = json.loads(read_text(path))
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def mysql_paths(cfg: dict[str, str]) -> tuple[Path | None, Path | None, Path | None, Path | None]:
    # Never assume XAMPP is installed. Check actual files on this host.
    possible = []
    if cfg.get('XAMPP_DIR'):
        possible.append(Path(cfg['XAMPP_DIR']))
    if os.name == 'nt':
        possible.extend([Path('C:/xampp'), Path('D:/xampp'), Path('C:/Program Files/xampp')])
    for base in possible:
        exe = base / 'mysql' / 'bin' / 'mysqld.exe'
        ini = next((p for p in (base / 'mysql' / 'bin' / 'my.ini', base / 'mysql' / 'my.ini') if p.is_file()), None)
        admin = base / 'mysql' / 'bin' / 'mysqladmin.exe'
        control = base / 'xampp-control.exe'
        if exe.is_file() and ini:
            return exe, ini, admin if admin.is_file() else None, control if control.is_file() else None
    return None, None, None, None


def discover_project(root: Path) -> ProjectMap:
    root = root.expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f'Project directory does not exist: {root}')
    cfg, config_files = load_configuration(root)
    files = list(iter_sources(root))
    sources = sorted([p for p in files if p.name.lower() in {'app.py', 'main.py', 'server.py', 'wsgi.py', 'manage.py'}])
    packages = sorted([p for p in files if p.name == 'package.json'])
    requirements = sorted([p for p in files if p.name == 'requirements.txt'])
    services: list[Service] = []
    components: list[str] = []
    warnings: list[str] = []
    flask_apps: list[tuple[Path, bool]] = []
    mysql_needed = False

    for path in sources:
        has_flask, health = is_flask_source(path)
        text = read_text(path)
        if has_flask:
            flask_apps.append((path, health))
            if re.search(r'\bpymysql\b|mysql\.connector|mysql\+pymysql', text, re.I):
                mysql_needed = True
        elif path.name == 'manage.py' and 'django' in text.lower():
            components.append(f'Django configuration: {path.relative_to(root)} (management commands detected)')
        elif 'FastAPI(' in text:
            components.append(f'FastAPI application: {path.relative_to(root)} (server entry command not verified)')
    if cfg.get('DB_NAME') or cfg.get('DB_HOST'):
        mysql_needed = mysql_needed or bool(flask_apps)
    for p in requirements:
        contents = read_text(p)
        if re.search(r'\bPyMySQL\b|mysql-connector|mysqlclient', contents, re.I):
            mysql_needed = True

    if mysql_needed:
        exe, ini, admin, control = mysql_paths(cfg)
        port = int_port(cfg.get('DB_PORT') or cfg.get('MYSQL_PORT'), 3306)
        host = cfg.get('DB_HOST') or cfg.get('MYSQL_HOST') or '127.0.0.1'
        # Managed start only when actual local mysqld and config were verified.
        cmd = [str(exe), f'--defaults-file={ini}', '--standalone', '--console'] if exe and ini and admin else []
        mysql_cwd = exe.parent if exe else root
        services.append(Service('database', 'MariaDB / MySQL', 'mysql', mysql_cwd, command=cmd,
                                env=cfg.copy(), host=host, port=port, source=str(ini) if ini else 'Database references in Python/config',
                                mysql_admin=admin, managed=bool(cmd),
                                notes=('XAMPP executable verified; may start/stop database managed by this panel.'
                                       if cmd else 'Database is external or XAMPP is not located; start via your existing XAMPP control panel.')))
        components.append(f'Database: {cfg.get("DB_NAME", "name not specified")} via PyMySQL/MySQL ({host}:{port})')
        if not cmd:
            warnings.append('MySQL is required, but a verified XAMPP mysqld + my.ini + mysqladmin set was not found. Database controls will be read-only.')
        if ini:
            m = re.search(r'^\s*port\s*=\s*(\d+)', read_text(ini), flags=re.M | re.I)
            if m and int(m.group(1)) != port:
                warnings.append(f'MySQL config port {m.group(1)} differs from DB_PORT {port}; verify XAMPP and existing project settings before launch.')

    for i, (path, health) in enumerate(flask_apps, 1):
        root_for_app = path.parent
        app_cfg = cfg.copy()
        if root_for_app != root:
            local, _ = load_configuration(root_for_app)
            app_cfg.update(local)
        host, port = flask_values(path, app_cfg)
        req = next((p for p in (root_for_app / 'requirements.txt', root / 'requirements.txt') if p.is_file()), None)
        ident = f'flask_{i}'
        deps = ['database'] if mysql_needed else []
        services.append(Service(ident, f'Flask website · {path.parent.name}', 'flask', root_for_app,
                                command=[select_python(root_for_app), '-u', path.name], env=app_cfg,
                                host=host, port=port, health_path='/health' if health else '/',
                                dependencies=deps, source=str(path.relative_to(root)), requirements=req,
                                notes='Jinja templates and HTML/CSS/JS are served by Flask; they do not require another server.'))
        templates = root_for_app / 'templates'
        static = root_for_app / 'static'
        if templates.is_dir():
            components.append(f'Frontend: {len(list(templates.glob("*.html")))} Jinja templates (inside Flask)')
        if static.is_dir():
            components.append('Static frontend assets (inside Flask)')
        if re.search(r'\bqrcode\b|\bGCASH\b', read_text(path), re.I):
            components.append('GCash payment QR support (part of Flask, not a separate service)')

    for i, manifest in enumerate(packages, 1):
        doc = read_package_manifest(manifest)
        scripts = doc.get('scripts', {})
        if not isinstance(scripts, dict):
            continue
        chosen = next((s for s in ('dev', 'start', 'serve', 'preview') if isinstance(scripts.get(s), str)), None)
        if not chosen:
            components.append(f'Node package without a known server script: {manifest.relative_to(root)}')
            continue
        npm = shutil.which('npm.cmd' if os.name == 'nt' else 'npm')
        raw_script = scripts[chosen]
        port_match = re.search(r'(?:--port(?:=|\s+)|-p\s+)(\d{2,5})', raw_script)
        node_port = int_port(port_match.group(1), 0) if port_match else None
        services.append(Service(f'node_{i}', f'Node · {doc.get("name", manifest.parent.name)} ({chosen})', 'node', manifest.parent,
                                command=[npm, 'run', chosen] if npm else [], port=node_port,
                                source=str(manifest.relative_to(root)), manifest=manifest,
                                notes=f'Discovered from package.json scripts.{chosen}: {raw_script}'))
        if not npm:
            warnings.append(f'Node package found at {manifest.parent} but npm is not on PATH.')

    for name in ('diagnose_bukuma.py', 'repair_bukuma_columns.py', 'verify_update.py'):
        if (root / name).is_file():
            components.append(f'Maintenance tool: {name} (manual action only)')
    if not services:
        warnings.append('No supported startable services found. Select the folder containing your actual app.py or package.json.')
    seen_files = [str(p.relative_to(root)) for p in files if p.name.lower() in {
        'app.py', 'package.json', 'requirements.txt', 'db_config.bat', 'control_panel.bat',
        'setup.sql', 'my.ini', '.env', '.env.local', 'manage.py', 'composer.json', 'docker-compose.yml'}]
    return ProjectMap(root, services, list(dict.fromkeys(components)), warnings, seen_files, config_files)
