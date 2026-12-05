# Deploy Bukuma Cacao on Vercel

This Flask application can run as a Vercel Python Function. Production data must live outside the function filesystem: use a reachable MySQL/MariaDB database and a **public** Vercel Blob store for product photos and the merchant QR image.

## Before deploying

1. Provision a remote MySQL/MariaDB database that permits connections from Vercel. Export/import your existing database separately; this deployment does not migrate local MySQL data.
2. In Vercel, import this repository as a project.
3. Create a **public** Blob store and connect it to the project. The connection supplies `BLOB_STORE_ID` and Vercel's rotating OIDC credentials. The app returns product-photo and payment-QR URLs directly to browsers, so the store must be public.
4. Add these Production environment variables in the Vercel project settings:
   - `DB_HOST`
   - `DB_PORT`
   - `DB_NAME`
   - `DB_USER`
   - `DB_PASS`
   - `BUKUMA_SECRET_KEY` — use a newly generated, high-entropy value; do not reuse the key from a local `instance/` folder.
5. Deploy. Vercel detects the Flask app in `app.py`, installs `requirements.txt`, and applies the function settings in `vercel.json`.

The app automatically enables secure session cookies on Vercel. On first inventory/shop use, it adds the `items.image_url` column to older databases; it creates the `app_settings` table for persistent GCash merchant settings. The database user therefore needs permission to add a column and create a table, or an administrator can apply those changes first.

Existing product photos in `static/uploads/` are copied to Blob when first displayed and their Blob URLs are saved in MySQL. New product photos and GCash QR images are saved directly to Blob. GCash merchant labels are stored in MySQL.

The merchant QR and its labels from the local `instance/` folder are intentionally not deployed; configure the official QR again in **Admin → GCash Payment QR** after deployment.

## Security and data notes

- `instance/` and `db_config.bat` are excluded from Vercel deployments. They contain machine-local settings and may contain secrets; if any credentials in them were committed to a repository that others can access, rotate those credentials.
- `setup.sql` contains convenience/sample account data. For an existing business database, migrate a backup of that database and do not import sample users over live data. Replace any sample passwords before opening the site to customers.
- Vercel deployment does not make the local XAMPP/MySQL server reachable. The configured database must be hosted remotely and secured independently.
- Vercel CLI deployment was not run from this workspace; deploy through the connected Vercel project after setting the database and Blob configuration above.
