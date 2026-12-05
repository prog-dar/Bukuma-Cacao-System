"""Connection and receipt regressions using Flask; no live MySQL required."""
import os
from io import BytesIO
os.environ['BUKUMA_SECRET_KEY'] = 'test-only-not-for-installation'
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import app as module
from bukuma_control_center.discovery import discover_project
from PIL import Image
from werkzeug.datastructures import FileStorage

class Cursor:
    next_id = 100
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def execute(self, sql, params=()):
        if sql.startswith('INSERT INTO orders'):
            Cursor.next_id += 1
            self.lastrowid = Cursor.next_id
        self.sql = sql
    def fetchone(self): return {'stock': Decimal('1000'), 'reserved': Decimal('0')}
class Connection:
    def cursor(self): return Cursor()
    def commit(self): pass
    def rollback(self): pass
    def close(self): pass

class ConnectedTests(unittest.TestCase):
    def setUp(self):
        module.app.config['TESTING'] = True
        self.client = module.app.test_client()
    def test_restored_login_and_static_assets(self):
        self.assertEqual(self.client.get('/login').status_code, 200)
        for name in ['style.css','payments.css','pack_sizes.css','password_toggle.js']:
            with self.client.get('/static/' + name) as response:
                self.assertEqual(response.status_code, 200)
    def test_single_flask_depends_on_mysql(self):
        project = discover_project(Path(module.__file__).parent)
        self.assertEqual([s.kind for s in project.services], ['mysql', 'flask'])
        self.assertEqual(project.services[1].dependencies, ['database'])
        self.assertEqual(project.services[1].env['DB_NAME'], module.DB_CONFIG['database'])
        self.assertEqual(project.services[1].health_path, '/health')
    def test_template_routes_exist(self):
        import re
        for file in (Path(module.__file__).parent/'templates').glob('*.html'):
            module.app.jinja_env.get_template(file.name)
            for endpoint in re.findall(r"url_for\(['\"]([^'\"]+)",file.read_text()):
                self.assertIn(endpoint,module.app.view_functions, f'{file.name}: {endpoint}')
    def test_repeated_cash_sales_keep_correct_receipts(self):
        product = {'id':1, 'unit':'pack','name':'Tablea','price':Decimal('80'), 'available_stock':Decimal('1000')}
        with patch.object(module,'user_now',return_value={'id':2,'role':'staff'}), \
             patch.object(module,'fetch_all',return_value=[product]), \
             patch.object(module,'ensure_sku_column'), patch.object(module,'ensure_pack_columns'), \
             patch.object(module,'ensure_payment_columns'), patch.object(module,'db_connect',side_effect=Connection), \
             patch.object(module,'reserved_stock',return_value=Decimal('0')), patch.object(module,'move_stock'):
            with self.client.session_transaction() as state: state['uid']=2
            ids=[]
            for tendered in ['100','200']:
                response=self.client.post('/pos',data={'qty_1':'1','payment_method':'cash','tendered':tendered})
                self.assertEqual(response.status_code,302)
                ids.append(response.location.rsplit('/',1)[-1])
            with self.client.session_transaction() as state:
                self.assertEqual(state['pos_receipt'][ids[0]]['change'],'20')
                self.assertEqual(state['pos_receipt'][ids[1]]['change'],'120')
    def test_database_down_returns_controlled_error(self):
        with patch.object(module,'db_connect',side_effect=module.pymysql.OperationalError(2003,'test offline')):
            response=self.client.get('/health')
        self.assertEqual(response.status_code,500)
        self.assertIn(b'MySQL',response.data)
    def test_vercel_product_image_upload_persists_blob_url(self):
        image_bytes = BytesIO()
        Image.new('RGB', (2, 2), 'red').save(image_bytes, format='PNG')
        image_bytes.seek(0)
        upload = FileStorage(stream=image_bytes, filename='product.png')
        blob = Mock()
        blob.put_blob.return_value = SimpleNamespace(url='https://store.public.blob.vercel-storage.com/products/item-1.png')
        with patch.object(module, 'IS_VERCEL', True), \
             patch.object(module, 'vercel_blob', return_value=blob), \
             patch.object(module, 'fetch_one', return_value={'image_url': None}), \
             patch.object(module, 'execute') as save_url:
            ok, message = module.save_product_image(upload, 1)
        self.assertTrue(ok, message)
        self.assertEqual(save_url.call_args.args[1], (blob.put_blob.return_value.url, 1))
        self.assertEqual(blob.put_blob.call_args.kwargs['access'], 'public')
    def test_vercel_product_images_use_saved_blob_url(self):
        url = 'https://store.public.blob.vercel-storage.com/products/item-1.png'
        with patch.object(module, 'IS_VERCEL', True):
            self.assertEqual(module.product_image_url({'id': 1, 'image_url': url}), url)
    def test_vercel_gcash_qr_redirects_to_blob(self):
        url = 'https://store.public.blob.vercel-storage.com/gcash/payment-qr.png'
        with patch.object(module, 'IS_VERCEL', True), \
             patch.object(module, 'gcash_settings', return_value={'qr_url': url}):
            response = self.client.get('/gcash/qr')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, url)

if __name__ == '__main__': unittest.main()
