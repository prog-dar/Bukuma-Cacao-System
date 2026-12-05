"""Shared connection settings; environment overrides the project configuration."""
import os
from pathlib import Path
from bukuma_control_center.discovery import load_configuration

def configure():
    root = Path(__file__).resolve().parent
    values, _ = load_configuration(root)
    # Keep secrets out of project discovery while still supporting deployment
    # environment variables from a local ignored .env file.
    private_keys = {
        'BUKUMA_SECRET_KEY', 'SUPABASE_DB_URL', 'DATABASE_URL', 'POSTGRES_URL',
        'SUPABASE_DB_HOST', 'SUPABASE_DB_PORT', 'SUPABASE_DB_USER',
        'SUPABASE_DB_PASSWORD', 'SUPABASE_DB_NAME', 'SUPABASE_DB_SSLMODE',
        'PGHOST', 'PGPORT', 'PGUSER', 'PGPASSWORD', 'PGDATABASE',
    }
    env_file = root / '.env'
    try:
        for line in env_file.read_text(encoding='utf-8').splitlines():
            key, separator, value = line.partition('=')
            key = key.strip()
            if separator and key in private_keys:
                values[key] = value.strip().strip('"').strip("'")
    except OSError:
        pass
    for key, value in values.items():
        os.environ.setdefault(key, value)
