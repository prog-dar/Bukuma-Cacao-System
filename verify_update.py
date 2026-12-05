"""Offline smoke checks for Bukuma Cacao fixes. No live database is accessed."""
from __future__ import annotations
import importlib.util
import logging
import os
from pathlib import Path
import sys
import tempfile
import types
from decimal import Decimal
from jinja2 import Environment, FileSystemLoader

HERE = Path(__file__).resolve().parent

class FakeFlask:
    def __init__(self,*args,**kwargs):
        self.config={}
        self.logger=logging.getLogger('test.bukuma')
    def route(self,*args,**kw): return lambda fn:fn
    def before_request(self,fn): return fn
    def context_processor(self,fn): return fn
    def errorhandler(self,*args): return lambda fn:fn
    def run(self,*a,**kw): raise AssertionError('Should not run a real web server')

class FakeRequest:
    method='GET'; form={}; files={}; args={}

req = FakeRequest()
flask=types.ModuleType('flask')
flask.Flask=FakeFlask
flask.request=req
flask.session={}
flask.g=types.SimpleNamespace()
flask.flash=lambda *a,**kw: messages.append(a[0])
flask.abort=lambda code,*args: (_ for _ in ()).throw(RuntimeError(f'HTTP {code}'))
flask.redirect=lambda url: f'REDIRECT {url}'
flask.url_for=lambda route,**kwargs: f'/{route}'
flask.render_template=lambda template,**kw: {'template':template,**kw}
flask.send_file=lambda *a,**kw: None
flask.send_from_directory=lambda *a,**kw: None
sys.modules['flask']=flask
pymysql=types.ModuleType('pymysql')
pymysql.MySQLError=type('MySQLError',(Exception,),{})
pymysql.connect=lambda **kwargs: (_ for _ in ()).throw(AssertionError('Do not connect to live database'))
sys.modules['pymysql']=pymysql
cursor=types.ModuleType('pymysql.cursors');cursor.DictCursor=object;sys.modules['pymysql.cursors']=cursor
werk=types.ModuleType('werkzeug');werk.__path__=[];sys.modules['werkzeug']=werk
security=types.ModuleType('werkzeug.security');security.check_password_hash=lambda *a:False;security.generate_password_hash=lambda x,**k:x
sys.modules['werkzeug.security']=security
utils=types.ModuleType('werkzeug.utils');utils.secure_filename=lambda x:x;sys.modules['werkzeug.utils']=utils
messages=[]

with tempfile.TemporaryDirectory() as tmp:
    os.environ['BUKUMA_SECRET_KEY'] = 'smoke-test-key'
    spec=importlib.util.spec_from_file_location('bk_quality', HERE/'app.py')
    app=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=app
    spec.loader.exec_module(app)
    assert app.app.secret_key == 'smoke-test-key'
    assert app.price_from_grams(250,Decimal('0.8000')) == Decimal('200.00')
    assert app.price_from_grams(100,Decimal('0.9998')) == Decimal('99.98')
    assert app.as_decimal('NaN') == 0
    assert app.as_decimal('Infinity') == 0
    assert app.as_decimal('1.23') == Decimal('1.23')
    assert 'DEMO_PASSWORDS' not in (HERE/'app.py').read_text(encoding='utf-8')
    assert app._positive_quantity('2') == 2
    for bad in ('0','-1','none','1.5','1000001'):
        try:app._positive_quantity(bad)
        except ValueError:pass
        else:raise AssertionError(f'Accepted bad quantity {bad}')

    app.fetch_one=lambda *a,**kw: {'id':1,'stock':Decimal('5'),'available_stock':Decimal('5')}
    req.form={'item_id':'1','qty':'3'}
    app.cart_add()
    assert flask.session['cart']=={'1':3}
    req.form={'item_id':'1','qty':'3'}
    app.cart_add()
    assert flask.session['cart']=={'1':3}, 'Add-to-cart overstock must fail'
    req.form={'item_id':'xx','qty':'3'}
    app.cart_add()
    assert flask.session['cart']=={'1':3}, 'Bad item ID must not crash'
    req.method='POST'
    req.form={'qty_1':'-5'}
    app.cart()
    assert flask.session['cart']=={'1':3}, 'Bad cart update must not corrupt session'
    req.form={'qty_1':'2'}
    app.cart()
    assert flask.session['cart']=={'1':2}

    class FakeCursor:
        lastrowid=0
        reserved_amount=Decimal('0')
        def __init__(self):self.executed=[];self.record=None
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def execute(self,sql,params=()):
            self.executed.append((sql,params))
            if sql.startswith('SELECT * FROM items'):
                self.record={'id':1,'name':'Tablea — 100g','stock':Decimal('5'), 'price':Decimal('80.00')}
            if 'AS reserved FROM order_items' in sql:
                self.record={'reserved':self.reserved_amount}
            if sql.startswith('INSERT INTO orders'):
                self.lastrowid=9
        def fetchone(self):return self.record
    class FakeConnection:
        def __init__(self):self.cur=FakeCursor();self.committed=False;self.rolledback=False
        def cursor(self):return self.cur
        def commit(self):self.committed=True
        def rollback(self):self.rolledback=True
        def close(self):pass
    con=FakeConnection()
    app.db_connect=lambda: con
    app.ensure_payment_columns=lambda:None
    app.user_now=lambda:{'id':5,'full_name':'Test Customer','role':'customer'}
    flask.session['cart']={'1':2}
    req.form={'payment_method':'cash','channel':'online'}
    result=app.checkout.__wrapped__()
    assert 'REDIRECT' in result and con.committed
    assert 'FOR UPDATE' in con.cur.executed[0][0]
    assert 'AS reserved FROM order_items' in con.cur.executed[1][0]
    assert 'INSERT INTO orders' in con.cur.executed[2][0]
    assert con.cur.executed[2][1][4]==Decimal('160.00')
    assert 'cart' not in flask.session

    # A pending order reserves stock: checkout must reject an oversubscribed item.
    con2 = FakeConnection()
    con2.cur.reserved_amount = Decimal('4')
    app.db_connect = lambda: con2
    flask.session['cart'] = {'1':2}
    req.form={'payment_method':'cash','channel':'online'}
    app.checkout.__wrapped__()
    assert con2.rolledback and not con2.committed
    assert any('unreserved stock' in message for message in messages)
    # Release the failed checkout cart and continue POS validation.
    flask.session.pop('cart',None)

    app.ensure_sku_column=lambda:None
    app.ensure_pack_columns=lambda:None
    app.fetch_all=lambda *a,**kw: [{'id':1,'price':Decimal('80'),'stock':5,'unit':'pack','name':'Tablea — 100g'}]
    req.form={'qty_1':'NaN','payment_method':'cash','tendered':'100'}
    assert 'REDIRECT' in app.pos.__wrapped__()
    assert any('negative, NaN' in m for m in messages)

    env=Environment(loader=FileSystemLoader(HERE/'templates'))
    for template in (HERE/'templates').glob('*.html'):
        env.get_template(template.name)

print('PASS: Pricing, finite input, cart bounds, atomic checkout, POS guards, template parsing, authentication hardening')
