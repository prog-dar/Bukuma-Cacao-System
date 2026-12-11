# Bukuma Cacao system guide

## Application layout

| Area | Main pages | Access |
| --- | --- | --- |
| Customer store | Shop, sign-in/registration, cart, checkout, order history, GCash instructions | Customer site; signed-in customer for account/order actions |
| Staff workspace | Dashboard, POS, orders, sales reports | Staff and admin; staff actions are role-checked |
| Administration | Inventory/products, suppliers, GCash QR settings, user accounts, sales management | Admin |
| Supplier portal | Supplier purchase list | Supplier role (legacy route; not exposed by the split customer/staff site configuration) |

The customer store and staff workspace are separate Vercel projects using the same code and Supabase database. `BUKUMA_SITE_MODE` selects which route group is exposed. The staff project can link to the customer site with `BUKUMA_CUSTOMER_SITE_URL`.

## Data map

| Table/view | Purpose | Key relationships |
| --- | --- | --- |
| `users` | Admin, staff, customer, and supplier identities | `supplier_id` points to `suppliers` |
| `items` | Product/SKU catalog and stock | Referenced by order, purchase, and stock movement lines |
| `suppliers` | Supplier contact details and active/archive status | Referenced by `users` and `purchases`; archiving preserves linked history |
| `orders` | POS and online transactions, delivery address, per-order J&T fee, tracking number, status and payment details | `customer_id` points to `users` |
| `order_items` | Product, quantity, and saved sale price per order | Links `orders` and `items` |
| `stock_movements` | Stock change history with reason and actor | Links `items` and optionally `users` |
| `purchases` / `purchase_items` | Supplier purchase records and line items | Links suppliers, items, and purchase lines |
| `app_settings` | Persistent merchant QR URL and labels | Key/value settings; QR image itself lives in Blob on Vercel |
| `sale_deletion_audit` | Admin deletion reason and sale snapshot | Records removed sale details |
| `v_low_stock` / `v_sales_by_item` | Convenience reporting views | Derived from `items`, `orders`, and `order_items` |

`setup_supabase.sql` is the schema source for a fresh Supabase project. It creates schema objects but intentionally does not create users, sample data, or migrate the old MySQL database. Existing live data must be migrated with an explicit field mapping and reviewed before import.

## Runtime configuration

Configure these values in Vercel project settings or local `.env`:

| Variable | Purpose |
| --- | --- |
| `SUPABASE_DB_URL` | Supabase PostgreSQL connection URI (preferred; use TLS and a pooler URI suitable for serverless connections) |
| `BUKUMA_SECRET_KEY` | Long random Flask session-signing secret; set independently for each environment and keep private |
| `BUKUMA_SMTP_HOST`, `BUKUMA_SMTP_PORT`, `BUKUMA_SMTP_USERNAME`, `BUKUMA_SMTP_PASSWORD`, `BUKUMA_SMTP_FROM` | SMTP account used to deliver one-time password reset links; configure these in both Vercel projects (port 587 with STARTTLS, or set `BUKUMA_SMTP_USE_SSL=1` for implicit TLS) |
| `BUKUMA_PUBLIC_URL` | Optional canonical URL for that deployment, used as the base for reset links |
| `BUKUMA_SITE_MODE` | `staff` or `customer`; defaults to `staff` |
| `BUKUMA_CUSTOMER_SITE_URL` | Optional customer-site HTTPS URL shown/used by the staff deployment |
| `BLOB_STORE_ID` or `BLOB_READ_WRITE_TOKEN` | Vercel Blob configuration for uploaded product and payment images |
| `FLASK_HOST` / `FLASK_PORT` | Optional local development bind address and port |

Never commit `.env`, session-secret files, database URLs, access tokens, or private payment images. Use the least-privileged database role practical for each environment.

### Password recovery

Sign-in pages include a **Forgot password?** link. Customer accounts provide a recovery email during registration. Admins provide one when creating staff/admin accounts; existing users can add or update theirs from **My account** after signing in. The application adds the `users.email` column and `password_reset_tokens` table automatically on existing Supabase databases. Reset tokens are stored hashed, expire after 30 minutes, and can only be used once. Configure the SMTP variables above in both the staff and customer Vercel projects before relying on email delivery; without them the app still shows the same privacy-preserving confirmation but cannot send the email.

## Business workflows

- Inventory stock is tracked per SKU. Finished products can use pack sizes within a shared product family.
- POS and online orders store line prices at sale time so later catalog price changes do not rewrite past sales.
- POS sales can be marked as **Reservation** or **Walk-in**. Reservations require a customer name, and both the sale type and customer name appear separately in sales and reports. Existing orders without a type are classified as Walk-in.
- Pending/ready online orders reserve available stock. Staff completion changes physical stock; cancellation releases reservations.
- GCash is a QR display and manual verification workflow, not a payment gateway. Staff must verify receipt in the merchant account before marking an order paid/completed.
- Customer orders collect a delivery phone and address. Staff quote the destination-based J&T fee in Order Management; the fee is added to the order total. GCash payment stays unavailable until the fee is confirmed. Cash orders are cash on delivery.
- Staff arrange the parcel with J&T outside Bukuma, then save the waybill/tracking number. Customers can open J&T's official Track & Trace page from My Orders. J&T booking and rate calculation are not automated.
- Reports summarize completed sales. PostgreSQL date expressions are used by the report queries.

## Operational files

- `README_VERCEL.md` — Vercel/Supabase deployment setup.
- `README_INSTALL.md` — local Windows setup.
- `CHANGELOG.md` — code changes.
- `VALIDATION.md` — scope and limits of prior validation notes; not a substitute for checking live production logs.
- `instance/bukuma_server_errors.log` — private local error details. Vercel runtime errors are in the Vercel Function logs.

The XAMPP/MySQL era files (`setup.sql`, `db_config.bat`, `diagnose_bukuma.py`, and `repair_bukuma_columns.py`) remain for historical local installs. They are not the active schema or diagnostics for this Supabase application.
