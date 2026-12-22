"""How the server itself is, over time, and a mail when it needs someone (lib/server_health.py, 1.0.92)"""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("server_health", ROOT_DIR / "lib/server_health.py")
health = importlib.util.module_from_spec(spec)
spec.loader.exec_module(health)

ON = {**health.DEFAULTS, "enabled": True, "emails": ["ops@example.com"]}
UPDATES = {"count": 3, "security": 1, "packages": [], "reboot": False, "reboot_packages": [], "unattended": False, "checked": 0}


def sample(at, memory=40.0, swap=0.0, disk=50.0):
	return {"at": at, "load": 0.5, "cpus": 2, "memory": memory, "memory_mb": 4096, "swap": swap, "swap_mb": 2048,
			"disks": {"/": {"used": disk, "size_gb": 40.0, "free_gb": round(40 * (100 - disk) / 100, 1)}}}


class ServerHealthTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.state = Path(folder.name)
		self.sent = []

	def send(self, settings, to, subject, body, html=None):
		self.sent.append((to, subject, body, html))

	def run_at(self, at, updates=None, **values):
		return health.run(self.state, now=at, settings=ON, sender=self.send, current=sample(at, **values),
						  read_updates=lambda now: {**(updates or UPDATES), "checked": now})

	def test_a_refused_alert_says_why_and_a_test_sent_clears_it(self):
		import smtplib

		def refuse(settings, to, subject, body, html=None):
			raise smtplib.SMTPRecipientsRefused({"ops@example.com": (554, b"5.7.1 <unknown[10.0.0.1]>: Client host rejected: Access denied")})
		health.run(self.state, now=1000, settings=ON, sender=refuse, current=sample(1000, disk=86), read_updates=lambda now: {**UPDATES, "checked": now})
		saved = json.loads((self.state / "alerts.json").read_text())
		self.assertEqual(saved["mail_error"]["error"], "ops@example.com: 554 5.7.1 <unknown[10.0.0.1]>: Client host rejected: Access denied", "not Python's dict")
		result = health.test_mail(["ops@example.com"], state=self.state, sender=refuse, now=1100, current=sample(1100))
		self.assertEqual(json.loads((self.state / "alerts.json").read_text())["mail_error"]["at"], 1100, "the test's error the last")
		self.assertIn("Client host rejected", result["error"])
		health.test_mail(["ops@example.com"], state=self.state, sender=self.send, now=1200, current=sample(1200))
		self.assertNotIn("mail_error", json.loads((self.state / "alerts.json").read_text()), "sent: the alerts can be mailed again")
		self.assertIn("disk:/", json.loads((self.state / "alerts.json").read_text())["open"], "what is open is kept")

	def test_security_updates_the_server_installs_itself_are_told_only_when_they_stay(self):
		auto = {**UPDATES, "unattended": True}
		self.run_at(1000, updates=auto)
		self.run_at(5000, updates={**auto, "security": 0, "count": 0})
		self.assertEqual(self.sent, [], "installed by itself within hours: neither waiting nor fine again mailed")
		self.run_at(10000, updates=auto)
		self.run_at(10000 + health.UNATTENDED_GRACE - 1, updates=auto)
		self.assertEqual(self.sent, [])
		self.run_at(10000 + health.UNATTENDED_GRACE, updates=auto)
		self.assertEqual(len(self.sent), 1, "two days and still waiting: told")
		self.assertIn("1 security update waiting", self.sent[0][2])

	def test_memory_and_disk_from_the_kernel(self):
		meminfo = self.state / "meminfo"
		meminfo.write_text("MemTotal:  4000000 kB\nMemFree: 100000 kB\nMemAvailable: 1000000 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n")
		self.assertEqual(health.memory(meminfo), {"memory": 75.0, "memory_mb": 3906, "cache_mb": 879, "swap": None, "swap_mb": 0})
		mounts = self.state / "mounts"
		mounts.write_text("/dev/sda1 / ext4 rw 0 0\nproc /proc proc rw 0 0\n/dev/sda1 /var/lib/docker ext4 rw 0 0\n/dev/loop1 /snap/core squashfs ro 0 0\n")
		stat = os.statvfs_result((4096, 4096, 1000, 250, 200, 0, 0, 0, 0, 255))
		self.assertEqual(health.disks(mounts, statvfs=lambda path: stat), {"/": {"used": 78.9, "size_gb": 0.0, "free_gb": 0.0}})

	def test_a_disk_past_its_limit_is_mailed_once_and_once_when_it_is_fine(self):
		self.run_at(1000, disk=86)
		self.run_at(1300, disk=87)
		self.assertEqual(len(self.sent), 1, "the disk and the security update waiting in one mail, not again")
		self.assertIn("Disk almost full: /", self.sent[0][1] + self.sent[0][2])
		self.assertIn("/ is 86 % full, 5.6 GB free", self.sent[0][2])
		self.assertIn("1 security update waiting, and they are not installed by themselves", self.sent[0][2])
		self.run_at(1600, disk=70)
		self.assertEqual(len(self.sent), 2)
		self.assertIn("Fine again: Disk almost full: /", self.sent[1][1])
		self.assertIn("Still:", self.sent[1][2], "the update still waits")
		self.assertIn("<!doctype html>", self.sent[1][3])

	def test_a_disk_made_bigger_is_fine_at_once_not_at_the_next_sample(self):
		# The disk said 69.5 % in red, with "/ is 88 % full" beside it, until the job ran again
		opened = {"disk:/": {"why": "/ is 88 % full, 2.2 GB free", "since": 5}, "updates": {"why": "3 updates waiting", "since": 6}}
		self.assertEqual(health.open_now(opened, sample(10, disk=69.5), ON), {"updates": opened["updates"]})
		# Still past its limit: what it is now, and since when as before
		still = health.open_now(opened, sample(10, disk=95.0), ON)["disk:/"]
		self.assertEqual((still["since"], "95 % full" in still["why"]), (5, True))

	def test_memory_past_its_limit_once_is_a_peak_twice_is_told(self):
		quiet = {**UPDATES, "security": 0, "count": 0}
		self.run_at(1000, updates=quiet, memory=95)
		self.assertEqual(self.sent, [])
		self.run_at(1300, updates=quiet, memory=96)
		self.assertEqual(len(self.sent), 1)
		self.assertIn("Memory almost full", self.sent[0][1])

	def test_samples_are_kept_seven_days(self):
		quiet = {**UPDATES, "security": 0, "count": 0}
		self.run_at(1000, updates=quiet)
		self.run_at(1000 + health.KEEP + 10, updates=quiet)
		samples = json.loads((self.state / "samples.json").read_text())
		self.assertEqual([item["at"] for item in samples], [1000 + health.KEEP + 10])

	def test_rebooted_it_is_fine_at_the_next_sample_not_an_hour_later(self):
		"""Rebooted (from Proxmox) a few minutes after the updates were read, it still said it asked to be rebooted: the
		updates are read once an hour, and their reboot was kept with them (1.6.52)"""
		asked = self.state / "reboot-required"
		asked.write_text("*** System restart required ***\n")
		(self.state / "reboot-required.pkgs").write_text("linux-image-7.0\n")
		original = health.REBOOT
		health.REBOOT = asked
		self.addCleanup(setattr, health, "REBOOT", original)
		self.run_at(1000, updates={**UPDATES, "security": 0, **health.reboot_state()})
		self.assertIn("reboot", json.loads((self.state / "alerts.json").read_text())["open"])
		asked.unlink()
		(self.state / "reboot-required.pkgs").unlink()
		# Five minutes later, the updates' hour not over
		self.run_at(1300, updates={**UPDATES, "security": 0, "reboot": True})
		self.assertNotIn("reboot", json.loads((self.state / "alerts.json").read_text())["open"])
		self.assertFalse(json.loads((self.state / "updates.json").read_text())["reboot"])
		self.assertIn("fine again", self.sent[-1][1].lower() + self.sent[-1][2].lower())

	def test_a_restart_asked_for_and_the_settings_checked(self):
		self.run_at(1000, updates={**UPDATES, "security": 0, "reboot": True, "reboot_packages": ["linux-image-6.8"]})
		self.assertIn("The server asks to be rebooted after updating linux-image-6.8", self.sent[0][2])
		with self.assertRaises(ValueError):
			health.validate_settings({"disk": 5})
		with self.assertRaises(ValueError):
			health.validate_settings({"enabled": True, "emails": []})
		self.assertEqual(health.validate_settings({"disk": 0})["disk"], 0, "0: not watched")


