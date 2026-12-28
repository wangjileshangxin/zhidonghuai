import json
import tempfile
import unittest
from pathlib import Path
from release_check import checksum, verify_files

class ReleaseIntegrityTests(unittest.TestCase):
    def test_modified_and_missing_files_stop(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/'module.py';p.write_text('a=1')
            (root/'release_manifest.json').write_text(json.dumps({'files':{'module.py':checksum(p)}}))
            self.assertEqual(verify_files(root)[1],[])
            p.write_text('a=2');self.assertEqual(verify_files(root)[1],['Changed: module.py'])
            p.unlink();self.assertEqual(verify_files(root)[1],['Missing: module.py'])
    def test_python_syntax_rejected_even_if_hash_matches(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/'module.py';p.write_text('a=')
            (root/'release_manifest.json').write_text(json.dumps({'files':{'module.py':checksum(p)}}))
            self.assertTrue(verify_files(root)[1][0].startswith('Syntax error:'))
