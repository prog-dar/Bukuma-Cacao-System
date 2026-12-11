from __future__ import annotations

import os
from bukuma_config import configure
configure()
import json
import hmac
import io
import mimetypes
import secrets
import re
import hashlib
import smtplib
import ssl
import shutil
import calendar
import threading
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from email.message import EmailMessage
from functools import wraps
from pathlib import Path
from urllib.parse import urlparse, urlencode
import logging
from logging.handlers import RotatingFileHandler

import psycopg
from psycopg.rows import dict_row
from flask import (
    Flask, abort, flash, g, redirect, render_template, request,
    send_from_directory, send_file, session, url_for,
)
from PIL import Image, ImageOps, UnidentifiedImageError
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

BASE_DIR = Path(__file__).resolve().parent
IS_VERCEL = os.getenv('VERCEL') == '1'
RUNTIME_DIR = Path('/tmp/bukuma_connected') if IS_VERCEL else BASE_DIR
UPLOAD_DIR = RUNTIME_DIR / "uploads" if IS_VERCEL else BASE_DIR / "static" / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
# Local mode stores payment QR/settings on disk; Vercel uses Supabase and Blob.
INSTANCE_DIR = RUNTIME_DIR / 'instance'
INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
GCASH_SETTINGS_PATH = INSTANCE_DIR / 'gcash_settings.json'
GCASH_QR_PATH = INSTANCE_DIR / 'gcash_payment_qr.png'

app = Flask(__name__)
SITE_MODE = os.getenv('BUKUMA_SITE_MODE', 'staff').strip().lower()
if SITE_MODE not in {'staff', 'customer'}:
    raise RuntimeError('BUKUMA_SITE_MODE must be either "staff" or "customer".')
CUSTOMER_SITE_URL = os.getenv('BUKUMA_CUSTOMER_SITE_URL', '').strip().rstrip('/')
CUSTOMER_ENDPOINTS = {
    'shop', 'cart_add', 'cart', 'checkout', 'my_orders', 'gcash_pay_order',
    'gcash_qr', 'register', 'account_profile',
}
STAFF_ENDPOINTS = {
    'user_accounts', 'home', 'inventory', 'inventory_save', 'create_pack_size',
    'update_pack_pricing', 'update_pack_reference', 'adjust_stock', 'archive_item',
    'suppliers', 'pos', 'orders', 'order_status', 'order_shipping', 'gcash_admin', 'reports',
    'admin_sales.sales', 'admin_sales.remove', 'account_profile',
}
# Stable, installation-specific cookie signing secret. This file must never be
# included in update ZIPs or uploaded to a public server.
_SECRET_FILE = INSTANCE_DIR / 'flask_session_secret.key'
_secret = os.getenv('BUKUMA_SECRET_KEY')
if IS_VERCEL and not _secret:
    raise RuntimeError('Set BUKUMA_SECRET_KEY in the Vercel project environment.')
if not _secret:
    if _SECRET_FILE.is_file():
        _secret = _SECRET_FILE.read_text(encoding='utf-8').strip()
    else:
        _secret = secrets.token_urlsafe(48)
        try:
            with _SECRET_FILE.open('x', encoding='utf-8') as handle:
                handle.write(_secret)
        except FileExistsError:
            _secret = _SECRET_FILE.read_text(encoding='utf-8').strip()
app.secret_key = _secret
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax')
if IS_VERCEL or os.getenv('BUKUMA_HTTPS_ONLY') == '1':
    app.config['SESSION_COOKIE_SECURE'] = True
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024
app.config["UPLOAD_FOLDER"] = str(UPLOAD_DIR)

# Keep error details on the local computer, not on customers' screens.
try:
    _error_log = RotatingFileHandler(
        str(INSTANCE_DIR / 'bukuma_server_errors.log'),
        maxBytes=1_000_000, backupCount=3, encoding='utf-8'
    )
    _error_log.setLevel(logging.ERROR)
    _error_log.setFormatter(logging.Formatter(
        '%(asctime)s %(levelname)s %(message)s'
    ))
    app.logger.addHandler(_error_log)
except OSError:
    app.logger.warning('Could not open local error log; exceptions will be printed to the server terminal.')

def _first_env(*names: str, default: str = "") -> str:
    return next((os.getenv(name) for name in names if os.getenv(name)), default)


DATABASE_URL = _first_env("SUPABASE_DB_URL", "DATABASE_URL", "POSTGRES_URL")
DB_CONFIG = {
    "host": _first_env("SUPABASE_DB_HOST", "PGHOST"),
    "port": int(_first_env("SUPABASE_DB_PORT", "PGPORT", default="5432")),
    "user": _first_env("SUPABASE_DB_USER", "PGUSER"),
    "password": _first_env("SUPABASE_DB_PASSWORD", "PGPASSWORD"),
    "dbname": _first_env("SUPABASE_DB_NAME", "PGDATABASE", default="postgres"),
    "connect_timeout": 10,
    "sslmode": _first_env("SUPABASE_DB_SSLMODE", default="require"),
    "row_factory": dict_row,
    "prepare_threshold": None,
}
if IS_VERCEL:
    if not DATABASE_URL and not all((DB_CONFIG['host'], DB_CONFIG['user'], DB_CONFIG['password'])):
        raise RuntimeError(
            'Set SUPABASE_DB_URL (recommended) or SUPABASE_DB_HOST, SUPABASE_DB_USER, and SUPABASE_DB_PASSWORD in Vercel.'
        )
    if not (os.getenv('BLOB_STORE_ID') or os.getenv('BLOB_READ_WRITE_TOKEN')):
        raise RuntimeError(
            'Connect a Vercel Blob store or set BLOB_READ_WRITE_TOKEN in the Vercel project environment.'
        )

# Authentication uses the saved password hash only. Sample users imported from
# setup.sql already have hashed passwords; never bypass them with a fallback.


def db_connect():
    if DATABASE_URL:
        return psycopg.connect(
            DATABASE_URL, connect_timeout=10, sslmode=DB_CONFIG['sslmode'],
            row_factory=dict_row, prepare_threshold=None,
        )
    return psycopg.connect(**DB_CONFIG)


def vercel_blob():
    from vercel.blob import sync as blob
    return blob


_SKU_COLUMN_READY = False
_SKU_SCHEMA_LOCK = threading.Lock()


def ensure_sku_column():
    """Add SKU and image URL support without dropping existing product data."""
    global _SKU_COLUMN_READY
    if _SKU_COLUMN_READY:
        return
    with _SKU_SCHEMA_LOCK:
        if _SKU_COLUMN_READY:
            return
        conn = db_connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "ALTER TABLE items ADD COLUMN IF NOT EXISTS sku VARCHAR(50) NULL"
                )
                cur.execute(
                    "ALTER TABLE items ADD COLUMN IF NOT EXISTS image_url TEXT NULL"
                )
                cur.execute("CREATE INDEX IF NOT EXISTS idx_items_sku ON items(sku)")
                # Give existing products stable scan codes. Explicit SKUs are preserved.
                cur.execute(
                    "UPDATE items SET sku=CONCAT('BC',LPAD(id::text,6,'0')) "
                    "WHERE sku IS NULL OR TRIM(sku)=''"
                )
            conn.commit()
            _SKU_COLUMN_READY = True
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


_PACK_COLUMNS_READY = False
_PACK_COLUMNS_LOCK = threading.Lock()


def ensure_pack_columns():
    """Non-destructive migration for pack-priced versions of one product.

    Each pack is a separate stock keeping unit (SKU) in items, linked by
    product_family. This keeps the existing POS, cart, receipt and sales
    data model intact, with inventory counted as packs rather than grams.
    """
    global _PACK_COLUMNS_READY
    if _PACK_COLUMNS_READY:
        return
    with _PACK_COLUMNS_LOCK:
        if _PACK_COLUMNS_READY:
            return
        conn = db_connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT column_name AS \"COLUMN_NAME\" FROM INFORMATION_SCHEMA.COLUMNS "
                    "WHERE TABLE_SCHEMA='public' AND TABLE_NAME='items'"
                )
                existing = {row["COLUMN_NAME"] for row in cur.fetchall()}
                fields = (
                    ("product_family", "VARCHAR(150) NULL"),
                    ("pack_grams", "INT NULL"),
                    ("gram_cost", "DECIMAL(10,4) NULL"),
                    ("packaging_cost", "DECIMAL(10,2) NULL"),
                    ("markup_percent", "DECIMAL(7,2) NULL"),
                    ("reference_grams", "INT NULL"),
                    ("reference_price", "DECIMAL(10,2) NULL"),
                    ("manual_pack_price", "DECIMAL(10,2) NULL"),
                    ("gram_price", "DECIMAL(12,4) NULL"),
                )
                for name, sql_type in fields:
                    if name not in existing:
                        # Column names and definitions are constants, not user inputs.
                        cur.execute(f"ALTER TABLE items ADD COLUMN IF NOT EXISTS {name} {sql_type}")
                # Migrate legacy pack prices without changing them. All sizes
                # of one family share the oldest pack's reference rate, while
                # retaining their existing prices as custom overrides.
                cur.execute(
                    "SELECT id,product_family,pack_grams,price FROM items "
                    "WHERE pack_grams IS NOT NULL AND reference_grams IS NULL "
                    "ORDER BY product_family,id"
                )
                legacy_rows = cur.fetchall()
                anchors = {}
                updates = []
                for row in legacy_rows:
                    family = row['product_family']
                    anchors.setdefault(family, (row['pack_grams'], row['price']))
                    ref_grams, ref_price = anchors[family]
                    updates.append((ref_grams, ref_price, row['price'], row['id']))
                if updates:
                    cur.executemany(
                        "UPDATE items SET reference_grams=%s,reference_price=%s," 
                        "manual_pack_price=%s WHERE id=%s", updates
                    )
                # Preserve all existing selling prices. A new per-gram rate is
                # initialized from each item's CURRENT saved selling price;
                # migration itself never reprices an existing pack.
                cur.execute(
                    "SELECT id,pack_grams,price FROM items "
                    "WHERE pack_grams IS NOT NULL AND pack_grams > 0 AND gram_price IS NULL"
                )
                backfill = []
                for row in cur.fetchall():
                    rate = (Decimal(str(row['price'])) / Decimal(row['pack_grams'])).quantize(
                        Decimal('0.0001'), rounding=ROUND_HALF_UP
                    )
                    backfill.append((rate, row['id']))
                if backfill:
                    cur.executemany('UPDATE items SET gram_price=%s WHERE id=%s', backfill)
            conn.commit()
            _PACK_COLUMNS_READY = True
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def pack_decimal(raw, name, maximum, digits=2):
    """Reject invalid/NaN/unbounded values before saving a price."""
    try:
        value = Decimal(str(raw).strip())
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"Enter a valid {name}.") from None
    if not value.is_finite() or value < 0 or value > Decimal(str(maximum)):
        raise ValueError(f"{name.capitalize()} must be between 0 and {maximum}.")
    precision = Decimal('0.0001') if digits == 4 else Decimal('0.01')
    return value.quantize(precision, rounding=ROUND_HALF_UP)


