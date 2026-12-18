"""Public, read-only task counts for the phone Home Screen widget.

URL: /api/method/trustbit_theme.api.widget.task_summary

The widget cannot log in, so this is open to Guest. It returns counts, in
total and per project. Project names are public here: the owner decided so on
2026-12-19, knowing anyone with the URL can read them. Still no task subjects,
task names, assignees or IDs. It never answers with a 4xx,
because iOS drops a widget whose URL ever does: internal errors and rate-limit
hits both still answer 200 (see task_summary).
"""

from datetime import datetime, timedelta, timezone

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import get_datetime, getdate, nowdate

CACHE_KEY = "trustbit_widget:task_summary:v2"
# Last good answer, kept longer, served when a caller is over the rate limit.
STALE_KEY = "trustbit_widget:task_summary:v2:last"
CACHE_SECONDS = 60
STALE_SECONDS = 24 * 60 * 60

# Task.status options in ERPNext 16 are Open, Working, Pending Review, Overdue,
# Template, Completed, Cancelled. A template task is is_template = 1 (its
# controller forces status "Template"); both are excluded.
CLOSED_STATUSES = ("Completed", "Cancelled", "Template")
# Keeps the reply under 1 KB: the busiest projects, the rest summed as one row.
MAX_PROJECTS = 8
NAME_CHARS = 40


def _utc_now():
	return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _zeros():
	return {"open": 0, "overdue": 0, "due_today": 0, "projects": [], "at": _utc_now(), "error": True}


def compute_counts():
	"""Count open tasks. Reads only.

	exp_end_date is a Datetime in ERPNext 16, stored naive in the site's system
	time zone, so "today" is the system-time-zone day [00:00, next 00:00).
	"""
	today_start = get_datetime(getdate(nowdate()))
	tomorrow_start = today_start + timedelta(days=1)

	rows = frappe.db.sql(
		"""
		select
			t.project,
			p.project_name,
			count(*),
			coalesce(sum(t.exp_end_date < %(today)s), 0),
			coalesce(sum(t.exp_end_date >= %(today)s and t.exp_end_date < %(tomorrow)s), 0)
		from `tabTask` t
		left join `tabProject` p on p.name = t.project
		where ifnull(t.is_template, 0) = 0
			and t.status not in %(closed)s
		group by t.project, p.project_name
		""",
		{"today": today_start, "tomorrow": tomorrow_start, "closed": CLOSED_STATUSES},
	)

	projects = [
		{
			"name": ((title or code or "").strip() or "No project")[:NAME_CHARS],
			"open": int(n),
			"overdue": int(late),
			"due_today": int(today),
		}
		for code, title, n, late, today in rows
	]
	projects.sort(key=lambda x: (-x["overdue"], -x["due_today"], -x["open"], x["name"]))
	if len(projects) > MAX_PROJECTS:
		rest = projects[MAX_PROJECTS - 1 :]
		projects = projects[: MAX_PROJECTS - 1] + [
			{
				"name": f"{len(rest)} other projects",
				"open": sum(x["open"] for x in rest),
				"overdue": sum(x["overdue"] for x in rest),
				"due_today": sum(x["due_today"] for x in rest),
			}
		]

	return {
		"open": sum(x["open"] for x in projects),
		"overdue": sum(x["overdue"] for x in projects),
		"due_today": sum(x["due_today"] for x in projects),
		"projects": projects,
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
