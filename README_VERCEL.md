# Deploy Bukuma Cacao on Vercel

This Flask application runs as a Vercel Python Function and uses Supabase PostgreSQL for persistent data. It supports two separate Vercel websites from this repository: a staff/admin workspace and a customer-only online store. Both websites use the same Supabase database and public Vercel Blob assets. Connect a **public** Vercel Blob store for product photos and the merchant QR image.

## Separate the staff and customer websites

Create two Vercel projects connected to this same Git repository and deployment branch. Set `BUKUMA_SITE_MODE=staff` in the existing staff/admin project. In the second project, set `BUKUMA_SITE_MODE=customer`; that deployment allows only the shop, customer sign-in/registration, cart, checkout, customer order history, and payment pages. Admin, staff, supplier, and inventory routes return 404 on the customer website. The staff website does not serve customer shop or registration routes.

Give each project its own domain in Vercel **Settings → Domains**. Set `BUKUMA_CUSTOMER_SITE_URL` on the staff project to the customer website's full HTTPS domain to show a “Customer store” link and redirect any old customer sign-in links. Set the database URL, `BUKUMA_SECRET_KEY`, and Blob configuration separately in both projects, using the same database and Blob store values. Keep the two deployments on the same Git branch so their code stays in sync.

The application defaults to `BUKUMA_SITE_MODE=staff`, so the existing Vercel project remains the team workspace when that variable is absent.

## Before deploying

1. Run `setup_supabase.sql` in the Supabase SQL Editor to create the PostgreSQL schema. This file creates tables and indexes but does not insert sample users or migrate local business data.
2. Import this repository into Vercel as a project.
3. In Supabase, open **Connect** and copy the transaction pooler URI for serverless use. Add it to Vercel as `SUPABASE_DB_URL` (or `DATABASE_URL`), with SSL required. The app disables automatic prepared statements for compatibility with Supabase's transaction pooler.
4. Create a **public** Blob store and connect it to the project. The connection supplies `BLOB_STORE_ID` and Vercel's rotating OIDC credentials. The app returns product-photo and payment-QR URLs directly to browsers, so the store must be public.
5. Add `BUKUMA_SECRET_KEY` as a Production environment variable, using a fresh, high-entropy value. Do not reuse a key from a local `instance/` folder or commit `.env`.
6. Add SMTP settings (`BUKUMA_SMTP_HOST`, `BUKUMA_SMTP_PORT`, `BUKUMA_SMTP_USERNAME`, `BUKUMA_SMTP_PASSWORD`, and `BUKUMA_SMTP_FROM`) to both projects if password-reset emails should be delivered. Port 587 uses STARTTLS by default; set `BUKUMA_SMTP_USE_SSL=1` when the provider requires implicit TLS. Set `BUKUMA_PUBLIC_URL` to the site's HTTPS domain if you want reset links to use a canonical URL.
7. Migrate existing local business data separately after reviewing the PostgreSQL schema and mapping. The schema script does not import local data or sample accounts. Deploy. Vercel detects Flask in `app.py`, installs `requirements.txt`, and applies `vercel.json`.

The app automatically enables secure session cookies on Vercel. On first inventory/shop use, it adds the `items.image_url` column to older databases; it creates the `app_settings` table for persistent GCash merchant settings. The database user therefore needs permission to add a column and create a table, or an administrator can apply those changes first.

Existing product photos in `static/uploads/` are copied to Blob when first displayed and their Blob URLs are saved in Supabase PostgreSQL. New product photos and GCash QR images are saved directly to Blob. GCash merchant labels and the QR image URL are stored in PostgreSQL.

The merchant QR and its labels from the local `instance/` folder are intentionally not deployed; configure the official QR again in **Admin → GCash Payment QR** after deployment.

## Security and data notes

- `instance/` and `db_config.bat` are excluded from Vercel deployments. They contain machine-local settings and may contain secrets; if any credentials in them were committed to a repository that others can access, rotate those credentials.
- `setup.sql` is the legacy MySQL setup and contains convenience/sample account data. Use `setup_supabase.sql` for the PostgreSQL schema. For an existing business database, migrate a backup after reviewing the mapping; do not import sample users over live data.
- Vercel deployment does not make the local XAMPP/MySQL server reachable. The configured database must be hosted remotely.
- Local development instructions are in [README_INSTALL.md](README_INSTALL.md); the page and table map is in [SYSTEM_GUIDE.md](SYSTEM_GUIDE.md).
