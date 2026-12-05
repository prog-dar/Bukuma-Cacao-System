"""Read-only version checks; installs occur only on an explicit GUI action."""
from __future__ import annotations
import json
import re
import subprocess
from pathlib import Path
from .model import Service


def requirements(path: Path) -> list[tuple[str, str]]:
    result = []
    try:
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            if line.startswith(('-e ', '-r ', '--', 'git+', 'http:', 'https:')):
                result.append((line, 'Not auto-inspected; review manually'))
                continue
            m = re.match(r'^([A-Za-z0-9_.-]+)(?:\[[^]]+\])?(.*)$', line)
            if m:
                result.append((m.group(1), m.group(2).strip() or 'any'))
    except OSError:
        pass
    return result


def check_python_requirements(service: Service) -> list[tuple[str, str, str, str]]:
    if not service.requirements:
        return []
    req = requirements(service.requirements)
    if not service.command:
        return [(n, v, '?', 'Python not available') for n, v in req]
    python = service.command[0]
    program = ("import json,importlib.metadata as md;"
               "print(json.dumps({d.metadata['Name'].lower():d.version for d in md.distributions() if d.metadata.get('Name')}))")
    try:
        p = subprocess.run([python, '-c', program], cwd=str(service.cwd), capture_output=True,
                           encoding='utf-8', errors='replace', timeout=12)
        if p.returncode:
            return [(n, v, '?', 'Interpreter error') for n, v in req]
        installed = json.loads(p.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return [(n, v, '?', 'Unable to inspect interpreter') for n, v in req]
    rows = []
    for name, constraint in req:
        found = installed.get(name.lower().replace('_', '-'))
        if found is None:
            found = next((v for k, v in installed.items() if k.replace('_', '-') == name.lower().replace('_', '-')), None)
        if found is None:
            status = 'Missing'
        elif constraint == 'any':
            status = 'Installed'
        else:
            status = 'Installed (verify constraint)'
            # Optional, already-installed packaging module for PEP 440 validation.
            try:
                from packaging.specifiers import SpecifierSet
                from packaging.version import Version
                status = 'Installed' if Version(found) in SpecifierSet(constraint) else 'Outdated / incompatible'
            except (ImportError, ValueError):
                # Never claim "current" if requirement parsing isn't available.
                pass
        rows.append((name, constraint, found or '—', status))
    return rows


def check_node_requirements(service: Service) -> list[tuple[str, str, str, str]]:
    if not service.manifest:
        return []
    try:
        obj = json.loads(service.manifest.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    rows = []
    all_deps = {**obj.get('dependencies', {}), **obj.get('devDependencies', {})}
    for name, required in sorted(all_deps.items()):
        path = service.cwd / 'node_modules' / name / 'package.json'
        try:
            installed = json.loads(path.read_text(encoding='utf-8')).get('version', '?')
            status = 'Installed (verify constraint)'
        except (OSError, ValueError):
            installed, status = '—', 'Missing'
        rows.append((name, str(required), installed, status))
    return rows