def pack_number(raw, name, minimum=1, maximum=100000):
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        raise ValueError(f"Enter a whole number for {name}.") from None
    if not minimum <= value <= maximum:
        raise ValueError(f"{name.capitalize()} must be from {minimum} to {maximum}.")
    return value


def pack_calculation(grams, reference_grams, reference_price, manual_price=None):
    """Compute selling price strictly from base selling price and pack weight.

    Example: 100g at PHP 80 -> 250g at PHP 200. Rounds to centavos.
    Production cost and markup are deliberately excluded.
    """
    if reference_grams <= 0:
        raise ValueError('Reference grams must be greater than zero.')
    suggested = (reference_price * Decimal(grams) / Decimal(reference_grams)).quantize(
        Decimal('0.01'), rounding=ROUND_HALF_UP
    )
    return manual_price if manual_price is not None else suggested



def price_from_grams(grams, price_per_gram):
    """Half-up centavo rounding. Never calculate a sale using client-side JS."""
    grams = int(grams)
    rate = Decimal(str(price_per_gram))
    if grams < 1 or not rate.is_finite() or rate <= 0:
        raise ValueError('Enter a positive number of grams and a selling price per gram.')
    price = (Decimal(grams) * rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    if price < Decimal('0.01'):
        raise ValueError('The calculated pack price must be at least ₱0.01.')
    if price > Decimal('99999999.99'):
        raise ValueError('Calculated pack price exceeds the supported maximum.')
    return price


def family_image_for_variant(family, target_item_id):
    """Copy another pack's image as a convenient initial product photo."""
    existing = fetch_all(
        "SELECT id,image_url FROM items WHERE product_family=%s AND id<>%s AND active=1 ORDER BY id LIMIT 10",
        (family, target_item_id),
    )
    for row in existing:
        if IS_VERCEL:
            source_url = row.get('image_url') or product_image_url(row)
            if not source_url:
                continue
            blob = vercel_blob()
            source_path = urlparse(source_url).path
            metadata = blob.head_blob(source_url)
            content_type = metadata.content_type or mimetypes.guess_type(source_path)[0] or 'image/jpeg'
            suffix = Path(source_path).suffix.lower()
            if suffix not in {'.jpg', '.jpeg', '.png', '.webp'}:
                suffix = mimetypes.guess_extension(content_type) or '.jpg'
            copied = blob.copy_blob(
                source_url,
                f"products/item-{int(target_item_id)}{suffix}",
                access='public',
                content_type=content_type,
                add_random_suffix=True,
            )
            execute("UPDATE items SET image_url=%s WHERE id=%s", (copied.url, target_item_id))
            return True
        name = image_filename(row["id"])
        if name:
            src = BASE_DIR / 'static' / name
            dst = UPLOAD_DIR / f"item-{int(target_item_id)}{src.suffix}"
            shutil.copy2(src, dst)
            return True
    return False




def fetch_all(sql, params=()):
    conn = db_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()
    finally:
        conn.close()


def fetch_one(sql, params=()):
    conn = db_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchone()
    finally:
        conn.close()


def execute(sql, params=()):
    conn = db_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            result = None
        conn.commit()
        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def money(value):
    try:
        return "₱" + format(Decimal(str(value or 0)), ",.2f")
    except (InvalidOperation, ValueError):
        return "₱0.00"


def as_decimal(value, default=Decimal("0")):
    """Do not pass NaN or Infinity to comparisons or database calculations."""
    try:
        result = Decimal(str(value))
        return result if result.is_finite() else default
    except (InvalidOperation, TypeError, ValueError):
        return default


def user_now():
    if not session.get("uid"):
        return None
    if not getattr(g, "_user_loaded", False):
        ensure_auth_recovery_schema()
        ensure_order_sale_type_column()
        g._user = fetch_one("SELECT * FROM users WHERE id=%s", (session["uid"],))
        g._user_loaded = True
    return g._user


@app.before_request
def load_user():
    g._user = None
    g._user_loaded = False
    endpoint = request.endpoint
    if endpoint in (None, 'static', 'health'):
        return None

    requested_role = request.args.get('for', '').strip().lower()
    if SITE_MODE == 'customer':
        if endpoint not in CUSTOMER_ENDPOINTS | {
            'index', 'login', 'logout', 'receipt', 'favicon', 'forgot_password', 'reset_password',
        }:
            abort(404)
        if endpoint == 'login' and requested_role in {'admin', 'staff', 'supplier'}:
            abort(404)
    else:
        if endpoint in CUSTOMER_ENDPOINTS:
            if endpoint == 'login' and requested_role == 'customer' and CUSTOMER_SITE_URL:
                return redirect(f'{CUSTOMER_SITE_URL}/login')
            abort(404)
        if endpoint == 'login' and requested_role == 'customer':
            if CUSTOMER_SITE_URL:
                return redirect(f'{CUSTOMER_SITE_URL}/login')
            abort(404)
        if endpoint not in STAFF_ENDPOINTS | {
            'index', 'login', 'logout', 'receipt', 'gcash_qr', 'favicon', 'forgot_password', 'reset_password',
        }:
            abort(404)

    if session.get('uid') and endpoint not in {'login', 'logout'}:
        user = user_now()
        allowed_roles = {'customer'} if SITE_MODE == 'customer' else {'admin', 'staff'}
        if user and user['role'] not in allowed_roles:
            session.clear()
            g._user = None
            g._user_loaded = True


@app.context_processor
def inject_globals():
    return {
        "current_user": user_now(),
        "money": money,
        "cart_count": sum(int(v) for v in session.get("cart", {}).values()),
        "gcash_info": gcash_settings(),
        "site_mode": SITE_MODE,
        "customer_site_url": CUSTOMER_SITE_URL,
    }


def role_required(*roles):
    def decorator(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            user = user_now()
            if not user:
                flash("Please log in first.", "error")
                return redirect(url_for("login"))
            if roles and user["role"] not in roles:
                flash("You do not have permission to access that page.", "error")
                return redirect(url_for("home"))
            return fn(*args, **kwargs)
        return wrapped
    return decorator


_APP_SETTINGS_READY = False
_APP_SETTINGS_LOCK = threading.Lock()

_AUTH_RECOVERY_READY = False
_AUTH_RECOVERY_LOCK = threading.Lock()


def ensure_auth_recovery_schema():
    """Add email-based recovery support to existing Supabase installations."""
    global _AUTH_RECOVERY_READY
    if _AUTH_RECOVERY_READY:
        return
    with _AUTH_RECOVERY_LOCK:
        if _AUTH_RECOVERY_READY:
            return
        conn = db_connect()
        try:
            with conn.cursor() as cur:
                cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS email VARCHAR(254)")
                cur.execute(
                    "CREATE TABLE IF NOT EXISTS password_reset_tokens ("
                    "token_hash CHAR(64) PRIMARY KEY,"
                    "user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,"
                    "created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,"
                    "expires_at TIMESTAMPTZ NOT NULL,"
                    "used_at TIMESTAMPTZ NULL)"
                )
                cur.execute(
                    "CREATE INDEX IF NOT EXISTS ix_password_reset_tokens_user_created "
                    "ON password_reset_tokens(user_id, created_at DESC)"
                )
            conn.commit()
            _AUTH_RECOVERY_READY = True
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def valid_email(value):
    value = (value or '').strip()
    return len(value) <= 254 and re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value) is not None


def send_password_reset_email(email, reset_url):
    host = os.getenv('BUKUMA_SMTP_HOST', '').strip()
    username = os.getenv('BUKUMA_SMTP_USERNAME', '').strip()
    password = os.getenv('BUKUMA_SMTP_PASSWORD', '')
    sender = os.getenv('BUKUMA_SMTP_FROM', '').strip()
    if not all((host, username, password, sender)):
        app.logger.warning('Password reset requested but SMTP settings are incomplete.')
        return False
    try:
        port = int(os.getenv('BUKUMA_SMTP_PORT', '587'))
        use_ssl = os.getenv('BUKUMA_SMTP_USE_SSL', '').strip().lower() in {'1', 'true', 'yes'}
        message = EmailMessage()
        message['Subject'] = 'Reset your Bukuma Cacao password'
        message['From'] = sender
        message['To'] = email
        message.set_content(
            'We received a request to reset your Bukuma Cacao password. '
            'Use this one-time link within 30 minutes:\n\n'
            f'{reset_url}\n\nIf you did not request this, you can ignore this email.'
        )
        if use_ssl:
            with smtplib.SMTP_SSL(host, port, timeout=15, context=ssl.create_default_context()) as server:
                server.login(username, password)
                server.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=15) as server:
                server.ehlo()
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
                server.login(username, password)
                server.send_message(message)
        return True
    except Exception:
        app.logger.exception('Could not send password reset email.')
        return False


def ensure_app_settings_table():
    global _APP_SETTINGS_READY
    if _APP_SETTINGS_READY:
        return
    with _APP_SETTINGS_LOCK:
        if _APP_SETTINGS_READY:
            return
        conn = db_connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "CREATE TABLE IF NOT EXISTS app_settings ("
                    "setting_key VARCHAR(64) PRIMARY KEY,"
                    "setting_value TEXT NOT NULL"
                    ")"
                )
            conn.commit()
            _APP_SETTINGS_READY = True
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def save_gcash_settings(settings):
    ensure_app_settings_table()
    conn = db_connect()
    try:
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO app_settings(setting_key,setting_value) VALUES(%s,%s) "
                "ON CONFLICT (setting_key) DO UPDATE SET setting_value=EXCLUDED.setting_value",
                [
                    ('gcash_merchant_name', settings['merchant_name']),
                    ('gcash_account_label', settings['account_label']),
                    ('gcash_qr_url', settings['qr_url']),
                ],
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# --- Merchant-issued GCash QR configuration ---------------------------------
# A payment QR cannot be created from an arbitrary phone number or order total.
# Use an official QR image or the exact merchant-issued payment QR payload.
# The QR is static: customers manually enter the total in GCash unless their
# merchant's QR supports amount entry. This app has NO GCash payment gateway.
def gcash_settings():
    if IS_VERCEL:
        ensure_app_settings_table()
        rows = fetch_all(
            "SELECT setting_key,setting_value FROM app_settings "
            "WHERE setting_key IN ('gcash_merchant_name','gcash_account_label','gcash_qr_url')"
        )
        settings = {row['setting_key']: row['setting_value'] for row in rows}
        qr_url = settings.get('gcash_qr_url', '')
        return {
            'merchant_name': settings.get('gcash_merchant_name', '')[:100],
            'account_label': settings.get('gcash_account_label', '')[:50],
            'configured': bool(qr_url),
            'qr_url': qr_url,
        }
    data = {'merchant_name': '', 'account_label': '', 'configured': GCASH_QR_PATH.is_file()}
    try:
        if GCASH_SETTINGS_PATH.is_file():
            settings = json.loads(GCASH_SETTINGS_PATH.read_text(encoding='utf-8'))
            data['merchant_name'] = str(settings.get('merchant_name', ''))[:100]
            data['account_label'] = str(settings.get('account_label', ''))[:50]
    except (ValueError, OSError, TypeError):
        app.logger.warning('Could not read merchant QR settings')
    return data


