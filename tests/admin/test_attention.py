"""The badges on Settings' menu: what waits on an administrator, by its part (1.0.119)"""
import ast
import json
import logging
from pathlib import Path
import tempfile
import types
import unittest

APP = Path(__file__).resolve().parents[2] / "admin/app.py"


class FakeApp:
	logger = logging.getLogger("attention-test")

	def route(self, *args, **kwargs):
		return lambda function: function


def read_json(path, default):
	try:
		return json.loads(Path(path).read_text())
	except (OSError, ValueError):
		return default


def lifted(state, update=None, auto=None, servers=None, release="1.0.123-abc"):
	tree = ast.parse(APP.read_text())
	nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in ("api_attention", "mail_error_shown", "servers_behind", "release_numbers")]
	health = types.SimpleNamespace(read_json=read_json, STATE=state / "health", UNATTENDED_GRACE=2 * 24 * 3600)
	jobs = types.SimpleNamespace(read_json=read_json, STATE=state / "cron-watch")
	keep_alive = types.SimpleNamespace(report=types.SimpleNamespace(read_json=read_json, MAIL=state / "mail.json"), STATE=state / "keep-alive")
	namespace = {"app": FakeApp(), "require_admin": lambda: None, "jsonify": lambda data: data, "Path": Path, "DATA": str(state / "data"),
				 "_health": health, "_cron_watch": jobs, "_keep_alive_module": keep_alive,
				 "system_update_status": lambda: update or {"status": "current"}, "os": __import__("os"),
				 "servers_status_kept": lambda: servers, "this_release": lambda: release, "time": __import__("time")}
	exec(compile(ast.Module(body=nodes, type_ignores=[]), "attention", "exec"), namespace)
	return namespace["api_attention"]


