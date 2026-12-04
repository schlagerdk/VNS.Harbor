"""One change to Apache at a time on a server (1.0.187): sites made at once on prod-01 left a reload reading apache2.conf
half written while acme.sh wrote it back, and Apache stopped until someone started it"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

from harbor.core import apache_lock
from harbor.core.system import RecordingSystem, System
from harbor.environments import settings


class ApacheLockTests(unittest.TestCase):
	def setUp(self):
		self.folder = tempfile.TemporaryDirectory()
		self.addCleanup(self.folder.cleanup)
		self.lock = os.path.join(self.folder.name, "lock", "harbor-apache.lock")

	def test_what_changes_or_reloads_apache(self):
		for argv in (["apache2ctl", "configtest"], ["a2ensite", "x.conf"], ["/etc/acmesh/acme.sh", "--issue"], ["systemctl", "reload", "apache2"],
					 ["systemctl", "restart", "apache2.service"]):
			self.assertTrue(apache_lock.touches(argv), argv)
		for argv in (["systemctl", "reload", "nginx"], ["systemctl", "is-active", "apache2"], ["systemctl", "daemon-reload"], ["rsync", "a", "b"], []):
			self.assertFalse(apache_lock.touches(argv), argv)

	def test_one_at_a_time_and_the_one_waiting_is_told(self):
		"""Two sites made at once: the second's reload waits for the first's change to end"""
		order, told = [], []
		first_in = threading.Event()

		def first():
			with apache_lock.held(self.lock):
				order.append("first in")
				first_in.set()
				time.sleep(0.4)
				order.append("first out")

		def second():
			first_in.wait()
			with apache_lock.held(self.lock, waiting=lambda: told.append(True)):
				order.append("second in")
		threads = [threading.Thread(target=first), threading.Thread(target=second)]
		for thread in threads:
			thread.start()
		for thread in threads:
			thread.join()
		self.assertEqual(order, ["first in", "first out", "second in"])
		self.assertEqual(told, [True])

	def test_a_reload_within_a_change_goes_on(self):
		"""The same thread holds it already: the site's reload inside its own change does not wait for itself"""
		with apache_lock.held(self.lock):
			with apache_lock.held(self.lock, wait=1):
				reached = True
		self.assertTrue(reached)

	def test_waiting_too_long_says_so(self):
		holding = threading.Event()
		release = threading.Event()

		def hold():
			with apache_lock.held(self.lock):
				holding.set()
				release.wait()
		thread = threading.Thread(target=hold)
		thread.start()
		holding.wait()
		try:
			with self.assertRaises(TimeoutError):
				with apache_lock.held(self.lock, wait=1):
					pass
		finally:
			release.set()
			thread.join()

	def test_apache_stopped_by_a_reload_is_started_again(self):
		states = iter([3, 0])
		ran, said = [], []

		def run(argv):
			ran.append(argv)
			return 0 if argv[1] == "start" else next(states)
		self.assertTrue(apache_lock.ensure_running(run, said.append))
		self.assertEqual(ran[1], ["systemctl", "start", "apache2"])
		self.assertEqual(said, [apache_lock.STOPPED])

	def test_a_reload_starts_no_apache_that_was_stopped_on_purpose(self):
		with mock.patch.object(apache_lock, "held", lambda **kwargs: tempfile.TemporaryDirectory()), \
				mock.patch.object(apache_lock, "active", return_value=False), \
				mock.patch.object(apache_lock, "ensure_running") as ensure:
			apache_lock.locked_run(["systemctl", "reload", "apache2"], lambda: "done")
		ensure.assert_not_called()
		with mock.patch.object(apache_lock, "held", lambda **kwargs: tempfile.TemporaryDirectory()), \
				mock.patch.object(apache_lock, "active", return_value=True), \
				mock.patch.object(apache_lock, "ensure_running") as ensure:
			self.assertEqual(apache_lock.locked_run(["systemctl", "reload", "apache2"], lambda: "done"), "done")
		ensure.assert_called_once()

	def test_only_this_servers_system_takes_the_lock(self):
		"""A test's root runs the program as it is: no lock in /run/lock on the machine the tests run on"""
		with mock.patch.object(apache_lock, "locked_run") as locked:
			System(self.folder.name).run("true", check=False)
		locked.assert_not_called()
		with mock.patch.object(apache_lock, "locked_run", return_value="locked") as locked:
			self.assertEqual(System("/").apache_locked(["apache2ctl", "configtest"], lambda: "ran"), "locked")
		locked.assert_called_once()

	def test_a_change_holds_the_lock_from_its_first_write_to_its_reload(self):
		calls = []

		@apache_lock.change
		def install(system, name):
			calls.append(name)
			return name
		self.assertEqual(install(RecordingSystem(root=self.folder.name), "shop.dk"), "shop.dk")
		with mock.patch.object(apache_lock, "held") as held:
			install(System("/"), "shop.dk")
		held.assert_called_once()

	def test_a_script_sent_to_a_server_holds_the_lock_there(self):
		"""remote_exec's bash -s gets the shell guard before it; other commands are sent as they are"""
		environment = mock.Mock(windows=False, LOCAL_PATH="", USER="root", IP="203.0.113.7")
		system = RecordingSystem(root=self.folder.name)
		with mock.patch.object(settings, "ssh_command", return_value=(["ssh"], {})):
			settings.remote_exec(system, environment, "env A=1 bash -s", input="systemctl reload apache2\n")
			settings.remote_exec(system, environment, "uname -m", input=None)
		self.assertTrue(system.inputs[0].startswith(apache_lock.SHELL))
		self.assertTrue(system.inputs[0].endswith("systemctl reload apache2\n"))
		self.assertIsNone(system.inputs[1])