class SiteUsageTests(unittest.TestCase):
	"""What each site uses, read from its service's cgroup and kept with the samples (1.0.206)"""
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)
		(self.root / "www/shop.dk").mkdir(parents=True)
		(self.root / "www/blog.dk").mkdir(parents=True)

	def service(self, name, anon, file, shmem, usec):
		folder = self.root / f"cgroup/{name}.service"
		folder.mkdir(parents=True)
		mib = 1024 * 1024
		(folder / "memory.stat").write_text(f"anon {anon * mib}\nfile {file * mib}\nkernel 4096\nshmem {shmem * mib}\n")
		(folder / "cpu.stat").write_text(f"usage_usec {usec}\nuser_usec 1\nsystem_usec 1\n")

	def test_a_sites_own_memory_is_told_from_its_cache(self):
		"""Harbor's admin held 77 MB and had 6.5 GB of files in the page cache: the cache is not its memory"""
		self.service("shop.dk", anon=500, file=2400, shmem=100, usec=12_500_000)
		self.service("cron", anon=5, file=1, shmem=0, usec=1)
		found = health.sites_now(self.root / "www", self.root / "cgroup")
		self.assertEqual(found, {"shop.dk": [600, 2300, 12.5]}, "only a site's service; shared memory its own, not cache")

	def test_cpu_is_the_share_of_the_server_between_two_samples(self):
		first = health.site_sample(None, {"shop.dk": [500, 0, 100.0]}, 1000, 4)
		self.assertIsNone(first["sites"]["shop.dk"][3], "nothing to compare the first with")
		second = health.site_sample(first, {"shop.dk": [500, 0, 400.0]}, 1300, 4)
		self.assertEqual(second["sites"]["shop.dk"][3], 100.0, "300 CPU seconds in 300 seconds is one CPU in full, as top tells it")
		restarted = health.site_sample(second, {"shop.dk": [500, 0, 2.0]}, 1600, 4)
		self.assertIsNone(restarted["sites"]["shop.dk"][3], "restarted: its count began again")
		later = health.site_sample(second, {"shop.dk": [500, 0, 900.0]}, 1300 + health.SITE_GAP + 1, 4)
		self.assertIsNone(later["sites"]["shop.dk"][3], "samples too far apart")

	def test_the_overview_has_now_the_days_most_and_each_hour(self):
		now = 100_000
		samples = [health.site_sample(None, {"shop.dk": [400, 0, 0.0]}, now - 7200, 2)]
		samples.append(health.site_sample(samples[-1], {"shop.dk": [900, 0, 60.0]}, now - 7200 + 300, 2))
		samples.append(health.site_sample(samples[-1], {"shop.dk": [700, 0, 66.0]}, now - 300, 2))
		samples.append(health.site_sample(samples[-1], {"shop.dk": [700, 0, 72.0]}, now - 100, 2))
		found = health.site_overview(samples, {"shop.dk": [650, 50, 80.0], "blog.dk": [800, 0, 1.0]}, now)
		self.assertEqual([item["unit"] for item in found], ["blog.dk", "shop.dk"], "the most memory first")
		shop = found[1]
		self.assertEqual((shop["ram_mb"], shop["cache_mb"], shop["cpu"]), (650, 50, 3.0))
		self.assertEqual((shop["ram_peak_day"], shop["cpu_peak_day"]), (900, 20.0))
		self.assertEqual(len(shop["hours"]), 24)
		self.assertEqual(shop["hours"][22], [900, 20.0], "the hour that ended an hour ago")
		self.assertEqual(shop["hours"][21], [400, None], "the first sample: no CPU yet")
		self.assertIsNone(shop["hours"][0], "nothing sampled then")
		self.assertIsNone(found[0]["cpu"], "not sampled yet")

	def test_each_run_keeps_the_sites_with_the_sample(self):
		state = self.root / "state"
		readings = iter([{"shop.dk": [500, 10, 10.0]}, {"shop.dk": [520, 10, 40.0]}])
		for at in (1000, 1300):
			health.run(state, now=at, settings=health.DEFAULTS, current=sample(at), read_updates=lambda now: {**UPDATES, "checked": now},
					   read_sites=lambda: next(readings))
		kept = json.loads((state / "sites.json").read_text())
		self.assertEqual([item["at"] for item in kept], [1000, 1300])
		self.assertEqual(json.loads((state / "sites-latest.json").read_text())["sites"]["shop.dk"], [520, 10, 40.0, 10.0])

	def test_each_sites_folder_is_measured_once_an_hour(self):
		state = self.root / "state"
		measured = []
		def read_disk():
			measured.append(1)
			return {"Shop.dk": 2048}
		for at in (1000, 1300, 1000 + health.DISK_EVERY):
			health.run(state, now=at, settings=health.DEFAULTS, current=sample(at), read_updates=lambda now: {**UPDATES, "checked": now},
					   read_sites=lambda: {}, read_disk=read_disk)
		self.assertEqual(len(measured), 2, "du reads every file: not every 5 minutes")
		self.service("shop.dk", anon=500, file=0, shmem=0, usec=1)
		latest = health.sites_latest(state, self.root / "www", self.root / "cgroup")
		self.assertEqual(latest["shop.dk"]["disk_mb"], 2048)

	def test_an_environment_in_its_sites_folder_is_read_by_its_unit(self):
		"""test-mhs.linux-01.vns.dk runs from /var/www/mhs.linux-01.vns.dk/_test: no folder of its own name, but a site's"""
		(self.root / "www/shop.dk/_test").mkdir()
		units = self.root / "units"
		units.mkdir()
		(units / "test-shop.dk.service").write_text("[Service]\nWorkingDirectory=" + str(self.root / "www/shop.dk/_test") + "\n")
		(units / "cron-job.service").write_text("[Service]\nWorkingDirectory=/opt/job\n")
		self.service("shop.dk", anon=500, file=0, shmem=0, usec=1)
		self.service("test-shop.dk", anon=200, file=0, shmem=0, usec=1)
		self.service("cron-job", anon=5, file=0, shmem=0, usec=1)
		self.assertEqual(health.environment_folders(self.root / "www", self.root / "cgroup", units), {"test-shop.dk": self.root / "www/shop.dk/_test"})
		self.assertEqual(sorted(health.site_cgroups(self.root / "www", self.root / "cgroup", units)), ["shop.dk", "test-shop.dk"])
		# Its folder measured by its unit, and taken out of its site's
		sizes = {"shop.dk": "900", "blog.dk": "10", "_test": "300"}
		run = lambda command, **kwargs: type("Done", (), {"stdout": sizes[Path(command[-1]).name] + "\t" + command[-1] + "\n"})()
		found = health.site_disk(self.root / "www", run, {"test-shop.dk": self.root / "www/shop.dk/_test"})
		self.assertEqual(found, {"shop.dk": 600, "blog.dk": 10, "test-shop.dk": 300})

	def test_du_tells_each_folder(self):
		calls = []
		def run(command, **kwargs):
			calls.append(command)
			return type("Done", (), {"stdout": "123\t" + command[-1] + "\n" if "shop.dk" in command[-1] else ""})()
		self.assertEqual(health.site_disk(self.root / "www", run, {}), {"shop.dk": 123}, "one du gives nothing for is left out")
		self.assertEqual(calls[0][:6], ["nice", "-n", "19", "ionice", "-c", "3"])



