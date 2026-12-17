"""The document worker survives database errors: it backs off, reports the failure and keeps running."""
import os
import unittest
from unittest import mock

from backend import app, document_search


class Stop(BaseException):
    """Ends the otherwise endless worker loop in a test."""


class WorkerResilienceTest(unittest.TestCase):
    def setUp(self):
        patches = [
            mock.patch.dict(os.environ, {"TASKLINE_DOCUMENTS_ENABLED": "true"}),
            mock.patch("backend.wiki_images.cleanup_wiki_images"),
            mock.patch("backend.documents.cleanup_document_storage"),
            mock.patch("backend.document_wiki.process_one", return_value=False),
            mock.patch("backend.document_recommendations.process_one", return_value=False),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.beats = mock.patch.object(app, "heartbeat").start()
        self.addCleanup(mock.patch.stopall)

    def test_backs_off_reports_and_recovers(self):
        outcomes = [RuntimeError("db gone"), RuntimeError("db gone"), True, Stop()]
        delays = []
        with mock.patch.object(document_search, "process_one", side_effect=outcomes), \
                mock.patch.object(document_search.time, "sleep", side_effect=delays.append):
            with self.assertRaises(Stop):
                document_search.worker()
        self.assertEqual(delays, [2, 4])  # the successful pass processed a job, so it does not sleep
        calls = [c.args for c in self.beats.call_args_list]
        self.assertEqual(calls, [("document_worker", 60, "document job processing failed")] * 2 + [("document_worker", 60)])

    def test_once_returns_after_a_failure(self):
        with mock.patch.object(document_search, "process_one", side_effect=RuntimeError("db gone")):
            document_search.worker(once=True)
        self.beats.assert_called_once_with("document_worker", 60, "document job processing failed")

    def test_delay_is_capped(self):
        self.assertEqual([document_search.retry_delay(n) for n in (1, 2, 5, 6, 20)], [2, 4, 32, 60, 60])


if __name__ == "__main__":
    unittest.main()
