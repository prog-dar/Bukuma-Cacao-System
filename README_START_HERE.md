# Bukuma Cacao — Connected package

## Update your existing project (recommended)
1. Stop the old Python server with Ctrl+C. Back up your project folder and export your database from phpMyAdmin.
2. Extract this ZIP to a temporary folder. Copy its contents into your existing project, replacing matching code files. Keep your existing instance/, static/uploads/, .venv/ and other assets.
3. Preserve your old custom settings: enter the same host, port, username and password in db_config.bat before launching. All Python tools and the desktop center now read it.
4. Run INSTALL_REQUIREMENTS.bat once (internet required). Python 3.10+ with Tcl/Tk is required.
5. Start MySQL in XAMPP. Run RUN_BUKUMA_COLUMN_REPAIR.bat to check/add missing fields. Use the repair tool for an existing database; do not import setup.sql over business data.
6. Double-click START_CONTROL_CENTER.bat. The project is selected automatically. Click Start All, then Open Website. Use only one launcher at a time.
7. Alternatively, start_bukuma_python.bat launches the website in a console. The default address is http://127.0.0.1:5000/.
8. Run RUN_BUKUMA_DIAGNOSIS.bat if a page fails. Read bukuma_diagnosis.txt or instance/bukuma_server_errors.log.

## Fresh installation only
Import setup.sql in phpMyAdmin for a new, empty bukuma_cacao database, then follow steps 3–7. Existing account passwords are preserved by updates; this package does not reset or bypass passwords.

## Connected components
- Tkinter desktop center → shared configuration → MySQL and Flask lifecycle/status.
- Flask → restored Jinja templates and CSS/JS → inventory, POS, shop, orders, receipts and reports.
- Diagnosis and additive schema repair → same db_config.bat settings.
- Cash and GCash only. Admin configures their official GCash merchant QR under GCash Payment QR. GCash references still require manual verification; no payment-provider API is connected.

## Fixes
Restored missing control-center module, all page templates and base CSS; normalized filenames; corrected the desktop project path; unified connection settings for direct Python and BAT launches; added connection timeouts; included SKU in additive repair; updated fresh-install schema with pack/GCash fields; fixed repeated-sale receipt session persistence and bounded receipt history; delayed browser opening until login responds.

No live Windows/XAMPP connection has been made from this environment. Local verification is documented in VALIDATION.md. Existing product photos and merchant QR data must remain in your installation.