class ContainerCpuTests(unittest.TestCase):
	"""A container's load is its node's: a quiet container on a busy node showed CPU 126 %, Proxmox 0.01 %. Its own
	cgroup's CPU time is read instead"""

	def test_a_containers_cpus_busy_from_its_own_cgroup(self):
		with tempfile.TemporaryDirectory() as folder:
			marker, stat = Path(folder) / "container", Path(folder) / "cpu.stat"
			marker.write_text("lxc\n")
			readings = iter(["usage_usec 1000000\nuser_usec 1\n", "usage_usec 1250000\nuser_usec 1\n"])
			times = iter([10.0, 11.0])
			def sleep(seconds):
				stat.write_text(next(readings))
			stat.write_text(next(readings))
			self.assertEqual(health.container_busy(stat=stat, marker=marker, sleep=sleep, clock=lambda: next(times)), 0.25)
			# Over the minutes since the samples' reading, not a second of Health's own reading: 3 s of CPU in 300 s
			state = Path(folder) / "state"
			stat.write_text("usage_usec 10000000\n")
			# The first, kept by the samples: over a second, as there is no reading before it
			health.container_busy(stat=stat, marker=marker, clock=lambda: 1000.0, state=state, keep=True, sleep=lambda seconds: None)
			stat.write_text("usage_usec 13000000\n")
			self.assertEqual(health.container_busy(stat=stat, marker=marker, clock=lambda: 1300.0, state=state, sleep=lambda seconds: self.fail("waited")), 0.01)
			# Only Health's read: no reading kept
			self.assertEqual(len(json.loads((state / health.CPU_READINGS).read_text())), 1)
			# Not a container, or its cgroup not read: its load as before
			marker.write_text("")
			self.assertIsNone(health.container_busy(stat=stat, marker=marker, sleep=lambda seconds: None))
			marker.write_text("lxc\n")
			stat.unlink()
			self.assertIsNone(health.container_busy(stat=stat, marker=marker, sleep=lambda seconds: None))