def form_csrf_token():
    if 'payment_csrf' not in session:
        session['payment_csrf'] = secrets.token_urlsafe(32)
    return session['payment_csrf']


def check_payment_csrf():
    actual = request.form.get('csrf_token', '')
    expected = session.get('payment_csrf', '')
    if not expected or not hmac.compare_digest(actual, expected):
        abort(400, 'Form expired. Refresh the page and try again.')


_PAYMENT_COLUMNS_READY = False
_PAYMENT_COLUMNS_LOCK = threading.Lock()


def ensure_payment_columns():
    """Safe, additive schema migration for GCash reference tracking."""
    global _PAYMENT_COLUMNS_READY
    if _PAYMENT_COLUMNS_READY:
        return
    with _PAYMENT_COLUMNS_LOCK:
        if _PAYMENT_COLUMNS_READY:
            return
        conn = db_connect()
        try:
            with conn.cursor() as cur:
                cur.execute('SELECT column_name AS "COLUMN_NAME" FROM INFORMATION_SCHEMA.COLUMNS '
                            "WHERE TABLE_SCHEMA='public' AND TABLE_NAME=%s", ('orders',))
                cols = {r['COLUMN_NAME'] for r in cur.fetchall()}
                if 'gcash_reference' not in cols:
                    cur.execute('ALTER TABLE orders ADD COLUMN gcash_reference VARCHAR(80) NULL')
            conn.commit()
            _PAYMENT_COLUMNS_READY = True
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


_DELIVERY_COLUMNS_READY = False
_DELIVERY_COLUMNS_LOCK = threading.Lock()


def ensure_delivery_columns():
    """Add delivery details to existing order tables without losing records."""
    global _DELIVERY_COLUMNS_READY
    if _DELIVERY_COLUMNS_READY:
        return
    with _DELIVERY_COLUMNS_LOCK:
        if _DELIVERY_COLUMNS_READY:
            return
        conn = db_connect()
        try:
            with conn.cursor() as cur:
                cur.execute("ALTER TABLE orders ADD COLUMN IF NOT EXISTS delivery_phone VARCHAR(40)")
                cur.execute("ALTER TABLE orders ADD COLUMN IF NOT EXISTS delivery_address VARCHAR(500)")
                cur.execute("ALTER TABLE orders ADD COLUMN IF NOT EXISTS shipping_fee NUMERIC(12,2) NOT NULL DEFAULT 0")
                cur.execute("ALTER TABLE orders ADD COLUMN IF NOT EXISTS shipping_fee_confirmed SMALLINT NOT NULL DEFAULT 1")
                cur.execute("ALTER TABLE orders ADD COLUMN IF NOT EXISTS tracking_number VARCHAR(80)")
            conn.commit()
            _DELIVERY_COLUMNS_READY = True
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


_ORDER_SALE_TYPE_READY = False
_ORDER_SALE_TYPE_LOCK = threading.Lock()


def ensure_order_sale_type_column():
    """Add POS reservation/walk-in classification to existing orders."""
    global _ORDER_SALE_TYPE_READY
    if _ORDER_SALE_TYPE_READY:
        return
    with _ORDER_SALE_TYPE_LOCK:
        if _ORDER_SALE_TYPE_READY:
            return
        conn = db_connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "ALTER TABLE orders ADD COLUMN IF NOT EXISTS "
                    "sale_type VARCHAR(20) NOT NULL DEFAULT 'walk-in'"
                )
                cur.execute(
                    "UPDATE orders SET sale_type='walk-in' WHERE sale_type IS NULL "
                    "OR sale_type NOT IN ('reservation','walk-in')"
                )
            conn.commit()
            _ORDER_SALE_TYPE_READY = True
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def valid_gcash_reference(value):
    value = value.strip()
    if not value:
        return ''
    if len(value) > 80 or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _-]*', value):
        raise ValueError('GCash reference must be at most 80 letters/numbers, spaces or dashes.')
    return value


@app.route('/gcash/qr')
def gcash_qr():
    if IS_VERCEL:
        qr_url = gcash_settings()['qr_url']
        if not qr_url:
            abort(404)
        return redirect(qr_url)
    if not GCASH_QR_PATH.is_file():
        abort(404)
    response = send_file(GCASH_QR_PATH, mimetype='image/png', max_age=0)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@app.route('/admin/gcash', methods=['GET', 'POST'])
@role_required('admin')
def gcash_admin():
    if request.method == 'POST':
        check_payment_csrf()
        if request.form.get('confirm_official') != 'yes':
            flash('Confirm that the QR was issued by your GCash account or merchant provider.', 'error')
            return redirect(url_for('gcash_admin'))
        merchant_name = request.form.get('merchant_name', '').strip()
        account_label = request.form.get('account_label', '').strip()
        payload = request.form.get('merchant_qr_payload', '').strip()
        upload = request.files.get('official_qr_image')
        current_settings = gcash_settings() if IS_VERCEL else None
        if not merchant_name or len(merchant_name) > 100 or len(account_label) > 50:
            flash('Enter a valid merchant name (up to 100 characters) and optional account details.', 'error')
            return redirect(url_for('gcash_admin'))
        if payload and (len(payload) > 2048 or len(payload) < 10):
            flash('Merchant QR data must be a valid payload of 10–2048 characters.', 'error')
            return redirect(url_for('gcash_admin'))
        if payload and upload and upload.filename:
            flash('Provide an official QR image OR its original payment QR data, not both.', 'error')
            return redirect(url_for('gcash_admin'))
        qr_image = None
        if upload and upload.filename:
            try:
                # Decode the image and re-encode it; never store untrusted file bytes.
                image = Image.open(upload.stream)
                if image.format not in ('PNG', 'JPEG', 'WEBP'):
                    raise ValueError('Unsupported image format')
                if image.width * image.height > 25_000_000:
                    raise ValueError('Image dimensions are too large')
                image = ImageOps.exif_transpose(image)
                image.load()
                image.thumbnail((1000, 1000), Image.Resampling.LANCZOS)
                qr_image = image.convert('RGB')
            except (UnidentifiedImageError, OSError, ValueError):
                flash('Upload a valid GCash QR image (JPG, PNG or WebP, max 2 MB).', 'error')
                return redirect(url_for('gcash_admin'))
        elif payload:
            import qrcode
            qr_image = qrcode.make(payload, error_correction=qrcode.constants.ERROR_CORRECT_M)
        elif not (current_settings['configured'] if IS_VERCEL else GCASH_QR_PATH.is_file()):
            flash('Upload your official GCash payment QR or paste its issued QR payload first.', 'error')
            return redirect(url_for('gcash_admin'))
        if IS_VERCEL:
            old_qr_url = current_settings['qr_url']
            qr_url = old_qr_url
            if qr_image is not None:
                qr_buffer = io.BytesIO()
                qr_image.save(qr_buffer, format='PNG', optimize=True)
                blob = vercel_blob()
                try:
                    uploaded = blob.put_blob(
                        f"gcash/payment-qr-{secrets.token_urlsafe(8)}.png",
                        qr_buffer.getvalue(),
                        access='public',
                        content_type='image/png',
                    )
                except blob.BlobError:
                    app.logger.exception('Could not upload the official GCash QR to Vercel Blob')
                    flash('The QR image could not be saved to cloud storage. Please try again.', 'error')
                    return redirect(url_for('gcash_admin'))
                qr_url = uploaded.url
            save_gcash_settings({
                'merchant_name': merchant_name,
                'account_label': account_label,
                'qr_url': qr_url,
            })
            if old_qr_url and old_qr_url != qr_url:
                try:
                    blob.delete_blob(old_qr_url)
                except blob.BlobError:
                    app.logger.warning('GCash QR was updated, but its previous Blob could not be removed.')
        elif qr_image is not None:
            tmp = INSTANCE_DIR / 'gcash_payment_qr.tmp.png'
            qr_image.save(tmp, format='PNG', optimize=True)
            os.replace(tmp, GCASH_QR_PATH)
        if not IS_VERCEL:
            tmp_cfg = INSTANCE_DIR / 'gcash_settings.tmp.json'
            tmp_cfg.write_text(json.dumps({'merchant_name': merchant_name,
                                          'account_label': account_label}, ensure_ascii=False),
                               encoding='utf-8')
            os.replace(tmp_cfg, GCASH_SETTINGS_PATH)
        flash('Official GCash QR saved. POS and customer checkout can now display it.')
        return redirect(url_for('gcash_admin'))
    return render_template('gcash_settings.html', gcash=gcash_settings(), csrf_token=form_csrf_token())


@app.route('/gcash/pay/<int:order_id>', methods=['GET', 'POST'])
@role_required('customer')
def gcash_pay_order(order_id):
    ensure_payment_columns()
    ensure_delivery_columns()
    user = user_now()
    order = fetch_one('SELECT * FROM orders WHERE id=%s AND customer_id=%s',
                      (order_id, user['id']))
    if not order or order['payment_method'] != 'gcash':
        abort(404)
    if order.get('channel') == 'online' and not order.get('shipping_fee_confirmed'):
        flash('The shop will confirm the J&T delivery fee before GCash payment is available.', 'error')
        return redirect(url_for('my_orders'))
    if request.method == 'POST':
        check_payment_csrf()
        if order['status'] in ('cancelled', 'completed'):
            flash('This order can no longer be updated.', 'error')
            return redirect(url_for('my_orders'))
        try:
            reference = valid_gcash_reference(request.form.get('gcash_reference', ''))
            if not reference:
                raise ValueError('Enter the GCash reference number shown after paying.')
            duplicate = fetch_one(
                'SELECT id FROM orders WHERE payment_method=%s AND gcash_reference=%s AND id<>%s LIMIT 1',
                ('gcash', reference, order_id))
            if duplicate:
                raise ValueError('This GCash transaction reference was already submitted for another order.')
            execute('UPDATE orders SET gcash_reference=%s WHERE id=%s AND customer_id=%s '
                    "AND status IN ('pending','ready')",
                    (reference, order_id, user['id']))
            flash('GCash reference submitted. Staff must verify receipt before confirming payment.')
            return redirect(url_for('my_orders'))
        except ValueError as exc:
            flash(str(exc), 'error')
    return render_template('gcash_pay.html', order=order, gcash=gcash_settings(),
                           csrf_token=form_csrf_token())


def reserved_stock(cur, item_id):
    """Packs already promised to pending/ready orders (not yet deducted)."""
    cur.execute(
        "SELECT COALESCE(SUM(oi.qty),0) AS reserved FROM order_items oi "
        "JOIN orders o ON o.id=oi.order_id "
        "WHERE oi.item_id=%s AND o.status IN ('pending','ready')",
        (item_id,),
    )
    return Decimal(str(cur.fetchone()['reserved']))


