import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from backend import app as module


class CapabilityTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(module.app)
        self.user = {"id": 7, "is_admin": False, "can_create": False}
        module.app.dependency_overrides[module.current_user] = lambda: self.user
        self.db = MagicMock()
        self.db.execute.return_value.fetchone.return_value = None
        self.context = MagicMock()
        self.context.__enter__.return_value = self.db
        self.connect = patch.object(module, "connect", return_value=self.context)
        self.connect.start()
        self.addCleanup(self.connect.stop)
        self.addCleanup(module.app.dependency_overrides.clear)

    def project(self, role, owner=1, roster=True):
        return {"role": role, "owner_id": owner, "roster_enabled": roster, "direct_admin": role == "admin"}

    def test_roles_and_task_state(self):
        with patch.object(module, "get_project", return_value=self.project("developer")), \
             patch.object(module, "get_task", return_value={"status": "doing", "assignee_id": 7}), \
             patch.object(module, "has_children", return_value=False):
            result = self.client.get('/api/projects/1/capabilities?task_id=9').json()
        self.assertTrue(result['project']['edit_tasks'])
        self.assertFalse(result['project']['manage_settings_members_tags'])
        self.assertTrue(result['task']['actions']['complete'])
        self.assertTrue(result['task']['actions']['set_progress'])
        self.assertFalse(result['task']['actions']['delete'])
        self.assertFalse(result['task']['actions']['reassign'])

    def test_requester_parent_and_other_assignee_cannot_change_status(self):
        with patch.object(module, "get_project", return_value=self.project("requester")), \
             patch.object(module, "get_task", return_value={"status": "todo", "assignee_id": None}), \
             patch.object(module, "has_children", return_value=True), \
             patch.object(module, "lookup_task_rows", return_value=[{"status": "done", "assignee_id": None}]):
            result = self.client.get('/api/projects/1/capabilities?task_id=9').json()
        self.assertTrue(result['project']['create_top_level_task'])
        self.assertFalse(result['project']['create_subtask'])
        self.assertTrue(result['task']['actions']['comment_and_attach'])
        self.assertEqual(result['task']['status'], 'done')
        self.assertFalse(result['task']['actions']['claim'])
        self.assertFalse(result['task']['actions']['delete'])

    def test_manager_ownership_and_closed_leaf(self):
        with patch.object(module, "get_project", return_value=self.project("admin", owner=7, roster=False)), \
             patch.object(module, "get_task", return_value={"status": "done", "assignee_id": 8}), \
             patch.object(module, "has_children", return_value=False):
            result = self.client.get('/api/projects/1/capabilities?task_id=9').json()
        self.assertTrue(result['is_owner'])
        self.assertTrue(result['project']['transfer_ownership'])
        self.assertFalse(result['project']['view_roster'])
        self.assertTrue(result['task']['actions']['delete'])
        self.assertTrue(result['task']['actions']['reopen'])
        self.assertFalse(result['task']['actions']['complete'])

    @patch.object(module.document_ai, "settings", return_value={"documents_enabled": False})
    def test_roster_requires_enabled_project_member_and_managed_status(self, _document_settings):
        with patch.object(module, 'get_project', return_value=self.project('admin')):
            self.db.execute.return_value.fetchone.return_value = None
            result = self.client.get('/api/projects/1/capabilities?roster_target_id=7').json()
            self.assertFalse(result['project']['edit_own_roster'])
            self.assertFalse(result['roster_target']['change_managed'])
            self.db.execute.return_value.fetchone.return_value = {'roster_managed': False}
            result = self.client.get('/api/projects/1/capabilities?roster_target_id=7').json()
            self.assertFalse(result['project']['edit_own_roster'])
            self.assertTrue(result['roster_target']['change_managed'])
            self.assertFalse(result['roster_target']['edit_schedule'])
            self.db.execute.return_value.fetchone.return_value = {'roster_managed': True}
            result = self.client.get('/api/projects/1/capabilities?roster_target_id=7').json()
            self.assertTrue(result['project']['edit_own_roster'])
            self.assertTrue(result['roster_target']['edit_schedule'])
        with patch.object(module, 'get_project', return_value=self.project('requester')):
            result = self.client.get('/api/projects/1/capabilities?roster_target_id=7').json()
            self.assertFalse(result['project']['view_roster'])
            self.assertFalse(result['project']['edit_own_roster'])
            self.assertFalse(result['roster_target']['edit_schedule'])
        with patch.object(module, 'get_project', return_value=self.project('developer')):
            result = self.client.get('/api/projects/1/capabilities?roster_target_id=8').json()
            self.assertFalse(result['roster_target']['change_managed'])

    def test_parent_uses_derived_status(self):
        with patch.object(module, 'get_project', return_value=self.project('developer')), \
             patch.object(module, 'get_task', return_value={'status': 'todo', 'assignee_id': None}), \
             patch.object(module, 'has_children', return_value=True), \
             patch.object(module, 'lookup_task_rows', return_value=[{'status': 'doing', 'assignee_id': None}]):
            result = self.client.get('/api/projects/1/capabilities?task_id=9').json()
        self.assertEqual(result['task']['status'], 'doing')
        self.assertFalse(result['task']['is_leaf'])
        self.assertFalse(result['task']['actions']['claim'])
        self.assertTrue(result['task']['actions']['add_child'])

    def test_destination_flags_respect_source_and_destination_roles(self):
        self.db.execute.return_value.fetchall.return_value = [
            {'id': 2, 'name': 'Member', 'role': 'developer'},
            {'id': 3, 'name': 'Public', 'role': 'requester'},
        ]
        with patch.object(module, 'get_project', return_value=self.project('developer')):
            result = self.client.get('/api/projects/1/transfer-destinations').json()
        self.assertTrue(result['destinations'][0]['can_transfer'])
        self.assertFalse(result['destinations'][1]['can_transfer'])
        with patch.object(module, 'get_project', return_value=self.project('requester')):
            result = self.client.get('/api/projects/1/transfer-destinations').json()
        self.assertFalse(result['source_editable'])
        self.assertFalse(result['destinations'][0]['can_transfer'])

    def test_private_source_remains_hidden(self):
        from fastapi import HTTPException
        with patch.object(module, 'get_project', side_effect=HTTPException(404, 'Project not found.')):
            self.assertEqual(self.client.get('/api/projects/1/capabilities').status_code, 404)
            self.assertEqual(self.client.get('/api/projects/1/transfer-destinations').status_code, 404)


if __name__ == '__main__':
    unittest.main()
