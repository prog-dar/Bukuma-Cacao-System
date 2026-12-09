# Bukuma Cacao — start here

This project is a Flask app with two deployment modes. It uses **Supabase PostgreSQL** for application data and **Vercel Blob** for uploaded product photos and the GCash QR image.

## Choose how to use it

- **Production:** use the two Vercel sites described in [README_VERCEL.md](README_VERCEL.md): staff/admin workspace and customer store.
- **Local Windows app:** follow [README_INSTALL.md](README_INSTALL.md). The local app reads a PostgreSQL connection from `.env`; it does not start XAMPP or MySQL.
- **System map and data guide:** see [SYSTEM_GUIDE.md](SYSTEM_GUIDE.md).

## Important files

- `app.py` — Flask routes, sign-in, inventory, orders, reports, checkout, and role checks.
- `setup_supabase.sql` — PostgreSQL tables, indexes, and views. Run this in Supabase SQL Editor for a new/empty schema.
- `requirements.txt` — Python packages used by the app.
- `vercel.json` — Vercel function settings.
- `.env.example` — local environment variable names and safe placeholders. Keep real credentials in ignored `.env` or the hosting provider's environment settings.

## Do not use the legacy MySQL tools with the active app

`setup.sql`, `db_config.bat`, `diagnose_bukuma.py`, and `repair_bukuma_columns.py` are retained for older MySQL/XAMPP installations. They do not configure or repair the current Supabase-backed application. Do not run `setup.sql` against Supabase.

For current schema errors, check Vercel Function logs or the local `instance/bukuma_server_errors.log`, then compare the Supabase schema with `setup_supabase.sql`.