def available_stock_query():
    """Use for displays; transactional checks still lock the item before sale."""
    return (
        'SELECT i.*, GREATEST(0, i.stock - COALESCE(('
        'SELECT SUM(oi.qty) FROM order_items oi JOIN orders o ON o.id=oi.order_id '
        "WHERE oi.item_id=i.id AND o.status IN ('pending','ready')"
        '), 0)) AS available_stock FROM items i '
    )


def move_stock(conn, item_id, delta, reason, reference=None, user_id=None):
    with conn.cursor() as cur:
        cur.execute("UPDATE items SET stock=stock+%s WHERE id=%s", (delta, item_id))
        cur.execute(
            "INSERT INTO stock_movements(item_id,change_qty,reason,ref,user_id,created_at) "
            "VALUES(%s,%s,%s,%s,%s,NOW())",
            (item_id, delta, reason, reference, user_id),
        )


def image_filename(item_id):
    for ext in ("jpg", "png", "webp"):
        candidate = UPLOAD_DIR / f"item-{int(item_id)}.{ext}"
        if candidate.is_file():
            return f"uploads/{candidate.name}"
    return None


def product_image_url(item):
    if IS_VERCEL:
        if item.get('image_url'):
            return item['image_url']
        image_path = next(
            (BASE_DIR / 'static' / 'uploads' / f"item-{int(item['id'])}.{ext}"
             for ext in ('jpg', 'png', 'webp')
             if (BASE_DIR / 'static' / 'uploads' / f"item-{int(item['id'])}.{ext}").is_file()),
            None,
        )
        if image_path is None:
            return None
        content_type = mimetypes.guess_type(image_path.name)[0] or 'image/jpeg'
        uploaded = vercel_blob().put_blob(
            f"products/legacy/item-{int(item['id'])}{image_path.suffix.lower()}",
            image_path.read_bytes(),
            access='public',
            content_type=content_type,
            allow_overwrite=True,
        )
        execute("UPDATE items SET image_url=%s WHERE id=%s", (uploaded.url, item['id']))
        return uploaded.url
    name = image_filename(item['id'])
    return url_for('static', filename=name) if name else None


def save_product_image(upload, item_id):
    if not upload or not upload.filename:
        return True, ""
    name = secure_filename(upload.filename)
    ext = Path(name).suffix.lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
        return False, "Please upload a JPG, PNG, or WebP product picture."
    try:
        upload.stream.seek(0)
        image = Image.open(upload.stream)
        image = ImageOps.exif_transpose(image)
        image.load()
    except (UnidentifiedImageError, OSError, ValueError):
        return False, "The selected file is not a valid image."
    image.thumbnail((1000, 1000), Image.Resampling.LANCZOS)

    # Store images in a predictable format and size so product cards stay light.
    if ext in {".jpg", ".jpeg"}:
        target_ext = "jpg"
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        options = {"quality": 84, "optimize": True, "progressive": True}
    elif ext == ".webp":
        target_ext = "webp"
        options = {"quality": 84, "method": 5}
    else:
        target_ext = "png"
        options = {"optimize": True}
        if image.mode not in ("RGB", "RGBA", "L"):
            image = image.convert("RGBA")

    if IS_VERCEL:
        image_buffer = io.BytesIO()
        image_format = {'jpg': 'JPEG', 'png': 'PNG', 'webp': 'WEBP'}[target_ext]
        image.save(image_buffer, format=image_format, **options)
        content_type = f"image/{'jpeg' if target_ext == 'jpg' else target_ext}"
        old_image = fetch_one("SELECT image_url FROM items WHERE id=%s", (item_id,))
        blob = vercel_blob()
        try:
            uploaded = blob.put_blob(
                f"products/item-{int(item_id)}.{target_ext}",
                image_buffer.getvalue(),
                access='public',
                content_type=content_type,
                add_random_suffix=True,
            )
        except blob.BlobError:
            app.logger.exception('Could not upload a product image to Vercel Blob')
            return False, 'The product picture could not be saved to cloud storage.'
        execute("UPDATE items SET image_url=%s WHERE id=%s", (uploaded.url, item_id))
        old_url = old_image.get('image_url') if old_image else None
        if old_url and old_url != uploaded.url:
            try:
                blob.delete_blob(old_url)
            except blob.BlobError:
                app.logger.warning('Product picture was updated, but its previous Blob could not be removed.')
        return True, ""

    for old_ext in ("jpg", "png", "webp"):
        old_path = UPLOAD_DIR / f"item-{int(item_id)}.{old_ext}"
        if old_path.exists():
            old_path.unlink()
    image.save(UPLOAD_DIR / f"item-{int(item_id)}.{target_ext}", **options)
    return True, ""


def redirect_by_role(user):
    if user["role"] in ("admin", "staff"):
        return redirect(url_for("home"))
    if user["role"] == "supplier":
        return redirect(url_for("supplier_portal"))
    return redirect(url_for("shop"))


