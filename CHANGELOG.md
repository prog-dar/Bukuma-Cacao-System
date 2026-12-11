# Corrective update — November 2026

- Fixed cart quantity aggregation and invalid number handling.
- Added reservation-aware availability throughout customer shop, POS, checkout and admin adjustments.
- Added consistent row-locking for online checkout and POS stock checks.
- Fixed dangerous hard-coded password fallback and ensured persistent unique secret key.
- Added duplicate GCash reference check (manual verification still required).
- Improved gross profit estimates when costs are unset.
- Repaired launcher and database-tool settings mismatch through db_config.bat.
- Included non-destructive database check and column repair script.
- Retained gram-based price-per-pack management, GCash QR and show/hide password templates.

# System audit — December 2026

- Replaced stale MySQL setup instructions with the active Supabase/PostgreSQL local workflow and system/data guide.
- Made the Windows launcher install requirements when its existing environment is missing app packages; removed the unrelated Tkinter prerequisite from web setup.
- Added an SVG site favicon and route for both staff and customer deployments.
- Updated database failure messages to use PostgreSQL SQLSTATEs and Supabase guidance.
- Added explicit SSL mode to the local database URL.
- Added reversible supplier archive/restore actions with CSRF protection and an additive PostgreSQL migration; purchase history and supplier-linked accounts remain intact.
- Changed customer checkout to collect delivery phone/address, use cash on delivery or GCash, add a staff-quoted location-based J&T fee, and show customers a J&T tracking link after staff records the waybill. Existing Supabase databases receive an additive order-column migration.
- Added email-based forgot-password and reset-password flows with one-time, expiring tokens, SMTP delivery, recovery-email profile settings, and additive Supabase schema migration.
# December 2026

- Added Reservation and Walk-in sale types to POS, recent sales, admin sales, receipts, and sales reports. Existing orders receive a safe Walk-in default.
