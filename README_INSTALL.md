# Run Bukuma Cacao locally on Windows

The current app uses Python/Flask and Supabase PostgreSQL. You do not need XAMPP or a local MySQL server.

## One-time setup

1. Install Python 3.10 or newer with `pip` and `venv`.
2. In Supabase, open **SQL Editor** and run `setup_supabase.sql` once for a new/empty schema. It creates tables only; it does not load sample accounts or business records. Do not run legacy `setup.sql`.
3. Copy `.env.example` to `.env` and fill in `SUPABASE_DB_URL` and `BUKUMA_SECRET_KEY`. Use your Supabase PostgreSQL connection URI with `sslmode=require`. Keep `.env` private; it is ignored by Git.
4. Double-click `start_bukuma_python.bat`. It creates `.venv` if needed, installs missing packages from `requirements.txt`, and starts the server.
5. Open `http://127.0.0.1:5000/`. Keep the command window open while using the app.

## Local uploads and accounts

Uploaded photos and the merchant QR are saved locally under `static/uploads/` and `instance/`. Vercel uses Blob for uploaded images because its function filesystem is temporary. Local accounts and orders use the same Supabase database as the deployed site.

## Troubleshooting

- **Dependency/import error:** run `INSTALL_REQUIREMENTS.bat`, then retry the launcher.
- **Database connection error:** verify the database URL in `.env`, the password, and `sslmode=require`. Never post the full connection string in screenshots or chat.
- **Missing table/column:** review the exact private server log, then apply the matching PostgreSQL schema change. Do not run MySQL repair scripts against Supabase.
- **Local log:** `instance/bukuma_server_errors.log`.

Legacy XAMPP documentation and scripts are retained for older installs but are not part of this Supabase setup.