@app.route("/")
def index():
    user = user_now()
    if user:
        return redirect_by_role(user)
    return redirect(url_for("shop" if SITE_MODE == 'customer' else "login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    ensure_auth_recovery_schema()
    required_role = request.args.get("for", "")
    allowed_login_roles = ("customer",) if SITE_MODE == 'customer' else ("admin", "staff")
    if SITE_MODE == 'customer':
        required_role = 'customer'
    elif required_role not in allowed_login_roles:
        required_role = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = fetch_one("SELECT * FROM users WHERE username=%s", (username,))
        valid = False
        if user:
            try:
                valid = check_password_hash(user["password_hash"], password)
            except (ValueError, TypeError):
                valid = False
        if valid and user["role"] not in allowed_login_roles:
            flash("This account type cannot sign in on this website.", "error")
        elif valid and required_role and user["role"] != required_role:
            flash(f"This is the {required_role.title()} login. Please use the matching account.", "error")
        elif valid:
            saved_cart = session.get("cart")
            session.clear()
            if saved_cart:
                session["cart"] = saved_cart
            session["uid"] = user["id"]
            session.permanent = False
            return redirect_by_role(user)
        else:
            flash("Invalid username or password.", "error")
    return render_template("login.html", required_role=required_role)


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been signed out.")
    return redirect(url_for("login"))


@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    ensure_auth_recovery_schema()
    message = "If an account matches that email, a password reset link will be sent shortly."
    if request.method == 'POST':
        check_payment_csrf()
        email = request.form.get('email', '').strip().lower()
        if valid_email(email):
            role_filter = "role='customer'" if SITE_MODE == 'customer' else "role IN ('admin','staff')"
            user = fetch_one(
                f"SELECT id,email FROM users WHERE lower(email)=lower(%s) AND {role_filter} LIMIT 1",
                (email,),
            )
            if user:
                recent = fetch_one(
                    "SELECT COUNT(*) AS n FROM password_reset_tokens "
                    "WHERE user_id=%s AND created_at > CURRENT_TIMESTAMP - INTERVAL '1 hour'",
                    (user['id'],),
                )
                if int(recent['n'] or 0) < 3:
                    raw_token = secrets.token_urlsafe(32)
                    token_hash = hashlib.sha256(raw_token.encode('utf-8')).hexdigest()
                    conn = db_connect()
                    try:
                        with conn.cursor() as cur:
                            cur.execute(
                                "UPDATE password_reset_tokens SET used_at=CURRENT_TIMESTAMP "
                                "WHERE user_id=%s AND used_at IS NULL", (user['id'],)
                            )
                            cur.execute(
                                "INSERT INTO password_reset_tokens(token_hash,user_id,expires_at) "
                                "VALUES(%s,%s,CURRENT_TIMESTAMP + INTERVAL '30 minutes')",
                                (token_hash, user['id']),
                            )
                        conn.commit()
                    except Exception:
                        conn.rollback()
                        raise
                    finally:
                        conn.close()
                    public_url = os.getenv('BUKUMA_PUBLIC_URL', '').strip().rstrip('/')
                    reset_url = (public_url + url_for('reset_password') if public_url else url_for('reset_password', _external=True))
                    reset_url += '?' + urlencode({'token': raw_token})
                    send_password_reset_email(email, reset_url)
        flash(message, 'ok')
        return redirect(url_for('forgot_password'))
    return render_template('forgot_password.html', csrf_token=form_csrf_token())


@app.route('/reset-password', methods=['GET', 'POST'])
def reset_password():
    ensure_auth_recovery_schema()
    raw_token = request.values.get('token', '').strip()
    token_hash = hashlib.sha256(raw_token.encode('utf-8')).hexdigest() if raw_token else ''
    token_row = fetch_one(
        "SELECT user_id FROM password_reset_tokens "
        "WHERE token_hash=%s AND used_at IS NULL AND expires_at > CURRENT_TIMESTAMP",
        (token_hash,),
    ) if token_hash else None
    if not token_row:
        return render_template('reset_password.html', valid_token=False, csrf_token=form_csrf_token()), 400
    if request.method == 'POST':
        check_payment_csrf()
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')
        if len(password) < 12:
            flash('Use a password with at least 12 characters.', 'error')
        elif password != confirm_password:
            flash('The passwords do not match.', 'error')
        else:
            conn = db_connect()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT user_id FROM password_reset_tokens WHERE token_hash=%s "
                        "AND used_at IS NULL AND expires_at > CURRENT_TIMESTAMP FOR UPDATE",
                        (token_hash,),
                    )
                    current_token = cur.fetchone()
                    if not current_token:
                        conn.rollback()
                        return render_template('reset_password.html', valid_token=False, csrf_token=form_csrf_token()), 400
                    cur.execute(
                        "UPDATE users SET password_hash=%s WHERE id=%s",
                        (generate_password_hash(password, method='scrypt'), current_token['user_id']),
                    )
                    cur.execute(
                        "UPDATE password_reset_tokens SET used_at=CURRENT_TIMESTAMP "
                        "WHERE user_id=%s AND used_at IS NULL", (current_token['user_id'],)
                    )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
            flash('Your password was changed. You can now sign in.', 'ok')
            return redirect(url_for('login'))
    return render_template('reset_password.html', valid_token=True, csrf_token=form_csrf_token(), token=raw_token)


@app.route('/account', methods=['GET', 'POST'])
@role_required()
def account_profile():
    ensure_auth_recovery_schema()
    user = user_now()
    if request.method == 'POST':
        check_payment_csrf()
        email = request.form.get('email', '').strip().lower()
        current_password = request.form.get('current_password', '')
        if not valid_email(email):
            flash('Enter a valid email address for password recovery.', 'error')
        elif not check_password_hash(user['password_hash'], current_password):
            flash('Your current password did not match.', 'error')
        else:
            execute('UPDATE users SET email=%s WHERE id=%s', (email, user['id']))
            g._user = fetch_one('SELECT * FROM users WHERE id=%s', (user['id'],))
            flash('Recovery email saved.', 'ok')
            return redirect(url_for('account_profile'))
    return render_template('account.html', csrf_token=form_csrf_token())


@app.route("/register", methods=["GET", "POST"])
def register():
    ensure_auth_recovery_schema()
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        username = request.form.get("username", "").strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get("password", "")
        if not full_name or not username or not valid_email(email) or len(password) < 6:
            flash("Enter your name, username, valid email, and a password of at least 6 characters.", "error")
        elif fetch_one("SELECT id FROM users WHERE username=%s", (username,)):
            flash("That username is already taken.", "error")
        else:
            execute(
                "INSERT INTO users(username,password_hash,full_name,role,email) VALUES(%s,%s,%s,'customer',%s)",
                (username, generate_password_hash(password, method="scrypt"), full_name, email),
            )
            flash("Account created. Please log in.")
            return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/admin/user-accounts", methods=["GET", "POST"])
@role_required("admin")
def user_accounts():
    ensure_auth_recovery_schema()
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        username = request.form.get("username", "").strip()
        role = request.form.get("role", "").strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not full_name or not username or not valid_email(email):
            flash("Enter the employee's name, username, and a valid recovery email.", "error")
        elif len(full_name) > 150 or len(username) > 50:
            flash("Name must be 150 characters or fewer and username 50 characters or fewer.", "error")
        elif role not in ("admin", "staff"):
            flash("Choose either an admin or staff account.", "error")
        elif len(password) < 12:
            flash("Use a password with at least 12 characters for staff and admin accounts.", "error")
        elif password != confirm_password:
            flash("The passwords do not match.", "error")
        elif fetch_one("SELECT id FROM users WHERE username=%s", (username,)):
            flash("That username is already in use.", "error")
        else:
            try:
                execute(
                    "INSERT INTO users(username,password_hash,full_name,role,email) VALUES(%s,%s,%s,%s,%s)",
                    (username, generate_password_hash(password, method="scrypt"), full_name, role, email),
                )
            except Exception:
                if fetch_one("SELECT id FROM users WHERE username=%s", (username,)):
                    flash("That username is already in use.", "error")
                else:
                    raise
            else:
                flash(f"{role.title()} account created. Share the login details securely.", "ok")
                return redirect(url_for("user_accounts"))

    accounts = fetch_all(
        "SELECT id,username,full_name,role,email FROM users "
        "WHERE role IN ('admin','staff') ORDER BY role,full_name,username"
    )
    return render_template("user_accounts.html", accounts=accounts)


@app.route("/dashboard")
@role_required("admin", "staff")
def home():
    user = user_now()
    if user["role"] == "admin":
        stats = fetch_one(
            "SELECT COALESCE(SUM(total),0) sales FROM orders "
            "WHERE status='completed' AND DATE(completed_at)=CURRENT_DATE"
        )
        pending = fetch_one("SELECT COUNT(*) n FROM orders WHERE status IN ('pending','ready')")
        low_stock = fetch_one("SELECT COUNT(*) n FROM items WHERE active=1 AND stock<=reorder_level")
        purchases = fetch_one("SELECT COUNT(*) n FROM purchases WHERE status IN ('ordered','delivered')")
        low_items = fetch_all(
            "SELECT name,category,stock,unit,reorder_level FROM items "
            "WHERE active=1 AND stock<=reorder_level ORDER BY stock-reorder_level LIMIT 30"
        )
        return render_template(
            "dashboard.html", role="admin", stats={
                "sales": stats["sales"], "pending": pending["n"],
                "low_stock": low_stock["n"], "purchases": purchases["n"],
            }, low_items=low_items,
        )

    today = fetch_one(
        "SELECT COUNT(*) orders,COALESCE(SUM(total),0) revenue FROM orders "
        "WHERE status='completed' AND DATE(completed_at)=CURRENT_DATE"
    )
    open_orders = fetch_one("SELECT COUNT(*) n FROM orders WHERE status IN ('pending','ready')")
    month = fetch_one(
        "SELECT COALESCE(SUM(total),0) revenue FROM orders "
        "WHERE status='completed' AND completed_at>=date_trunc('month', CURRENT_DATE)"
    )
    recent_sales = fetch_all(
        "SELECT id,completed_at,customer_name,payment_method,total FROM orders "
        "WHERE status='completed' ORDER BY completed_at DESC,id DESC LIMIT 8"
    )
    return render_template(
        "dashboard.html", role="staff", stats={
            "today_revenue": today["revenue"], "today_orders": today["orders"],
            "open_orders": open_orders["n"], "month_revenue": month["revenue"],
        }, low_items=[], recent_sales=recent_sales,
    )


@app.route("/inventory")
@role_required("admin")
def inventory():
    ensure_sku_column()
    ensure_pack_columns()
    category = request.args.get("cat", "")
    if category not in ("raw", "finished"):
        category = ""
    sql = "SELECT * FROM items WHERE active=1"
    params = ()
    if category:
        sql += " AND category=%s"
        params = (category,)
    items = fetch_all(sql + " ORDER BY category DESC,name", params)
    stats = fetch_one(
        "SELECT COUNT(*) products,COUNT(*) FILTER (WHERE stock<=reorder_level) low_stock,"
        "COALESCE(SUM(stock*cost),0) stock_value FROM items WHERE active=1"
    )
    # All pack variants, regardless of the active category filter.
    packs = fetch_all(
        "SELECT * FROM items WHERE active=1 AND category='finished' "
        "AND pack_grams IS NOT NULL ORDER BY product_family,pack_grams,id"
    )
    pack_groups = {}
    for pack in packs:
        pack_groups.setdefault(pack['product_family'], []).append(pack)
    families = []
    for family, variants in pack_groups.items():
        anchor = min(variants, key=lambda row: row['id'])
        families.append({
            'product_family': family,
            'sizes': len(variants),
            'gram_price': str(anchor['gram_price']) if anchor['gram_price'] is not None else '0',
            'existing_grams': [v['pack_grams'] for v in variants],
        })
    return render_template("inventory.html", items=items, category=category,
                           stats=stats, product_image_url=product_image_url,
                           families=families, pack_groups=pack_groups)


@app.route("/inventory/save", methods=["POST"])
@role_required("admin")
def inventory_save():
    ensure_sku_column()
    ensure_pack_columns()
    try:
        item_id = int(request.form.get('id') or 0)
        if item_id < 0:
            raise ValueError
    except (TypeError, ValueError):
        flash('Invalid inventory item ID.', 'error')
        return redirect(url_for('inventory'))
    name = request.form.get("name", "").strip()
    sku = request.form.get("sku", "").strip() or None
    category = request.form.get("category", "finished")
    unit = request.form.get("unit", "g").strip() or "g"
    price = as_decimal(request.form.get("price"))
    cost = as_decimal(request.form.get("cost"))
    reorder = as_decimal(request.form.get("reorder_level"))
    if (not name or category not in ('raw', 'finished') or
            min(price, cost, reorder) < 0 or
            max(price, cost) > Decimal('99999999.99') or
            reorder > Decimal('999999999.999')):
        flash('Enter a valid product, category, price, cost, and reorder level within the allowed limits.', 'error')
        return redirect(url_for("inventory"))
    if sku and fetch_one("SELECT id FROM items WHERE sku=%s AND id<>%s LIMIT 1", (sku, item_id)):
        flash("That SKU / barcode is already assigned to another product.", "error")
        return redirect(url_for("inventory"))
    if item_id:
        existing = fetch_one('SELECT * FROM items WHERE id=%s AND active=1', (item_id,))
        if not existing:
            flash('Inventory item no longer exists.', 'error')
            return redirect(url_for('inventory'))
        if existing.get('pack_grams') is not None:
            if not reorder.is_finite() or reorder != reorder.to_integral_value():
                flash('Pack reorder levels must be whole numbers.', 'error')
                return redirect(url_for('inventory'))
            # Preserve SKU-specific pack identity and pricing metadata. The
            # Separate pack forms handle selling price and the reference rate.
            # Cost can be entered independently for inventory valuation and reports.
            name, category, unit = existing['name'], 'finished', 'pack'
            price = existing['price']
        final_sku = sku or f"BC{item_id:06d}"
        execute(
            "UPDATE items SET name=%s,sku=%s,category=%s,unit=%s,price=%s,cost=%s,reorder_level=%s WHERE id=%s",
            (name, final_sku, category, unit, price, cost, reorder, item_id),
        )
        upload_ok, message = save_product_image(request.files.get("product_image"), item_id)
        if not upload_ok:
            flash(message, "error")
        else:
            flash("Item updated." + (" Product picture updated." if request.files.get("product_image") and request.files["product_image"].filename else ""))
    else:
        stock = as_decimal(request.form.get("stock"))
        if not Decimal('0') <= stock <= Decimal('999999999.999'):
            flash('Opening stock must be between 0 and 999999999.999.', 'error')
            return redirect(url_for("inventory"))
        conn = db_connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO items(name,sku,category,unit,price,cost,reorder_level,stock) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                    (name, sku, category, unit, price, cost, reorder, stock),
                )
                new_id = cur.fetchone()['id']
                final_sku = sku or f"BC{new_id:06d}"
                cur.execute("UPDATE items SET sku=%s WHERE id=%s", (final_sku, new_id))
                if stock:
                    cur.execute(
                        "INSERT INTO stock_movements(item_id,change_qty,reason,ref,user_id,created_at) VALUES(%s,%s,'opening balance',NULL,%s,NOW())",
                        (new_id, stock, session["uid"]),
                    )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        upload_ok, message = save_product_image(request.files.get("product_image"), new_id)
        if not upload_ok:
            flash(message, "error")
        else:
            flash("Item added." + (" Product picture uploaded." if request.files.get("product_image") and request.files["product_image"].filename else ""))
    return redirect(url_for("inventory"))



