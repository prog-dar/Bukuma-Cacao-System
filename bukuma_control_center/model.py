"""Shared, immutable model of services discovered from the selected project."""
from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Service:
    id: str
    name: str
    kind: str
    cwd: Path
    command: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict, repr=False)
    host: str = '127.0.0.1'
    port: int | None = None
    health_path: str = ''
    dependencies: list[str] = field(default_factory=list)
    source: str = ''
    requirements: Path | None = None
    manifest: Path | None = None
    mysql_admin: Path | None = None
    managed: bool = True
    notes: str = ''


@dataclass
class ProjectMap:
    root: Path
    services: list[Service]
    components: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    discovered_files: list[str] = field(default_factory=list)
    config_sources: list[str] = field(default_factory=list)


def safe_service_view(service: Service) -> dict:
    """Exclude credentials and avoid serializing executable environment values."""
    return {
        'id': service.id,
        'name': service.name,
        'kind': service.kind,
        'cwd': str(service.cwd),
        'command': [Path(part).name if i == 0 else part for i, part in enumerate(service.command)],
        'host': service.host,
        'port': service.port,
        'health_path': service.health_path,
        'dependencies': list(service.dependencies),
        'source': service.source,
        'requirements': str(service.requirements) if service.requirements else None,
        'manifest': str(service.manifest) if service.manifest else None,
        'managed': service.managed,
        'notes': service.notes,
    }
