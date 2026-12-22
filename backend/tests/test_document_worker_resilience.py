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
                mock.patch.object(document_search, "pause", side_effect=delays.append):
            with self.assertRaises(Stop):
                document_search.worker()
        self.assertEqual(delays, [2, 4])  # the successful pass processed a job, so it does not sleep
        calls = [c.args for c in self.beats.call_args_list]
        self.assertEqual(calls, [("document_worker", 60, "document job processing failed")] * 2 + [("document_worker", 60)])

    def test_once_propagates_failure_to_the_cli(self):
        with mock.patch.object(document_search, "process_one", side_effect=RuntimeError("db gone")):
            with self.assertRaisesRegex(RuntimeError, "db gone"):
                document_search.worker(once=True)
        self.beats.assert_called_once_with("document_worker", 60, "document job processing failed")

    def test_external_attachments_only_report_cleanup_success(self):
        env = {"TASKLINE_DOCUMENTS_ENABLED": "false", "TASKLINE_ATTACHMENTS_EXTERNAL": "true"}
        with mock.patch.dict(os.environ, env), mock.patch.object(document_search, "process_one") as index:
            document_search.worker(once=True)
        index.assert_not_called()
        self.beats.assert_called_once_with("document_worker", 60)

    def test_failed_cleanup_cannot_be_masked_by_idle_indexing(self):
        env = {"TASKLINE_DOCUMENTS_ENABLED": "false", "TASKLINE_ATTACHMENTS_EXTERNAL": "true"}
        with mock.patch.dict(os.environ, env), mock.patch("backend.documents.cleanup_document_storage",
                                                        side_effect=RuntimeError("cleanup failed")):
            with self.assertRaisesRegex(RuntimeError, "cleanup failed"):
                document_search.worker(once=True)
        self.beats.assert_called_once_with("document_worker", 60, "storage cleanup failed")

    def test_once_propagates_overview_and_recommendation_failures(self):
        for module in ("document_wiki", "document_recommendations"):
            with self.subTest(module=module), mock.patch.object(document_search, "process_one", return_value=False), \
                    mock.patch("backend." + module + ".process_one", side_effect=RuntimeError("db gone")):
                with self.assertRaisesRegex(RuntimeError, "db gone"):
                    document_search.worker(once=True)

    def test_stop_request_finishes_the_current_job_and_leaves(self):
        def job():
            document_search.request_stop()
            return True

        self.addCleanup(setattr, document_search, "_stop", False)
        with mock.patch.object(document_search, "process_one", side_effect=job) as process:
            document_search.worker()
        process.assert_called_once()

    def test_delay_is_capped(self):
        self.assertEqual([document_search.retry_delay(n) for n in (1, 2, 5, 6, 20)], [2, 4, 32, 60, 60])


if __name__ == "__main__":
    unittest.main()