class CpuUsedTests(unittest.TestCase):
	"""The CPU tile said the load over the CPUs: 0.18 on 2 CPUs was 9 % where Proxmox said 1.2 %. The time the CPUs
	worked is read from /proc/stat instead, and the page cache Proxmox counts as used is said beside the memory"""

	def test_the_time_the_cpus_worked_not_the_load(self):
		with tempfile.TemporaryDirectory() as folder:
			stat = Path(folder) / "stat"
			# user nice system idle iowait irq softirq steal: 30 of 1000 worked, waiting on a disk and the host's not counted
			readings = iter(["cpu  100 0 50 800 40 0 0 10 0 0\n", "cpu  120 0 60 1600 140 0 0 80 0 0\n"])
			stat.write_text(next(readings))
			self.assertEqual(health.cpu_used(stat=stat, sleep=lambda seconds: stat.write_text(next(readings))), 3.0)
			# Over the minutes since the samples' reading, not a second of Health's own
			state = Path(folder) / "state"
			stat.write_text("cpu  1000 0 0 9000 0 0 0 0 0 0\n")
			health.cpu_used(stat=stat, clock=lambda: 1000.0, state=state, keep=True, sleep=lambda seconds: None)
			stat.write_text("cpu  1500 0 0 18500 0 0 0 0 0 0\n")
			self.assertEqual(health.cpu_used(stat=stat, clock=lambda: 1300.0, state=state, sleep=lambda seconds: self.fail("waited")), 5.0)
			self.assertEqual(len(json.loads((state / health.CPU_STAT_READINGS).read_text())), 1)
			stat.unlink()
			self.assertIsNone(health.cpu_used(stat=stat, sleep=lambda seconds: None))

	def test_the_page_cache_beside_the_memory_used(self):
		with tempfile.TemporaryDirectory() as folder:
			info = Path(folder) / "meminfo"
			info.write_text("MemTotal: 32856580 kB\nMemFree: 7034360 kB\nMemAvailable: 20353088 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n")
			found = health.memory(info)
			self.assertEqual((found["memory"], found["cache_mb"]), (38.1, 13007))


