# Verification

Passed on Python 3.12:
- All packaged Python modules compile.
- 10 control-center unit tests: discovery, settings, service dependencies, process ownership, HTTP health and lifecycle.
- Offline application smoke checks: pricing, finite inputs, cart bounds, checkout transactions, reservations, POS validation and template parsing.
- 5 Flask checks: login/static assets, one Flask service dependent on MySQL, template route links, cash/change persistence across two sales, controlled database-offline responses. Database operations are mocked.

Not verified here: Windows BAT execution, displayed Tkinter windows, live XAMPP/MySQL migrations, real payment reception or full live sales workflows. Run the diagnosis on your PC. GCash uses merchant QR plus manual verification.

Run from the project folder:
python -m unittest discover -s control_center_tests -v
python -m unittest test_connections -v
python verify_update.py
