"""What Harbor is working on (lib/working.py), and keep-alive that does not report it as a problem"""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from harbor import cli
from harbor.core.working import marks

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("keep_alive_working", ROOT / "lib/keep_alive.py")
keep_alive = importlib.util.module_from_spec(spec)
spec.loader.exec_module(keep_alive)


class WorkingTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)
		self.marks = self.root / "working"
		for module in (marks(), keep_alive.working):
			patcher = patch.object(module, "FOLDER", self.marks)
			patcher.start()
			self.addCleanup(patcher.stop)

	def test_busy_while_it_runs_and_a_few_minutes_after(self):
		working = marks()
		self.assertFalse(working.busy("shop.dk"))
		with working.on(["shop.dk", "shop.dk/prod"]):
			self.assertTrue(working.busy("shop.dk"))
			self.assertTrue(working.busy("shop.dk/prod"))
			self.assertFalse(working.busy("hop.dk"))
			self.assertFalse(working.busy("shop.dk", now=time.time() + working.LONGEST + 10), "stuck")
		self.assertTrue(working.busy("shop.dk/prod"))
		for name in ("shop.dk", "shop.dk/prod"):
			self.assertFalse(working.busy(name, now=time.time() + working.GRACE + 10))
		self.assertEqual(list(self.marks.iterdir()), [], "what is over is cleared away")

	def test_a_new_release_marks_by_its_own_lib(self):
		"""Taken into use on a server with an older one, /opt/harbor/current is still that: its lib has no working.py, and
		1.6.18 could not be given to any server"""
		code = ("import pathlib; from harbor.core import paths; paths.LIB = paths.CURRENT = paths.INSTALL = pathlib.Path('/an/older/release/lib')\n"
				"from harbor import cli; print(cli.marked_as_working(cli.parser().parse_args(['self', 'use', '1.2.3'])) and cli.sys.modules['working'].__file__)")
		ran = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
		self.assertEqual((ran.stdout.strip(), ran.stderr), (str(ROOT / "lib/working.py"), ""))

	def test_killed_work_is_not_work(self):
		ended = subprocess.Popen(["true"])
		ended.wait()
		marks().write(marks().marker("shop.dk", ended.pid), {"pid": ended.pid, "since": int(time.time())})
		self.assertFalse(marks().busy("shop.dk"))

	def test_the_mark_of_a_script_where_the_site_is(self):
		subprocess.run(["bash", "-euc", marks().shell("shop.dk", 600)], check=True)
		self.assertTrue(marks().busy("shop.dk"))
		self.assertFalse(marks().busy("shop.dk", now=time.time() + 700))

	def test_what_the_commands_work_on(self):
		def names(*argv, target=""):
			with patch.dict(os.environ, {"VNS_TARGET": target}):
				return cli.worked_on(cli.parser().parse_args(argv))
		self.assertEqual(names("site", "publish", "shop.dk"), ["shop.dk"])
		self.assertEqual(names("env", "publish", "shop.dk", target="staging"), ["shop.dk/staging"])
		self.assertEqual(names("env", "publish", "shop.dk"), ["shop.dk/prod"])
		self.assertEqual(names("env", "remote", "shop.dk", "restart", target="staging"), ["shop.dk/staging"])
		self.assertEqual(names("env", "sync", "shop.dk", "staging", "main,test"), ["shop.dk", "shop.dk/test"])
		self.assertEqual(names("site", "rename", "shop.dk", "new.dk"), ["shop.dk", "new.dk"])
		# Open for hours, and nothing that stops the site
		self.assertEqual(names("env", "remote", "shop.dk", "shell"), [])
		self.assertEqual(names("site", "check-service", "shop.dk"), [])
		self.assertEqual(names("server", "init"), [])

	def site(self, state="active", down=True, restarts=0, started=10 ** 6):
		"""warm_sites with one site: started so many seconds ago, as systemd says it"""
		web, units, configs = (self.root / name for name in ("www", "units", "configs"))
		(web / "shop.dk").mkdir(parents=True, exist_ok=True)
		for folder in (units, configs):
			folder.mkdir(exist_ok=True)
		(units / "shop.dk.service").write_text("ExecStart=/usr/lib/dotnet/dotnet app.dll --urls http://127.0.0.1:4001")
		(configs / "shop.dk.conf").write_text("ServerName shop.dk\n")

		def run(command, **kwargs):
			if command[1] == "show":
				return Mock(returncode=0, stdout=f"ActiveEnterTimestampMonotonic={int((time.monotonic() - started) * 1e6)}\nNRestarts={restarts}\n")
			return Mock(returncode=0 if state == "active" else 3, stdout=state + "\n")
		opener = Mock()
		if down:
			opener.open.side_effect = keep_alive.urllib.error.URLError("Connection refused")
		else:
			opener.open.return_value.__enter__ = Mock(return_value=Mock())
			opener.open.return_value.__exit__ = Mock(return_value=False)
		results = []
		with patch.object(keep_alive.subprocess, "run", side_effect=run), patch.object(keep_alive.urllib.request, "build_opener", return_value=opener):
			keep_alive.warm_sites(web, units, configs, results=results)
		return results[0]

	def test_a_site_that_is_published_is_not_down(self):
		self.assertEqual(self.site()["problems"], {"down": "Connection refused"})
		self.assertEqual(self.site(state="failed")["problems"], {"service": "shop.dk.service has failed"})
		with marks().on(["shop.dk"]):
			for found in (self.site(), self.site(state="failed"), self.site(state="inactive")):
				self.assertEqual((found["problems"], found["busy"]), ({}, True))
			self.assertNotIn("busy", self.site(down=False))

	def test_a_site_that_has_just_started_is_not_down_but_one_that_keeps_failing_is(self):
		self.assertEqual(self.site(started=20)["problems"], {})
		self.assertEqual(self.site(started=20, restarts=3)["problems"], {"down": "Connection refused"})
		self.assertEqual(self.site(started=20 * 60)["problems"], {"down": "Connection refused"})

	def test_an_environment_elsewhere_that_is_published_is_not_down(self):
		(self.root / "state").mkdir()
		saved = self.root / "state/environments.json"
		saved.write_text(json.dumps({"shop.dk/prod": {"state": "active", "checked": int(time.time()) - 60, "error": ""}}))
		opener = Mock()
		opener.open.side_effect = keep_alive.urllib.error.URLError("Connection refused")

		def ask():
			found = []
			with patch.object(keep_alive, "environment_urls", return_value=[("shop.dk/prod", "http://shop.dk/")]), patch.object(keep_alive, "windows_urls", return_value=[]):
				keep_alive.warm_environments(self.root, opener, results=saved, found=found)
			return found[0], json.loads(saved.read_text())["shop.dk/prod"]["state"]
		with marks().on(["shop.dk/prod"]):
			found, state = ask()
			self.assertEqual((found["problems"], found["busy"], state), ({}, True, "active"))
		for path in self.marks.iterdir():
			path.unlink()
		found, state = ask()
		self.assertEqual((found["problems"], state), ({"down": "Connection refused"}, "failed"))

	def test_a_publish_neither_solves_nor_starts_a_problem(self):
		sent = []

		def record(**item):
			return keep_alive.report.record([{"name": "shop.dk", **item}], {"enabled": True, "when": "change", "emails": ["ops@example.com"]},
				self.root, mail={"host": "mail.example.com"}, sender=lambda *args, **kwargs: sent.append(args[2]), hostname="server")
		self.assertEqual(record(problems={}, busy=True), [])
		self.assertEqual(sent, [])
		record(problems={"down": "HTTP 500"})
		self.assertEqual(len(sent), 1)
		self.assertEqual(record(problems={}, busy=True), [])
		self.assertEqual(len(sent), 1)
		self.assertEqual([item["event"] for item in record(problems={})], ["recovered"])
		self.assertEqual(len(sent), 2)


if __name__ == "__main__":
	unittest.main()
