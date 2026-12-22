"""scripts/backup-job against a real database: backup, retention, refusal to store bad backups, and restore."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

import psycopg
from psycopg.conninfo import conninfo_to_dict

from backend import app, ops

SCRIPT = Path(app.__file__).parents[1] / 'scripts' / 'backup-job'
URL = os.getenv('TASKLINE_TEST_DATABASE_URL')


def unavailable():
    if not URL:
        return 'requires PostgreSQL test database'
    if not all(map(shutil.which, ('pg_dump', 'pg_restore', 'psql', 'flock', 'sha256sum'))):
        return 'requires the PostgreSQL client tools'
    client = int(re.search(r'\) (\d+)', subprocess.check_output(['pg_dump', '--version'], text=True))[1])
    with psycopg.connect(URL) as db:
        server = db.info.server_version // 10000
    return f'pg_dump {client} cannot dump a PostgreSQL {server} server' if client < server else None


class StatusTest(unittest.TestCase):
    def test_backup_is_reported_only_when_enabled(self):
        for value, expected in (('true', True), ('false', False)):
            with mock.patch.dict(os.environ, {'TASKLINE_BACKUP_ENABLED': value}):
                self.assertEqual('backup' in ops.optional_jobs(), expected)


class BackupJobTest(unittest.TestCase):
    def setUp(self):
        reason = unavailable()
        if reason and URL and os.getenv('CI'):
            self.fail(f'CI must run the backup tests: {reason}')
        if reason:
            self.skipTest(reason)
        self.name = 'backup_test_' + uuid.uuid4().hex[:12]
        self.admin = psycopg.connect(URL, autocommit=True)
        self.addCleanup(self.admin.close)
        self.admin.execute(f'CREATE DATABASE {self.name}')
        self.addCleanup(self.drop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root, self.documents = Path(folder.name, 'backups'), Path(folder.name, 'documents')
        self.documents.mkdir()
        info = conninfo_to_dict(URL)
        names = {'host': 'PGHOST', 'port': 'PGPORT', 'user': 'PGUSER', 'password': 'PGPASSWORD'}
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('PG', 'TASKLINE_', 'DATABASE_URL'))}
        self.env.update({names[k]: str(v) for k, v in info.items() if k in names})
        self.env.update(TASKLINE_DOCUMENT_STORAGE='filesystem', PGDATABASE=self.name, TASKLINE_BACKUP_ROOT=str(self.root), TASKLINE_BACKUP_DOCUMENTS=str(self.documents))
        with self.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            db.execute("INSERT INTO projects(name) VALUES('Keep me')")

    def drop(self):
        for suffix in ('', '_restoring', '_before_restore'):
            self.admin.execute(f'DROP DATABASE IF EXISTS {self.name}{suffix} WITH (FORCE)')

    def connect(self):
        return psycopg.connect(URL, dbname=self.name, options='-c search_path=public')

    def job(self, *args, **env):
        return subprocess.run(['sh', str(SCRIPT), *args], env={**self.env, **env}, capture_output=True, text=True, timeout=60)

    def backup(self):
        """One backup under a made-up earlier name, so several can be made within the same second."""
        result = self.job('once')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        newest = self.backups()[-1]
        self.made = getattr(self, 'made', 0) + 1
        return newest.rename(self.root / f'taskline-20260101-{self.made:06d}Z')

    def backups(self):
        return sorted(self.root.glob('taskline-*'))

    def projects(self):
        with self.connect() as db:
            return [row[0] for row in db.execute('SELECT name FROM projects ORDER BY id')]

    def test_backup_and_restore_database_and_documents(self):
        (self.documents / 'a').mkdir()
        (self.documents / 'a' / 'one').write_text('one')
        first = self.backup()
        (self.documents / 'a' / 'two').write_text('two')
        second = self.backup()
        self.assertEqual((first / 'documents/a/one').stat().st_ino, (second / 'documents/a/one').stat().st_ino)
        manifest = json.loads((second / 'manifest.json').read_text())
        self.assertEqual(manifest, {'version': 2, 'document_bytes': 6, 'document_count': 2,
                                    'storage': 'filesystem', 'database_bytes': (second / 'database.dump').stat().st_size})
        with self.connect() as db:
            details = db.execute("SELECT details FROM job_heartbeats WHERE name='backup'").fetchone()[0]
            self.assertEqual(details, dict(manifest, backup_count=2))
        self.assertEqual(second.stat().st_mode & 0o077, 0)
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT last_success_at IS NOT NULL,last_error FROM job_heartbeats WHERE name='backup'").fetchone(), (True, None))
            db.execute('DELETE FROM projects')
        shutil.rmtree(self.documents / 'a')
        (self.documents / 'newer').write_text('stays')
        result = self.job('restore', second.name)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.projects(), ['Keep me'])
        self.assertEqual({p.name: p.read_text() for p in self.documents.rglob('*') if p.is_file()}, {'one': 'one', 'two': 'two', 'newer': 'stays'})

    def test_only_the_newest_backups_are_kept(self):
        for _ in range(3):
            self.backup()
        self.assertEqual(self.job('once', TASKLINE_BACKUP_KEEP='2').returncode, 0)
        self.assertEqual(len(self.backups()), 2)
        self.assertEqual(self.backups()[0].name, 'taskline-20260101-000003Z')

    def test_failures_keep_existing_backups_and_are_reported(self):
        good = self.backup()
        with self.connect() as db:
            db.execute('ALTER TABLE projects RENAME TO projects_gone')
        self.assertEqual(self.job('once', TASKLINE_BACKUP_KEEP='1').returncode, 1)
        self.assertEqual(self.backups(), [good])
        self.assertEqual(list(self.root.glob('.partial-*')), [])
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT last_error FROM job_heartbeats WHERE name='backup'").fetchone(), ('backup failed',))

    def test_a_damaged_backup_is_never_restored(self):
        damaged = self.backup() / 'database.dump'
        data = bytearray(damaged.read_bytes())
        data[len(data) // 2] ^= 0xFF
        damaged.write_bytes(data)
        with self.connect() as db:
            db.execute("UPDATE projects SET name='Current'")
        self.assertEqual(self.job('restore', damaged.parent.name).returncode, 1)
        self.assertEqual(self.projects(), ['Current'])
        for name in ('', '../x', '.partial-x', 'missing'):
            self.assertNotEqual(self.job('restore', name).returncode, 0, name)

    def test_manifest_covers_document_files_and_metadata(self):
        (self.documents / 'one').write_text('abc')
        first = self.backup()
        original = first / 'documents/one'
        original.write_text('xyz')
        self.assertNotEqual(self.job('verify', first.name).returncode, 0)
        second = self.backup()
        self.assertEqual((second / 'documents/one').read_text(), 'abc')
        original.unlink()
        self.assertNotEqual(self.job('restore', first.name).returncode, 0)
        (second / 'manifest.json').write_text('{}')
        self.assertNotEqual(self.job('verify', second.name).returncode, 0)

    def test_filesystem_references_require_the_expected_data(self):
        digest = hashlib.sha256(b'abc').hexdigest()
        with self.connect() as db:
            db.execute("""INSERT INTO wiki_images(project_id,storage_key,media_type,size_bytes,sha256)
                          SELECT id,'wiki-images/example','image/png',3,%s FROM projects""", (digest,))
        self.assertNotEqual(self.job('once').returncode, 0)
        self.assertEqual(self.backups(), [])
        (self.documents / 'wiki-images').mkdir()
        path = self.documents / 'wiki-images/example'
        path.write_bytes(b'bad')
        self.assertNotEqual(self.job('once').returncode, 0)
        path.write_bytes(b'abc')
        first = self.backup()
        path.unlink()
        result = self.job('restore', first.name)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(path.read_bytes(), b'abc')

    def test_listing_and_copy_errors_do_not_prune_or_swap(self):
        (self.documents / 'one').write_text('abc')
        (self.documents / 'two').write_text('def')
        first = self.backup()
        tools = self.root / 'tools'
        tools.mkdir()
        env = {'PATH': f"{tools}:{os.environ['PATH']}", 'TASKLINE_BACKUP_KEEP': '1'}
        for command in ('find', 'stat'):
            stub = tools / command
            stub.write_text('#!/bin/sh\nexit 1\n')
            stub.chmod(0o755)
            self.assertNotEqual(self.job('once', **env).returncode, 0)
            self.assertEqual(self.backups(), [first])
            stub.unlink()
        with self.connect() as db:
            db.execute("UPDATE projects SET name='Current'")
        (self.documents / 'one').unlink()
        stub = tools / 'cp'
        stub.write_text('#!/bin/sh\necho partial > "$3"\nexit 1\n')
        stub.chmod(0o755)
        self.assertNotEqual(self.job('restore', first.name, **env).returncode, 0)
        self.assertEqual(self.projects(), ['Current'])
        self.assertFalse((self.documents / 'one').exists())
        stub.unlink()
        self.assertEqual(self.job('restore', first.name).returncode, 0)

    def test_legacy_requires_explicit_consent(self):
        first = self.backup()
        (first / 'manifest.json').unlink()
        dump = first / 'database.dump'
        (first / 'SHA256SUMS').write_text(hashlib.sha256(dump.read_bytes()).hexdigest() + '  database.dump\n')
        shutil.copyfile(dump, self.root / 'single.dump')
        for name in (first.name, 'single.dump'):
            self.assertNotEqual(self.job('verify', name).returncode, 0)
            self.assertEqual(self.job('verify', name, TASKLINE_BACKUP_ALLOW_LEGACY='true').returncode, 0)

    def test_health_follows_the_newest_backup(self):
        self.assertEqual(self.job('health').returncode, 1)
        stamp = self.backup() / 'SHA256SUMS'
        self.assertEqual(self.job('health').returncode, 0)
        os.utime(stamp, (stamp.stat().st_mtime - 40 * 3600,) * 2)
        self.assertEqual(self.job('health').returncode, 1)
        self.assertEqual(self.job('health', TASKLINE_BACKUP_ENABLED='false').returncode, 0)


if __name__ == '__main__':
    unittest.main()