class OpenOsUpdatesTests(unittest.TestCase):
	def test_updates_waiting_opens_where_they_are_installed(self):
		"""Updates waiting on the mail server's line was a badge, with no way to the updates from it"""
		import json
		import subprocess
		source = (Path(__file__).resolve().parents[2] / "admin/static/app.js").read_text()
		def lift(start, end="\n}\n"):
			at = source.index(start)
			return source[at:source.index(end, at) + len(end)]
		harness = """
const opened = [];
const go = (hash) => opened.push(hash), chooseServer = (name, hash) => opened.push(name + hash);
const el = (tag, props, ...children) => ({ tag, ...props, children });
const tonedButton = (text, icon, tone, onclick) => ({ tag: "button", textContent: text, onclick, classList: { add() {} }, children: [] });
const toneServer = (node) => node, svgIcon = () => null, healthMeasures = () => [], healthHardware = () => null, pickedServer = "";
%s
%s
%s
const find = (node) => !node ? [] : [...(node.tag === "button" || /tool-state/.test(node.className || "") ? [node] : []), ...(node.children || []).flatMap(find)];
const said = (open, server, mail) => {
	const found = find(healthLine({ now: {}, open, mail }, server, server));
	for (const node of found) node.onclick?.();
	return found.map((node) => `${node.tag}: ${node.textContent}`);
};
const updates = { why: "2 security updates waiting" }, reboot = { why: "Reboot needed" }, disk = { why: "Disk / 95 %%" };
console.log(JSON.stringify([said({ updates }, "mail", true), said({ reboot }, "", false), said({ updates, "disk:/": disk }, "web-01", false), said({ "disk:/": disk }, "", false), said({}, "", false), opened]));
""" % (lift("const HEALTH_NAMES = ", ";\n"), lift("let osUpdatesFocus = false;"), lift("function healthLine("))
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(json.loads(result.stdout), [["button: Updates waiting"], ["button: Reboot needed"], ["span: 2 alerts", "button: Updates"],
			["span: Disk almost full"], ["span: Fine"], ["#mail/status", "#server/updates", "web-01#server/updates"]])


