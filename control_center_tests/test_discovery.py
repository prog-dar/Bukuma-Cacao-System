from pathlib import Path
import json
import tempfile
import unittest
from bukuma_control_center.discovery import discover_project, load_configuration
from bukuma_control_center.model import safe_service_view


FLASK_APP = '''\nimport os\nfrom flask import Flask\nimport pymysql\napp=Flask(__name__)\n@app.route('/health')\ndef health(): return {'status':'ok'}\nif __name__ == '__main__':\n    app.run(port=int(os.getenv('FLASK_PORT', '5000')))\n'''


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / 'app.py').write_text(FLASK_APP)
        (self.root / 'requirements.txt').write_text('Flask>=3.0,<4.0\nPyMySQL>=1.1,<2.0\n')
        (self.root / 'db_config.bat').write_text('@echo off\nset "DB_HOST=127.0.0.1"\nset "DB_PORT=3307"\nset "DB_PASS=SECRET_SHOULD_NOT_LEAK"\nset "FLASK_PORT=5001"\n')

    def tearDown(self):
        self.tmp.cleanup()

    def test_flask_and_mysql_not_invent_frontend(self):
        got = discover_project(self.root)
        self.assertEqual([s.kind for s in got.services], ['mysql', 'flask'])
        self.assertEqual(got.services[0].port, 3307)
        self.assertEqual(got.services[1].port, 5001)
        self.assertEqual(got.services[1].health_path, '/health')
        self.assertEqual(got.services[1].dependencies, ['database'])
        self.assertNotIn('SECRET_SHOULD_NOT_LEAK', json.dumps([safe_service_view(x) for x in got.services]))

    def test_scan_does_not_execute_code(self):
        (self.root / 'evil.py').write_text('raise RuntimeError("should never execute")\n')
        discover_project(self.root)
        self.assertFalse((self.root / 'should_never_exist').exists())

    def test_node_discovery_from_script(self):
        node = self.root / 'ui'
        node.mkdir()
        (node / 'package.json').write_text(json.dumps({'name':'ui-test', 'scripts':{'dev':'vite --port 5173'}}))
        result = discover_project(self.root)
        node_service = next(s for s in result.services if s.kind == 'node')
        self.assertEqual(node_service.port, 5173)
        self.assertIn('vite --port 5173', node_service.notes)

    def test_no_file_mutation(self):
        before = {p.name:p.read_bytes() for p in self.root.iterdir() if p.is_file()}
        discover_project(self.root)
        after = {p.name:p.read_bytes() for p in self.root.iterdir() if p.is_file()}
        self.assertEqual(before, after)

    def test_config_secret_kept_internal(self):
        cfg, sources = load_configuration(self.root)
        self.assertIn('db_config.bat', sources)
        self.assertEqual(cfg['DB_PASS'], 'SECRET_SHOULD_NOT_LEAK')


if __name__ == '__main__':
    unittest.main()