@app.route("/inventory/pack/create", methods=["POST"])
@role_required("admin")
def create_pack_size():
    """Add a pack; price = grams x selling price per gram. No costs/markup."""
    ensure_sku_column()
    ensure_pack_columns()
    try:
        family = request.form.get('product_family', '').strip()
        if not family or len(family) > 120:
            raise ValueError('Enter a product name (up to 120 characters).')
        # Reuse existing family spelling to avoid duplicate case variants.
        existing_family = fetch_one(
            'SELECT product_family FROM items WHERE LOWER(product_family)=LOWER(%s) '
            'AND pack_grams IS NOT NULL AND active=1 LIMIT 1', (family,)
        )
        if existing_family:
            family = existing_family['product_family']
        grams = pack_number(request.form.get('pack_grams'), 'grams per pack', maximum=100000)
        rate = pack_decimal(request.form.get('gram_price'), 'selling price per gram', '9999.9999', digits=4)
        price = price_from_grams(grams, rate)
        stock = pack_number(request.form.get('stock', '0') or '0', 'opening stock (packs)', minimum=0, maximum=10000000)
        reorder = pack_number(request.form.get('reorder_level', '5') or '5', 'low stock alert (packs)', minimum=0, maximum=10000000)
        if fetch_one(
            'SELECT id FROM items WHERE LOWER(product_family)=LOWER(%s) AND pack_grams=%s AND active=1 LIMIT 1',
            (family, grams)
        ):
            raise ValueError(f'{family} already has an active {grams}g pack. Edit its price per gram below.')
        name = f'{family} — {grams}g pack'
        if len(name) > 150:
            raise ValueError('Product name is too long when combined with the pack size.')
        conn = db_connect()
        try:
            with conn.cursor() as cur:
                # A separate row per pack size makes shop/POS/receipts use the
                # correct price, SKU and unit stock without special-case math.
                cur.execute(
                    'INSERT INTO items(name,sku,category,unit,price,cost,stock,reorder_level,active,'
                    'product_family,pack_grams,gram_price) '
                    "VALUES(%s,NULL,'finished','pack',%s,0,%s,%s,1,%s,%s,%s) RETURNING id",
                    (name, price, stock, reorder, family, grams, rate)
                )
                new_id = cur.fetchone()['id']
                cur.execute('UPDATE items SET sku=%s WHERE id=%s', (f'BC{new_id:06d}', new_id))
                if stock:
                    cur.execute(
                        'INSERT INTO stock_movements(item_id,change_qty,reason,ref,user_id,created_at) '
                        "VALUES(%s,%s,'opening balance',NULL,%s,NOW())",
                        (new_id, stock, session['uid'])
                    )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        upload = request.files.get('product_image')
        if upload and upload.filename:
            ok, message = save_product_image(upload, new_id)
            if not ok:
                flash('Pack created, but the picture could not be saved: ' + message, 'error')
        else:
            family_image_for_variant(family, new_id)
        flash(f'Added {name}: {grams}g × ₱{rate:.4f}/g = {money(price)} per pack.')
    except ValueError as exc:
        flash(str(exc), 'error')
    return redirect(url_for('inventory', cat='finished'))


@app.route("/inventory/pack/update", methods=["POST"])
@role_required("admin")
def update_pack_pricing():
    """Edit a single size's selling price per gram, recalculating pack price."""
    ensure_pack_columns()
    try:
        item_id = pack_number(request.form.get('id'), 'item ID', maximum=2147483647)
        rate = pack_decimal(request.form.get('gram_price'), 'selling price per gram', '9999.9999', digits=4)
        item = fetch_one(
            "SELECT id,name,pack_grams FROM items "
            "WHERE id=%s AND active=1 AND category='finished' AND pack_grams IS NOT NULL",
            (item_id,)
        )
        if not item:
            raise ValueError('Pack variation not found.')
        price = price_from_grams(item['pack_grams'], rate)
        execute(
            'UPDATE items SET gram_price=%s,price=%s,manual_pack_price=NULL WHERE id=%s',
            (rate, price, item_id)
        )
        flash(f'Updated {item["name"]}: {money(price)} per pack.')
    except ValueError as exc:
        flash(str(exc), 'error')
    return redirect(url_for('inventory', cat='finished'))


@app.route("/inventory/pack/reference", methods=["POST"])
@role_required("admin")
def update_pack_reference():
    """Explicitly apply one per-gram rate to all active packs of a family."""
    ensure_pack_columns()
    try:
        family = request.form.get('product_family', '').strip()
        if not family or len(family) > 120:
            raise ValueError('Choose a valid product family.')
        rate = pack_decimal(request.form.get('gram_price'), 'selling price per gram', '9999.9999', digits=4)
        conn = db_connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id,pack_grams FROM items "
                    "WHERE LOWER(product_family)=LOWER(%s) AND active=1 "
                    "AND pack_grams IS NOT NULL FOR UPDATE",
                    (family,)
                )
                variants = cur.fetchall()
                if not variants:
                    raise ValueError('Product family no longer exists.')
                updates = [(rate, price_from_grams(variant['pack_grams'], rate), variant['id'])
                           for variant in variants]
                cur.executemany(
                    'UPDATE items SET gram_price=%s,price=%s,manual_pack_price=NULL WHERE id=%s', updates
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        flash(f'Updated {len(variants)} pack sizes in {family} to ₱{rate:.4f}/g.')
    except ValueError as exc:
        flash(str(exc), 'error')
    return redirect(url_for('inventory', cat='finished'))


@app.route("/inventory/adjust", methods=["POST"])
@role_required("admin")
def adjust_stock():
    try:
        item_id = _positive_quantity(request.form.get('id'), 'item ID', 2147483647)
        delta = Decimal(str(request.form.get('change', '')).strip())
        if not delta.is_finite() or delta == 0:
            raise ValueError('Enter a nonzero, finite stock adjustment.')
        reason = request.form.get('reason', 'n/a').strip()[:150]
    except (ValueError, InvalidOperation) as exc:
        flash(str(exc), 'error')
        return redirect(url_for('inventory'))
    conn = db_connect()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT * FROM items WHERE id=%s AND active=1 FOR UPDATE', (item_id,))
            item = cur.fetchone()
            if not item:
                raise ValueError('This product no longer exists.')
            if item['unit'] == 'pack' and delta != delta.to_integral_value():
                raise ValueError('Pack inventory adjustments must be whole packs.')
            updated_stock = Decimal(str(item['stock'])) + delta
            if not Decimal('0') <= updated_stock <= Decimal('999999999.999'):
                raise ValueError('Stock must remain between 0 and 999999999.999.')
            if updated_stock < reserved_stock(cur, item_id):
                raise ValueError('This adjustment would reduce stock below quantities promised to pending orders.')
            # Use the same locked connection for both the change and audit entry.
            cur.execute('UPDATE items SET stock=stock+%s WHERE id=%s', (delta, item_id))
            cur.execute(
                'INSERT INTO stock_movements(item_id,change_qty,reason,ref,user_id,created_at) '
                "VALUES(%s,%s,%s,NULL,%s,NOW())",
                (item_id, delta, 'manual adjustment: ' + reason, session['uid']),
            )
        conn.commit()
        flash('Stock adjusted.')
    except ValueError as exc:
        conn.rollback()
        flash(str(exc), 'error')
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return redirect(url_for('inventory'))


@app.route("/inventory/archive", methods=["POST"])
@role_required("admin")
def archive_item():
    try:
        item_id = _positive_quantity(request.form.get('id'), 'item ID', 2147483647)
    except ValueError as exc:
        flash(str(exc), 'error')
        return redirect(url_for('inventory'))
    execute('UPDATE items SET active=0 WHERE id=%s', (item_id,))
    flash('Item archived.')
    return redirect(url_for("inventory"))


_SUPPLIER_ARCHIVE_READY = False
_SUPPLIER_ARCHIVE_LOCK = threading.Lock()


def ensure_supplier_archive_column():
    """Add a reversible supplier status field to existing Supabase databases."""
    global _SUPPLIER_ARCHIVE_READY
    if _SUPPLIER_ARCHIVE_READY:
        return
    with _SUPPLIER_ARCHIVE_LOCK:
        if _SUPPLIER_ARCHIVE_READY:
            return
        conn = db_connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "ALTER TABLE suppliers ADD COLUMN IF NOT EXISTS "
                    "active SMALLINT NOT NULL DEFAULT 1 CHECK (active IN (0,1))"
                )
            conn.commit()
            _SUPPLIER_ARCHIVE_READY = True
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def supplier_csrf_token():
    if 'supplier_action_csrf' not in session:
        session['supplier_action_csrf'] = secrets.token_urlsafe(32)
    return session['supplier_action_csrf']


def check_supplier_csrf():
    expected = session.get('supplier_action_csrf', '')
    actual = request.form.get('csrf_token', '')
    if not expected or not hmac.compare_digest(expected, actual):
        abort(400, 'Form expired. Refresh the supplier list and try again.')


@app.route("/suppliers", methods=["GET", "POST"])
@role_required("admin")
def suppliers():
    ensure_supplier_archive_column()
    if request.method == "POST":
        action = request.form.get('action', 'save')
        if action in {'archive', 'restore'}:
            check_supplier_csrf()
            try:
                supplier_id = int(request.form.get('id', ''))
            except (TypeError, ValueError):
                abort(400, 'Invalid supplier id.')
            existing = fetch_one(
                "SELECT id,name,active FROM suppliers WHERE id=%s", (supplier_id,)
            )
            if not existing:
                flash('Supplier record was not found. Refresh the list and try again.', 'error')
            else:
                active = action == 'restore'
                if bool(existing['active']) == active:
                    flash('Supplier is already ' + ('active.' if active else 'archived.'))
                else:
                    execute(
                        "UPDATE suppliers SET active=%s WHERE id=%s",
                        (int(active), supplier_id),
                    )
                    flash(
                        f"Supplier {existing['name']} {'restored' if active else 'archived'}. "
                        "Purchase history and linked accounts were preserved."
                    )
            return redirect(url_for('suppliers'))

        supplier_id = int(request.form.get("id") or 0)
        name = request.form.get("name", "").strip()
        contact = request.form.get("contact", "").strip()
        phone = request.form.get("phone", "").strip()
        address = request.form.get("address", "").strip()
        if not name:
            flash("Supplier name is required.", "error")
        elif supplier_id:
            existing = fetch_one("SELECT id FROM suppliers WHERE id=%s", (supplier_id,))
            if not existing:
                flash("Supplier record was not found. Refresh the list and try again.", "error")
            else:
                conn = db_connect()
                try:
                    with conn.cursor() as cur:
                        cur.execute(
                            "UPDATE suppliers SET name=%s,contact=%s,phone=%s,address=%s WHERE id=%s",
                            (name, contact, phone, address, supplier_id),
                        )
                        # Keep the linked supplier login display name in sync.
                        cur.execute(
                            "UPDATE users SET full_name=%s WHERE supplier_id=%s AND role='supplier'",
                            (name, supplier_id),
                        )
                    conn.commit()
                    flash("Supplier details updated.")
                except Exception:
                    conn.rollback()
                    raise
                finally:
                    conn.close()
        else:
            execute(
                "INSERT INTO suppliers(name,contact,phone,address) VALUES(%s,%s,%s,%s)",
                (name, contact, phone, address),
            )
            flash("Supplier added.")
        return redirect(url_for("suppliers"))
    records = fetch_all(
        "SELECT id,name,contact,phone,address,active FROM suppliers "
        "ORDER BY active DESC,name"
    )
    return render_template(
        "suppliers.html", suppliers=records, supplier_csrf=supplier_csrf_token()
    )


