import asyncio
import os
import unittest
from unittest.mock import MagicMock, patch

from backend import app, migrate


class MigrationTest(unittest.TestCase):
    def test_migration_locks_then_executes_schema(self):
        db = MagicMock()
        migrate.migrate(db)
        calls = db.execute.call_args_list
        self.assertEqual(calls[0].args[0], 'SELECT pg_advisory_xact_lock(78516431)')
        self.assertIn('CREATE TABLE', calls[1].args[0])

    def test_startup_migration_default_and_opt_out(self):
        async def run(value):
            db = MagicMock()
            context = MagicMock()
            context.__enter__.return_value = db
            with patch.dict(os.environ, value, clear=True), patch.object(app, 'connect', return_value=context), \
                 patch.object(app, 'migrate') as run_migration:
                async with app.lifespan(app.app):
                    pass
                return run_migration.call_count, db.execute.call_args_list
        count, calls = asyncio.run(run({}))
        self.assertEqual(count, 1)
        self.assertIn('DELETE FROM agent_history', calls[-1].args[0])
        count, calls = asyncio.run(run({'TASKLINE_AUTO_MIGRATE': 'false'}))
        self.assertEqual(count, 0)
        self.assertIn('DELETE FROM agent_history', calls[-1].args[0])


if __name__ == '__main__':
    unittest.main()
