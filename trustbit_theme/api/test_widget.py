from datetime import timedelta

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, get_datetime, getdate, nowdate

from trustbit_theme.api import widget


class TestWidgetTaskSummary(IntegrationTestCase):
	def setUp(self):
		frappe.cache.delete_value([widget.CACHE_KEY, widget.STALE_KEY])
		# Counts are compared against what the site already holds, so the test
		# also works on a site with real tasks.
		self.before = widget.compute_counts()

	def tearDown(self):
		frappe.cache.delete_value([widget.CACHE_KEY, widget.STALE_KEY])
		frappe.set_user("Administrator")

	def make_task(self, subject, end=None, status="Open", is_template=0):
		task = frappe.get_doc(
			{
				"doctype": "Task",
				"subject": f"_Test Widget {subject}",
				"status": status,
				"is_template": is_template,
				"exp_end_date": end,
			}
		)
		task.insert(ignore_permissions=True)
		return task

	def test_counts(self):
		today_start = get_datetime(getdate(nowdate()))
		yesterday = add_days(today_start, -1) + timedelta(hours=10)
		today_late = today_start + timedelta(hours=23, minutes=30)
		tomorrow = add_days(today_start, 1) + timedelta(hours=9)

		self.make_task("open no date")
		self.make_task("open future", tomorrow)
		self.make_task("overdue 1", yesterday)
		self.make_task("overdue 2", add_days(today_start, -30), status="Working")
		self.make_task("due today midnight", today_start)
		self.make_task("due today late", today_late, status="Pending Review")
		# None of these may be counted, even with past or today's dates.
		self.make_task("completed", yesterday, status="Completed")
		self.make_task("cancelled", today_late, status="Cancelled")
		self.make_task("template", yesterday, is_template=1)

		after = widget.compute_counts()
		self.assertEqual(after["open"] - self.before["open"], 6)
		self.assertEqual(after["overdue"] - self.before["overdue"], 2)
		self.assertEqual(after["due_today"] - self.before["due_today"], 2)

	def test_response_shape_and_cache(self):
		frappe.set_user("Guest")
		first = widget.task_summary()
		self.assertEqual(set(first), {"open", "overdue", "due_today", "at"})
		self.assertTrue(first["at"].endswith("Z"))
		self.assertLess(len(frappe.as_json(first)), 1024)

		# A task added now is not seen until the 60 s cache expires.
		self.make_task("after cache", add_days(get_datetime(getdate(nowdate())), -1))
		self.assertEqual(widget.task_summary(), first)

		frappe.cache.delete_value(widget.CACHE_KEY)
		self.assertEqual(widget.task_summary()["open"], first["open"] + 1)

	def test_error_returns_zeros(self):
		original = widget.compute_counts

		def boom():
			raise RuntimeError("db down")

		widget.compute_counts = boom
		try:
			result = widget.task_summary()
		finally:
			widget.compute_counts = original

		self.assertEqual(result["open"], 0)
		self.assertEqual(result["overdue"], 0)
		self.assertEqual(result["due_today"], 0)
		self.assertIs(result["error"], True)