@app.route("/pos", methods=["GET", "POST"])
@role_required("staff")
def pos():
    ensure_sku_column()
    ensure_pack_columns()
    ensure_payment_columns()
    ensure_order_sale_type_column()
    if request.method == "POST":
        items = fetch_all(available_stock_query() +
                          "WHERE i.active=1 AND i.category='finished' ORDER BY i.name")
        lines = []
        total = Decimal("0")
        for item in items:
            raw_qty = request.form.get(f"qty_{item['id']}", "0")
            try:
                qty = Decimal(str(raw_qty).strip())
            except (InvalidOperation, TypeError, ValueError):
                flash('Enter valid numeric quantities.', 'error')
                return redirect(url_for('pos'))
            if not qty.is_finite() or qty < 0:
                flash('Product quantities cannot be negative, NaN, or infinite.', 'error')
                return redirect(url_for('pos'))
            if qty > 0:
                if item['unit'] == 'pack' and qty != qty.to_integral_value():
                    flash(f'Please select whole packs for {item["name"]}.', 'error')
                    return redirect(url_for('pos'))
                if Decimal(str(item["price"])) <= 0:
                    flash(f"Set a valid selling price for {item['name']} in Inventory before selling it.", "error")
                    return redirect(url_for("pos"))
                if qty > Decimal(str(item["available_stock"])):
                    flash(f"Not enough unreserved stock for {item['name']}.", "error")
                    return redirect(url_for("pos"))
                lines.append((item, qty))
                total += qty * Decimal(str(item["price"]))
        if not lines:
            flash("Add at least one item.", "error")
            return redirect(url_for("pos"))
        method = request.form.get("payment_method", "cash").lower().strip()
        if method not in ("cash", "gcash"):
            flash("Choose Cash or GCash as the payment method.", "error")
            return redirect(url_for("pos"))
        sale_type = request.form.get('sale_type', 'walk-in').strip().lower()
        if sale_type not in ('reservation', 'walk-in'):
            flash('Choose Reservation or Walk-in for the sale type.', 'error')
            return redirect(url_for('pos'))
        customer_name = request.form.get('customer_name', '').strip()
        if sale_type == 'reservation' and not customer_name:
            flash('Enter the customer name for a reservation.', 'error')
            return redirect(url_for('pos'))
        if sale_type == 'walk-in' and not customer_name:
            customer_name = 'Walk-in'
        if method == 'gcash':
            if not gcash_settings()['configured']:
                flash('GCash must be configured by an administrator before it can be used.', 'error')
                return redirect(url_for('pos'))
            if request.form.get('gcash_confirmed') != 'yes':
                flash('Verify that the GCash payment was received before completing the sale.', 'error')
                return redirect(url_for('pos'))
            try:
                gcash_ref = valid_gcash_reference(request.form.get('gcash_reference', ''))
            except ValueError as exc:
                flash(str(exc), 'error')
                return redirect(url_for('pos'))
        else:
            gcash_ref = ''
        tendered = as_decimal(request.form.get("tendered"))
        if method == "cash" and tendered < total:
            flash("Cash tendered is less than the total.", "error")
            return redirect(url_for("pos"))
        conn = db_connect()
        try:
            with conn.cursor() as cur:
                # Lock stock rows to reduce the chance of overselling on two tills.
                for item, qty in sorted(lines, key=lambda pair: pair[0]['id']):
                    cur.execute("SELECT stock FROM items WHERE id=%s FOR UPDATE", (item["id"],))
                    current = cur.fetchone()
                    if not current or Decimal(str(current["stock"])) - reserved_stock(cur, item['id']) < qty:
                        raise ValueError(f"Not enough unreserved stock for {item['name']}.")
                cur.execute(
                "INSERT INTO orders(customer_name,sale_type,channel,status,payment_method,payment_status,total,created_at,completed_at) "
                "VALUES(%s,%s,'pos','completed',%s,'paid',%s,NOW(),NOW()) RETURNING id",
                (customer_name, sale_type, method, total),
                )
                order_id = cur.fetchone()['id']
                if method == 'gcash' and gcash_ref:
                    cur.execute('UPDATE orders SET gcash_reference=%s WHERE id=%s', (gcash_ref, order_id))
                for item, qty in lines:
                    cur.execute("INSERT INTO order_items(order_id,item_id,qty,price) VALUES(%s,%s,%s,%s)", (order_id, item["id"], qty, item["price"]))
                    move_stock(conn, item["id"], -qty, "sale", f"order #{order_id}", session["uid"])
            conn.commit()
        except ValueError as exc:
            conn.rollback()
            flash(str(exc), "error")
            return redirect(url_for("pos"))
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        receipt_history = dict(session.get("pos_receipt", {}))
        receipt_history[str(order_id)] = {
            "tendered": str(tendered) if method == "cash" else None,
            "change": str(tendered - total) if method == "cash" else None,
        }
        # Reassign nested data so Flask saves changes on subsequent sales.
        session["pos_receipt"] = dict(list(receipt_history.items())[-10:])
        flash(f"Sale #{order_id} recorded. Total {money(total)}" + (f" · Change {money(tendered-total)}" if method == "cash" else ""))
        return redirect(url_for("receipt", order_id=order_id))

    products = fetch_all(available_stock_query() +
                         "WHERE i.active=1 AND i.category='finished' ORDER BY i.name")
    today_stats = fetch_one(
        "SELECT COUNT(*) transactions,COALESCE(SUM(total),0) revenue "
        "FROM orders WHERE status='completed' AND channel='pos' AND DATE(completed_at)=CURRENT_DATE"
    )
    recent_sales = fetch_all(
        "SELECT id,customer_name,sale_type,completed_at,total,payment_method FROM orders "
        "WHERE status='completed' AND channel='pos' ORDER BY completed_at DESC,id DESC LIMIT 8"
    )
    return render_template(
        "pos.html", items=products, product_image_url=product_image_url,
        today_stats=today_stats, recent_sales=recent_sales,
        gcash=gcash_settings(),
    )


@app.route("/orders")
@role_required("staff")
def orders():
    ensure_payment_columns()
    ensure_delivery_columns()
    status = request.args.get("status", "")
    statuses = {"pending", "ready", "completed", "cancelled"}
    sql = "SELECT * FROM orders"
    params = ()
    if status in statuses:
        sql += " WHERE status=%s"
        params = (status,)
    records = fetch_all(sql + " ORDER BY id DESC LIMIT 200", params)
    return render_template("orders.html", orders=records, status=status,
                           csrf_token=form_csrf_token())


@app.route("/orders/shipping", methods=["POST"])
@role_required("staff")
def order_shipping():
    ensure_delivery_columns()
    check_payment_csrf()
    try:
        order_id = _positive_quantity(request.form.get('id', ''), 'order ID', 2147483647)
        raw_fee = request.form.get('shipping_fee', '').strip()
        if not raw_fee:
            raise ValueError('Enter the J&T delivery fee for this address.')
        try:
            fee = Decimal(raw_fee)
        except (InvalidOperation, ValueError):
            raise ValueError('Enter a numeric J&T delivery fee.') from None
        if not fee.is_finite() or fee < 0 or fee > Decimal('999999999.99') or fee != fee.quantize(Decimal('0.01')):
            raise ValueError('Enter a valid J&T delivery fee of 0 or more.')
        tracking = request.form.get('tracking_number', '').strip()
        if len(tracking) > 80 or (tracking and not re.fullmatch(r'[A-Za-z0-9 -]+', tracking)):
            raise ValueError('Enter a valid J&T tracking number (up to 80 letters, numbers, spaces or dashes).')
    except ValueError as exc:
        flash(str(exc), 'error')
        return redirect(url_for('orders'))

    conn = db_connect()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT * FROM orders WHERE id=%s FOR UPDATE', (order_id,))
            order = cur.fetchone()
            if not order or order['channel'] != 'online' or not order.get('delivery_address'):
                raise ValueError('This order has no saved delivery address for a J&T quote.')
            old_fee = Decimal(str(order.get('shipping_fee') or 0))
            changed_fee = fee != old_fee
            if changed_fee and (order.get('payment_status') == 'paid' or order.get('gcash_reference') or order.get('tracking_number')):
                raise ValueError('The delivery fee cannot be changed after GCash payment or shipment tracking has started.')
            if order['status'] in ('completed', 'cancelled') and (changed_fee or tracking != (order.get('tracking_number') or '')):
                raise ValueError('Shipping details for completed or cancelled orders are locked.')
            cur.execute(
                'UPDATE orders SET shipping_fee=%s,shipping_fee_confirmed=1,tracking_number=%s, '
                'total=(SELECT COALESCE(SUM(qty*price),0) FROM order_items WHERE order_id=%s)+%s '
                'WHERE id=%s',
                (fee, tracking or None, order_id, fee, order_id),
            )
        conn.commit()
        flash(f'J&T details saved for order #{order_id}. The customer total includes the delivery fee.')
    except ValueError as exc:
        conn.rollback()
        flash(str(exc), 'error')
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return redirect(url_for('orders'))


@app.route("/orders/status", methods=["POST"])
@role_required("staff")
def order_status():
    ensure_payment_columns()
    ensure_delivery_columns()
    check_payment_csrf()
    try:
        order_id = _positive_quantity(request.form.get('id', ''), 'order ID', 2147483647)
    except ValueError as exc:
        flash(str(exc), 'error')
        return redirect(url_for('orders'))
    new_status = request.form.get("status", "")
    if new_status not in ("ready", "completed", "cancelled"):
        flash("Invalid order status.", "error")
        return redirect(url_for("orders"))
    conn = db_connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM orders WHERE id=%s FOR UPDATE", (order_id,))
            order = cur.fetchone()
            if not order or order["status"] in ("completed", "cancelled"):
                raise ValueError("This order can no longer be changed.")
            if order['channel'] == 'online' and new_status in ('ready', 'completed') and not order.get('shipping_fee_confirmed'):
                raise ValueError('Confirm the J&T delivery fee before preparing or completing this order.')
            if order['channel'] == 'online' and new_status == 'completed' and order.get('delivery_address') and not order.get('tracking_number'):
                raise ValueError('Save the J&T tracking number before completing this delivery order.')
            if new_status == "completed":
                if order['payment_method'] == 'gcash' and request.form.get('gcash_verified') != 'yes':
                    raise ValueError('Verify that the GCash payment was received before completing this order.')
                cur.execute(
                    "SELECT oi.item_id,oi.qty,i.name,i.stock FROM order_items oi "
                    "JOIN items i ON i.id=oi.item_id WHERE oi.order_id=%s ORDER BY oi.item_id FOR UPDATE", (order_id,)
                )
                lines = cur.fetchall()
                for line in lines:
                    if Decimal(str(line["qty"])) > Decimal(str(line["stock"])):
                        raise ValueError(f"Insufficient stock for {line['name']}.")
                for line in lines:
                    move_stock(conn, line["item_id"], -Decimal(str(line["qty"])), "sale", f"order #{order_id}", session["uid"])
                cur.execute(
                    "UPDATE orders SET status='completed',payment_status='paid',completed_at=NOW() WHERE id=%s",
                    (order_id,),
                )
            else:
                cur.execute("UPDATE orders SET status=%s WHERE id=%s", (new_status, order_id))
        conn.commit()
        flash(f"Order #{order_id} marked {new_status}.")
    except ValueError as exc:
        conn.rollback()
        flash(str(exc), "error")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return redirect(url_for("orders"))


@app.route("/receipt/<int:order_id>")
@role_required(*(("customer",) if SITE_MODE == 'customer' else ("staff", "admin")))
def receipt(order_id):
    ensure_payment_columns()
    ensure_delivery_columns()
    user = user_now()
    order = fetch_one("SELECT * FROM orders WHERE id=%s", (order_id,))
    if not order or (user["role"] == "customer" and order["customer_id"] != user["id"]):
        abort(404)
    lines = fetch_all(
        "SELECT oi.*,i.name,i.unit FROM order_items oi JOIN items i ON i.id=oi.item_id WHERE oi.order_id=%s",
        (order_id,),
    )
    receipt_payment = session.get("pos_receipt", {}).get(str(order_id))
    return render_template("receipt.html", order=order, lines=lines, receipt_payment=receipt_payment)


