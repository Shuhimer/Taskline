"""PostgreSQL tests: @mentions in comments."""
import os
import unittest
import uuid
from pathlib import Path

import psycopg
from fastapi import HTTPException

from backend import app


@unittest.skipUnless(os.getenv("TASKLINE_TEST_DATABASE_URL"), "requires PostgreSQL test database")
class MentionTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'mention_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.previous = (os.environ.get('DATABASE_URL'), os.environ.get('PGOPTIONS'))
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        os.environ['DATABASE_URL'] = self.url
        os.environ['PGOPTIONS'] = f'-c search_path={self.schema}'
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            def user(name):
                return db.execute("INSERT INTO users(name,email,password_hash) VALUES(%s,%s,'x') RETURNING id", (name, name.lower() + '@example.test')).fetchone()['id']
            self.admin, self.dev, self.req, self.other, self.outsider = (user(n) for n in ('Ada', 'Dev_1', 'Rita', 'Otto', 'Nobody'))
            self.project = db.execute("INSERT INTO projects(name,owner_id) VALUES('P',%s) RETURNING id", (self.admin,)).fetchone()['id']
            for uid, role in ((self.admin, 'admin'), (self.dev, 'developer'), (self.req, 'requester'), (self.other, 'requester')):
                db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,%s)", (self.project, uid, role))
        self.users = {uid: {'id': uid, 'is_admin': False} for uid in (self.admin, self.dev, self.req, self.other, self.outsider)}
        self.task = app.create_task(self.project, app.TaskInput(title='Request'), self.users[self.req])['id']

    def tearDown(self):
        for key, value in zip(('DATABASE_URL', 'PGOPTIONS'), self.previous):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def comment(self, author, body):
        return app.add_comment(self.project, self.task, app.CommentInput(body=body), self.users[author])['id']

    def notices(self, uid, kind=None):
        with app.connect() as db:
            rows = db.execute("SELECT kind,body FROM notifications WHERE user_id=%s ORDER BY id", (uid,)).fetchall()
        return [r for r in rows if kind is None or r['kind'] == kind]

    def stored(self, cid):
        with app.connect() as db:
            return db.execute("SELECT body FROM task_comments WHERE id=%s", (cid,)).fetchone()['body']

    def test_mention_notifies_once_and_replaces_the_comment_notice(self):
        self.comment(self.admin, f'ping @[Dev_1](mention:{self.dev}) now')
        self.assertEqual([n['kind'] for n in self.notices(self.dev) if n['kind'] != 'request_created'], ['mention'])
        self.assertEqual(self.notices(self.dev, 'mention')[0]['body'], 'ping @Dev_1 now')
        # The requester (task creator) still gets the ordinary comment notice.
        self.assertEqual([n['kind'] for n in self.notices(self.req)], ['comment'])  # the creator keeps the ordinary notice

    def test_creator_mentioned_gets_one_notice(self):
        self.comment(self.admin, f'@[Rita](mention:{self.req}) hi')
        self.assertEqual([n['kind'] for n in self.notices(self.req)], ['mention'])

    def test_people_who_cannot_see_the_task_are_not_notified_or_linked(self):
        cid = self.comment(self.admin, f'@[Nobody](mention:{self.outsider}) @[Otto](mention:{self.other})')
        self.assertEqual(self.stored(cid), '@Nobody @Otto')
        self.assertEqual(self.notices(self.outsider), [])
        self.assertEqual(self.notices(self.other), [])

    def test_self_mention_is_silent_and_names_are_canonicalised(self):
        cid = self.comment(self.dev, f'@[Spoofed name](mention:{self.dev}) and @[Fake](mention:{self.admin})')
        self.assertEqual(self.stored(cid), f'@[Dev_1](mention:{self.dev}) and @[Ada](mention:{self.admin})')
        self.assertEqual(self.notices(self.dev, 'mention'), [])
        self.assertEqual(len(self.notices(self.admin, 'mention')), 1)

    def test_edit_only_notifies_new_mentions(self):
        cid = self.comment(self.admin, f'@[Dev_1](mention:{self.dev})')
        app.edit_comment(self.project, self.task, cid, app.CommentInput(body=f'@[Dev_1](mention:{self.dev}) edited @[Rita](mention:{self.req})'), self.users[self.admin])
        self.assertEqual(len(self.notices(self.dev, 'mention')), 1)
        self.assertEqual(len(self.notices(self.req, 'mention')), 1)

    def test_mentionable_lists_only_people_who_can_see_the_task(self):
        with app.connect() as db:
            names = [p['name'] for p in app.notifications.mentionable(db, self.project, self.task)]
        self.assertEqual(names, ['Ada', 'Dev_1', 'Rita'])
        with app.connect() as db:
            self.assertEqual([p['name'] for p in app.notifications.mentionable(db, self.project, self.task, 'dev_')], ['Dev_1'])
            self.assertEqual(app.notifications.mentionable(db, self.project, self.task, '%'), [])
        found = app.task_mentionable(self.project, self.task, self.users[self.admin], 'ri')
        self.assertEqual([p['name'] for p in found], ['Rita'])
        with self.assertRaises(HTTPException):
            app.task_mentionable(self.project, self.task, self.users[self.outsider], '')


if __name__ == '__main__':
    unittest.main()