class AttentionTests(unittest.TestCase):
	def setUp(self):
		self.folder = tempfile.TemporaryDirectory()
		self.state = Path(self.folder.name)
		for name in ("health", "cron-watch", "keep-alive", "data"):
			(self.state / name).mkdir()

	def tearDown(self):
		self.folder.cleanup()

	def write(self, path, data):
		(self.state / path).write_text(json.dumps(data))

	def test_nothing_waiting_shows_no_badge(self):
		self.assertEqual(lifted(self.state)(), {})

	def test_each_part_counts_what_waits_there(self):
		self.write("health/alerts.json", {"open": {"disk:/": "/ is 95 % full", "memory": "92 % used"}})
		self.write("health/updates.json", {"security": 3, "reboot": True})
		self.write("cron-watch/alerts.json", {"open": {"a": {"name": "Backup", "command": "/usr/local/bin/backup"}}, "mail_error": {"error": "refused"}})
		self.write("data/usage-state.json", {"open": {"x": {}}})
		found = lifted(self.state, update={"status": "available", "mode": "release", "latest_version": "9.9.9"})()
		self.assertEqual(found["health"]["count"], 2)
		self.assertEqual(found["health"]["tone"], "red")
		self.assertIn("3 security updates", found["updates"]["title"])
		# Each says what on its part it is about, ringed when the part is opened from its badge
		self.assertEqual(found["jobs"], {"count": 1, "tone": "red", "title": "1 job failing: Backup", "focus": ["job:/usr/local/bin/backup"]})
		self.assertEqual(found["health"]["focus"], ["health"])
		self.assertEqual(found["usage"]["focus"], ["usage"])
		self.assertEqual(found["notifications"]["focus"], ["notify:jobs"])
		self.assertEqual(found["usage"]["tone"], "amber")
		self.assertEqual(found["notifications"]["title"], "Could not be mailed: Job alerts")
		# The OS's updates and restart on Updates, beside Harbor's own, counted apart for the master's badge
		self.assertEqual(found["updates"], {"count": 3, "tone": "amber", "title": "Harbor v9.9.9 is out\n3 security updates for the OS\nThe server needs a restart",
											"focus": ["harbor", "os-updates"], "os": 2})

	def test_a_mail_error_put_right_since_shows_no_badge(self):
		"""Usage alerts said "No mail server is set up" from before there was one: a badge on Notifications stayed after the
		mail server was set up, until Usage next had something to mail (1.0.122)"""
		import os
		self.write("mail.json", {"host": "mail.example.com"})
		saved = os.path.getmtime(self.state / "mail.json")
		# From before its time was kept, and with its time before the mail server was saved: both put right
		self.write("data/usage-state.json", {"open": {}, "mail_error": "No mail server is set up"})
		self.write("cron-watch/alerts.json", {"open": {}, "mail_error": {"at": saved - 60, "error": "refused"}})
		self.assertNotIn("notifications", lifted(self.state)())
		# One after it: still told
		self.write("data/usage-state.json", {"open": {}, "mail_error": "refused", "mail_error_at": saved + 60})
		self.assertEqual(lifted(self.state)()["notifications"]["title"], "Could not be mailed: Usage alerts")
		# No mail server at all: told as it is
		(self.state / "mail.json").unlink()
		self.write("cron-watch/alerts.json", {"open": {}})
		self.write("data/usage-state.json", {"open": {}, "mail_error": "No mail server is set up"})
		self.assertEqual(lifted(self.state)()["notifications"]["title"], "Could not be mailed: Usage alerts")

	def test_servers_with_an_older_harbor(self):
		"""Servers had no badge while servers waited for Harbor's update (1.0.123): counted as Update all takes them, from
		the servers as last read"""
		harbor = lambda name: {"name": name}
		servers = [{"name": "HARBOR", "this": True, "reachable": True, "compatible": True, "harbor": harbor("1.0.123-abc")},
				   {"name": "sql-01", "reachable": True, "compatible": True, "harbor": harbor("1.0.120-def")},
				   {"name": "test-01", "reachable": True, "compatible": True, "harbor": harbor("1.0.99-aaa")},
				   {"name": "new-01", "reachable": True, "compatible": True, "harbor": harbor("1.0.124-bbb")},
				   {"name": "off-01", "reachable": False, "compatible": True, "harbor": harbor("1.0.1-ccc")},
				   {"name": "win", "kind": "windows", "reachable": True}]
		found = lifted(self.state, servers=servers)()["servers"]
		self.assertEqual(found, {"count": 2, "tone": "amber", "title": "2 servers have an older Harbor: sql-01, test-01", "focus": ["server:sql-01", "server:test-01"]})
		# Not read yet: no badge, and nothing waits for it
		self.assertNotIn("servers", lifted(self.state, servers=None)())

	def test_an_open_alert_is_not_counted_twice(self):
		"""One security update showed 2 on Health: its alert (Updates waiting) and the updates themselves (1.0.129)"""
		self.write("health/alerts.json", {"open": {"updates": {"why": "1 security update waiting", "since": 1}, "reboot": {"why": "The server asks to be restarted", "since": 1}}})
		self.write("health/updates.json", {"security": 1, "reboot": True})
		self.assertEqual(lifted(self.state)()["updates"]["count"], 2)
		self.write("health/alerts.json", {"open": {"updates": {"why": "1 security update waiting", "since": 1}}})
		self.assertEqual(lifted(self.state)()["updates"]["count"], 2)
		self.write("health/updates.json", {"security": 1, "reboot": False})
		# Said as the alert says it, not as the dict it is kept as
		self.assertEqual(lifted(self.state)()["updates"], {"count": 1, "tone": "red", "title": "1 security update waiting", "focus": ["os-updates"], "os": 1})
		self.assertNotIn("health", lifted(self.state)())

	def test_only_updates_waiting_is_amber(self):
		self.write("health/updates.json", {"security": 0, "reboot": True})
		self.assertEqual(lifted(self.state)()["updates"], {"count": 1, "tone": "amber", "title": "The server needs a restart", "focus": ["os-updates"], "os": 1})

	def test_security_updates_installed_by_themselves_wait_as_the_mail_does(self):
		"""linux-02's 4 security updates showed 1 on Health, its card Fine and Health not in its menu: unattended-upgrades
		installs them, and Server health mails them only after two days. They are on Updates, after the same two days"""
		import time
		self.write("health/updates.json", {"security": 4, "reboot": False, "unattended": True})
		self.write("health/alerts.json", {"open": {}, "updates_since": time.time() - 3600})
		self.assertEqual(lifted(self.state)(), {})
		self.write("health/alerts.json", {"open": {}, "updates_since": time.time() - 3 * 24 * 3600})
		self.assertEqual(lifted(self.state)()["updates"]["title"], "4 security updates for the OS")
		# Not installed by themselves: something to do at once
		self.write("health/updates.json", {"security": 4, "reboot": False, "unattended": False})
		self.write("health/alerts.json", {"open": {}})
		self.assertEqual(lifted(self.state)()["updates"]["count"], 1)


if __name__ == "__main__":
	unittest.main()