@app.route("/shop")
def shop():
    ensure_sku_column()
    ensure_pack_columns()
    products = fetch_all(available_stock_query() +
                         "WHERE i.active=1 AND i.category='finished' ORDER BY i.name")
    return render_template("shop.html", items=products, product_image_url=product_image_url)


def _positive_quantity(raw, name='quantity', maximum=1000000):
    try:
        qty = int(str(raw).strip())
    except (TypeError, ValueError):
        raise ValueError(f'Enter a whole number for {name}.') from None
    if not 1 <= qty <= maximum:
        raise ValueError(f'{name.capitalize()} must be between 1 and {maximum}.')
    return qty


@app.route("/cart/add", methods=["POST"])
def cart_add():
    try:
        item_id = _positive_quantity(request.form.get('item_id'), 'product ID', 2147483647)
        qty = _positive_quantity(request.form.get('qty', 1))
        product = fetch_one(available_stock_query() +
                            "WHERE i.id=%s AND i.active=1 AND i.category='finished'", (item_id,))
        if not product:
            raise ValueError('That product is not available.')
        cart_data = session.get('cart', {}).copy()
        previous = int(cart_data.get(str(item_id), 0))
        if previous + qty > int(Decimal(str(product['available_stock']))):
            raise ValueError('Not enough stock for the quantity already in your cart plus this request.')
        cart_data[str(item_id)] = previous + qty
        session['cart'] = cart_data
        flash('Added to cart.')
    except ValueError as exc:
        flash(str(exc), 'error')
    return redirect(url_for('shop'))


@app.route("/cart", methods=["GET", "POST"])
def cart():
    if request.method == 'POST':
        existing_cart = session.get('cart', {})
        updated = {}
        try:
            for item_id, old_qty in existing_cart.items():
                raw = str(request.form.get(f'qty_{item_id}', old_qty)).strip()
                if raw == '0':
                    continue
                qty = _positive_quantity(raw)
                item = fetch_one(available_stock_query() + 'WHERE i.id=%s AND i.active=1', (item_id,))
                if not item or qty > int(Decimal(str(item['available_stock']))):
                    raise ValueError('An item in the cart is unavailable or exceeds current stock.')
                updated[item_id] = qty
        except ValueError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('cart'))
        session['cart'] = updated
        flash('Cart updated.')
        return redirect(url_for('cart'))
    items = []
    total = Decimal('0')
    for item_id, qty in session.get('cart', {}).items():
        item = fetch_one('SELECT * FROM items WHERE id=%s AND active=1', (item_id,))
        if item:
            item['qty'] = int(qty)
            item['subtotal'] = Decimal(str(item['price'])) * int(qty)
            total += item['subtotal']
            items.append(item)
    return render_template('cart.html', items=items, total=total)


@app.route("/checkout", methods=["POST"])
@role_required("customer")
def checkout():
    ensure_payment_columns()
    ensure_delivery_columns()
    user = user_now()
    cart_data = session.get('cart', {})
    if not cart_data:
        flash('Your cart is empty.', 'error')
        return redirect(url_for('shop'))
    channel = 'online'
    delivery_phone = request.form.get('delivery_phone', '').strip()
    delivery_address = request.form.get('delivery_address', '').strip()
    if not delivery_phone or len(delivery_phone) > 40:
        flash('Enter a delivery phone number (up to 40 characters).', 'error')
        return redirect(url_for('cart'))
    if not delivery_address or len(delivery_address) > 500:
        flash('Enter a complete delivery address (up to 500 characters).', 'error')
        return redirect(url_for('cart'))
    payment = request.form.get('payment_method', 'cash').lower().strip()
    if payment not in ('cash', 'gcash'):
        flash('Choose Cash or GCash.', 'error')
        return redirect(url_for('cart'))
    if payment == 'gcash' and not gcash_settings()['configured']:
        flash('GCash is not configured. Choose Cash or ask an administrator to set up the QR.', 'error')
        return redirect(url_for('cart'))
    try:
        quantities = {
            _positive_quantity(k, 'product ID', 2147483647): _positive_quantity(v)
            for k, v in cart_data.items()
        }
    except ValueError as exc:
        flash(str(exc), 'error')
        return redirect(url_for('cart'))
    conn = db_connect()
    try:
        with conn.cursor() as cur:
            lines = []
            total = Decimal('0')
            # Take locks in a consistent order. The stored price, not the browser
            # preview, is always the authoritative amount being charged.
            for item_id in sorted(quantities):
                cur.execute('SELECT * FROM items WHERE id=%s AND active=1 AND category=%s FOR UPDATE',
                            (item_id, 'finished'))
                item = cur.fetchone()
                qty = quantities[item_id]
                if not item:
                    raise ValueError('A product in your cart is unavailable.')
                if Decimal(str(item['stock'])) - reserved_stock(cur, item_id) < qty:
                    raise ValueError('This product has insufficient unreserved stock. Please lower the quantity.')
                if Decimal(str(item['price'])) <= 0:
                    raise ValueError(f'Selling price is not set for {item["name"]}.')
                lines.append((item, qty))
                total += Decimal(str(item['price'])) * qty
            cur.execute(
                'INSERT INTO orders(customer_id,customer_name,channel,status,payment_method,total,note,created_at,'
                'delivery_phone,delivery_address,shipping_fee,shipping_fee_confirmed) '
                "VALUES(%s,%s,%s,'pending',%s,%s,%s,NOW(),%s,%s,0,0) RETURNING id",
                (user['id'], user['full_name'], channel, payment, total,
                 request.form.get('note', '')[:300], delivery_phone, delivery_address),
            )
            order_id = cur.fetchone()['id']
            for item, qty in lines:
                cur.execute('INSERT INTO order_items(order_id,item_id,qty,price) VALUES(%s,%s,%s,%s)',
                            (order_id, item['id'], qty, item['price']))
        conn.commit()
    except ValueError as exc:
        conn.rollback()
        flash(str(exc), 'error')
        return redirect(url_for('cart'))
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    session.pop('cart', None)
    flash(f'Order #{order_id} placed! The shop will confirm the J&T fee for your address.')
    if user['role'] == 'customer':
        return redirect(url_for('my_orders'))
    return redirect(url_for('receipt', order_id=order_id))


@app.route("/my-orders")
@role_required("customer")
def my_orders():
    ensure_payment_columns()
    ensure_delivery_columns()
    records = fetch_all(
        "SELECT id,created_at,total,status,payment_method,payment_status,gcash_reference,delivery_phone,delivery_address,"
        "shipping_fee,shipping_fee_confirmed,tracking_number FROM orders WHERE customer_id=%s ORDER BY id DESC",
        (session["uid"],),
    )
    return render_template("my_orders.html", orders=records)


@app.route("/supplier")
@role_required("supplier")
def supplier_portal():
    user = user_now()
    records = fetch_all(
        "SELECT id,status,total,created_at FROM purchases WHERE supplier_id=%s ORDER BY id DESC",
        (user["supplier_id"],),
    )
    return render_template("supplier.html", orders=records, user=user)


@app.route("/reports")
@role_required("admin", "staff")
def reports():
    from bukuma_report_dates import render_sales_report
    return render_sales_report(fetch_one, fetch_all, user_now)


def _safe_error_page(title, message):
    """Render critical errors without Jinja or database-backed context processors.

    If the database is down, trying to render error.html re-enters inject_globals()
    and may crash again. A self-contained response guarantees useful feedback.
    """
    from html import escape
    title, message = escape(str(title)), escape(str(message))
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<title>Bukuma Cacao · " + title + "</title>"
            "<style>body{margin:0;padding:36px 18px;background:#f6f2ed;color:#392318;"
            "font:16px/1.6 system-ui,sans-serif}.card{max-width:660px;margin:8vh auto;"
            "background:#fff;border:1px solid #ead8c9;border-radius:16px;padding:32px;"
            "box-shadow:0 10px 30px #46291710}h1{margin-top:0;font-size:26px}"
            "p{color:#6e5142}small{display:block;color:#84685a}a{color:#925b30}"
            "</style></head><body><main class=\"card\"><h1>" + title + "</h1><p>" + message + "</p>"
            "<small>For details, check the Vercel Function logs, or locally check "
            "instance/bukuma_server_errors.log and the Python command window.</small>"
            "<p><a href=\"/login\">Go to login</a></p></main></body></html>",
            500, {'Content-Type':'text/html; charset=utf-8'})


@app.errorhandler(psycopg.Error)
def database_error(error):
    app.logger.exception('Bukuma database exception: %s', error)
    code = getattr(error, 'sqlstate', None)
    if code == '28P01':
        message = 'PostgreSQL rejected the database password. Update the database credentials in the environment settings.'
    elif isinstance(error, psycopg.OperationalError) or (code and code.startswith('08')):
        message = 'Cannot connect to PostgreSQL. Check SUPABASE_DB_URL and confirm the Supabase project is available.'
    elif code == '3D000':
        message = 'The configured PostgreSQL database was not found. Check the database name in the connection URL.'
    elif code == '42P01':
        message = 'A required PostgreSQL table is missing. Apply setup_supabase.sql in the Supabase SQL Editor.'
    elif code == '42703':
        message = 'A required PostgreSQL column is missing. Review the schema and apply the documented migration.'
    elif code == '42501':
        message = 'The Supabase database account lacks permission for this operation. Check its schema and table permissions.'
    else:
        message = 'A database query failed. Check the private error log for the exact database error.'
    return _safe_error_page('Database connection or schema error', message)


@app.route('/favicon.ico')
def favicon():
    return send_from_directory(
        BASE_DIR / 'static', 'favicon.svg', mimetype='image/svg+xml', max_age=86400
    )


@app.errorhandler(500)
def unexpected_server_error(error):
    cause = getattr(error, 'original_exception', None) or error
    app.logger.error('Bukuma Cacao unexpected request error: %s', cause,
                     exc_info=(type(cause), cause, cause.__traceback__))
    return _safe_error_page('Internal Server Error', 'An unexpected application error occurred. Your data has not been reset.')


@app.errorhandler(413)
def too_large(_error):
    flash("The product picture is larger than 2 MB. Please choose a smaller image.", "error")
    return redirect(url_for("inventory"))


@app.route("/health")
def health():
    fetch_one("SELECT 1 AS ok")
    return {"status": "ok", "database": "connected"}



# BUKUMA_ADMIN_SALES_EXTENSION
from bukuma_admin_sales import register_admin_sales
register_admin_sales(app, db_connect, user_now, move_stock)

if __name__ == "__main__":
    host = os.getenv("FLASK_HOST", "127.0.0.1")
    port = int(os.getenv("FLASK_PORT", "5000"))
    app.run(host=host, port=port, debug=False)
