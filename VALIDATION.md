# Validation notes

This file records the scope of the latest source and configuration review. It does not claim that live transactions or database mutations were exercised.

## Checked

- Parsed active Python modules with the Python AST parser.
- Parsed all HTML/Jinja templates with the project virtual environment.
- Ran `git diff --check` on the working changes.
- Inspected the local Supabase URL without displaying credentials; host, pooler port, and database name are set. The app explicitly requires TLS for PostgreSQL connections.
- Reviewed recent Vercel function logs from the connected staff and customer projects: the pages examined returned HTTP 200 after the reports fix. Earlier logs showed `/favicon.ico` as 404; this update adds the icon route and asset.

## Not exercised

- No automated test suite was run for this audit.
- No live database writes, checkout, payment, or inventory mutations were performed.
- The local Python environment is missing `psycopg`, so the Flask app cannot currently launch from the existing `.venv` until `INSTALL_REQUIREMENTS.bat` installs `requirements.txt`.
- The current source changes have not yet been built or confirmed in a new Vercel deployment.

For local setup, see [README_INSTALL.md](README_INSTALL.md). For production setup, see [README_VERCEL.md](README_VERCEL.md). PostgreSQL schema is documented in `setup_supabase.sql`; legacy MySQL scripts do not apply to Supabase.
