import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from sample_directory import create_provider


class SampleDirectoryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'people.json'
        self.path.write_text((Path(__file__).parent / 'people.example.json').read_text(), encoding='utf-8')
        env = patch.dict(os.environ, {'TASKLINE_SAMPLE_DIRECTORY_FILE': str(self.path)})
        env.start()
        self.addCleanup(env.stop)
        self.provider = create_provider()

    def test_search_filter_and_resolve(self):
        found = self.provider.search(None, query='avery', department='engineering', cursor=None)
        self.assertEqual(found['people'], [{'key': 'employee-101', 'name': 'Avery Example', 'email': 'avery@example.test'}])
        self.assertEqual(found['departments'], [])
        self.assertEqual(len(self.provider.search(None, query='', department=None, cursor=None)['departments']), 2)
        self.assertEqual(self.provider.resolve(None, key='employee-101')['subject'], 'employee-101')
        self.assertIsNone(self.provider.resolve(None, key='missing'))
        with self.assertRaises(HTTPException):
            self.provider.search(None, query='', department=None, cursor='invalid')

    def test_new_records_are_available_without_restart(self):
        data = json.loads(self.path.read_text())
        data.pop()
        self.path.write_text(json.dumps(data))
        self.assertIsNone(self.provider.resolve(None, key='employee-102'))


if __name__ == '__main__':
    unittest.main()
