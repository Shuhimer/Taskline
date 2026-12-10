import unittest
from datetime import datetime, timezone

from backend import cron


def at(*args):
    return datetime(*args, tzinfo=timezone.utc)


class CronTest(unittest.TestCase):
    def test_weekly_monday_in_seoul(self):
        rule = cron.parse("0 9 * * mon", "Asia/Seoul")
        # 2026-01-01 is a Thursday; the next Monday 09:00 KST is 00:00 UTC on 2026-01-05.
        self.assertEqual(rule.next_after(at(2026, 1, 1), "Asia/Seoul"), at(2026, 1, 5, 0, 0))

    def test_strictly_after_and_monthly(self):
        rule = cron.parse("30 8 1 * *")
        self.assertEqual(rule.next_after(at(2026, 3, 1, 8, 29)), at(2026, 3, 1, 8, 30))
        self.assertEqual(rule.next_after(at(2026, 3, 1, 8, 30)), at(2026, 4, 1, 8, 30))

    def test_day_of_month_or_weekday_when_both_restricted(self):
        rule = cron.parse("0 0 13 * fri")
        self.assertEqual(rule.next_after(at(2026, 2, 1)), at(2026, 2, 6))   # first Friday
        self.assertEqual(rule.next_after(at(2026, 2, 12, 1)), at(2026, 2, 13))

    def test_lists_ranges_steps_and_sunday_seven(self):
        rule = cron.parse("0 9-17/4 * * 1-5,7")
        self.assertEqual(sorted(rule.hours), [9, 13, 17])
        self.assertEqual(sorted(rule.weekdays), [0, 1, 2, 3, 4, 5])

    def test_leap_day_and_never(self):
        self.assertEqual(cron.parse("0 0 29 2 *").next_after(at(2026, 1, 1)), at(2028, 2, 29))
        with self.assertRaises(cron.CronError):
            cron.parse("0 0 31 2 *").next_after(at(2026, 1, 1))

    def test_rejects_bad_or_too_frequent(self):
        for bad in ["", "* * * *", "61 * * * *", "0 25 * * *", "a b c d e", "*/0 * * * *", "0 0 * * mon-xyz", "5-1 * * * *"]:
            with self.assertRaises(cron.CronError, msg=bad):
                cron.parse(bad)
        for frequent in ["* * * * *", "*/5 * * * *", "0,30 * * * *"]:
            with self.assertRaises(cron.CronError, msg=frequent):
                cron.parse(frequent)
        cron.parse("0 * * * *")
        with self.assertRaises(cron.CronError):
            cron.parse("0 0 * * *", "Mars/Olympus")

    def test_dst_keeps_local_time(self):
        rule = cron.parse("0 9 * * *", "America/New_York")
        before = rule.next_after(at(2026, 3, 7, 13), "America/New_York")   # 08:00 EST -> 09:00 EST = 14:00 UTC
        after = rule.next_after(at(2026, 3, 8, 15), "America/New_York")    # EDT: 13:00 UTC
        self.assertEqual((before.hour, after.hour), (14, 13))


if __name__ == "__main__":
    unittest.main()