class RestartTests(unittest.TestCase):
	def test_systemd_starts_apache_again_when_it_stops_with_an_error(self):
		from harbor.server.apache import RESTART_DROPIN, install_restart
		with tempfile.TemporaryDirectory() as root:
			system = RecordingSystem(root=root)
			install_restart(system)
			self.assertEqual(system.commands, [])
			(Path(root) / "etc/apache2").mkdir(parents=True)
			install_restart(system)
			self.assertIn("Restart=on-failure", system.path(RESTART_DROPIN).read_text())
			self.assertEqual(system.commands, ["systemctl daemon-reload"])
			# Once: the next update leaves it, and the daemon, alone
			install_restart(system)
			self.assertEqual(system.commands, ["systemctl daemon-reload"])


@unittest.skipUnless(shutil.which("bash"), "Needs bash")
class ShellGuardTests(unittest.TestCase):
	"""SHELL run by bash with stand-ins for flock, systemctl, apache2ctl and acme.sh that note what they were asked"""

	def setUp(self):
		self.folder = Path(tempfile.mkdtemp())
		self.addCleanup(shutil.rmtree, self.folder)
		self.log = self.folder / "log"
		self.state = self.folder / "state"
		self.state.write_text("active")
		bin_dir = self.folder / "bin"
		bin_dir.mkdir()
		stand_ins = {
			# flock -w 900 <lock> <command…>: noted, then the command run
			"flock": 'echo "flock $3 locked=${HARBOR_APACHE_LOCKED:-}" >> "$LOG"; shift 3; exec "$@"',
			"systemctl": 'echo "systemctl $*" >> "$LOG"\n'
						 'case $1 in is-active) [[ $(cat "$STATE") == active ]] ;; reload) echo "${NEXT:-active}" > "$STATE" ;; start) echo active > "$STATE" ;; esac',
			"apache2ctl": 'echo "apache2ctl $*" >> "$LOG"',
			"acme.sh": 'echo "acme.sh $*" >> "$LOG"',
			"sudo": 'echo "real sudo $*" >> "$LOG"; exec "$@"',
		}
		for name, body in stand_ins.items():
			path = bin_dir / name
			path.write_text("#!/bin/bash\n" + body + "\n")
			path.chmod(0o755)
		self.path = f"{bin_dir}:{os.environ['PATH']}"

	def run_script(self, script, **variables):
		completed = subprocess.run(["bash", "-s"], input=apache_lock.with_shell(script), text=True, capture_output=True,
								   env={**os.environ, "PATH": self.path, "LOG": str(self.log), "STATE": str(self.state), **variables})
		return completed, self.log.read_text().splitlines() if self.log.exists() else []

	def test_apache_commands_and_acme_hold_the_lock(self):
		completed, log = self.run_script(f'set -euo pipefail\napache2ctl configtest\nharbor_apache "{self.folder}/bin/acme.sh" --issue -d shop.dk\n'
										 'systemctl daemon-reload\n')
		self.assertEqual(completed.returncode, 0, completed.stderr)
		self.assertEqual(log, ["flock /run/lock/harbor-apache.lock locked=1", "apache2ctl configtest",
							   "flock /run/lock/harbor-apache.lock locked=1", "acme.sh --issue -d shop.dk", "systemctl daemon-reload"])

	def test_a_reload_that_stops_apache_starts_it_again(self):
		completed, log = self.run_script("set -euo pipefail\nsystemctl reload apache2\necho after\n", NEXT="failed")
		self.assertEqual(completed.returncode, 0, completed.stderr)
		self.assertIn("Apache had stopped", completed.stderr)
		self.assertEqual(log[-2:], ["flock /run/lock/harbor-apache.lock locked=1", "systemctl start apache2"])
		self.assertEqual(self.state.read_text().strip(), "active")
		self.assertIn("after", completed.stdout)

	def test_an_apache_stopped_on_purpose_is_not_started(self):
		self.state.write_text("inactive")
		completed, log = self.run_script("systemctl reload apache2 || true\n", NEXT="inactive")
		self.assertNotIn("systemctl start apache2", log)

	def test_common_sh_sudo_holds_the_lock_too(self):
		"""common.sh says sudo apache2ctl: as root it is the guarded one, not sudo's"""
		completed, log = self.run_script("sudo apache2ctl configtest\nsudo ls / >/dev/null\n")
		self.assertEqual(completed.returncode, 0, completed.stderr)
		if os.geteuid() == 0:
			self.assertEqual(log[:2], ["flock /run/lock/harbor-apache.lock locked=1", "apache2ctl configtest"])
		else:
			self.assertEqual(log[0], "real sudo apache2ctl configtest")
		self.assertIn("real sudo ls /", log)


if __name__ == "__main__":
	unittest.main()
