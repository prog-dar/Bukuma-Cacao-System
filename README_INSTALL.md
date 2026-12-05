# Bukuma Cacao — Corrective Update (Python / Flask)

This is a **non-destructive code update** for the previously uploaded Bukuma Cacao application. It is NOT a replacement for your MySQL data. The package does not contain, reset, or overwrite your database, existing product images, or GCash merchant QR settings.

## Install on Windows (beginner-friendly)

1. Stop the Bukuma Python server (in its Command Prompt, press Ctrl+C).
2. In XAMPP, leave MySQL running. Go to **http://localhost/phpmyadmin**, select `bukuma_cacao`, then **Export → Quick → SQL → Go**. Save this backup safely.
3. Also copy your existing Bukuma project folder as a backup. **Do not delete** its `.venv`, `instance`, `static/uploads`, or `static/style.css`.
4. Unzip this update into a **temporary folder**, NOT on top of the project. Copy these into your existing Bukuma project:
   - `app.py` next to your old `app.py`
   - all files in `templates/` into the existing `templates/` directory
   - files in `static/` into `static/` **without deleting other assets**
   - `requirements.txt`
   - `start_bukuma_python.bat`, `control_panel.bat`, `db_config.bat`
   - `repair_bukuma_columns.py`, `RUN_BUKUMA_COLUMN_REPAIR.bat`, `diagnose_bukuma.py`, `RUN_BUKUMA_DIAGNOSIS.bat`
5. IMPORTANT: If you previously used a non-default MySQL host, port, user, password, or Flask port, enter the **same custom values** in the new `db_config.bat`. All launch and repair scripts now share these settings. If your XAMPP MySQL is on port 3307, change `DB_PORT=3306` to `DB_PORT=3307`.
6. With MySQL running, double-click `RUN_BUKUMA_COLUMN_REPAIR.bat` to **check** for missing columns. It will ask before making additive changes. Run it only after the backup.
7. Run `start_bukuma_python.bat`. Allow it to install requirements. Open **http://127.0.0.1:5000/** and sign in again. Existing sessions may be invalidated because the app now uses a different, installation-specific signing key.
8. Run `RUN_BUKUMA_DIAGNOSIS.bat` to check the database and visit Inventory, POS, Customer Shop, Orders and GCash Payment QR.

**Never import or re-import `setup.sql` to repair the existing database.** Use the additive repair script; it only adds columns that are missing.

## Changes included

- **No more generic failure on NaN / Infinity inputs:** prevents malformed price/quantity fields from triggering comparison errors.
- **Cart bug corrected:** adding more of an item respects the total amount already in the cart, and invalid cart changes are rejected without discarding the cart.
- **Reservation-aware stock:** packs promised to `pending`/`ready` customer orders are excluded from stock available in Shop and POS; checkout and POS re-check stock inside transactions. Canceled orders release reservations. Physical stock is still deducted only when orders are completed. Admin manual stock reductions cannot go below outstanding reservations.
- **Checkout consistency:** retrieves authoritative prices and locks stock rows before inserting orders, rather than relying on earlier cart-page prices.
- **Authentication:** removed the insecure hard-coded password bypass; uses password hashes from `users`. Uses a random session signing key saved in `instance/flask_session_secret.key` when `BUKUMA_SECRET_KEY` is not provided.
- **GCash:** avoids applying one reference to multiple orders in common scenarios. The payment QR must still be an official merchant or account QR. **Manual staff verification is required**; QR display is not a bank/payment gateway integration.
- **Reports:** where cost was never entered (for example, gram-priced packs with `cost=0`), the estimated gross-profit column now shows a dash instead of incorrectly treating all revenue as profit.
- **Launcher:** the application, database diagnostic, and non-destructive repair tool all read the same `db_config.bat` settings.
- **SQL compatibility:** READ COMMITTED transaction isolation avoids stale reservations during multi-item transactions on MySQL/MariaDB.

## Verify these flows

- Add a 100g pack at ₱0.80 per gram: price is ₱80.00.
- Put 3 packs into a cart when stock is 5. Adding another 3 should fail rather than resulting in 6.
- Place an online order for 2 packs. Available stock in the Shop and POS should drop by 2, though the physical stock stays unchanged until completion.
- Complete the order using Staff → Orders. Physical stock should go down by 2, and available stock should remain consistent.
- Cancel a pending order instead: available stock should rise, with no stock movement.
- With an official GCash QR configured, create a test GCash order, submit a reference, and verify payment from the actual receiving account **before** marking the order paid.
- Check login/register Show/Hide Password, receipts, and reports.

## Notes and limitations

- This update is statically checked and tested with mocked transactions, **not tested against your actual Windows/MySQL installation**. Test all flows with sample records before live use.
- Existing pending orders from before this update may already exceed stock. Those need manual staff review. This patch does not modify existing orders.
- The application still contains sample accounts in the original `setup.sql`. Before production use, replace default account passwords, disable/remove unused sample accounts and review authentication and CSRF security.
- Do not distribute the `instance` directory: it may contain session secrets and the business GCash QR configuration.
- If MySQL stops or you see a new error, run the diagnostic and inspect `instance/bukuma_server_errors.log`; hide credentials before sharing logs.
