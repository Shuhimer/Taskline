"""End-to-end MCP management checks; set TASKLINE_TEST_DATABASE_URL for PostgreSQL."""
import json
import os
import unittest
import uuid
from pathlib import Path

import httpx
import psycopg
from psycopg import sql

from backend import app


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class MCPPostgresTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = 'mcp_test_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.previous_url, self.previous_options = os.environ.get('DATABASE_URL'), os.environ.get('PGOPTIONS')
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        os.environ['DATABASE_URL'] = self.url
        os.environ['PGOPTIONS'] = f'-c search_path={self.schema}'
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            self.ids = {}
            for name, admin, creator in [('admin', True, True), ('owner', False, True), ('dev', False, False), ('outsider', False, False)]:
                uid = db.execute('INSERT INTO users(name,email,password_hash,is_admin,can_create) VALUES(%s,%s,%s,%s,%s) RETURNING id',
                                 (name, name+'@example.test', 'unused', admin, creator)).fetchone()['id']
                self.ids[name] = uid
                db.execute('INSERT INTO sessions(token_hash,user_id) VALUES(%s,%s)', (app.token_digest('session-'+name), uid))
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app), base_url='http://test')
        self.tokens = {}
        for name in self.ids:
            response = await self.client.post('/api/auth/token', headers={'Cookie': 'taskline_session=session-'+name}, json={})
            self.assertEqual(response.status_code, 201, response.text)
            self.tokens[name] = response.json()['token']

    async def asyncTearDown(self):
        await self.client.aclose()
        for key, value in [('DATABASE_URL', self.previous_url), ('PGOPTIONS', self.previous_options)]:
            if value is None: os.environ.pop(key, None)
            else: os.environ[key] = value
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))

    async def rpc_packet(self, user, name, arguments):
        response = await self.client.post('/api/mcp', headers={'Authorization': 'Bearer '+self.tokens[user]}, json={
            'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': name, 'arguments': arguments}})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def rpc(self, user, name, arguments):
        packet = await self.rpc_packet(user, name, arguments)
        self.assertNotIn('error', packet, packet)
        result = packet['result']
        return result.get('isError', False), json.loads(result['content'][0]['text'])

    async def call(self, user, name, **arguments):
        error, data = await self.rpc(user, name, arguments)
        self.assertFalse(error, (name, data))
        return data

    async def test_export_reuses_task_visibility_and_delete_rechecks_confirmation(self):
        project = await self.call('owner', 'create_project', body={'name': 'Export test', 'public_intake': True})
        pid = project['id']
        await self.call('owner', 'create_task', project_id=pid, body={'title': 'Member only'})
        await self.call('outsider', 'create_task', project_id=pid, body={'title': '=Requester task'})
        for user in ('owner', 'outsider'):
            packet = await self.rpc_packet(user, 'export_tasks', {'project_id': pid})
            result = packet['result']
            self.assertFalse(result['isError'])
            csv = result['content'][0]['text']
            self.assertIn("'=Requester task,0,", csv)
            self.assertEqual('Member only,0,' in csv, user == 'owner')
        await self.call('owner', 'project_access', project_id=pid, confirm=True, body={'public_intake': False})
        error, result = await self.rpc('outsider', 'export_tasks', {'project_id': pid})
        self.assertTrue(error)
        self.assertEqual(result['status'], 404)
        await self.call('owner', 'archive_project', project_id=pid)
        arguments = {'project_id': pid, 'confirm_name': 'Export test'}
        packet = await self.rpc_packet('owner', 'delete_project', arguments)
        self.assertEqual(packet['error']['code'], -32602)
        self.assertEqual(await self.call('owner', 'delete_project', confirm=True, **arguments), {'ok': True})

    async def test_group_conversion_is_admin_only_confirmed_and_version_bound(self):
        pid = (await self.call("owner", "create_project", body={"name": "Groups", "public_intake": True}))["id"]
        await self.call("owner", "assign_member", project_id=pid, confirm=True,
                        body={"email": "dev@example.test", "role": "developer"})
        group = {"title": "Security", "task_kind": "group"}
        for name, body in (("create_task", group), ("import_tasks", {"tasks": [group]})):
            error, output = await self.rpc("outsider", name, {"project_id": pid, "body": body})
            self.assertTrue(error)
            self.assertEqual(output["status"], 403)
        tid = (await self.call("dev", "create_task", project_id=pid, body=group))["id"]
        target = {"project_id": pid, "task_id": tid}
        row = await self.call("owner", "get_task_detail", **target)
        self.assertEqual(row["task_kind"], "group")
        self.assertTrue(row["is_leaf"])
        self.assertFalse(row["is_actionable"])
        self.assertIsNone(row["progress"])
        self.assertIsNone(row["due_date"])
        for name, body in (("change_task", {"action": "claim"}), ("schedule_task", {"due_date": "2030-01-01"}),
                           ("set_progress", {"percent": 40})):
            error, output = await self.rpc("dev", name, dict(target, body=body))
            self.assertTrue(error)
            self.assertEqual(output["status"], 409)
        args = dict(target, body={"task_kind": "task", "base_kind": "group", "base_version": row["kind_version"]})
        self.assertEqual((await self.rpc_packet("owner", "set_task_kind", args))["error"]["code"], -32602)
        args["confirm"] = True
        error, output = await self.rpc("dev", "set_task_kind", args)
        self.assertTrue(error)
        self.assertEqual(output["status"], 403)
        changed = await self.call("owner", "set_task_kind", **args)
        self.assertEqual(changed["task_kind"], "task")
        self.assertGreater(changed["kind_version"], row["kind_version"])
        error, output = await self.rpc("owner", "set_task_kind", args)
        self.assertTrue(error)
        self.assertEqual(output["status"], 409)

    async def test_group_import_and_csv_preserve_kind_depth_and_blank_group_schedule(self):
        import csv
        import io
        pid = (await self.call("owner", "create_project", body={"name": "Classification"}))["id"]
        tasks = [{"title": "Category", "depth": 0, "task_kind": "group"},
                 {"title": "Work", "depth": 1, "planned_start": "2026-04-01", "due_date": "2026-04-30"}]
        await self.call("owner", "import_tasks", project_id=pid, body={"tasks": tasks})
        packet = await self.rpc_packet("owner", "export_tasks", {"project_id": pid})
        text = packet["result"]["content"][0]["text"].lstrip("\ufeff")
        rows = list(csv.DictReader(io.StringIO(text)))
        self.assertEqual([(r["title"], r["depth"], r["task_kind"]) for r in rows],
                         [("Category", "0", "group"), ("Work", "1", "task")])
        for key in ("planned_start", "due_date", "priority", "status", "progress"):
            self.assertEqual(rows[0][key], "")
        self.assertEqual(rows[1]["due_date"], tasks[1]["due_date"])
        for kind, title in (("group", "Category"), ("task", "Work")):
            results = await self.call("owner", "search_tasks", project_id=pid, task_kind=kind)
            self.assertEqual([(t["task_kind"], t["title"]) for t in results["tasks"]], [(kind, title)])
            if kind == "group":
                self.assertIsNone(results["tasks"][0]["due_date"])

    async def test_schedule_partial_updates_match_rest_and_protect_against_stale_edits(self):
        pid = (await self.call("owner", "create_project", body={"name": "Planning"}))["id"]
        initial = {"planned_start": "2026-10-05", "due_date": "2026-10-10"}
        tid = (await self.call("owner", "create_task", project_id=pid, body={"title": "Plan", **initial}))["id"]
        target = {"project_id": pid, "task_id": tid}
        due = {"due_date": "2026-10-13"}
        updated = await self.call("owner", "schedule_task", **target, body=due)
        self.assertEqual(updated, {**initial, **due})
        for body, status in [({"due_date": "2026-10-01"}, 422),
                             ({"planned_start": None, "has_base": True, "base_planned_start": initial["planned_start"],
                               "base_due_date": initial["due_date"]}, 409)]:
            error, result = await self.rpc("owner", "schedule_task", dict(target, body=body))
            self.assertTrue(error)
            self.assertEqual(result["status"], status)
        result = await self.client.put(f"/api/projects/{pid}/tasks/{tid}/schedule",
                                       headers={"Authorization": "Bearer " + self.tokens["owner"]},
                                       json={"planned_start": None})
        self.assertEqual(result.json(), {"planned_start": None, **due})
        self.assertEqual(await self.call("owner", "schedule_task", **target, body={"due_date": None}),
                         {"planned_start": None, "due_date": None})

    async def test_project_task_lifecycle_and_management(self):
        project = await self.call('owner', 'create_project', body={'name': 'MCP project', 'description': 'Keep this description', 'public_intake': True})
        pid = project['id']
        await self.call('owner', 'assign_member', project_id=pid, confirm=True, body={'email': 'dev@example.test', 'role': 'developer'})
        await self.call('owner', 'update_project_fields', project_id=pid, body={'name': 'Renamed'})
        workspace = await self.call('owner', 'project_workspace', project_id=pid)
        self.assertEqual((workspace['project']['name'], workspace['project']['description'], workspace['project']['public_intake']), ('Renamed', 'Keep this description', True))
        error, data = await self.rpc('dev', 'update_project_fields', {'project_id': pid, 'body': {'name': 'Forbidden'}})
        self.assertTrue(error); self.assertEqual(data['status'], 403)
        error, data = await self.rpc('outsider', 'assign_member', {'project_id': pid, 'confirm': True, 'body': {'email': 'outsider@example.test'}})
        self.assertTrue(error); self.assertEqual(data['status'], 403)
        await self.call('owner', 'update_project_fields', project_id=pid, confirm=True, body={'public_intake': False})
        error, data = await self.rpc('outsider', 'project_workspace', {'project_id': pid})
        self.assertTrue(error); self.assertEqual(data['status'], 404)
        parent = await self.call('owner', 'create_task', project_id=pid, body={'title': 'Parent', 'planned_start': None, 'due_date': None})
        child = await self.call('dev', 'create_task', project_id=pid, body={'title': 'Child', 'parent_id': parent['id'], 'planned_start': None, 'due_date': None})
        target = {'project_id': pid, 'task_id': child['id']}
        await self.call('dev', 'change_task', **target, body={'action': 'claim'})
        await self.call('dev', 'set_progress', **target, body={'percent': 40})
        await self.call('dev', 'schedule_task', **target, body={'planned_start': '2026-12-01', 'due_date': '2026-12-20'})
        ws = await self.call('dev', 'project_workspace', project_id=pid, include_closed=True)
        tasks = {x['id']: x for x in ws['tasks']}
        self.assertEqual(tasks[child['id']]['parent_id'], parent['id'])
        self.assertEqual((tasks[child['id']]['status'], tasks[child['id']]['progress'], tasks[child['id']]['due_date']), ('doing', 40, '2026-12-20'))
        await self.call('dev', 'change_task', **target, body={'action': 'complete'})
        ws = await self.call('owner', 'project_workspace', project_id=pid, include_closed=True)
        self.assertEqual(next(t for t in ws['tasks'] if t['id'] == child['id'])['status'], 'done')
        dashboard = await self.call('dev', 'dashboard')
        self.assertEqual(next(p for p in dashboard if p['id'] == pid)['done'], 1)
        history = await self.call('dev', 'project_history', project_id=pid, task_id=child['id'])
        self.assertTrue(any(h['action'] == 'status' and h['detail'].get('to') == 'done' for h in history), history)

    async def test_previews_search_detail_and_alias(self):
        source = await self.call('owner', 'create_project', body={'name': 'Source', 'description': 'Preserve me', 'public_intake': False})
        dest = await self.call('owner', 'create_project', body={'name': 'Destination'})
        pid, target = source['id'], dest['id']
        await self.call('owner', 'assign_member', project_id=pid, confirm=True, body={'email': 'dev@example.test', 'role': 'developer'})
        await self.call('owner', 'assign_member', project_id=target, confirm=True, body={'email': 'dev@example.test', 'role': 'developer'})
        root = await self.call('owner', 'create_task', project_id=pid, body={'title': 'Find root'})
        child = await self.call('owner', 'create_task', project_id=pid, body={'title': 'Find child', 'parent_id': root['id']})
        other = await self.call('owner', 'create_task', project_id=pid, body={'title': 'Find other'})
        extras = [await self.call('owner', 'create_task', project_id=pid, body={'title': 'Find '+str(i)}) for i in range(3)]
        expected = sorted([root['id'], child['id'], other['id'], *(item['id'] for item in extras)], reverse=True)
        seen = []
        for offset in (0, 2, 4, 6):
            page = await self.call('dev', 'search_tasks', project_id=pid, q='Find', offset=offset, limit=2)
            self.assertEqual(page['offset'], offset)
            self.assertEqual(page['has_more'], offset < 4)
            seen.extend(item['id'] for item in page['tasks'])
        self.assertEqual(seen, expected)
        detail = await self.call('dev', 'get_task_detail', project_id=pid, task_id=child['id'])
        self.assertEqual((detail['title'], detail['parent_id']), ('Find child', root['id']))
        preview = await self.call('dev', 'preview_task_transfer', project_id=pid, destination_project_id=target,
                                  task_ids=[root['id'], other['id']])
        self.assertEqual(set(preview['task_ids']), {root['id'], child['id'], other['id']})
        self.assertEqual(preview['moved_count'], 3)
        still_source = await self.call('dev', 'get_task_detail', project_id=pid, task_id=child['id'])
        self.assertEqual(still_source['parent_id'], root['id'])
        owner_preview = await self.call('owner', 'preview_owner_transfer', project_id=pid, user_id=self.ids['dev'])
        self.assertEqual(owner_preview['current_owner_id'], self.ids['owner'])
        self.assertEqual((owner_preview['new_owner']['id'], owner_preview['new_owner']['role'], owner_preview['new_owner_role']),
                         (self.ids['dev'], 'developer', 'admin'))
        self.assertTrue(owner_preview['previous_owner_role_unchanged'])
        error, data = await self.rpc('dev', 'preview_owner_transfer', {'project_id': pid, 'user_id': self.ids['dev']})
        self.assertTrue(error); self.assertEqual(data['status'], 403)
        await self.call('owner', 'project_settings', project_id=pid, body={'name': 'Alias update'})
        workspace = await self.call('owner', 'project_workspace', project_id=pid)
        self.assertEqual((workspace['project']['name'], workspace['project']['description'], workspace['project']['public_intake']),
                         ('Alias update', 'Preserve me', False))
        response = await self.client.post('/api/mcp', headers={'Authorization': 'Bearer '+self.tokens['outsider']}, json={
            'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})
        names = {tool['name'] for tool in response.json()['result']['tools']}
        self.assertTrue({'project_settings', 'get_task_detail', 'preview_task_transfer'}.issubset(names))
        for name, args in [('get_task_detail', {'project_id': pid, 'task_id': child['id']}),
                           ('project_settings', {'project_id': pid, 'body': {'name': 'Forbidden'}}),
                           ('preview_task_transfer', {'project_id': pid, 'destination_project_id': target, 'task_ids': [root['id'], other['id']]})]:
            error, data = await self.rpc('outsider', name, args)
            self.assertTrue(error, (name, data)); self.assertEqual(data['status'], 404)
        self.assertEqual((await self.call('owner', 'project_workspace', project_id=pid))['project']['name'], 'Alias update')

    async def test_creation_permission_and_revoked_token(self):
        async def names():
            response = await self.client.post('/api/mcp', headers={'Authorization': 'Bearer '+self.tokens['outsider']}, json={
                'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})
            self.assertEqual(response.status_code, 200)
            return {tool['name'] for tool in response.json()['result']['tools']}
        self.assertNotIn('create_project', await names())
        await self.call('admin', 'creation_permission', confirm=True, body={'email': 'outsider@example.test', 'allowed': True})
        self.assertIn('create_project', await names())
        created = await self.call('outsider', 'create_project', body={'name': 'Allowed'})
        self.assertEqual(created['name'], 'Allowed')
        await self.call('admin', 'creation_permission', confirm=True, body={'email': 'outsider@example.test', 'allowed': False})
        self.assertNotIn('create_project', await names())
        response = await self.client.delete('/api/auth/token', headers={'Cookie': 'taskline_session=session-outsider'})
        self.assertEqual(response.status_code, 204)
        response = await self.client.post('/api/mcp', headers={'Authorization': 'Bearer '+self.tokens['outsider'], 'Cookie': 'taskline_session=session-outsider'}, json={
            'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})
        self.assertEqual(response.status_code, 401)


if __name__ == '__main__':
    unittest.main()
