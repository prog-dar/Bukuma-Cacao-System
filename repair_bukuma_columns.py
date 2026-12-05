"""Bukuma Cacao targeted additive MySQL migration. Safe to run repeatedly.

Adds missing schema columns for the existing Flask application. It does not
DROP, TRUNCATE, recreate tables, update existing item prices, or alter orders.
"""
from __future__ import annotations

import os
from bukuma_config import configure
configure()
import sys

try:
    import pymysql
except ImportError:
    print('ERROR: PyMySQL is not installed in this Python environment.')
    print('Use the same .venv as your Bukuma Cacao app, or install: pip install pymysql')
    raise SystemExit(1)

# Corresponds to ensure_pack_columns / ensure_payment_columns in the current app.
# Table/column names and SQL types are CONSTANTS, never user-supplied.
FIELDS = {
    'orders': (
        ('gcash_reference', 'VARCHAR(80) NULL'),
    ),
    'items': (
        ('sku', 'VARCHAR(50) NULL'),
        ('product_family', 'VARCHAR(150) NULL'),
        ('pack_grams', 'INT NULL'),
        ('gram_cost', 'DECIMAL(10,4) NULL'),
        ('packaging_cost', 'DECIMAL(10,2) NULL'),
        ('markup_percent', 'DECIMAL(7,2) NULL'),
        ('reference_grams', 'INT NULL'),
        ('reference_price', 'DECIMAL(10,2) NULL'),
        ('manual_pack_price', 'DECIMAL(10,2) NULL'),
        ('gram_price', 'DECIMAL(12,4) NULL'),
    ),
}


def main() -> int:
    apply = '--apply' in sys.argv[1:]
    conf = {
        'host': os.getenv('DB_HOST', '127.0.0.1'),
        'port': int(os.getenv('DB_PORT', '3306')),
        'user': os.getenv('DB_USER', 'root'),
        'password': os.getenv('DB_PASS', ''),
        'database': os.getenv('DB_NAME', 'bukuma_cacao'),
        'charset': 'utf8mb4',
        'connect_timeout': 5,
        'autocommit': True,
    }
    print('BUKUMA CACAO - NON-DESTRUCTIVE COLUMN REPAIR')
    print('Database:', f"{conf['host']}:{conf['port']}/{conf['database']}")
    print('Mode:', 'APPLY missing columns' if apply else 'CHECK ONLY')
    print('Existing product prices, inventory counts, and orders will not be changed.')
    try:
        connection = pymysql.connect(**conf)
    except pymysql.MySQLError as exc:
        print('ERROR: Unable to connect to MySQL:', exc)
        return 1

    added = 0
    try:
        with connection.cursor() as cur:
            for table, columns in FIELDS.items():
                cur.execute(
                    'SELECT COUNT(*) FROM information_schema.TABLES '
                    'WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s',
                    (conf['database'], table),
                )
                if cur.fetchone()[0] == 0:
                    print(f'ERROR: Required table `{table}` does not exist; stopping.')
                    return 1
                cur.execute(
                    'SELECT COLUMN_NAME FROM information_schema.COLUMNS '
                    'WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s',
                    (conf['database'], table),
                )
                present = {row[0] for row in cur.fetchall()}
                for name, type_sql in columns:
                    if name in present:
                        print(f'[OK] {table}.{name}')
                        continue
                    if not apply:
                        print(f'[MISSING] {table}.{name} ({type_sql})')
                        continue
                    print(f'[ADDING] {table}.{name} ({type_sql})')
                    try:
                        cur.execute(f'ALTER TABLE `{table}` ADD COLUMN `{name}` {type_sql}')
                    except pymysql.MySQLError as exc:
                        # Another app process could have completed the same migration.
                        if getattr(exc, 'args', [None])[0] == 1060:
                            print(f'[OK] {table}.{name} already exists')
                            continue
                        print(f'ERROR: Could not add {table}.{name}:', exc)
                        print('Previous changes (if any) stay applied; rerun after fixing the error.')
                        return 1
                    added += 1
                    present.add(name)

        if apply:
            print(f'FINISHED: {added} missing column(s) added. No stored sales or item prices were changed.')
            print('Restart Bukuma Cacao and run the existing diagnosis again.')
        else:
            print('CHECK COMPLETE. To add only the missing fields, run with --apply.')
        return 0
    finally:
        connection.close()


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print('Unexpected error:', type(exc).__name__, str(exc))
        sys.exit(1)