class HealthWaitingTests(unittest.TestCase):
	"""Health jumped up and down as each server answered: while one is read, its line has the parts it had last time (1.6.29)"""

	def test_a_line_being_read_has_the_parts_of_the_one_read(self):
		import json
		import subprocess
		source = (Path(__file__).resolve().parents[2] / "admin/static/app.js").read_text()

		def lift(start, end="\n}\n"):
			at = source.index(start)
			return source[at:source.index(end, at) + len(end)]
		harness = """
const kept = {};
const localStorage = { getItem: (key) => kept[key] || null, setItem: (key, value) => { kept[key] = value; } };
const el = (tag, props, ...children) => ({ tag, ...props, children: children.filter(Boolean), style: { setProperty() {} }, setAttribute() {}, classList: { add() {} } });
const toneServer = (node) => node, svgIcon = () => null, healthHardware = () => null, pickedServer = "";
%s
const shape = (node) => [node.tag, node.className, ...(node.children || []).map(shape)];
const read = { now: { load: 1, cpus: 4, memory: 30, memory_mb: 8000, swap: 2, swap_mb: 2000, disks: { "/": { used: 5, free_gb: 1, size_gb: 2 }, "/boot": { used: 5, free_gb: 1, size_gb: 2 } } },
	settings: {}, open: {}, sites: [{}, {}] };
rememberHealth("web-01", read);
console.log(JSON.stringify([shape(healthLine({ loading: true }, "web-01", "web-01")), shape(healthLine(read, "web-01", "web-01")), healthPlaceholder("web-01").sites.length,
	/30|8000/.test(kept["vns-health-shapes"])]));
""" % "\n".join([lift("const HEALTH_NAMES = ", ";\n"), lift("const HEALTH_LEVELS = ", ";\n"), lift("function healthLevel("), lift("const loadLevel = ", ";\n"),
			lift("const healthShapes = ", "})();\n"), lift("function rememberHealthShape("), lift("function rememberHealth("), lift("function healthPlaceholder("), lift("function healthWaiting("),
			lift("function healthDiskOrder("), lift("function cpuDetail("), lift("const cpuNow = ", ";\n"), lift("const cpuLevel = ", ";\n"), lift("function memoryDetail("), lift("function cpuPercent("), lift("function healthMeasures("), lift("function healthBar("), lift("function healthLine(")])
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		waiting, read, sites, numbers = json.loads(result.stdout)
		self.assertEqual(waiting, read)
		self.assertEqual(sites, 2)
		self.assertFalse(numbers)


if __name__ == "__main__":
	unittest.main()
