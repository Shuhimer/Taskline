import unittest
from unittest.mock import patch

from scripts.audit_python import audit_status


class AuditTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("builtins.print"))
        self.issue = {'id': 'CVE-2026-137940', 'fix_versions': []}
        self.dep = {'name': 'pillow', 'version': '13.0.0', 'vulns': [self.issue]}
        self.report = {'dependencies': [self.dep]}

    def test_only_unreachable_unpatched_finding_is_advisory(self):
        with patch('pathlib.Path.read_text', return_value='from PIL import Image'):
            self.assertEqual(audit_status(self.report, 1), 0)
        with patch('pathlib.Path.read_text', return_value='from PIL import Image' + 'Math'):
            self.assertNotEqual(audit_status(self.report, 1), 0)
        self.issue['fix_versions'] = ['future']
        self.assertNotEqual(audit_status(self.report, 1), 0)

    def test_other_findings_and_scanner_errors_still_fail(self):
        self.assertNotEqual(audit_status(self.report, 2), 0)
        self.dep['vulns'].append({'id': 'other', 'fix_versions': []})
        self.assertNotEqual(audit_status(self.report, 1), 0)
        self.assertNotEqual(audit_status({'dependencies': []}, 1), 0)
        self.assertEqual(audit_status({'dependencies': []}, 0), 0)
