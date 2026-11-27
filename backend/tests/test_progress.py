import unittest
from datetime import date, timedelta

from backend.app import summarize


def task(task_id, parent=None, status="todo", progress=0, comments=0):
    return dict(id=task_id, parent_id=parent, status=status, manual_progress=progress,
                started_at=None, ended_at=None, due_date=date.today() - timedelta(days=1),
                comment_count=comments, attachment_count=0)


class ProgressTest(unittest.TestCase):
    def test_each_direct_child_has_equal_weight(self):
        tasks = [task(1), task(2, 1), task(3, 2, "done"), task(4, 2, "doing", 60),
                 task(5, 1, "doing", 20), task(6, 1, "rejected", comments=2)]
        rows, totals = summarize(tasks)
        self.assertEqual(rows[1]["progress"], 80)
        self.assertEqual(totals["progress"], 50)
        self.assertEqual(rows[0]["comment_count"], 2)
        self.assertTrue(rows[0]["overdue"])
        self.assertFalse(rows[-1]["overdue"])

    def test_rejected_group_excluded_from_project_average(self):
        rows, totals = summarize([task(1), task(2, 1, "rejected"), task(3, status="done")])
        self.assertEqual(rows[0]["status"], "rejected")
        self.assertEqual(totals["progress"], 100)
