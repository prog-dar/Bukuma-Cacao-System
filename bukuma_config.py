"""Shared connection settings; environment overrides the project configuration."""
import os
from pathlib import Path
from bukuma_control_center.discovery import load_configuration

def configure():
    values, _ = load_configuration(Path(__file__).resolve().parent)
    for key, value in values.items():
        os.environ.setdefault(key, value)
