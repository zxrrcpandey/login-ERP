"""Public, read-only task counts for the phone Home Screen widget.

URL: /api/method/trustbit_theme.api.widget.task_summary

The widget cannot log in, so this is open to Guest. It returns counts only:
no subjects, names, assignees, projects or IDs. It never answers with a 4xx,
because iOS drops a widget whose URL ever does: internal errors and rate-limit
hits both still answer 200 (see task_summary).
"""

from datetime import datetime, timedelta, timezone

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import get_datetime, getdate, nowdate

CACHE_KEY = "trustbit_widget:task_summary"
# Last good answer, kept longer, served when a caller is over the rate limit.
STALE_KEY = "trustbit_widget:task_summary:last"
CACHE_SECONDS = 60
STALE_SECONDS = 24 * 60 * 60

# Task.status options in ERPNext 16 are Open, Working, Pending Review, Overdue,
# Template, Completed, Cancelled. A template task is is_template = 1 (its
# controller forces status "Template"); both are excluded.
CLOSED_STATUSES = ("Completed", "Cancelled", "Template")


def _utc_now():
	return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _zeros():
	return {"open": 0, "overdue": 0, "due_today": 0, "at": _utc_now(), "error": True}


def compute_counts():
	"""Count open tasks. Reads only.

	exp_end_date is a Datetime in ERPNext 16, stored naive in the site's system
	time zone, so "today" is the system-time-zone day [00:00, next 00:00).
	"""
	today_start = get_datetime(getdate(nowdate()))
	tomorrow_start = today_start + timedelta(days=1)

	row = frappe.db.sql(
		"""
		select
			count(*),
			coalesce(sum(exp_end_date < %(today)s), 0),
			coalesce(sum(exp_end_date >= %(today)s and exp_end_date < %(tomorrow)s), 0)
		from `tabTask`
		where ifnull(is_template, 0) = 0
			and status not in %(closed)s
		""",
		{"today": today_start, "tomorrow": tomorrow_start, "closed": CLOSED_STATUSES},
	)[0]

	return {
		"open": int(row[0]),
		"overdue": int(row[1]),
		"due_today": int(row[2]),
		"at": _utc_now(),
	}


@rate_limit(limit=120, seconds=60 * 60, ip_based=True)
def _rate_limited_summary():
	cached = frappe.cache.get_value(CACHE_KEY)
	if cached:
		return cached

	result = compute_counts()
	frappe.cache.set_value(CACHE_KEY, result, expires_in_sec=CACHE_SECONDS)
	frappe.cache.set_value(STALE_KEY, result, expires_in_sec=STALE_SECONDS)
	return result


@frappe.whitelist(allow_guest=True, methods=["GET"])
def task_summary():
	try:
		return _rate_limited_summary()
	except frappe.RateLimitExceededError:
		# frappe.throw queued a message for the response; drop it so the body
		# stays small and the status stays 200.
		frappe.local.message_log = []
		return frappe.cache.get_value(STALE_KEY) or _zeros()
	except Exception:
		frappe.local.message_log = []
		# File log, not Error Log: an Error Log row would be a DB write.
		frappe.logger("trustbit_widget", allow_site=True).exception("task_summary failed")
		return _zeros()
