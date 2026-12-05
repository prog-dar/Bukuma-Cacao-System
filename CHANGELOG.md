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
