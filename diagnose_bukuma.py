"""Read-only preflight for Bukuma Cacao on Windows; no database alterations."""
from __future__ import annotations
import ast
import importlib.util
import os
from bukuma_config import configure
configure()
import re
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
print('='*65)
print('BUKUMA CACAO - LOCAL ERROR DIAGNOSIS (READ-ONLY)')
print('='*65)
print('Project:', ROOT)
print('Python:', sys.executable)
print('Version:', sys.version.split()[0])
issues = []

def issue(what):
    issues.append(what)
    print('[ACTION NEEDED]', what)

def ok(what): print('[OK]', what)

for needed in ('app.py','requirements.txt','templates/base.html','templates/login.html',
               'templates/register.html','templates/pos.html','templates/cart.html',
               'templates/orders.html','templates/inventory.html',
               'templates/gcash_settings.html','templates/gcash_pay.html',
               'templates/server_error.html'):
    if (ROOT/needed).is_file(): ok('File: '+needed)
    else: issue('Missing '+needed+' - copy it from the recovery ZIP.')
for optional in ('static/style.css','static/payments.css','static/pack_sizes.css','static/password_toggle.js'):
    if (ROOT/optional).is_file(): ok('Asset: '+optional)
    else: issue('Missing '+optional+' (missing CSS/JS will not normally cause HTTP 500).')

code=''
tree=ast.Module(body=[],type_ignores=[])
try:
    code = (ROOT/'app.py').read_text(encoding='utf-8')
    tree = ast.parse(code, filename=str(ROOT/'app.py'))
    ok('Python app.py syntax')
except Exception as error:
    issue('Cannot parse app.py: '+str(error))

if code:
    for endpoint in ('gcash_admin','gcash_qr','gcash_pay_order',
                     'pos','orders','login','register','index','inventory'):
        if any(isinstance(n, (ast.FunctionDef,ast.AsyncFunctionDef)) and n.name==endpoint
               for n in ast.walk(tree)):
            ok('Python endpoint: '+endpoint)
        else:
            issue('Endpoint '+endpoint+' is missing from app.py: do NOT mix old app.py and new templates.')

for dep in ('flask','pymysql','PIL','qrcode','jinja2'):
    try:
        if importlib.util.find_spec(dep) is None: raise ImportError('not installed')
        ok('Python dependency: '+dep)
    except (ImportError,ValueError) as e:
        issue('Python dependency '+dep+': '+str(e)+'; install requirements.txt in the project venv.')

if importlib.util.find_spec('jinja2') is not None:
    from jinja2 import Environment, FileSystemLoader, TemplateError, nodes
    env = Environment(loader=FileSystemLoader(str(ROOT/'templates')))
    endpoint_names = {n.name for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))} if code else set()
    for path in sorted((ROOT/'templates').glob('*.html')):
        try:
            source=path.read_text(encoding='utf8')
            doc=env.parse(source)
            for n in doc.find_all(nodes.Call):
                if isinstance(n.node,nodes.Name) and n.node.name=='url_for' and n.args and isinstance(n.args[0],nodes.Const):
                    target=n.args[0].value
                    if target not in endpoint_names and target != 'static':
                        issue(f'{path.name} uses url_for({target!r}) but app.py has no matching view function.')
            ok('Template syntax: '+path.name)
        except (TemplateError, UnicodeError, OSError) as error:
            issue('Template error '+path.name+': '+str(error))

# Connection uses the SAME env variables as the running launcher, if available.
# Credentials are never displayed or written to the diagnostics file.
try:
    import pymysql
    cfg={'host':os.getenv('DB_HOST','127.0.0.1'),
         'port':int(os.getenv('DB_PORT','3306')),
         'user':os.getenv('DB_USER','root'),
         'password':os.getenv('DB_PASS',''),
         'database':os.getenv('DB_NAME','bukuma_cacao'),
         'connect_timeout':3, 'read_timeout':4, 'write_timeout':4}
    print('Database target:', cfg['host']+':'+str(cfg['port'])+'/'+cfg['database'])
    conn=pymysql.connect(**cfg)
    try:
        with conn.cursor() as cursor:
            for table,required in (('orders',['gcash_reference','payment_status']),('items',['pack_grams','gram_price'])):
                cursor.execute('SHOW COLUMNS FROM `'+table+'`')
                available={row[0] for row in cursor.fetchall()}
                for field in required:
                    if field in available: ok('DB column: '+table+'.'+field)
                    else: issue('Missing column '+table+'.'+field+'; the additive migration may not have completed (do not reimport setup.sql).')
    finally: conn.close()
except Exception as e:
    issue('Could not check MySQL: '+type(e).__name__+': '+str(e))

print('\nSummary:',len(issues),'issue(s) flagged')
if not issues:
    print('File structure and read-only database checks passed.')
    print('If HTTP 500 persists, copy the traceback from instance/bukuma_server_errors.log or the server terminal.')
else:
    print('Correct the flagged issues, restart the Python app, then test again.')
print('NOTE: This tool does not change your MySQL data or GCash settings.')
